"""
Robinhood, second way in: sign in with the Robinhood email and password.

The first way (app/brokers/robinhood.py) is Robinhood's Agentic Trading server: OAuth in the
browser, then MCP. This file is the other way: the same private REST API the Robinhood website
and the `robin_stocks` library use. It needs no return address, so it connects in one step from
the hosted site, and it trades the person's ordinary brokerage account.

What is here

    sign_in()        the sign-in itself, including Robinhood's device verification
                     (approve in the app, or a code by SMS / email / authenticator)
    LoginTokens      keeps the session alive: renews the access token with the refresh
                     token, early, and survives a failed renewal
    RobinhoodAPI     the REST calls: one connection pool per person, rate limit, retries
                     for reads only, never for an order
    LoginSession     answers the same tool names as Robinhood's MCP server
                     (get_accounts, get_portfolio, place_equity_order ...), so the order
                     engine, the tracker and the dashboard work unchanged

How it differs from the test script it grew out of (robin_stocks behind one Flask app)

  * robin_stocks keeps ONE login for the whole process and saves it in ~/.tokens. On a site
    with several people the last one to sign in would trade for everybody, and a second
    person could be handed the first person's saved session. Here every person has an own
    client, an own token file and an own device id. Nothing is shared.
  * The password is used for the sign-in and then forgotten. It is never written to disk
    and never logged. Only Robinhood's tokens are kept, exactly like the first way.
  * A robin_stocks session simply stops after `expiresIn` (a day). Here the token is renewed
    long before it runs out, a renewal that fails for a network reason is retried, and a
    request that is answered 401 renews once and carries on.
  * robin_stocks waits for the SMS code with input() and blocks. Here the sign-in is a task
    that tells the dashboard what it is waiting for.

The login is stored in its own file, storage/data/users/<id>/robinhood_login_auth.json, so a
person can have this connection and the Agentic one at the same time (robinhood_both.py
puts the two side by side).

This is not an official Robinhood API. Robinhood can change it without notice; when that
happens the calls fail with a clear message rather than doing something else.
"""

from __future__ import annotations

import asyncio
import hashlib
import datetime as dt
import json
import logging
import os
import re
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Iterable

import httpx2

from app.brokers.robinhood import AuthStore, LoginRequired

log = logging.getLogger("rh_login")

METHOD = "login"                       # value of "method" in robinhood_auth.json
METHOD_LABEL = "Email and password"

API_BASE = (os.getenv("ROBINHOOD_API_BASE") or "https://api.robinhood.com").rstrip("/")
# The public client id of Robinhood's own web app (the one robin_stocks uses).
CLIENT_ID = (os.getenv("ROBINHOOD_LOGIN_CLIENT_ID") or "c82SH0WZOsabOXGP2sxqcj34FxkvfnWRZBKlBjFS").strip()
API_VERSION = (os.getenv("ROBINHOOD_API_VERSION") or "1.431.4").strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


# How long a new access token should live. A day is what the sign-in was tested with.
TOKEN_SECONDS = max(3600, _env_int("ROBINHOOD_LOGIN_TOKEN_SECONDS", 86400))
# Set ROBINHOOD_LOGIN_ENABLED=false to switch this way of connecting off for everyone.
ENABLED = (os.getenv("ROBINHOOD_LOGIN_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off"))

REFRESH_MARGIN_SECONDS = 300           # a request never goes out with less than this left
EARLY_REFRESH_SECONDS = 6 * 3600       # the keep-alive renews this long before the end
REJECTED_RETRY_SECONDS = 3600          # after Robinhood refused a renewal, ask again this often
SIGN_IN_TIMEOUT_SECONDS = 600          # the whole sign-in, verification included
APPROVAL_TIMEOUT_SECONDS = 300         # waiting for "approve" in the Robinhood app
IDLE_CHECK_SECONDS = 15                # before an order: check the session if idle this long

HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=1",
    "X-Robinhood-API-Version": API_VERSION,
    "User-Agent": "*",
}

OPEN_STATES = {"new", "queued", "unconfirmed", "confirmed", "partially_filled", "pending_cancel"}
MARKET_HOURS = ("regular_hours", "extended_hours", "all_day_hours")


class RobinhoodError(RuntimeError):
    """Robinhood refused a request, or sent something this file does not understand."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class SignInError(RobinhoodError):
    """The sign-in did not finish. The message is written for the person signing in."""


def login_store(user_id: int | None = None) -> AuthStore:
    """This connection's own login file (robinhood_login_auth.json). The Agentic connection
    keeps robinhood_auth.json, so both can be connected at the same time."""
    from app.models import accounts

    return AuthStore(accounts.robinhood_login_file(user_id))


def uses_login(data: dict[str, Any] | None) -> bool:
    """True when this saved Robinhood login came from the email + password sign-in."""
    return str((data or {}).get("method") or "").lower() == METHOD


def new_device_token() -> str:
    """A random device id in the shape Robinhood's own web app sends (a UUID)."""
    return str(uuid.UUID(bytes=secrets.token_bytes(16), version=4))


def user_key(username: str) -> str:
    """A fingerprint of the Robinhood email: enough to see that a sign-in is for a login that is
    already connected, without storing the email itself."""
    return hashlib.sha256(f"profitbridge:{str(username or '').strip().lower()}".encode("utf-8")).hexdigest()[:32]


def mask_username(value: str) -> str:
    """na•••@gmail.com : enough to recognise the account, not enough to copy it."""
    value = str(value or "").strip()
    if not value:
        return ""
    if "@" in value:
        name, _, domain = value.partition("@")
        return f"{name[:2]}{'•' * 3}@{domain}"
    return f"{value[:2]}{'•' * 3}{value[-2:] if len(value) > 5 else ''}"


def _snippet(response: "httpx2.Response", limit: int = 300) -> str:
    try:
        text = " ".join((response.text or "").split())
    except Exception:  # noqa: BLE001
        return "(no body)"
    return (text[:limit] + "…") if len(text) > limit else (text or "(empty body)")


def _body(response: "httpx2.Response") -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _error_text(body: Any) -> str:
    """Robinhood's own words from an error answer, whatever shape it came in."""
    if isinstance(body, str):
        return body.strip()
    if isinstance(body, list):
        return "; ".join(t for t in (_error_text(item) for item in body) if t)
    if not isinstance(body, dict):
        return ""
    for key in ("detail", "error_description", "message", "non_field_errors", "error"):
        text = _error_text(body.get(key))
        if text:
            return text
    parts = []
    for key, value in body.items():            # field errors: {"quantity": ["Must be ..."]}
        text = _error_text(value) if isinstance(value, (list, str)) else ""
        if text:
            parts.append(f"{key}: {text}")
    return "; ".join(parts)


def _f(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def _last_segment(value: Any) -> str | None:
    if not value:
        return None
    return str(value).rstrip("/").rsplit("/", 1)[-1] or None


def round_price(price: float) -> float:
    """The precision Robinhood accepts for a price (same rule as robin_stocks)."""
    price = float(price)
    if price <= 1e-2:
        return round(price, 6)
    if price < 1:
        return round(price, 4)
    return round(price, 2)


def _price_text(price: float) -> str:
    return f"{round_price(price):.6f}".rstrip("0").rstrip(".") if round_price(price) < 1 else f"{round_price(price):.2f}"


def _qty_text(quantity: float) -> str:
    if abs(quantity - round(quantity)) < 1e-9:
        return str(int(round(quantity)))
    return f"{quantity:.6f}".rstrip("0").rstrip(".")


def order_ref(ref: Any = None) -> str:
    """Robinhood wants a UUID. The same input always gives the same UUID, so a repeated
    request cannot become a second order."""
    text = str(ref or "").strip()
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"profitbridge:{text}")) if text else str(uuid.uuid4())


