"""Auto trading: subscribing to a ticker with your own money, and closing a position first."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Any

from fastapi import HTTPException, Request

import config
from app import brokers
from app.models import accounts
from app.brokers.robinhood import LoginRequired
from app.services import orders
from app.services import signals
from app.http.kernel import (
    _bridge, _call, _ctx, _json, _list_accounts, _norm_portfolio, _norm_positions, _shown_accounts,
    _token_info, api,
)

log = logging.getLogger("dashboard")



# ============================================================================= auto trading (every person)
async def _choices() -> tuple[str, list[dict[str, Any]]]:
    """(the trading account, the accounts a subscription may run in).

    Robinhood with email and password can trade every account of the login; Robinhood Agentic
    trades its one Agentic account. With both connected the list has all of them. Groww has one
    account, so that one is the only choice.
    """
    rh = _bridge().rh
    trading = await _ctx["resolve_account"](rh)
    items = await _list_accounts(rh)
    # every account the person shows that can take orders: all accounts of the email + password
    # login, and the Agentic account when that connection is there too
    usable = [a for a in _shown_accounts(items, trading) if a["tradable"] or a["account_number"] == trading]
    if not usable:
        usable = [{"account_number": trading, "type": None, "nickname": None, "tradable": True}]
    return trading, usable


def _sub_account(sub: dict[str, Any] | None, trading: str) -> str:
    """The account a subscription trades in (the trading account when none was chosen yet)."""
    return str((sub or {}).get("account") or trading)


async def _pick_account(wanted: Any) -> tuple[str, str]:
    """(the account asked for, the trading account). Raises when it cannot be used."""
    trading, usable = await _choices()
    wanted = str(wanted or "").strip() or trading
    if wanted not in {a["account_number"] for a in usable}:
        raise HTTPException(status_code=400, detail="That account cannot be used for a subscription. "
                                                    "Choose one of the accounts shown on the Robinhood page.")
    return wanted, trading


async def _room(skip_symbol: str | None = None, symbols: list[str] | None = None, account: str | None = None,
                trading: str | None = None) -> dict[str, Any]:
    """Money and positions in one broker account of the person, for subscription checks.

    available = buying power − cash already promised to the person's other subscriptions
    in that same account.
    """
    me = accounts.require()
    rh = _bridge().rh
    trading = trading or await _ctx["resolve_account"](rh)
    account = account or trading
    calls = [_call(rh, "get_portfolio", {"account_number": account}),
             _call(rh, "get_equity_positions", {"account_number": account, "nonzero": True})]
    if symbols:
        calls.append(_call(rh, "get_equity_quotes", {"symbols": symbols}))
    results = await asyncio.gather(*calls)
    folio, positions = results[0], results[1]
    label = brokers.broker_label()
    if folio.get("is_error"):
        raise HTTPException(status_code=502, detail=f"{label} did not report your balance. Try again in a moment.")
    buying_power = _norm_portfolio(folio).get("buying_power")
    if buying_power is None:
        raise HTTPException(status_code=502, detail=f"{label} did not report your buying power. Try again in a moment.")
    held = {} if positions.get("is_error") else {p["symbol"].upper(): p["quantity"] for p in _norm_positions(positions) if p["quantity"] > 0}
    reserved = round(sum(x["cash_left"] for x in accounts.user_subscriptions(me.id, brokers.market(me.id))
                         if x["symbol"] != skip_symbol and _sub_account(x, trading) == account), 2)
    prices: dict[str, float] = {}
    if symbols and len(results) > 2:
        session = signals.market_session_for(brokers.market())
        for sym in symbols:
            q = signals._quote_from(results[2], sym, _ctx["walk"])
            price = (q.get("extended") if session != "regular_hours" and q.get("extended") else None) or q.get("last") or q.get("ask")
            if price:
                prices[sym] = price
    return {"buying_power": round(buying_power, 2), "reserved": reserved, "available": round(max(0.0, buying_power - reserved), 2),
            "held": held, "prices": prices, "account": account}


def _min_amount(price: float | None) -> float:
    """At least the market's minimum, and enough for one whole share after the kept-back part."""
    smallest = accounts.min_invest()
    if not price:
        return smallest
    return max(smallest, math.ceil(price / (1 - accounts.reinvest_buffer()) + 0.01))


