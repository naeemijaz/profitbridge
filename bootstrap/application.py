"""
Builds the FastAPI application and wires the three layers together.

    bootstrap/   this file: start-up, shutdown, and who gets handed what
    app/         the application itself (brokers, models, services, http)
    config/      settings and the order templates

Nothing below contains business logic. The engine does not know about the web layer,
and the controllers reach the engine only through the objects handed over here.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

import config
from app.http import kernel
from app.http.controllers import portfolio as portfolio_controller
from app.http.controllers import webhook
from app.models import accounts
from app.services import engine, orders, tunnel
from app.services.engine import bridges, drop_bridge, execute_signal, get_bridge, journal, rebuild_bridge
from bootstrap.logging import log, setup_logging


# ----------------------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    orders.load_templates()  # fail early if orders.json is broken
    users = accounts.all_users()
    for user in users:
        if not user.disabled and accounts.any_broker_connected(user.id):
            get_bridge(user)        # accounts with a broker login start working at once
    recorder = asyncio.create_task(portfolio_controller.portfolio_recorder())
    log.info("ProfitBridge started: %s account%s, %s with a broker connected", len(users), "" if len(users) == 1 else "s", len(bridges))
    log.info("Dashboard: http://127.0.0.1:%s/", config.PORT)
    if not users:
        log.warning("No account yet. Open the dashboard and create the first account (it becomes the administrator).")
    if config.TUNNEL_AUTOSTART:
        tunnel.start_tunnel()
    try:
        found = await webhook.recover_signals()     # a signal a restart interrupted is finished now, not lost
        if found["resumed"] or found["missed"]:
            log.warning("Signals interrupted by the last restart: %s finished now, %s too old (marked missed)",
                        found["resumed"], found["missed"])
    except Exception:  # noqa: BLE001 - never keep the app from starting
        log.exception("Could not check for interrupted signals")
    yield
    await webhook.drain_signals()                   # signals being traded right now finish first
    recorder.cancel()
    tunnel.stop_tunnel()
    for found in list(bridges.values()):
        await found.stop()


app = FastAPI(title="ProfitBridge", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)


app.include_router(webhook.router)

kernel.attach(
    app,
    get_bridge=get_bridge,
    signal_ctx=engine.SIGNAL_CTX,
    running_signals=webhook._running_signals,
    bridges=bridges,
    drop_bridge=drop_bridge,
    rebuild_bridge=rebuild_bridge,
    execute_signal=execute_signal,
    journal=journal,
    account_cache=engine._account_cache,
    resolve_account=engine.resolve_account_number,
    resolve_option=engine.resolve_option_id,
    walk=engine._walk_dicts,
    leaf=engine._leaf_exception,
)