# =============================================================================
# Token manager  (same shape as robinhood.TokenManager and groww.GrowwTokens)
# =============================================================================
class LoginTokens:
    """Keeps one person's access token fresh.

    Robinhood gives a new refresh token with every renewal, so the new pair is written to
    disk (atomically) before anything else happens, and one lock makes sure two requests
    never renew at the same moment.
    """

    def __init__(self, store: AuthStore | None = None):
        self.store = store or login_store()
        self._lock = asyncio.Lock()
        self._rejected_at = 0.0

    # ---------------------------------------------------------------- helpers
    def _require(self) -> dict[str, Any]:
        data = self.store.read()
        if not uses_login(data) or not (data.get("tokens") or {}).get("access_token"):
            raise LoginRequired("Robinhood is not connected. Connect it on the Robinhood page.")
        return data

    def seconds_left(self) -> float | None:
        expires_at = self.store.expires_at()
        return None if expires_at is None else expires_at - time.time()

    def _early(self) -> float:
        """How long before the end the keep-alive renews: 6 hours, or a quarter of the
        token's life when that is shorter."""
        life = _f((self.store.read().get("tokens") or {}).get("expires_in")) or TOKEN_SECONDS
        return min(EARLY_REFRESH_SECONDS, life / 4)

    # ---------------------------------------------------------------- the three calls Bridge makes
    async def get_access_token(self) -> str:
        async with self._lock:
            data = self._require()
            left = self.seconds_left()
            if left is not None and left < REFRESH_MARGIN_SECONDS:
                try:
                    data = await self._refresh(data)
                except Exception as exc:  # noqa: BLE001 - the current token may still be good
                    if left <= 0:
                        if isinstance(exc, LoginRequired):
                            raise
                        raise RobinhoodError(f"Could not renew the Robinhood login: {exc}") from None
                    log.warning("Robinhood token renewal failed, using the current token while it lasts: %s", exc)
            return str(data["tokens"]["access_token"])

    async def force_refresh(self) -> str:
        async with self._lock:
            data = await self._refresh(self._require())
            return str(data["tokens"]["access_token"])

    async def token_after_refusal(self, refused: str) -> str:
        """A request was answered 401 with `refused`. Another request may already have renewed
        the token; only renew when the saved one is still the refused one."""
        async with self._lock:
            data = self._require()
            current = str(data["tokens"]["access_token"])
            if current != refused:
                return current
            data = await self._refresh(data)
            return str(data["tokens"]["access_token"])

    async def refresh_if_expiring(self, within_seconds: float) -> bool:
        """Called every few minutes by the bridge's keep-alive. True when it renewed."""
        async with self._lock:
            data = self._require()
            left = self.seconds_left()
            if left is not None and left > max(within_seconds, self._early()):
                return False
            if self._rejected_at and time.time() - self._rejected_at < REJECTED_RETRY_SECONDS and (left or 0) > 0:
                raise LoginRequired(self._rejected_message(left))
            await self._refresh(data)
            return True

    def _rejected_message(self, left: float | None) -> str:
        if left and left > 60:
            until = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + left))
            return ("Robinhood stopped renewing this login. It keeps working until "
                    f"{until}. Log in again on the Robinhood page before then.")
        return "The Robinhood login expired. Log in again on the Robinhood page."

    # ---------------------------------------------------------------- renewal
    async def _refresh(self, data: dict[str, Any]) -> dict[str, Any]:
        tokens = data.get("tokens") or {}
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise LoginRequired("The Robinhood login cannot be renewed. Log in again on the Robinhood page.")
        form = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": tokens.get("scope") or "internal",
            "client_id": CLIENT_ID,
            "expires_in": str(TOKEN_SECONDS),
            "device_token": data.get("device_token") or "",
        }
        started = time.monotonic()
        try:
            async with httpx2.AsyncClient(timeout=30, headers=HEADERS) as http:
                response = await http.post(f"{API_BASE}/oauth2/token/", data=form)
        except Exception as exc:  # noqa: BLE001
            raise RobinhoodError(f"Could not reach Robinhood ({type(exc).__name__})") from None
        took = int((time.monotonic() - started) * 1000)
        body = _body(response)

        if response.status_code in (400, 401, 403):
            # The refresh token is spent, revoked (password changed, device removed) or expired.
            self._rejected_at = time.time()
            log.error("Robinhood refused to renew the login (HTTP %s in %s ms): %s",
                      response.status_code, took, _error_text(body) or _snippet(response, 160))
            raise LoginRequired(self._rejected_message(self.seconds_left()))
        if response.status_code >= 400 or not isinstance(body, dict) or not body.get("access_token"):
            raise RobinhoodError(f"Robinhood answered HTTP {response.status_code} to the renewal: "
                                 f"{_snippet(response, 160)}", response.status_code)

        new_tokens = {k: body[k] for k in ("access_token", "refresh_token", "token_type", "expires_in", "scope")
                      if body.get(k) not in (None, "")}
        new_tokens.setdefault("refresh_token", refresh_token)      # kept when Robinhood sends no new one
        new_tokens.setdefault("token_type", tokens.get("token_type") or "Bearer")
        new_tokens.setdefault("expires_in", TOKEN_SECONDS)
        data["tokens"] = new_tokens
        data["obtained_at"] = time.time()
        self.store.write(data)                                     # on disk before anybody uses it
        self._rejected_at = 0.0
        log.info("Robinhood login renewed in %s ms (valid %ss)", took, new_tokens.get("expires_in", "?"))
        return data


# =============================================================================
# Low level REST calls
# =============================================================================
_NOT_SENT = (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)


class RobinhoodAPI:
    """Authenticated calls for one person.

    Reads (GET) are retried once: on a dropped connection with a new connection pool, on
    429 after the pause Robinhood asks for, on 401 after one token renewal.
    Writes (an order, a cancel) are sent once. The only repeat is when the connection could
    not even be opened, because then nothing reached Robinhood.
    """

    LIMITS = {"order": (4, 0.15), "other": (8, 0.05)}     # (calls at once, pause between starts)

    def __init__(self, tokens: LoginTokens):
        self.tokens = tokens
        self._client: httpx2.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._gates = {name: asyncio.Semaphore(size) for name, (size, _) in self.LIMITS.items()}
        self._last: dict[str, float] = {}
        self.last_ok = 0.0

    async def _http(self) -> httpx2.AsyncClient:
        async with self._lock:
            if self._client is None or getattr(self._client, "is_closed", False):
                self._client = httpx2.AsyncClient(
                    timeout=httpx2.Timeout(20, read=45), headers=HEADERS,
                    limits=httpx2.Limits(max_connections=10, max_keepalive_connections=5, keepalive_expiry=30))
            return self._client

    async def close(self) -> None:
        async with self._lock:
            client, self._client = self._client, None
        if client is not None:
            try:
                await client.aclose()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _url(path: str) -> str:
        return path if path.startswith(("http://", "https://")) else f"{API_BASE}{path}"

    async def _send(self, method: str, url: str, token: str, params: dict[str, Any] | None,
                    json_body: Any, kind: str) -> "httpx2.Response":
        gate = self._gates.get(kind, self._gates["other"])
        _, gap = self.LIMITS.get(kind, self.LIMITS["other"])
        headers = {"Authorization": f"Bearer {token}"}
        async with gate:
            wait = self._last.get(kind, 0.0) + gap - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last[kind] = time.monotonic()
            http = await self._http()
            return await http.request(method, url, params=params, json=json_body, headers=headers)

    async def request(self, method: str, path: str, *, params: dict[str, Any] | None = None,
                      json_body: Any = None, kind: str = "other", what: str = "") -> Any:
        method = method.upper()
        read_only = method == "GET"
        url = self._url(path)
        what = what or path
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")} or None
        token = await self.tokens.get_access_token()
        if not read_only:
            log.info("Robinhood %s %s %s", method, path, json.dumps(json_body, default=str)[:500] if json_body else "")
        else:
            log.debug("Robinhood GET %s %s", path, params or "")

        started = time.monotonic()
        response = None
        for attempt in (1, 2):
            try:
                response = await self._send(method, url, token, params, json_body, kind)
            except _NOT_SENT as exc:
                # The connection was never opened: nothing reached Robinhood, safe to repeat once.
                await self.close()
                if attempt == 1:
                    log.info("Robinhood %s %s: no connection (%s), trying once more", method, path, type(exc).__name__)
                    continue
                raise RobinhoodError(f"Could not reach Robinhood ({type(exc).__name__})") from None
            except Exception as exc:  # noqa: BLE001 - the request may or may not have arrived
                await self.close()             # a broken pool is thrown away, the next call opens a new one
                if read_only and attempt == 1:
                    log.info("Robinhood GET %s failed (%s), reconnecting", path, type(exc).__name__)
                    continue
                if not read_only:
                    log.warning("Robinhood %s %s: the connection broke after sending (%s)", method, path, type(exc).__name__)
                    raise RobinhoodError(
                        "The connection to Robinhood broke while sending. It is not known whether "
                        f"Robinhood received it ({type(exc).__name__}). Check the order list before trying again.") from None
                raise RobinhoodError(f"Could not reach Robinhood ({type(exc).__name__}): {exc}") from None

            if response.status_code == 401 and attempt == 1:
                # Refused before anything was done, so repeating is safe for an order too.
                log.info("Robinhood answered 401 on %s %s, renewing the login", method, path)
                token = await self.tokens.token_after_refusal(token)
                continue
            if response.status_code == 429 and read_only and attempt == 1:
                pause = min(_f(response.headers.get("retry-after")) or 2.0, 8.0)
                log.info("Robinhood asked to slow down on GET %s, waiting %.1f s", path, pause)
                await asyncio.sleep(pause)
                continue
            break

        assert response is not None
        took = int((time.monotonic() - started) * 1000)
        level = logging.WARNING if response.status_code >= 400 else (logging.DEBUG if read_only else logging.INFO)
        log.log(level, "Robinhood %s %s -> HTTP %s in %s ms", method, path, response.status_code, took)

        if response.status_code == 401:
            raise LoginRequired("Robinhood rejected the login. Log in again on the Robinhood page.")
        body = _body(response)
        if response.status_code >= 400:
            message = _error_text(body) or _snippet(response, 200)
            if response.status_code == 429:
                message = f"Robinhood is asking to slow down. Try again in a moment. ({message})"
            log.warning("Robinhood refused %s (HTTP %s): %s", what, response.status_code, _snippet(response))
            raise RobinhoodError(message, response.status_code)
        self.last_ok = time.time()
        return body if body is not None else {}

    async def pages(self, path: str, *, params: dict[str, Any] | None = None, max_pages: int = 5,
                    what: str = "") -> list[dict[str, Any]]:
        """Every row of a paginated list ({"results": [...], "next": url})."""
        rows: list[dict[str, Any]] = []
        url: str | None = path
        for _ in range(max_pages):
            body = await self.request("GET", url, params=params, what=what)
            params = None                       # `next` already carries the query
            if isinstance(body, dict):
                rows.extend(r for r in (body.get("results") or []) if isinstance(r, dict))
                url = body.get("next")
                if url and not str(url).startswith(API_BASE + "/"):
                    url = None                  # the token only ever goes to Robinhood's API host
            else:
                url = None
            if not url:
                break
        return rows

    async def check_before_write(self) -> None:
        """Before an order: if the session has been idle, make one cheap read first, so an
        expired token or a dead connection is found (and repaired) before the order is sent,
        not during it."""
        if time.time() - self.last_ok > IDLE_CHECK_SECONDS:
            await self.request("GET", "/user/", what="the session check")