@api.get("/auto")
async def auto_view():
    me = accounts.require()
    market = brokers.market(me.id)
    subs = {s["symbol"]: s for s in accounts.user_subscriptions(me.id, market)}
    rows = [{"symbol": t["symbol"], "name": t["name"], "market": t["market"], "enabled": t["enabled"],
             "subscribers": t["subscribers"], "subscription": subs.get(t["symbol"])}
            for t in accounts.list_tickers(market=market) if t["enabled"] or t["symbol"] in subs]
    connected = _token_info()["logged_in"] and not _bridge().login_problem
    room: dict[str, Any] | None = None
    room_error = None
    trading: str | None = None
    choices: list[dict[str, Any]] = []
    rooms: dict[str, dict[str, Any]] = {}
    if connected:
        try:
            trading, choices = await _choices()
            symbols = [r["symbol"] for r in rows] or None
            room = await _room(symbols=symbols, account=trading, trading=trading)
            rooms[trading] = room
            # the other accounts a subscription can run in: their own balance and positions
            others = [a["account_number"] for a in choices if a["account_number"] != trading]
            found = await asyncio.gather(*(_room(account=number, trading=trading) for number in others), return_exceptions=True)
            for number, item in zip(others, found):
                if isinstance(item, dict):
                    rooms[number] = item
        except HTTPException as exc:
            room_error = exc.detail
        except Exception as exc:  # noqa: BLE001
            leaf = _ctx["leaf"](exc)
            room_error = (str(leaf) if isinstance(leaf, LoginRequired)
                          else f"Could not read {brokers.broker_label()}: {leaf}")
            if isinstance(leaf, LoginRequired):
                connected = False
    for r in rows:
        price = (room or {}).get("prices", {}).get(r["symbol"])
        r["price"] = price
        r["min_amount"] = _min_amount(price)
        r["held_in_robinhood"] = (room or {}).get("held", {}).get(r["symbol"])
        r["held_by_account"] = {number: item["held"][r["symbol"]] for number, item in rooms.items() if item["held"].get(r["symbol"])}
        if r["subscription"] and trading:
            r["subscription"]["account"] = _sub_account(r["subscription"], trading)
    account_rows = [{"account_number": a["account_number"], "type": a.get("type"), "nickname": a.get("nickname"),
                     "connection": a.get("connection"), "connection_label": a.get("connection_label"),
                     "agent_account": a.get("agent_account", False),
                     "trading": a["account_number"] == trading,
                     "available": rooms.get(a["account_number"], {}).get("available"),
                     "buying_power": rooms.get(a["account_number"], {}).get("buying_power"),
                     "reserved": rooms.get(a["account_number"], {}).get("reserved")} for a in choices]
    return {"accounts": account_rows, "trading_account": trading, "can_choose_account": len(account_rows) > 1,"tickers": rows, "buffer": accounts.reinvest_buffer(), "paused": config.TRADING_PAUSED, "connected": connected,
            "session": signals.market_session_for(market), "history": accounts.user_signal_results(me.id, 15),
            "min": accounts.min_invest(), **brokers.public_info(),
            "available": (room or {}).get("available"), "buying_power": (room or {}).get("buying_power"),
            "reserved": (room or {}).get("reserved"), "room_error": room_error}


def _parse_amount(value: Any) -> float:
    try:
        return round(float(str(value).replace(",", "").replace("$", "").replace("₹", "").strip()), 2)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400,
                            detail=f"Enter the amount, for example {brokers.symbol()}5000") from None


