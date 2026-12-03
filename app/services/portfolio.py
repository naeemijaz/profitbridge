"""
Portfolio maths for the dashboard. No network and no database here, only calculations:

- closed trades from the bridge's own filled orders (first in, first out)
- closed trades read from Robinhood's "realized profit & loss" answer
- win rate and the other trade statistics
- holdings with profit per position
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict, deque
from typing import Any, Iterable

RANGES = {"1d": 86400, "1w": 7 * 86400, "1m": 30 * 86400, "3m": 91 * 86400, "all": 0}


def to_float(value: Any) -> float | None:
    if isinstance(value, dict):  # {"amount": "12.30", "currency": "USD"}
        value = value.get("amount", value.get("value"))
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", "").replace("$", "").replace("%", ""))
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def pick(d: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = d.get(key)
        if isinstance(value, dict):
            value = value.get("amount", value.get("value"))
        if value not in (None, ""):
            return value
    return None


def to_timestamp(value: Any) -> float | None:
    """ISO date / datetime, or epoch seconds / milliseconds -> epoch seconds."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e11 else 1)
    text = str(value).strip()
    try:
        number = float(text)
        return number / (1000 if number > 1e11 else 1)
    except ValueError:
        pass
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = dt.datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.timestamp()


# ----------------------------------------------------------------------------- closed trades: bridge records
def closed_trades_from_orders(orders: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Match the bridge's filled sells against its filled buys, oldest first (FIFO).

    One closing order = one closed trade. A stock sale with no recorded buy (shares bought
    outside the bridge) has no known cost, so it is left out. Options may be sold to open.
    """
    lots: dict[str, deque[list[float]]] = defaultdict(deque)   # key -> [signed qty left, price]
    trades: list[dict[str, Any]] = []
    for order in orders:
        qty, price = to_float(order.get("filled_qty")), to_float(order.get("avg_price"))
        side = str(order.get("side") or "").lower()
        if not qty or not price or side not in ("buy", "sell"):
            continue
        option = order.get("asset") == "option"
        key = f"o:{order.get('option_id') or order.get('summary')}" if option else f"s:{order.get('symbol')}"
        multiplier = 100.0 if option else 1.0
        sign = 1.0 if side == "buy" else -1.0
        book = lots[key]
        left, matched, cost, profit = qty, 0.0, 0.0, 0.0
        while left > 1e-9 and book and book[0][0] * sign < 0:      # an open lot on the other side
            lot = book[0]
            take = min(left, abs(lot[0]))
            profit += (price - lot[1]) * take * multiplier * (1 if lot[0] > 0 else -1)
            cost += lot[1] * take * multiplier
            matched += take
            left -= take
            lot[0] -= take * (1 if lot[0] > 0 else -1)
            if abs(lot[0]) < 1e-9:
                book.popleft()
        if matched > 0:
            trades.append({
                "id": f"bridge-{order.get('id')}", "ts": order.get("ts"), "symbol": order.get("symbol"),
                "asset": "option" if option else "stock", "quantity": round(matched, 6),
                "entry_price": round(cost / matched / multiplier, 4), "exit_price": price,
                "pnl": round(profit, 2), "pct": round(profit / cost * 100, 2) if cost else None,
                "label": order.get("summary"), "order_id": order.get("id"),
            })
        if left > 1e-9 and (side == "buy" or option):               # opens (or adds to) a position
            book.append([left * sign, price])
    return trades


# ----------------------------------------------------------------------------- closed trades: Robinhood's answer
_PNL_EXACT = ("realized_pnl", "realized_gain_loss", "realized_gain", "realized_profit_loss", "realized_return",
              "realized_profit", "gain_loss", "pnl", "profit_loss", "total_return", "gain", "profit")
_PNL_LIKE = re.compile(r"realized|gain|pnl|profit|return", re.I)
_NOT_AMOUNT = re.compile(r"percent|pct|rate|ratio|currency|type|label|display|unrealized|count|term", re.I)
_PCT_LIKE = re.compile(r"(realized|gain|pnl|profit|return).*(percent|pct)|(percent|pct).*(realized|gain|pnl|profit|return)", re.I)


def _pnl_amount(d: dict[str, Any]) -> float | None:
    for key in _PNL_EXACT:
        value = to_float(d.get(key))
        if value is not None:
            return value
    for key, raw in d.items():
        if _PNL_LIKE.search(key) and not _NOT_AMOUNT.search(key):
            value = to_float(raw)
            if value is not None:
                return value
    return None


def closed_trades_from_robinhood(dicts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Read per-trade realized profit from get_pnl_trade_history, whatever the exact field names are.

    A trade is any object that names a symbol and carries a realized profit amount.
    """
    trades: dict[str, dict[str, Any]] = {}
    for d in dicts:
        symbol = pick(d, "symbol", "chain_symbol", "underlying_symbol", "ticker", "instrument_symbol", "asset_symbol")
        if not symbol or isinstance(symbol, (dict, list)):
            continue
        pnl = _pnl_amount(d)
        if pnl is None:
            continue
        ts = to_timestamp(pick(d, "closed_at", "close_date", "closing_date", "executed_at", "execution_date", "sell_date",
                               "trade_date", "event_time", "timestamp", "date", "settled_at", "updated_at", "created_at"))
        qty = to_float(pick(d, "quantity", "closed_quantity", "shares", "contracts", "amount_closed"))
        pct = None
        for key, raw in d.items():
            if _PCT_LIKE.search(key):
                pct = to_float(raw)
                if pct is not None:
                    break
        asset = str(pick(d, "asset_class", "asset_type", "instrument_type", "type") or "").lower()
        trade = {
            "id": str(pick(d, "id", "trade_id", "lot_id", "order_id", "event_id") or f"{symbol}|{ts}|{qty}|{pnl}"),
            "ts": ts, "symbol": str(symbol),
            "asset": "option" if "option" in asset else "crypto" if "crypto" in asset else "stock",
            "quantity": qty,
            "entry_price": to_float(pick(d, "average_open_price", "open_price", "average_buy_price", "buy_price",
                                         "cost_basis_price", "average_cost", "entry_price")),
            "exit_price": to_float(pick(d, "average_close_price", "close_price", "average_sell_price", "sell_price",
                                        "exit_price", "average_price", "price")),
            "pnl": round(pnl, 2), "pct": pct,
            "label": pick(d, "description", "display_name", "name") or None, "order_id": None,
        }
        trades.setdefault(trade["id"], trade)
    return sorted(trades.values(), key=lambda t: t["ts"] or 0)


# ----------------------------------------------------------------------------- statistics
def trade_stats(trades: list[dict[str, Any]]) -> dict[str, Any]:
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] < 0]
    decided = len(wins) + len(losses)
    gross_win, gross_loss = sum(wins), -sum(losses)
    return {
        "closed": len(trades), "wins": len(wins), "losses": len(losses), "flat": len(trades) - decided,
        "win_rate": round(len(wins) / decided * 100, 1) if decided else None,
        "realized": round(gross_win - gross_loss, 2),
        "average_win": round(gross_win / len(wins), 2) if wins else None,
        "average_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "best": max(wins) if wins else None, "worst": min(losses) if losses else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
    }


