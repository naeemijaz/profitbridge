"""A stand-in for api.robinhood.com (the private REST API behind the email + password sign-in),
so the second Robinhood connection can be tested end to end without a real account.

People it knows (password for all of them: PASSWORD):

    plain@example.com     signs straight in
    mfa@example.com       has an authenticator app: needs the code MFA_CODE
    sms@example.com       new device: Robinhood texts the code SMS_CODE
    prompt@example.com    new device: has to be approved in the Robinhood app
    noacct@example.com    signs in, but has no brokerage account

A device that was verified once is remembered, like the real thing.
"""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

PASSWORD = "correct-horse-battery"
MFA_CODE = "123456"
SMS_CODE = "654321"
CLIENT_ID = "c82SH0WZOsabOXGP2sxqcj34FxkvfnWRZBKlBjFS"
PEOPLE = ("plain@example.com", "mfa@example.com", "sms@example.com", "prompt@example.com", "noacct@example.com",
          "second@example.com")           # a second Robinhood customer, with an account of their own

app = FastAPI()

ACCESS: dict[str, dict[str, Any]] = {}       # access token -> {"user", "expired"}
REFRESH: dict[str, str] = {}                 # refresh token -> user
VERIFIED: set[tuple[str, str]] = set()       # (user, device_token)
WORKFLOWS: dict[str, dict[str, Any]] = {}    # workflow id -> {...}
MACHINES: dict[str, str] = {}                # machine id -> workflow id
CHALLENGES: dict[str, dict[str, Any]] = {}   # challenge id -> {...}
ORDERS: dict[str, dict[str, Any]] = {}
OPTION_ORDERS: dict[str, dict[str, Any]] = {}
# positions are kept per account, like the real thing
POSITIONS: dict[str, dict[str, dict[str, float]]] = {"5QT11111": {"MARA": {"quantity": 1100.0, "average_buy_price": 14.2}}, "8RA22222": {}}
COUNT = {"logins": 0, "refreshes": 0, "posts": 0, "gets": 0, "prompt_polls": 0, "throttle": 0, "revoked": 0}
SEEN: list[dict[str, Any]] = []              # every sign-in form, password blanked, for the tests to inspect
SEQ = {"n": 0}

ACCOUNTS = [
    {"account_number": "5QT11111", "type": "cash", "brokerage_account_type": "individual", "option_level": "option_level_2",
     "buying_power": "25000.0000", "cash": "25000.0000", "portfolio_cash": "25000.0000", "deactivated": False,
     "cash_available_for_withdrawal": "24000.0000", "cash_held_for_orders": "0.0000", "state": "active"},
    {"account_number": "8RA22222", "type": "cash", "brokerage_account_type": "ira_roth", "option_level": None,
     "buying_power": "900.0000", "cash": "900.0000", "portfolio_cash": "900.0000", "deactivated": False,
     "cash_available_for_withdrawal": "0.0000", "cash_held_for_orders": "0.0000", "state": "active"},
    {"account_number": "6QS33333", "type": "cash", "brokerage_account_type": "individual", "option_level": None,
     "buying_power": "7000.0000", "cash": "7000.0000", "portfolio_cash": "7000.0000", "deactivated": False,
     "cash_available_for_withdrawal": "7000.0000", "cash_held_for_orders": "0.0000", "state": "active"},
]
SECOND = {"6QS33333"}                       # the account of second@example.com; the others belong to everyone else
INSTRUMENTS = {
    "MARA": {"id": "11111111-aaaa-4aaa-8aaa-000000000001", "symbol": "MARA", "simple_name": "MARA Holdings", "name": "MARA Holdings, Inc.",
             "tradeable": True, "tradability": "tradable", "state": "active", "type": "stock", "fractional_tradability": "tradable"},
    "SOXL": {"id": "11111111-aaaa-4aaa-8aaa-000000000002", "symbol": "SOXL", "simple_name": "Direxion Semiconductor Bull 3X", "name": "Direxion Daily Semiconductor Bull 3X Shares",
             "tradeable": True, "tradability": "tradable", "state": "active", "type": "etp", "fractional_tradability": "tradable"},
    "SPY": {"id": "11111111-aaaa-4aaa-8aaa-000000000003", "symbol": "SPY", "simple_name": "SPDR S&P 500 ETF", "name": "SPDR S&P 500 ETF Trust",
            "tradeable": True, "tradability": "tradable", "state": "active", "type": "etp", "fractional_tradability": "tradable"},
    "DEAD": {"id": "11111111-aaaa-4aaa-8aaa-000000000004", "symbol": "DEAD", "simple_name": "Delisted Co", "name": "Delisted Co",
             "tradeable": False, "tradability": "untradable", "state": "inactive", "type": "stock", "fractional_tradability": "untradable"},
}
PRICES = {"MARA": 15.00, "SOXL": 40.00, "SPY": 600.00, "DEAD": 0.10}
OPTION = {"id": "22222222-bbbb-4bbb-8bbb-000000000001", "chain_symbol": "SPY", "chain_id": "c1", "expiration_date": "2027-01-15",
          "strike_price": "600.0000", "type": "call", "state": "active", "tradability": "tradable"}