async def _check_room(symbol: str, amount: float, *, changing: dict[str, Any] | None = None, account: str | None = None,
                      trading: str | None = None, moving: bool = False) -> None:
    """All checks before money is promised to a subscription in `account`. Raises HTTPException
    with a plain message. `moving`: an existing subscription is moved to this account."""
    label, sign = brokers.broker_label(), brokers.symbol()
    smallest = accounts.min_invest()
    if not _token_info()["logged_in"] or _bridge().login_problem:
        raise HTTPException(status_code=400, detail=f"Connect your {label} account first, then subscribe.")
    if amount < smallest:
        raise HTTPException(status_code=400, detail=f"The minimum subscription is {sign}{smallest:,.0f}.")
    try:
        room = await _room(skip_symbol=symbol if changing else None, symbols=[symbol], account=account, trading=trading)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Could not check your {label} balance: {_ctx['leaf'](exc)}") from None
    held = room["held"].get(symbol)
    where = f"{label} account" if brokers.broker() == brokers.GROWW else f"{label} account ...{str(room['account'])[-4:]}"
    if held and (moving or not changing):
        raise HTTPException(status_code=400, detail=f"You already have an open {symbol} position in your {where} ({held:g} shares). "
                                                    f"Please close the open position to subscribe.")
    if amount > room["available"]:
        promised = (f" ({sign}{room['reserved']:,.2f} of your {sign}{room['buying_power']:,.2f} is already set aside "
                    "for your other subscriptions)") if room["reserved"] else ""
        raise HTTPException(status_code=400, detail=f"Only {sign}{room['available']:,.2f} is available to trade in your "
                                                    f"{where}{promised}. Please add balance or reduce the subscription size.")
    price = room["prices"].get(symbol)
    if price and amount * (1 - accounts.reinvest_buffer()) < price:
        raise HTTPException(status_code=400, detail=f"{sign}{amount:,.2f} is not enough for one share of {symbol} "
                                                    f"({sign}{price:,.2f}). Subscribe with at least {sign}{_min_amount(price):,.0f}.")


@api.post("/auto/{symbol}")
async def auto_change(symbol: str, request: Request):
    body = await _json(request)
    me = accounts.require()
    symbol = symbol.upper()
    try:
        action = body.get("action")
        if action in ("subscribe", "follow"):
            amount = _parse_amount(body.get("amount"))
            if accounts.get_subscription(me.id, symbol):
                raise accounts.AccountError(f"You are already subscribed to {symbol}")
            if not _token_info()["logged_in"] or _bridge().login_problem:
                raise HTTPException(status_code=400, detail=f"Connect your {brokers.broker_label()} account first, then subscribe.")
            account, trading = await _pick_account(body.get("account"))
            await _check_room(symbol, amount, account=account, trading=trading)
            sub = accounts.subscribe(me.id, symbol, amount, account)
            log.info("Subscribed to %s with %s in account ...%s", symbol, brokers.money(sub["capital_start"]), account[-4:])
        elif action == "amount":
            amount = _parse_amount(body.get("amount"))
            current = accounts.get_subscription(me.id, symbol)
            if not current:
                raise accounts.AccountError(f"You are not subscribed to {symbol}")
            await _check_room(symbol, amount, changing=current, account=current.get("account") or None)
            sub = accounts.change_amount(me.id, symbol, amount)
            log.info("Subscription size for %s changed to %s", symbol, brokers.money(sub["capital_start"]))
        elif action == "account":
            # move the subscription to another account: only while it holds nothing
            current = accounts.get_subscription(me.id, symbol)
            if not current:
                raise accounts.AccountError(f"You are not subscribed to {symbol}")
            if current["state"] != "flat":
                raise accounts.AccountError("The account can be changed only while no shares are held (after a sell)")
            account, trading = await _pick_account(body.get("account"))
            if account != _sub_account(current, trading):
                await _check_room(symbol, current["capital"], changing=current, account=account, trading=trading, moving=True)
            accounts.set_subscription_account(me.id, symbol, account)
            log.info("%s subscription moved to account ...%s", symbol, account[-4:])
        elif action in ("pause", "resume"):
            accounts.set_subscription_active(me.id, symbol, action == "resume")
            log.info("%s subscription %s", symbol, "resumed" if action == "resume" else "paused")
        elif action in ("stop", "unsubscribe"):
            accounts.unsubscribe(me.id, symbol, keep_shares=bool(body.get("keep_shares")))
            log.info("Unsubscribed from %s", symbol)
        else:
            raise HTTPException(status_code=400, detail="Unknown action")
    except accounts.AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"ok": True}


