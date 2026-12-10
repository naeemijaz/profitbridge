"""
Admin signals: one TradingView webhook for the whole app, traded in every account that follows the ticker.

Flow
  TradingView ─► POST /webhook  {"secret": <signal secret>, "ticker": "SOXL", "side": "buy"}
             ─► the ticker must be in the administrator's list
             ─► every active subscription of that ticker gets its own order, in its own Robinhood account

Money per subscription (each person, each ticker, kept separately)
  capital    starts at the amount the person chose, e.g. $5,000
  BUY        spend capital × (1 − buffer) on whole shares, e.g. 95 % of $5,000 = $4,750
  SELL       sell exactly the shares this subscription bought
  after it   capital = cash left + money from the sale, so profit is reinvested and a loss
             makes the next buy smaller
  Only one position at a time: a BUY while holding, or a SELL while flat, is skipped.

Orders: market in regular hours; a limit at the ask (buy) / bid (sell) in extended hours and the
24 hour market, because Robinhood runs only limit orders there. When the market is closed the
signal is skipped and recorded.

Two markets are supported. A ticker belongs to one of them and only people whose broker
trades that market get an order:

    US  ->  Robinhood, New York hours, extended hours and the 24 hour market
    IN  ->  Groww, NSE / BSE, 9:15 - 15:30 India time, regular hours only
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import time
from typing import Any

from app.models import accounts
from app import brokers
from app.models import database as db
from app.services import orders
from app.brokers import robinhood as rh_client

from app.brokers.robinhood import LoginRequired

log = logging.getLogger("bridge.signals")

SETTLE_SECONDS = 90         # how long a signal waits for the order of the signal before it
READ_TRIES = 3              # reading the price / the position before an order: tries ...
READ_PAUSE_SECONDS = 2      # ... and the pause between them
RECOVER_SECONDS = 180       # a signal interrupted by a restart is still traded if it is younger than this

# ----------------------------------------------------------------------------- market sessions (New York time)
# Robinhood: regular 9:30-16:00, extended 7:00-9:30 and 16:00-20:00, 24 hour market 20:00-7:00
# (the evening before a trading day). Half days: regular until 13:00, after-hours until 17:00.
# NYSE holidays and half days published by ICE for 2026-2028.
NYSE_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
    "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29", "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23", "2028-12-25",
}
NYSE_HALF_DAYS = {"2026-11-27", "2026-12-24", "2027-11-26", "2028-07-03", "2028-11-24"}


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def new_york_now(now: dt.datetime | None = None) -> dt.datetime:
    """New York wall-clock time without needing a time-zone database (US daylight-saving rules)."""
    utc = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    start = dt.datetime.combine(_nth_sunday(utc.year, 3, 2), dt.time(7), dt.timezone.utc)    # 2:00 EST
    end = dt.datetime.combine(_nth_sunday(utc.year, 11, 1), dt.time(6), dt.timezone.utc)     # 2:00 EDT
    return (utc + dt.timedelta(hours=-4 if start <= utc < end else -5)).replace(tzinfo=None)


def _trading_day(day: dt.date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in NYSE_HOLIDAYS


def market_session(now: dt.datetime | None = None) -> str:
    """regular_hours, extended_hours, all_day_hours or closed."""
    ny = new_york_now(now)
    day, minutes = ny.date(), ny.hour * 60 + ny.minute
    if _trading_day(day):
        half = day.isoformat() in NYSE_HALF_DAYS
        close, after_end = (13 * 60, 17 * 60) if half else (16 * 60, 20 * 60)
        if minutes < 7 * 60:
            return "all_day_hours"
        if minutes < 9 * 60 + 30:
            return "extended_hours"
        if minutes < close:
            return "regular_hours"
        if minutes < after_end:
            return "extended_hours"
    if minutes >= 20 * 60 and _trading_day(day + dt.timedelta(days=1)):
        return "all_day_hours"
    return "closed"


# ----------------------------------------------------------------------------- India (NSE / BSE)
# Equity trading runs 9:15 - 15:30 India time, Monday to Friday. India does not use daylight
# saving, so the offset is always UTC+5:30. There are no extended hours for normal orders.
# Exchange holidays change every year, so they are not hardcoded: put them in the dashboard
# (Tickers page) or in NSE_HOLIDAYS in .env as a comma separated list of YYYY-MM-DD dates.
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDIA_OPEN_MINUTE = 9 * 60 + 15
INDIA_CLOSE_MINUTE = 15 * 60 + 30


def india_now(now: dt.datetime | None = None) -> dt.datetime:
    return (now or dt.datetime.now(dt.timezone.utc)).astimezone(IST).replace(tzinfo=None)


def india_holidays() -> set[str]:
    import os

    raw = accounts.meta_get("nse_holidays") or os.getenv("NSE_HOLIDAYS", "")
    return {part.strip() for part in str(raw).replace(";", ",").split(",") if part.strip()}


def india_session(now: dt.datetime | None = None) -> str:
    """regular_hours or closed."""
    ist = india_now(now)
    day, minutes = ist.date(), ist.hour * 60 + ist.minute
    if day.weekday() >= 5 or day.isoformat() in india_holidays():
        return "closed"
    return "regular_hours" if INDIA_OPEN_MINUTE <= minutes < INDIA_CLOSE_MINUTE else "closed"


def market_session_for(market: str, now: dt.datetime | None = None) -> str:
    return india_session(now) if str(market).upper() == "IN" else market_session(now)


SESSION_WORDS = {"regular_hours": "regular hours", "extended_hours": "extended hours", "all_day_hours": "the 24 hour market"}


# ----------------------------------------------------------------------------- reading the alert
SIDE_WORDS = {"buy": "buy", "long": "buy", "enter": "buy", "entry": "buy", "open": "buy",
              "sell": "sell", "exit": "sell", "close": "sell", "flat": "sell", "short": "sell"}


class SignalError(ValueError):
    pass


def read_alert(payload: dict[str, Any]) -> tuple[str, str, float | None]:
    # "Ticker", "SIDE" ... : the names are read without caring about capitals, so an alert
    # typed a little differently in TradingView is still understood
    payload = {str(k).strip().lower(): v for k, v in payload.items()}
    raw = str(payload.get("ticker") or payload.get("symbol") or "").strip().upper().split(":")[-1]
    if not accounts.TICKER_RE.match(raw):
        raise SignalError(f"bad ticker {raw!r}")
    side = SIDE_WORDS.get(str(payload.get("side") or payload.get("action") or "").strip().lower())
    if not side:
        raise SignalError("side must be buy or sell")
    try:
        price = float(payload["price"]) if payload.get("price") not in (None, "") else None
    except (TypeError, ValueError):
        price = None
    return raw, side, price


_recent: dict[tuple, float] = {}
DUPLICATE_SECONDS = 15          # the same ticker and side again this soon is the same alert sent twice
DUPLICATE_ID_SECONDS = 600      # the same alert id for the same ticker and side


def duplicate(symbol: str, side: str, alert_id: str | None) -> bool:
    """TradingView sometimes sends the same alert twice. Dropped as a repeat:

      * the same ticker and side within 15 seconds
      * the same alert "id" for the same ticker and side within 10 minutes

    The id is tied to the ticker and the side on purpose: an alert message with a fixed id
    (not {{timenow}}) must never make the opposite signal, or another ticker, look like a repeat.
    """
    now = time.time()
    for key in [k for k, t in _recent.items() if now - t > DUPLICATE_ID_SECONDS]:
        del _recent[key]
    keys = [((symbol, side), DUPLICATE_SECONDS)] + ([(("id", alert_id, symbol, side), DUPLICATE_ID_SECONDS)] if alert_id else [])
    if any(key in _recent and now - _recent[key] < window for key, window in keys):
        return True
    for key, _ in keys:
        _recent[key] = now
    return False


# ----------------------------------------------------------------------------- one account
def _round_price(price: float, side: str) -> float:
    step = 100 if price >= 1 else 10000
    return (math.ceil(price * step - 1e-9) if side == "buy" else math.floor(price * step + 1e-9)) / step


def _quote_from(data: dict[str, Any], symbol: str, walk) -> dict[str, float]:
    quote: dict[str, float] = {}
    for d in walk([data.get("structured"), data.get("content")]):
        if str(d.get("symbol") or "").upper() != symbol:
            continue
        for name, keys in (("last", ("last_trade_price", "last_price", "price")), ("bid", ("bid_price", "bid")),
                           ("ask", ("ask_price", "ask")), ("extended", ("last_extended_hours_trade_price",))):
            for key in keys:
                try:
                    value = float(d.get(key)) if d.get(key) not in (None, "") else None
                except (TypeError, ValueError):
                    value = None
                if value and value > 0 and name not in quote:
                    quote[name] = value
    return quote


def _reference_price(quote: dict[str, float], side: str, session: str) -> float | None:
    """The price the order size is worked out from: the ask for a buy, the bid for a sell,
    otherwise the last trade of this session."""
    return quote.get("ask" if side == "buy" else "bid") or quote.get("extended" if session != "regular_hours" else "last") or quote.get("last")


def _held_shares(data: dict[str, Any], symbol: str, walk) -> float | None:
    for d in walk([data.get("structured"), data.get("content")]):
        if str(d.get("symbol") or "").upper() == symbol and d.get("quantity") not in (None, ""):
            try:
                available = d.get("shares_available_for_sells", d.get("shares_available_for_sale"))
                return float(available if available not in (None, "") else d["quantity"])
            except (TypeError, ValueError):
                return None
    return 0.0


def _plain_error(entry: dict[str, Any]) -> str:
    text = entry.get("error") or entry.get("note") or entry.get("status") or "not placed"
    for prefix in ("Robinhood refused the order: ", "Groww refused the order: "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text


async def trade_for_subscription(ctx: dict[str, Any], bridge, sub: dict[str, Any], signal_id: int, side: str) -> dict[str, Any]:
    """Runs as the subscriber (accounts.current). Places this person's order for the signal."""
    import config  # personal settings of this user

    symbol = sub["symbol"]
    market = brokers.market()
    sign = brokers.symbol()
    if config.TRADING_PAUSED:
        return {"status": "skipped", "detail": "Auto trading is paused by this person"}
    if not sub["active"]:
        return {"status": "skipped", "detail": "This subscription is paused"}

    # A signal can arrive while the order of the signal before it is still on its way: a SELL
    # seconds after the BUY, or a new BUY right behind a SELL. Skipping it would lose the signal
    # (and could leave a position open), so it waits here until that order has finished.
    waiting_for = {"sell": "buying", "buy": "selling"}[side]
    if sub["state"] == waiting_for:
        log.info("Signal #%s: %s %s waits for the %s order before it", signal_id, side.upper(), symbol,
                 "buy" if waiting_for == "buying" else "sell")
        deadline = time.monotonic() + SETTLE_SECONDS
        while sub["state"] == waiting_for and time.monotonic() < deadline:
            bridge.track_soon()                     # look at the working order now, not at the next round
            await asyncio.sleep(1)
            sub = accounts.get_subscription(sub["user_id"], symbol) or sub
        if sub["state"] == waiting_for:
            before = "buy" if waiting_for == "buying" else "sell"
            return {"status": "failed", "detail": f"The {before} order before this signal was still working after "
                                                  f"{SETTLE_SECONDS} seconds, so this {side.upper()} was not placed. Check the position."}
    if side == "buy" and sub["state"] != "flat":
        return {"status": "skipped", "detail": "Already holding (or an order is still working)"}
    if side == "sell" and sub["state"] != "long":
        return {"status": "skipped", "detail": {"flat": "Nothing to sell", "selling": "A sell order is already working"}.get(sub["state"], "The buy order is still working")}
    session = market_session_for(market)
    if session == "closed":
        return {"status": "skipped", "detail": "Market closed"}

    walk = ctx["walk"]
    # Reading the price and the position sends nothing, so a hiccup at the broker is simply
    # tried again instead of losing the signal.
    account, quote, held, problem = sub.get("account"), {}, None, ""
    for attempt in range(1, READ_TRIES + 1):
        try:
            # Every subscription trades in the account chosen for it. One made before that choice
            # existed uses the trading account, and keeps it from now on.
            if not account:
                account = await ctx["resolve_account"](bridge.rh)
                accounts.update_subscription(sub["id"], account=account)
            quote_data = rh_client.result_to_dict(await bridge.rh.call_tool("get_equity_quotes", {"symbols": [symbol]}))
            quote = _quote_from(quote_data, symbol, walk)
            if side == "sell":
                positions = rh_client.result_to_dict(await bridge.rh.call_tool(
                    "get_equity_positions", {"account_number": account, "nonzero": True}))
                if positions.get("is_error"):
                    raise RuntimeError(str((positions.get("content") or ["positions could not be read"])[0])[:200])
                held = _held_shares(positions, symbol, walk)
            problem = "" if _reference_price(quote, side, session) else f"No price for {symbol} right now"
        except LoginRequired as exc:
            return {"status": "failed", "detail": f"Could not read {brokers.broker_label()}: {exc}"}
        except Exception as exc:  # noqa: BLE001
            problem = f"Could not read {brokers.broker_label()}: {ctx['leaf'](exc)}"
        if not problem:
            break
        if attempt < READ_TRIES:
            log.info("Signal #%s: %s (try %s of %s), trying again", signal_id, problem, attempt, READ_TRIES)
            await asyncio.sleep(READ_PAUSE_SECONDS)
    if problem:
        return {"status": "failed", "detail": problem}
    reference = _reference_price(quote, side, session)

    whole_only = not brokers.info()["fractional"]
    if side == "buy":
        budget = sub["capital"] * (1 - accounts.reinvest_buffer())
        qty = math.floor(budget / reference)
        if qty < 1:
            return {"status": "skipped",
                    "detail": f"{sign}{sub['capital']:,.2f} is not enough for one share at {sign}{reference:,.2f}"}
    else:
        qty = sub["qty"]
        if held is not None and held < qty:
            if held < 1:
                return {"status": "failed", "detail": f"The {symbol} shares are no longer in account ...{str(account)[-4:]} (sold outside ProfitBridge?)"}
            qty = math.floor(held)
        if session != "regular_hours" or whole_only:
            qty = math.floor(qty)
        if qty < 1:
            return {"status": "failed", "detail": f"Less than one whole {symbol} share is free to sell right now"}

    payload: dict[str, Any] = {"symbol": symbol, "side": side, "qty": qty, "order_type": "market", "id": f"signal-{signal_id}"}
    if session != "regular_hours":
        payload.update(order_type="limit", limit_price=_round_price(reference, side), market_hours=session)
    try:
        signal = orders.parse_signal(payload, available_assets=set(orders.load_templates()), enforce_limits=False)
    except (orders.SignalError, orders.TemplateError) as exc:
        return {"status": "failed", "detail": str(exc)}

    entry = await ctx["execute_signal"](signal, bridge.tokens, dry_run=False, account=account)
    entry.setdefault("note", f"Signal #{signal_id} for {symbol}")
    ctx["journal"](entry, source="signal", live=True)
    if not entry.get("placed"):
        accounts.update_subscription(sub["id"], last_note=f"{side.upper()} not placed: {_plain_error(entry)}")
        return {"status": "failed", "detail": _plain_error(entry), "qty": qty}

    bridge.guards.count_live_order()
    bridge.track_soon()
    accounts.update_subscription(sub["id"], state="buying" if side == "buy" else "selling", pending_order=entry.get("db_id"),
                                 last_note=f"{side.upper()} {qty:g} {symbol} sent")
    how = "at market" if session == "regular_hours" else f"limit {payload['limit_price']} in {SESSION_WORDS[session]}"
    log.info("Signal #%s: %s %g %s %s in account ...%s", signal_id, side.upper(), qty, symbol, how, str(account)[-4:])
    return {"status": "placed", "detail": f"{side.upper()} {qty:g} {how}", "qty": qty, "order_id": entry.get("db_id")}