async def form_of(request: Request) -> dict[str, str]:
    """A urlencoded body, read by hand so the tests need no extra package."""
    from urllib.parse import parse_qs

    return {k: v[0] for k, v in parse_qs((await request.body()).decode(), keep_blank_values=True).items()}


def base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def user_of(request: Request) -> str | None:
    COUNT["gets" if request.method == "GET" else "posts"] += 1
    given = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    entry = ACCESS.get(given)
    if not entry or entry["expired"]:
        return None
    return entry["user"]


def denied() -> JSONResponse:
    return JSONResponse({"detail": "Invalid token."}, status_code=401)


def new_tokens(user: str) -> dict[str, Any]:
    SEQ["n"] += 1
    access, refresh = f"acc-{SEQ['n']}-{uuid.uuid4().hex}", f"ref-{SEQ['n']}-{uuid.uuid4().hex}"
    ACCESS[access] = {"user": user, "expired": False}
    REFRESH[refresh] = user
    return {"access_token": access, "expires_in": 86400, "token_type": "Bearer", "scope": "internal",
            "refresh_token": refresh, "mfa_code": None, "backup_code": None}


# ============================================================================= sign-in
@app.post("/oauth2/token/")
async def token(request: Request):
    form = await form_of(request)
    SEEN.append({**{k: v for k, v in form.items() if k != "password"}, "had_password": "password" in form,
                 "content_type": request.headers.get("content-type", "")})
    if form.get("client_id") != CLIENT_ID:
        return JSONResponse({"error": "invalid_client"}, status_code=401)

    if form.get("grant_type") == "refresh_token":
        COUNT["refreshes"] += 1
        user = REFRESH.pop(str(form.get("refresh_token")), None)         # single use, like the real thing
        if not user:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        for entry in ACCESS.values():                                    # the old access token dies with it
            if entry["user"] == user:
                entry["expired"] = True
        return new_tokens(user)

    COUNT["logins"] += 1
    user, device = str(form.get("username") or "").lower(), str(form.get("device_token") or "")
    if user not in PEOPLE or form.get("password") != PASSWORD:
        return JSONResponse({"detail": "Unable to log in with provided credentials."}, status_code=400)
    if not device:
        return JSONResponse({"device_token": ["This field is required."]}, status_code=400)
    if user == "mfa@example.com":
        if not form.get("mfa_code"):
            return JSONResponse({"mfa_required": True, "mfa_type": "app"}, status_code=400)
        if form.get("mfa_code") != MFA_CODE:
            return JSONResponse({"detail": "Please enter a valid code."}, status_code=400)
    if user in ("sms@example.com", "prompt@example.com") and (user, device) not in VERIFIED:
        workflow = str(uuid.uuid4())
        WORKFLOWS[workflow] = {"user": user, "device": device, "kind": "sms" if user.startswith("sms") else "prompt",
                               "challenge": None, "approved": False}
        return JSONResponse({"verification_workflow": {"id": workflow, "workflow_status": "workflow_status_internal_pending"}},
                            status_code=403)
    return new_tokens(user)


@app.post("/oauth2/revoke_token/")
async def revoke(request: Request):
    form = await form_of(request)
    COUNT["revoked"] += 1
    token_value = str(form.get("token"))
    REFRESH.pop(token_value, None)
    if token_value in ACCESS:
        ACCESS[token_value]["expired"] = True
    return Response(status_code=200)


