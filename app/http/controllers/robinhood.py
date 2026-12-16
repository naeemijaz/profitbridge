"""The Robinhood connection (United States): both ways of signing in, accounts, live data and tools.

Two ways to connect. A person can have one, or both at the same time (app/brokers/robinhood_both.py
then sends every call to the connection the account belongs to):

    Agentic   /api/robinhood/login ...     OAuth on Robinhood's page, then MCP   (app/brokers/robinhood.py)
    Login     /api/robinhood/signin ...    Robinhood email + password, REST      (app/brokers/robinhood_login.py)
"""

from __future__ import annotations

import asyncio
import html
import logging
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

import config
from app import brokers
from app.models import accounts
from app.brokers import groww as groww_client
from app.brokers import robinhood as rh_client
from app.brokers import robinhood_both as rh_both
from app.brokers import robinhood_login as rh_login
from app.services import orders
from app.http.kernel import (
    _account_number, _accounts_cache, _bridge, _ctx, _error_response, _forget_broker_caches, _json, _list_accounts,
    _hidden_accounts, _pf, _rh_has_agentic, _rh_token_info, _rh_uses_login, _saved_tools, _shown_accounts, _switch_country,
    _view_account, api, router,
)

log = logging.getLogger("dashboard")


# One Robinhood sign-in at a time: they all come back to the same callback port.
_login_state = accounts.PerUser("rh_login", lambda: {"state": "idle", "url": None, "error": None,
                                                     "started": None, "finished": None})
_login_run = accounts.PerUser("rh_login_run", lambda: {"task": None, "pasted": None})
_login_owner: dict[str, Any] = {"user_id": None}

# Sign-ins waiting for Robinhood to send the browser back to https://<domain>/oauth/robinhood/callback,
# keyed by the OAuth "state" in the login link. The return trip comes from robinhood.com, so the
# browser does not send the SameSite=Strict session cookie; the state is what ties it to the person.
_by_state: dict[str, dict[str, Any]] = {}


# ----------------------------------------------------------------------------- second way in: email + password
# Unlike the OAuth sign-in nothing comes back to a shared port, so any number of people can
# sign in at the same time. Each person has an own task, an own state and an own answer slot.
SIGNIN_TRIES = 5                    # sign-ins one person may start ...
SIGNIN_WINDOW_SECONDS = 900         # ... within this time (keeps a wrong password from locking the Robinhood account)

_signin = accounts.PerUser("rh_signin", lambda: {"state": "idle", "step": None, "need": None, "error": None,
                                                 "username": None, "started": None, "finished": None})
_signin_run = accounts.PerUser("rh_signin_run", lambda: {"task": None, "answer": None, "tries": []})

SIGNIN_STEPS = {
    "signing_in": "Signing in to Robinhood…",
    "verifying": "Robinhood wants to verify this sign-in…",
    "approve": "Waiting for you to approve in the Robinhood app…",
    "checking": "Checking the code…",
    "finishing": "Robinhood is finishing the verification…",
    "reading": "Signed in. Reading your account…",
}


def _signin_public() -> dict[str, Any]:
    """The progress of this person's email + password sign-in. Never a password or a token."""
    state = dict(_signin)
    state["message"] = SIGNIN_STEPS.get(state.get("step") or "", "")
    state["enabled"] = rh_login.ENABLED
    return state


async def _use_new_login(method: str) -> None:
    """A Robinhood login was just saved for one of the two connections. Close that connection's
    session (the next call opens it with the new tokens) and forget which account belongs
    where, so the account list is read again. The other connection is not touched."""
    bridge = _bridge()
    await bridge.rh.close_one(method)
    getattr(bridge.tokens, "problems", {}).pop(method, None)
    bridge.login_problem = None