# =============================================================================
# The tools this session answers  (same names Robinhood's MCP server uses)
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
_ORDER_FIELDS = {**_ACCOUNT, "symbol": _STRING, "side": _STRING, "type": _STRING, "quantity": _NUMBER,
                 "limit_price": _NUMBER, "stop_price": _NUMBER, "time_in_force": _STRING, "market_hours": _STRING}
_OPTION_FIELDS = {**_ACCOUNT, "legs": {"type": "array", "items": {"type": "object"}}, "type": _STRING,
                  "quantity": _NUMBER, "price": _NUMBER, "stop_price": _NUMBER, "time_in_force": _STRING,
                  "market_hours": _STRING}

TOOLS: list[dict[str, Any]] = [
    _tool("get_accounts", "Accounts", "Your Robinhood brokerage accounts.", {}),
    _tool("get_portfolio", "Portfolio", "Account value, cash and buying power.", dict(_ACCOUNT), ["account_number"]),
    _tool("get_equity_positions", "Stock positions", "The stocks you hold.",
          {**_ACCOUNT, "nonzero": {"type": ["boolean", "null"]}}, ["account_number"]),
    _tool("get_equity_quotes", "Quotes", "Live stock quotes.",
          {"symbols": {"type": "array", "items": _STRING}}, ["symbols"]),
    _tool("get_equity_orders", "Stock orders", "Your stock orders, newest first, or one order by id.",
          {**_ACCOUNT, "order_id": _STRING, "state_group": _STRING, "symbol": _STRING, "created_at_gte": _STRING},
          ["account_number"]),
    _tool("search", "Search", "Find a stock or ETF by ticker or name.",
          {"query": _STRING, "limit": {"type": "integer"}}, ["query"]),
    _tool("review_equity_order", "Check a stock order",
          "Price the order and compare it with your buying power or shares. Nothing is placed.",
          dict(_ORDER_FIELDS), ["account_number", "symbol", "side", "type", "quantity"]),
    _tool("place_equity_order", "Place a stock order", "Place a real stock order with real money.",
          {**_ORDER_FIELDS, "ref_id": _STRING}, ["account_number", "symbol", "side", "type", "quantity"],
          read_only=False),
    _tool("cancel_equity_order", "Cancel a stock order", "Cancel a stock order that is still open.",
          {**_ACCOUNT, "order_id": _STRING}, ["order_id"], read_only=False),
    _tool("get_option_positions", "Option positions", "The option contracts you hold.",
          {**_ACCOUNT, "nonzero": {"type": ["boolean", "null"]}}, ["account_number"]),
    _tool("get_option_orders", "Option orders", "Your option orders, newest first, or one order by id.",
          {**_ACCOUNT, "order_id": _STRING, "state_group": _STRING, "created_at_gte": _STRING}, ["account_number"]),
    _tool("get_option_instruments", "Option contracts", "Find option contracts of one underlying.",
          {"chain_symbol": _STRING, "expiration_dates": _STRING, "strike_price": _STRING, "type": _STRING,
           "state": _STRING, "tradability": _STRING, "ids": _STRING}),
    _tool("review_option_order", "Check an option order",
          "Compare the order with your buying power. Nothing is placed.",
          dict(_OPTION_FIELDS), ["account_number", "legs", "type", "quantity"]),
    _tool("place_option_order", "Place an option order", "Place a real single-leg option order (limit orders).",
          {**_OPTION_FIELDS, "ref_id": _STRING}, ["account_number", "legs", "type", "quantity"], read_only=False),
    _tool("cancel_option_order", "Cancel an option order", "Cancel an option order that is still open.",
          {**_ACCOUNT, "order_id": _STRING}, ["order_id"], read_only=False),
]

_ONLY_AGENTIC = "is only available with the Robinhood Agentic connection."
UNSUPPORTED = {
    "get_trade_approvals": f"Trade approvals belong to Robinhood Agentic Trading. This list {_ONLY_AGENTIC}",
    "get_trade_approval_setting": f"Trade approvals belong to Robinhood Agentic Trading. This setting {_ONLY_AGENTIC}",
    "get_realized_pnl": "Robinhood's realized profit list " + _ONLY_AGENTIC
                        + " ProfitBridge works realized profit out from your own filled orders.",
    "get_pnl_trade_history": "Robinhood's closed-trade list " + _ONLY_AGENTIC
                             + " ProfitBridge works closed trades out from your own filled orders.",
}


# ----------------------------------------------------------------------------- result objects (look like an MCP CallToolResult)
class _TextItem:
    type = "text"

    def __init__(self, text: str):
        self.text = text


class LoginResult:
    """What robinhood.result_to_dict() expects: .is_error, .content, .structured_content."""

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


# Stocks are the same for everybody, so what we learn about them is shared by every session.
_instruments_by_symbol: dict[str, dict[str, Any]] = {}
_instruments_by_id: dict[str, dict[str, Any]] = {}
_option_instruments: dict[str, dict[str, Any]] = {}


def _remember_instrument(row: dict[str, Any]) -> dict[str, Any]:
    if row.get("id"):
        _instruments_by_id[str(row["id"])] = row
    if row.get("symbol"):
        _instruments_by_symbol[str(row["symbol"]).upper()] = row
    return row


ORDER_KEEP = ("id", "ref_id", "state", "side", "type", "trigger", "time_in_force", "quantity", "price", "stop_price",
              "cumulative_quantity", "average_price", "fees", "reject_reason", "response_category", "created_at",
              "updated_at", "last_transaction_at", "extended_hours", "market_hours", "instrument_id",
              "pending_cancel_open_agent", "last_trail_price", "trailing_peg")


