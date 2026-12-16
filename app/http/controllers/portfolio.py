"""The dashboard home: account value, holdings, closed trades and the chart history."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import HTTPException

from app import brokers
from app.models import database as db
from app.brokers.robinhood import LoginRequired
from app.services import portfolio
from app.http.kernel import (
    PORTFOLIO_FRESH_SECONDS, PORTFOLIO_RECORD_SECONDS, TRADES_FRESH_SECONDS, _account_number, _bridge, _call,
    _ctx, _dicts, _empty_section, _norm_option_positions, _norm_portfolio, _norm_positions, _pf,
    _quotes_by_symbol, _token_info, api,
)

log = logging.getLogger("dashboard")



async def _robinhood_trades(session, account: str) -> list[dict[str, Any]] | None:
    """Closed trades from Robinhood's realized profit list (all pages). None when it cannot be read."""
    found: list[dict[str, Any]] = []
    cursor, pages = None, 0
    while pages < 20:
        arguments = {"account_number": account, "span": "all"}
        if cursor:
            arguments["cursor"] = cursor
        data = await _call(session, "get_pnl_trade_history", arguments)
        if data.get("is_error"):
            return None if not pages else found
        dicts = _dicts(data)
        found.extend(dicts)
        pages += 1
        cursor = next((d.get("next_cursor") for d in dicts if isinstance(d.get("next_cursor"), str) and d.get("next_cursor")), None)
        if not cursor:
            break
    return portfolio.closed_trades_from_robinhood(found)


async def _closed_trades(session, account: str, force: bool) -> None:
    marker = db.pulse()["fills"]
    fresh = time.time() - _pf["trades_at"] < TRADES_FRESH_SECONDS
    if _pf["trades"] is not None and fresh and marker == _pf["trades_marker"] and not force:
        return
    own = portfolio.closed_trades_from_orders(db.filled_orders(account))
    theirs = await _robinhood_trades(session, account)
    if theirs:
        _pf.update(trades=theirs, trades_source="robinhood")
    else:
        _pf.update(trades=own, trades_source="bridge")
    _pf.update(trades_at=time.time(), trades_marker=marker)


