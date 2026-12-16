"""
The shared half of the web layer: what every controller is allowed to lean on.

  attach()        called once by bootstrap with the engine's functions
  guards          who may call what (signed in, administrator, this computer only)
  api / api_open  the two routers every controller hangs its routes on
  token helpers   the login state of whichever broker this person uses
  normalizers     turn a broker's answer into the flat shape the pages expect

Controllers import from here. Nothing here imports a controller.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

import config
from app import brokers
from app.brokers import groww as groww_client
from app.brokers import robinhood as rh_client
from app.brokers import groww_multi as gw_multi
from app.brokers import robinhood_both as rh_both
from app.brokers import robinhood_login as rh_login
from app.brokers.robinhood import LoginRequired
from app.models import accounts
from app.services import orders

log = logging.getLogger("dashboard")

STATIC_DIR = config.PUBLIC_DIR          # public/ is the web root
COOKIE_NAME = "tb_session"
PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "x-real-ip", "forwarded", "x-forwarded-host")
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}

# filled in by attach(): the engine functions the controllers are allowed to call
_ctx: dict[str, Any] = {}


# ============================================================================= wiring
def attach(app: FastAPI, **context: Any) -> None:
    """Called once by bootstrap, with the engine functions the controllers may use."""
    _ctx.update(context)
    from app.http import routes          # importing the controllers registers their routes

    app.include_router(routes.router)


def _bridge():
    """The bridge of the signed-in user."""
    return _ctx["get_bridge"]()


# ============================================================================= security
def is_local_request(request: Request) -> bool:
    """True only for a request made directly on this PC (not via tunnel/proxy)."""
    if any(request.headers.get(h) for h in PROXY_HEADERS):
        return False
    host = request.client.host if request.client else ""
    return host in LOCAL_HOSTS


def _host_ok(request: Request) -> bool:
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    return host in LOCAL_HOSTS


def _cookie_user(request: Request) -> accounts.User | None:
    return accounts.user_for_session(request.cookies.get(COOKIE_NAME))


def _check_access(request: Request) -> None:
    local = is_local_request(request) and _host_ok(request)
    if not local and not config.DASHBOARD_REMOTE:
        raise HTTPException(status_code=404, detail="Not Found")
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("x-profitbridge") != "1":
            raise HTTPException(status_code=403, detail="Missing dashboard header")
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1].lower() != (request.headers.get("host") or "").lower():
            raise HTTPException(status_code=403, detail="Cross-site request blocked")


async def guard(request: Request) -> None:
    """Dependency for every API route: a signed-in account is required.

    It also makes that account the current user, so the database, settings and
    Robinhood login used by the route are this person's and nobody else's.
    """
    _check_access(request)
    user = _cookie_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in first")
    accounts.current.set(user)
    # when and from where this browser was last active (written at most once a minute)
    accounts.touch_session(request.cookies.get(COOKIE_NAME), _client_ip(request), _user_agent(request))


async def admin_only(request: Request) -> None:
    user = accounts.current.get()
    if user is None or not user.is_admin:
        raise HTTPException(status_code=403, detail="Only the administrator can do this")


async def guard_open(request: Request) -> None:
    """Access check without an account (sign-in and sign-up)."""
    _check_access(request)


router = APIRouter()


api = APIRouter(prefix="/api", dependencies=[Depends(guard)])


api_open = APIRouter(prefix="/api", dependencies=[Depends(guard_open)])


# ============================================================================= pages
def _static(name: str, media: str) -> FileResponse:
    path = STATIC_DIR / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(path, media_type=media, headers={"Cache-Control": "no-cache"})


# ============================================================================= accounts and sessions
def _client_ip(request: Request) -> str:
    if config.BEHIND_PROXY:
        for header in ("cf-connecting-ip", "x-real-ip"):
            if request.headers.get(header):
                return request.headers[header].strip()[:64]
    return request.client.host if request.client else ""


def _user_agent(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:300]


def _session_response(request: Request, user: accounts.User, body: dict[str, Any]) -> JSONResponse:
    token = accounts.create_session(user, _client_ip(request), _user_agent(request))
    response = JSONResponse(body)
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict", secure=secure,
                        max_age=accounts.SESSION_DAYS * 86400, path="/")
    return response


def _session_info(user: accounts.User | None) -> dict[str, Any]:
    info: dict[str, Any] = {"authed": user is not None, "signup_allowed": config.ALLOW_SIGNUP or accounts.count_users() == 0,
                            "first_account": accounts.count_users() == 0, "countries": brokers.choices()}
    if user is not None:
        info["user"] = user.public()
        info.update(brokers.public_info(user.id))
        robinhood = bool(rh_both.connected(user.id))        # either connection, or both
        groww = bool(gw_multi.connected(user.id))          # one Groww login or several
        info["robinhood_connected"] = robinhood
        info["robinhood_login_enabled"] = rh_login.ENABLED      # the email + password way is offered
        info["groww_connected"] = groww
        info["broker_connected"] = groww if info["broker"] == brokers.GROWW else robinhood
        # the country has not been chosen yet when nothing is connected and nothing was saved
        info["country_chosen"] = bool(accounts.settings(user.id).get("COUNTRY")) or robinhood or groww
    return info


# ============================================================================= helpers
async def _json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Body must be JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")
    return body


def _rh_connection_info(which: str) -> dict[str, Any]:
    """The state of one Robinhood connection. Never a token."""
    store = rh_both.stores()[which]
    data = store.read()
    if which == rh_both.AGENTIC and rh_login.uses_login(data):
        data = {}
    expires_at = store.expires_at() if data else None
    tokens = data.get("tokens") or {}
    by_login = rh_both.is_login(which)
    problems = getattr(_bridge().tokens, "problems", {}) if brokers.broker() == brokers.ROBINHOOD else {}
    return {
        "which": which,
        "label": rh_both.LABELS[which],
        "is_login": by_login,
        "logged_in": bool(tokens.get("access_token")),
        "has_refresh_token": bool(tokens.get("refresh_token")),
        "token_expires_at": expires_at,
        "token_expires_in": None if expires_at is None else int(expires_at - time.time()),
        "logged_in_at": data.get("logged_in_at"),
        "last_refresh_at": data.get("obtained_at"),
        "server_url": data.get("server_url") or (rh_login.API_BASE if by_login else config.ROBINHOOD_MCP_URL),
        "username": rh_login.mask_username(data.get("username") or "") if by_login else "",
        "problem": problems.get(which),
    }


def _rh_token_info() -> dict[str, Any]:
    """Robinhood's login state. A person can have the Agentic connection, the email + password
    connection, or both; `connections` has each one, the top level describes them together."""
    every = {name: _rh_connection_info(name) for name in rh_both.NAMES}
    agentic, login = every[rh_both.AGENTIC], every[rh_both.LOGIN]
    live = [c for c in every.values() if c["logged_in"]]
    first = live[0] if live else agentic
    # "agentic" (OAuth, MCP), "login" (email + password) or "both" (more than one connection)
    method = "both" if len(live) > 1 else (("login" if live[0]["is_login"] else "agentic") if live else "agentic")
    logins = [c for c in live if c["is_login"]]
    return {
        "broker": brokers.ROBINHOOD,
        "broker_label": "Robinhood",
        "logged_in": bool(live),
        "has_refresh_token": bool(live) and all(c["has_refresh_token"] for c in live),
        "token_expires_at": first["token_expires_at"],
        "token_expires_in": first["token_expires_in"],
        "logged_in_at": first["logged_in_at"],
        "last_refresh_at": first["last_refresh_at"],
        "server_url": first["server_url"],
        "method": method,
        "method_label": " + ".join(c["label"] for c in live) or "Robinhood Agentic Trading",
        "username": (logins[0] if logins else login)["username"],
        "login_method_enabled": rh_login.ENABLED,
        # Agentic and the first login are always listed; further logins once they are connected
        "connections": {name: c for name, c in every.items()
                        if c["logged_in"] or name in (rh_both.AGENTIC, rh_both.LOGIN)},
        "can_add_login": rh_login.ENABLED and rh_both.free_login() is not None,
        "max_logins": len(rh_both.LOGINS),
    }


def _rh_uses_login() -> bool:
    """True when this person has the email + password connection (alone or next to Agentic)."""
    return brokers.broker() == brokers.ROBINHOOD and any(rh_both.is_login(name) for name in rh_both.connected())


def _rh_has_agentic() -> bool:
    return brokers.broker() == brokers.ROBINHOOD and rh_both.AGENTIC in rh_both.connected()


def _groww_connection_info(slot: str, store) -> dict[str, Any]:
    """The state of one Groww login. Never a key or a token."""
    data = store.read()
    expires_at = store.expires_at()
    problems = getattr(_bridge().tokens, "problems", {}) if brokers.broker() == brokers.GROWW else {}
    return {
        "which": slot,
        "account": gw_multi.account_of(slot),
        "label": gw_multi.label_of(slot, data),
        "logged_in": bool(data.get("token")),
        "connected": groww_client.connected(data),
        # only the key flows can fetch a fresh token; a pasted one is replaced by hand
        "has_refresh_token": bool(data.get("api_key")),
        "token_expires_at": expires_at,
        "token_expires_in": None if expires_at is None else int(expires_at - time.time()),
        "logged_in_at": data.get("connected_at"),
        "last_refresh_at": data.get("obtained_at"),
        "problem": problems.get(slot),
        **store.public(),
        "label": gw_multi.label_of(slot, data),       # the name given, or "Groww", "Groww 2", ...
        "label_given": bool(str(data.get("label") or "").strip()),
    }


def _groww_token_info() -> dict[str, Any]:
    """Groww's login state. A person can connect several Groww logins; `accounts` has each one,
    the top level describes the one that trades (or the first)."""
    found = gw_multi.stores()
    every = [_groww_connection_info(slot, store) for slot, store in found.items()]
    live = [c for c in every if c["connected"]]
    trading = gw_multi.trading_slot([c["which"] for c in live])
    for c in every:
        c["trading"] = c["which"] == trading
    first = next((c for c in live if c["trading"]), every[0])
    return {
        **first,
        "broker": brokers.GROWW,
        "broker_label": "Groww",
        "logged_in": bool(live),
        "connected": bool(live),
        "server_url": groww_client.API_BASE,
        "accounts": live,
        "trading_account": gw_multi.account_of(trading) if trading else None,
        "can_add": gw_multi.free_slot() is not None,
        "max_accounts": len(gw_multi.SLOTS),
    }


def _token_info() -> dict[str, Any]:
    """Login state of the broker this person uses."""
    return _groww_token_info() if brokers.broker() == brokers.GROWW else _rh_token_info()


def _broker_info() -> dict[str, Any]:
    info = brokers.public_info()
    token = _token_info()
    info["connected"] = bool(token.get("logged_in"))
    info["login_problem"] = _bridge().login_problem
    return info


def _saved_tools() -> list[dict[str, Any]]:
    """The tool list of this person's broker."""
    if brokers.broker() == brokers.GROWW:
        return groww_client.TOOLS
    # Robinhood: the tool list of the connection the trading account belongs to.
    which = rh_both.connected()
    if which and all(rh_both.is_login(name) for name in which):
        return rh_login.TOOLS
    owner = getattr(_bridge().rh, "owner_cached", lambda _a: None)(_account_number()) if len(which) > 1 else None
    if owner and rh_both.is_login(owner):
        return rh_login.TOOLS
    return rh_client.load_saved_tools()


