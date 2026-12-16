"""Accounts: sign up, sign in, sign out, your own profile, and the administrator's user list."""

from __future__ import annotations

import asyncio
import logging

from typing import Any

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

import config
from app.models import accounts
from app import brokers
from app.brokers import robinhood_both as rh_both
from app.models import database as db
from app.http.kernel import (
    COOKIE_NAME, _client_ip, _cookie_user, _ctx, _json, _session_info, _session_response, _user_agent, admin_only, api,
    api_open,
)

log = logging.getLogger("dashboard")



@api_open.get("/session")
async def session(request: Request):
    return _session_info(_cookie_user(request))


@api_open.post("/signup")
async def signup(request: Request):
    body = await _json(request)
    ip = _client_ip(request)
    if not (config.ALLOW_SIGNUP or accounts.count_users() == 0):
        raise HTTPException(status_code=403, detail="New accounts are turned off. Ask the administrator.")
    if accounts.throttled(f"signup:{ip}"):
        raise HTTPException(status_code=429, detail="Too many new accounts from this address. Try again later.")
    password = str(body.get("password") or "")
    try:
        user = await asyncio.to_thread(accounts.create_user, str(body.get("email") or ""), password, str(body.get("name") or ""))
    except accounts.AccountError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    accounts.note_failure(f"signup:{ip}")      # counts sign-ups per address, not failures
    accounts.set_signup_origin(user.id, ip, _user_agent(request))
    accounts.add_event(user.id, "signup", ip, _user_agent(request), _where_from(request))
    return _session_response(request, user, _session_info(user))


@api_open.post("/login")
async def login(request: Request):
    body = await _json(request)
    email = str(body.get("email") or "").strip().lower()
    ip = _client_ip(request)
    keys = (f"login:{ip}", f"login:{email}")
    if accounts.throttled(*keys):
        raise HTTPException(status_code=429, detail="Too many wrong tries. Wait 15 minutes and try again.")
    known = accounts.find_by_email(email)
    try:
        user = await asyncio.to_thread(accounts.verify_login, email, str(body.get("password") or ""))
    except accounts.AccountError as exc:
        accounts.add_event(_row_id(known), "login_failed", ip, _user_agent(request), "The account is turned off")
        raise HTTPException(status_code=403, detail=str(exc)) from None
    if user is None:
        accounts.note_failure(*keys)
        accounts.add_event(_row_id(known), "login_failed", ip, _user_agent(request), "Wrong password")
        log.warning("Wrong email or password from %s", ip)
        raise HTTPException(status_code=401, detail="Wrong email or password")
    accounts.clear_failures(*keys)
    accounts.add_event(user.id, "login", ip, _user_agent(request), _where_from(request))
    return _session_response(request, user, _session_info(user))


def _row_id(found: Any) -> int | None:
    """The id of what accounts.find_by_email returned (a row or a User), or None."""
    if not found:
        return None
    return found["id"] if isinstance(found, dict) else getattr(found, "id", None)


def _where_from(request: Request) -> str:
    """What the browser says about itself besides the User-Agent: language, and the page it came from."""
    parts = []
    language = (request.headers.get("accept-language") or "").split(",")[0].strip()
    if language:
        parts.append(f"language {language[:20]}")
    country = request.headers.get("cf-ipcountry")       # only behind Cloudflare
    if country:
        parts.append(f"country {country[:4]}")
    return ", ".join(parts)


@api_open.post("/logout")
async def logout(request: Request):
    leaving = _cookie_user(request)
    if leaving is not None:
        accounts.add_event(leaving.id, "logout", _client_ip(request), _user_agent(request))
    accounts.delete_session(request.cookies.get(COOKIE_NAME))
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@api.get("/account")
async def account_get():
    user = accounts.require()
    return {**user.public(), "webhook_secret_set": bool(accounts.webhook_secret())}


@api.post("/account")
async def account_save(request: Request):
    body = await _json(request)
    accounts.update_profile(accounts.require().id, str(body.get("name") or ""))
    return (accounts.get_user(accounts.require().id) or accounts.require()).public()


