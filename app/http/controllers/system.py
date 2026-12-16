"""Status and setup: the change pulse, the overview, the tunnel, settings and alert templates."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from typing import Any

from fastapi import Depends, HTTPException, Request

import config
from app import brokers
from app.models import accounts
from app.models import database as db
from app.brokers import groww as groww_client
from app.services import tunnel
from app.http.kernel import (
    _account_number, _accounts_cache, _bridge, _ctx, _json, _public_settings, _switch_country, _token_info,
    admin_only, api, is_local_request,
)

log = logging.getLogger("dashboard")



# ============================================================================= pulse
@api.get("/pulse")
async def pulse():
    """Cheap change marker. The dashboard polls it and reloads data only when it changes."""
    bridge = _bridge()
    me = accounts.require()
    extra = {"subs": accounts.subscriptions_marker(me.id)}
    if me.is_admin:
        extra["signals"] = accounts.list_signals(1, 1)["total"]
    return {**db.pulse(), **extra, "mode": "dry_run" if config.DRY_RUN else "live", "paused": config.TRADING_PAUSED,
            "login": bool(bridge.login_problem), "queue": bridge.queue.qsize(), "tunnel": tunnel.running(),
            "broker": bridge.broker}


# ============================================================================= overview
@api.get("/overview")
async def overview():
    bridge = _bridge()
    stats = db.stats()
    return {
        "mode": "dry_run" if config.DRY_RUN else "live",
        "paused": config.TRADING_PAUSED,
        "settings": _public_settings(),
        **brokers.public_info(),
        "robinhood": {**_token_info(), "login_problem": bridge.login_problem, "account": _account_number()},
        "broker_status": {**_token_info(), "login_problem": bridge.login_problem, "account": _account_number()},
        "queue": bridge.queue.qsize(),
        "live_orders_today": bridge.guards.live_today,
        "max_orders_per_day": config.MAX_ORDERS_PER_DAY,
        "last_result": bridge.last_result,
        "public_url": config.PUBLIC_URL,
        "tunnel_running": tunnel.running(),
        "port": config.PORT,
        "server_time": time.time(),
        "auto": _auto_summary(),
        **stats,
    }


def _auto_summary() -> dict[str, Any]:
    me = accounts.require()
    subs = accounts.user_subscriptions(me.id, brokers.market(me.id))       # this country's only
    return {"following": len(subs), "active": sum(1 for x in subs if x["active"]), "holding": sum(1 for x in subs if x["state"] != "flat"),
            "capital": round(sum(x["capital"] for x in subs), 2), "profit": round(sum(x["profit"] for x in subs), 2),
            "offered": len(accounts.list_tickers(enabled_only=True))}


@api.get("/tunnel")
async def tunnel_get():
    return tunnel.tunnel_status()


@api.post("/tunnel/start", dependencies=[Depends(admin_only)])
async def tunnel_start(request: Request):
    # The quick tunnel is for a PC without its own address, and it saves its temporary address as
    # PUBLIC_URL. On a hosted install (reached through a proxy on a real domain) that would replace
    # the real address with one that changes on every restart, so it is refused there.
    if not is_local_request(request):
        raise HTTPException(status_code=400, detail="This site already has its own address. The tunnel is only for a PC without one.")
    status = tunnel.start_tunnel()
    for _ in range(150):  # wait up to ~15 s for the address
        if status.get("url") or not tunnel.running():
            break
        await asyncio.sleep(0.1)
        status = tunnel.tunnel_status()
    return tunnel.tunnel_status()


@api.post("/tunnel/stop", dependencies=[Depends(admin_only)])
async def tunnel_stop():
    return tunnel.stop_tunnel()


# ============================================================================= pause / setup
@api.post("/pause")
async def pause(request: Request):
    body = await _json(request)
    paused = bool(body.get("paused"))
    config.update_settings({"TRADING_PAUSED": paused})
    log.warning("Trading %s from the dashboard", "PAUSED" if paused else "RESUMED")
    return {"paused": config.TRADING_PAUSED}


@api.get("/setup")
async def setup(request: Request):
    hosted = not is_local_request(request)
    stats = db.stats()
    token = _token_info()
    tested = stats["totals"]["orders"] > 0
    label = brokers.broker_label()
    broker_page = "/groww" if brokers.broker() == brokers.GROWW else "/robinhood"
    broker_text = ("Add your Groww API key once so ProfitBridge can reach your Groww account."
                   if brokers.broker() == brokers.GROWW
                   else "Log in once so ProfitBridge can reach your Agentic account.")
    steps = [
        {"id": "robinhood", "title": f"Connect {label}", "done": token["logged_in"] and not _bridge().login_problem,
         "text": broker_text, "link": broker_page, "action": f"Open {label}"},
        ({"id": "public", "title": "Public address", "done": True,
          "text": "This site is on the internet already. TradingView reaches it at its /webhook address.", "link": "/setup", "action": "Show address"}
         if hosted else
         {"id": "public", "title": "Add your public address", "done": bool(config.PUBLIC_URL),
          "text": "Start the tunnel (or use your server address) so TradingView can reach ProfitBridge.", "link": "/setup", "action": "Start tunnel"}),
        {"id": "tickers", "title": "Add tickers", "done": bool(accounts.list_tickers()),
         "text": "Add the tickers your TradingView strategy trades, e.g. SOXL. People can then subscribe to them.", "link": "/tickers", "action": "Open tickers"},
        {"id": "tradingview", "title": "Create the TradingView alerts", "done": accounts.list_signals(1, 1)["total"] > 0,
         "text": "Use the webhook URL and the message from the Tickers page. One alert per ticker.", "link": "/tickers", "action": "Show message"},
        {"id": "follow", "title": "Subscribe to a ticker", "done": bool(accounts.user_subscriptions(accounts.require().id, brokers.market())),
         "text": f"Choose the subscription size (at least {brokers.money(accounts.min_invest(), decimals=0)}). "
                 "Every signal then trades in your account too.", "link": "/auto", "action": "Open auto trading"},
    ]
    _ = (stats, tested)
    return {"steps": steps, "port": config.PORT, "public_url": config.PUBLIC_URL, "hosted": hosted, **brokers.public_info()}


@api.post("/check-public", dependencies=[Depends(admin_only)])
async def check_public():
    """Ask the public address for /health to see whether the tunnel reaches this bridge."""
    if not config.PUBLIC_URL:
        raise HTTPException(status_code=400, detail="Save your public address first")
    import httpx2

    url = f"{config.PUBLIC_URL}/health"
    try:
        async with httpx2.AsyncClient(timeout=12, follow_redirects=False) as http:
            response = await http.get(url)
        ok = response.status_code == 200 and response.headers.get("content-type", "").startswith("application/json") \
            and response.json().get("ok") is True
        detail = "The public address reaches this bridge." if ok else f"Got HTTP {response.status_code}, but not from this bridge."
    except Exception as exc:  # noqa: BLE001 - shown to the user
        ok, detail = False, f"Could not reach it: {type(exc).__name__}. Is the tunnel running?"
    return {"ok": ok, "detail": detail, "url": url}


# ============================================================================= settings
@api.get("/settings")
async def get_settings():
    return {
        "values": _public_settings(),
        "is_admin": accounts.require().is_admin,
        "server_settings": list(config.SERVER_SETTINGS),
        **brokers.public_info(),
        "countries": brokers.choices(),
        "readonly": {
            "HOST": config.HOST,
            "ROBINHOOD_MCP_URL": config.ROBINHOOD_MCP_URL,
            "GROWW_API_BASE": groww_client.API_BASE,
            "OAUTH_CALLBACK_PORT": config.OAUTH_CALLBACK_PORT,
            "DASHBOARD_REMOTE": config.DASHBOARD_REMOTE,
            "env_file": str(config.ENV_FILE) if accounts.require().is_admin else "",
            "database": str(db.db_file()) if accounts.require().is_admin else "Your own database on the server",
            "database_size": f"{(db.db_file().stat().st_size if db.db_file().exists() else 0) / 1048576:.1f} MB",
        },
    }


@api.post("/settings")
async def save_settings(request: Request):
    body = await _json(request)
    values = body.get("values")
    if not isinstance(values, dict) or not values:
        raise HTTPException(status_code=400, detail="Nothing to save")
    # masked / placeholder values are never written back
    if str(values.get("WEBHOOK_SECRET", "")).startswith("•"):
        values.pop("WEBHOOK_SECRET")
    values.pop("DASHBOARD_PASSWORD", None)      # replaced by accounts
    server_keys = [k for k in values if k in config.SERVER_SETTINGS]
    if server_keys and not accounts.require().is_admin:
        raise HTTPException(status_code=403, detail="Only the administrator can change server settings")
    going_live = "DRY_RUN" in values and str(values["DRY_RUN"]).lower() in ("false", "0", "no", "off") and config.DRY_RUN
    if going_live and body.get("confirm") != "LIVE":
        raise HTTPException(status_code=400, detail="Type LIVE to confirm turning off dry run")
    try:
        restart = config.update_settings(values)
    except config.SettingsError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if "ROBINHOOD_ACCOUNT_NUMBER" in values:
        _ctx["account_cache"].clear()
        _accounts_cache.update(at=0.0, items=[])
    if "COUNTRY" in values:
        await _switch_country(str(values["COUNTRY"]))
    changed = ", ".join(f"{k}={'***' if k == 'WEBHOOK_SECRET' else v}" for k, v in values.items())
    log.info("Settings changed from the dashboard: %s", changed)
    if going_live:
        log.warning("DRY RUN turned OFF from the dashboard - real orders will be placed")
    return {"ok": True, "restart_needed": restart, "values": _public_settings()}


@api.get("/settings/secret")
async def reveal_secret():
    return {"secret": config.WEBHOOK_SECRET}


@api.post("/settings/secret")
async def new_secret():
    secret = secrets.token_urlsafe(32)
    config.update_settings({"WEBHOOK_SECRET": secret})
    log.warning("Webhook secret changed from the dashboard - update your TradingView alerts")
    return {"secret": secret}


@api.get("/templates")
async def templates():
    """The webhook address and the alert messages TradingView needs.

    The webhook only accepts the administrator's signal secret with a ticker and buy or sell
    (app/services/signals.py), so these are the same messages the Tickers page shows. Members do
    not create TradingView alerts and get no messages (and never the signal secret).
    """
    base = config.PUBLIC_URL or "https://YOUR-PUBLIC-ADDRESS"
    messages: list[dict[str, Any]] = []
    if accounts.require().is_admin:
        from app.http.controllers.tickers import _signal_templates
        messages = _signal_templates()["messages"]
    try:
        orders_json = json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        orders_json = None
    return {
        "webhook_url": f"{base}/webhook",
        "public_url_set": bool(config.PUBLIC_URL),
        "messages": messages,
        "orders_json": orders_json,
    }
