"""
Groww Trade API client (India).

Docs: https://groww.in/trade-api/docs/curl

This module does two things.

1. Authentication and the raw REST calls (`GrowwAPI`). There are three ways in:
     - "token"    you paste an access token straight from the Trading APIs page in
                  your Groww profile. Nothing is exchanged. It dies daily at 6:00 AM IST.
     - "approval" an API key plus a checksum made from the API secret. The key has to
                  be approved once a day on the Groww Cloud API Keys page.
     - "totp"     an API key plus a code from an authenticator app. No daily step.
   What is stored lands in storage/data/users/<id>/groww_auth.json, and the token is
   renewed on its own for the two flows that can renew it.

2. A session that *looks like* Robinhood's MCP session (`GrowwSession`).
   The rest of ProfitBridge was written against Robinhood tool names
   (`place_equity_order`, `get_equity_positions`, `get_equity_quotes` ...).
   Instead of writing a second order engine, a second dashboard and a second
   order tracker, this session answers those same tool names and translates them
   into Groww REST calls, shaping the answer the way the rest of the app expects.
   So the whole app keeps working, it just talks to Groww underneath.

Only the CASH (equity) segment is wired up. Option (FNO) tools answer with a
clear "not supported on Groww yet" error instead of pretending.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import re
import struct
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Iterable

import httpx2

from app.models import accounts
from app.brokers.robinhood import LoginRequired   # same exception, so every existing handler keeps working

log = logging.getLogger("groww")

API_BASE = (os.getenv("GROWW_API_BASE") or "https://api.groww.in").rstrip("/")
API_VERSION = "1.0"
TOKEN_PATH = "/v1/token/api/access"
REFRESH_MARGIN_SECONDS = 300          # renew the token when less than this is left
DEFAULT_TOKEN_LIFE = 8 * 3600         # used when Groww does not say when it expires
ACCOUNT_NUMBER = "GROWW"              # Groww has one trading account per login

SEGMENT_CASH = "CASH"
SEGMENT_FNO = "FNO"


class GrowwError(RuntimeError):
    """Groww answered with an error. The message is safe to show to the person."""


# =============================================================================
# TOTP (RFC 6238) - no extra package needed
# =============================================================================
def totp_now(secret: str, digits: int = 6, period: int = 30, at: float | None = None) -> str:
    cleaned = re.sub(r"[\s-]", "", str(secret or "")).upper()
    if not cleaned:
        raise GrowwError("No TOTP secret saved")
    padding = "=" * (-len(cleaned) % 8)
    try:
        key = base64.b32decode(cleaned + padding, casefold=True)
    except Exception:  # noqa: BLE001
        raise GrowwError("The TOTP secret is not valid base32 text") from None
    counter = int((at if at is not None else time.time()) // period)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    code = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10 ** digits)).zfill(digits)


def checksum(secret: str, timestamp: str) -> str:
    """SHA-256 of the API secret followed by the timestamp, as hex."""
    return hashlib.sha256(f"{secret}{timestamp}".encode("utf-8")).hexdigest()


# =============================================================================
# Stored login
# =============================================================================
class AuthStore:
    """data/users/<id>/groww_auth.json

    {
      "mode": "token" | "approval" | "totp",
      "api_key": "...",           # approval and totp modes; empty in token mode
      "api_secret": "...",        # approval mode
      "totp_secret": "...",       # totp mode
      "exchange": "NSE",
      "product": "CNC",
      "token": "...",
      "expires_at": 1764600000.0,
      "obtained_at": 1764560000.0,
      "connected_at": 1764560000.0
    }
    """

    def __init__(self, path=None):
        self.path = path or accounts.groww_file()

    def read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("Could not read %s", self.path)
            return {}

    def write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass  # Windows
        os.replace(tmp, self.path)

    def update(self, **fields: Any) -> None:
        data = self.read()
        data.update(fields)
        self.write(data)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()

    def expires_at(self) -> float | None:
        value = self.read().get("expires_at")
        try:
            return float(value) if value else None
        except (TypeError, ValueError):
            return None

    def public(self) -> dict[str, Any]:
        """Everything the dashboard may show. Never the secret, never the whole key."""
        data = self.read()
        key = str(data.get("api_key") or "")
        token = str(data.get("token") or "")
        shown = key or token
        return {
            "mode": data.get("mode") or "approval",
            "api_key_masked": ("•" * 12 + shown[-6:]) if shown else "",
            "renewable": str(data.get("mode") or "") != "token",
            "label": str(data.get("label") or ""),
            "connected_at": data.get("connected_at"),
            "obtained_at": data.get("obtained_at"),
            "expires_at": data.get("expires_at"),
        }


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def jwt_expiry(token: str) -> float | None:
    """Groww's tokens are JWTs. Read the `exp` claim without verifying anything."""
    try:
        part = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:  # noqa: BLE001 - not a JWT, or a shape we do not know
        return None
    value = claims.get("exp")
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / (1000 if number > 1e11 else 1)


def next_daily_reset() -> float:
    """Groww access tokens stop working at 6:00 AM India time."""
    now = dt.datetime.now(IST)
    reset = now.replace(hour=6, minute=0, second=0, microsecond=0)
    if now >= reset:
        reset += dt.timedelta(days=1)
    return reset.timestamp()


def connected(data: dict[str, Any]) -> bool:
    """True when a Groww login is saved, whichever flow put it there.

    The key flows keep an `api_key` and renew the token with it. The access-token flow
    keeps only the pasted `token` and no key at all, so testing for `api_key` on its own
    reports a working connection as missing.
    """
    return bool(data.get("api_key") or data.get("token"))