async def portfolio_refresh(force: bool = False) -> dict[str, Any] | None:
    """Read the trading account from Robinhood, store a chart point, return the live picture."""
    if _pf["lock"] is None:
        _pf["lock"] = asyncio.Lock()
    async with _pf["lock"]:
        if _pf["live"] and not force and time.time() - _pf["at"] < PORTFOLIO_FRESH_SECONDS:
            return _pf["live"]
        try:
            async with _bridge().rh.use() as session:
                account = await _ctx["resolve_account"](session)
                base = {"account_number": account}
                wants_options = brokers.info()["options"]
                folio, positions, option_positions = await asyncio.gather(
                    _call(session, "get_portfolio", base),
                    _call(session, "get_equity_positions", {**base, "nonzero": True}),
                    _call(session, "get_option_positions", {**base, "nonzero": True}) if wants_options
                    else _empty_section(),
                )
                stock_rows = [] if positions.get("is_error") else _norm_positions(positions)
                symbols = {p["symbol"].upper() for p in stock_rows}
                quotes: dict[str, dict[str, float]] = {}
                if symbols:
                    quotes = _quotes_by_symbol(await _call(session, "get_equity_quotes", {"symbols": sorted(symbols)}), symbols)
                await _closed_trades(session, account, force)
        except Exception as exc:  # noqa: BLE001 - the dashboard keeps showing the last known picture
            leaf = _ctx["leaf"](exc)
            _pf["error"] = str(leaf) if isinstance(leaf, LoginRequired) else f"{type(leaf).__name__}: {leaf}"
            return _pf["live"]

        numbers = _norm_portfolio(folio) if not folio.get("is_error") else {}
        holdings = portfolio.build_holdings(stock_rows, quotes)
        totals = portfolio.summarize(holdings)
        options = [] if option_positions.get("is_error") else [
            {k: v for k, v in row.items() if k != "raw"} for row in _norm_option_positions(option_positions)]
        value = numbers.get("total_value")
        # A broker that reports no total (Groww): cash plus what is held. A holding the broker gave
        # no price for is counted at what was paid for it, so the total is never short by a holding.
        unpriced = [h for h in holdings if h["value"] is None]
        at_cost = round(sum(h["cost"] or 0.0 for h in unpriced), 2)
        note = None
        if value is None and numbers.get("cash") is not None:
            value = round(numbers["cash"] + (totals["invested"] or 0.0) + at_cost, 2)
            if unpriced:
                totals["invested"] = round((totals["invested"] or 0.0) + at_cost, 2)
                names = ", ".join(h["symbol"] for h in unpriced[:4]) + (f" and {len(unpriced) - 4} more" if len(unpriced) > 4 else "")
                note = (f"{brokers.broker_label()} gave no live price for {names}; "
                        f"{'they are' if len(unpriced) > 1 else 'it is'} counted at what you paid")
        stats = portfolio.trade_stats(_pf["trades"] or [])
        live = {
            "account": account, "fetched_at": time.time(), "value": value, "cash": numbers.get("cash"),
            "buying_power": numbers.get("buying_power"), **totals, "realized": stats["realized"] if stats["closed"] else 0.0,
            "holdings": holdings, "options": options,
            "problems": [name for name, part in (("portfolio", folio), ("positions", positions)) if part.get("is_error")],
        }
        live["note"] = note
        _pf.update(live=live, at=time.time(), error=None if value is not None else f"{brokers.broker_label()} did not report an account value")
        if value is not None:
            last = db.last_portfolio_point(account)
            if not last or time.time() - last["ts"] >= PORTFOLIO_RECORD_SECONDS:
                db.add_portfolio_point(account, value=value, cash=live["cash"], buying_power=live["buying_power"],
                                       invested=live["invested"], open_pl=live["open_pl"], realized=live["realized"])
        return live


async def portfolio_recorder() -> None:
    """Keeps the chart history growing while no dashboard is open (one reading every 5 minutes)."""
    async def one() -> None:
        if _token_info()["logged_in"] and not _bridge().login_problem:
            await portfolio_refresh()

    await asyncio.sleep(20)
    while True:
        for bridge in list(_ctx["bridges"].values()):       # every account with a running bridge
            try:
                await bridge.run(one)
            except Exception:  # noqa: BLE001
                log.exception("Portfolio recording failed for account %s (will retry)", bridge.user.id)
        await asyncio.sleep(300)


@api.get("/portfolio")
async def portfolio_view(range: str = "1d", refresh: bool = False):  # noqa: A002 - query name
    if range not in portfolio.RANGES:
        raise HTTPException(status_code=400, detail="Unknown range")
    logged_in = _token_info()["logged_in"]
    live = await portfolio_refresh(force=refresh) if logged_in else _pf["live"]
    account = (live or {}).get("account") or _account_number()
    span = portfolio.RANGES[range]
    series = db.portfolio_series(account, time.time() - span if span else 0) if account else []
    trades = _pf["trades"] or []
    stats = portfolio.trade_stats(trades)
    first = db.portfolio_series(account, 0, max_points=1)[:1] if account else []
    return {
        "connected": logged_in and not _pf["error"],
        "error": None if logged_in else f"{brokers.broker_label()} is not connected",
        "problem": _pf["error"] if logged_in else None,
        **brokers.public_info(),
        "live": live, "range": range, "series": series,
        "change": portfolio.range_change(series, live or {}),
        "tracking_since": first[0]["ts"] if first else None,
        "stats": stats, "trades_source": _pf["trades_source"],
        "recent_trades": list(reversed(trades[-8:])),
        "executions": db.execution_counts(),
        "server_time": time.time(),
    }
