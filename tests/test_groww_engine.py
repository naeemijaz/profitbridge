import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""End-to-end check of the Groww path against the mock server."""
import asyncio, json, os, shutil, sys, time
from pathlib import Path

os.environ["GROWW_API_BASE"] = "http://127.0.0.1:9123"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

from app.models import accounts, database as db            # noqa: E402
from app import brokers                                    # noqa: E402
from app.brokers import groww as groww_client              # noqa: E402
from app.brokers import robinhood as rh_client             # noqa: E402
from app.services import engine as app, orders, signals    # noqa: E402
from app.http import kernel as dashboard                    # noqa: E402
import bootstrap.application                                # noqa: E402,F401  (wires the layers together)
import config                                              # noqa: E402

API_KEY, API_SECRET = "test-api-key-123456", "test-api-secret-abcdef"
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)) if extra else ''}")


async def main():
    user = accounts.create_user("india@example.com", "password123", "Asha")
    accounts.current.set(user)
    check("account created", user.id == 1)
    check("default country is US", brokers.country() == "US")

    accounts.save_settings({"COUNTRY": "IN"})
    check("country switched to India", brokers.country() == "IN" and brokers.broker() == "groww")
    check("currency is INR", brokers.symbol() == "₹" and brokers.currency() == "INR")
    check("min invest per market", accounts.min_invest() == 5000.0)
    check("broker file points at groww", accounts.broker_file().name == "groww_auth.json")

    # ---------------------------------------------------------------- connect
    info = await groww_client.connect(mode="approval", api_key=API_KEY, api_secret=API_SECRET,
                                      exchange="NSE", product="CNC")
    check("connect with key+secret", info["mode"] == "approval")
    store = groww_client.AuthStore()
    check("access token stored", bool(store.read().get("token")))
    check("secret never shown back", "api_secret" not in info and store.public()["api_key_masked"].endswith("3456"))

    try:
        await groww_client.connect(mode="approval", api_key=API_KEY, api_secret="wrong-secret")
        check("wrong secret refused", False)
    except Exception as exc:
        check("wrong secret refused", isinstance(exc, rh_client.LoginRequired), type(exc).__name__)
    check("old login kept after a failed reconnect", groww_client.AuthStore().read().get("api_secret") == API_SECRET)

    # ---------------------------------------------------------------- the session speaks Robinhood tool names
    bridge = app.get_bridge(user)
    check("bridge picked groww", bridge.broker == "groww")
    check("bridge session is a Groww session", isinstance(bridge.rh, groww_client.GrowwSession))

    session = bridge.rh
    accs = rh_client.result_to_dict(await session.call_tool("get_accounts", {}))
    check("get_accounts", not accs["is_error"] and accs["content"][0][0]["account_number"] == "GROWW")
    check("resolve_account_number", await app.resolve_account_number(session) == "GROWW")

    folio = rh_client.result_to_dict(await session.call_tool("get_portfolio", {"account_number": "GROWW"}))
    numbers = dashboard._norm_portfolio(folio)
    check("portfolio cash + buying power", numbers.get("cash") == 125000.5 and numbers.get("buying_power") == 118000.25, numbers)

    pos = rh_client.result_to_dict(await session.call_tool("get_equity_positions", {"account_number": "GROWW", "nonzero": True}))
    rows = {p["symbol"]: p for p in dashboard._norm_positions(pos)}
    check("holdings mapped", set(rows) == {"RELIANCE", "TCS", "IDEA"}, sorted(rows))
    check("RELIANCE quantity and cost", rows["RELIANCE"]["quantity"] == 12 and rows["RELIANCE"]["average_price"] == 1290.5)
    check("free-to-sell uses demat free + T1", rows["RELIANCE"]["available"] == 12, rows["RELIANCE"]["available"])

    quotes = rh_client.result_to_dict(await session.call_tool("get_equity_quotes", {"symbols": ["RELIANCE", "TCS"]}))
    q = signals._quote_from(quotes, "RELIANCE", app._walk_dicts)
    check("quote last / bid / ask", q.get("last") == 1312.4 and q.get("bid") == 1312.3 and q.get("ask") == 1312.5, q)
    byname = dashboard._quotes_by_symbol(quotes, {"RELIANCE", "TCS"})
    check("previous close from OHLC", byname["RELIANCE"]["previous_close"] == 1300.0, byname["RELIANCE"])

    missing = rh_client.result_to_dict(await session.call_tool("get_equity_quotes", {"symbols": ["NOSUCH"]}))
    check("unknown symbol -> empty, not a crash", not missing["is_error"] and missing["content"][0] == [])

    found = rh_client.result_to_dict(await session.call_tool("search", {"query": "RELIANCE", "limit": 10}))
    check("search finds a real symbol", found["content"][0] and found["content"][0][0]["symbol"] == "RELIANCE")

    # ---------------------------------------------------------------- options are refused clearly
    opt = rh_client.result_to_dict(await session.call_tool("get_option_positions", {"account_number": "GROWW"}))
    check("option tools say not supported", opt["is_error"] and "not supported" in opt["content"][0])

    # ---------------------------------------------------------------- dry run through the real engine
    templates = orders.load_templates()
    sig = orders.parse_signal({"symbol": "RELIANCE", "side": "buy", "qty": 3, "order_type": "market"},
                              available_assets=set(templates), enforce_limits=False)
    entry = await app.execute_signal(sig, bridge.tokens, dry_run=True)
    check("dry run passes the schema check", entry["status"] == "dry_run", entry.get("error") or entry.get("problems"))
    check("dry run built place_equity_order", entry["tool"] == "place_equity_order", entry.get("tool"))

    # fractional quantity must be refused in India
    try:
        orders.parse_signal({"symbol": "RELIANCE", "side": "buy", "qty": 1.5}, available_assets=set(templates), enforce_limits=False)
        check("fractional quantity refused", False)
    except orders.SignalError as exc:
        check("fractional quantity refused", "whole shares" in str(exc), str(exc))

    # options refused at parse time
    try:
        orders.parse_signal({"asset": "option", "symbol": "NIFTY", "side": "buy", "qty": 1, "expiration": "2027-01-28",
                             "strike": 100, "option_type": "call"}, available_assets=set(templates), enforce_limits=False)
        check("option alert refused on Groww", False)
    except orders.SignalError as exc:
        check("option alert refused on Groww", "option orders are not supported" in str(exc), str(exc))

    # ---------------------------------------------------------------- a real order
    sig2 = orders.parse_signal({"symbol": "RELIANCE", "side": "buy", "qty": 3, "order_type": "market", "id": "t-1"},
                               available_assets=set(templates), enforce_limits=False)
    live = await app.execute_signal(sig2, bridge.tokens, dry_run=False)
    check("live order placed", live.get("placed") is True, live.get("error"))
    check("order id came back", (live.get("rh") or {}).get("order_id", "").startswith("GMK"), live.get("rh"))
    app.journal(live, source="cli", live=True)

    import httpx2
    async def mock_orders():
        async with httpx2.AsyncClient(timeout=10) as c:
            return (await c.get("http://127.0.0.1:9123/debug/orders")).json()
    body = (await mock_orders())[-1]
    check("Groww body: symbol / qty / side", body["trading_symbol"] == "RELIANCE" and body["quantity"] == 3 and body["transaction_type"] == "BUY", body)
    check("Groww body: CNC / NSE / CASH / DAY", (body["product"], body["exchange"], body["segment"], body["validity"]) == ("CNC", "NSE", "CASH", "DAY"), body)
    check("Groww body: MARKET order has no price", body["order_type"] == "MARKET" and "price" not in body, body)
    ref = body["order_reference_id"]
    check("reference id fits Groww's rule", 8 <= len(ref) <= 20 and ref.isalnum(), ref)

    # limit order
    sig3 = orders.parse_signal({"symbol": "TCS", "side": "sell", "qty": 2, "order_type": "limit", "limit_price": 3390.25, "id": "t-2"},
                               available_assets=set(templates), enforce_limits=False)
    live3 = await app.execute_signal(sig3, bridge.tokens, dry_run=False)
    check("limit order placed", live3.get("placed") is True, live3.get("error"))
    app.journal(live3, source="cli", live=True)
    body3 = (await mock_orders())[-1]
    check("limit order carries the price", body3["order_type"] == "LIMIT" and body3["price"] == 3390.25, body3)

    # ---------------------------------------------------------------- order tracking reads the fill back
    rows = db.orders_to_track()
    check("orders are queued for tracking", len(rows) == 2, len(rows))
    for row in rows:
        await bridge._check_order(row)
    after = {r["id"]: r for r in db.list_orders(size=50)["items"]}
    filled = [r for r in after.values() if r["status"] == "filled"]
    check("tracking marked the orders filled", len(filled) == 2, [(r["status"], r["filled_qty"], r["avg_price"]) for r in after.values()])
    check("fill quantity and price stored", all(r["filled_qty"] and r["avg_price"] for r in filled))

    # ---------------------------------------------------------------- cancel + review
    cancelled = rh_client.result_to_dict(await session.call_tool("cancel_equity_order", {"account_number": "GROWW", "order_id": (await mock_orders())[0]["groww_order_id"]}))
    check("cancel works", not cancelled["is_error"], cancelled["content"])

    review = rh_client.result_to_dict(await session.call_tool("review_equity_order", {"symbol": "RELIANCE", "side": "buy", "type": "market", "quantity": 2}))
    check("review returns the margin", not review["is_error"] and review["content"][0]["review"]["total_requirement"] > 0, review["content"])

    # ---------------------------------------------------------------- bad input is refused before it is sent
    bad_qty = rh_client.result_to_dict(await session.call_tool("place_equity_order", {"symbol": "RELIANCE", "side": "buy", "type": "market", "quantity": 1.5}))
    check("fractional quantity refused by the session too", bad_qty["is_error"] and "whole shares" in bad_qty["content"][0])
    bad_limit = rh_client.result_to_dict(await session.call_tool("place_equity_order", {"symbol": "RELIANCE", "side": "buy", "type": "limit", "quantity": 1}))
    check("limit order with no price refused", bad_limit["is_error"] and "limit price" in bad_limit["content"][0])

    # ---------------------------------------------------------------- tickers belong to a market
    accounts.add_ticker("SOXL", "Direxion Semis", "US")
    accounts.add_ticker("RELIANCE", "Reliance Industries", "IN")
    check("tickers keep their market", [t["market"] for t in accounts.list_tickers()] == ["RELIANCE", "SOXL"].__class__(["IN", "US"]),
          [(t["symbol"], t["market"]) for t in accounts.list_tickers()])
    check("list by market", [t["symbol"] for t in accounts.list_tickers(market="IN")] == ["RELIANCE"])
    try:
        accounts.subscribe(user.id, "SOXL", 10000)
        check("cannot follow a US ticker from India", False)
    except accounts.AccountError as exc:
        check("cannot follow a US ticker from India", "US ticker" in str(exc), str(exc))
    sub = accounts.subscribe(user.id, "RELIANCE", 10000)
    check("subscribe in rupees", sub["capital_start"] == 10000.0)
    try:
        accounts.subscribe(user.id, "RELIANCE", 100)
        check("minimum subscription in rupees", False)
    except accounts.AccountError as exc:
        check("minimum subscription in rupees", "₹5,000" in str(exc), str(exc))

    # a US ticker reaches nobody in India
    subs = accounts.subscribers("SOXL", market="US")
    check("US signal skips Indian accounts", subs == [], subs)
    check("IN signal reaches the Indian account", len(accounts.subscribers("RELIANCE", market="IN")) == 1)

    # ---------------------------------------------------------------- market hours
    import datetime as dt
    noon_ist = dt.datetime(2026, 12, 1, 6, 0, tzinfo=dt.timezone.utc)      # 11:30 IST, a Tuesday
    night_ist = dt.datetime(2026, 12, 1, 20, 0, tzinfo=dt.timezone.utc)    # 01:30 IST next day
    sunday = dt.datetime(2026, 11, 29, 6, 0, tzinfo=dt.timezone.utc)
    check("India open at 11:30 IST", signals.india_session(noon_ist) == "regular_hours")
    check("India closed at night", signals.india_session(night_ist) == "closed")
    check("India closed on Sunday", signals.india_session(sunday) == "closed")
    accounts.meta_set("nse_holidays", "2026-12-01")
    check("holiday list closes the market", signals.india_session(noon_ist) == "closed")
    accounts.meta_set("nse_holidays", "")

    # ---------------------------------------------------------------- the US side still works untouched
    accounts.save_settings({"COUNTRY": "US"})
    check("switching back to the US", brokers.broker() == "robinhood" and brokers.symbol() == "$")
    check("US minimum is $500", accounts.min_invest() == 500.0)
    check("US allows fractional shares", brokers.info()["fractional"] is True)
    us_bridge = await app.rebuild_bridge(user)
    check("bridge rebuilt for Robinhood", us_bridge.broker == "robinhood" and isinstance(us_bridge.rh.agentic, rh_client.SharedSession))
    check("Robinhood login file is separate", accounts.broker_file().name == "robinhood_auth.json")
    check("Groww key survived the switch", groww_client.AuthStore(accounts.groww_file()).read().get("api_key") == API_KEY)

    await app.drop_bridge(user.id)
    print(f"\n{len(ok)} passed, {len(bad)} failed")
    if bad:
        print("FAILED:", bad)
    return 1 if bad else 0


sys.exit(asyncio.run(main()))