@app.post("/pathfinder/user_machine/")
async def user_machine(request: Request):
    body = await request.json()
    workflow = WORKFLOWS.get((body.get("input") or {}).get("workflow_id"))
    if not workflow or body.get("device_id") != workflow["device"] or body.get("flow") != "suv":
        return JSONResponse({"detail": "unknown workflow"}, status_code=400)
    machine = str(uuid.uuid4())
    MACHINES[machine] = (body.get("input") or {}).get("workflow_id")
    challenge = str(uuid.uuid4())
    CHALLENGES[challenge] = {"id": challenge, "type": workflow["kind"], "status": "issued", "remaining_attempts": 3,
                             "workflow": MACHINES[machine]}
    workflow["challenge"] = challenge
    return {"id": machine}


@app.get("/pathfinder/inquiries/{machine}/user_view/")
async def user_view(machine: str):
    workflow = WORKFLOWS.get(MACHINES.get(machine, ""))
    if not workflow:
        return JSONResponse({"detail": "not found"}, status_code=404)
    challenge = CHALLENGES[workflow["challenge"]]
    return {"context": {"sheriff_challenge": {k: challenge[k] for k in ("id", "type", "status", "remaining_attempts")}}}


@app.post("/pathfinder/inquiries/{machine}/user_view/")
async def user_view_continue(machine: str, request: Request):
    workflow = WORKFLOWS.get(MACHINES.get(machine, ""))
    if not workflow:
        return JSONResponse({"detail": "not found"}, status_code=404)
    challenge = CHALLENGES[workflow["challenge"]]
    if challenge["status"] == "validated":
        workflow["approved"] = True
        VERIFIED.add((workflow["user"], workflow["device"]))
        return {"type_context": {"result": "workflow_status_approved"}}
    return {"type_context": {"result": "workflow_status_internal_pending"}}


@app.post("/challenge/{challenge}/respond/")
async def respond(challenge: str, request: Request):
    form = await form_of(request)
    entry = CHALLENGES.get(challenge)
    if not entry:
        return JSONResponse({"detail": "not found"}, status_code=404)
    if form.get("response") == SMS_CODE:
        entry["status"] = "validated"
        return {"id": challenge, "status": "validated"}
    entry["remaining_attempts"] -= 1
    return JSONResponse({"detail": "Challenge response is invalid.",
                         "challenge": {"id": challenge, "status": "issued", "remaining_attempts": entry["remaining_attempts"]}},
                        status_code=400)


@app.get("/push/{challenge}/get_prompts_status/")
async def prompt_status(challenge: str):
    entry = CHALLENGES.get(challenge)
    if not entry:
        return JSONResponse({"detail": "not found"}, status_code=404)
    COUNT["prompt_polls"] += 1
    return {"challenge_status": entry["status"]}


# ============================================================================= account data
@app.get("/user/")
async def user(request: Request):
    who = user_of(request)
    return {"username": who, "email": who} if who else denied()


def account_rows(request: Request, who: str) -> list[dict[str, Any]]:
    if who == "noacct@example.com":
        return []
    mine = [a for a in ACCOUNTS if (a["account_number"] in SECOND) == (who == "second@example.com")]
    return [{**a, "url": f"{base(request)}/accounts/{a['account_number']}/"} for a in mine]


@app.get("/accounts/")
async def accounts(request: Request):
    who = user_of(request)
    if not who:
        return denied()
    rows = account_rows(request, who)
    if request.query_params.get("default_to_all_accounts") != "true":
        rows = rows[:1]
    return {"next": None, "previous": None, "results": rows}


@app.get("/accounts/{number}/")
async def account(number: str, request: Request):
    who = user_of(request)
    if not who:
        return denied()
    row = next((a for a in account_rows(request, who) if a["account_number"] == number), None)
    return row or JSONResponse({"detail": "Not found."}, status_code=404)


def invested(number: str = "5QT11111") -> float:
    return sum(p["quantity"] * PRICES.get(s, 0) for s, p in POSITIONS.get(number, {}).items())