# ----------------------------------------------------------------------------- the whole signal
async def run_signal(ctx: dict[str, Any], signal_id: int, symbol: str, side: str,
                     skip_users: set[int] | None = None) -> dict[str, int]:
    """Trade one accepted signal in every account that follows the ticker. Whatever happens, the
    signal ends with a recorded outcome: it is never left as "received"."""
    try:
        return await _run_signal(ctx, signal_id, symbol, side, skip_users or set())
    except asyncio.CancelledError:
        # The server is stopping. The signal stays "received"; recover_signals() picks it up
        # when ProfitBridge starts again.
        log.warning("Signal #%s %s %s was interrupted by a shutdown", signal_id, side.upper(), symbol)
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("Signal #%s %s %s stopped with an error", signal_id, side.upper(), symbol)
        accounts.finish_signal(signal_id, "error", f"{type(exc).__name__}: {exc}", 0, 0, 0)
        return {"placed": 0, "skipped": 0, "failed": 0}


async def recover_signals(ctx: dict[str, Any], start) -> dict[str, int]:
    """Called once when ProfitBridge starts. A signal that was accepted but not finished (the
    server restarted or crashed in that moment) is not lost:

      * younger than RECOVER_SECONDS: it is traded now, in every account that has no recorded
        result for it yet (an account whose order already went out is recognised and left alone)
      * older: the price has moved on, so it is not traded; it is marked "missed" so it shows
        on the Tickers page instead of silently staying "received"

    `start(signal_id, symbol, side, skip_users)` starts the signal the way the webhook does.
    """
    out = {"resumed": 0, "missed": 0}
    now = time.time()
    for row in accounts.unfinished_signals():
        age = now - float(row["ts"])
        if not row.get("symbol") or row.get("side") not in ("buy", "sell"):
            accounts.finish_signal(row["id"], "error", "The signal record was incomplete", 0, 0, 0)
            continue
        if age <= RECOVER_SECONDS:
            done = accounts.signal_result_users(row["id"])
            log.warning("Signal #%s %s %s was interrupted by a restart %.0f s ago: finishing it now (%s account%s already done)",
                        row["id"], str(row["side"]).upper(), row["symbol"], age, len(done), "" if len(done) == 1 else "s")
            start(row["id"], row["symbol"], row["side"], done)
            out["resumed"] += 1
        else:
            results = accounts.signal_result_counts(row["id"])
            accounts.finish_signal(row["id"], "missed",
                                   f"ProfitBridge restarted while this signal was being handled, {int(age // 60)} min before it "
                                   "came back. Too old to trade safely. Check the positions of this ticker.",
                                   results.get("placed", 0), results.get("skipped", 0), results.get("failed", 0))
            log.error("Signal #%s %s %s was interrupted by a restart and is too old to trade (%d min). Marked as missed.",
                      row["id"], str(row["side"]).upper(), row["symbol"], int(age // 60))
            out["missed"] += 1
    return out


async def _run_signal(ctx: dict[str, Any], signal_id: int, symbol: str, side: str, skip_users: set[int]) -> dict[str, int]:
    ticker = accounts.get_ticker(symbol) or {}
    market = ticker.get("market") or "US"
    subs = [s for s in accounts.subscribers(symbol, market=market) if s["user_id"] not in skip_users]
    counts = {"placed": 0, "skipped": 0, "failed": 0}
    for status, n in accounts.signal_result_counts(signal_id).items():      # results from before a restart
        counts[status] = counts.get(status, 0) + n

    async def one(sub: dict[str, Any]) -> None:
        user = accounts.get_user(sub["user_id"])
        result: dict[str, Any]
        if user is None or user.disabled:
            result = {"status": "skipped", "detail": "Account turned off"}
        elif not accounts.broker_file(user.id).exists():
            result = {"status": "failed", "detail": f"{brokers.broker_label(user.id)} is not connected"}
        else:
            bridge = ctx["get_bridge"](user)
            try:
                async with bridge.signal_lock:
                    fresh = accounts.get_subscription(user.id, symbol) or sub
                    result = await bridge.run(trade_for_subscription, ctx, bridge, fresh, signal_id, side)
            except Exception as exc:  # noqa: BLE001 - one account must never stop the others
                log.exception("Signal #%s failed for account %s", signal_id, sub["user_id"])
                result = {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
        counts[result["status"]] = counts.get(result["status"], 0) + 1
        accounts.add_signal_result(signal_id, sub["user_id"], result["status"], result.get("qty"), result.get("order_id"), result.get("detail"))

    await asyncio.gather(*(one(sub) for sub in subs))
    anybody = bool(subs) or any(counts.values())
    summary = f"{counts['placed']} placed, {counts['skipped']} skipped, {counts['failed']} failed" if anybody else "Nobody follows this ticker yet"
    accounts.finish_signal(signal_id, "done", summary, counts["placed"], counts["skipped"], counts["failed"])
    log.info("Signal #%s %s %s: %s", signal_id, side.upper(), symbol, summary)
    return counts


# ----------------------------------------------------------------------------- fills -> money
def reconcile() -> None:
    """Runs often for the current user: turns filled signal orders into shares and money."""
    user = accounts.current.get()
    if user is None:
        return
    sign = brokers.symbol(user.id)
    for sub in accounts.user_subscriptions(user.id):
        if sub["state"] not in ("buying", "selling") or not sub["pending_order"]:
            continue
        order = db.get_order(int(sub["pending_order"]))
        if order is None:
            accounts.update_subscription(sub["id"], state="flat" if sub["state"] == "buying" else "long", pending_order=None,
                                         last_note="The order record was not found")
            continue
        status = order.get("status")
        filled = float(order.get("filled_qty") or 0)
        price = float(order.get("avg_price") or 0)
        finished = status in db.TERMINAL_STATUSES
        if not finished or (status == "filled" and not (filled and price)):
            continue
        if sub["state"] == "buying":
            if filled > 0 and price > 0:
                cost = round(filled * price, 2)
                accounts.update_subscription(sub["id"], state="long", qty=filled, cost=cost, cash_left=round(sub["capital"] - cost, 2),
                                             pending_order=None, last_note=f"Bought {filled:g} at {sign}{price:,.2f}")
            else:
                accounts.update_subscription(sub["id"], state="flat", pending_order=None,
                                             last_note=f"Buy {str(status).replace('_', ' ')} at the broker, nothing bought")
        else:
            if filled > 0 and price > 0:
                sold = min(filled, sub["qty"])
                cost_part = round(sub["cost"] * sold / sub["qty"], 2) if sub["qty"] else 0.0
                proceeds = round(sold * price, 2)
                left_qty = round(sub["qty"] - sold, 6)
                profit = round(proceeds - cost_part, 2)
                cash = round(sub["cash_left"] + proceeds, 2)
                if left_qty <= 1e-9:
                    accounts.update_subscription(sub["id"], state="flat", qty=0, cost=0, cash_left=cash, capital=cash,
                                                 realized=round(sub["realized"] + profit, 2), trades=sub["trades"] + 1,
                                                 wins=sub["wins"] + (1 if profit > 0 else 0), pending_order=None,
                                                 last_note=f"Sold {sold:g} at {sign}{price:,.2f} ({'+' if profit >= 0 else '−'}{sign}{abs(profit):,.2f})")
                else:  # part sold: keep the rest, a later sell signal sells it
                    accounts.update_subscription(sub["id"], state="long", qty=left_qty, cost=round(sub["cost"] - cost_part, 2),
                                                 cash_left=cash, realized=round(sub["realized"] + profit, 2), pending_order=None,
                                                 last_note=f"Sold {sold:g} of {sub['qty']:g} at {sign}{price:,.2f}")
            else:
                accounts.update_subscription(sub["id"], state="long", pending_order=None,
                                             last_note=f"Sell {str(status).replace('_', ' ')} at the broker, shares kept")