# =============================================================================
# The session
# =============================================================================
class LoginSession:
    """Stands in for robinhood.SharedSession, speaking Robinhood's REST API underneath."""

    broker = "robinhood"
    method = METHOD

    def __init__(self, tokens: LoginTokens):
        self.tokens = tokens
        self.api = RobinhoodAPI(tokens)
        self.store = tokens.store
        self._accounts: dict[str, Any] = {"at": 0.0, "rows": []}

    # ---------------------------------------------------------------- lifecycle
    @asynccontextmanager
    async def use(self) -> AsyncIterator["LoginSession"]:
        yield self

    async def close(self) -> None:
        await self.api.close()

    invalidate = close

    async def list_tools(self, **_: Any) -> _ToolPage:
        return _ToolPage([_ToolInfo(t) for t in TOOLS])

    def saved_tools(self) -> list[dict[str, Any]]:
        return TOOLS

    # ---------------------------------------------------------------- dispatch
    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> LoginResult:
        arguments = dict(arguments or {})
        if name in UNSUPPORTED:
            return LoginResult(error=UNSUPPORTED[name])
        handler = getattr(self, f"_t_{name}", None)
        if handler is None:
            return LoginResult(error=f"'{name}' is not available with the email and password connection.")
        try:
            return LoginResult(await handler(arguments))
        except LoginRequired:
            raise
        except RobinhoodError as exc:
            return LoginResult(error=str(exc))
        except Exception as exc:  # noqa: BLE001 - one failed call must not kill the page
            log.exception("Robinhood call %s failed", name)
            return LoginResult(error=f"{type(exc).__name__}: {exc}")

    # ---------------------------------------------------------------- lookups shared by the tools
    async def _account_rows(self, refresh: bool = False) -> list[dict[str, Any]]:
        if not refresh and self._accounts["rows"] and time.time() - self._accounts["at"] < 300:
            return self._accounts["rows"]
        rows = await self.api.pages("/accounts/", params={"default_to_all_accounts": "true"}, what="your accounts")
        if not rows:                               # older answer shape: only the default account
            rows = await self.api.pages("/accounts/", what="your accounts")
        self._accounts.update(at=time.time(), rows=rows)
        return rows

    async def _account(self, number: str) -> dict[str, Any]:
        number = str(number or "").strip()
        for refresh in (False, True):
            for row in await self._account_rows(refresh):
                if str(row.get("account_number")) == number:
                    return row
        raise RobinhoodError(f"Robinhood has no account ...{number[-4:]} for this login.")

    @staticmethod
    def default_account(rows: list[dict[str, Any]]) -> str | None:
        """The account orders go to unless another is chosen in Settings: the ordinary
        individual account when there is one, otherwise the first one Robinhood lists."""
        live = [r for r in rows if r.get("account_number") and not r.get("deactivated")]
        for row in live:
            if str(row.get("brokerage_account_type") or "individual").lower() == "individual":
                return str(row["account_number"])
        return str(live[0]["account_number"]) if live else None

    async def _instrument(self, symbol: str) -> dict[str, Any]:
        symbol = str(symbol or "").strip().upper().split(":")[-1]
        if not symbol:
            raise RobinhoodError("symbol is required")
        found = _instruments_by_symbol.get(symbol)
        if found:
            return found
        body = await self.api.request("GET", "/instruments/", params={"symbol": symbol}, what=f"the stock {symbol}")
        rows = [r for r in (body.get("results") or []) if isinstance(r, dict)] if isinstance(body, dict) else []
        if not rows:
            raise RobinhoodError(f"Robinhood has no stock called {symbol}.")
        active = [r for r in rows if str(r.get("state") or "active").lower() == "active"]
        return _remember_instrument((active or rows)[0])

    async def _symbol_of(self, instrument_id: str | None) -> str | None:
        if not instrument_id:
            return None
        found = _instruments_by_id.get(str(instrument_id))
        if not found:
            try:
                body = await self.api.request("GET", f"/instruments/{instrument_id}/", what="a stock's name")
            except RobinhoodError:
                return None
            found = _remember_instrument(body) if isinstance(body, dict) else None
        return str(found["symbol"]).upper() if found and found.get("symbol") else None

    async def _option_instrument(self, option_id: str) -> dict[str, Any] | None:
        option_id = str(option_id or "")
        if not option_id:
            return None
        found = _option_instruments.get(option_id)
        if found is None:
            try:
                body = await self.api.request("GET", f"/options/instruments/{option_id}/", what="an option contract")
            except RobinhoodError:
                return None
            if isinstance(body, dict) and body.get("id"):
                found = _option_instruments[option_id] = body
        return found

    async def _quote_rows(self, symbols: list[str]) -> list[dict[str, Any]]:
        if not symbols:
            return []
        try:
            body = await self.api.request("GET", "/quotes/", params={"symbols": ",".join(symbols)},
                                          what=f"quotes for {', '.join(symbols[:5])}")
        except RobinhoodError:
            if len(symbols) == 1:
                return []
            # One unknown symbol makes Robinhood refuse the whole list: ask one by one.
            found = await asyncio.gather(*(self._quote_rows([s]) for s in symbols), return_exceptions=True)
            for item in found:
                if isinstance(item, LoginRequired):
                    raise item
            return [row for item in found if isinstance(item, list) for row in item]
        rows = body.get("results") if isinstance(body, dict) else None
        if rows is None and isinstance(body, dict) and body.get("symbol"):
            rows = [body]
        return [r for r in (rows or []) if isinstance(r, dict) and r.get("symbol")]

    # ---------------------------------------------------------------- read tools
    async def _t_get_accounts(self, _: dict[str, Any]) -> Any:
        rows = await self._account_rows(refresh=True)
        chosen = self.default_account(rows)
        return [{
            "account_number": str(row.get("account_number")),
            # With this connection every account can trade. Exactly one is marked, so the rest
            # of the app has one trading account; another one is chosen in Settings.
            "agentic_allowed": str(row.get("account_number")) == chosen,
            "type": row.get("brokerage_account_type") or row.get("type"),
            "account_type": row.get("type"),
            "nickname": row.get("nickname") or None,
            "option_level": row.get("option_level") or None,
            "state": row.get("state"),
            "deactivated": bool(row.get("deactivated")),
            "connection": METHOD_LABEL,
        } for row in rows if row.get("account_number")]

    async def _t_get_portfolio(self, arguments: dict[str, Any]) -> Any:
        number = str(arguments.get("account_number") or "").strip()
        if not number:
            number = self.default_account(await self._account_rows()) or ""
        account, folio = await asyncio.gather(
            self.api.request("GET", f"/accounts/{number}/", what="your account"),
            self.api.request("GET", f"/portfolios/{number}/", what="your portfolio"),
            return_exceptions=True)
        for part in (account, folio):
            if isinstance(part, LoginRequired):
                raise part
        if isinstance(account, BaseException) and isinstance(folio, BaseException):
            raise RobinhoodError(str(account))
        account = account if isinstance(account, dict) else {}
        folio = folio if isinstance(folio, dict) else {}
        margin = account.get("margin_balances") if isinstance(account.get("margin_balances"), dict) else {}
        cash = _f(account.get("portfolio_cash"))
        if cash is None:
            cash = _f(account.get("cash"))
        buying_power = _f(account.get("buying_power"))
        if buying_power is None:
            buying_power = _f(margin.get("unallocated_margin_cash")) or _f(account.get("cash_available_for_withdrawal"))
        value = _f(folio.get("extended_hours_equity")) or _f(folio.get("equity"))
        return [{
            "account_number": number,
            "total_value": value,
            "market_value": _f(folio.get("extended_hours_market_value")) or _f(folio.get("market_value")),
            "cash": cash,
            "buying_power": buying_power,
            "withdrawable_amount": _f(folio.get("withdrawable_amount")) or _f(account.get("cash_available_for_withdrawal")),
            "cash_held_for_orders": _f(account.get("cash_held_for_orders")),
            "previous_close_value": _f(folio.get("adjusted_equity_previous_close")) or _f(folio.get("equity_previous_close")),
            "account_type": account.get("type"),
            "currency": "USD",
        }]

    async def _t_get_equity_positions(self, arguments: dict[str, Any]) -> Any:
        number = str(arguments.get("account_number") or "").strip()
        params: dict[str, Any] = {"account_number": number}
        if arguments.get("nonzero") is not False:
            params["nonzero"] = "true"
        rows = await self.api.pages("/positions/", params=params, what="your positions")

        async def one(row: dict[str, Any]) -> dict[str, Any] | None:
            instrument_id = row.get("instrument_id") or _last_segment(row.get("instrument"))
            symbol = row.get("symbol") or await self._symbol_of(instrument_id)
            if not symbol:
                return None
            quantity = _f(row.get("quantity")) or 0.0
            held = (_f(row.get("shares_held_for_sells")) or 0.0) + (_f(row.get("shares_held_for_options_collateral")) or 0.0)
            free = max(quantity - held, 0.0)
            return {
                "symbol": str(symbol).upper(),
                "quantity": quantity,
                "average_buy_price": _f(row.get("average_buy_price")),
                "shares_available_for_sells": free,
                "shares_held_for_sells": _f(row.get("shares_held_for_sells")),
                "shares_held_for_buys": _f(row.get("shares_held_for_buys")),
                "instrument_id": instrument_id,
                "account_number": number,
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
            }

        found = await asyncio.gather(*(one(r) for r in rows), return_exceptions=True)
        for item in found:
            if isinstance(item, LoginRequired):
                raise item
        items = [item for item in found if isinstance(item, dict)]
        if arguments.get("nonzero") is not False:
            items = [r for r in items if (r.get("quantity") or 0) != 0]
        return items

    async def _t_get_equity_quotes(self, arguments: dict[str, Any]) -> Any:
        raw = arguments.get("symbols") or arguments.get("symbol") or []
        if isinstance(raw, str):
            raw = [raw]
        symbols = list(dict.fromkeys(str(s).strip().upper().split(":")[-1] for s in raw if str(s).strip()))[:50]
        keep = ("symbol", "last_trade_price", "last_extended_hours_trade_price", "last_non_reg_trade_price",
                "bid_price", "ask_price", "bid_size", "ask_size", "previous_close", "adjusted_previous_close",
                "previous_close_date", "trading_halted", "has_traded", "updated_at", "instrument_id")
        return [{**{k: row.get(k) for k in keep if k in row}, "currency": "USD"} for row in await self._quote_rows(symbols)]

    async def _map_order(self, row: dict[str, Any], symbol: str | None = None, account: str | None = None) -> dict[str, Any]:
        instrument_id = row.get("instrument_id") or _last_segment(row.get("instrument"))
        order = {k: row.get(k) for k in ORDER_KEEP if k in row}
        order["instrument_id"] = instrument_id
        order["symbol"] = symbol or row.get("symbol") or await self._symbol_of(instrument_id)
        order["account_number"] = account or _last_segment(row.get("account"))
        kind = str(row.get("type") or "").lower()
        if str(row.get("trigger") or "").lower() == "stop":
            order["type"] = "stop_limit" if kind == "limit" else "stop_market"
        if kind == "limit":
            order["limit_price"] = row.get("price")
        order["cancelable"] = bool(row.get("cancel"))
        return order

    @staticmethod
    def _is_open(row: dict[str, Any]) -> bool:
        return str(row.get("state") or "").lower() in OPEN_STATES and bool(row.get("cancel"))

    async def _t_get_equity_orders(self, arguments: dict[str, Any]) -> Any:
        number = str(arguments.get("account_number") or "").strip()
        order_id = str(arguments.get("order_id") or "").strip()
        if order_id:
            row = await self.api.request("GET", f"/orders/{order_id}/", what=f"order {order_id}")
            if not isinstance(row, dict) or not row.get("id"):
                return []
            owner = _last_segment(row.get("account"))
            if number and owner and owner != number:
                return []
            return [await self._map_order(row)]

        group = str(arguments.get("state_group") or "").lower()
        params: dict[str, Any] = {"account_numbers": number}
        since = str(arguments.get("created_at_gte") or arguments.get("updated_at_gte") or "").strip()
        if since:
            params["updated_at[gte]"] = since
        rows = await self.api.pages("/orders/", params=params, max_pages=3, what="your orders")
        if group == "open":
            rows = [r for r in rows if self._is_open(r)]
        elif group == "closed":
            rows = [r for r in rows if not self._is_open(r)]
        state = str(arguments.get("state") or "").lower()
        if state:
            rows = [r for r in rows if str(r.get("state") or "").lower() == state]
        found = await asyncio.gather(*(self._map_order(r, account=number or None) for r in rows[:200]))
        wanted = str(arguments.get("symbol") or "").strip().upper()
        return [o for o in found if not wanted or str(o.get("symbol") or "").upper() == wanted]

    async def _t_search(self, arguments: dict[str, Any]) -> Any:
        query = str(arguments.get("query") or "").strip()
        if not query:
            return []
        try:
            limit = max(1, min(int(arguments.get("limit") or 10), 20))
        except (TypeError, ValueError):
            limit = 10
        symbol = query.upper().split(":")[-1]
        rows: list[dict[str, Any]] = []
        if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol):
            body = await self.api.request("GET", "/instruments/", params={"symbol": symbol}, what=f"the stock {symbol}")
            rows = [r for r in (body.get("results") or []) if isinstance(r, dict)] if isinstance(body, dict) else []
        if len(rows) < limit:
            try:
                body = await self.api.request("GET", "/instruments/", params={"query": query}, what=f"a search for {query}")
            except RobinhoodError:
                body = {}
            seen = {r.get("id") for r in rows}
            rows += [r for r in (body.get("results") or []) if isinstance(r, dict) and r.get("id") not in seen] \
                if isinstance(body, dict) else []
        out = []
        for row in rows[:limit]:
            _remember_instrument(row)
            tradable = bool(row.get("tradeable", True)) and str(row.get("tradability") or "tradable").lower() == "tradable" \
                and str(row.get("state") or "active").lower() == "active"
            out.append({"symbol": row.get("symbol"), "name": row.get("simple_name") or row.get("name"),
                        "tradable": tradable, "type": row.get("type"), "instrument_id": row.get("id"),
                        "state": row.get("state"),
                        "fractional": str(row.get("fractional_tradability") or "").lower() == "tradable"})
        return out

    # ---------------------------------------------------------------- stock orders
    def _order_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Check the order the way Robinhood will, so a mistake is refused here with a clear
        sentence and nothing is sent."""
        symbol = str(arguments.get("symbol") or "").strip().upper().split(":")[-1]
        if not symbol:
            raise RobinhoodError("symbol is required")
        side = str(arguments.get("side") or "").strip().lower()
        if side not in ("buy", "sell"):
            raise RobinhoodError("side must be buy or sell")
        if arguments.get("dollar_amount") not in (None, ""):
            raise RobinhoodError("Orders by dollar amount are not supported with the email and password "
                                 "connection. Send a number of shares.")
        quantity = _f(arguments.get("quantity"))
        if not quantity or quantity <= 0:
            raise RobinhoodError("quantity must be more than 0")
        kind = str(arguments.get("type") or arguments.get("order_type") or "market").strip().lower()
        kind = {"stop": "stop_market", "stop_loss": "stop_market"}.get(kind, kind)
        if kind not in ("market", "limit", "stop_market", "stop_limit"):
            raise RobinhoodError(f"Robinhood does not support the order type '{kind}'")
        limit_price = _f(arguments.get("limit_price") if arguments.get("limit_price") not in (None, "") else arguments.get("price"))
        stop_price = _f(arguments.get("stop_price"))
        if kind in ("limit", "stop_limit") and not limit_price:
            raise RobinhoodError(f"a {kind.replace('_', ' ')} order needs a limit price")
        if kind in ("stop_market", "stop_limit") and not stop_price:
            raise RobinhoodError(f"a {kind.replace('_', ' ')} order needs a stop price")
        tif = str(arguments.get("time_in_force") or "gfd").strip().lower()
        if tif not in ("gfd", "gtc"):
            raise RobinhoodError("time_in_force must be gfd or gtc")
        hours = str(arguments.get("market_hours") or "regular_hours").strip().lower()
        if hours not in MARKET_HOURS:
            raise RobinhoodError("market_hours must be regular_hours, extended_hours or all_day_hours")
        whole = abs(quantity - round(quantity)) < 1e-9
        if hours != "regular_hours":
            if kind != "limit":
                raise RobinhoodError("Outside regular hours Robinhood takes limit orders only")
            if not whole:
                raise RobinhoodError("Outside regular hours Robinhood trades whole shares only")
        if not whole and (kind != "market" or tif != "gfd"):
            raise RobinhoodError("Fractional shares need a market order that is good for the day. "
                                 "Limit and stop orders take whole shares.")
        return {"symbol": symbol, "side": side, "quantity": quantity, "type": kind, "limit_price": limit_price,
                "stop_price": stop_price, "time_in_force": tif, "market_hours": hours}

    @staticmethod
    def _reference_price(order: dict[str, Any], quote: dict[str, Any]) -> float | None:
        """The price an order would cost about now."""
        if order["limit_price"]:
            return order["limit_price"]
        side_key = "ask_price" if order["side"] == "buy" else "bid_price"
        for key in (side_key, "last_extended_hours_trade_price" if order["market_hours"] != "regular_hours" else "last_trade_price",
                    "last_trade_price"):
            value = _f(quote.get(key))
            if value and value > 0:
                return value
        return order["stop_price"]

    async def _t_review_equity_order(self, arguments: dict[str, Any]) -> Any:
        order = self._order_input(arguments)
        number = str(arguments.get("account_number") or "").strip()
        quotes, folio = await asyncio.gather(self._quote_rows([order["symbol"]]), self._t_get_portfolio({"account_number": number}))
        quote = quotes[0] if quotes else {}
        price = self._reference_price(order, quote)
        cost = round(price * order["quantity"], 2) if price else None
        checks: list[dict[str, Any]] = []
        buying_power = folio[0].get("buying_power") if folio else None
        if order["side"] == "buy" and cost is not None and buying_power is not None and cost > buying_power + 1e-9:
            checks.append({"type": "buying_power", "detail": f"Not enough buying power: the order is about "
                                                             f"${cost:,.2f} and the account has ${buying_power:,.2f}."})
        if order["side"] == "sell":
            positions = await self._t_get_equity_positions({"account_number": number, "nonzero": True})
            held = next((p for p in positions if p["symbol"] == order["symbol"]), None)
            free = (held or {}).get("shares_available_for_sells") or 0.0
            if order["quantity"] > free + 1e-9:
                checks.append({"type": "shares", "detail": f"Not enough shares: {free:g} {order['symbol']} are free to sell."})
        if quote.get("trading_halted"):
            checks.append({"type": "halted", "detail": f"Trading in {order['symbol']} is halted."})
        if not price:
            checks.append({"type": "no_price", "detail": f"Robinhood has no price for {order['symbol']} right now."})
        return {"review": {
            "order": {k: v for k, v in order.items() if v is not None},
            "quote": {k: quote.get(k) for k in ("symbol", "last_trade_price", "bid_price", "ask_price",
                                                 "last_extended_hours_trade_price") if k in quote},
            "estimated_price": price, "estimated_total": cost, "buying_power": buying_power,
            "order_checks": checks, "customer_approval_required": False, "currency": "USD",
            "checked_by": "ProfitBridge (Robinhood has no order preview on this connection)",
        }}

    async def _t_place_equity_order(self, arguments: dict[str, Any]) -> Any:
        order = self._order_input(arguments)
        number = str(arguments.get("account_number") or "").strip()
        if not number:
            raise RobinhoodError("account_number is required")
        account, instrument, quotes = await asyncio.gather(
            self._account(number), self._instrument(order["symbol"]), self._quote_rows([order["symbol"]]))
        if instrument.get("tradeable") is False:
            raise RobinhoodError(f"{order['symbol']} cannot be traded at Robinhood.")
        quote = quotes[0] if quotes else {}
        ask, bid = _f(quote.get("ask_price")), _f(quote.get("bid_price"))
        kind, side, hours = order["type"], order["side"], order["market_hours"]

        body: dict[str, Any] = {
            "account": account.get("url") or f"{API_BASE}/accounts/{number}/",
            "instrument": instrument.get("url") or f"{API_BASE}/instruments/{instrument.get('id')}/",
            "symbol": order["symbol"],
            "side": side,
            "quantity": _qty_text(order["quantity"]),
            "type": "limit" if kind in ("limit", "stop_limit") else "market",
            "trigger": "stop" if kind in ("stop_market", "stop_limit") else "immediate",
            "time_in_force": order["time_in_force"],
            "market_hours": hours,
            "extended_hours": hours != "regular_hours",
            "ref_id": order_ref(arguments.get("ref_id")),
            "order_form_version": 4,
        }
        if ask and ask > 0:
            body["ask_price"] = _price_text(ask)
        if bid and bid > 0:
            body["bid_price"] = _price_text(bid)
        if "ask_price" in body or "bid_price" in body:
            body["bid_ask_timestamp"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        if kind in ("limit", "stop_limit"):
            body["price"] = _price_text(order["limit_price"])
        if kind in ("stop_market", "stop_limit"):
            body["stop_price"] = _price_text(order["stop_price"])
            if kind == "stop_market" and side == "buy":
                body["price"] = body["stop_price"]
        if kind == "market" and side == "buy":
            # Robinhood has no plain market buy: it is a limit order with a 5 % collar above
            # the current price, which is also what its own apps send.
            price = self._reference_price(order, quote)
            if not price:
                raise RobinhoodError(f"Robinhood has no price for {order['symbol']} right now, so a market buy cannot be sent.")
            body.update(type="limit", price=_price_text(price), preset_percent_limit="0.05")

        await self.api.check_before_write()
        # ---- the only call that places a real stock order; it is sent once ----
        row = await self.api.request("POST", "/orders/", json_body=body, kind="order", what="placing the order")
        if not isinstance(row, dict) or not row.get("id"):
            raise RobinhoodError("Robinhood accepted the request but did not return an order id: "
                                 f"{json.dumps(row, default=str)[:200]}")
        mapped = await self._map_order(row, symbol=order["symbol"], account=number)
        mapped.setdefault("state", "queued")
        if kind == "market":
            mapped["type"] = "market"            # shown as what was asked for, not the collar order
        return {"order": mapped}

    async def _t_cancel_equity_order(self, arguments: dict[str, Any]) -> Any:
        order_id = str(arguments.get("order_id") or "").strip()
        if not order_id:
            raise RobinhoodError("order_id is required")
        await self.api.check_before_write()
        await self.api.request("POST", f"/orders/{order_id}/cancel/", json_body={}, kind="order",
                               what=f"cancelling order {order_id}")
        return {"cancelled": {"id": order_id, "state": "cancel requested"}}

    # ---------------------------------------------------------------- options
    async def _t_get_option_instruments(self, arguments: dict[str, Any]) -> Any:
        params = {k: arguments.get(k) for k in ("chain_symbol", "expiration_dates", "strike_price", "type",
                                                "tradability", "ids", "chain_id")}
        params["state"] = arguments.get("state") or "active"
        if not (params.get("chain_symbol") or params.get("ids") or params.get("chain_id")):
            raise RobinhoodError("chain_symbol or ids is required")
        if params.get("chain_symbol"):
            params["chain_symbol"] = str(params["chain_symbol"]).upper()
        rows = await self.api.pages("/options/instruments/", params=params, max_pages=4, what="option contracts")
        keep = ("id", "chain_symbol", "chain_id", "expiration_date", "strike_price", "type", "state",
                "tradability", "rhs_tradability", "issue_date", "min_ticks", "url")
        for row in rows:
            if row.get("id"):
                _option_instruments[str(row["id"])] = row
        return [{k: row.get(k) for k in keep if k in row} for row in rows]

    async def _t_get_option_positions(self, arguments: dict[str, Any]) -> Any:
        number = str(arguments.get("account_number") or "").strip()
        params: dict[str, Any] = {"account_numbers": number}
        if arguments.get("nonzero") is not False:
            params["nonzero"] = "True"
        rows = await self.api.pages("/options/positions/", params=params, what="your option positions")

        async def one(row: dict[str, Any]) -> dict[str, Any]:
            option_id = row.get("option_id") or _last_segment(row.get("option"))
            contract = await self._option_instrument(option_id) or {}
            return {
                "option_id": option_id, "chain_symbol": row.get("chain_symbol") or contract.get("chain_symbol"),
                "quantity": _f(row.get("quantity")), "type": row.get("type"),          # long / short
                "option_type": contract.get("type"), "strike_price": contract.get("strike_price"),
                "expiration_date": contract.get("expiration_date") or row.get("expiration_date"),
                "average_price": _f(row.get("average_price")),
                "trade_value_multiplier": _f(row.get("trade_value_multiplier")),
                "pending_sell_quantity": _f(row.get("pending_sell_quantity")),
                "account_number": number, "created_at": row.get("created_at"), "updated_at": row.get("updated_at"),
            }

        items = list(await asyncio.gather(*(one(r) for r in rows)))
        if arguments.get("nonzero") is not False:
            items = [r for r in items if (r.get("quantity") or 0) != 0]
        return items

    @staticmethod
    def _map_option_order(row: dict[str, Any], account: str | None = None) -> dict[str, Any]:
        keep = ("id", "ref_id", "state", "type", "trigger", "time_in_force", "quantity", "price", "stop_price",
                "direction", "premium", "processed_premium", "processed_quantity", "pending_quantity",
                "canceled_quantity", "chain_symbol", "chain_id", "opening_strategy", "closing_strategy",
                "response_category", "created_at", "updated_at")
        order = {k: row.get(k) for k in keep if k in row}
        legs = []
        for leg in row.get("legs") or []:
            if isinstance(leg, dict):
                legs.append({"option_id": _last_segment(leg.get("option")), "side": leg.get("side"),
                             "position_effect": leg.get("position_effect"), "ratio_quantity": leg.get("ratio_quantity"),
                             "strike_price": leg.get("strike_price"), "expiration_date": leg.get("expiration_date"),
                             "option_type": leg.get("option_type")})
        order["legs"] = legs
        order["symbol"] = row.get("chain_symbol")
        order["cumulative_quantity"] = row.get("processed_quantity")
        filled = _f(row.get("processed_quantity"))
        premium = _f(row.get("processed_premium"))
        if filled and premium is not None:
            order["average_price"] = round(premium / filled / 100, 4)      # per share, like the limit price
        order["account_number"] = account or _last_segment(row.get("account"))
        order["cancelable"] = bool(row.get("cancel_url"))
        return order

    async def _t_get_option_orders(self, arguments: dict[str, Any]) -> Any:
        number = str(arguments.get("account_number") or "").strip()
        order_id = str(arguments.get("order_id") or "").strip()
        if order_id:
            row = await self.api.request("GET", f"/options/orders/{order_id}/", what=f"option order {order_id}")
            return [self._map_option_order(row, number or None)] if isinstance(row, dict) and row.get("id") else []
        params: dict[str, Any] = {"account_numbers": number}
        since = str(arguments.get("created_at_gte") or "").strip()
        if since:
            params["updated_at[gte]"] = since
        rows = await self.api.pages("/options/orders/", params=params, max_pages=3, what="your option orders")
        group = str(arguments.get("state_group") or "").lower()
        is_open = lambda r: str(r.get("state") or "").lower() in OPEN_STATES and bool(r.get("cancel_url"))  # noqa: E731
        if group == "open":
            rows = [r for r in rows if is_open(r)]
        elif group == "closed":
            rows = [r for r in rows if not is_open(r)]
        return [self._map_option_order(r, number or None) for r in rows[:200]]

    def _option_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        legs = arguments.get("legs")
        if not isinstance(legs, list) or len(legs) != 1 or not isinstance(legs[0], dict):
            raise RobinhoodError("Exactly one option leg is supported")
        leg = legs[0]
        option_id = str(leg.get("option_id") or "").strip()
        side = str(leg.get("side") or "").strip().lower()
        effect = str(leg.get("position_effect") or "").strip().lower()
        if not option_id:
            raise RobinhoodError("option_id is required")
        if side not in ("buy", "sell"):
            raise RobinhoodError("side must be buy or sell")
        if effect not in ("open", "close"):
            raise RobinhoodError("position_effect must be open or close")
        quantity = _f(arguments.get("quantity"))
        if not quantity or quantity <= 0 or abs(quantity - round(quantity)) > 1e-9:
            raise RobinhoodError("Options trade in whole contracts")
        kind = str(arguments.get("type") or "limit").strip().lower()
        price = _f(arguments.get("price") if arguments.get("price") not in (None, "") else arguments.get("limit_price"))
        stop_price = _f(arguments.get("stop_price"))
        if kind not in ("limit", "stop_limit"):
            raise RobinhoodError("With the email and password connection option orders need a limit price "
                                 "(order type limit or stop_limit).")
        if not price:
            raise RobinhoodError("An option order needs a limit price")
        if kind == "stop_limit" and not stop_price:
            raise RobinhoodError("A stop limit order needs a stop price")
        tif = str(arguments.get("time_in_force") or "gfd").strip().lower()
        if tif not in ("gfd", "gtc"):
            raise RobinhoodError("time_in_force must be gfd or gtc")
        return {"option_id": option_id, "side": side, "position_effect": effect, "quantity": int(round(quantity)),
                "type": kind, "price": price, "stop_price": stop_price, "time_in_force": tif}

    async def _t_review_option_order(self, arguments: dict[str, Any]) -> Any:
        order = self._option_input(arguments)
        number = str(arguments.get("account_number") or "").strip()
        contract, folio = await asyncio.gather(self._option_instrument(order["option_id"]),
                                               self._t_get_portfolio({"account_number": number}))
        checks: list[dict[str, Any]] = []
        if not contract:
            checks.append({"type": "contract", "detail": "Robinhood does not know this option contract."})
        cost = round(order["price"] * order["quantity"] * 100, 2)
        buying_power = folio[0].get("buying_power") if folio else None
        if order["side"] == "buy" and buying_power is not None and cost > buying_power + 1e-9:
            checks.append({"type": "buying_power", "detail": f"Not enough buying power: the order is about "
                                                             f"${cost:,.2f} and the account has ${buying_power:,.2f}."})
        return {"review": {"order": order, "contract": {k: (contract or {}).get(k) for k in
                                                         ("chain_symbol", "expiration_date", "strike_price", "type")},
                           "estimated_total": cost, "buying_power": buying_power, "order_checks": checks,
                           "customer_approval_required": False, "currency": "USD",
                           "checked_by": "ProfitBridge (Robinhood has no order preview on this connection)"}}

    async def _t_place_option_order(self, arguments: dict[str, Any]) -> Any:
        order = self._option_input(arguments)
        number = str(arguments.get("account_number") or "").strip()
        if not number:
            raise RobinhoodError("account_number is required")
        account, contract = await asyncio.gather(self._account(number), self._option_instrument(order["option_id"]))
        if not contract:
            raise RobinhoodError("Robinhood does not know this option contract.")
        body = {
            "account": account.get("url") or f"{API_BASE}/accounts/{number}/",
            "direction": "debit" if order["side"] == "buy" else "credit",
            "time_in_force": order["time_in_force"],
            "legs": [{"position_effect": order["position_effect"], "side": order["side"], "ratio_quantity": 1,
                      "option": contract.get("url") or f"{API_BASE}/options/instruments/{order['option_id']}/"}],
            "type": "limit",
            "trigger": "stop" if order["type"] == "stop_limit" else "immediate",
            "price": _price_text(order["price"]),
            "quantity": str(order["quantity"]),
            "override_day_trade_checks": False,
            "override_dtbp_checks": False,
            "ref_id": order_ref(arguments.get("ref_id")),
        }
        if order["type"] == "stop_limit":
            body["stop_price"] = _price_text(order["stop_price"])
        await self.api.check_before_write()
        # ---- the only call that places a real option order; it is sent once ----
        row = await self.api.request("POST", "/options/orders/", json_body=body, kind="order",
                                     what="placing the option order")
        if not isinstance(row, dict) or not row.get("id"):
            raise RobinhoodError("Robinhood accepted the request but did not return an order id: "
                                 f"{json.dumps(row, default=str)[:200]}")
        mapped = self._map_option_order(row, number)
        mapped.setdefault("state", "queued")
        mapped["side"] = order["side"]
        return {"order": mapped}

    async def _t_cancel_option_order(self, arguments: dict[str, Any]) -> Any:
        order_id = str(arguments.get("order_id") or "").strip()
        if not order_id:
            raise RobinhoodError("order_id is required")
        await self.api.check_before_write()
        await self.api.request("POST", f"/options/orders/{order_id}/cancel/", json_body={}, kind="order",
                               what=f"cancelling option order {order_id}")
        return {"cancelled": {"id": order_id, "state": "cancel requested"}}


# =============================================================================
# Signing in
# =============================================================================
# `ask` is how the sign-in asks the person for a code:   code = await ask({"kind": ..., ...})
# `tell` is how it says what it is waiting for:           tell({"step": "approve"})
Ask = Callable[[dict[str, Any]], Awaitable[str]]
Tell = Callable[[dict[str, Any]], None]


def _clean_code(value: Any) -> str:
    return re.sub(r"[\s-]", "", str(value or ""))


def _credentials_message(body: Any, status: int) -> str:
    text = _error_text(body)
    low = text.lower()
    if "unable to log in" in low or "invalid" in low and "credential" in low:
        return "Robinhood did not accept that email and password. Check them and try again."
    if status == 429 or "throttl" in low or "too many" in low:
        return f"Robinhood is asking to wait before another sign-in. Try again in a few minutes. ({text})"
    if status == 403:
        return f"Robinhood blocked this sign-in. Sign in once in the Robinhood app, then try again. ({text or 'HTTP 403'})"
    return f"Robinhood refused the sign-in: {text or f'HTTP {status}'}"


async def sign_in(username: str, password: str, *, ask: Ask, tell: Tell | None = None, mfa_code: str = "",
                  device_token: str = "") -> dict[str, Any]:
    """Sign in to Robinhood. Returns what belongs in robinhood_auth.json. Raises SignInError.

    The password lives in this function's memory until it returns, and nowhere else.
    Nothing is saved here: the caller proves the new login first and then writes the file.
    """
    username = str(username or "").strip()
    if not username or not password:
        raise SignInError("Enter your Robinhood email and password.")
    device_token = device_token or new_device_token()
    tell = tell or (lambda _info: None)
    form: dict[str, Any] = {
        "client_id": CLIENT_ID,
        "expires_in": str(TOKEN_SECONDS),
        "grant_type": "password",
        "password": password,
        "scope": "internal",
        "username": username,
        "device_token": device_token,
        "try_passkeys": "false",
        "token_request_path": "/login",
        "create_read_only_secondary_token": "true",
    }
    if _clean_code(mfa_code):
        form["mfa_code"] = _clean_code(mfa_code)

    async with httpx2.AsyncClient(timeout=httpx2.Timeout(20, read=40), headers=HEADERS) as http:

        async def call(method: str, path: str, *, what: str, **kwargs: Any) -> tuple[int, Any]:
            last: Exception | None = None
            for attempt in (1, 2):
                try:
                    response = await http.request(method, f"{API_BASE}{path}", **kwargs)
                    return response.status_code, _body(response)
                except _NOT_SENT as exc:
                    last = exc                   # never connected: safe to try once more
                except Exception as exc:  # noqa: BLE001
                    last = exc
                    if method != "GET":
                        break
                if attempt == 1:
                    await asyncio.sleep(1)
            raise SignInError(f"Could not reach Robinhood for {what} ({type(last).__name__}). Try again.")

        async def token_request(extra_headers: dict[str, str] | None = None) -> tuple[int, Any]:
            return await call("POST", "/oauth2/token/", what="the sign-in", data=form, headers=extra_headers)

        async def code_challenge(challenge: dict[str, Any], via: str) -> None:
            """A code sent by SMS or email: ask for it until Robinhood accepts one."""
            challenge_id = str(challenge.get("id") or "")
            problem = None
            for _ in range(5):
                code = _clean_code(await ask({"kind": "code", "via": via, "error": problem,
                                              "attempts_left": challenge.get("remaining_attempts")}))
                tell({"step": "checking"})
                status, body = await call("POST", f"/challenge/{challenge_id}/respond/", what="the code",
                                          data={"response": code})
                if isinstance(body, dict) and str(body.get("status") or "").lower() == "validated":
                    return
                inner = body.get("challenge") if isinstance(body, dict) and isinstance(body.get("challenge"), dict) else {}
                left = inner.get("remaining_attempts", (body or {}).get("remaining_attempts") if isinstance(body, dict) else None)
                if left is not None:
                    challenge["remaining_attempts"] = left
                    if int(_f(left) or 0) <= 0:
                        raise SignInError("That code was wrong too many times. Start the sign-in again to get a new code.")
                problem = "That code was not accepted. Check it and type it again."
                log.info("Robinhood refused a verification code (HTTP %s)", status)
            raise SignInError("The code was not accepted. Start the sign-in again to get a new code.")

        async def app_approval(challenge_id: str) -> None:
            """Approve in the Robinhood app: wait until the person taps Yes."""
            tell({"step": "approve"})
            deadline = time.monotonic() + APPROVAL_TIMEOUT_SECONDS
            while time.monotonic() < deadline:
                await asyncio.sleep(3)
                _, body = await call("GET", f"/push/{challenge_id}/get_prompts_status/", what="the approval")
                state = str((body or {}).get("challenge_status") or "").lower() if isinstance(body, dict) else ""
                if state == "validated":
                    return
                if state in ("failed", "denied", "expired", "redeemed"):
                    raise SignInError("The sign-in was not approved in the Robinhood app. Start again and tap Yes "
                                      "when the app asks.")
            raise SignInError("Nobody approved the sign-in in the Robinhood app within 5 minutes. Start again.")

        async def verification(workflow_id: str) -> None:
            """Robinhood's device verification ("sheriff"): approve in the app, or a code."""
            tell({"step": "verifying"})
            status, machine = await call("POST", "/pathfinder/user_machine/", what="the verification",
                                         json={"device_id": device_token, "flow": "suv", "input": {"workflow_id": workflow_id}})
            machine_id = machine.get("id") if isinstance(machine, dict) else None
            if not machine_id:
                raise SignInError(f"Robinhood did not start the device verification (HTTP {status}). Try again.")
            view = f"/pathfinder/inquiries/{machine_id}/user_view/"

            challenge: dict[str, Any] | None = None
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                _, body = await call("GET", view, what="the verification")
                context = body.get("context") if isinstance(body, dict) and isinstance(body.get("context"), dict) else {}
                if isinstance(context.get("sheriff_challenge"), dict):
                    challenge = context["sheriff_challenge"]
                    break
                result = (body.get("type_context") or {}).get("result") if isinstance(body, dict) and isinstance(body.get("type_context"), dict) else None
                if result == "workflow_status_approved":
                    return
                await asyncio.sleep(2)
            if challenge is None:
                raise SignInError("Robinhood did not say how to verify this sign-in. Try again in a minute.")

            kind = str(challenge.get("type") or "").lower()
            state = str(challenge.get("status") or "").lower()
            challenge_id = str(challenge.get("id") or "")
            log.info("Robinhood asks to verify the sign-in by %s", kind or "?")
            if state != "validated":
                if kind == "prompt":
                    await app_approval(challenge_id)
                elif kind in ("sms", "email"):
                    await code_challenge(challenge, kind)
                else:
                    raise SignInError(f"Robinhood asked for a kind of verification ProfitBridge does not know ('{kind}'). "
                                      "Sign in once in the Robinhood app, then try again.")

            # Tell the workflow to carry on, and wait until Robinhood has approved it.
            tell({"step": "finishing"})
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                try:
                    _, body = await call("POST", view, what="the verification",
                                         json={"sequence": 0, "user_input": {"status": "continue"}})
                except SignInError:
                    body = None
                if isinstance(body, dict):
                    result = (body.get("type_context") or {}).get("result") if isinstance(body.get("type_context"), dict) else None
                    workflow = (body.get("verification_workflow") or {}).get("workflow_status") \
                        if isinstance(body.get("verification_workflow"), dict) else None
                    if "workflow_status_approved" in (result, workflow):
                        return
                await asyncio.sleep(3)
            log.info("Robinhood did not confirm the verification in time; asking for the token anyway")

        # ------------------------------------------------------------ the conversation
        tell({"step": "signing_in"})
        status, body = await token_request()
        extra_headers: dict[str, str] | None = None
        verified = False
        mfa_tries = 0
        for _ in range(8):
            if isinstance(body, dict) and body.get("access_token"):
                break
            if not isinstance(body, dict):
                raise SignInError(f"Robinhood sent an unexpected answer to the sign-in (HTTP {status}). Try again later.")

            if isinstance(body.get("verification_workflow"), dict):
                if verified:
                    raise SignInError("Robinhood still wants this sign-in verified. Open the Robinhood app, "
                                      "approve the new device there, then start again.")
                await verification(str(body["verification_workflow"].get("id") or ""))
                verified = True
            elif body.get("mfa_required"):
                # Two-factor code: an authenticator app, or a text message Robinhood just sent.
                mfa_tries += 1
                if mfa_tries > 4:
                    raise SignInError("The two-factor code was not accepted. Start the sign-in again.")
                via = "app" if str(body.get("mfa_type") or "").lower() == "app" else "sms"
                form["mfa_code"] = _clean_code(await ask({
                    "kind": "mfa", "via": via,
                    "error": "That code was not accepted. Type the newest code." if mfa_tries > 1 else None}))
            elif isinstance(body.get("challenge"), dict):
                # Older flow: a code challenge answered with a header on the next sign-in request.
                challenge = body["challenge"]
                await code_challenge(challenge, str(challenge.get("type") or "sms").lower())
                extra_headers = {"X-ROBINHOOD-CHALLENGE-RESPONSE-ID": str(challenge.get("id") or "")}
            elif "mfa_code" in form and ("mfa" in _error_text(body).lower() or "code" in _error_text(body).lower()):
                mfa_tries += 1
                if mfa_tries > 4:
                    raise SignInError("The two-factor code was not accepted. Start the sign-in again.")
                form["mfa_code"] = _clean_code(await ask({"kind": "mfa", "via": "app",
                                                          "error": "That code was not accepted. Type the newest code."}))
            else:
                raise SignInError(_credentials_message(body, status))
            tell({"step": "signing_in"})
            status, body = await token_request(extra_headers)
        else:
            raise SignInError("Robinhood kept asking for verification. Sign in once in the Robinhood app, then try again.")

    now = time.time()
    return {
        "method": METHOD,
        "tokens": {
            "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token"),
            "token_type": body.get("token_type") or "Bearer",
            "expires_in": body.get("expires_in") or TOKEN_SECONDS,
            "scope": body.get("scope") or "internal",
        },
        "obtained_at": now,
        "logged_in_at": now,
        "device_token": device_token,
        "username": mask_username(username),
        "user_key": user_key(username),          # tells two logins apart without keeping the email
        "server_url": API_BASE,
    }