@app.get("/portfolios/{number}/")
async def portfolio(number: str, request: Request):
    who = user_of(request)
    if not who:
        return denied()
    row = next((a for a in ACCOUNTS if a["account_number"] == number), None)
    if not row:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    value = float(row["cash"]) + invested(number)
    return {"account": f"{base(request)}/accounts/{number}/", "equity": f"{value:.4f}", "extended_hours_equity": f"{value:.4f}",
            "market_value": f"{invested(number):.4f}", "withdrawable_amount": row["cash_available_for_withdrawal"],
            "equity_previous_close": f"{value - 10:.4f}"}


@app.get("/positions/")
async def positions(request: Request):
    who = user_of(request)
    if not who:
        return denied()
    number = request.query_params.get("account_number") or ""
    rows = []
    for symbol, pos in POSITIONS.get(number, {}).items():
        instrument = INSTRUMENTS[symbol]
        held = sum(float(o["quantity"]) for o in ORDERS.values()
                   if o["symbol"] == symbol and o["account_number"] == number and o["side"] == "sell" and o["state"] in ("queued", "confirmed"))
        # no "symbol" here on purpose: the client has to look it up from the instrument
        rows.append({"instrument": f"{base(request)}/instruments/{instrument['id']}/", "instrument_id": instrument["id"],
                     "quantity": f"{pos['quantity']:.8f}", "average_buy_price": f"{pos['average_buy_price']:.4f}",
                     "shares_held_for_sells": f"{held:.8f}", "shares_held_for_buys": "0.00000000",
                     "created_at": "2026-11-02T14:30:00Z", "updated_at": "2026-12-01T14:30:00Z"})
    if request.query_params.get("nonzero") == "true":
        rows = [r for r in rows if float(r["quantity"]) != 0]
    return {"next": None, "results": rows}


@app.get("/instruments/")
async def instruments(request: Request):
    if not user_of(request):
        return denied()
    symbol, query = request.query_params.get("symbol"), request.query_params.get("query")
    rows = list(INSTRUMENTS.values())
    if symbol:
        rows = [r for r in rows if r["symbol"] == symbol.upper()]
    elif query:
        rows = [r for r in rows if query.lower() in (r["symbol"] + " " + r["name"]).lower()]
    return {"next": None, "results": [{**r, "url": f"{base(request)}/instruments/{r['id']}/"} for r in rows]}


@app.get("/instruments/{instrument_id}/")
async def instrument(instrument_id: str, request: Request):
    if not user_of(request):
        return denied()
    row = next((r for r in INSTRUMENTS.values() if r["id"] == instrument_id), None)
    return {**row, "url": f"{base(request)}/instruments/{row['id']}/"} if row else JSONResponse({"detail": "Not found."}, status_code=404)


@app.get("/quotes/")
async def quotes(request: Request):
    if not user_of(request):
        return denied()
    if COUNT["throttle"] > 0:
        COUNT["throttle"] -= 1
        return JSONResponse({"detail": "Request was throttled."}, status_code=429, headers={"Retry-After": "1"})
    symbols = [s for s in (request.query_params.get("symbols") or "").upper().split(",") if s]
    if any(s not in PRICES for s in symbols):
        return JSONResponse({"detail": "Invalid symbols."}, status_code=400)
    return {"results": [{"symbol": s, "last_trade_price": f"{PRICES[s]:.6f}", "last_extended_hours_trade_price": f"{PRICES[s] + 0.05:.6f}",
                         "bid_price": f"{PRICES[s] - 0.01:.6f}", "ask_price": f"{PRICES[s] + 0.01:.6f}", "bid_size": 100,
                         "ask_size": 200, "previous_close": f"{PRICES[s] - 0.5:.6f}", "adjusted_previous_close": f"{PRICES[s] - 0.5:.6f}",
                         "trading_halted": False, "updated_at": "2026-12-09T15:00:00Z",
                         "instrument_id": INSTRUMENTS[s]["id"]} for s in symbols]}