@api.post("/auto/{symbol}/close-position")
async def auto_close_position(symbol: str, request: Request):
    """Sell the whole Robinhood position in this ticker in one click, so the person can subscribe.

    Regular hours: market order. Extended hours / 24 hour market: limit at the bid (only limit
    orders run there). Market closed: market order that waits for the next regular open.
    """
    body = await _json(request)
    if body.get("confirm") != "CLOSE":
        raise HTTPException(status_code=400, detail="Confirmation missing")
    me = accounts.require()
    symbol = symbol.upper()
    if not accounts.TICKER_RE.match(symbol):
        raise HTTPException(status_code=400, detail="Bad ticker")
    if not _token_info()["logged_in"] or _bridge().login_problem:
        raise HTTPException(status_code=400, detail=f"Connect your {brokers.broker_label()} account first.")
    sub = accounts.get_subscription(me.id, symbol)
    if sub and sub["state"] != "flat":
        raise HTTPException(status_code=400, detail=f"Your {symbol} subscription holds these shares. It sells them on the next sell signal.")
    rh = _bridge().rh
    try:
        account, _ = await _pick_account(body.get("account"))     # the account the person wants to subscribe in
        positions, quote = await asyncio.gather(
            _call(rh, "get_equity_positions", {"account_number": account, "nonzero": True}),
            _call(rh, "get_equity_quotes", {"symbols": [symbol]}))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"Could not read {brokers.broker_label()}: {_ctx['leaf'](exc)}") from None
    pos = next((p for p in _norm_positions(positions) if p["symbol"].upper() == symbol), None)
    if not pos or pos["quantity"] <= 0:
        return {"status": "nothing", "detail": f"There is no open {symbol} position any more. You can subscribe now."}
    qty = pos["available"] if pos["available"] is not None else pos["quantity"]
    if qty <= 0:
        raise HTTPException(status_code=400, detail=f"Your {symbol} shares are already in an open sell order. Wait for it, or cancel it on the Trade page.")

    session = signals.market_session_for(brokers.market())
    if not brokers.info()["fractional"]:
        qty = math.floor(qty + 1e-9)
        if qty < 1:
            raise HTTPException(status_code=400, detail=f"Less than one whole {symbol} share is free to sell.")
    payload: dict[str, Any] = {"symbol": symbol, "side": "sell", "qty": qty, "order_type": "market", "id": f"close-{symbol}-{int(time.time())}"}
    how = "market order"
    if session in ("extended_hours", "all_day_hours"):
        whole = math.floor(qty + 1e-9)
        if whole < 1:
            raise HTTPException(status_code=400, detail=f"Only whole shares can be sold in {signals.SESSION_WORDS[session]}. "
                                                        f"Your {qty:g} {symbol} can be sold when regular hours open (9:30 AM ET).")
        q = signals._quote_from(quote, symbol, _ctx["walk"])
        price = q.get("bid") or q.get("extended") or q.get("last")
        if not price:
            raise HTTPException(status_code=502, detail=f"{brokers.broker_label()} has no price for {symbol} right now. "
                                                        "Try again in a moment.")
        payload.update(qty=whole, order_type="limit", limit_price=signals._round_price(price, "sell"), market_hours=session)
        how = f"limit order at {brokers.money(payload['limit_price'])} (the bid) in {signals.SESSION_WORDS[session]}"
    try:
        signal = orders.parse_signal(payload, available_assets=set(orders.load_templates()), enforce_limits=False)
    except (orders.SignalError, orders.TemplateError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    log.warning("Closing the %s position from Auto trading: SELL %g with a %s", symbol, payload["qty"], how)
    entry = await _ctx["execute_signal"](signal, _bridge().tokens, dry_run=False, account=account)
    _ctx["journal"](entry, source="manual", live=True)
    if not entry.get("placed"):
        reason = entry.get("error") or entry.get("note") or f"{brokers.broker_label()} did not accept the order"
        for prefix in ("Robinhood refused the order: ", "Groww refused the order: "):
            reason = reason.replace(prefix, "")
        raise HTTPException(status_code=400, detail=f"The {symbol} position was not closed: {reason}")
    _bridge().guards.count_live_order()
    _bridge().track_soon()
    left = round(pos["quantity"] - payload["qty"], 6)
    return {"status": "placed", "order_id": entry.get("db_id"), "qty": payload["qty"], "how": how, "session": session,
            "left": left if left > 1e-9 else 0,
            "detail": f"Selling {payload['qty']:g} {symbol} with a {how}." + (" The market is closed, so it fills when regular hours open." if session == "closed" else "")}
