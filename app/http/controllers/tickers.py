"""Administrator: the ticker list, the signal secret and the history of every signal."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from typing import Any

from fastapi import Depends, HTTPException, Request

import config
from app import brokers
from app.models import accounts
from app.brokers import robinhood as rh_client
from app.services import signals
from app.http.kernel import _bridge, _ctx, _dicts, _json, _pick, _token_info, admin_only, api

log = logging.getLogger("dashboard")



# ============================================================================= tickers and signals (administrator)
def _signal_templates() -> dict[str, Any]:
    base = config.PUBLIC_URL or "https://YOUR-PUBLIC-ADDRESS"
    secret = accounts.signal_secret()
    strategy = {"secret": secret, "ticker": "{{ticker}}", "side": "{{strategy.order.action}}", "price": "{{close}}",
                "id": "{{ticker}}-{{strategy.order.id}}-{{timenow}}"}
    buy = {"secret": secret, "ticker": "{{ticker}}", "side": "buy", "price": "{{close}}", "id": "{{ticker}}-buy-{{timenow}}"}
    sell = {**buy, "side": "sell", "id": "{{ticker}}-sell-{{timenow}}"}
    return {"webhook_url": f"{base}/webhook", "public_url_set": bool(config.PUBLIC_URL), "messages": [
        {"name": "Strategy (buy and sell from the strategy)", "body": strategy},
        {"name": "Indicator alert: buy", "body": buy},
        {"name": "Indicator alert: sell", "body": sell},
    ]}


@api.get("/admin/tickers", dependencies=[Depends(admin_only)])
async def admin_tickers():
    return {"tickers": accounts.list_tickers(), "buffer": accounts.reinvest_buffer(),
            "session": signals.market_session(), "session_in": signals.india_session(),
            "sessions": {"US": signals.market_session(), "IN": signals.india_session()},
            "markets": [{"code": c["market"], "label": c["market_label"], "broker": c["broker_label"],
                         "currency_symbol": c["symbol"]} for c in brokers.COUNTRIES.values()],
            "nse_holidays": sorted(signals.india_holidays()),
            **brokers.public_info(), **_signal_templates()}


NAME_KEYS = ("name", "simple_name", "display_name", "company_name", "title", "description")


async def lookup_ticker(symbol: str, market: str | None = None) -> dict[str, Any]:
    """Ask the broker whether this ticker exists, and its full name.

    A ticker is checked with the broker of the market it belongs to. An administrator
    who trades the US market can still add an Indian ticker; it is then added without
    a check, because only a Groww login can look it up.
    """
    symbol = (symbol or "").strip().upper().split(":")[-1]
    mine = brokers.market()
    market = str(market or mine).upper()
    if not accounts.TICKER_RE.match(symbol):
        raise HTTPException(status_code=400, detail="Enter a valid ticker, for example SOXL (US) or RELIANCE (India)")
    if market != mine:
        return {"symbol": symbol, "name": "", "price": None, "tradable": None, "type": None,
                "market": market, "checked": False}
    if not _token_info()["logged_in"]:
        raise HTTPException(status_code=400, detail=f"Connect {brokers.broker_label()} first, so tickers can be checked")
    rh = _bridge().rh
    try:
        found, quote = await asyncio.gather(
            rh.call_tool("search", {"query": symbol, "limit": 10}),
            rh.call_tool("get_equity_quotes", {"symbols": [symbol]}))
    except Exception as exc:  # noqa: BLE001
        leaf = _ctx["leaf"](exc)
        raise HTTPException(status_code=502, detail=f"Could not reach {brokers.broker_label()}: {leaf}") from None
    data = rh_client.result_to_dict(found)
    match: dict[str, Any] | None = None
    for d in _dicts(data):
        if str(d.get("symbol") or "").upper() == symbol:
            if match is None or (not _pick(match, *NAME_KEYS) and _pick(d, *NAME_KEYS)):
                match = d
    price = signals._quote_from(rh_client.result_to_dict(quote), symbol, _ctx["walk"])
    if match is None:
        similar = sorted({str(d.get("symbol")).upper() for d in _dicts(data) if isinstance(d.get("symbol"), str)} - {symbol})[:5]
        hint = f" Did you mean {', '.join(similar)}?" if similar else ""
        raise HTTPException(status_code=404,
                            detail=f"{brokers.broker_label()} has no tradable symbol called {symbol}.{hint}")
    name = str(_pick(match or {}, *NAME_KEYS) or "").strip()
    tradable = (match or {}).get("tradable", (match or {}).get("tradeable"))
    return {"symbol": symbol, "name": " ".join(name.split())[:80], "price": price.get("last"),
            "tradable": None if tradable is None else bool(tradable is True or str(tradable).lower() in ("true", "1", "yes")),
            "type": (match or {}).get("type") or (match or {}).get("instrument_type"),
            "market": market, "checked": True}


@api.get("/admin/tickers/lookup", dependencies=[Depends(admin_only)])
async def admin_ticker_lookup(symbol: str, market: str = ""):
    info = await lookup_ticker(symbol, market or None)
    info["in_list"] = accounts.get_ticker(info["symbol"]) is not None
    return info


@api.post("/admin/tickers", dependencies=[Depends(admin_only)])
async def admin_ticker_add(request: Request):
    body = await _json(request)
    market = str(body.get("market") or brokers.market()).upper()
    if market not in ("US", "IN"):
        raise HTTPException(status_code=400, detail="A ticker belongs to the US market or the Indian market")
    info = await lookup_ticker(str(body.get("symbol") or ""), market)   # only symbols the broker really has
    if info["tradable"] is False:
        raise HTTPException(status_code=400,
                            detail=f"{brokers.broker_label()} lists {info['symbol']}, but it cannot be traded there")
    try:
        ticker = accounts.add_ticker(info["symbol"], str(body.get("name") or "").strip() or info["name"], market)
    except accounts.AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    log.info("Ticker %s added for the %s market (%s)", ticker["symbol"], market, ticker["name"] or "no name")
    return {"tickers": accounts.list_tickers(), "added": ticker,
            "checked": info.get("checked", True)}


@api.post("/admin/tickers/{symbol}", dependencies=[Depends(admin_only)])
async def admin_ticker_update(symbol: str, request: Request):
    body = await _json(request)
    if not accounts.get_ticker(symbol):
        raise HTTPException(status_code=404, detail="Unknown ticker")
    accounts.update_ticker(symbol, enabled=body.get("enabled") if isinstance(body.get("enabled"), bool) else None,
                           name=body.get("name") if isinstance(body.get("name"), str) else None)
    if isinstance(body.get("enabled"), bool):
        log.info("Ticker %s %s", symbol, "turned on" if body["enabled"] else "turned off (no new buys)")
    return {"tickers": accounts.list_tickers()}


@api.post("/admin/tickers/{symbol}/delete", dependencies=[Depends(admin_only)])
async def admin_ticker_delete(symbol: str):
    try:
        accounts.delete_ticker(symbol)
    except accounts.AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    log.warning("Ticker %s removed", symbol)
    return {"tickers": accounts.list_tickers()}


@api.get("/admin/signals", dependencies=[Depends(admin_only)])
async def admin_signals(page: int = 1, size: int = 25):
    return accounts.list_signals(page, size)


@api.get("/admin/signals/{signal_id}", dependencies=[Depends(admin_only)])
async def admin_signal(signal_id: int):
    row = accounts.get_signal(signal_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Unknown signal")
    if isinstance(row.get("payload"), dict):
        row["payload"].pop("secret", None)
    return row


@api.post("/admin/signal-settings", dependencies=[Depends(admin_only)])
async def admin_signal_settings(request: Request):
    body = await _json(request)
    if "nse_holidays" in body:
        raw = body["nse_holidays"]
        items = raw if isinstance(raw, list) else re.split(r"[,;\s]+", str(raw))
        days = []
        for item in items:
            text = str(item).strip()
            if not text:
                continue
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", text):
                raise HTTPException(status_code=400, detail=f"'{text}' is not a date like 2027-01-26")
            days.append(text)
        accounts.meta_set("nse_holidays", ",".join(sorted(set(days))))
        log.info("NSE holiday list saved (%s days)", len(set(days)))
    if "buffer" in body:
        try:
            value = float(body["buffer"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Buffer must be a number") from None
        if not 0 <= value <= 50:
            raise HTTPException(status_code=400, detail="Buffer must be between 0 and 50 %")
        accounts.meta_set("reinvest_buffer", str(value / 100))
        log.info("Reinvest buffer set to %s %%", value)
    return {"buffer": accounts.reinvest_buffer(), "nse_holidays": sorted(signals.india_holidays())}


@api.get("/admin/signal-secret", dependencies=[Depends(admin_only)])
async def admin_signal_secret():
    return {"secret": accounts.signal_secret()}


@api.post("/admin/signal-secret", dependencies=[Depends(admin_only)])
async def admin_signal_secret_new():
    secret = secrets.token_urlsafe(32)
    accounts.meta_set("signal_secret", secret)
    log.warning("Signal secret changed. Update every TradingView alert.")
    return {"secret": secret}


@api.post("/admin/signals/send", dependencies=[Depends(admin_only)])
async def admin_signal_send(request: Request):
    """Send a buy or sell signal by hand (same as a TradingView alert). Real orders for every follower."""
    body = await _json(request)
    if body.get("confirm") != "SEND":
        raise HTTPException(status_code=400, detail="Type SEND to confirm")
    try:
        symbol, side, price = signals.read_alert(body)
    except signals.SignalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not accounts.get_ticker(symbol):
        raise HTTPException(status_code=400, detail=f"{symbol} is not in the ticker list")
    signal_id = accounts.add_signal(symbol=symbol, side=side, price=price, ip="dashboard", status="received",
                                    payload={"ticker": symbol, "side": side, "source": "dashboard"})
    log.warning("Signal #%s sent by hand from the dashboard: %s %s", signal_id, side.upper(), symbol)
    task = asyncio.create_task(signals.run_signal(_ctx["signal_ctx"], signal_id, symbol, side))
    _ctx["running_signals"].add(task)
    task.add_done_callback(_ctx["running_signals"].discard)
    return {"signal_id": signal_id}