# ============================================================================= stock orders
def order_view(order: dict[str, Any], request: Request) -> dict[str, Any]:
    done = order["state"] in ("filled", "cancelled", "rejected")
    out = {k: v for k, v in order.items() if k not in ("symbol", "reads", "sent")}
    out.update(url=f"{base(request)}/orders/{order['id']}/", account=f"{base(request)}/accounts/{order['account_number']}/",
               instrument=f"{base(request)}/instruments/{order['instrument_id']}/",
               cancel=None if done else f"{base(request)}/orders/{order['id']}/cancel/",
               executions=[{"id": str(uuid.uuid4()), "price": order["average_price"], "quantity": order["cumulative_quantity"]}]
               if order["state"] == "filled" else [])
    out.pop("account_number")
    return out


def advance(order: dict[str, Any]) -> None:
    """A market order fills on the second look, like a real one takes a moment."""
    if COUNT.get("hold"):
        return
    order["reads"] += 1
    if order["state"] in ("queued", "confirmed") and order["trigger"] == "immediate" and order["reads"] >= 2 \
            and (order["type"] == "market" or order.get("preset_percent_limit") or order.get("marketable")):
        order.update(state="filled", cumulative_quantity=order["quantity"], average_price=f"{PRICES[order['symbol']]:.8f}",
                     updated_at="2026-12-09T15:00:05Z")
        qty = float(order["quantity"])
        pos = POSITIONS.setdefault(order["account_number"], {}).setdefault(order["symbol"], {"quantity": 0.0, "average_buy_price": 0.0})
        if order["side"] == "buy":
            total = pos["quantity"] * pos["average_buy_price"] + qty * PRICES[order["symbol"]]
            pos["quantity"] += qty
            pos["average_buy_price"] = total / pos["quantity"]
        else:
            pos["quantity"] = max(pos["quantity"] - qty, 0.0)


@app.post("/orders/")
async def place(request: Request):
    who = user_of(request)
    if not who:
        return denied()
    if "application/json" not in request.headers.get("content-type", ""):
        return JSONResponse({"detail": "send JSON"}, status_code=415)
    body = await request.json()
    number = str(body.get("account") or "").rstrip("/").rsplit("/", 1)[-1]
    account_row = next((a for a in ACCOUNTS if a["account_number"] == number), None)
    symbol = str(body.get("symbol") or "")
    if not account_row or not str(body.get("account")).startswith(base(request)):
        return JSONResponse({"account": ["Invalid hyperlink - Object does not exist."]}, status_code=400)
    if symbol not in INSTRUMENTS or not str(body.get("instrument", "")).endswith(f"/instruments/{INSTRUMENTS[symbol]['id']}/"):
        return JSONResponse({"instrument": ["Invalid hyperlink - Object does not exist."]}, status_code=400)
    try:
        uuid.UUID(str(body.get("ref_id")))
    except ValueError:
        return JSONResponse({"ref_id": ["Must be a valid UUID."]}, status_code=400)
    for existing in ORDERS.values():
        if existing["ref_id"] == body["ref_id"]:
            existing["sent"] += 1                      # the same order twice must never become two orders
            return JSONResponse(order_view(existing, request), status_code=201)
    quantity = float(body.get("quantity") or 0)
    if quantity <= 0:
        return JSONResponse({"quantity": ["Ensure this value is greater than 0."]}, status_code=400)
    if body.get("type") == "limit" and not body.get("price"):
        return JSONResponse({"price": ["This field is required for limit orders."]}, status_code=400)
    price = float(body.get("price") or PRICES[symbol])
    if body.get("side") == "buy" and price * quantity > float(account_row["buying_power"]):
        return JSONResponse({"detail": "Not enough buying power."}, status_code=400)
    if body.get("side") == "sell" and quantity > POSITIONS.get(number, {}).get(symbol, {}).get("quantity", 0):
        return JSONResponse({"detail": "Not enough shares to sell."}, status_code=400)
    order_id = str(uuid.uuid4())
    marketable = body.get("type") == "limit" and body.get("trigger") == "immediate" and (
        (body.get("side") == "buy" and price >= PRICES[symbol]) or (body.get("side") == "sell" and price <= PRICES[symbol]))
    ORDERS[order_id] = {
        "id": order_id, "ref_id": body["ref_id"], "account_number": number, "instrument_id": INSTRUMENTS[symbol]["id"],
        "symbol": symbol, "side": body.get("side"), "type": body.get("type"), "trigger": body.get("trigger"),
        "time_in_force": body.get("time_in_force"), "quantity": f"{quantity:.8f}", "price": body.get("price"),
        "stop_price": body.get("stop_price"), "state": "queued", "cumulative_quantity": "0.00000000", "average_price": None,
        "market_hours": body.get("market_hours"), "extended_hours": body.get("extended_hours"),
        "preset_percent_limit": body.get("preset_percent_limit"), "marketable": marketable,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "reject_reason": None, "reads": 0, "sent": 1, "body": body,
    }
    return JSONResponse(order_view(ORDERS[order_id], request), status_code=201)