def _parse_expiry(value: Any) -> float | None:
    """Groww sends an ISO date-time (sometimes epoch seconds / milliseconds)."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) / (1000 if float(value) > 1e11 else 1)
    text = str(value).strip()
    try:
        number = float(text)
        return number / (1000 if number > 1e11 else 1)
    except ValueError:
        pass
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:                       # Groww sends IST wall-clock time
        parsed = parsed.replace(tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    return parsed.timestamp()


# =============================================================================
# Token manager  (same shape as rh_client.TokenManager, so Bridge can use either)
# =============================================================================
class GrowwTokens:
    def __init__(self, store: AuthStore | None = None):
        self.store = store or AuthStore()
        self._lock = asyncio.Lock()

    def _require(self) -> dict[str, Any]:
        data = self.store.read()
        # an API key for the two exchange flows, or a pasted access token on its own
        if not (data.get("api_key") or data.get("token")):
            raise LoginRequired("Groww is not connected. Add your API key or access token on the Groww page.")
        return data

    async def get_access_token(self) -> str:
        async with self._lock:
            data = self._require()
            expires_at = self.store.expires_at()
            token = data.get("token")
            if token and expires_at is not None and expires_at - time.time() >= REFRESH_MARGIN_SECONDS:
                return str(token)
            if str(data.get("mode") or "").lower() == "token":
                # A pasted access token cannot be renewed from here.
                if token and (expires_at is None or expires_at > time.time()):
                    return str(token)
                log.warning("The pasted Groww access token has expired")
                raise LoginRequired("Your Groww access token has expired. They stop working every day at "
                                    "6:00 AM India time. Make a new one on the Groww Trading APIs page and "
                                    "paste it on the Groww page.")
            data = await self._new_token(data)
            return str(data["token"])

    async def force_refresh(self) -> str:
        async with self._lock:
            data = self._require()
            if str(data.get("mode") or "").lower() == "token":
                expires_at = self.store.expires_at()
                if data.get("token") and (expires_at is None or expires_at > time.time()):
                    return str(data["token"])        # nothing to renew, it is still good
                raise LoginRequired("A pasted access token cannot be renewed. Make a new one on the Groww "
                                    "Trading APIs page and paste it on the Groww page.")
            return str((await self._new_token(data))["token"])

    async def refresh_if_expiring(self, within_seconds: float) -> bool:
        async with self._lock:
            data = self._require()
            if str(data.get("mode") or "").lower() == "token":
                return False                          # the keep-alive cannot renew a pasted token
            expires_at = self.store.expires_at()
            if data.get("token") and expires_at is not None and expires_at - time.time() > within_seconds:
                return False
            await self._new_token(data)
            return True

    async def _new_token(self, data: dict[str, Any]) -> dict[str, Any]:
        mode = str(data.get("mode") or "approval").lower()
        api_key = str(data.get("api_key") or "")
        body: dict[str, Any]
        if mode == "totp":
            body = {"key_type": "totp", "totp": totp_now(str(data.get("totp_secret") or ""))}
        else:
            stamp = str(int(time.time()))
            secret = str(data.get("api_secret") or "")
            if not secret:
                raise LoginRequired("Groww is connected without an API secret. Connect Groww again.")
            body = {"key_type": "approval", "checksum": checksum(secret, stamp), "timestamp": stamp}

        # Exactly the headers Groww's own cURL example sends for this one endpoint.
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
                   "Accept": "application/json"}
        log.info("Asking Groww for an access token (%s flow, key ...%s)", mode, api_key[-6:] or "?")
        started = time.monotonic()
        try:
            async with httpx2.AsyncClient(timeout=30) as http:
                response = await http.post(f"{API_BASE}{TOKEN_PATH}", json=body, headers=headers)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not reach Groww at %s: %s", API_BASE, exc)
            raise GrowwError(f"Could not reach Groww at {API_BASE}: {type(exc).__name__}") from None
        took = int((time.monotonic() - started) * 1000)
        log.info("Groww answered the token request: HTTP %s in %s ms", response.status_code, took)

        if response.status_code in (401, 403):
            log.warning("Groww refused the API key (HTTP %s): %s", response.status_code, _snippet(response))
            raise LoginRequired(_refused_hint(mode, response))
        payload = _payload(response, "an access token")
        token = payload.get("token") or payload.get("access_token")
        if not token:
            log.warning("Groww returned no token: %s", _snippet(response))
            raise LoginRequired("Groww answered without an access token. Check the API key and secret, and that "
                                "the key is approved for today.")
        expires_at = _parse_expiry(payload.get("expiry") or payload.get("expires_at")) or jwt_expiry(str(token))
        if expires_at is None or expires_at <= time.time():
            expires_at = time.time() + DEFAULT_TOKEN_LIFE
        data.update(token=str(token), expires_at=expires_at, obtained_at=time.time(),
                    session_name=payload.get("sessionName"), token_ref_id=payload.get("tokenRefId"))
        self.store.write(data)
        log.info("Groww access token renewed, good until %s",
                 time.strftime("%Y-%m-%d %H:%M", time.localtime(expires_at)))
        return data


def _snippet(response: "httpx2.Response", limit: int = 300) -> str:
    """The first part of whatever Groww sent back, for the log and the error message."""
    try:
        text = " ".join((response.text or "").split())
    except Exception:  # noqa: BLE001
        return "(no body)"
    return (text[:limit] + "\u2026") if len(text) > limit else (text or "(empty body)")


def _refused_hint(mode: str, response: "httpx2.Response") -> str:
    """A 401/403 on the token call almost always means one of three things."""
    detail = _snippet(response, 160)
    if mode == "approval":
        return ("Groww refused the API key. Three things to check: the key is approved for today on "
                "groww.in/trade-api/api-keys, the secret belongs to that key, and you pasted the API key "
                f"rather than an access token. Groww said: {detail}")
    if mode == "totp":
        return ("Groww refused the API key or the TOTP code. Check that the key is the TOTP one and that the "
                f"base32 secret is right. Groww said: {detail}")
    return f"Groww refused the token. Groww said: {detail}"


def _payload(response: "httpx2.Response", what: str, forbidden_means_login: bool = True) -> dict[str, Any]:
    """Unwrap Groww's {"status": "...", "payload": {...}} envelope, or raise with what it really said."""
    try:
        body = response.json()
    except ValueError:
        log.warning("Groww sent a non-JSON answer for %s (HTTP %s): %s", what, response.status_code, _snippet(response))
        raise GrowwError(f"Groww answered HTTP {response.status_code} for {what}, and it was not JSON: "
                         f"{_snippet(response, 200)}") from None
    if not isinstance(body, dict):
        log.warning("Groww sent an unexpected answer for %s: %s", what, _snippet(response))
        raise GrowwError(f"Groww sent an unexpected answer for {what}: {_snippet(response, 200)}")

    status = str(body.get("status") or "").upper()
    if status == "FAILURE" or response.status_code >= 400:
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        message = str(error.get("message") or body.get("message") or body.get("error") or "").strip()
        code = str(error.get("code") or body.get("code") or "")
        if not message:
            message = _snippet(response, 200)        # never hide it behind a bare status number
        where = f"HTTP {response.status_code}" + (f", {code}" if code else "")
        log.warning("Groww refused %s (%s): %s", what, where, _snippet(response))
        # A 403 on a price request means "prices are not part of this plan", not "signed out":
        # the account, holdings and orders still work, so it must not disconnect anything.
        if response.status_code == 401 or code == "GA005" or (response.status_code == 403 and forbidden_means_login):
            raise LoginRequired(f"Groww refused {what}: {message} ({where})")
        raise GrowwError(f"Groww refused {what}: {message} ({where})")

    payload = body.get("payload")
    if payload is None:
        payload = {k: v for k, v in body.items() if k != "status"}
    return payload if isinstance(payload, dict) else {"items": payload}