def _mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    return "•" * max(4, len(value) - keep) + value[-keep:]


def _public_settings() -> dict[str, Any]:
    values = config.current_settings()
    values["WEBHOOK_SECRET"] = _mask(values["WEBHOOK_SECRET"])
    return values


def _account_number() -> str | None:
    if brokers.broker() == brokers.GROWW:
        slot = gw_multi.trading_slot(gw_multi.connected())
        return gw_multi.account_of(slot or gw_multi.SLOTS[0])
    return config.ACCOUNT_NUMBER or _ctx["account_cache"].get("number")


def _error_response(exc: BaseException) -> JSONResponse:
    leaf = _ctx["leaf"](exc)
    if isinstance(leaf, HTTPException):  # raised inside a Robinhood session
        return JSONResponse({"detail": leaf.detail}, status_code=leaf.status_code)
    if isinstance(leaf, LoginRequired):
        return JSONResponse({"detail": str(leaf), "login_required": True}, status_code=401)
    if isinstance(leaf, orders.TemplateError):
        return JSONResponse({"detail": str(leaf)}, status_code=400)
    if isinstance(leaf, (groww_client.GrowwError, rh_login.RobinhoodError)):
        return JSONResponse({"detail": str(leaf)}, status_code=400)
    log.warning("Broker request failed: %s: %s", type(leaf).__name__, leaf)
    return JSONResponse({"detail": f"{type(leaf).__name__}: {leaf}"}, status_code=502)