def _signin_slot(username: str, wanted: str) -> str:
    """Where this sign-in is saved. A Robinhood login that is already connected is renewed in
    its own place, whatever was asked. Otherwise "new" takes the next free place (a second,
    third... Robinhood login), a named place is used as asked, and nothing means the first."""
    found = rh_both.stores()
    live = rh_both.connected()
    for slot in rh_both.LOGINS:
        if slot not in live:
            continue
        saved = found[slot].read()
        # logins saved before the fingerprint existed are recognised by their masked email
        same = saved.get("user_key") == rh_login.user_key(username) if saved.get("user_key") \
            else str(saved.get("username") or "") == rh_login.mask_username(username)
        if same:
            return slot
    if wanted == "new":
        slot = rh_both.free_login()
        if slot is None:
            raise HTTPException(status_code=400, detail=f"You can connect up to {len(rh_both.LOGINS)} Robinhood logins. "
                                                        "Disconnect one first.")
        return slot
    if wanted in rh_both.LOGINS:
        return wanted
    if wanted:
        raise HTTPException(status_code=400, detail="Unknown connection")
    return rh_both.LOGIN


async def _run_signin(username: str, password: str, mfa_code: str, slot: str = rh_both.LOGIN) -> None:
    loop = asyncio.get_running_loop()

    async def ask(info: dict[str, Any]) -> str:
        """Robinhood wants a code: show the box on the dashboard and wait for the answer."""
        future: asyncio.Future[str] = loop.create_future()
        _signin_run["answer"] = future
        _signin.update(state="code", step=None, error=None,
                       need={"kind": info.get("kind"), "via": info.get("via"), "problem": info.get("error"),
                             "attempts_left": info.get("attempts_left")})
        try:
            return await future
        finally:
            _signin_run["answer"] = None

    def tell(info: dict[str, Any]) -> None:
        step = str(info.get("step") or "")
        _signin.update(state="approve" if step == "approve" else "working", step=step, need=None)

    try:
        await rh_login.connect(username, password, ask=ask, tell=tell, mfa_code=mfa_code, store=rh_both.stores()[slot])
        await _forget_broker_caches()
        await _use_new_login(slot)
        _signin.update(state="done", step=None, need=None, error=None, finished=time.time())
        log.info("Robinhood connected from the dashboard (%s)", rh_both.LABELS[slot])
    except asyncio.CancelledError:
        _signin.update(state="idle", step=None, need=None, error=None)
        raise
    except rh_login.SignInError as exc:
        _signin.update(state="error", step=None, need=None, error=str(exc), finished=time.time())
        log.warning("Robinhood sign-in did not finish: %s", exc)
    except BaseException as exc:  # noqa: BLE001 - shown to the person
        leaf = _ctx["leaf"](exc)
        message = str(leaf) if isinstance(leaf, (rh_client.LoginRequired, rh_login.RobinhoodError)) \
            else f"{type(leaf).__name__}: {leaf}"
        _signin.update(state="error", step=None, need=None, error=message, finished=time.time())
        log.warning("Robinhood sign-in failed: %s", message)
    finally:
        password = ""  # noqa: F841 - dropped as soon as the sign-in is over


async def _signin_settled(seconds: float) -> dict[str, Any]:
    """Wait a little, so the answer already says what Robinhood wants next."""
    for _ in range(int(seconds * 10)):
        if _signin["state"] != "working":
            break
        await asyncio.sleep(0.1)
    return _signin_public()


