"""A stand-in for api.groww.in, so the whole order path can be tested without a real key."""
from __future__ import annotations

import hashlib
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

API_KEY = "test-api-key-123456"
API_SECRET = "test-api-secret-abcdef"
TOKEN = "mock-access-token"
# what a person pastes from the Groww "Access token" button
PASTED_TOKEN = "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.signature-not-checked"

app = FastAPI()
ORDERS: dict[str, dict[str, Any]] = {}
SEQ = {"n": 0}


def ok(payload):
    return {"status": "SUCCESS", "payload": payload}


def fail(code, message, status=400):
    return JSONResponse({"status": "FAILURE", "error": {"code": code, "message": message}}, status_code=status)


# a second Groww customer: another pasted token, another balance, no holdings
SECOND_TOKEN = "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.second-customer-signature"


def _second(request: Request) -> bool:
    return request.headers.get("authorization") == f"Bearer {SECOND_TOKEN}"


def _auth(request: Request, token=TOKEN) -> bool:
    given = request.headers.get("authorization")
    ok_token = given in (f"Bearer {token}", f"Bearer {PASTED_TOKEN}", f"Bearer {SECOND_TOKEN}")
    return ok_token and request.headers.get("x-api-version") == "1.0"


@app.post("/v1/token/api/access")
async def token(request: Request):
    given = request.headers.get("authorization") or ""
    if given == "Bearer an-access-token-pasted-as-a-key":
        # what Groww really does when someone pastes an access token into the API key box
        return fail("GA001", "Invalid api key", 400)
    if given == "Bearer plain-text-error-key":
        return Response("Bad Request", status_code=400, media_type="text/plain")
    if given != f"Bearer {API_KEY}":
        return fail("GA005", "not authorised", 401)
    body = await request.json()
    if body.get("key_type") == "approval":
        want = hashlib.sha256(f"{API_SECRET}{body.get('timestamp')}".encode()).hexdigest()
        if body.get("checksum") != want:
            return fail("GA005", "bad checksum", 401)
    elif body.get("key_type") == "totp":
        if not str(body.get("totp") or "").isdigit():
            return fail("GA005", "bad totp", 401)
    else:
        return fail("GA001", "unknown key_type")
    expiry = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 3600))
    return ok({"token": TOKEN, "tokenRefId": "ref1", "sessionName": "s", "expiry": expiry, "isActive": True})


@app.get("/v1/margins/detail/user")
async def margins(request: Request):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    if _second(request):
        return ok({"clear_cash": 50000.75, "net_margin_used": 0, "brokerage_and_charges": 0, "collateral_used": 0,
                   "collateral_available": 0, "adhoc_margin": 0,
                   "equity_margin_details": {"net_equity_margin_used": 0, "cnc_margin_used": 0, "mis_margin_used": 0,
                                             "cnc_balance_available": 50000.75, "mis_balance_available": 50000.75}})
    return ok({"clear_cash": 125000.5, "net_margin_used": 20000, "brokerage_and_charges": 35.4,
               "collateral_used": 0, "collateral_available": 0, "adhoc_margin": 0,
               "equity_margin_details": {"net_equity_margin_used": 20000, "cnc_margin_used": 20000,
                                         "mis_margin_used": 0, "cnc_balance_available": 118000.25,
                                         "mis_balance_available": 400000}})


@app.get("/v1/holdings/user")
async def holdings(request: Request):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    if _second(request):
        return ok({"holdings": []})
    return ok({"holdings": [
        {"isin": "INE002A01018", "trading_symbol": "RELIANCE", "quantity": 12, "average_price": 1290.5,
         "pledge_quantity": 0, "demat_locked_quantity": 0, "groww_locked_quantity": 0, "repledge_quantity": 0,
         "t1_quantity": 2, "demat_free_quantity": 10, "corporate_action_additional_quantity": 0,
         "active_demat_transfer_quantity": 0},
        {"isin": "INE467B01029", "trading_symbol": "TCS", "quantity": 5, "average_price": 3400.0,
         "t1_quantity": 0, "demat_free_quantity": 5},
    ]})


@app.get("/v1/positions/user")
async def positions(request: Request):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    return ok({"positions": [
        {"trading_symbol": "IDEA", "segment": "CASH", "credit_quantity": 100, "credit_price": 7,
         "debit_quantity": 0, "debit_price": 0, "exchange": "NSE", "symbol_isin": "INE669E01016",
         "quantity": 100, "product": "MIS", "net_price": 7, "realised_pnl": 0},
    ]})


