import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""The US / Robinhood path must behave exactly as before, with no Groww login present."""
import os, shutil, subprocess, sys, time

os.environ["PORT"] = "9333"
os.environ["OPEN_DASHBOARD"] = "false"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402

BASE = "http://127.0.0.1:9333"
H = {"Host": "127.0.0.1:9333", "Origin": "http://127.0.0.1:9333", "x-profitbridge": "1"}
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:250]) if extra else ''}")


server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host", "127.0.0.1", "--port", "9333",
                           "--log-level", "warning"], env={**os.environ})
try:
    client = httpx2.Client(timeout=30, headers=H)
    for _ in range(60):
        try:
            if client.get(f"{BASE}/health").status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.5)

    client.post(f"{BASE}/api/signup", json={"email": "sam@example.com", "password": "password123", "name": "Sam"})
    r = client.post(f"{BASE}/api/broker/country", json={"country": "US"}).json()
    check("US account", r["broker"] == "robinhood" and r["currency_symbol"] == "$")

    r = client.get(f"{BASE}/api/overview").json()
    check("overview works with no Robinhood login", r["robinhood"]["logged_in"] is False and r["broker"] == "robinhood")
    check("dollar settings", r["currency"] == "USD")

    r = client.get(f"{BASE}/api/robinhood/status").json()
    check("robinhood status still answers", r["logged_in"] is False and r["is_current"] is True and "login" in r)
    check("robinhood status is not the Groww one", r["broker"] == "robinhood" and "api_key_masked" not in r)

    r = client.get(f"{BASE}/api/portfolio?range=1d").json()
    check("portfolio says Robinhood is not connected", r["connected"] is False and "Robinhood" in (r["error"] or ""), r.get("error"))

    r = client.get(f"{BASE}/api/auto").json()
    check("auto page: US minimum", r["min"] == 500.0 and r["currency_symbol"] == "$")
    check("auto page: not connected", r["connected"] is False)

    r = client.get(f"{BASE}/api/setup").json()
    check("setup guide names Robinhood", r["steps"][0]["title"] == "Connect Robinhood" and r["steps"][0]["link"] == "/robinhood", r["steps"][0])
    check("setup minimum in dollars", "$500" in r["steps"][-1]["text"], r["steps"][-1]["text"])

    r = client.get(f"{BASE}/api/settings").json()
    check("settings show the Robinhood account field", "ROBINHOOD_ACCOUNT_NUMBER" in r["values"] and r["broker"] == "robinhood")

    r = client.get(f"{BASE}/api/templates").json()
    check("alert templates still built", r["messages"] and "webhook_url" in r)

    r = client.get(f"{BASE}/api/admin/tickers/lookup?symbol=SOXL&market=US")
    check("US lookup asks for a Robinhood login", r.status_code == 400 and "Connect Robinhood" in r.json()["detail"], r.text[:200])

    r = client.post(f"{BASE}/api/test-order", json={"payload": {"symbol": "AAPL", "side": "buy", "qty": 1, "order_type": "market"}})
    body = r.json()
    check("a dry run with no login reports login_required", body.get("status") == "login_required", body.get("status"))

    # fractional shares are still allowed in the US
    r = client.post(f"{BASE}/api/test-order", json={"payload": {"symbol": "AAPL", "side": "buy", "qty": 0.5, "order_type": "market"}, "manual": True})
    check("US still allows fractional shares", r.status_code == 200 and r.json().get("status") != "rejected", r.text[:200])

    # option alerts are still accepted in the US
    r = client.post(f"{BASE}/api/test-order", json={"payload": {"asset": "option", "symbol": "SPY", "side": "buy", "qty": 1,
                                                                "order_type": "limit", "limit_price": 1.25,
                                                                "expiration": "2027-01-15", "strike": 600, "option_type": "call"},
                                                    "manual": True})
    check("US option alerts still parse", r.status_code == 200 and r.json().get("status") == "login_required", r.text[:200])

    r = client.get(f"{BASE}/api/tools").json()
    check("tools list is Robinhood's (empty without a login)", isinstance(r["items"], list))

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