async def connect(username: str, password: str, *, ask: Ask, tell: Tell | None = None, mfa_code: str = "",
                  store: AuthStore | None = None) -> dict[str, Any]:
    """Sign in, prove the new login with one real read, and only then replace the saved one.

    An earlier login of this kind keeps working until the new one has really succeeded, and
    the Agentic connection is never touched. A failed or abandoned sign-in changes nothing.
    """
    if not ENABLED:
        raise SignInError("Signing in with email and password is switched off on this ProfitBridge.")
    store = store or login_store()
    previous = store.read()
    # The same device id as last time: Robinhood then recognises the device and asks less often.
    device_token = str(previous.get("device_token") or "") if uses_login(previous) else ""
    log.info("Robinhood sign-in started for %s", mask_username(username))
    try:
        data = await asyncio.wait_for(
            sign_in(username, password, ask=ask, tell=tell, mfa_code=mfa_code, device_token=device_token),
            SIGN_IN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        raise SignInError("The sign-in was not finished within 10 minutes. Start again.") from None

    # Prove it on a copy, so a login that cannot read the account is never saved.
    trial = AuthStore(path=store.path.with_name(store.path.stem + ".trial.json"))
    trial.path.parent.mkdir(parents=True, exist_ok=True)
    trial.write(data)
    session = LoginSession(LoginTokens(trial))
    try:
        if tell:
            tell({"step": "reading"})
        rows = await session._account_rows(refresh=True)
        if not rows:
            raise SignInError("Robinhood signed in, but this login has no brokerage account to trade.")
        data["accounts"] = len(rows)
    except LoginRequired as exc:
        raise SignInError(f"Robinhood signed in but then refused the new login: {exc}") from None
    except RobinhoodError as exc:
        if isinstance(exc, SignInError):
            raise
        raise SignInError(f"Robinhood signed in, but the account could not be read: {exc}") from None
    finally:
        await session.close()
        trial.clear()

    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.write(data)                    # the new login replaces the old one only now
    log.info("Robinhood connected with email and password (%s, %s account%s)", data["username"],
             data["accounts"], "" if data["accounts"] == 1 else "s")
    return public(store)


async def revoke(store: AuthStore) -> None:
    """Tell Robinhood to forget the tokens (best effort, used when disconnecting)."""
    data = store.read()
    tokens = data.get("tokens") or {}
    if not uses_login(data):
        return
    try:
        async with httpx2.AsyncClient(timeout=15, headers=HEADERS) as http:
            for token in (tokens.get("refresh_token"), tokens.get("access_token")):
                if token:
                    await http.post(f"{API_BASE}/oauth2/revoke_token/", data={"client_id": CLIENT_ID, "token": token})
    except Exception as exc:  # noqa: BLE001 - the local login is deleted either way
        log.info("Could not tell Robinhood to end the session (%s)", type(exc).__name__)


def public(store: AuthStore | None = None) -> dict[str, Any]:
    """What the dashboard may show about a saved login. Never a token."""
    data = (store or login_store()).read()
    return {"method": METHOD if uses_login(data) else "agentic", "username": data.get("username") or "",
            "logged_in_at": data.get("logged_in_at"), "last_refresh_at": data.get("obtained_at")}
