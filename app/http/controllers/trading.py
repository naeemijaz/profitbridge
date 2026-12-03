"""The manual trading desk: account snapshot, quotes, review, cancel, and the order tester."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

import config
from app import brokers
from app.brokers import robinhood as rh_client
from app.services import orders
from app.http.kernel import (
    _bridge, _call, _ctx, _dicts, _empty_section, _error_response, _json, _norm_option_positions, _norm_orders,
    _norm_portfolio, _norm_positions, _pick, _saved_tools, _section, _to_float, _view_account, api,
)

log = logging.getLogger("dashboard")



@api.get("/trade/snapshot")
async def trade_snapshot(account: str = ""):
    """Account, buying power, positions and open orders in one Robinhood session.

    `account` may be any of your accounts (read-only view). Orders always go to the
    one account Robinhood lets the agent trade.
    """
    try:
        async with _bridge().rh.use() as session:
            account, trading, accounts = await _view_account(session, account)
            base = {"account_number": account}
            wants_options = brokers.info()["options"]
            portfolio, positions, option_positions, equity_orders, option_orders = await asyncio.gather(
                _call(session, "get_portfolio", base),
                _call(session, "get_equity_positions", {**base, "nonzero": True}),
                _call(session, "get_option_positions", {**base, "nonzero": True}) if wants_options else _empty_section(),
                _call(session, "get_equity_orders", {**base, "state_group": "open"}),
                _call(session, "get_option_orders", {**base, "state_group": "open"}) if wants_options else _empty_section(),
            )
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)
    return {
        "account": account,
        "trading_account": trading,
        "tradable": account == trading,
        "accounts": accounts,
        "fetched_at": time.time(),
        "dry_run": config.DRY_RUN,
        **brokers.public_info(),
        "portfolio": _section(portfolio, _norm_portfolio(portfolio)),
        "positions": _section(positions, _norm_positions(positions)),
        "option_positions": _section(option_positions, _norm_option_positions(option_positions)),
        "open_orders": {
            "items": _norm_orders(equity_orders, "equity") + _norm_orders(option_orders, "option"),
            "error": _section(equity_orders, None)["error"] or _section(option_orders, None)["error"],
        },
    }


@api.get("/trade/quote")
async def trade_quote(symbol: str):
    symbol = symbol.strip().upper().split(":")[-1]
    if not orders.SYMBOL_RE.match(symbol):
        raise HTTPException(status_code=400, detail="Bad symbol")
    try:
        data = rh_client.result_to_dict(await _bridge().rh.call_tool("get_equity_quotes", {"symbols": [symbol]}))
    except Exception as exc:
        return _error_response(exc)
    quote: dict[str, Any] = {"symbol": symbol}
    for d in _dicts(data):
        for name, keys in (("last", ("last_trade_price", "last_price", "price", "mark_price")), ("bid", ("bid_price", "bid")),
                           ("ask", ("ask_price", "ask")), ("previous_close", ("previous_close", "adjusted_previous_close", "close")),
                           ("last_extended", ("last_extended_hours_trade_price", "last_non_reg_trade_price")),
                           ("bid_size", ("bid_size",)), ("ask_size", ("ask_size",))):
            if name not in quote:
                value = _to_float(_pick(d, *keys))
                if value is not None:
                    quote[name] = value
    for side in ("bid", "ask"):          # Robinhood shows 0.00 when there is no bid or ask (e.g. overnight)
        if quote.get(side) is not None and quote[side] <= 0:
            quote.pop(side)
    return {"quote": quote, "fetched_at": time.time(), "is_error": data.get("is_error"),
            **brokers.public_info(), "raw": data.get("structured") or data.get("content")}


def _manual_signal(body: dict[str, Any]) -> orders.Signal:
    payload = body.get("payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be an object")
    payload = {k: v for k, v in payload.items() if v not in (None, "")}
    try:
        return orders.parse_signal(payload, available_assets=set(orders.load_templates()), enforce_limits=False)
    except (orders.SignalError, orders.TemplateError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@api.post("/trade/review")
async def trade_review(request: Request):
    """Ask Robinhood to simulate the order (quote + pre-trade checks). Nothing is placed."""
    signal = _manual_signal(await _json(request))
    try:
        templates = orders.load_templates()
        async with _bridge().rh.use() as session:
            account = await _ctx["resolve_account"](session)
            if orders.needs_option_lookup(signal, templates):
                signal.extra["option_id"] = await _ctx["resolve_option"](session, signal)
            tool, arguments = orders.build_tool_call(signal, templates, account)
            review_tool = tool.replace("place_", "review_", 1)
            info = orders.find_tool(_saved_tools(), review_tool)
            if not info:
                raise orders.TemplateError(f"Robinhood has no tool named '{review_tool}'. Reload the tools list.")
            allowed = set((info.get("input_schema") or {}).get("properties") or {})
            arguments = {k: v for k, v in arguments.items() if k in allowed and k != "ref_id"}
            problems = orders.validate_args(info.get("input_schema"), arguments)
            if problems:
                return JSONResponse({"detail": "; ".join(problems)}, status_code=400)
            result = rh_client.result_to_dict(await session.call_tool(review_tool, arguments))
    except Exception as exc:
        return _error_response(exc)
    return {"summary": signal.summary(), "tool": review_tool, "arguments": arguments, "result": result}


@api.post("/trade/cancel")
async def trade_cancel(request: Request):
    body = await _json(request)
    kind = body.get("kind")
    order_id = str(body.get("order_id") or "")
    if kind not in ("equity", "option") or not re.match(r"^[A-Za-z0-9-]{6,64}$", order_id):
        raise HTTPException(status_code=400, detail="Bad order")
    if body.get("confirm") != "CANCEL":
        raise HTTPException(status_code=400, detail="Confirmation missing")
    try:
        async with _bridge().rh.use() as session:
            account = await _ctx["resolve_account"](session)
            result = rh_client.result_to_dict(await session.call_tool(
                "cancel_equity_order" if kind == "equity" else "cancel_option_order",
                {"account_number": account, "order_id": order_id}))
    except Exception as exc:
        return _error_response(exc)
    log.warning("Cancel requested from the dashboard for %s order %s -> %s", kind, order_id,
                "error" if result["is_error"] else "ok")
    return result


# ============================================================================= test order
@api.post("/test-order")
async def test_order(request: Request):
    body = await _json(request)
    payload = body.get("payload")
    live = bool(body.get("live"))
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be an object")
    if live and body.get("confirm") != "PLACE":
        raise HTTPException(status_code=400, detail="Type PLACE to confirm a real order")
    manual = bool(body.get("manual"))  # placed by hand on the Trade page: alert limits do not apply
    payload = {k: v for k, v in payload.items() if v not in (None, "")}
    try:
        signal = orders.parse_signal(payload, available_assets=set(orders.load_templates()), enforce_limits=not manual)
    except (orders.SignalError, orders.TemplateError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    if live:
        log.warning("REAL order requested from the dashboard: %s", signal.summary())
    entry = await _ctx["execute_signal"](signal, _bridge().tokens, dry_run=not live)
    _ctx["journal"](entry, source="manual" if manual else "dashboard", live=live)
    if entry.get("placed") and live:
        _bridge().guards.count_live_order()
        _bridge().track_soon()
    log.log(logging.INFO if entry.get("placed") or entry.get("status") == "dry_run" else logging.WARNING,
            "[%s] Dashboard %s: %s -> %s %s", entry["ref_id"][:8], "LIVE order" if live else "dry run",
            entry.get("summary"), entry.get("status"), entry.get("error") or entry.get("note") or "")
    return entry