@api.post("/account/password")
async def account_password(request: Request):
    body = await _json(request)
    user = accounts.require()
    if accounts.throttled(f"pw:{user.id}"):
        raise HTTPException(status_code=429, detail="Too many wrong tries. Wait 15 minutes and try again.")
    try:
        await asyncio.to_thread(accounts.change_password, user.id, str(body.get("current") or ""), str(body.get("new") or ""),
                                request.cookies.get(COOKIE_NAME))
    except accounts.AccountError as exc:
        accounts.note_failure(f"pw:{user.id}")
        raise HTTPException(status_code=400, detail=str(exc)) from None
    accounts.add_event(user.id, "password", _client_ip(request), _user_agent(request), "Password changed")
    log.warning("Password changed. Other browsers were signed out.")
    return {"ok": True}


@api.get("/admin/users", dependencies=[Depends(admin_only)])
async def admin_users():
    return {"users": accounts.list_users(), "signup_allowed": config.ALLOW_SIGNUP, "me": accounts.require().id}


def _user_trading(user_id: int) -> dict[str, Any]:
    """What this person did in their own database: orders, and their activity log."""
    out: dict[str, Any] = {"orders": {}, "last_orders": [], "activity": [], "first_activity": None, "last_activity": None}
    path = db.db_file(user_id)
    if not path.exists():
        return out
    import sqlite3

    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            out["orders"] = {f"{'live' if r['live'] else 'test'}:{r['status']}": r["n"] for r in
                             conn.execute("SELECT live, status, COUNT(*) AS n FROM orders GROUP BY live, status")}
            out["last_orders"] = [dict(r) for r in conn.execute(
                "SELECT ts, source, live, status, symbol, side, qty, order_type, error FROM orders ORDER BY id DESC LIMIT 15")]
            names = ",".join("?" * len(db.ACTIVITY_LOGGERS))
            hidden = " ".join("AND message NOT LIKE ?" for _ in db.ACTIVITY_HIDDEN)
            out["activity"] = [dict(r) for r in conn.execute(
                f"SELECT ts, level, message FROM logs WHERE logger IN ({names}) AND level IN ('INFO','WARNING','ERROR','CRITICAL') {hidden}"
                " ORDER BY id DESC LIMIT 60", [*db.ACTIVITY_LOGGERS, *db.ACTIVITY_HIDDEN])]
            span = conn.execute("SELECT MIN(ts) AS first, MAX(ts) AS last FROM logs").fetchone()
            out["first_activity"], out["last_activity"] = span["first"], span["last"]
        finally:
            conn.close()
    except sqlite3.Error:
        log.exception("Could not read the history of account %s", user_id)
    return out


@api.get("/admin/users/{user_id}", dependencies=[Depends(admin_only)])
async def admin_user_detail(user_id: int):
    """Everything known about one account: who and where from (addresses, browsers, sign-ins),
    what is connected, and what they did (subscriptions, signals, orders, activity)."""
    detail = accounts.user_detail(user_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    info = brokers.info(user_id)
    detail["broker"] = {
        "country": info["code"], "country_label": info["label"], "broker_label": info["broker_label"],
        "country_chosen": bool(detail["country"]),
        "robinhood": rh_both.connected(user_id),            # [], ["agentic"], ["login"] or both
        "groww": accounts._any_login(user_id, robinhood=False),
        "connected": accounts.broker_file(user_id).exists(),
    }
    detail.update(await asyncio.to_thread(_user_trading, user_id))
    return detail


@api.post("/admin/users/{user_id}", dependencies=[Depends(admin_only)])
async def admin_user_update(user_id: int, request: Request):
    body = await _json(request)
    me = accounts.require()
    target = accounts.get_user(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Unknown account")
    if target.id == me.id:
        raise HTTPException(status_code=400, detail="You cannot change your own account here")
    if "disabled" in body:
        accounts.set_disabled(target.id, bool(body["disabled"]))
        if body["disabled"]:
            await _ctx["drop_bridge"](target.id)       # stops its alerts and background work
        accounts.add_event(target.id, "admin", detail=f"Turned {'off' if body['disabled'] else 'on'} by {me.email}")
        log.warning("Account %s %s by the administrator", target.email, "turned off" if body["disabled"] else "turned on")
    if "is_admin" in body:
        accounts.set_admin(target.id, bool(body["is_admin"]))
        accounts.add_event(target.id, "admin", detail=f"{'Made' if body['is_admin'] else 'No longer'} administrator, by {me.email}")
        log.warning("Account %s %s", target.email, "is now an administrator" if body["is_admin"] else "is no longer an administrator")
    return {"users": accounts.list_users()}
