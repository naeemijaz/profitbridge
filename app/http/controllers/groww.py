"""The Groww connection (India): API key, access token, exchange and product."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException, Request

from app import brokers
from app.models import accounts
from app.brokers import groww as groww_client
from app.brokers.robinhood import LoginRequired
from app.brokers import groww_multi as gw_multi
from app.http.kernel import (
    _bridge, _ctx, _error_response, _forget_broker_caches, _groww_token_info, _json, _switch_country, api,
)

log = logging.getLogger("dashboard")



# ============================================================================= Groww (India)
# A person may connect several Groww logins. Each one is an account of its own ("GROWW",
# "GROWW2", ...). One of them is the trading account: manual orders go there and the dashboard
# shows it; every subscription says which account it trades in.
def _slot(value: Any, live: list[str]) -> str:
    """Which login a request is about: a place ("groww2"), an account ("GROWW2"), or nothing
    (the trading account)."""
    name = str(value or "").strip().lower()
    if not name:
        return gw_multi.trading_slot(live) or gw_multi.SLOTS[0]
    if name not in gw_multi.SLOTS:
        raise HTTPException(status_code=400, detail="Unknown Groww account")
    return name


async def _groww_changed() -> None:
    """A login was added, replaced or removed: nothing read before may be shown again."""
    await _forget_broker_caches()
    _bridge().login_problem = None if gw_multi.connected() else "Groww is not connected"


@api.get("/groww/status")
async def groww_status():
    info = _groww_token_info()
    return {**info, "login_problem": _bridge().login_problem,
            "is_current": brokers.broker() == brokers.GROWW}


@api.post("/groww/connect")
async def groww_connect(request: Request):
    """Connect a Groww login. Body: mode, api_key, api_secret / totp_secret / access_token,
    optional label (a name for the account) and slot: "new" adds another Groww account next
    to the connected ones, a place name ("groww2") replaces that one's key, nothing means the
    trading account (the first one when none is connected)."""
    body = await _json(request)
    if brokers.broker() != brokers.GROWW:
        await _switch_country("IN")
    live = gw_multi.connected()
    wanted = str(body.get("slot") or "").strip().lower()
    if wanted == "new":
        slot = gw_multi.free_slot()
        if slot is None:
            raise HTTPException(status_code=400, detail=f"You can connect up to {len(gw_multi.SLOTS)} Groww accounts. "
                                                        "Disconnect one first.")
    else:
        slot = _slot(wanted, live)
    mode = str(body.get("mode") or "approval")
    log.info("Groww connect requested from the dashboard (%s flow, %s)", mode, gw_multi.account_of(slot))
    try:
        info = await groww_client.connect(
            mode=mode,
            api_key=str(body.get("api_key") or ""),
            api_secret=str(body.get("api_secret") or ""),
            totp_secret=str(body.get("totp_secret") or ""),
            access_token=str(body.get("access_token") or ""),
            label=str(body.get("label") or ""),
            store=gw_multi.stores()[slot],
        )
    except (LoginRequired, groww_client.GrowwError) as exc:
        log.warning("Groww connect refused: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - shown to the person
        leaf = _ctx["leaf"](exc)
        log.exception("Groww connect crashed")
        raise HTTPException(status_code=502,
                            detail=f"Could not reach Groww: {type(leaf).__name__}: {leaf}") from None
    await _bridge().rh.close_one(slot)                  # the next call uses the new key
    getattr(_bridge().tokens, "problems", {}).pop(slot, None)
    await _groww_changed()
    log.info("Groww connected from the dashboard (%s, %s)", info.get("mode"), gw_multi.account_of(slot))
    return {**_groww_token_info(), "ok": True, "connected_account": gw_multi.account_of(slot)}


@api.post("/groww/refresh")
async def groww_refresh(request: Request):
    """Renew the access token now. Body {"which": "groww2"} renews one login; without it, all."""
    try:
        which = str((await request.json()).get("which") or "").strip().lower() or None
    except Exception:  # noqa: BLE001 - no body is fine
        which = None
    if which is not None and which not in gw_multi.SLOTS:
        raise HTTPException(status_code=400, detail="Unknown Groww account")
    log.info("Renewing the Groww access token from the dashboard")
    try:
        await _bridge().tokens.force_refresh(which)
    except Exception as exc:
        log.warning("Groww token renewal failed: %s", _ctx["leaf"](exc))
        return _error_response(exc)
    _bridge().login_problem = None
    log.info("Groww access token renewed from the dashboard")
    return _groww_token_info()


@api.post("/groww/account")
async def groww_account(request: Request):
    """Change one connected Groww account. Body: {"which": "groww2", "label": "Dad"} renames it,
    {"which": "groww2", "trading": true} makes it the account manual orders go to and the
    dashboard shows."""
    body = await _json(request)
    live = gw_multi.connected()
    slot = _slot(body.get("which") or body.get("account"), live)
    if slot not in live:
        raise HTTPException(status_code=400, detail="That Groww account is not connected")
    if "label" in body:
        gw_multi.stores()[slot].update(label=str(body.get("label") or "").strip()[:40])
    if body.get("trading"):
        me = accounts.require()
        before = gw_multi.trading_slot(live)
        if before and before != slot:
            # subscriptions keep trading where they are: any that never had an account chosen
            # get the current trading account written in before the default changes
            accounts.pin_subscription_accounts(me.id, gw_multi.account_of(before), "IN")
        accounts.save_settings({"GROWW_ACCOUNT": gw_multi.account_of(slot)})
        log.warning("Groww trading account changed to %s", gw_multi.account_of(slot))
    await _groww_changed()
    return _groww_token_info()


@api.post("/groww/disconnect")
async def groww_disconnect(request: Request):
    """Body {"confirm": "DISCONNECT", "which": "groww2"} removes one Groww account; without
    `which`, all of them."""
    body = await _json(request)
    if body.get("confirm") != "DISCONNECT":
        raise HTTPException(status_code=400, detail="Type DISCONNECT to confirm")
    live = gw_multi.connected()
    which = str(body.get("which") or "").strip().lower()
    if which and which not in gw_multi.SLOTS:
        raise HTTPException(status_code=400, detail="Unknown Groww account")
    going = [which] if which else list(gw_multi.SLOTS)
    staying = [slot for slot in live if slot not in going]
    me = accounts.require()
    if staying:
        # another account stays: no subscription may be left pointing at the one that goes
        trading = gw_multi.account_of(gw_multi.trading_slot(live) or live[0])
        gone = {gw_multi.account_of(slot) for slot in going}
        busy = sorted(sub["symbol"] for sub in accounts.user_subscriptions(me.id, "IN")
                      if str(sub.get("account") or trading) in gone)
        if busy:
            raise HTTPException(status_code=400, detail=(
                f"Auto trading uses this Groww account for {', '.join(busy)}. "
                "Move those subscriptions to another account or unsubscribe first, then disconnect."))
    found = gw_multi.stores()
    for slot in going:
        found[slot].clear()
        await _bridge().rh.close_one(slot)
        getattr(_bridge().tokens, "problems", {}).pop(slot, None)
    await _groww_changed()
    log.warning("Groww disconnected (%s)", ", ".join(gw_multi.account_of(slot) for slot in going if slot in live) or "nothing was connected")
    return _groww_token_info()
