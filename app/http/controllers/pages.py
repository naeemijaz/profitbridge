"""Serving the dashboard itself: index.html and everything under public/."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.http.kernel import _check_access, _static, router



@router.get("/", include_in_schema=False)
async def index(request: Request):
    try:
        _check_access(request)
    except HTTPException:
        return PlainTextResponse("ProfitBridge is running. POST alerts to /webhook\n")
    return _static("index.html", "text/html; charset=utf-8")


PAGE_IDS = ("trade", "dashboard", "alerts", "orders", "logs", "robinhood", "groww", "broker", "test", "tools",
            "setup", "settings", "login", "signup", "connect", "users", "auto", "tickers")


@router.get("/callback", include_in_schema=False)
async def robinhood_return(request: Request):
    """Robinhood's return address with this site in place of 127.0.0.1:8765.

    Robinhood sends the browser to http://127.0.0.1:8765/callback?code=...&state=... . The same
    path and query on this site (https://<domain>/callback?code=...&state=...) finishes the
    sign-in exactly like /oauth/robinhood/callback: the one-time state says whose sign-in it is.
    Defined before "/{page}", which would otherwise answer 404 for it.
    """
    from app.http.controllers import robinhood as rh_controller
    return await rh_controller.robinhood_oauth_callback(request)


@router.get("/{page}", include_in_schema=False)
async def page(page: str, request: Request):
    """Clean page addresses such as /orders all load the same app."""
    if page not in PAGE_IDS:
        raise HTTPException(status_code=404, detail="Not Found")
    _check_access(request)
    return _static("index.html", "text/html; charset=utf-8")


ASSET_FOLDERS = ("css", "js", "fonts", "img")


ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


@router.get("/assets/{folder}/{name}", include_in_schema=False)
async def asset(folder: str, name: str, request: Request):
    """Files under public/css, public/js, public/fonts and public/img."""
    _check_access(request)
    media = {".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
             ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png",
             ".ico": "image/x-icon"}.get(Path(name).suffix)
    if not media or folder not in ASSET_FOLDERS or not ASSET_NAME_RE.match(name):
        raise HTTPException(status_code=404, detail="Not Found")
    return _static(f"{folder}/{name}", media)
