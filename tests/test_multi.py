import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""Several logins of the same broker, side by side.

Robinhood: a second (and third) email + password login next to the first. Groww: a second Groww
account next to the first. Each login keeps its own file; the accounts of all of them are in
one list; every call goes to the login its account belongs to; one login can be removed without
touching the others. Groww has nothing to choose any more: no exchange, no product.
"""
import asyncio, os, shutil

PORT = 9344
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
from app.models import accounts  # noqa: E402
import bootstrap.application  # noqa: E402,F401

ok, bad = [], []
PASSWORD = "correct-horse-battery"
TOKEN_1 = "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.signature-not-checked"
TOKEN_2 = "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.second-customer-signature"


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:400]) if extra and not cond else ''}")


async def main():
    server = uvicorn.Server(uvicorn.Config("bootstrap.application:app", host="127.0.0.1", port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    me = httpx2.AsyncClient(base_url=BASE, timeout=60, headers={"Origin": BASE, "x-profitbridge": "1"})
    groww = httpx2.AsyncClient(base_url="http://127.0.0.1:9123", timeout=10)
    try:
        for _ in range(80):
            if server.started:
                break
            await asyncio.sleep(0.25)
        await me.post("/api/signup", json={"email": "many@example.com", "password": "password123", "name": "Many"})
        user = accounts.find_by_email("many@example.com")
        folder = accounts.user_dir(user.id)

        async def rh_accounts():
            r = (await me.get("/api/trade/accounts", params={"refresh": "true"})).json()
            return {a["account_number"]: a for a in r["accounts"]}, r

        async def signin(email, slot=""):
            r = (await me.post("/api/robinhood/signin", json={"username": email, "password": PASSWORD, "slot": slot})).json()
            for _ in range(100):
                if r.get("state") in ("done", "error", "code"):
                    break
                await asyncio.sleep(0.2)
                r = (await me.get("/api/robinhood/status")).json()["signin"]
            return r

        # ================================================================ Robinhood
        await me.post("/api/broker/country", json={"country": "US"})
        r = await signin("plain@example.com")
        check("the first Robinhood login connects", r.get("state") == "done", r)
        st = (await me.get("/api/robinhood/status")).json()
        check("one login: another one can be added", st["can_add_login"] is True and [n for n, c in st["connections"].items() if c["logged_in"]] == ["login"], st["connections"].keys())
        accs, _ = await rh_accounts()
        check("its accounts are listed", sorted(accs) == ["5QT11111", "8RA22222"], sorted(accs))

        r = await signin("second@example.com", "new")
        check("a second Robinhood login connects next to it", r.get("state") == "done", r)
        st = (await me.get("/api/robinhood/status")).json()
        live = [n for n, c in st["connections"].items() if c["logged_in"]]
        check("both logins are connected, each in its own file", live == ["login", "login2"]
              and (folder / "robinhood_login_auth.json").exists() and (folder / "robinhood_login2_auth.json").exists(), live)
        check("the emails are shown masked, never whole", st["connections"]["login2"]["username"].startswith("se") and "second@" not in str(st), st["connections"]["login2"]["username"])
        check("no password and no token is in the status", PASSWORD not in str(st) and "access_token" not in str(st))
        accs, raw = await rh_accounts()
        check("one account list with the accounts of both logins", sorted(accs) == ["5QT11111", "6QS33333", "8RA22222"], sorted(accs))
        check("each account says which login reaches it", accs["6QS33333"]["connection"] == "login2" and accs["5QT11111"]["connection"] == "login", {k: v["connection"] for k, v in accs.items()})
        check("all of them can take orders", all(a["tradable"] for a in accs.values()))
        check("there is still one trading account, the first login's", raw["trading_account"] == "5QT11111", raw["trading_account"])
        check("the labels tell the logins apart", accs["6QS33333"]["connection_label"] != accs["5QT11111"]["connection_label"], accs["6QS33333"]["connection_label"])

        r = (await me.get("/api/robinhood/data/portfolio", params={"account": "6QS33333"})).json()
        check("a call for the second login's account goes to the second login", "7000" in str(r), str(r)[:300])
        r = (await me.get("/api/robinhood/data/portfolio", params={"account": "5QT11111"})).json()
        check("a call for the first login's account goes to the first login", "25000" in str(r), str(r)[:300])

        r = await signin("plain@example.com", "new")
        st = (await me.get("/api/robinhood/status")).json()
        check("signing in again with a connected login renews it, it is not added twice",
              r.get("state") == "done" and [n for n, c in st["connections"].items() if c["logged_in"]] == ["login", "login2"], st["connections"].keys())

        await me.post("/api/admin/tickers", json={"symbol": "SOXL", "market": "US"})
        r = await me.post("/api/auto/SOXL", json={"action": "subscribe", "amount": 600, "account": "6QS33333"})
        check("a subscription can run in the second login's account", r.status_code == 200
              and accounts.get_subscription(user.id, "SOXL")["account"] == "6QS33333", r.text[:300])
        r = await me.post("/api/robinhood/logout", json={"confirm": "DISCONNECT", "which": "login2"})
        check("a login that a subscription uses cannot be disconnected", r.status_code == 400 and "SOXL" in r.text, r.text[:200])
        await me.post("/api/auto/SOXL", json={"action": "unsubscribe"})
        r = await me.post("/api/robinhood/logout", json={"confirm": "DISCONNECT", "which": "login"})
        accs, raw = await rh_accounts()
        check("the first login can be removed, the second keeps working alone", r.status_code == 200 and sorted(accs) == ["6QS33333"]
              and not (folder / "robinhood_login_auth.json").exists() and (folder / "robinhood_login2_auth.json").exists(), sorted(accs))
        check("the session still says Robinhood is connected", (await me.get("/api/session")).json()["broker_connected"] is True)
        r = (await me.get("/api/robinhood/data/portfolio", params={"account": "6QS33333"})).json()
        check("and its account still answers", "7000" in str(r), str(r)[:200])
        r = await signin("plain@example.com", "new")
        accs, _ = await rh_accounts()
        check("a login added again takes the free place", r.get("state") == "done" and sorted(accs) == ["5QT11111", "6QS33333", "8RA22222"], sorted(accs))
        r = await me.post("/api/robinhood/logout", json={"confirm": "DISCONNECT", "which": "login9"})
        check("an unknown connection is refused", r.status_code == 400, r.status_code)

        # ================================================================ Groww
        await me.post("/api/broker/country", json={"country": "IN"})
        r = await me.post("/api/groww/connect", json={"mode": "token", "access_token": TOKEN_1, "label": "Mine"})
        check("the first Groww account connects, with no exchange or product asked", r.status_code == 200, r.text[:200])
        st = r.json()
        check("it is listed with its name", [(a["account"], a["label"]) for a in st["accounts"]] == [("GROWW", "Mine")] and st["can_add"] is True, st["accounts"])
        check("the status has no exchange or product", "exchange" not in st and "product" not in st and "exchanges" not in st)

        r = await me.post("/api/groww/connect", json={"mode": "token", "access_token": TOKEN_2, "label": "Dad", "slot": "new"})
        st = r.json()
        check("a second Groww account connects next to it", r.status_code == 200
              and [(a["account"], a["label"], a["trading"]) for a in st["accounts"]] == [("GROWW", "Mine", True), ("GROWW2", "Dad", False)], r.text[:300])
        check("each Groww account has its own file", (folder / "groww_auth.json").exists() and (folder / "groww2_auth.json").exists())
        check("no key, secret or whole token is in the status", TOKEN_1 not in r.text and TOKEN_2 not in r.text)
        accs, raw = await rh_accounts()
        check("both Groww accounts are in the account list and can trade", sorted(accs) == ["GROWW", "GROWW2"] and all(a["tradable"] for a in accs.values())
              and raw["trading_account"] == "GROWW", (sorted(accs), raw.get("trading_account")))
        check("the list shows their names", accs["GROWW"]["nickname"] == "Mine" and accs["GROWW2"]["nickname"] == "Dad", accs)

        pf = (await me.get("/api/portfolio", params={"refresh": "true"})).json()["live"]
        check("the dashboard shows the trading account", pf["account"] == "GROWW" and abs(pf["cash"] - 125000.5) < 0.01, {k: pf.get(k) for k in ("account", "cash")})
        r = (await me.get("/api/robinhood/data/portfolio", params={"account": "GROWW2"})).json()
        check("a call for the second Groww account goes to the second login", "50000.75" in str(r), str(r)[:300])

        r = await me.post("/api/groww/account", json={"which": "groww2", "trading": True})
        st = r.json()
        check("the second account can become the trading account", r.status_code == 200 and st["trading_account"] == "GROWW2", r.text[:200])
        pf = (await me.get("/api/portfolio", params={"refresh": "true"})).json()["live"]
        check("the dashboard now shows the second account", pf["account"] == "GROWW2" and abs(pf["cash"] - 50000.75) < 0.01, {k: pf.get(k) for k in ("account", "cash")})

        before = len((await groww.get("/debug/orders")).json())
        r = await me.post("/api/test-order", json={"payload": {"ticker": "TCS", "action": "buy", "quantity": 1}, "live": True, "confirm": "PLACE", "manual": True})
        sent = (await groww.get("/debug/orders")).json()
        check("an order placed by hand goes to the trading account's login", r.status_code == 200 and len(sent) == before + 1 and sent[-1]["customer"] == "second",
              (r.text[:200], sent[-1] if sent else None))
        check("the order was sent as delivery on NSE without anything chosen", sent and (sent[-1]["product"], sent[-1]["exchange"]) == ("CNC", "NSE"), sent[-1] if sent else None)
        orders = (await me.get("/api/orders")).json()["items"]
        check("the order is stored with its account", orders and orders[0]["account"] == "GROWW2", orders[:1])

        await me.post("/api/admin/tickers", json={"symbol": "RELIANCE", "market": "IN"})
        r = await me.post("/api/auto/RELIANCE", json={"action": "subscribe", "amount": 20000})
        check("a subscription without a choice uses the trading account", r.status_code == 200, r.text[:200])
        r = await me.post("/api/groww/account", json={"which": "groww", "trading": True})
        check("the trading account can be changed back", r.status_code == 200 and r.json()["trading_account"] == "GROWW", r.text[:200])
        check("the subscription stays in the account it was trading in", (accounts.get_subscription(user.id, "RELIANCE") or {}).get("account") == "GROWW2",
              accounts.get_subscription(user.id, "RELIANCE"))
        r = await me.post("/api/groww/disconnect", json={"confirm": "DISCONNECT", "which": "groww2"})
        check("an account a subscription uses cannot be disconnected", r.status_code == 400 and "RELIANCE" in r.text, r.text[:200])
        r = await me.post("/api/groww/account", json={"which": "groww", "label": "My own"})
        check("an account can be renamed", r.status_code == 200 and r.json()["accounts"][0]["label"] == "My own", r.text[:200])
        r = await me.post("/api/groww/disconnect", json={"confirm": "DISCONNECT", "which": "groww"})
        st = r.json()
        check("the first account can be removed, the second stays and trades", r.status_code == 200 and [a["account"] for a in st["accounts"]] == ["GROWW2"]
              and st["trading_account"] == "GROWW2" and not (folder / "groww_auth.json").exists() and (folder / "groww2_auth.json").exists(), r.text[:200])
        s = (await me.get("/api/session")).json()
        check("Groww is still connected", s["broker_connected"] is True and s["groww_connected"] is True, s)
        pf = (await me.get("/api/portfolio", params={"refresh": "true"})).json()["live"]
        check("and the dashboard still shows it", pf["account"] == "GROWW2" and abs(pf["cash"] - 50000.75) < 0.01, {k: pf.get(k) for k in ("account", "cash")})
        check("the subscription is still there", (accounts.get_subscription(user.id, "RELIANCE") or {}).get("account") == "GROWW2")
        r = await me.post("/api/groww/connect", json={"mode": "token", "access_token": TOKEN_1, "label": "Back again", "slot": "new"})
        check("a new account takes the free place", r.status_code == 200 and [a["account"] for a in r.json()["accounts"]] == ["GROWW", "GROWW2"], r.text[:200])
        r = await me.post("/api/groww/connect", json={"mode": "token", "access_token": "x" * 40, "slot": "new"})
        st = (await me.get("/api/groww/status")).json()
        check("a wrong token adds nothing", r.status_code == 400 and [a["account"] for a in st["accounts"]] == ["GROWW", "GROWW2"]
              and not (folder / "groww3_auth.json").exists(), r.text[:200])
        r = await me.post("/api/groww/disconnect", json={"confirm": "DISCONNECT", "which": "groww9"})
        check("an unknown Groww account is refused", r.status_code == 400, r.status_code)

        # both brokers are untouched by each other
        await me.post("/api/broker/country", json={"country": "US"})
        accs, _ = await rh_accounts()
        check("back in the US the Robinhood logins are all still there", sorted(accs) == ["5QT11111", "6QS33333", "8RA22222"], sorted(accs))
    finally:
        await me.aclose()
        await groww.aclose()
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
