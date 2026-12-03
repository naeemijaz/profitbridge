"""
Every page and every API route of the dashboard, in one list.

Importing a controller is what registers its routes, so this file is the map of
what the web layer answers. bootstrap/application.py imports it once, through
kernel.attach().
"""

from __future__ import annotations

from app.http.kernel import api, api_open, router

# Importing a controller registers its routes on `router`, `api` or `api_open`.
from app.http.controllers import (      # noqa: F401  (imported for the side effect)
    auth,
    auto,
    broker,
    groww,
    pages,
    portfolio,
    records,
    robinhood,
    system,
    tickers,
    trading,
)

router.include_router(api_open)
router.include_router(api)
