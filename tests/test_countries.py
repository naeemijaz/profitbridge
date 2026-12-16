import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""One person, two countries: United States (Robinhood) and India (Groww).

Both brokers stay connected. Switching the country must switch everything the person sees:
orders, counts, subscriptions and the currency. Nothing of one country may leak into the other,
and switching back must bring everything back without connecting again.
"""
import asyncio, os, shutil, sqlite3

PORT = 9343
BASE = f"http://127.0.0.1:{PORT}"
os.environ["PORT"] = str(PORT)
os.environ["OPEN_DASHBOARD"] = "false"
os.environ["GROWW_API_BASE"] = "http://127.0.0.1:9123"
os.environ["ROBINHOOD_API_BASE"] = "http://127.0.0.1:9124"
os.environ["ROBINHOOD_MCP_URL"] = "http://127.0.0.1:9/mcp"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402
import uvicorn  # noqa: E402
from app.models import accounts, database as db  # noqa: E402
import bootstrap.application  # noqa: E402,F401

ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:300]) if extra and not cond else ''}")


async def main():
    server = uvicorn.Server(uvicorn.Config("bootstrap.application:app", host="127.0.0.1", port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    me = httpx2.AsyncClient(base_url=BASE, timeout=60, headers={"Origin": BASE, "x-profitbridge": "1"})
    try:
        for _ in range(80):
            if server.started:
                break
            await asyncio.sleep(0.25)
        await me.post("/api/signup", json={"email": "two@example.com", "password": "password123", "name": "Two"})

        async def country(code):
            r = await me.post("/api/broker/country", json={"country": code})
            return r.json()

        # India first: connect Groww, one test order
        r = await country("IN")
        check("India selects Groww and rupees", r.get("broker") == "groww" and r.get("currency") == "INR", r)
        r = await me.post("/api/groww/connect", json={"mode": "approval", "api_key": "test-api-key-123456", "api_secret": "test-api-secret-abcdef",
                                                      "exchange": "NSE", "product": "CNC"})
        check("Groww connects", r.status_code == 200 and r.json().get("logged_in") is True, r.text[:200])
        await me.post("/api/admin/tickers", json={"symbol": "RELIANCE", "market": "IN"})
        await me.post("/api/admin/tickers", json={"symbol": "SOXL", "market": "US"})
        r = await me.post("/api/test-order", json={"payload": {"ticker": "RELIANCE", "action": "buy", "quantity": 1}})
        check("a test order in India", r.status_code == 200, r.text[:200])

        # United States: connect Robinhood, one test order, one subscription
        r = await country("US")
        check("United States selects Robinhood and dollars", r.get("broker") == "robinhood" and r.get("currency") == "USD", r)
        s = (await me.get("/api/session")).json()
        check("Robinhood is not connected yet, and the session says so", s["broker_connected"] is False and s["groww_connected"] is True, s)
        r = await me.post("/api/robinhood/signin", json={"username": "plain@example.com", "password": "correct-horse-battery"})
        check("Robinhood connects", r.json().get("state") == "done", r.text[:200])
        r = await me.post("/api/test-order", json={"payload": {"ticker": "SOXL", "action": "buy", "quantity": 1}})
        check("a test order in the United States", r.status_code == 200, r.text[:200])
        r = await me.post("/api/auto/SOXL", json={"action": "subscribe", "amount": 600})
        check("a US subscription", r.status_code == 200, r.text[:200])

        async def picture():
            orders = (await me.get("/api/orders")).json()["items"]
            over = (await me.get("/api/overview")).json()
            auto = (await me.get("/api/auto")).json()
            return {"symbols": sorted({o["symbol"] for o in orders}), "n": len(orders), "following": over["auto"]["following"],
                    "totals": over.get("totals", {}).get("orders"), "currency": over.get("currency"), "broker": over.get("broker"),
                    "offered": sorted(t["symbol"] for t in auto.get("tickers", auto.get("rows", [])))}

        us = await picture()
        check("US: only the US order is listed", us["symbols"] == ["SOXL"] and us["n"] == 1, us)
        check("US: the subscription counts", us["following"] == 1, us)
        check("US: dollars, Robinhood", us["currency"] == "USD" and us["broker"] == "robinhood", us)

        await country("IN")
        india = await picture()
        check("India: only the Indian order is listed", india["symbols"] == ["RELIANCE"] and india["n"] == 1, india)
        check("India: the US subscription is not counted", india["following"] == 0, india)
        check("India: rupees, Groww", india["currency"] == "INR" and india["broker"] == "groww", india)
        check("India: only Indian tickers are offered", "SOXL" not in india["offered"], india)
        s = (await me.get("/api/session")).json()
        check("India: Groww is still connected, no new login needed", s["broker_connected"] is True and s["robinhood_connected"] is True, s)
        r = await me.get("/api/orders/export.csv")
        check("India: the export has no US order", r.status_code == 200 and "SOXL" not in r.text and "RELIANCE" in r.text, r.text[:200])
        r = await me.post("/api/auto/SOXL", json={"action": "subscribe", "amount": 600})
        check("India: a US ticker cannot be subscribed", r.status_code in (400, 404, 409), r.status_code)

        await country("US")
        again = await picture()
        check("back in the US everything is there again", again == us, (again, us))
        s = (await me.get("/api/session")).json()
        check("back in the US Robinhood is still connected", s["broker_connected"] is True, s)
        sub = accounts.get_subscription(accounts.find_by_email("two@example.com").id, "SOXL")
        check("the US subscription was never touched", sub is not None and sub["capital"] == 600, sub)
        r = await me.post("/api/broker/country", json={"country": "Mars"})
        check("an unknown country is refused or falls back safely", r.status_code in (200, 400) and (await me.get("/api/session")).json()["country"] in ("US", "IN"), r.text[:120])

        # ---- India: the account value when Groww gives no prices, or only some
        await country("IN")
        mock = httpx2.AsyncClient(base_url="http://127.0.0.1:9123", timeout=10)

        async def folio():
            return (await me.get("/api/portfolio", params={"refresh": "true"})).json()

        full = await folio()
        live = full["live"]
        check("India: the account value is cash plus holdings", live["value"] is not None and abs(live["value"] - (live["cash"] + live["invested"])) < 0.01
              and not live.get("note") and full["connected"] is True and not full["problem"], {k: live.get(k) for k in ("value", "cash", "invested", "note")})
        await mock.get("/debug/live", params={"quote": 0, "ltp": 1})
        part = await folio()
        check("India: full quotes refused, last prices still give the same value", part["connected"] is True and not part["problem"]
              and not part["live"].get("note") and abs(part["live"]["value"] - live["value"]) < 0.01, {k: part["live"].get(k) for k in ("value", "note")} | {"problem": part["problem"]})
        await mock.get("/debug/live", params={"quote": 0, "ltp": 0})
        none = await folio()
        nl = none["live"]
        cost = round(sum(h["cost"] or 0 for h in nl["holdings"]), 2)
        check("India: no prices at all, the account still has a value (holdings at what was paid)",
              none["connected"] is True and not none["problem"] and nl["value"] is not None and abs(nl["value"] - (nl["cash"] + cost)) < 0.01 and cost > 0,
              {k: nl.get(k) for k in ("value", "cash", "invested", "note")} | {"problem": none["problem"], "connected": none["connected"]})
        check("India: and the dashboard is told why", "gave no live price" in (nl.get("note") or ""), nl.get("note"))
        s = (await me.get("/api/session")).json()
        check("India: refused prices do not disconnect Groww", s["broker_connected"] is True, s)
        await mock.get("/debug/live", params={"quote": 1, "ltp": 1})
        back = await folio()
        check("India: prices back, the note is gone", not back["live"].get("note") and abs(back["live"]["value"] - live["value"]) < 0.01, back["live"].get("note"))
        await mock.aclose()
        await country("US")

        # orders stored before each order knew its broker get the right one on the next start
        user = accounts.find_by_email("two@example.com")
        path = db.db_file(user.id)
        conn = sqlite3.connect(path)
        conn.execute("UPDATE orders SET broker = NULL")
        conn.execute("UPDATE orders SET account = 'GROWW' WHERE symbol = 'RELIANCE'")
        conn.commit()
        db._migrate(conn)
        conn.commit()
        got = dict(conn.execute("SELECT symbol, broker FROM orders").fetchall())
        conn.close()
        check("old orders are sorted to their broker", got == {"RELIANCE": "groww", "SOXL": "robinhood"}, got)
    finally:
        await me.aclose()
        server.should_exit = True
        try:
            await asyncio.wait_for(serving, 40)
        except Exception:
            pass


asyncio.run(main())
print(f"\n{len(ok)} passed, {len(bad)} failed")
if bad:
    print("FAILED:", *bad, sep="\n  ")
sys.exit(1 if bad else 0)