@app.get("/orders/")
async def order_list(request: Request):
    who = user_of(request)
    if not who:
        return denied()
    number = request.query_params.get("account_numbers")
    rows = [o for o in reversed(list(ORDERS.values())) if o["account_number"] == number]
    page = int(request.query_params.get("page") or 1)
    size = 2                                           # tiny pages, so paging is really exercised
    chunk = rows[(page - 1) * size: page * size]
    more = len(rows) > page * size
    return {"next": f"{base(request)}/orders/?account_numbers={number}&page={page + 1}" if more else None,
            "results": [order_view(o, request) for o in chunk]}


@app.get("/orders/{order_id}/")
async def order_one(order_id: str, request: Request):
    if not user_of(request):
        return denied()
    order = ORDERS.get(order_id)
    if not order:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    advance(order)
    return order_view(order, request)


@app.post("/orders/{order_id}/cancel/")
async def order_cancel(order_id: str, request: Request):
    if not user_of(request):
        return denied()
    order = ORDERS.get(order_id)
    if not order:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    if order["state"] in ("filled", "cancelled"):
        return JSONResponse({"detail": "Order cannot be cancelled at this time."}, status_code=400)
    order["state"] = "cancelled"
    return {}


# ============================================================================= options (just enough)
@app.get("/options/instruments/")
async def option_instruments(request: Request):
    if not user_of(request):
        return denied()
    q = request.query_params
    hit = q.get("chain_symbol") == "SPY" and q.get("expiration_dates", OPTION["expiration_date"]) == OPTION["expiration_date"] \
        and float(q.get("strike_price") or 600) == 600 and q.get("type", "call") == "call"
    return {"next": None, "results": [{**OPTION, "url": f"{base(request)}/options/instruments/{OPTION['id']}/"}] if hit else []}


@app.get("/options/instruments/{option_id}/")
async def option_instrument(option_id: str, request: Request):
    if not user_of(request):
        return denied()
    if option_id != OPTION["id"]:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    return {**OPTION, "url": f"{base(request)}/options/instruments/{OPTION['id']}/"}


@app.get("/options/positions/")
async def option_positions(request: Request):
    if not user_of(request):
        return denied()
    if request.query_params.get("account_numbers") != "5QT11111":
        return {"next": None, "results": []}
    return {"next": None, "results": [{"option": f"{base(request)}/options/instruments/{OPTION['id']}/", "option_id": OPTION["id"],
                                       "chain_symbol": "SPY", "type": "long", "quantity": "2.0000", "average_price": "350.0000",
                                       "trade_value_multiplier": "100.0000", "pending_sell_quantity": "0.0000"}]}


@app.get("/options/orders/")
async def option_orders(request: Request):
    if not user_of(request):
        return denied()
    return {"next": None, "results": list(reversed(list(OPTION_ORDERS.values())))}


@app.post("/options/orders/")
async def option_place(request: Request):
    if not user_of(request):
        return denied()
    body = await request.json()
    leg = (body.get("legs") or [{}])[0]
    if not str(leg.get("option", "")).endswith(f"/options/instruments/{OPTION['id']}/") or body.get("type") != "limit":
        return JSONResponse({"detail": "Invalid option order."}, status_code=400)
    order_id = str(uuid.uuid4())
    OPTION_ORDERS[order_id] = {"id": order_id, "ref_id": body.get("ref_id"), "state": "queued", "type": "limit",
                               "trigger": body.get("trigger"), "direction": body.get("direction"), "price": body.get("price"),
                               "quantity": body.get("quantity"), "chain_symbol": "SPY", "processed_quantity": "0.00000",
                               "time_in_force": body.get("time_in_force"),
                               "cancel_url": f"{base(request)}/options/orders/{order_id}/cancel/",
                               "legs": [{"option": leg.get("option"), "side": leg.get("side"),
                                         "position_effect": leg.get("position_effect"), "ratio_quantity": 1}], "body": body}
    return JSONResponse(OPTION_ORDERS[order_id], status_code=201)