# ============================================================================= broker (country) choice
async def _forget_broker_caches() -> None:
    """Everything that was read from the old broker is thrown away."""
    _ctx["account_cache"].clear()
    _accounts_cache.update(at=0.0, items=[])
    _pf.update(at=0.0, live=None, trades=None, trades_at=0.0, trades_marker=None, error=None)
    forget = getattr(_bridge().rh, "forget", None)        # Robinhood: which account belongs to which connection
    if forget is not None:
        forget()


async def _switch_country(country: str) -> dict[str, Any]:
    """Save the country and start a bridge for the broker that belongs to it."""
    country = brokers.clean_country(country)
    me = accounts.require()
    if accounts.settings(me.id).get("COUNTRY") != country:
        accounts.save_settings({"COUNTRY": country}, me.id)
    await _forget_broker_caches()
    rebuild = _ctx.get("rebuild_bridge")
    if rebuild is not None:
        await rebuild(me)
    log.info("Country set to %s (%s)", country, brokers.broker_label())
    return brokers.public_info()


# ----------------------------------------------------------------------------- accounts
# Robinhood lets the agent TRADE exactly one account (agentic_allowed) but READ all of them.
_accounts_cache = accounts.PerUser("rh_accounts", lambda: {"at": 0.0, "items": []})


