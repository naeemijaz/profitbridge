"""
The one address TradingView talks to.

  POST /webhook   an alert: the signal secret, a ticker from the administrator's list, buy or sell
  GET  /health    is the bridge alive (used by the tunnel check)

The alert is checked and answered within milliseconds; the orders themselves are placed
in the background, one account at a time, by app/services/signals.py.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging

from fastapi import APIRouter, HTTPException, Request

import config
from app.models import accounts
from app.http import kernel
from app.services import orders, signals
from app.services.engine import SIGNAL_CTX, bridges

log = logging.getLogger("bridge")

router = APIRouter()

_running_signals: set[asyncio.Task] = set()


def client_ip(request: Request) -> str:
    if config.BEHIND_PROXY:
        for header in ("cf-connecting-ip", "x-real-ip"):
            if request.headers.get(header):
                return request.headers[header].strip()
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


@router.post("/webhook")
async def webhook(request: Request, wait: bool = False):
    """TradingView sends every alert here with the administrator's signal secret.

    The alert names a ticker from the administrator's list and buy or sell; the order is then
    placed in every account that follows that ticker (signals.py).
    """
    ip = client_ip(request)
    if config.ONLY_TRADINGVIEW_IPS and ip not in config.TRADINGVIEW_IPS:
        log.warning("Blocked webhook from %s (not a TradingView IP)", ip)
        raise HTTPException(status_code=403, detail="Forbidden")
    body = await request.body()
    try:
        payload = json.loads(body.decode("utf-8-sig") or "{}")
    except (ValueError, UnicodeDecodeError):
        log.warning("Webhook from %s was not JSON: %r", ip, body[:200])
        raise HTTPException(status_code=400, detail="Alert message must be JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Alert message must be a JSON object")

    given = str(payload.get("secret", ""))
    if not hmac.compare_digest(given.encode(), accounts.signal_secret().encode()):
        if accounts.throttled(f"hook:{ip}"):
            raise HTTPException(status_code=429, detail="Too many wrong secrets. Try again later.")
        accounts.note_failure(f"hook:{ip}")
        log.warning("Wrong or missing secret from %s", ip)
        raise HTTPException(status_code=401, detail="Unauthorized")
    clean = {k: v for k, v in payload.items() if k not in orders.PRIVATE_FIELDS}

    try:
        symbol, side, price = signals.read_alert(payload)
    except signals.SignalError as exc:
        accounts.add_signal(ip=ip, status="rejected", detail=str(exc), payload=clean)
        log.warning("Signal rejected: %s | %s", exc, clean)
        raise HTTPException(status_code=400, detail=str(exc)) from None
    ticker = accounts.get_ticker(symbol)
    if ticker is None:
        accounts.add_signal(symbol=symbol, side=side, price=price, ip=ip, status="rejected",
                            detail=f"{symbol} is not in the ticker list", payload=clean)
        log.warning("Signal for %s ignored: not in the ticker list", symbol)
        raise HTTPException(status_code=400, detail=f"{symbol} is not in the ticker list. Add it on the Tickers page.")
    if side == "buy" and not ticker["enabled"]:
        accounts.add_signal(symbol=symbol, side=side, price=price, ip=ip, status="ignored",
                            detail=f"{symbol} is turned off, so no new buys", payload=clean)
        return {"status": "ignored", "detail": f"{symbol} is turned off"}
    alert_id = str(payload.get("id")) if payload.get("id") not in (None, "") else None
    if signals.duplicate(symbol, side, alert_id):
        accounts.add_signal(symbol=symbol, side=side, price=price, ip=ip, status="ignored",
                            detail="Same signal again within 15 seconds", payload=clean)
        return {"status": "ignored", "detail": "duplicate"}

    # The signal is written to the database before TradingView gets its answer, so from here
    # on it cannot be lost: if the server stops now, it is finished at the next start.
    signal_id = accounts.add_signal(symbol=symbol, side=side, price=price, ip=ip, status="received", payload=clean)
    log.info("Signal #%s from %s: %s %s", signal_id, ip, side.upper(), symbol)
    task = start_signal(signal_id, symbol, side)
    if wait:  # for manual tests; TradingView gets its answer at once
        try:
            counts = await asyncio.wait_for(asyncio.shield(task), timeout=150)
        except asyncio.TimeoutError:        # still working in the background; the outcome is on the Tickers page
            return {"status": "accepted", "signal_id": signal_id, "ticker": symbol, "side": side}
        return {"status": "done", "signal_id": signal_id, **counts}
    return {"status": "accepted", "signal_id": signal_id, "ticker": symbol, "side": side}


def start_signal(signal_id: int, symbol: str, side: str, skip_users: set[int] | None = None) -> asyncio.Task:
    """Trade a signal in the background. The task is kept in _running_signals so it is not
    garbage-collected and so a shutdown can wait for it."""
    task = asyncio.create_task(signals.run_signal(SIGNAL_CTX, signal_id, symbol, side, skip_users))
    _running_signals.add(task)
    task.add_done_callback(_running_signals.discard)
    return task


async def recover_signals() -> dict[str, int]:
    """At start-up: finish signals a restart interrupted (see signals.recover_signals)."""
    return await signals.recover_signals(SIGNAL_CTX, start_signal)


async def drain_signals(seconds: float = 25) -> None:
    """At shutdown: give signals that are being traded right now time to finish."""
    if _running_signals:
        log.info("Waiting for %s signal%s to finish before stopping", len(_running_signals), "" if len(_running_signals) == 1 else "s")
        await asyncio.wait(set(_running_signals), timeout=seconds)





@router.get("/health")
async def health(request: Request):
    if not kernel.is_local_request(request):
        return {"ok": True}  # no details for the internet
    return {"ok": True, "accounts": accounts.count_users(), "active_bridges": len(bridges),
            "waiting_orders": sum(b.queue.qsize() for b in bridges.values())}
