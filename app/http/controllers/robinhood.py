"""The Robinhood connection (United States): OAuth sign-in, accounts, live data and tools."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import HTTPException, Request

import config
from app import brokers
from app.models import accounts
from app.brokers import groww as groww_client
from app.brokers import robinhood as rh_client
from app.services import orders
from app.http.kernel import (
    _account_number, _accounts_cache, _bridge, _ctx, _error_response, _json, _list_accounts, _pf, _rh_token_info,
    _saved_tools, _view_account, api,
)

log = logging.getLogger("dashboard")


# One Robinhood sign-in at a time: they all come back to the same callback port.
_login_state = accounts.PerUser("rh_login", lambda: {"state": "idle", "url": None, "error": None,
                                                     "started": None, "finished": None})
_login_run = accounts.PerUser("rh_login_run", lambda: {"task": None, "pasted": None})
_login_owner: dict[str, Any] = {"user_id": None}


# ============================================================================= Robinhood
@api.get("/robinhood/status")
async def robinhood_status():
    return {
        **_rh_token_info(),
        "login_problem": _bridge().login_problem,
        "account": _account_number(),
        "account_pinned": bool(config.ACCOUNT_NUMBER),
        "login": dict(_login_state),
        "tools_saved": len(rh_client.load_saved_tools()),
        "is_current": brokers.broker() == brokers.ROBINHOOD,
    }


@api.post("/robinhood/refresh")
async def robinhood_refresh():
    try:
        await _bridge().tokens.force_refresh()
    except Exception as exc:
        return _error_response(exc)
    _bridge().login_problem = None
    log.info("Robinhood token refreshed from the dashboard")
    return _rh_token_info()


async def _run_login(fresh: bool) -> None:
    def got_url(url: str) -> None:
        _login_state.update(state="waiting", url=url)

    me = accounts.require().id
    try:
        tools = await rh_client.login(manual=False, open_browser=False, url_callback=got_url, fresh=fresh,
                                      pasted=_login_run["pasted"])
        _login_state.update(state="done", finished=time.time(), url=None, tools=len(tools))
        _bridge().login_problem = None
        await _bridge().rh.close()          # the next call uses the new login
        _ctx["account_cache"].clear()
        _accounts_cache.update(at=0.0, items=[])
        _pf.update(at=0.0, live=None, trades=None, error=None)
        log.info("Robinhood connected (%s tools)", len(tools))
    except asyncio.CancelledError:
        _login_state.update(state="idle", url=None, error="Login cancelled")
        raise
    except BaseException as exc:  # noqa: BLE001 - shown to the user
        leaf = _ctx["leaf"](exc)
        message = f"{type(leaf).__name__}: {leaf}"
        if isinstance(leaf, OSError) and getattr(leaf, "errno", None) in (98, 48, 10048):
            message = f"Port {config.OAUTH_CALLBACK_PORT} is busy. Close the other program and try again."
        elif isinstance(leaf, asyncio.TimeoutError):
            message = "The sign-in was not finished within 10 minutes. Start again."
        elif "state" in str(leaf).lower() and "mismatch" in str(leaf).lower():
            message = "That address belongs to a different sign-in. Start again and use the newest link."
        _login_state.update(state="error", error=message, url=None, finished=time.time())
        log.warning("Connecting Robinhood failed: %s", message)
    finally:
        if _login_owner["user_id"] == me:
            _login_owner["user_id"] = None


@api.post("/robinhood/login")
async def robinhood_login(request: Request):
    body = await _json(request)
    me = accounts.require().id
    task = _login_run["task"]
    if task and not task.done():
        return dict(_login_state)
    if _login_owner["user_id"] not in (None, me):
        raise HTTPException(status_code=409, detail="Another person is connecting Robinhood right now. Try again in a minute.")
    _login_owner["user_id"] = me
    _login_state.update(state="starting", url=None, error=None, started=time.time(), finished=None)
    _login_run["pasted"] = asyncio.get_running_loop().create_future()
    _login_run["task"] = asyncio.create_task(_run_login(bool(body.get("fresh"))))
    for _ in range(80):  # wait up to ~8 s for the link (or an instant finish)
        if _login_state["state"] != "starting":
            break
        await asyncio.sleep(0.1)
    return dict(_login_state)


@api.post("/robinhood/login/complete")
async def robinhood_login_complete(request: Request):
    """Finish the sign-in with the address the browser ended on (when it could not reach this computer)."""
    body = await _json(request)
    text = str(body.get("url") or "").strip()
    if "code=" not in text and "error=" not in text:
        raise HTTPException(status_code=400, detail="That is not the address Robinhood sent you to. Copy the whole address bar after you approve.")
    task, pasted = _login_run["task"], _login_run["pasted"]
    if not task or task.done() or pasted is None or pasted.done():
        raise HTTPException(status_code=400, detail="No sign-in is waiting. Start again.")
    pasted.set_result(text)
    for _ in range(150):  # up to ~15 s for Robinhood to exchange the code
        if _login_state["state"] in ("done", "error"):
            break
        await asyncio.sleep(0.1)
    return dict(_login_state)


@api.post("/robinhood/login/cancel")
async def robinhood_login_cancel():
    task = _login_run["task"]
    if task and not task.done():
        task.cancel()
    _login_state.update(state="idle", url=None)
    return dict(_login_state)


@api.post("/robinhood/logout")
async def robinhood_logout(request: Request):
    body = await _json(request)
    if body.get("confirm") != "DISCONNECT":
        raise HTTPException(status_code=400, detail="Type DISCONNECT to confirm")
    rh_client.AuthStore().clear()
    await _bridge().rh.close()
    _ctx["account_cache"].clear()
    _accounts_cache.update(at=0.0, items=[])
    _pf.update(at=0.0, live=None, trades=None, error=None)
    _bridge().login_problem = "Robinhood is not connected"
    log.warning("Robinhood disconnected")
    return _rh_token_info()


@api.get("/trade/accounts")
async def trade_accounts(refresh: bool = False):
    try:
        async with _bridge().rh.use() as session:
            trading = await _ctx["resolve_account"](session)
            accounts = await _list_accounts(session, refresh=refresh)
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)
    return {"accounts": accounts, "trading_account": trading}


# kind -> (tool, needs account, extra arguments)
DATA_TOOLS: dict[str, tuple[str, bool, dict[str, Any]]] = {
    "accounts": ("get_accounts", False, {}),
    "portfolio": ("get_portfolio", True, {}),
    "positions": ("get_equity_positions", True, {"nonzero": True}),
    "option_positions": ("get_option_positions", True, {"nonzero": True}),
    "equity_orders": ("get_equity_orders", True, {}),
    "option_orders": ("get_option_orders", True, {}),
    "approvals": ("get_trade_approvals", True, {}),
    "approval_setting": ("get_trade_approval_setting", True, {}),
    "realized_pnl": ("get_realized_pnl", True, {"span": "all"}),
    "trade_history": ("get_pnl_trade_history", True, {"span": "all"}),
}


@api.get("/robinhood/data/{kind}")
async def robinhood_data(kind: str, account: str = ""):
    if kind not in DATA_TOOLS:
        raise HTTPException(status_code=404, detail="Unknown data")
    tool, needs_account, extra = DATA_TOOLS[kind]
    try:
        async with _bridge().rh.use() as session:
            arguments = dict(extra)
            if needs_account:
                arguments["account_number"], _, _ = await _view_account(session, account)
            result = await session.call_tool(tool, arguments)
        data = rh_client.result_to_dict(result)
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)
    return {"kind": kind, "tool": tool, "account": arguments.get("account_number"), "fetched_at": time.time(), **data}


@api.get("/tools")
async def tools():
    items = _saved_tools()
    return {"items": [{"name": t.get("name"), "title": t.get("title"), "description": t.get("description"),
                       "read_only": (t.get("annotations") or {}).get("readOnlyHint"),
                       "args": list(((t.get("input_schema") or {}).get("properties") or {}).keys())} for t in items]}


@api.get("/tools/{name}")
async def tool_detail(name: str):
    tool = orders.find_tool(_saved_tools(), name)
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    return tool


@api.post("/tools/refresh")
async def tools_refresh():
    if brokers.broker() == brokers.GROWW:
        return {"count": len(groww_client.TOOLS)}     # fixed list, nothing to fetch
    try:
        items = await rh_client._list_tools(_bridge().rh)
        rh_client.save_tools(items)
    except Exception as exc:
        return _error_response(exc)
    return {"count": len(items)}
