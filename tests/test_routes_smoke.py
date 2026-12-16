"""
Every route answers.

A structural change (moving a function to another file) breaks things quietly: the
page still exists, but a helper it needs is no longer in scope. This walks every
registered route and fails on a 404 or a 500, so nothing can go missing unnoticed.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os  # noqa: E402

os.chdir(ROOT)
os.environ["GROWW_API_BASE"] = "http://127.0.0.1:9123"
os.environ["PORT"] = "9555"
os.environ["OPEN_DASHBOARD"] = "false"

import shutil  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402

shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402

BASE = "http://127.0.0.1:9555"
H = {"Host": "127.0.0.1:9555", "Origin": BASE, "x-profitbridge": "1"}
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    if not cond:
        print(f"FAIL  {name}{(' -> ' + str(extra)[:200]) if extra else ''}")


# Everything the dashboard fetches on its own, with real ids filled in later.
GETS = [
    "/", "/dashboard", "/auto", "/orders", "/logs", "/trade", "/groww", "/robinhood", "/settings",
    "/tickers", "/users", "/setup", "/test", "/tools", "/connect", "/login", "/signup",
    "/assets/js/app.js", "/assets/css/style.css", "/assets/fonts/jakarta.woff2", "/assets/fonts/mono.woff2",
    "/health",
    "/api/session", "/api/account", "/api/pulse", "/api/overview", "/api/setup", "/api/settings",
    "/api/settings/secret", "/api/templates", "/api/broker", "/api/tunnel",
    "/api/alerts", "/api/alerts/export.csv", "/api/orders", "/api/orders/export.csv",
    "/api/logs", "/api/logs/export.txt",
    "/api/groww/status", "/api/robinhood/status", "/api/tools", "/api/trade/accounts", "/api/robinhood/accounts",
    "/api/trade/snapshot", "/api/trade/quote?symbol=RELIANCE", "/api/portfolio?range=1d", "/api/auto",
    "/api/admin/users", "/api/admin/users/1", "/api/admin/tickers", "/api/admin/signals", "/api/admin/signal-secret",
    "/api/robinhood/data/accounts", "/api/robinhood/data/portfolio", "/api/robinhood/data/positions",
    "/api/robinhood/data/equity_orders",
    "/api/admin/tickers/lookup?symbol=RELIANCE&market=IN",
    "/api/tools/place_equity_order",
]

server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host", "127.0.0.1",
                           "--port", "9555", "--log-level", "warning"], env={**os.environ})
try:
    client = httpx2.Client(timeout=30, headers=H, follow_redirects=False)
    for _ in range(60):
        try:
            if client.get(f"{BASE}/health").status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.5)

    client.post(f"{BASE}/api/signup", json={"email": "smoke@example.com", "password": "password123", "name": "Smoke"})
    client.post(f"{BASE}/api/broker/country", json={"country": "IN"})
    client.post(f"{BASE}/api/groww/connect", json={"mode": "approval", "api_key": "test-api-key-123456",
                                                   "api_secret": "test-api-secret-abcdef"})
    client.post(f"{BASE}/api/admin/tickers", json={"symbol": "RELIANCE", "market": "IN"})

    for path in GETS:
        try:
            r = client.get(f"{BASE}{path}")
        except Exception as exc:
            check(f"GET {path}", False, exc)
            continue
        check(f"GET {path}", r.status_code < 400, f"HTTP {r.status_code} {r.text[:120]}")

    # ids that only exist once something has happened
    client.post(f"{BASE}/api/test-order", json={"payload": {"symbol": "RELIANCE", "side": "buy", "qty": 1,
                                                            "order_type": "market"}, "manual": True})
    orders = client.get(f"{BASE}/api/orders").json()
    check("an order was recorded", orders["total"] >= 1, orders["total"])
    if orders["items"]:
        r = client.get(f"{BASE}/api/orders/{orders['items'][0]['id']}")
        check("GET /api/orders/{id}", r.status_code == 200, r.status_code)

    client.post(f"{BASE}/api/admin/signals/send", json={"ticker": "RELIANCE", "side": "buy", "confirm": "SEND"})
    time.sleep(1.5)
    signals = client.get(f"{BASE}/api/admin/signals").json()
    check("a signal was recorded", signals["total"] >= 1, signals["total"])
    if signals["items"]:
        r = client.get(f"{BASE}/api/admin/signals/{signals['items'][0]['id']}")
        check("GET /api/admin/signals/{id}", r.status_code == 200, r.status_code)

    alerts = client.get(f"{BASE}/api/alerts").json()
    if alerts["items"]:
        r = client.get(f"{BASE}/api/alerts/{alerts['items'][0]['id']}")
        check("GET /api/alerts/{id}", r.status_code == 200, r.status_code)

    # writes that are safe to run
    r = client.post(f"{BASE}/api/tunnel/stop")
    check("POST /api/tunnel/stop", r.status_code == 200, r.text[:120])
    r = client.post(f"{BASE}/api/tunnel/start")
    check("POST /api/tunnel/start answers even without cloudflared", r.status_code == 200, r.text[:160])
    check("tunnel reports cloudflared is missing", r.json().get("installed") is False, r.json())
    r = client.post(f"{BASE}/api/tunnel/stop")
    check("POST /api/tunnel/stop again", r.status_code == 200, r.text[:120])

    r = client.post(f"{BASE}/api/check-public")
    # 400 when no public address is saved, 200 with the result of actually trying it
    check("POST /api/check-public", r.status_code in (200, 400), f"HTTP {r.status_code} {r.text[:120]}")

    r = client.post(f"{BASE}/api/pause", json={"paused": True})
    check("POST /api/pause", r.status_code == 200 and r.json()["paused"] is True, r.text[:120])
    client.post(f"{BASE}/api/pause", json={"paused": False})

    r = client.post(f"{BASE}/api/tools/refresh")
    check("POST /api/tools/refresh", r.status_code == 200, r.text[:120])

    r = client.post(f"{BASE}/api/settings/secret")
    check("POST /api/settings/secret", r.status_code == 200 and len(r.json()["secret"]) > 20, r.text[:120])

    r = client.post(f"{BASE}/api/admin/signal-secret")
    check("POST /api/admin/signal-secret", r.status_code == 200, r.text[:120])

    r = client.post(f"{BASE}/api/account", json={"name": "Smoke Test"})
    check("POST /api/account", r.status_code == 200 and r.json()["name"] == "Smoke Test", r.text[:120])

    r = client.post(f"{BASE}/api/admin/tickers/RELIANCE", json={"enabled": False})
    check("POST /api/admin/tickers/{symbol}", r.status_code == 200, r.text[:120])
    r = client.post(f"{BASE}/api/admin/tickers/RELIANCE/delete")
    check("POST /api/admin/tickers/{symbol}/delete", r.status_code == 200, r.text[:120])

    r = client.post(f"{BASE}/api/trade/cancel", json={"kind": "equity", "order_id": "GMK000001", "confirm": "CANCEL"})
    check("POST /api/trade/cancel", r.status_code == 200, r.text[:160])

    r = client.post(f"{BASE}/api/robinhood/login/cancel")
    check("POST /api/robinhood/login/cancel", r.status_code == 200, r.text[:120])

    r = client.post(f"{BASE}/api/groww/account", json={"which": "groww", "label": "Mine"})
    check("POST /api/groww/account", r.status_code == 200 and r.json()["accounts"][0]["label"] == "Mine", r.text[:120])

    # a page that does not exist is still a 404
    check("an unknown page is 404", client.get(f"{BASE}/nope").status_code == 404)
    check("an unknown asset is 404", client.get(f"{BASE}/assets/js/../secret").status_code == 404)
    check("an asset outside the allowed folders is 404", client.get(f"{BASE}/assets/storage/x.js").status_code == 404)

    r = client.post(f"{BASE}/api/logout")
    check("POST /api/logout", r.status_code == 200, r.status_code)
    check("signed out means 401", client.get(f"{BASE}/api/overview").status_code == 401)

    print(f"\n{len(ok)} passed, {len(bad)} failed")
    if bad:
        print("FAILED:", bad)
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except Exception:
        server.kill()

sys.exit(1 if bad else 0)
