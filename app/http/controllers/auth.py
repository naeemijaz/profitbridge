"""Accounts: sign up, sign in, sign out, your own profile, and the administrator's user list."""

from __future__ import annotations

import asyncio
import logging

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

import config
from app.models import accounts
from app.http.kernel import (
    COOKIE_NAME, _client_ip, _cookie_user, _ctx, _json, _session_info, _session_response, admin_only, api,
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
    return _session_response(request, user, _session_info(user))


@api_open.post("/login")
async def login(request: Request):
    body = await _json(request)
    email = str(body.get("email") or "").strip().lower()
    ip = _client_ip(request)
    keys = (f"login:{ip}", f"login:{email}")
    if accounts.throttled(*keys):
        raise HTTPException(status_code=429, detail="Too many wrong tries. Wait 15 minutes and try again.")
    try:
        user = await asyncio.to_thread(accounts.verify_login, email, str(body.get("password") or ""))
    except accounts.AccountError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    if user is None:
        accounts.note_failure(*keys)
        log.warning("Wrong email or password from %s", ip)
        raise HTTPException(status_code=401, detail="Wrong email or password")
    accounts.clear_failures(*keys)
    return _session_response(request, user, _session_info(user))


@api_open.post("/logout")
async def logout(request: Request):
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
    log.warning("Password changed. Other browsers were signed out.")
    return {"ok": True}


@api.get("/admin/users", dependencies=[Depends(admin_only)])
async def admin_users():
    return {"users": accounts.list_users(), "signup_allowed": config.ALLOW_SIGNUP, "me": accounts.require().id}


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
        log.warning("Account %s %s by the administrator", target.email, "turned off" if body["disabled"] else "turned on")
    if "is_admin" in body:
        accounts.set_admin(target.id, bool(body["is_admin"]))
        log.warning("Account %s %s", target.email, "is now an administrator" if body["is_admin"] else "is no longer an administrator")
    return {"users": accounts.list_users()}