@api.post("/robinhood/signin")
async def robinhood_signin(request: Request):
    """Connect Robinhood with the Robinhood email and password. The password is used for this
    one sign-in and is not stored or logged."""
    if not rh_login.ENABLED:
        raise HTTPException(status_code=403, detail="Signing in with email and password is switched off on this ProfitBridge.")
    body = await _json(request)
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    mfa_code = str(body.get("mfa_code") or "").strip()
    if not username or not password:
        raise HTTPException(status_code=400, detail="Enter your Robinhood email and password.")
    if len(username) > 254 or len(password) > 256 or len(mfa_code) > 12:
        raise HTTPException(status_code=400, detail="That does not look like a Robinhood email and password.")
    task = _signin_run["task"]
    if task and not task.done():
        raise HTTPException(status_code=409, detail="A Robinhood sign-in is already running. Finish or cancel it first.")
    slot = _signin_slot(username, str(body.get("slot") or "").strip().lower())
    now = time.time()
    tries = [t for t in _signin_run["tries"] if now - t < SIGNIN_WINDOW_SECONDS]
    if len(tries) >= SIGNIN_TRIES:
        wait = int((SIGNIN_WINDOW_SECONDS - (now - tries[0])) // 60) + 1
        raise HTTPException(status_code=429, detail=f"Too many sign-in attempts. Wait {wait} minute{'' if wait == 1 else 's'} "
                                                    "and try again, so Robinhood does not lock the account.")
    _signin_run["tries"] = tries + [now]

    if brokers.broker() != brokers.ROBINHOOD:
        await _switch_country("US")
    _signin.update(state="working", step="signing_in", need=None, error=None, started=now, finished=None,
                   username=rh_login.mask_username(username), slot=slot)
    _signin_run["task"] = asyncio.create_task(_run_signin(username, password, mfa_code, slot))
    return await _signin_settled(12)


@api.post("/robinhood/signin/code")
async def robinhood_signin_code(request: Request):
    """The code Robinhood sent (SMS, email) or the one from the authenticator app."""
    body = await _json(request)
    code = "".join(ch for ch in str(body.get("code") or "") if ch.isalnum())
    if not 4 <= len(code) <= 12:
        raise HTTPException(status_code=400, detail="Type the code exactly as Robinhood sent it.")
    task, answer = _signin_run["task"], _signin_run["answer"]
    if not task or task.done() or answer is None or answer.done():
        raise HTTPException(status_code=400, detail="No sign-in is waiting for a code. Start again.")
    _signin.update(state="working", step="checking", need=None)
    answer.set_result(code)
    return await _signin_settled(15)


@api.post("/robinhood/signin/cancel")
async def robinhood_signin_cancel():
    task = _signin_run["task"]
    if task and not task.done():
        task.cancel()
    _signin.update(state="idle", step=None, need=None, error=None)
    return _signin_public()


# ============================================================================= Robinhood
@api.get("/robinhood/status")
async def robinhood_status():
    return {
        **_rh_token_info(),
        "login_problem": _bridge().login_problem,
        "account": _account_number(),
        "account_pinned": bool(config.ACCOUNT_NUMBER),
        "login": dict(_login_state),
        "signin": _signin_public(),
        "tools_saved": len(_saved_tools()) if brokers.broker() == brokers.ROBINHOOD else len(rh_client.load_saved_tools()),
        "is_current": brokers.broker() == brokers.ROBINHOOD,
    }


@api.post("/robinhood/refresh")
async def robinhood_refresh(request: Request):
    """Renew the login now. Body {"which": "agentic" | "login" | "login2" ...} renews one connection; without it, every connected one."""
    try:
        which = str((await request.json()).get("which") or "") or None
    except Exception:  # noqa: BLE001 - no body is fine
        which = None
    if which not in (None, *rh_both.NAMES):
        raise HTTPException(status_code=400, detail="Unknown connection")
    try:
        await _bridge().tokens.force_refresh(which)
    except Exception as exc:
        return _error_response(exc)
    _bridge().login_problem = None
    log.info("Robinhood token refreshed from the dashboard%s", f" ({rh_both.LABELS[which]})" if which else "")
    return _rh_token_info()


async def _run_login(fresh: bool, redirect_uri: str) -> None:
    me = accounts.require().id
    entry: dict[str, Any] = {"future": _login_run["pasted"], "outcome": None, "finished": asyncio.Event()}
    states: list[str] = []

    def finish(state: str, message: str | None) -> None:
        entry["outcome"] = (state, message)
        entry["finished"].set()

    def got_url(url: str) -> None:
        state = (parse_qs(urlparse(url).query).get("state") or [""])[0]
        if state:
            _by_state[state] = entry
            states.append(state)
        _login_state.update(state="waiting", url=url)

    try:
        tools = await rh_client.login(manual=False, open_browser=False, url_callback=got_url, fresh=fresh,
                                      pasted=_login_run["pasted"], redirect_uri=redirect_uri)
        _login_state.update(state="done", finished=time.time(), url=None, tools=len(tools))
        finish("done", None)
        await _use_new_login("agentic")     # the next call uses the new login
        _ctx["account_cache"].clear()
        _accounts_cache.update(at=0.0, items=[])
        _pf.update(at=0.0, live=None, trades=None, error=None)
        log.info("Robinhood connected (%s tools)", len(tools))
    except asyncio.CancelledError:
        _login_state.update(state="idle", url=None, error="Login cancelled")
        finish("error", "The sign-in was cancelled in ProfitBridge.")
        raise
    except BaseException as exc:  # noqa: BLE001 - shown to the user
        leaf = _ctx["leaf"](exc)
        message = f"{type(leaf).__name__}: {leaf}"
        if isinstance(leaf, OSError) and getattr(leaf, "errno", None) in (98, 48, 10048):
            message = f"Port {config.OAUTH_CALLBACK_PORT} is busy. Close the other program and try again."
        elif isinstance(leaf, asyncio.TimeoutError):
            message = "The sign-in was not finished within 10 minutes. Start again."
        elif "state" in str(leaf).lower() and "mismatch" in str(leaf).lower():
            message = "That address belongs to a different sign-in. Start again and use the newest link."
        elif "invalid_grant" in str(leaf):
            message = ("Robinhood refused the sign-in code (invalid_grant). A code works once and only for a short time. "
                       "Press Connect Robinhood again, approve, then copy the 127.0.0.1 address and come straight back: "
                       "this page finishes by itself.")
        elif "redirect" in str(leaf).lower() and redirect_uri != config.OAUTH_LOOPBACK_REDIRECT_URI:
            message = (f"Robinhood did not accept the return address {redirect_uri}. "
                       f"Set OAUTH_REDIRECT_URI={config.OAUTH_LOOPBACK_REDIRECT_URI} in .env, restart, "
                       f"and finish the sign-in by pasting the address. ({message})")
        _login_state.update(state="error", error=message, url=None, finished=time.time())
        finish("error", message)
        log.warning("Connecting Robinhood failed: %s", message)
    finally:
        for state in states:
            _by_state.pop(state, None)
        if _login_owner["user_id"] == me:
            _login_owner["user_id"] = None


@api.post("/robinhood/login")
async def robinhood_login(request: Request):
    body = await _json(request)
    me = accounts.require().id
    task = _login_run["task"]
    if task and not task.done():
        return dict(_login_state)
    if _login_owner["user_id"] not in (None, me):
        raise HTTPException(status_code=409, detail="Another person is connecting Robinhood right now. Try again in a minute.")
    _login_owner["user_id"] = me
    redirect_uri = config.oauth_redirect_uri()
    public = redirect_uri != config.OAUTH_LOOPBACK_REDIRECT_URI
    _login_state.update(state="starting", url=None, error=None, started=time.time(), finished=None,
                        public_redirect=public, redirect_uri=redirect_uri)
    _login_run["pasted"] = asyncio.get_running_loop().create_future()
    _login_run["task"] = asyncio.create_task(_run_login(bool(body.get("fresh")), redirect_uri))
    for _ in range(80):  # wait up to ~8 s for the link (or an instant finish)
        if _login_state["state"] != "starting":
            break
        await asyncio.sleep(0.1)
    return dict(_login_state)


@api.post("/robinhood/login/complete")
async def robinhood_login_complete(request: Request):
    """Finish the sign-in with the address the browser ended on (when it could not reach this computer)."""
    body = await _json(request)
    text = str(body.get("url") or "").strip()
    if "code=" not in text and "error=" not in text:
        raise HTTPException(status_code=400, detail="That is not the address Robinhood sent you to. Copy the whole address bar after you approve.")
    task, pasted = _login_run["task"], _login_run["pasted"]
    if not task or task.done() or pasted is None or pasted.done():
        raise HTTPException(status_code=400, detail="No sign-in is waiting. Start again.")
    pasted.set_result(text)
    for _ in range(150):  # up to ~15 s for Robinhood to exchange the code
        if _login_state["state"] in ("done", "error"):
            break
        await asyncio.sleep(0.1)
    return dict(_login_state)


def _callback_page(ok: bool, text: str) -> HTMLResponse:
    """The page the Robinhood tab lands on after the person approves (or refuses)."""
    title = "Robinhood is connected" if ok else "Robinhood was not connected"
    color = "#16a34a" if ok else "#dc2626"
    mark = "&#10003;" if ok else "&#10005;"
    script = ("<script>setTimeout(function(){try{window.close()}catch(e){}"
              "location.replace('/dashboard')},2500)</script>") if ok else ""
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} · ProfitBridge</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6fb;color:#1c2333;
font-family:system-ui,-apple-system,"Segoe UI",sans-serif;padding:16px}}
.box{{background:#fff;border-radius:16px;box-shadow:0 8px 30px rgba(20,30,60,.08);padding:32px 28px;max-width:440px;text-align:center}}
.mark{{width:52px;height:52px;border-radius:50%;margin:0 auto 14px;display:grid;place-items:center;color:#fff;font-size:26px;background:{color}}}
h1{{font-size:20px;margin:0 0 8px}}p{{margin:0 0 18px;color:#5b6475;line-height:1.5}}
a{{display:inline-block;padding:10px 18px;border-radius:10px;background:#2440e0;color:#fff;text-decoration:none}}
@media (prefers-color-scheme:dark){{body{{background:#0f1420;color:#e6e9f2}}.box{{background:#182031}}p{{color:#9aa3b5}}}}</style>
</head><body><div class="box"><div class="mark">{mark}</div><h1>{title}</h1><p>{html.escape(text)}</p>
<a href="/dashboard">Go to ProfitBridge</a></div>{script}</body></html>"""
    return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.get(config.ROBINHOOD_CALLBACK_PATH, include_in_schema=False)
async def robinhood_oauth_callback(request: Request):
    """Robinhood sends the browser here after the person approves, on a hosted install."""
    query = request.url.query
    params = dict(request.query_params)
    entry = _by_state.get(params.get("state", ""))
    if entry is None:
        log.warning("Robinhood callback with an unknown or finished sign-in")
        return _callback_page(False, "This sign-in link is old or was already used. Go back to ProfitBridge and press Connect Robinhood again.")
    future = entry["future"]
    if future is not None and not future.done():
        future.set_result("?" + query)
    try:
        await asyncio.wait_for(entry["finished"].wait(), timeout=20)   # Robinhood exchanges the code in a second or two
    except asyncio.TimeoutError:
        pass
    outcome = entry.get("outcome")
    if outcome and outcome[0] == "done":
        return _callback_page(True, "You can close this tab. ProfitBridge has finished connecting your account.")
    if outcome:
        return _callback_page(False, outcome[1] or "The sign-in failed. Go back to ProfitBridge and try again.")
    if "error" in params:
        return _callback_page(False, f"Robinhood said: {params.get('error')} {params.get('error_description', '')}".strip())
    return _callback_page(True, "Approved. Go back to ProfitBridge; it finishes connecting in a moment.")


@api.post("/robinhood/login/cancel")
async def robinhood_login_cancel():
    task = _login_run["task"]
    if task and not task.done():
        task.cancel()
    _login_state.update(state="idle", url=None)
    return dict(_login_state)


@api.post("/robinhood/logout")
async def robinhood_logout(request: Request):
    body = await _json(request)
    if body.get("confirm") != "DISCONNECT":
        raise HTTPException(status_code=400, detail="Type DISCONNECT to confirm")
    which = str(body.get("which") or "").strip().lower()
    if which not in ("", *rh_both.NAMES):
        raise HTTPException(status_code=400, detail="Unknown connection")
    live = rh_both.connected()
    going = [which] if which else list(live)
    staying = [name for name in live if name not in going]
    bridge = _bridge()

    if staying and going:
        # One connection stays. Nothing may be left pointing at an account only the other one reaches.
        try:
            menu = await _account_menu(refresh=True)
        except Exception:  # noqa: BLE001 - cannot be checked right now: do not block the disconnect
            menu = None
        if menu:
            lost = [a for a in menu["accounts"] if a.get("connection") in going]
            busy = sorted({symbol for a in lost for symbol in a["subscriptions"]})
            if busy:
                raise HTTPException(status_code=400, detail=(
                    f"Auto trading uses an account of this connection for {', '.join(busy)}. "
                    "Move those subscriptions to another account or unsubscribe first, then disconnect."))
            if config.ACCOUNT_NUMBER and config.ACCOUNT_NUMBER in {a["account_number"] for a in lost}:
                config.update_settings({"ROBINHOOD_ACCOUNT_NUMBER": ""})      # the trading account is found again

    found = rh_both.stores()
    for slot in (name for name in going if rh_both.is_login(name)):
        task = _signin_run["task"]
        if task and not task.done() and _signin.get("slot", rh_both.LOGIN) == slot:
            task.cancel()
        await rh_login.revoke(found[slot])              # ends the session at Robinhood too (best effort)
        found[slot].clear()
        _signin.update(state="idle", step=None, need=None, error=None)
    if rh_both.AGENTIC in going:
        found[rh_both.AGENTIC].clear()
    for name in going:
        await bridge.rh.close_one(name)
        getattr(bridge.tokens, "problems", {}).pop(name, None)
    _ctx["account_cache"].clear()
    _accounts_cache.update(at=0.0, items=[])
    _pf.update(at=0.0, live=None, trades=None, error=None)
    bridge.login_problem = None if staying else "Robinhood is not connected"
    log.warning("Robinhood disconnected (%s)", ", ".join(rh_both.LABELS[name] for name in going) or "nothing was connected")
    return _rh_token_info()


@api.get("/trade/accounts")
async def trade_accounts(refresh: bool = False):
    try:
        async with _bridge().rh.use() as session:
            trading = await _ctx["resolve_account"](session)
            accounts = await _list_accounts(session, refresh=refresh)
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)
    return {"accounts": _shown_accounts(accounts, trading), "trading_account": trading}


# ----------------------------------------------------------------------------- which accounts to show
async def _account_menu(refresh: bool = False) -> dict[str, Any]:
    async with _bridge().rh.use() as session:
        trading = await _ctx["resolve_account"](session)
        items = await _list_accounts(session, refresh=refresh)
    hidden = _hidden_accounts()
    used = _accounts_in_use(trading)
    live = rh_both.connected()
    return {
        # an account that auto trading runs in is always shown, like the trading account
        "accounts": [{**a, "trading": a["account_number"] == trading, "subscriptions": used.get(a["account_number"], []),
                      "shown": a["account_number"] == trading or a["account_number"] in used
                      or a["account_number"] not in hidden} for a in items],
        "trading_account": trading,
        "method": "both" if len(live) > 1 else (("login" if rh_both.is_login(live[0]) else "agentic") if live else "agentic"),
        # the trading account can be chosen when more than one account can take orders
        "can_choose_trading": sum(1 for a in items if a["tradable"]) > 1,
        "account_pinned": bool(config.ACCOUNT_NUMBER),
    }


def _accounts_in_use(trading: str) -> dict[str, list[str]]:
    """account -> the tickers whose subscription buys and sells in it."""
    used: dict[str, list[str]] = {}
    for sub in accounts.user_subscriptions(accounts.require().id, "US"):
        used.setdefault(str(sub.get("account") or trading), []).append(sub["symbol"])
    return used


@api.get("/robinhood/accounts")
async def robinhood_accounts(refresh: bool = False):
    """Every account of this Robinhood login, with whether ProfitBridge shows it."""
    try:
        return await _account_menu(refresh)
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)


@api.post("/robinhood/accounts")
async def robinhood_accounts_save(request: Request):
    """Save which accounts are shown. Body: {"shown": ["5QY...", ...]}. Hidden accounts stay
    connected at Robinhood; they are only left out of ProfitBridge. The trading account is always shown."""
    body = await _json(request)
    shown = body.get("shown")
    if not isinstance(shown, list) or len(shown) > 50:
        raise HTTPException(status_code=400, detail="shown must be a list of account numbers")
    wanted = {str(number) for number in shown}
    try:
        menu = await _account_menu()
        known = {a["account_number"] for a in menu["accounts"]}
        in_use = {a["account_number"] for a in menu["accounts"] if a["subscriptions"]}
        hidden = sorted(known - wanted - {menu["trading_account"]} - in_use)
        accounts.save_settings({"HIDDEN_ACCOUNTS": hidden})
        log.info("Robinhood accounts shown: %s of %s", len(known) - len(hidden), len(known))
        return await _account_menu()
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)


@api.post("/robinhood/accounts/trading")
async def robinhood_accounts_trading(request: Request):
    """Choose the account manual orders go to and the dashboard shows. Any account that can
    take orders: every account of the email + password login, and the Agentic account."""
    body = await _json(request)
    number = str(body.get("account") or "").strip()
    try:
        menu = await _account_menu(refresh=True)
        chosen = next((a for a in menu["accounts"] if a["account_number"] == number), None)
        if chosen is None:
            raise HTTPException(status_code=400, detail="Unknown account")
        if not chosen["tradable"]:
            raise HTTPException(status_code=400, detail="Robinhood lets the agent look at this account but not trade it. "
                                                        "Connect with email and password to trade it.")
        # Subscriptions keep trading where they are: any that never had an account chosen get
        # the current trading account written in before the default changes.
        accounts.pin_subscription_accounts(accounts.require().id, menu["trading_account"])
        try:
            config.update_settings({"ROBINHOOD_ACCOUNT_NUMBER": number})
        except config.SettingsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        accounts.save_settings({"HIDDEN_ACCOUNTS": sorted(_hidden_accounts() - {number})})
        _ctx["account_cache"].clear()
        _pf.update(at=0.0, live=None, trades=None, error=None)
        log.warning("Trading account changed to ...%s from the Robinhood page", number[-4:])
        return await _account_menu()
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)


# kind -> (tool, needs account, extra arguments)
DATA_TOOLS: dict[str, tuple[str, bool, dict[str, Any]]] = {
    "accounts": ("get_accounts", False, {}),
    "portfolio": ("get_portfolio", True, {}),
    "positions": ("get_equity_positions", True, {"nonzero": True}),
    "option_positions": ("get_option_positions", True, {"nonzero": True}),
    "equity_orders": ("get_equity_orders", True, {}),
    "option_orders": ("get_option_orders", True, {}),
    "approvals": ("get_trade_approvals", True, {}),
    "approval_setting": ("get_trade_approval_setting", True, {}),
    "realized_pnl": ("get_realized_pnl", True, {"span": "all"}),
    "trade_history": ("get_pnl_trade_history", True, {"span": "all"}),
}


@api.get("/robinhood/data/{kind}")
async def robinhood_data(kind: str, account: str = ""):
    if kind not in DATA_TOOLS:
        raise HTTPException(status_code=404, detail="Unknown data")
    tool, needs_account, extra = DATA_TOOLS[kind]
    try:
        async with _bridge().rh.use() as session:
            arguments = dict(extra)
            if needs_account:
                arguments["account_number"], _, _ = await _view_account(session, account)
            result = await session.call_tool(tool, arguments)
        data = rh_client.result_to_dict(result)
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(exc)
    return {"kind": kind, "tool": tool, "account": arguments.get("account_number"), "fetched_at": time.time(), **data}


@api.get("/tools")
async def tools():
    items = _saved_tools()
    return {"items": [{"name": t.get("name"), "title": t.get("title"), "description": t.get("description"),
                       "read_only": (t.get("annotations") or {}).get("readOnlyHint"),
                       "args": list(((t.get("input_schema") or {}).get("properties") or {}).keys())} for t in items]}


@api.get("/tools/{name}")
async def tool_detail(name: str):
    tool = orders.find_tool(_saved_tools(), name)
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")
    return tool


@api.post("/tools/refresh")
async def tools_refresh():
    if brokers.broker() == brokers.GROWW:
        return {"count": len(groww_client.TOOLS)}     # fixed list, nothing to fetch
    if not _rh_has_agentic():
        return {"count": len(rh_login.TOOLS)}         # email + password only: a fixed list as well
    try:
        items = await rh_client._list_tools(_bridge().rh.agentic)
        rh_client.save_tools(items)
    except Exception as exc:
        return _error_response(exc)
    return {"count": len(items)}