# =============================================================================
# Low level REST calls
# =============================================================================
class GrowwAPI:
    """Signed REST calls with simple rate limiting.

    Groww's limits (per type): orders 10/s, live data 10/s, everything else 20/s.
    A small semaphore plus a minimum gap keeps us well inside them.
    """

    LIMITS = {"order": (6, 0.12), "live": (6, 0.12), "other": (10, 0.06)}

    def __init__(self, tokens: GrowwTokens):
        self.tokens = tokens
        self._client: httpx2.AsyncClient | None = None
        self._gates = {name: asyncio.Semaphore(size) for name, (size, _) in self.LIMITS.items()}
        self._last: dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def _http(self) -> httpx2.AsyncClient:
        async with self._lock:
            if self._client is None or getattr(self._client, "is_closed", False):
                self._client = httpx2.AsyncClient(timeout=httpx2.Timeout(20, read=45), base_url=API_BASE)
            return self._client

    async def close(self) -> None:
        async with self._lock:
            client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass

    async def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                      json_body: Any = None, kind: str = "other", what: str = "") -> dict[str, Any]:
        token = await self.tokens.get_access_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "X-API-VERSION": API_VERSION}
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        gate = self._gates.get(kind, self._gates["other"])
        _, gap = self.LIMITS.get(kind, self.LIMITS["other"])
        http = await self._http()
        # Orders and cancels are worth a line in the log every time. Reads happen every
        # few seconds while the dashboard is open, so they are only logged at DEBUG
        # (set LOG_LEVEL=DEBUG in .env to see all of them) or when they go wrong.
        loud = kind == "order"
        if loud:
            log.info("Groww %s %s %s", method, path, json.dumps(json_body, default=str)[:400] if json_body else "")
        else:
            log.debug("Groww %s %s %s", method, path, _clean(params) or "")
        started = time.monotonic()
        async with gate:
            wait = self._last.get(kind, 0.0) + gap - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last[kind] = time.monotonic()
            try:
                response = await http.request(method, path, params=_clean(params), json=json_body, headers=headers)
            except Exception as exc:  # noqa: BLE001
                log.warning("Groww %s %s could not be reached: %s", method, path, exc)
                raise GrowwError(f"Could not reach Groww ({type(exc).__name__}): {exc}") from None
        took = int((time.monotonic() - started) * 1000)
        if loud or response.status_code >= 400:
            log.log(logging.WARNING if response.status_code >= 400 else logging.INFO,
                    "Groww %s %s -> HTTP %s in %s ms", method, path, response.status_code, took)
        else:
            log.debug("Groww %s %s -> HTTP %s in %s ms", method, path, response.status_code, took)
        if response.status_code == 401:
            # token went stale early: one renewal, one retry (read calls only)
            log.info("Groww asked for a new token on %s %s, renewing", method, path)
            token = await self.tokens.force_refresh()
            headers["Authorization"] = f"Bearer {token}"
            if method.upper() == "GET":
                async with gate:
                    response = await http.request(method, path, params=_clean(params), json=json_body, headers=headers)
            else:
                raise LoginRequired("The Groww session expired while sending the order. Nothing was sent. Try again.")
        return _payload(response, what or path, forbidden_means_login=kind != "live")


def _clean(params: dict[str, Any] | None) -> dict[str, Any] | None:
    if not params:
        return None
    return {k: v for k, v in params.items() if v not in (None, "")}


# =============================================================================
# Value translation:  Groww  <->  the Robinhood-shaped world the app speaks
# =============================================================================
ORDER_TYPE_TO_GROWW = {"market": "MARKET", "limit": "LIMIT", "stop_market": "SL_M", "stop_limit": "SL"}
ORDER_TYPE_FROM_GROWW = {"MARKET": "market", "LIMIT": "limit", "SL_M": "stop_market", "SL": "stop_limit"}

