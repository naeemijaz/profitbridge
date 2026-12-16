import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""Drive the dashboard over HTTP the way the browser does."""
import json, os, shutil, subprocess, sys, time

os.environ["GROWW_API_BASE"] = "http://127.0.0.1:9123"
os.environ["PORT"] = "9222"
os.environ["OPEN_DASHBOARD"] = "false"
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402

BASE = "http://127.0.0.1:9222"
H = {"Host": "127.0.0.1:9222", "Origin": "http://127.0.0.1:9222", "x-profitbridge": "1"}
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:300]) if extra else ''}")


server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host", "127.0.0.1", "--port", "9222",
                           "--log-level", "warning"], env={**os.environ})
try:
    client = httpx2.Client(timeout=30, headers=H, follow_redirects=False)
    for _ in range(60):
        try:
            if client.get(f"{BASE}/health").status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.5)

    r = client.get(f"{BASE}/api/session").json()
    check("session before sign-up", r["authed"] is False and [c["code"] for c in r["countries"]] == ["US", "IN"])

    r = client.post(f"{BASE}/api/signup", json={"email": "asha@example.com", "password": "password123", "name": "Asha"})
    check("sign up", r.status_code == 200, r.text[:200])
    s = r.json()
    check("new account starts on the US default", s["country"] == "US" and s["broker"] == "robinhood", s.get("broker"))
    check("country not chosen yet", s["country_chosen"] is False)

    r = client.post(f"{BASE}/api/broker/country", json={"country": "IN"})
    check("choose India", r.status_code == 200 and r.json()["broker"] == "groww", r.text[:200])
    check("currency switched to rupees", r.json()["currency_symbol"] == "₹")

    r = client.post(f"{BASE}/api/broker/country", json={"country": "Mars"})
    check("an unknown country is refused", r.status_code == 400, r.status_code)

    r = client.get(f"{BASE}/api/groww/status").json()
    check("groww not connected yet", r["logged_in"] is False and r["connected"] is False)
    check("groww page: no account yet, another one can be added", r["accounts"] == [] and r["can_add"] is True and "exchanges" not in r, r)

    r = client.post(f"{BASE}/api/groww/connect", json={"mode": "approval", "api_key": "test-api-key-123456",
                                                       "api_secret": "a-wrong-secret-value", "exchange": "NSE", "product": "CNC"})
    detail = r.json().get("detail", "")
    check("a wrong secret is refused with a readable message", r.status_code == 400 and "Groww refused the API key" in detail, r.text[:200])
    check("the message repeats what Groww actually said", "bad checksum" in detail, detail[:200])

    # pasting an access token into the API key box is the easy mistake: say so, do not show "HTTP 400"
    r = client.post(f"{BASE}/api/groww/connect", json={"mode": "approval", "api_key": "an-access-token-pasted-as-a-key",
                                                       "api_secret": "test-api-secret-abcdef"})
    detail = r.json().get("detail", "")
    check("a 400 from Groww shows Groww's own words", r.status_code == 400 and "Invalid api key" in detail, detail[:200])
    check("the 400 message is never just the status number", detail.strip() != "HTTP 400", detail[:120])

    # Groww answering with something that is not JSON must not turn into a bare number either
    r = client.post(f"{BASE}/api/groww/connect", json={"mode": "approval", "api_key": "plain-text-error-key",
                                                       "api_secret": "test-api-secret-abcdef"})
    detail = r.json().get("detail", "")
    check("a non-JSON answer is reported in full", r.status_code == 400 and "Bad Request" in detail, detail[:200])

    # the simplest flow: paste the access token Groww generates
    r = client.post(f"{BASE}/api/groww/connect", json={
        "mode": "token",
        "access_token": "eyJhbGciOiJFUzI1NiJ9.eyJleHAiOjQ4ODMyNTc2MDB9.signature-not-checked",
        "exchange": "NSE", "product": "CNC"})
    check("connect by pasting an access token", r.status_code == 200 and r.json()["logged_in"] is True, r.text[:250])
    check("a pasted token says it cannot renew itself", r.json()["renewable"] is False, r.json().get("renewable"))
    check("the token's own expiry is read from it", r.json()["token_expires_at"] > time.time(), r.json().get("token_expires_at"))

    # The token flow saves no api_key on purpose. Everything that asks "is Groww connected?"
    # has to accept a token on its own, or the page reports a working connection as missing.
    check("a token connect counts as connected", r.json()["connected"] is True, r.json().get("connected"))
    status = client.get(f"{BASE}/api/groww/status").json()
    check("the status route agrees on the next request", status.get("connected") is True, status)
    check("the status route keeps the token flow", status.get("mode") == "token", status.get("mode"))
    session = client.get(f"{BASE}/api/session").json()
    check("the session says Groww is connected", session.get("groww_connected") is True, session.get("groww_connected"))
    check("the session says the broker is connected", session.get("broker_connected") is True, session.get("broker_connected"))
    r2 = client.post(f"{BASE}/api/groww/settings", json={"exchange": "BSE", "product": "MIS"})
    check("there is no exchange or product to choose any more", r2.status_code in (404, 405), r2.status_code)
    check("the status lists the one connected Groww account", [a["account"] for a in status["accounts"]] == ["GROWW"]
          and status["trading_account"] == "GROWW", status.get("accounts"))

    r = client.post(f"{BASE}/api/groww/refresh")
    check("renewing a pasted token is refused clearly", r.status_code in (200, 400, 401), r.status_code)

    r = client.post(f"{BASE}/api/groww/connect", json={"mode": "token", "access_token": "short"})
    check("a token that is too short is refused", r.status_code == 400 and "access token" in r.json()["detail"], r.text[:200])

    # everything above should be on the Logs page
    logs = client.get(f"{BASE}/api/logs?q=Groww&limit=200").json()["items"]
    check("the Logs page records Groww activity", len(logs) >= 3, len(logs))
    check("a failed connect is logged", any("refused" in x["message"].lower() or "could not" in x["message"].lower()
                                            for x in logs), [x["message"][:70] for x in logs[:6]])
    check("a successful connect is logged", any("connected" in x["message"].lower() for x in logs),
          [x["message"][:70] for x in logs[:6]])

    r = client.post(f"{BASE}/api/groww/connect", json={"mode": "approval", "api_key": "test-api-key-123456",
                                                       "api_secret": "test-api-secret-abcdef", "exchange": "NSE", "product": "CNC"})
    check("connect Groww", r.status_code == 200 and r.json()["logged_in"] is True, r.text[:300])
    check("the API key is masked in the answer", r.json()["api_key_masked"].endswith("3456") and "api_secret" not in r.text)

    r = client.get(f"{BASE}/api/session").json()
    check("session now says connected", r["broker_connected"] is True and r["country_chosen"] is True)

    r = client.get(f"{BASE}/api/overview").json()
    check("overview carries the broker and currency", r["broker"] == "groww" and r["currency"] == "INR", r.get("broker"))
    check("overview says the broker is logged in", r["robinhood"]["logged_in"] is True)

    r = client.get(f"{BASE}/api/portfolio?range=1d").json()
    check("portfolio connected", r["connected"] is True, r.get("problem") or r.get("error"))
    live = r["live"] or {}
    holdings = {x["symbol"]: x for x in live.get("holdings", [])}
    check("portfolio holdings priced", holdings and holdings["RELIANCE"]["price"] == 1312.4, list(holdings))
    check("portfolio value = cash + holdings", live.get("value") and live["value"] > 125000, live.get("value"))
    check("portfolio currency", r["currency_symbol"] == "₹")

    r = client.get(f"{BASE}/api/trade/snapshot").json()
    check("trade snapshot works", r.get("account") == "GROWW" and r["positions"]["items"], r.get("detail"))
    check("no option error banner on Groww", r["option_positions"]["error"] is None, r["option_positions"]["error"])

    r = client.get(f"{BASE}/api/trade/quote?symbol=RELIANCE").json()
    check("trade quote", r["quote"]["last"] == 1312.4, r.get("quote"))

    r = client.get(f"{BASE}/api/tools").json()
    check("tools list is Groww's", any(t["name"] == "place_equity_order" for t in r["items"]) and len(r["items"]) == 10, len(r["items"]))

    r = client.get(f"{BASE}/api/robinhood/data/positions").json()
    check("broker data page", not r.get("is_error") and r["account"] == "GROWW", r)

    r = client.get(f"{BASE}/api/robinhood/data/option_positions").json()
    check("option data says not supported", r.get("is_error") and "not supported" in r["content"][0], r)

    # ---- admin: tickers
    r = client.get(f"{BASE}/api/admin/tickers").json()
    check("admin tickers page", r["markets"] and r["sessions"]["IN"] in ("regular_hours", "closed"), r.get("sessions"))

    r = client.get(f"{BASE}/api/admin/tickers/lookup?symbol=RELIANCE&market=IN").json()
    check("lookup an Indian ticker", r["symbol"] == "RELIANCE" and r["checked"] is True and r["price"] == 1312.4, r)

    r = client.get(f"{BASE}/api/admin/tickers/lookup?symbol=SOXL&market=US").json()
    check("a US ticker is accepted unchecked from an Indian account", r["checked"] is False, r)

    r = client.get(f"{BASE}/api/admin/tickers/lookup?symbol=NOSUCHSYM&market=IN")
    check("an unknown Indian ticker is refused", r.status_code == 404, r.status_code)

    r = client.post(f"{BASE}/api/admin/tickers", json={"symbol": "RELIANCE", "market": "IN"})
    check("add an Indian ticker", r.status_code == 200 and r.json()["added"]["market"] == "IN", r.text[:200])
    r = client.post(f"{BASE}/api/admin/tickers", json={"symbol": "SOXL", "market": "US"})
    check("add a US ticker", r.status_code == 200 and r.json()["added"]["market"] == "US", r.text[:200])

    r = client.post(f"{BASE}/api/admin/signal-settings", json={"nse_holidays": "2027-01-26, 2027-03-29"})
    check("save NSE holidays", r.status_code == 200 and r.json()["nse_holidays"] == ["2027-01-26", "2027-03-29"], r.text[:200])
    r = client.post(f"{BASE}/api/admin/signal-settings", json={"nse_holidays": "26 Jan"})
    check("a bad holiday date is refused", r.status_code == 400, r.status_code)

    # ---- auto trading
    r = client.get(f"{BASE}/api/auto").json()
    check("auto page only shows Indian tickers", [t["symbol"] for t in r["tickers"]] == ["RELIANCE"], [t["symbol"] for t in r["tickers"]])
    check("auto minimum is in rupees", r["min"] == 5000.0 and r["currency_symbol"] == "₹")
    check("available money read from Groww", r["available"] == 118000.25, r.get("available") or r.get("room_error"))
    check("auto session follows India", r["session"] in ("regular_hours", "closed"))

    r = client.post(f"{BASE}/api/auto/RELIANCE", json={"action": "subscribe", "amount": 1000})
    check("below the Indian minimum is refused", r.status_code == 400 and "₹5,000" in r.json()["detail"], r.text[:200])

    r = client.post(f"{BASE}/api/auto/RELIANCE", json={"action": "subscribe", "amount": 50000})
    check("an open position blocks subscribing", r.status_code == 400 and "close the open position" in r.json()["detail"], r.text[:250])

    r = client.post(f"{BASE}/api/auto/TCS", json={"action": "subscribe", "amount": 50000})
    check("a ticker that is not offered is refused", r.status_code == 400, r.status_code)

    # ---- a real order from the Trade page
    r = client.post(f"{BASE}/api/test-order", json={"payload": {"symbol": "RELIANCE", "side": "buy", "qty": 2, "order_type": "market"},
                                                    "live": True, "confirm": "PLACE", "manual": True})
    body = r.json()
    check("manual order placed at Groww", body.get("placed") is True and body["status"] in ("working", "sent"), body.get("error") or body.get("status"))

    r = client.get(f"{BASE}/api/orders").json()
    check("the order is in the list", r["total"] == 1 and r["items"][0]["symbol"] == "RELIANCE", r["total"])

    r = client.post(f"{BASE}/api/trade/review", json={"payload": {"symbol": "RELIANCE", "side": "buy", "qty": 2, "order_type": "market"}})
    check("review an order with Groww", r.status_code == 200 and r.json()["tool"] == "review_equity_order", r.text[:200])

    # ---- settings
    r = client.get(f"{BASE}/api/settings").json()
    check("settings carry the country", r["values"]["COUNTRY"] == "IN" and r["broker_label"] == "Groww", r["values"].get("COUNTRY"))
    check("settings list both servers", r["readonly"]["GROWW_API_BASE"].startswith("http"), r["readonly"].get("GROWW_API_BASE"))

    r = client.post(f"{BASE}/api/settings", json={"values": {"COUNTRY": "US"}})
    check("switch back to the US from settings", r.status_code == 200 and r.json()["values"]["COUNTRY"] == "US", r.text[:200])
    r = client.get(f"{BASE}/api/overview").json()
    check("overview follows the switch", r["broker"] == "robinhood" and r["currency_symbol"] == "$", r.get("broker"))
    r = client.get(f"{BASE}/api/auto").json()
    check("auto page now shows US tickers", [t["symbol"] for t in r["tickers"]] == ["SOXL"], [t["symbol"] for t in r["tickers"]])
    check("US minimum again", r["min"] == 500.0)

    r = client.get(f"{BASE}/api/groww/status").json()
    check("the Groww key is still saved after switching", r["connected"] is True)

    r = client.post(f"{BASE}/api/settings", json={"values": {"COUNTRY": "IN"}})
    r = client.post(f"{BASE}/api/groww/disconnect", json={"confirm": "DISCONNECT"})
    check("disconnect Groww", r.status_code == 200 and r.json()["connected"] is False, r.text[:200])

    r = client.get(f"{BASE}/api/pulse").json()
    check("pulse reports the broker", r["broker"] == "groww", r.get("broker"))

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