async def _list_accounts(session, refresh: bool = False) -> list[dict[str, Any]]:
    if not refresh and _accounts_cache["items"] and time.time() - _accounts_cache["at"] < 300:
        return _accounts_cache["items"]
    data = rh_client.result_to_dict(await session.call_tool("get_accounts", {}))
    items: dict[str, dict[str, Any]] = {}
    for d in _ctx["walk"]([data.get("structured"), data.get("content")]):
        number = d.get("account_number")
        if not number or isinstance(number, (dict, list)):
            continue
        yes = lambda value: value is True or str(value).strip().lower() in ("true", "1", "yes")  # noqa: E731
        allowed = d.get("agentic_allowed")
        items.setdefault(str(number), {
            "account_number": str(number),
            "type": d.get("type") or d.get("brokerage_account_type") or d.get("account_type"),
            "nickname": d.get("nickname") or d.get("name"),
            "option_level": d.get("option_level") or None,
            # can orders be sent to it (through the connection it belongs to)
            "tradable": yes(d["can_trade"]) if "can_trade" in d else yes(allowed),
            # Robinhood: which of the two connections reaches this account
            "connection": d.get("connection"),
            "connection_label": d.get("connection_label"),
            "agent_account": bool(d.get("agent_account")),
        })
    if items:
        _accounts_cache.update(at=time.time(), items=list(items.values()))
    return list(items.values())


def _hidden_accounts() -> set[str]:
    """Accounts this person unticked on the Robinhood page. They stay connected at the broker;
    ProfitBridge just does not show them or offer them anywhere."""
    raw = accounts.settings().get("HIDDEN_ACCOUNTS")
    return {str(number) for number in raw} if isinstance(raw, list) else set()


def _shown_accounts(items: list[dict[str, Any]], trading: str | None) -> list[dict[str, Any]]:
    """The accounts the person wants to see. The trading account is always one of them."""
    hidden = _hidden_accounts()
    return [a for a in items if a["account_number"] == trading or a["account_number"] not in hidden]


async def _view_account(session, requested: str | None) -> tuple[str, str, list[dict[str, Any]]]:
    """Returns (account to show, account that trades, the accounts the person wants to see).
    Only known accounts that are not hidden are accepted."""
    trading = await _ctx["resolve_account"](session)
    accounts = _shown_accounts(await _list_accounts(session), trading)
    requested = (requested or "").strip()
    if requested and requested != trading:
        if requested not in {a["account_number"] for a in accounts}:
            raise HTTPException(status_code=400, detail="Unknown account")
        return requested, trading, accounts
    return trading, trading, accounts