@app.post("/options/orders/{order_id}/cancel/")
async def option_cancel(order_id: str, request: Request):
    if not user_of(request):
        return denied()
    if order_id not in OPTION_ORDERS:
        return JSONResponse({"detail": "Not found."}, status_code=404)
    OPTION_ORDERS[order_id].update(state="cancelled", cancel_url=None)
    return {}


# ============================================================================= switches for the tests
@app.get("/debug/state")
async def debug_state():
    return {"count": COUNT, "orders": list(ORDERS.values()), "option_orders": list(OPTION_ORDERS.values()),
            "seen": SEEN, "live_access": sum(1 for e in ACCESS.values() if not e["expired"]),
            "refresh_tokens": len(REFRESH), "verified": sorted(f"{u}|{d}" for u, d in VERIFIED)}


@app.post("/debug/expire")
async def debug_expire():
    """Every access token stops working now; the refresh tokens still work."""
    for entry in ACCESS.values():
        entry["expired"] = True
    return {"ok": True}


@app.post("/debug/revoke")
async def debug_revoke():
    """As if the person changed the password: access and refresh tokens are all gone."""
    for entry in ACCESS.values():
        entry["expired"] = True
    REFRESH.clear()
    return {"ok": True}


@app.post("/debug/approve")
async def debug_approve():
    """The person taps Yes in the Robinhood app."""
    for entry in CHALLENGES.values():
        if entry["type"] == "prompt":
            entry["status"] = "validated"
    return {"ok": True}


@app.post("/debug/throttle")
async def debug_throttle():
    COUNT["throttle"] = 1
    return {"ok": True}


@app.post("/debug/many")
async def debug_many():
    """A full account: 33 more positions, big and small, up and down (for the dashboard's holdings table)."""
    names = ("NVDA SNAP SOUN SOFI UBER PATH PLTR AMD TSLA AAPL MSFT AMZN GOOG META NFLX INTC COIN HOOD RIVN LCID "
             "NIO F GM T PFE BAC WFC DIS NKE SBUX PYPL SHOP ROKU").split()
    for i, symbol in enumerate(names):
        price = round(2.78 + i * 17.31, 2)
        INSTRUMENTS[symbol] = {"id": f"33333333-cccc-4ccc-8ccc-{i:012d}", "symbol": symbol, "simple_name": symbol, "name": f"{symbol} Inc.",
                               "tradeable": True, "tradability": "tradable", "state": "active", "type": "stock",
                               "fractional_tradability": "tradable"}
        PRICES[symbol] = price
        POSITIONS["5QT11111"][symbol] = {"quantity": round(6512.471093 / (i + 1), 6), "average_buy_price": round(price * (1.6 if i % 3 else 0.8), 2)}
    return {"ok": True, "positions": len(POSITIONS["5QT11111"])}


@app.post("/debug/tickers")
async def debug_tickers():
    """Five more stocks that nobody holds yet (for the webhook suite: many tickers at once)."""
    for i, symbol in enumerate(("TQQQ", "UPRO", "LABU", "TNA", "FAS")):
        INSTRUMENTS[symbol] = {"id": f"44444444-dddd-4ddd-8ddd-{i:012d}", "symbol": symbol, "simple_name": symbol, "name": f"{symbol} ETF",
                               "tradeable": True, "tradability": "tradable", "state": "active", "type": "etp",
                               "fractional_tradability": "tradable"}
        PRICES[symbol] = 50.0 + i
    return {"ok": True}


@app.post("/debug/fail_quotes")
async def debug_fail_quotes(n: int = 3):
    """The next n quote requests are answered "slow down" (a broker hiccup)."""
    COUNT["throttle"] = n
    return {"ok": True}


@app.post("/debug/hold_fills")
async def debug_hold_fills(on: int = 1):
    """While on, orders stay queued (a buy that takes a while to fill)."""
    COUNT["hold"] = on
    return {"ok": True}