@app.get("/v1/live-data/quote")
async def quote(request: Request, exchange: str = "NSE", segment: str = "CASH", trading_symbol: str = ""):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    if not LIVE["quote"]:
        return fail("403", "Access forbidden for this request.", 403)
    prices = {"RELIANCE": 1312.4, "TCS": 3380.0, "IDEA": 7.25, "SOXL": 0}
    if trading_symbol not in prices or not prices[trading_symbol]:
        return fail("GA004", f"{trading_symbol} not found", 404)
    last = prices[trading_symbol]
    return ok({"average_price": last, "bid_quantity": 50, "bid_price": round(last - 0.1, 2),
               "day_change": 12.4, "day_change_perc": 0.95,
               "upper_circuit_limit": last * 1.2, "lower_circuit_limit": last * 0.8,
               "ohlc": {"open": last - 5, "high": last + 6, "low": last - 9, "close": last - 12.4},
               "depth": {"buy": [{"price": round(last - 0.1, 2), "quantity": 50}],
                         "sell": [{"price": round(last + 0.1, 2), "quantity": 40}]},
               "last_trade_quantity": 10, "last_trade_time": int(time.time() * 1000),
               "last_price": last, "offer_price": round(last + 0.1, 2), "offer_quantity": 40,
               "total_buy_quantity": 1000, "total_sell_quantity": 900, "volume": 123456,
               "week_52_high": last * 1.4, "week_52_low": last * 0.7})


LIVE = {"quote": True, "ltp": True}


@app.get("/debug/live")
async def debug_live(quote: int = 1, ltp: int = 1):
    """Switch the price endpoints off (Groww answers 403 when live data is not allowed)."""
    LIVE.update(quote=bool(quote), ltp=bool(ltp))
    return LIVE


@app.get("/v1/live-data/ltp")
async def ltp(request: Request, segment: str = "CASH", exchange_symbols: str = ""):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    if not LIVE["ltp"]:
        return fail("403", "Access forbidden for this request.", 403)
    prices = {"RELIANCE": 1312.4, "TCS": 3380.0, "IDEA": 7.25}
    out = {}
    for item in exchange_symbols.split(","):
        sym = item.split("_", 1)[-1]
        if sym in prices:
            out[item] = prices[sym]
    if not out:
        return fail("GA004", "not found", 404)
    return ok(out)


@app.post("/v1/order/create")
async def create(request: Request):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    body = await request.json()
    for field in ("trading_symbol", "quantity", "validity", "exchange", "segment", "product", "order_type", "transaction_type"):
        if field not in body:
            return fail("GA001", f"{field} is required")
    if body["order_type"] == "LIMIT" and "price" not in body:
        return fail("GA001", "price is required for a LIMIT order")
    ref = str(body.get("order_reference_id") or "")
    if ref and (len(ref) < 8 or len(ref) > 20 or not ref.replace("-", "").isalnum() or ref.count("-") > 2):
        return fail("GA001", f"order_reference_id '{ref}' must be 8-20 alphanumeric characters")
    SEQ["n"] += 1
    oid = f"GMK{SEQ['n']:06d}"
    ORDERS[oid] = {**body, "customer": "second" if _second(request) else "first", "groww_order_id": oid, "order_status": "NEW", "filled_quantity": 0,
                   "remaining_quantity": body["quantity"], "average_fill_price": 0,
                   "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "exchange_time": None,
                   "trade_date": time.strftime("%Y-%m-%d"), "amo_status": "NA", "remark": "",
                   "order_reference_id": ref}
    return ok({"groww_order_id": oid, "order_status": "NEW", "order_reference_id": ref, "remark": ""})


@app.post("/v1/order/cancel")
async def cancel(request: Request):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    body = await request.json()
    oid = body.get("groww_order_id")
    if oid not in ORDERS:
        return fail("GA004", "order not found", 404)
    ORDERS[oid]["order_status"] = "CANCELLED"
    return ok({"groww_order_id": oid, "order_status": "CANCELLED"})


@app.get("/v1/order/detail/{oid}")
async def detail(oid: str, request: Request, segment: str = "CASH"):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    if oid not in ORDERS:
        return fail("GA004", "order not found", 404)
    row = ORDERS[oid]
    if row["order_status"] == "NEW":            # pretend it fills on the first read
        row.update(order_status="EXECUTED", filled_quantity=row["quantity"], remaining_quantity=0,
                   average_fill_price=row.get("price") or 1312.4, exchange_time=time.strftime("%Y-%m-%d %H:%M:%S"))
    return ok(row)


@app.get("/v1/order/list")
async def order_list(request: Request, segment: str = "CASH", page: int = 0, page_size: int = 50):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    return ok({"order_list": list(ORDERS.values())})


@app.post("/v1/margins/detail/orders")
async def order_margin(request: Request, segment: str = "CASH"):
    if not _auth(request):
        return fail("GA005", "not authorised", 401)
    body = await request.json()
    qty = sum(int(o.get("quantity", 0)) for o in body)
    return ok({"exposure_required": 0, "span_required": 0, "option_buy_premium": 0,
               "brokerage_and_charges": 21.5, "total_requirement": qty * 1312.4,
               "cash_cnc_margin_required": qty * 1312.4, "cash_mis_margin_required": 0,
               "physical_delivery_margin_requirement": 0})


@app.get("/debug/orders")
async def debug_orders():
    return list(ORDERS.values())
