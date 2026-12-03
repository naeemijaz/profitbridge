"""The Groww connection (India): API key, access token, exchange and product."""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request

from app import brokers
from app.models import accounts
from app.brokers import groww as groww_client
from app.brokers.robinhood import LoginRequired
from app.http.kernel import (
    _bridge, _ctx, _error_response, _forget_broker_caches, _groww_token_info, _json, _switch_country, api,
)

log = logging.getLogger("dashboard")



# ============================================================================= Groww (India)
@api.get("/groww/status")
async def groww_status():
    return {**_groww_token_info(), "login_problem": _bridge().login_problem,
            "account": groww_client.ACCOUNT_NUMBER, "exchanges": list(groww_client.EXCHANGES),
            "products": list(groww_client.PRODUCTS), "is_current": brokers.broker() == brokers.GROWW}


@api.post("/groww/connect")
async def groww_connect(request: Request):
    body = await _json(request)
    if brokers.broker() != brokers.GROWW:
        await _switch_country("IN")
    mode = str(body.get("mode") or "approval")
    log.info("Groww connect requested from the dashboard (%s flow)", mode)
    try:
        info = await groww_client.connect(
            mode=mode,
            api_key=str(body.get("api_key") or ""),
            api_secret=str(body.get("api_secret") or ""),
            totp_secret=str(body.get("totp_secret") or ""),
            access_token=str(body.get("access_token") or ""),
            exchange=str(body.get("exchange") or "NSE"),
            product=str(body.get("product") or "CNC"),
            store=groww_client.AuthStore(accounts.groww_file()),
        )
    except (LoginRequired, groww_client.GrowwError) as exc:
        log.warning("Groww connect refused: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - shown to the person
        leaf = _ctx["leaf"](exc)
        log.exception("Groww connect crashed")
        raise HTTPException(status_code=502,
                            detail=f"Could not reach Groww: {type(leaf).__name__}: {leaf}") from None
    await _forget_broker_caches()
    rebuild = _ctx.get("rebuild_bridge")
    if rebuild is not None:
        await rebuild(accounts.require())
    _bridge().login_problem = None
    log.info("Groww connected from the dashboard (%s)", info.get("mode"))
    return {**_groww_token_info(), "ok": True}


@api.post("/groww/refresh")
async def groww_refresh():
    log.info("Renewing the Groww access token from the dashboard")
    try:
        await _bridge().tokens.force_refresh()
    except Exception as exc:
        log.warning("Groww token renewal failed: %s", _ctx["leaf"](exc))
        return _error_response(exc)
    _bridge().login_problem = None
    log.info("Groww access token renewed from the dashboard")
    return _groww_token_info()


@api.post("/groww/settings")
async def groww_settings(request: Request):
    """Exchange (NSE / BSE) and product (CNC / MIS / NRML) used for new orders."""
    body = await _json(request)
    store = groww_client.AuthStore(accounts.groww_file())
    data = store.read()
    if not groww_client.connected(data):
        raise HTTPException(status_code=400, detail="Connect Groww first")
    exchange = str(body.get("exchange") or data.get("exchange") or "NSE").upper()
    product = str(body.get("product") or data.get("product") or "CNC").upper()
    if exchange not in groww_client.EXCHANGES:
        raise HTTPException(status_code=400, detail="Exchange must be NSE or BSE")
    if product not in groww_client.PRODUCTS:
        raise HTTPException(status_code=400, detail="Product must be CNC, MIS or NRML")
    store.update(exchange=exchange, product=product)
    log.info("Groww orders now use %s / %s", exchange, product)
    return _groww_token_info()


@api.post("/groww/disconnect")
async def groww_disconnect(request: Request):
    body = await _json(request)
    if body.get("confirm") != "DISCONNECT":
        raise HTTPException(status_code=400, detail="Type DISCONNECT to confirm")
    groww_client.AuthStore(accounts.groww_file()).clear()
    await _bridge().rh.close()
    await _forget_broker_caches()
    _bridge().login_problem = "Groww is not connected"
    log.warning("Groww disconnected")
    return _groww_token_info()
