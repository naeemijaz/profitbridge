import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""The webhook, end to end: what TradingView sends, and that no signal is ever lost.

The whole app runs inside this test (so the market clock can be set), with two people
connected to the stand-in Robinhood, each following tickers in an account of their own.
Every case sends real HTTP to /webhook, the way TradingView does.

Covered: every refusal, alert spellings, the answer time, a signal for several people, the same
alert twice, a SELL seconds after its BUY, many tickers in the same instant, a broker hiccup,
a ticker that is turned off, a closed market, a fixed alert id, a restart in the middle of a
signal (young: finished, old: marked missed, half done: only the rest), a crash inside a signal,
and at the end a full audit: nothing left unfinished, one recorded outcome per follower.
"""
import asyncio, json, os, shutil, subprocess, time

MOCK = "http://127.0.0.1:9124"
PORT = 9341
BASE = f"http://127.0.0.1:{PORT}"
os.environ["ROBINHOOD_API_BASE"] = MOCK
os.environ["ROBINHOOD_MCP_URL"] = "http://127.0.0.1:9/mcp"      # never the real Agentic server
os.environ["PORT"] = str(PORT)
os.environ["OPEN_DASHBOARD"] = "false"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402

PASSWORD = "correct-horse-battery"
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:300]) if extra and not cond else ''}")


def mock_state():
    return httpx2.get(f"{MOCK}/debug/state", timeout=10).json()


def mock_do(what):
    httpx2.post(f"{MOCK}/debug/{what}", timeout=10)


def start_mock():
    try:
        if httpx2.get(f"{MOCK}/debug/state", timeout=2).status_code == 200:
            return None
    except Exception:
        pass
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "mock_robinhood:app", "--host", "127.0.0.1", "--port", "9124",
                             "--log-level", "warning"], cwd=ROOT / "tests")
    for _ in range(60):
        try:
            if httpx2.get(f"{MOCK}/debug/state", timeout=2).status_code == 200:
                return proc
        except Exception:
            pass
        time.sleep(0.5)
    raise SystemExit("the stand-in Robinhood server did not start")


mock_proc = start_mock()

import uvicorn                                              # noqa: E402
from app.models import accounts                             # noqa: E402
from app.services import signals                            # noqa: E402
from app.http.controllers import webhook                    # noqa: E402
import bootstrap.application                                # noqa: E402,F401

clock = {"session": "regular_hours"}
signals.market_session_for = lambda market, now=None: clock["session"]      # the test sets the market clock
signals.SETTLE_SECONDS = 20
signals.READ_PAUSE_SECONDS = 0.5


async def until(cond, seconds=30.0, every=0.25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = cond()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        await asyncio.sleep(every)
    return None


async def main():
    server = uvicorn.Server(uvicorn.Config("bootstrap.application:app", host="127.0.0.1", port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    headers = {"Origin": BASE, "x-profitbridge": "1"}
    admin = httpx2.AsyncClient(base_url=BASE, timeout=60, headers=headers)
    member = httpx2.AsyncClient(base_url=BASE, timeout=60, headers=headers)
    tv = httpx2.AsyncClient(base_url=BASE, timeout=30)          # TradingView: no cookie, no dashboard header
    try:
        await until(lambda: server.started, 20)

        # ------------------------------------------------------------------ two people, two accounts
        await admin.post("/api/signup", json={"email": "boss@example.com", "password": "password123", "name": "Boss"})
        await admin.post("/api/broker/country", json={"country": "US"})
        r = await admin.post("/api/robinhood/signin", json={"username": "plain@example.com", "password": PASSWORD})
        check("the administrator connects Robinhood", r.json().get("state") == "done", r.text[:200])
        await member.post("/api/signup", json={"email": "mem@example.com", "password": "password123", "name": "Mem"})
        await member.post("/api/broker/country", json={"country": "US"})
        r = await member.post("/api/robinhood/signin", json={"username": "mfa@example.com", "password": PASSWORD, "mfa_code": "123456"})
        check("a second person connects Robinhood", r.json().get("state") == "done", r.text[:200])
        mock_do("tickers")
        tickers = ["SOXL", "SPY", "TQQQ", "UPRO", "LABU", "TNA", "FAS"]
        added = [(await admin.post("/api/admin/tickers", json={"symbol": t, "market": "US"})).status_code for t in tickers]
        check("seven tickers are on the list", added == [200] * 7, added)
        secret = (await admin.get("/api/admin/signal-secret")).json()["secret"]
        for symbol in ("SOXL", "TQQQ", "UPRO", "LABU", "TNA", "FAS"):
            r = await admin.post(f"/api/auto/{symbol}", json={"action": "subscribe", "amount": 1000, "account": "5QT11111"})
            if r.status_code != 200:
                check(f"the administrator follows {symbol}", False, r.text[:200])
        r = await member.post("/api/auto/SOXL", json={"action": "subscribe", "amount": 500, "account": "8RA22222"})
        check("both people follow SOXL, each in an own account", r.status_code == 200, r.text[:200])
        boss, mem = accounts.find_by_email("boss@example.com"), accounts.find_by_email("mem@example.com")

        def sub(user, symbol):
            return accounts.get_subscription(user.id, symbol)

        async def signal(body, ip="52.89.214.238", **kwargs):
            """One alert the way TradingView sends it: JSON text in the body, from its own address."""
            return await tv.post("/webhook", content=json.dumps(body), headers={"content-type": "text/plain; charset=utf-8", "x-real-ip": ip}, **kwargs)

        async def finished(signal_id, seconds=40):
            return await until(lambda: (accounts.get_signal(signal_id) or {}).get("status") not in (None, "received") and accounts.get_signal(signal_id), seconds)

        # ------------------------------------------------------------------ what must be refused
        r = await signal({"ticker": "SOXL", "side": "buy"})
        check("no secret: refused", r.status_code == 401)
        r = await signal({"secret": "wrong", "ticker": "SOXL", "side": "buy"})
        check("a wrong secret: refused", r.status_code == 401)
        r = await tv.post("/webhook", content="SOXL buy now", headers={"x-real-ip": "52.89.214.238"})
        check("an alert that is not JSON: refused with a clear answer", r.status_code == 400 and "JSON" in r.json()["detail"])
        r = await tv.post("/webhook", content="[1,2]", headers={"x-real-ip": "52.89.214.238"})
        check("JSON that is not an object: refused", r.status_code == 400)
        before = accounts.list_signals()["total"]
        r = await signal({"secret": secret, "ticker": "SOXL"})
        check("no side: refused and recorded", r.status_code == 400 and accounts.list_signals()["total"] == before + 1
              and accounts.list_signals()["items"][0]["status"] == "rejected")
        r = await signal({"secret": secret, "ticker": "ZZZZ", "side": "buy"})
        check("a ticker that is not on the list: refused and recorded", r.status_code == 400 and "not in the ticker list" in r.json()["detail"]
              and accounts.list_signals()["items"][0]["symbol"] == "ZZZZ")
        check("nothing was traded for any of those", len(mock_state()["orders"]) == 0)
        codes = [(await signal({"secret": f"guess-{i}", "ticker": "SOXL", "side": "buy"}, ip="9.9.9.9")).status_code for i in range(10)]
        check("guessing the secret is slowed down", codes[:8] == [401] * 8 and 429 in codes[8:], codes)
        r = await signal({"secret": secret, "ticker": "ZZZZ", "side": "buy"}, ip="9.9.9.9")
        check("the right secret is never blocked by that", r.status_code == 400 and "ticker list" in r.json()["detail"], r.text[:150])

        # ------------------------------------------------------------------ one signal, two people
        started = time.monotonic()
        r = await signal({"Ticker": "nasdaq:soxl", "SIDE": "Long", "secret": secret, "price": "40.1", "id": "a-1"})
        took = time.monotonic() - started
        first = r.json()
        check("an alert typed a little differently is understood (capitals, exchange prefix, 'long')",
              r.status_code == 200 and first.get("status") == "accepted" and first.get("ticker") == "SOXL" and first.get("side") == "buy", r.text[:200])
        check("TradingView gets its answer at once", took < 1.0, f"{took:.2f}s")
        row = await finished(first["signal_id"])
        check("the signal is traded for both followers", row and row["status"] == "done" and row["placed"] == 2 and row["failed"] == 0, row)
        orders = mock_state()["orders"]
        check("each order went to that person's own account", sorted(o["account_number"] for o in orders) == ["5QT11111", "8RA22222"]
              and {o["symbol"] for o in orders} == {"SOXL"} and all(o["sent"] == 1 for o in orders), [(o["account_number"], o["quantity"]) for o in orders])
        check("order sizes follow each subscription (95 % of the money, whole shares)",
              sorted(float(o["quantity"]) for o in orders) == [11.0, 23.0], [o["quantity"] for o in orders])
        check("both fills are booked", await until(lambda: sub(boss, "SOXL")["state"] == "long" and sub(mem, "SOXL")["state"] == "long", 30),
              (sub(boss, "SOXL")["state"], sub(mem, "SOXL")["state"]))
        check("the secret is not kept with the signal", "secret" not in json.dumps(accounts.get_signal(first["signal_id"]).get("payload")))

        # ------------------------------------------------------------------ the same alert twice
        r = await signal({"secret": secret, "ticker": "SOXL", "side": "buy", "id": "a-2"})
        check("the same signal again within seconds is a repeat, not a second order", r.status_code == 200 and r.json()["status"] == "ignored"
              and len(mock_state()["orders"]) == 2, r.text[:150])

        # ------------------------------------------------------------------ a SELL right behind its BUY
        mock_do("hold_fills?on=1")                              # the buy takes a while to fill
        buy = (await signal({"secret": secret, "ticker": "TQQQ", "side": "buy"})).json()
        await until(lambda: sub(boss, "TQQQ")["state"] == "buying", 15)
        sell = (await signal({"secret": secret, "ticker": "TQQQ", "side": "sell"})).json()
        check("a SELL two seconds after the BUY is accepted", sell.get("status") == "accepted", sell)
        await asyncio.sleep(3)
        check("it waits for the buy instead of being skipped", accounts.get_signal(sell["signal_id"])["status"] == "received"
              and sub(boss, "TQQQ")["state"] == "buying")
        mock_do("hold_fills?on=0")                              # now the buy fills
        row = await finished(sell["signal_id"], 60)
        check("... and is placed as soon as the buy has filled", row and row["placed"] == 1 and row["skipped"] == 0 and row["failed"] == 0, row)
        check("the position is closed again, one finished trade", await until(lambda: sub(boss, "TQQQ")["state"] == "flat", 30)
              and sub(boss, "TQQQ")["trades"] == 1, sub(boss, "TQQQ"))
        check("the buy signal is done too", (await finished(buy["signal_id"]))["placed"] == 1)

        # ------------------------------------------------------------------ many tickers in the same instant
        before = accounts.list_signals()["total"]
        burst = [{"secret": secret, "ticker": t, "side": "buy", "id": f"burst-{t}"} for t in ("UPRO", "LABU", "TNA", "FAS")]
        burst.append({"secret": secret, "ticker": "SOXL", "side": "sell", "id": "burst-SOXL"})
        answers = await asyncio.gather(*(signal(b) for b in burst))
        ids = [a.json().get("signal_id") for a in answers]
        check("five alerts in the same instant are all accepted", all(a.status_code == 200 and a.json()["status"] == "accepted" for a in answers)
              and len(set(ids)) == 5, [a.text[:60] for a in answers])
        rows = [await finished(i, 90) for i in ids]
        check("... and every one of them is traded", all(r and r["status"] == "done" and r["failed"] == 0 for r in rows)
              and [r["placed"] for r in rows] == [1, 1, 1, 1, 2], [(r or {}).get("detail") for r in rows])
        check("none went missing", accounts.list_signals()["total"] == before + 5)
        check("the SOXL sell closed both people's positions", await until(
            lambda: sub(boss, "SOXL")["state"] == "flat" and sub(mem, "SOXL")["state"] == "flat", 40))
        await until(lambda: all(sub(boss, t)["state"] == "long" for t in ("UPRO", "LABU", "TNA", "FAS")), 40)

        # ------------------------------------------------------------------ the broker hiccups
        mock_do("fail_quotes?n=3")
        r = (await signal({"secret": secret, "ticker": "UPRO", "side": "sell"})).json()
        row = await finished(r["signal_id"], 60)
        check("a broker hiccup while reading the price is retried, the signal is not lost", row and row["placed"] == 1 and row["failed"] == 0, row)

        # ------------------------------------------------------------------ a ticker that is turned off
        await admin.post("/api/admin/tickers/LABU", json={"enabled": False})
        r = (await signal({"secret": secret, "ticker": "LABU", "side": "sell"})).json()
        row = await finished(r["signal_id"], 60)
        check("a ticker that is turned off still sells, so people can get out", row and row["placed"] == 1, row)
        await until(lambda: sub(boss, "LABU")["state"] == "flat", 30)
        await asyncio.sleep(1)
        r = await signal({"secret": secret, "ticker": "LABU", "side": "buy"})
        check("... but takes no new buys, and says so", r.status_code == 200 and r.json()["status"] == "ignored"
              and accounts.list_signals()["items"][0]["status"] == "ignored", r.text[:150])

        # ------------------------------------------------------------------ the market is closed
        clock["session"] = "closed"
        r = (await signal({"secret": secret, "ticker": "TNA", "side": "sell"})).json()
        row = await finished(r["signal_id"])
        check("with the market closed the signal is recorded as skipped, with the reason", row and row["skipped"] == 1 and row["placed"] == 0, row)
        detail = (await admin.get(f"/api/admin/signals/{r['signal_id']}")).json()
        check("the reason is on the signal for the administrator", "Market closed" in json.dumps(detail), json.dumps(detail)[:300])
        clock["session"] = "regular_hours"
        await asyncio.sleep(15.5)                               # past the 15 second repeat window
        r = (await signal({"secret": secret, "ticker": "TNA", "side": "sell"})).json()
        row = await finished(r["signal_id"])
        check("the same signal later, market open, is traded", row and row["placed"] == 1, row)

        # ------------------------------------------------------------------ an alert message with a fixed id
        r1 = (await signal({"secret": secret, "ticker": "FAS", "side": "sell", "id": "my-strategy"})).json()
        r2 = await signal({"secret": secret, "ticker": "FAS", "side": "buy", "id": "my-strategy"})
        check("the opposite signal with the same fixed id is not mistaken for a repeat", r2.status_code == 200 and r2.json()["status"] == "accepted", r2.text[:150])
        rows = [await finished(r1["signal_id"], 60), await finished(r2.json()["signal_id"], 90)]
        check("sell, then buy straight behind it: both traded, in order", all(r and r["placed"] == 1 and r["failed"] == 0 for r in rows), rows)
        check("... and the position is open again", await until(lambda: sub(boss, "FAS")["state"] == "long", 40), sub(boss, "FAS")["state"])
        r3 = await signal({"secret": secret, "ticker": "TQQQ", "side": "buy", "id": "my-strategy"})
        check("another ticker with that id is not a repeat either", r3.json()["status"] == "accepted")
        await finished(r3.json()["signal_id"], 60)
        await until(lambda: sub(boss, "TQQQ")["state"] == "long", 30)

        # ------------------------------------------------------------------ wait=true (manual tests)
        r = await signal({"secret": secret, "ticker": "TQQQ", "side": "sell"}, params={"wait": "true"})
        check("?wait=true answers with the outcome", r.status_code == 200 and r.json().get("status") == "done" and r.json().get("placed") == 1, r.text[:200])
        await until(lambda: sub(boss, "TQQQ")["state"] == "flat", 30)

        # ------------------------------------------------------------------ a restart in the middle of a signal
        # 1) accepted seconds before the server stopped: finished at the next start
        young = accounts.add_signal(symbol="FAS", side="sell", ip="52.89.214.238", status="received", payload={"ticker": "FAS", "side": "sell"})
        # 2) accepted long before: too old to trade, but not silently lost
        old = accounts.add_signal(symbol="UPRO", side="buy", ip="52.89.214.238", status="received", payload={"ticker": "UPRO", "side": "buy"})
        accounts._run("UPDATE signals SET ts = ? WHERE id = ?", (time.time() - 1500, old))
        # 3) stopped half way: one follower already had the order, the other not yet
        half = accounts.add_signal(symbol="SOXL", side="buy", ip="52.89.214.238", status="received", payload={"ticker": "SOXL", "side": "buy"})
        accounts.add_signal_result(half, boss.id, "placed", 23, None, "BUY 23 at market")
        orders_before = len(mock_state()["orders"])
        found = await webhook.recover_signals()
        check("after a restart, unfinished signals are found", found == {"resumed": 2, "missed": 1}, found)
        row = await finished(young, 60)
        check("a signal interrupted seconds ago is traded now", row and row["status"] == "done" and row["placed"] == 1, row)
        row = accounts.get_signal(old)
        check("a signal interrupted long ago is marked missed, with the reason", row["status"] == "missed" and "restarted" in row["detail"], row)
        row = await finished(half, 60)
        check("a half finished signal is completed for the person who was left out", row and row["status"] == "done" and row["placed"] == 2, row)
        new = mock_state()["orders"][orders_before:]
        check("... without a second order for the person who already had one", sorted((o["symbol"], o["account_number"]) for o in new)
              == [("FAS", "5QT11111"), ("SOXL", "8RA22222")], [(o["symbol"], o["account_number"]) for o in new])
        check("a second start finds nothing left to do", await webhook.recover_signals() == {"resumed": 0, "missed": 0})
        await until(lambda: sub(mem, "SOXL")["state"] == "long", 30)

        # ------------------------------------------------------------------ a crash inside a signal
        real = accounts.subscribers

        def broken(*args, **kwargs):
            accounts.subscribers = real
            raise RuntimeError("database is locked")

        accounts.subscribers = broken
        await asyncio.sleep(15.5)
        r = (await signal({"secret": secret, "ticker": "SOXL", "side": "sell"})).json()
        row = await finished(r["signal_id"], 20)
        check("an error inside a signal ends as 'error' with the reason, never stuck", row and row["status"] == "error" and "database is locked" in row["detail"], row)
        accounts.subscribers = real

        # ------------------------------------------------------------------ the dashboard's own Send button
        await asyncio.sleep(0.5)
        r = await admin.post("/api/admin/signals/send", json={"confirm": "SEND", "ticker": "SOXL", "side": "sell"})
        row = await finished(r.json()["signal_id"], 60)
        check("a signal sent by hand from the dashboard is traded the same way", row and row["placed"] == 1 and row["status"] == "done", row)

        # ------------------------------------------------------------------ the audit
        every = accounts.list_signals(size=100)["items"]
        check("no signal is left unfinished", not [s for s in every if s["status"] == "received"], [s["id"] for s in every if s["status"] == "received"])
        done = [s for s in every if s["status"] == "done"]
        short = []
        for s in done:
            results = accounts.get_signal(s["id"]).get("results")
            got = len(results) if results is not None else s["placed"] + s["skipped"] + s["failed"]
            if got != s["placed"] + s["skipped"] + s["failed"] or got == 0:
                short.append(s["id"])
        check("every traded signal has one recorded outcome per follower", not short, short)
        statuses = {}
        for s in every:
            statuses[s["status"]] = statuses.get(s["status"], 0) + 1
        print("        signals by outcome:", statuses)
        check("all orders were sent exactly once", all(o["sent"] == 1 for o in mock_state()["orders"]))
        health = (await tv.get("/health")).json()
        check("/health answers", health.get("ok") is True)
    finally:
        mock_do("hold_fills?on=0")
        for c in (admin, member, tv):
            await c.aclose()
        server.should_exit = True
        try:
            await asyncio.wait_for(serving, 40)
        except Exception:
            pass


try:
    asyncio.run(main())
finally:
    if mock_proc is not None:
        mock_proc.terminate()

print(f"\n{len(ok)} passed, {len(bad)} failed")
if bad:
    print("FAILED:", *bad, sep="\n  ")
sys.exit(1 if bad else 0)