# Groww order_status -> the state names db.status_from_state() understands
STATE_FROM_GROWW = {
    "NEW": "queued", "ACKED": "confirmed", "APPROVED": "confirmed", "TRIGGER_PENDING": "confirmed",
    "MODIFICATION_REQUESTED": "confirmed", "CANCELLATION_REQUESTED": "confirmed",
    "EXECUTED": "filled", "COMPLETED": "filled", "DELIVERY_AWAITED": "filled",
    "CANCELLED": "cancelled", "REJECTED": "rejected", "FAILED": "failed",
}
OPEN_STATES = {"NEW", "ACKED", "APPROVED", "TRIGGER_PENDING", "MODIFICATION_REQUESTED", "CANCELLATION_REQUESTED"}

PRODUCTS = ("CNC", "MIS", "NRML")
EXCHANGES = ("NSE", "BSE")
DEFAULT_EXCHANGE, DEFAULT_PRODUCT = "NSE", "CNC"


def _f(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def reference_id(ref: str | None = None) -> str:
    """Groww wants 8-20 alphanumeric characters (at most two hyphens)."""
    base = re.sub(r"[^A-Za-z0-9]", "", str(ref or uuid.uuid4().hex))
    if len(base) < 8:
        base = (base + uuid.uuid4().hex)[:18]
    return f"TB{base}"[:20]


def map_order(row: dict[str, Any], account: str = ACCOUNT_NUMBER) -> dict[str, Any]:
    """One Groww order -> the shape order tracking, the orders page and the trade desk expect."""
    status = str(row.get("order_status") or "").upper()
    filled = _f(row.get("filled_quantity"))
    return {
        "id": str(row.get("groww_order_id") or ""),
        "state": STATE_FROM_GROWW.get(status, "confirmed" if status else None),
        "groww_status": status,
        "symbol": row.get("trading_symbol"),
        "side": str(row.get("transaction_type") or "").lower() or None,
        "type": ORDER_TYPE_FROM_GROWW.get(str(row.get("order_type") or "").upper(), str(row.get("order_type") or "").lower()),
        "quantity": _f(row.get("quantity")),
        "cumulative_quantity": filled,
        "filled_quantity": filled,
        "average_price": _f(row.get("average_fill_price")),
        "average_fill_price": _f(row.get("average_fill_price")),
        "limit_price": _f(row.get("price")),
        "price": _f(row.get("price")),
        "stop_price": _f(row.get("trigger_price")),
        "created_at": row.get("created_at") or row.get("exchange_time"),
        "updated_at": row.get("exchange_time") or row.get("created_at"),
        "ref_id": row.get("order_reference_id"),
        "segment": row.get("segment"),
        "product": row.get("product"),
        "exchange": row.get("exchange"),
        "remark": row.get("remark"),
        "account_number": account,
    }


def map_holding(row: dict[str, Any]) -> dict[str, Any]:
    quantity = _f(row.get("quantity")) or 0.0
    free = _f(row.get("demat_free_quantity"))
    t1 = _f(row.get("t1_quantity")) or 0.0
    available = (free or 0.0) + t1
    if available <= 0:
        available = quantity
    return {
        "symbol": row.get("trading_symbol"),
        "quantity": quantity,
        "average_price": _f(row.get("average_price")),
        "average_buy_price": _f(row.get("average_price")),
        "shares_available_for_sells": min(available, quantity) if quantity else available,
        "isin": row.get("isin"),
        "pledge_quantity": _f(row.get("pledge_quantity")),
        "t1_quantity": t1,
    }


def map_position(row: dict[str, Any]) -> dict[str, Any]:
    quantity = _f(row.get("quantity")) or 0.0
    return {
        "symbol": row.get("trading_symbol"),
        "quantity": quantity,
        "average_price": _f(row.get("net_price")) or _f(row.get("credit_price")),
        "average_buy_price": _f(row.get("net_price")) or _f(row.get("credit_price")),
        "shares_available_for_sells": quantity,
        "product": row.get("product"),
        "exchange": row.get("exchange"),
        "realized_pnl": _f(row.get("realised_pnl")),
        "intraday": True,
    }


def map_quote(symbol: str, row: dict[str, Any]) -> dict[str, Any]:
    ohlc = row.get("ohlc") if isinstance(row.get("ohlc"), dict) else {}
    depth = row.get("depth") if isinstance(row.get("depth"), dict) else {}

    def _best(side: str) -> float | None:
        items = depth.get(side)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    price = _f(item.get("price"))
                    if price:
                        return price
        return None

    return {
        "symbol": symbol,
        "last_trade_price": _f(row.get("last_price")),
        "last_price": _f(row.get("last_price")),
        "bid_price": _best("buy") or _f(row.get("bid_price")),
        "ask_price": _best("sell") or _f(row.get("offer_price")),
        "bid_size": _f(row.get("bid_quantity")),
        "ask_size": _f(row.get("offer_quantity")),
        "previous_close": _f(ohlc.get("close")),
        "open": _f(ohlc.get("open")),
        "high": _f(ohlc.get("high")),
        "low": _f(ohlc.get("low")),
        "volume": _f(row.get("volume")),
        "day_change": _f(row.get("day_change")),
        "day_change_percent": _f(row.get("day_change_perc")),
        "week_52_high": _f(row.get("week_52_high")),
        "week_52_low": _f(row.get("week_52_low")),
        "currency": "INR",
    }


# =============================================================================
# The tools this session answers  (same names Robinhood uses)
# =============================================================================
def _tool(name: str, title: str, description: str, properties: dict[str, Any],
          required: Iterable[str] = (), read_only: bool = True) -> dict[str, Any]:
    return {
        "name": name, "title": title, "description": description,
        "input_schema": {"type": "object", "properties": properties, "required": list(required),
                         "additionalProperties": True},
        "annotations": {"readOnlyHint": read_only},
    }


_STRING = {"type": "string"}
_NUMBER = {"type": ["number", "string"]}
_ACCOUNT = {"account_number": _STRING}

TOOLS: list[dict[str, Any]] = [
    _tool("get_accounts", "Accounts", "Your Groww trading account.", {}),
    _tool("get_portfolio", "Portfolio", "Cash and margin available at Groww.", dict(_ACCOUNT)),
    _tool("get_equity_positions", "Stock positions", "Your Groww holdings and intraday positions.",
          {**_ACCOUNT, "nonzero": {"type": "boolean"}}),
    _tool("get_equity_quotes", "Quotes", "Live NSE / BSE quotes.",
          {"symbols": {"type": "array", "items": _STRING}}, ["symbols"]),
    _tool("get_equity_orders", "Stock orders", "Orders placed at Groww.",
          {**_ACCOUNT, "order_id": _STRING, "state_group": _STRING, "created_at_gte": _STRING}),
    _tool("get_equity_order_trades", "Order trades", "Individual fills of one Groww order.",
          {**_ACCOUNT, "order_id": _STRING}, ["order_id"]),
    _tool("search", "Search", "Check that a trading symbol exists on NSE or BSE.",
          {"query": _STRING, "limit": {"type": "integer"}}, ["query"]),
    _tool("review_equity_order", "Check an order", "Margin Groww needs for an order. Nothing is placed.",
          {**_ACCOUNT, "symbol": _STRING, "side": _STRING, "type": _STRING, "quantity": _NUMBER,
           "limit_price": _NUMBER, "stop_price": _NUMBER}, ["symbol", "side", "quantity"]),
    _tool("place_equity_order", "Place a stock order", "Place a real order at Groww.",
          {**_ACCOUNT, "symbol": _STRING, "side": _STRING, "type": _STRING, "quantity": _NUMBER,
           "limit_price": _NUMBER, "stop_price": _NUMBER, "time_in_force": _STRING, "market_hours": _STRING,
           "ref_id": _STRING, "exchange": _STRING, "product": _STRING},
          ["symbol", "side", "type", "quantity"], read_only=False),
    _tool("cancel_equity_order", "Cancel a stock order", "Cancel an order that is still open at Groww.",
          {**_ACCOUNT, "order_id": _STRING}, ["order_id"], read_only=False),
]

UNSUPPORTED = {
    "get_option_positions": "Option (FNO) positions are not supported on Groww in ProfitBridge yet.",
    "get_option_orders": "Option (FNO) orders are not supported on Groww in ProfitBridge yet.",
    "place_option_order": "Option (FNO) orders are not supported on Groww in ProfitBridge yet.",
    "cancel_option_order": "Option (FNO) orders are not supported on Groww in ProfitBridge yet.",
    "review_option_order": "Option (FNO) orders are not supported on Groww in ProfitBridge yet.",
    "get_trade_approvals": "Groww has no trade approvals.",
    "get_trade_approval_setting": "Groww has no trade approvals.",
    "get_realized_pnl": "Groww does not publish a realized profit list. ProfitBridge works it out from your own filled orders.",
    "get_pnl_trade_history": "Groww does not publish a closed-trade list. ProfitBridge works it out from your own filled orders.",
    "get_option_instruments": "Option (FNO) contracts are not supported on Groww in ProfitBridge yet.",
}


# =============================================================================
# Result objects that look like an MCP CallToolResult
# =============================================================================
class _TextItem:
    type = "text"

    def __init__(self, text: str):
        self.text = text


class GrowwResult:
    """What rh_client.result_to_dict() expects: .is_error, .content, .structured_content."""

    def __init__(self, payload: Any = None, error: str | None = None):
        self.is_error = error is not None
        self.structured_content = None
        self.content = [_TextItem(error if error is not None else json.dumps(payload, default=str))]


class _ToolPage:
    def __init__(self, tools: list[Any]):
        self.tools = tools
        self.next_cursor = None


class _ToolInfo:
    def __init__(self, raw: dict[str, Any]):
        self.name = raw["name"]
        self.title = raw.get("title")
        self.description = raw.get("description")
        self.input_schema = raw.get("input_schema")
        self.annotations = None


# =============================================================================
# The session
# =============================================================================
class GrowwSession:
    """Stands in for rh_client.SharedSession, speaking Groww underneath."""

    broker = "groww"

    def __init__(self, tokens: GrowwTokens, account_number: str = ACCOUNT_NUMBER):
        self.tokens = tokens
        self.api = GrowwAPI(tokens)
        self.store = tokens.store
        self.account_number = account_number        # "GROWW", "GROWW2", ...: one per connected Groww login
        self._exchange: dict[str, str] = {}         # share -> the exchange it trades on (found by itself)

    # ---------------------------------------------------------------- lifecycle
    @asynccontextmanager
    async def use(self) -> AsyncIterator["GrowwSession"]:
        yield self

    async def close(self) -> None:
        await self.api.close()

    invalidate = close

    async def list_tools(self, **_: Any) -> _ToolPage:
        return _ToolPage([_ToolInfo(t) for t in TOOLS])

    def saved_tools(self) -> list[dict[str, Any]]:
        return TOOLS

    # ---------------------------------------------------------------- settings
    def _settings(self) -> dict[str, Any]:
        """Nothing to choose: NSE first (BSE when a share is only listed there, see
        _exchange_for) and delivery (CNC), which is what holding a share overnight needs."""
        return {"exchange": DEFAULT_EXCHANGE, "product": DEFAULT_PRODUCT}

    async def _exchange_for(self, symbol: str) -> str:
        """The exchange a share trades on: NSE when it is listed there, otherwise BSE.
        Found from the price feed and remembered. When Groww gives no prices at all the
        answer is NSE, where almost every share is listed."""
        symbol = str(symbol or "").strip().upper().split(":")[-1]
        if symbol in self._exchange:
            return self._exchange[symbol]
        for exchange in EXCHANGES:
            if (await self._last_prices(exchange, [symbol])).get(symbol):
                self._exchange[symbol] = exchange
                return exchange
        return DEFAULT_EXCHANGE

    # ---------------------------------------------------------------- dispatch
    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> GrowwResult:
        arguments = dict(arguments or {})
        if name in UNSUPPORTED:
            return GrowwResult(error=UNSUPPORTED[name])
        handler = getattr(self, f"_t_{name}", None)
        if handler is None:
            return GrowwResult(error=f"Groww has no tool named '{name}'.")
        try:
            return GrowwResult(await handler(arguments))
        except LoginRequired:
            raise
        except GrowwError as exc:
            return GrowwResult(error=str(exc))
        except Exception as exc:  # noqa: BLE001 - one failed call must not kill the page
            log.exception("Groww call %s failed", name)
            return GrowwResult(error=f"{type(exc).__name__}: {exc}")

    # ---------------------------------------------------------------- tools
    async def _t_get_accounts(self, _: dict[str, Any]) -> Any:
        return [{
            "account_number": self.account_number, "agentic_allowed": True, "type": "Groww trading account",
            "nickname": str(self.store.read().get("label") or "") or "Groww", "currency": "INR",
            "broker": "groww", "option_level": None,
        }]

    async def _t_get_portfolio(self, _: dict[str, Any]) -> Any:
        payload = await self.api.request("GET", "/v1/margins/detail/user", what="your balance")
        equity = payload.get("equity_margin_details") if isinstance(payload.get("equity_margin_details"), dict) else {}
        product = self._settings()["product"]
        available = _f(equity.get("mis_balance_available") if product == "MIS" else equity.get("cnc_balance_available"))
        cash = _f(payload.get("clear_cash"))
        return [{
            "account_number": self.account_number,
            "cash": cash,
            "buying_power": available if available is not None else cash,
            "margin_used": _f(payload.get("net_margin_used")),
            "collateral_available": _f(payload.get("collateral_available")),
            "brokerage_and_charges": _f(payload.get("brokerage_and_charges")),
            "currency": "INR",
        }]

    async def _t_get_equity_positions(self, arguments: dict[str, Any]) -> Any:
        nonzero = bool(arguments.get("nonzero"))
        holdings_payload, positions_payload = await asyncio.gather(
            self.api.request("GET", "/v1/holdings/user", what="your holdings"),
            self.api.request("GET", "/v1/positions/user", params={"segment": SEGMENT_CASH},
                             what="your positions"),
            return_exceptions=True,
        )
        for failure in (holdings_payload, positions_payload):
            if isinstance(failure, LoginRequired):
                raise failure
        if isinstance(holdings_payload, BaseException) and isinstance(positions_payload, BaseException):
            raise GrowwError(str(holdings_payload))      # both failed: say so instead of showing nothing

        rows: dict[str, dict[str, Any]] = {}
        if isinstance(holdings_payload, dict):
            for raw in holdings_payload.get("holdings") or []:
                if isinstance(raw, dict) and raw.get("trading_symbol"):
                    mapped = map_holding(raw)
                    rows[str(mapped["symbol"]).upper()] = mapped
        # intraday positions only for symbols that are not already a holding
        if isinstance(positions_payload, dict):
            for raw in positions_payload.get("positions") or []:
                if not isinstance(raw, dict) or not raw.get("trading_symbol"):
                    continue
                key = str(raw["trading_symbol"]).upper()
                if key not in rows:
                    rows[key] = map_position(raw)
        items = list(rows.values())
        if nonzero:
            items = [r for r in items if (r.get("quantity") or 0) != 0]
        return items

    async def _t_get_equity_quotes(self, arguments: dict[str, Any]) -> Any:
        raw_symbols = arguments.get("symbols") or arguments.get("symbol") or []
        if isinstance(raw_symbols, str):
            raw_symbols = [raw_symbols]
        symbols = [str(s).strip().upper().split(":")[-1] for s in raw_symbols if str(s).strip()][:50]
        if not symbols:
            return []
        exchange = self._settings()["exchange"]

        async def one(symbol: str) -> dict[str, Any] | None:
            try:
                payload = await self.api.request(
                    "GET", "/v1/live-data/quote", kind="live",
                    params={"exchange": exchange, "segment": SEGMENT_CASH, "trading_symbol": symbol},
                    what=f"the {symbol} quote")
            except LoginRequired:
                raise
            except GrowwError as exc:
                log.info("No Groww quote for %s: %s", symbol, exc)
                return None
            return map_quote(symbol, payload)

        found = await asyncio.gather(*(one(s) for s in symbols), return_exceptions=True)
        quotes = []
        for item in found:
            if isinstance(item, BaseException):
                if isinstance(item, LoginRequired):
                    raise item
                continue
            if item and item.get("last_trade_price"):
                quotes.append(item)
        # Whatever the full quote did not give (a share listed only on the other exchange, a
        # refused or throttled request): ask for the last prices in one request, this exchange
        # first, then the other one. A holding without a price would count as nothing.
        have = {q["symbol"] for q in quotes}
        for where in (exchange, *(e for e in EXCHANGES if e != exchange)):
            missing = [s for s in symbols if s not in have]
            if not missing:
                break
            for symbol, price in (await self._last_prices(where, missing)).items():
                have.add(symbol)
                self._exchange[symbol] = where
                quotes.append({"symbol": symbol, "last_trade_price": price, "last_price": price, "exchange": where})
        missing = [s for s in symbols if s not in have]
        if missing:
            log.warning("Groww gave no price for %s", ", ".join(missing[:20]))
        return quotes

    async def _last_prices(self, exchange: str, symbols: list[str]) -> dict[str, float]:
        """The last traded price of up to 50 shares in one request ({} when Groww refuses)."""
        try:
            payload = await self.api.request(
                "GET", "/v1/live-data/ltp", kind="live",
                params={"segment": SEGMENT_CASH, "exchange_symbols": ",".join(f"{exchange}_{s}" for s in symbols[:50])},
                what="the last prices")
        except LoginRequired:
            raise
        except GrowwError as exc:
            log.info("No Groww last prices on %s: %s", exchange, exc)
            return {}
        prices: dict[str, float] = {}
        prefix = f"{exchange}_"
        for key, value in (payload or {}).items():
            name = str(key).upper()
            symbol = name[len(prefix):] if name.startswith(prefix) else name
            price = _f(value.get("ltp") if isinstance(value, dict) else value)
            if price and symbol in symbols:
                prices[symbol] = price
        return prices

    async def _t_get_equity_orders(self, arguments: dict[str, Any]) -> Any:
        order_id = str(arguments.get("order_id") or "").strip()
        if order_id:
            payload = await self.api.request("GET", f"/v1/order/detail/{order_id}",
                                             params={"segment": SEGMENT_CASH}, what=f"order {order_id}")
            row = payload if payload.get("groww_order_id") else (payload.get("order") or {})
            return [map_order(row, self.account_number)] if row else []
        payload = await self.api.request("GET", "/v1/order/list",
                                         params={"segment": SEGMENT_CASH, "page": 0, "page_size": 100},
                                         what="your orders")
        rows = payload.get("order_list") or payload.get("items") or []
        items = [map_order(r, self.account_number) for r in rows if isinstance(r, dict)]
        if str(arguments.get("state_group") or "").lower() == "open":
            items = [o for o in items if str(o.get("groww_status") or "").upper() in OPEN_STATES]
        return items

    async def _t_get_equity_order_trades(self, arguments: dict[str, Any]) -> Any:
        order_id = str(arguments.get("order_id") or "").strip()
        if not order_id:
            raise GrowwError("order_id is required")
        payload = await self.api.request("GET", f"/v1/order/trades/{order_id}",
                                         params={"segment": SEGMENT_CASH, "page": 0, "page_size": 50},
                                         what=f"the fills of order {order_id}")
        return payload.get("trade_list") or []

    async def _t_search(self, arguments: dict[str, Any]) -> Any:
        symbol = str(arguments.get("query") or "").strip().upper().split(":")[-1]
        if not symbol:
            return []
        found = []
        for exchange in EXCHANGES:
            try:
                payload = await self.api.request(
                    "GET", "/v1/live-data/ltp", kind="live",
                    params={"segment": SEGMENT_CASH, "exchange_symbols": f"{exchange}_{symbol}"},
                    what=f"the price of {symbol}")
            except LoginRequired:
                raise
            except GrowwError:
                continue
            price = None
            for key, value in (payload or {}).items():
                if str(key).upper().endswith(symbol):
                    price = _f(value)
            if price:
                found.append({"symbol": symbol, "name": symbol, "tradable": True, "type": "equity",
                              "exchange": exchange, "last_trade_price": price})
                break
        return found

    # ---------------------------------------------------------------- orders
    def _order_body(self, arguments: dict[str, Any]) -> dict[str, Any]:
        info = self._settings()
        symbol = str(arguments.get("symbol") or "").strip().upper().split(":")[-1]
        if not symbol:
            raise GrowwError("symbol is required")
        side = str(arguments.get("side") or "").strip().lower()
        if side not in ("buy", "sell"):
            raise GrowwError("side must be buy or sell")
        quantity = _f(arguments.get("quantity"))
        if not quantity or quantity <= 0:
            raise GrowwError("quantity must be more than 0")
        if abs(quantity - round(quantity)) > 1e-9:
            raise GrowwError("Groww trades whole shares only, so the quantity must be a whole number")
        kind = str(arguments.get("type") or arguments.get("order_type") or "market").strip().lower()
        groww_type = ORDER_TYPE_TO_GROWW.get(kind)
        if not groww_type:
            raise GrowwError(f"Groww does not support the order type '{kind}'")
        limit_price = _f(arguments.get("limit_price") or arguments.get("price"))
        stop_price = _f(arguments.get("stop_price") or arguments.get("trigger_price"))
        if groww_type in ("LIMIT", "SL") and not limit_price:
            raise GrowwError(f"a {kind} order needs a limit price")
        if groww_type in ("SL", "SL_M") and not stop_price:
            raise GrowwError(f"a {kind} order needs a stop (trigger) price")
        body: dict[str, Any] = {
            "trading_symbol": symbol,
            "quantity": int(round(quantity)),
            "validity": "DAY",                                   # Groww supports DAY only
            "exchange": str(arguments.get("exchange") or info["exchange"]).upper(),
            "segment": SEGMENT_CASH,
            "product": str(arguments.get("product") or info["product"]).upper(),
            "order_type": groww_type,
            "transaction_type": side.upper(),
        }
        if limit_price is not None and groww_type in ("LIMIT", "SL"):
            body["price"] = round(limit_price, 2)
        if stop_price is not None and groww_type in ("SL", "SL_M"):
            body["trigger_price"] = round(stop_price, 2)
        return body

    async def _t_review_equity_order(self, arguments: dict[str, Any]) -> Any:
        if not arguments.get("exchange"):           # NSE or BSE: found by itself, nothing to choose
            arguments = {**arguments, "exchange": await self._exchange_for(arguments.get("symbol"))}
        body = self._order_body(arguments)
        order = {k: body[k] for k in ("trading_symbol", "quantity", "exchange", "segment", "product",
                                      "order_type", "transaction_type") if k in body}
        if "price" in body:
            order["price"] = body["price"]
        payload = await self.api.request("POST", "/v1/margins/detail/orders", kind="other",
                                         params={"segment": SEGMENT_CASH}, json_body=[order],
                                         what="the margin for this order")
        return {"review": {"order": order, "margin": payload,
                           "total_requirement": _f(payload.get("total_requirement")),
                           "brokerage_and_charges": _f(payload.get("brokerage_and_charges")),
                           "currency": "INR"}}

    async def _t_place_equity_order(self, arguments: dict[str, Any]) -> Any:
        if not arguments.get("exchange"):           # NSE or BSE: found by itself, nothing to choose
            arguments = {**arguments, "exchange": await self._exchange_for(arguments.get("symbol"))}
        body = self._order_body(arguments)
        body["order_reference_id"] = reference_id(arguments.get("ref_id"))
        payload = await self.api.request("POST", "/v1/order/create", kind="order", json_body=body,
                                         what="placing the order")
        order_id = payload.get("groww_order_id")
        if not order_id:
            raise GrowwError("Groww accepted the request but did not return an order id")
        order = map_order({**body, **payload, "price": body.get("price"), "quantity": body["quantity"]}, self.account_number)
        order.update(id=str(order_id), ref_id=body["order_reference_id"], remark=payload.get("remark"))
        if not order.get("state"):
            order["state"] = "queued"
        return {"order": order}

    async def _t_cancel_equity_order(self, arguments: dict[str, Any]) -> Any:
        order_id = str(arguments.get("order_id") or "").strip()
        if not order_id:
            raise GrowwError("order_id is required")
        payload = await self.api.request("POST", "/v1/order/cancel", kind="order",
                                         json_body={"segment": SEGMENT_CASH, "groww_order_id": order_id},
                                         what=f"cancelling order {order_id}")
        return {"cancelled": {"id": order_id, "order_status": payload.get("order_status")}}


# =============================================================================
# Connecting / disconnecting (used by the dashboard)
# =============================================================================
MODES = ("token", "approval", "totp")


async def connect(*, mode: str, api_key: str, api_secret: str = "", totp_secret: str = "",
                  access_token: str = "", label: str = "", store: AuthStore | None = None, **_old: Any) -> dict[str, Any]:
    """Save what was entered, then prove it works by reading the account. Raises if it does not."""
    mode = str(mode or "").lower()
    if mode not in MODES:
        mode = "approval"
    api_key = str(api_key or "").strip()
    access_token = str(access_token or "").strip()

    if mode == "token":
        if len(access_token) < 20:
            raise GrowwError("Paste the access token from the Trading APIs page in your Groww profile")
    else:
        if len(api_key) < 8:
            raise GrowwError("Enter the API key from your Groww Trading APIs page")
        if mode == "approval" and len(str(api_secret or "").strip()) < 8:
            raise GrowwError("Enter the API secret that belongs to this key")
        if mode == "totp" and len(re.sub(r"[\s-]", "", str(totp_secret or ""))) < 8:
            raise GrowwError("Enter the TOTP secret shown when you created the key")

    store = store or AuthStore()
    previous = store.read()
    saved: dict[str, Any] = {
        "mode": mode,
        "api_key": api_key,
        "api_secret": str(api_secret or "").strip() if mode == "approval" else "",
        "totp_secret": re.sub(r"[\s-]", "", str(totp_secret or "")) if mode == "totp" else "",
        "label": str(label or "").strip()[:40] or str(previous.get("label") or ""),
        "connected_at": time.time(),
    }
    if mode == "token":
        expires_at = jwt_expiry(access_token) or next_daily_reset()
        saved.update(token=access_token, expires_at=expires_at, obtained_at=time.time(), api_key="")
    store.write(saved)

    log.info("Connecting Groww: %s flow", mode)
    tokens = GrowwTokens(store)
    api = GrowwAPI(tokens)
    try:
        if mode != "token":
            await tokens.force_refresh()
        # One real read, so a key that is saved is a key that works.
        await api.request("GET", "/v1/margins/detail/user", what="your balance")
    except BaseException as exc:
        if previous:                                   # keep whatever was working before
            store.write(previous)
        else:
            store.clear()
        log.warning("Groww connect failed (%s flow): %s", mode, exc)
        raise
    finally:
        await api.close()

    expiry = store.expires_at()
    log.info("Groww connected: %s flow, token good until %s", mode,
             time.strftime("%Y-%m-%d %H:%M", time.localtime(expiry)) if expiry else "unknown")
    return store.public()


async def check(store: AuthStore | None = None) -> dict[str, Any]:
    """Token info for the dashboard, renewing it when it is about to expire."""
    store = store or AuthStore()
    data = store.read()
    if not connected(data):
        return {"logged_in": False, "connected": False}
    expires_at = store.expires_at()
    return {
        "logged_in": bool(data.get("token")),
        "connected": True,
        "has_refresh_token": True,              # the API key is the refresh token here
        "token_expires_at": expires_at,
        "token_expires_in": None if expires_at is None else int(expires_at - time.time()),
        "logged_in_at": data.get("connected_at"),
        "last_refresh_at": data.get("obtained_at"),
        "server_url": API_BASE,
        **store.public(),
    }