# ============================================================================= manual trading desk
def _pick(d: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = d.get(key)
        if isinstance(value, dict):  # e.g. {"amount": "12.30", "currency": "USD"}
            value = value.get("amount", value.get("value"))
        if value not in (None, ""):
            return value
    return None


def _to_float(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _dicts(data: dict[str, Any]) -> list[dict[str, Any]]:
    return list(_ctx["walk"]([data.get("structured"), data.get("content")]))


def _last_segment(value: Any) -> str | None:
    if not value:
        return None
    return str(value).rstrip("/").rsplit("/", 1)[-1]


def _norm_positions(data: dict[str, Any]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for d in _dicts(data):
        symbol = d.get("symbol")
        qty = _to_float(_pick(d, "quantity", "shares", "shares_held"))
        if not symbol or qty is None or isinstance(symbol, (dict, list)):
            continue
        avg = _to_float(_pick(d, "average_buy_price", "average_price", "average_cost", "avg_cost"))
        available = _to_float(_pick(d, "shares_available_for_sells", "shares_available_for_sale", "available_quantity"))
        out.setdefault(str(symbol), {
            "symbol": str(symbol), "quantity": qty, "available": qty if available is None else available,
            "average_price": avg, "market_value": _to_float(_pick(d, "market_value", "equity", "value")),
            "raw": d,
        })
    return list(out.values())


def _norm_option_positions(data: dict[str, Any]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for d in _dicts(data):
        qty = _to_float(d.get("quantity"))
        option_id = _pick(d, "option_id") or _last_segment(d.get("option")) or _pick(d, "instrument_id")
        if qty is None or not option_id or "strike_price" not in d and "chain_symbol" not in d and "option_type" not in d:
            continue
        kind = str(_pick(d, "type", "position_type", "direction") or "long").lower()
        out.setdefault(str(option_id), {
            "option_id": str(option_id), "symbol": _pick(d, "chain_symbol", "symbol", "underlying_symbol"),
            "quantity": qty, "position": "short" if "short" in kind else "long",
            "option_type": _pick(d, "option_type", "contract_type"), "strike": _to_float(d.get("strike_price")),
            "expiration": _pick(d, "expiration_date", "expiration"),
            "average_price": _to_float(_pick(d, "average_price", "average_open_price")),
            "raw": d,
        })
    return list(out.values())


def _norm_orders(data: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for d in _dicts(data):
        order_id = d.get("id") or d.get("order_id")
        if not order_id or "state" not in d:
            continue
        legs = d.get("legs") if isinstance(d.get("legs"), list) else []
        leg = legs[0] if legs and isinstance(legs[0], dict) else {}
        out.setdefault(str(order_id), {
            "id": str(order_id), "kind": kind, "symbol": _pick(d, "symbol", "chain_symbol"),
            "side": _pick(d, "side") or leg.get("side") or _pick(d, "direction"),
            "type": _pick(d, "type", "order_type"), "state": d.get("state"),
            "quantity": _to_float(_pick(d, "quantity")), "price": _to_float(_pick(d, "limit_price", "price", "stop_price", "average_price")),
            "created_at": _pick(d, "created_at", "updated_at"),
            "raw": d,
        })
    return list(out.values())


def _norm_portfolio(data: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    wanted = {
        "buying_power": ("buying_power", "buying_power_amount", "cash_available_for_trading"),
        "total_value": ("total_value", "portfolio_value", "total_equity", "equity", "total_market_value", "market_value"),
        "cash": ("cash", "cash_balance", "uninvested_cash"),
    }
    for d in _dicts(data):
        for name, keys in wanted.items():
            if name not in found:
                value = _to_float(_pick(d, *keys))
                if value is not None:
                    found[name] = value
    return found


async def _empty_section() -> dict[str, Any]:
    """A section the broker does not have (Groww has no options), without an error banner."""
    return {"is_error": False, "content": [], "structured": None}


async def _call(session, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    try:
        return rh_client.result_to_dict(await session.call_tool(tool, arguments))
    except Exception as exc:  # noqa: BLE001 - one failed section must not hide the rest
        leaf = _ctx["leaf"](exc)
        return {"is_error": True, "content": [f"{type(leaf).__name__}: {leaf}"], "structured": None}


def _section(data: dict[str, Any], items: Any) -> dict[str, Any]:
    error = None
    if data.get("is_error"):
        content = data.get("content") or []
        error = content[0] if content and isinstance(content[0], str) else json.dumps(content)[:400]
    return {"items": items, "error": error, "raw": None if error else (data.get("structured") or data.get("content"))}


# ============================================================================= portfolio (dashboard home)
# The account value is read from Robinhood on demand (at most once every few seconds, shared by
# every open dashboard) and recorded in the database, so the chart is the bridge's own history.
_pf = accounts.PerUser("portfolio", lambda: {"at": 0.0, "live": None, "trades_at": 0.0, "trades": None,
                                             "trades_source": "bridge", "trades_marker": None, "error": None, "lock": None})


PORTFOLIO_FRESH_SECONDS = 8        # answers younger than this are reused


PORTFOLIO_RECORD_SECONDS = 60      # at most one stored chart point per minute


TRADES_FRESH_SECONDS = 120


def _quotes_by_symbol(data: dict[str, Any], symbols: set[str]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for d in _dicts(data):
        symbol = d.get("symbol")
        if not isinstance(symbol, str) or symbol.upper() not in symbols:
            continue
        quote = out.setdefault(symbol.upper(), {})
        for name, keys in (("last", ("last_trade_price", "last_price", "price", "mark_price")),
                           ("previous_close", ("previous_close", "adjusted_previous_close", "close"))):
            if name not in quote:
                value = _to_float(_pick(d, *keys))
                if value is not None:
                    quote[name] = value
    return out