# ----------------------------------------------------------------------------- holdings
def build_holdings(positions: list[dict[str, Any]], quotes: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
    """Stock positions with the current price, value and profit."""
    rows = []
    for p in positions:
        qty = to_float(p.get("quantity")) or 0.0
        if abs(qty) < 1e-9:
            continue
        quote = quotes.get(p["symbol"]) or {}
        market_value = to_float(p.get("market_value"))
        price = quote.get("last")
        if price is None and market_value is not None:
            price = market_value / qty
        value = price * qty if price is not None else market_value
        avg = to_float(p.get("average_price"))
        cost = avg * qty if avg else None
        profit = value - cost if value is not None and cost else None
        previous = quote.get("previous_close")
        rows.append({
            "symbol": p["symbol"], "quantity": qty, "average_price": avg, "price": price,
            "available": qty if to_float(p.get("available")) is None else to_float(p.get("available")),
            "value": None if value is None else round(value, 2), "cost": None if cost is None else round(cost, 2),
            "pl": None if profit is None else round(profit, 2),
            "pl_pct": round(profit / cost * 100, 2) if profit is not None and cost else None,
            "day_pct": round((price - previous) / previous * 100, 2) if price is not None and previous else None,
        })
    rows.sort(key=lambda r: -(r["value"] or 0))
    return rows


def summarize(holdings: list[dict[str, Any]]) -> dict[str, Any]:
    priced = [r for r in holdings if r["pl"] is not None]
    cost = sum(r["cost"] for r in priced)
    profit = sum(r["pl"] for r in priced)
    invested = [r["value"] for r in holdings if r["value"] is not None]
    return {
        "invested": round(sum(invested), 2) if invested else None,
        "open_pl": round(profit, 2) if priced else None,
        "open_pl_pct": round(profit / cost * 100, 2) if priced and cost else None,
        "cost": round(cost, 2) if priced else None,
    }


def range_change(series: list[dict[str, Any]], now: dict[str, Any]) -> dict[str, Any]:
    """Change between the first recorded point of the range and now.

    Profit (open + realized) is used when both ends have it, because it is not moved by
    deposits and withdrawals. Otherwise the change of the account value is used.
    """
    if not series or now.get("value") is None:
        return {"amount": None, "pct": None, "basis": None, "since": None}
    first = series[0]

    def total_profit(point: dict[str, Any]) -> float | None:
        if point.get("open_pl") is None and point.get("realized") is None:
            return None
        return (point.get("open_pl") or 0.0) + (point.get("realized") or 0.0)

    start, end = total_profit(first), total_profit(now)
    if start is not None and end is not None:
        amount, basis = end - start, "profit"
    else:
        amount, basis = now["value"] - first["value"], "value"
    base = first["value"]
    return {"amount": round(amount, 2), "pct": round(amount / base * 100, 2) if base else None, "basis": basis,
            "since": first["ts"]}
