import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import os as _os
_os.chdir(ROOT)

"""The second Robinhood connection (email + password) against the stand-in Robinhood server.

Part 1 drives the broker file and the order engine directly. Part 2 goes through the
dashboard API, the way the Robinhood page does. Nothing here touches the real Robinhood.
"""
import asyncio, json, os, shutil, subprocess, sys, time

MOCK = "http://127.0.0.1:9124"
os.environ["ROBINHOOD_API_BASE"] = MOCK
os.environ["PORT"] = "9335"
os.environ["OPEN_DASHBOARD"] = "false"
os.environ["ROBINHOOD_MCP_URL"] = "http://127.0.0.1:9/mcp"      # nothing listens there: never the real Agentic server
shutil.rmtree("storage/data", ignore_errors=True)
shutil.rmtree("storage/logs", ignore_errors=True)

import httpx2  # noqa: E402

PASSWORD, MFA_CODE, SMS_CODE = "correct-horse-battery", "123456", "654321"
ok, bad = [], []


def check(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(f"{'PASS' if cond else 'FAIL'}  {name}{(' -> ' + str(extra)[:300]) if extra and not cond else ''}")


def mock_state():
    return httpx2.get(f"{MOCK}/debug/state", timeout=10).json()


def mock_do(what):
    httpx2.post(f"{MOCK}/debug/{what}", timeout=10)


def start_mock():
    """Use the stand-in server if run_all.py started it, otherwise start one."""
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

from app.models import accounts, database as db            # noqa: E402
from app import brokers                                    # noqa: E402
from app.brokers import robinhood as rh_client             # noqa: E402
from app.brokers import robinhood_login as rh_login        # noqa: E402
from app.services import engine as app, orders             # noqa: E402
import bootstrap.application                                # noqa: E402,F401  (wires the layers together)

# the waits of a real sign-in, shortened so the suite stays quick
_real_sleep = asyncio.sleep


async def no_code(_info):
    raise AssertionError("Robinhood asked for a code that was not expected")


def content(result):
    data = rh_client.result_to_dict(result)
    return data["content"][0] if data["content"] else None


async def part_one():
    user = accounts.create_user("usa@example.com", "password123", "Sam")
    accounts.current.set(user)
    accounts.save_settings({"COUNTRY": "US"})
    store = rh_login.login_store()              # this connection's own file, next to the Agentic one

    # ------------------------------------------------------------------ signing in
    try:
        await rh_login.connect("plain@example.com", "a-wrong-password", ask=no_code)
        check("a wrong password is refused", False)
    except rh_login.SignInError as exc:
        check("a wrong password is refused", "did not accept that email and password" in str(exc), exc)
    check("nothing is saved after a refused sign-in", not store.path.exists())

    info = await rh_login.connect("plain@example.com", PASSWORD, ask=no_code)
    data = store.read()
    check("plain sign-in connects", info["method"] == "login" and rh_login.uses_login(data))
    check("tokens are saved", bool(data["tokens"]["access_token"]) and bool(data["tokens"]["refresh_token"]))
    check("the password is not in the login file", PASSWORD not in store.path.read_text(encoding="utf-8"))
    check("the email is only kept masked", data["username"] == "pl•••@example.com" and "plain@example.com" not in store.path.read_text(encoding="utf-8"), data.get("username"))
    check("a device id is saved for next time", len(data.get("device_token", "")) == 36)
    seen = mock_state()["seen"][-1]
    check("the sign-in is sent as a form, like the website", "x-www-form-urlencoded" in seen["content_type"] and seen["grant_type"] == "password")
    check("no trial file is left behind", not store.path.with_name("robinhood_login_auth.trial.json").exists())
    first_device = data["device_token"]

    # log in again: the working login stays until the new one succeeded
    before = store.path.read_text(encoding="utf-8")
    try:
        await rh_login.connect("plain@example.com", "wrong-again", ask=no_code)
    except rh_login.SignInError:
        pass
    check("a failed log-in-again keeps the working login", store.path.read_text(encoding="utf-8") == before)
    try:
        await rh_login.connect("noacct@example.com", PASSWORD, ask=no_code)
        check("a login without a brokerage account is refused", False)
    except rh_login.SignInError as exc:
        check("a login without a brokerage account is refused", "no brokerage account" in str(exc), exc)
    check("... and the working login is still there", store.path.read_text(encoding="utf-8") == before)
    await rh_login.connect("plain@example.com", PASSWORD, ask=no_code)
    check("log in again reuses the same device id", store.read()["device_token"] == first_device)

    # ------------------------------------------------------------------ the bridge uses it
    bridge = app.get_bridge(user)
    session = bridge.rh
    from app.brokers import robinhood_both as rh_both
    check("the bridge holds both connections behind one session", isinstance(session, rh_both.BothSession)
          and isinstance(session.login, rh_login.LoginSession) and isinstance(session.agentic, rh_client.SharedSession))
    check("only the email + password one is connected", rh_both.connected() == ["login"] and bridge.tokens.connected() == ["login"])
    check("its login is in its own file", store.path.name == "robinhood_login_auth.json" and not accounts.robinhood_file().exists())
    check("the Agentic token manager refuses this file", _raises(lambda: rh_client.TokenManager(store)._require(), rh_client.LoginRequired))

    accs = content(await session.call_tool("get_accounts", {}))
    check("get_accounts lists both accounts", [a["account_number"] for a in accs] == ["5QT11111", "8RA22222"], accs)
    check("exactly one account is the trading account", [a["agentic_allowed"] for a in accs] == [True, False])
    check("resolve_account_number finds it", await app.resolve_account_number(session) == "5QT11111")

    folio = content(await session.call_tool("get_portfolio", {"account_number": "5QT11111"}))[0]
    check("get_portfolio: value, cash, buying power", folio["total_value"] == 25000 + 1100 * 15 and folio["cash"] == 25000 and folio["buying_power"] == 25000, folio)

    positions = content(await session.call_tool("get_equity_positions", {"account_number": "5QT11111", "nonzero": True}))
    check("positions get their symbol from the instrument", positions and positions[0]["symbol"] == "MARA" and positions[0]["quantity"] == 1100, positions)
    check("free shares are reported", positions[0]["shares_available_for_sells"] == 1100)

    quotes = content(await session.call_tool("get_equity_quotes", {"symbols": ["MARA", "SOXL"]}))
    check("quotes for two symbols", {q["symbol"] for q in quotes} == {"MARA", "SOXL"} and float(quotes[0]["ask_price"]) > 0)
    quotes = content(await session.call_tool("get_equity_quotes", {"symbols": ["MARA", "NOPE1"]}))
    check("one unknown symbol does not lose the others", [q["symbol"] for q in quotes] == ["MARA"], quotes)

    found = content(await session.call_tool("search", {"query": "SOXL", "limit": 10}))
    check("search finds a ticker", found and found[0]["symbol"] == "SOXL" and found[0]["tradable"] is True, found)
    found = content(await session.call_tool("search", {"query": "DEAD"}))
    check("search says when a stock cannot be traded", found and found[0]["tradable"] is False)

    out = rh_client.result_to_dict(await session.call_tool("get_pnl_trade_history", {"account_number": "5QT11111"}))
    check("lists only the Agentic server has answer with a clear note", out["is_error"] and "Agentic" in out["content"][0], out)
    out = rh_client.result_to_dict(await session.call_tool("place_crypto_order", {}))
    check("an unknown tool is an error, not a crash", out["is_error"])

    # ------------------------------------------------------------------ orders through the engine
    posts = mock_state()["count"]["posts"]
    signal = orders.parse_signal({"symbol": "SOXL", "side": "buy", "qty": 10}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=True)
    check("dry run passes the schema check", entry["status"] == "dry_run" and entry["tool"] == "place_equity_order", entry)
    check("dry run sends nothing", mock_state()["count"]["posts"] == posts)

    signal = orders.parse_signal({"symbol": "SOXL", "side": "buy", "qty": 10}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False)
    check("a live market buy is placed", entry.get("placed") is True and entry["status"] == "working", {k: entry.get(k) for k in ("status", "error")})
    sent = mock_state()["orders"][-1]
    body = sent["body"]
    check("a market buy goes out as Robinhood's collar order", body["type"] == "limit" and body["preset_percent_limit"] == "0.05" and body["price"] == "40.01", body)
    check("the order carries the account, the instrument and our reference", body["account"].endswith("/accounts/5QT11111/") and body["ref_id"] == signal.ref_id and body["quantity"] == "10")
    check("the order was sent exactly once", sent["sent"] == 1)
    order_id = entry["rh"]["order_id"]
    for _ in range(2):
        rows = content(await session.call_tool("get_equity_orders", {"account_number": "5QT11111", "order_id": order_id}))
    facts = app.order_facts(rows[0])
    check("the fill is read back", facts["state"] == "filled" and facts["filled_qty"] == 10 and facts["avg_price"] == 40, facts)
    check("the order row has its symbol", rows[0]["symbol"] == "SOXL")

    signal = orders.parse_signal({"symbol": "MARA", "side": "sell", "qty": 100}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False)
    body = mock_state()["orders"][-1]["body"]
    check("a market sell is a plain market order", entry.get("placed") and body["type"] == "market" and "price" not in body and body["trigger"] == "immediate", body)
    for _ in range(2):                              # let it fill, like the order tracker would
        await session.call_tool("get_equity_orders", {"account_number": "5QT11111", "order_id": entry["rh"]["order_id"]})

    result = await session.call_tool("place_equity_order", {"account_number": "5QT11111", "symbol": "SPY", "side": "buy", "type": "limit",
                                                            "quantity": "2", "limit_price": "590", "time_in_force": "gtc"})
    limit = content(result)["order"]
    body = mock_state()["orders"][-1]["body"]
    check("a limit order keeps its price and gtc", body["type"] == "limit" and body["price"] == "590.00" and body["time_in_force"] == "gtc" and "preset_percent_limit" not in body, body)
    open_rows = content(await session.call_tool("get_equity_orders", {"account_number": "5QT11111", "state_group": "open"}))
    check("open orders: only the resting limit order (three pages read)", [o["id"] for o in open_rows] == [limit["id"]], [(o["symbol"], o["state"]) for o in open_rows])
    all_rows = content(await session.call_tool("get_equity_orders", {"account_number": "5QT11111"}))
    check("the order list follows the pages", len(all_rows) == 3, len(all_rows))
    cancel = rh_client.result_to_dict(await session.call_tool("cancel_equity_order", {"account_number": "5QT11111", "order_id": limit["id"]}))
    check("cancel works", not cancel["is_error"] and mock_state()["orders"][-1]["state"] == "cancelled", cancel)
    cancel = rh_client.result_to_dict(await session.call_tool("cancel_equity_order", {"account_number": "5QT11111", "order_id": limit["id"]}))
    check("a second cancel shows Robinhood's own words", cancel["is_error"] and "cannot be cancelled" in cancel["content"][0], cancel)

    posts = mock_state()["count"]["posts"]
    for name, arguments, words in (
        ("a fractional limit order", {"symbol": "SPY", "side": "buy", "type": "limit", "quantity": "0.5", "limit_price": "590"}, "whole shares"),
        ("a market order outside regular hours", {"symbol": "SPY", "side": "buy", "type": "market", "quantity": "1", "market_hours": "extended_hours"}, "limit orders only"),
        ("a limit order without a price", {"symbol": "SPY", "side": "buy", "type": "limit", "quantity": "1"}, "needs a limit price"),
        ("an unknown symbol", {"symbol": "NOPE1", "side": "buy", "type": "limit", "quantity": "1", "limit_price": "5"}, "no stock called"),
        ("a stock that cannot be traded", {"symbol": "DEAD", "side": "buy", "type": "limit", "quantity": "1", "limit_price": "1"}, "cannot be traded"),
    ):
        out = rh_client.result_to_dict(await session.call_tool("place_equity_order", {"account_number": "5QT11111", **arguments}))
        check(f"{name} is refused before anything is sent", out["is_error"] and words in out["content"][0], out["content"])
    check("none of those reached Robinhood", mock_state()["count"]["posts"] == posts)

    signal = orders.parse_signal({"symbol": "SPY", "side": "buy", "qty": 1000}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False)
    check("not enough buying power comes back in plain words", entry["status"] == "failed" and "buying power" in entry["error"].lower() and "note" in entry, entry.get("error"))

    review = content(await session.call_tool("review_equity_order", {"account_number": "5QT11111", "symbol": "SPY", "side": "buy",
                                                                      "type": "market", "quantity": "1000"}))["review"]
    check("review warns about buying power and places nothing", review["order_checks"] and review["order_checks"][0]["type"] == "buying_power", review)

    # ------------------------------------------------------------------ the session does not break
    refreshes = mock_state()["count"]["refreshes"]
    old_access = store.read()["tokens"]["access_token"]
    mock_do("expire")
    folio = rh_client.result_to_dict(await session.call_tool("get_portfolio", {"account_number": "5QT11111"}))
    check("an expired token is renewed and the read carries on", not folio["is_error"], folio)
    check("exactly one renewal was needed", mock_state()["count"]["refreshes"] == refreshes + 1)
    check("the new tokens are on disk", store.read()["tokens"]["access_token"] != old_access)

    mock_do("expire")
    refreshes = mock_state()["count"]["refreshes"]
    many = await asyncio.gather(*(session.call_tool("get_equity_quotes", {"symbols": ["MARA"]}) for _ in range(12)))
    check("twelve reads at once after an expiry all succeed", all(not rh_client.result_to_dict(r)["is_error"] for r in many))
    check("... with a single renewal between them", mock_state()["count"]["refreshes"] == refreshes + 1, mock_state()["count"]["refreshes"] - refreshes)

    mock_do("expire")
    session.login.api.last_ok = 0.0                       # as if the session had been idle
    signal = orders.parse_signal({"symbol": "SOXL", "side": "buy", "qty": 1}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False)
    last = mock_state()["orders"][-1]
    check("an order right after an expiry is still placed", entry.get("placed") is True, entry.get("error"))
    check("... and only once", last["ref_id"] == signal.ref_id and last["sent"] == 1, last["sent"])

    data = store.read()
    data["obtained_at"] = time.time() - 86400 + 3600            # one hour left of the day
    store.write(data)
    refreshes = mock_state()["count"]["refreshes"]
    check("the keep-alive renews hours before the end", await bridge.tokens.refresh_if_expiring(900) is True and mock_state()["count"]["refreshes"] == refreshes + 1)
    check("... and leaves a fresh token alone", await bridge.tokens.refresh_if_expiring(900) is False and mock_state()["count"]["refreshes"] == refreshes + 1)

    mock_do("throttle")
    quotes = rh_client.result_to_dict(await session.call_tool("get_equity_quotes", {"symbols": ["MARA"]}))
    check("a 'slow down' from Robinhood is waited out", not quotes["is_error"] and quotes["content"][0][0]["symbol"] == "MARA", quotes)

    # a dropped connection pool: the next read opens a new one
    await session.login.api.close()
    quotes = rh_client.result_to_dict(await session.call_tool("get_equity_quotes", {"symbols": ["MARA"]}))
    check("a closed connection is reopened by itself", not quotes["is_error"])

    # Robinhood unreachable: the saved login must survive it
    saved = store.path.read_text(encoding="utf-8")
    real_base = rh_login.API_BASE
    rh_login.API_BASE = "http://127.0.0.1:9"       # nothing listens there
    try:
        try:
            await bridge.tokens.force_refresh()
            check("a renewal that cannot reach Robinhood fails softly", False)
        except rh_client.LoginRequired:
            check("a renewal that cannot reach Robinhood fails softly", False, "treated as a dead login")
        except rh_login.RobinhoodError as exc:
            check("a renewal that cannot reach Robinhood fails softly", "Could not reach Robinhood" in str(exc), exc)
        out = rh_client.result_to_dict(await session.call_tool("get_portfolio", {"account_number": "5QT11111"}))
        check("a read that cannot reach Robinhood is an error, not a crash", out["is_error"] and "Could not reach Robinhood" in out["content"][0], out)
    finally:
        rh_login.API_BASE = real_base
    check("the saved login is untouched by the outage", store.path.read_text(encoding="utf-8") == saved)
    out = rh_client.result_to_dict(await session.call_tool("get_portfolio", {"account_number": "5QT11111"}))
    check("and works again when Robinhood is back", not out["is_error"])

    # ------------------------------------------------------------------ options
    contracts = content(await session.call_tool("get_option_instruments", {"chain_symbol": "SPY", "expiration_dates": "2027-01-15",
                                                                           "strike_price": "600.0000", "type": "call", "state": "active"}))
    check("option contract lookup", len(contracts) == 1 and contracts[0]["strike_price"] == "600.0000", contracts)
    signal = orders.parse_signal({"asset": "option", "symbol": "SPY", "side": "buy", "qty": 1, "order_type": "limit", "limit_price": 3.5,
                                  "expiration": "2027-01-15", "strike": 600, "option_type": "call"},
                                 available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False)
    option_body = (mock_state()["option_orders"] or [{}])[-1].get("body", {})
    check("a single-leg option limit order is placed", entry.get("placed") is True and option_body.get("direction") == "debit"
          and option_body.get("price") == "3.50" and option_body["legs"][0]["position_effect"] == "open", entry.get("error") or option_body)
    held = content(await session.call_tool("get_option_positions", {"account_number": "5QT11111", "nonzero": True}))
    check("option positions carry strike, expiry and call/put", held and held[0]["strike_price"] == "600.0000" and held[0]["option_type"] == "call" and held[0]["type"] == "long", held)
    out = rh_client.result_to_dict(await session.call_tool("place_option_order", {"account_number": "5QT11111", "type": "market", "quantity": "1",
                                                                                  "legs": [{"option_id": contracts[0]["id"], "side": "buy", "position_effect": "open"}]}))
    check("an option order without a limit price is refused here", out["is_error"] and "limit price" in out["content"][0], out)

    # ------------------------------------------------------------------ a subscription trades in the account chosen for it
    from app.services import signals
    real_session = signals.market_session_for
    signals.market_session_for = lambda market, now=None: "regular_hours"      # the test must not depend on the clock
    try:
        accounts.add_ticker("SPY", "SPDR S&P 500", "US")
        accounts.add_ticker("MARA", "MARA Holdings", "US")
        sub = accounts.subscribe(user.id, "SPY", 800, "8RA22222")
        check("a subscription remembers its account", accounts.get_subscription(user.id, "SPY")["account"] == "8RA22222")

        async def wait_for(symbol, state):
            for _ in range(40):
                if accounts.get_subscription(user.id, symbol)["state"] == state:
                    return True
                await asyncio.sleep(0.5)
            return False

        result = await bridge.run(signals.trade_for_subscription, app.SIGNAL_CTX, bridge, sub, 501, "buy")
        last = mock_state()["orders"][-1]
        check("the buy signal is placed", result["status"] == "placed" and result["qty"] == 1, result)
        check("... in the subscription's account, not the trading account", last["account_number"] == "8RA22222" and last["symbol"] == "SPY" and last["side"] == "buy", last["account_number"])
        check("the fill is followed in that account", await wait_for("SPY", "long"), accounts.get_subscription(user.id, "SPY"))
        held = content(await session.call_tool("get_equity_positions", {"account_number": "8RA22222", "nonzero": True}))
        mine = content(await session.call_tool("get_equity_positions", {"account_number": "5QT11111", "nonzero": True}))
        check("the shares are in that account only", [p["symbol"] for p in held] == ["SPY"] and "SPY" not in [p["symbol"] for p in mine])
        result = await bridge.run(signals.trade_for_subscription, app.SIGNAL_CTX, bridge, accounts.get_subscription(user.id, "SPY"), 502, "sell")
        last = mock_state()["orders"][-1]
        check("the sell signal sells in the same account", result["status"] == "placed" and last["account_number"] == "8RA22222" and last["side"] == "sell", result)
        check("... and the subscription is flat again with its money", await wait_for("SPY", "flat") and accounts.get_subscription(user.id, "SPY")["trades"] == 1)

        old = accounts.subscribe(user.id, "MARA", 600)              # made before accounts could be chosen
        check("an older subscription has no account yet", accounts.get_subscription(user.id, "MARA")["account"] is None)
        result = await bridge.run(signals.trade_for_subscription, app.SIGNAL_CTX, bridge, old, 503, "buy")
        last = mock_state()["orders"][-1]
        check("it trades in the trading account", result["status"] == "placed" and last["account_number"] == "5QT11111", result)
        check("... and keeps that account from then on", accounts.get_subscription(user.id, "MARA")["account"] == "5QT11111")
        await wait_for("MARA", "long")
        try:
            accounts.set_subscription_account(user.id, "MARA", "8RA22222")
            check("a subscription holding shares cannot change account", False)
        except accounts.AccountError as exc:
            check("a subscription holding shares cannot change account", "no shares are held" in str(exc), exc)
    finally:
        signals.market_session_for = real_session

    # ------------------------------------------------------------------ both connections at the same time
    class FakeAgentic:
        """Stands in for Robinhood's Agentic server: it sees every account, and may trade the bot account only."""

        def __init__(self):
            self.calls, self.orders = [], []

        from contextlib import asynccontextmanager as _acm

        @_acm
        async def use(self):
            yield self

        async def close(self):
            pass

        def saved_tools(self):
            return rh_login.TOOLS

        async def call_tool(self, name, arguments=None):
            arguments = arguments or {}
            self.calls.append((name, arguments))
            if name == "get_accounts":
                return rh_login.LoginResult({"accounts": [
                    {"account_number": "BOT99999", "agentic_allowed": True, "type": "individual", "nickname": "Agentic"},
                    {"account_number": "5QT11111", "agentic_allowed": False, "type": "individual"},
                    {"account_number": "8RA22222", "agentic_allowed": False, "type": "ira_roth"}]})
            if name == "get_portfolio":
                return rh_login.LoginResult([{"account_number": arguments["account_number"], "buying_power": 5000.0, "total_value": 5000.0, "cash": 5000.0}])
            if name == "get_equity_positions":
                return rh_login.LoginResult([])
            if name == "get_equity_quotes":
                raise RuntimeError("the Agentic server is busy")
            if name == "place_equity_order":
                self.orders.append(arguments)
                return rh_login.LoginResult({"order": {"id": f"bot-{len(self.orders)}", "state": "queued", "symbol": arguments["symbol"]}})
            return rh_login.LoginResult(error=f"{name} is not part of this stand-in")

    rh_client.AuthStore().write({"tokens": {"access_token": "agentic-test-token", "refresh_token": "agentic-refresh"},
                                 "client_info": {"client_id": "test"}, "logged_in_at": time.time()})
    fake = FakeAgentic()
    session.agentic = fake
    session.forget()
    app._account_cache.clear()
    check("both connections are connected", rh_both.connected() == ["agentic", "login"] and session.connected() == ["agentic", "login"])
    check("the email + password login was not touched by the Agentic one", rh_login.uses_login(store.read()) and store.path.exists())
    accs = {a["account_number"]: a for a in content(await session.call_tool("get_accounts", {}))}
    check("one account list with the accounts of both", sorted(accs) == ["5QT11111", "8RA22222", "BOT99999"], sorted(accs))
    check("each account says which connection reaches it", accs["BOT99999"]["connection"] == "agentic" and accs["5QT11111"]["connection"] == "login" and accs["8RA22222"]["connection"] == "login")
    check("all three can take orders", all(a["can_trade"] for a in accs.values()) and accs["BOT99999"]["agent_account"] is True)
    check("the trading account stays the same one", [n for n, a in accs.items() if a["agentic_allowed"]] == ["5QT11111"] and await app.resolve_account_number(session) == "5QT11111")
    folio = content(await session.call_tool("get_portfolio", {"account_number": "BOT99999"}))[0]
    check("the bot account is read through the Agentic connection", folio["buying_power"] == 5000.0 and fake.calls[-1][0] == "get_portfolio")
    before = len(fake.calls)
    folio = content(await session.call_tool("get_portfolio", {"account_number": "8RA22222"}))[0]
    check("an ordinary account is read through the email + password connection", folio["buying_power"] == 900 and len(fake.calls) == before, folio)
    quotes = rh_client.result_to_dict(await session.call_tool("get_equity_quotes", {"symbols": ["MARA"]}))
    check("when one connection cannot answer a quote the other does", not quotes["is_error"] and quotes["content"][0][0]["symbol"] == "MARA")
    posts = mock_state()["count"]["posts"]
    signal = orders.parse_signal({"symbol": "SOXL", "side": "buy", "qty": 2}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False, account="BOT99999")
    check("an order for the bot account goes through the Agentic connection", entry.get("placed") is True and len(fake.orders) == 1
          and fake.orders[0]["account_number"] == "BOT99999" and mock_state()["count"]["posts"] == posts, entry.get("error"))
    signal = orders.parse_signal({"symbol": "SOXL", "side": "buy", "qty": 1}, available_assets={"stock", "option"}, enforce_limits=False)
    entry = await app.execute_signal(signal, bridge.tokens, dry_run=False, account="8RA22222")
    check("an order for an ordinary account goes through email + password", entry.get("placed") is True and len(fake.orders) == 1
          and mock_state()["orders"][-1]["account_number"] == "8RA22222", entry.get("error"))
    check("the keep-alive looks after both logins", await bridge.tokens.refresh_if_expiring(900) is False and not bridge.tokens.problems)
    out = rh_client.result_to_dict(await session.call_tool("get_portfolio", {"account_number": "ZZZ00000"}))
    check("an account in neither connection is an error, not a crash", out["is_error"] and "not in any of your connections" in out["content"][0], out)
    rh_client.AuthStore().clear()                       # the Agentic connection is disconnected
    session.forget()
    check("disconnecting one leaves the other working", rh_both.connected() == ["login"]
          and sorted(a["account_number"] for a in content(await session.call_tool("get_accounts", {}))) == ["5QT11111", "8RA22222"])
    session.agentic = rh_client.SharedSession(bridge.tokens.agentic)

    # a login saved by the earlier version (one shared file) is moved to its own file
    legacy_dir = accounts.user_dir() / "legacy-check"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    (legacy_dir / "robinhood_auth.json").write_text(json.dumps({"method": "login", "tokens": {"access_token": "old"}}), encoding="utf-8")
    accounts._split_robinhood_logins(legacy_dir)
    check("an older single-file login is moved to its own file", (legacy_dir / "robinhood_login_auth.json").exists() and not (legacy_dir / "robinhood_auth.json").exists())
    shutil.rmtree(legacy_dir, ignore_errors=True)

    # ------------------------------------------------------------------ a second person, at the same time
    other = accounts.create_user("second@example.com", "password123", "Ana")
    asked = []

    async def as_other():
        accounts.current.set(other)
        accounts.save_settings({"COUNTRY": "US"})

        async def ask(info):
            asked.append(info)
            return MFA_CODE if len(asked) > 1 else "000000"

        await rh_login.connect("mfa@example.com", PASSWORD, ask=ask)
        return rh_login.login_store().read(), app.get_bridge(other)

    other_data, other_bridge = await asyncio.create_task(as_other())
    check("authenticator code: asked, a wrong one refused, the right one accepted",
          len(asked) == 2 and asked[0]["kind"] == "mfa" and asked[0]["via"] == "app" and asked[1]["error"], asked)
    mine = store.read()
    check("two people have two separate logins", other_data["tokens"]["access_token"] != mine["tokens"]["access_token"]
          and other_data["device_token"] != mine["device_token"] and other_data["username"] == "mf•••@example.com")
    check("... and two separate sessions", other_bridge.rh is not session and other_bridge.rh.login.api is not session.login.api)
    still = rh_client.result_to_dict(await session.call_tool("get_accounts", {}))
    check("the first person's session is untouched by the second sign-in", not still["is_error"])

    # ------------------------------------------------------------------ device verification
    third = accounts.create_user("third@example.com", "password123", "Li")

    async def as_third():
        accounts.current.set(third)
        accounts.save_settings({"COUNTRY": "US"})
        codes, steps = [], []

        async def ask(info):
            codes.append(info)
            return "111111" if len(codes) == 1 else SMS_CODE

        await rh_login.connect("sms@example.com", PASSWORD, ask=ask, tell=lambda i: steps.append(i["step"]))
        first = len(codes)
        await rh_login.connect("sms@example.com", PASSWORD, ask=ask)        # same device: no code this time
        return codes, steps, first

    codes, steps, first = await asyncio.create_task(as_third())
    check("a text-message code: wrong one refused with the attempts left, right one accepted",
          first == 2 and codes[0]["kind"] == "code" and codes[0]["via"] == "sms" and "not accepted" in codes[1]["error"] and codes[1]["attempts_left"] == 2, codes)
    check("the steps are reported for the dashboard", steps[:2] == ["signing_in", "verifying"] and "finishing" in steps and steps[-1] == "reading", steps)
    check("a verified device is not asked again", len(codes) == 2, len(codes))

    fourth = accounts.create_user("fourth@example.com", "password123", "Bo")

    async def as_fourth():
        accounts.current.set(fourth)
        accounts.save_settings({"COUNTRY": "US"})
        steps = []

        def tell(info):
            steps.append(info["step"])
            if info["step"] == "approve":
                asyncio.get_running_loop().call_later(1.0, mock_do, "approve")      # the person taps Yes
        await rh_login.connect("prompt@example.com", PASSWORD, ask=no_code, tell=tell)
        return steps, rh_login.uses_login(rh_login.login_store().read())

    steps, connected = await asyncio.create_task(as_fourth())
    check("approve in the Robinhood app: waits, then connects", connected and "approve" in steps, steps)

    # ------------------------------------------------------------------ a login Robinhood ended
    mock_do("revoke")
    try:
        await session.call_tool("get_portfolio", {"account_number": "5QT11111"})
        check("a revoked login asks to log in again", False)
    except rh_client.LoginRequired as exc:
        check("a revoked login asks to log in again", "Log in again" in str(exc), exc)
    check("the dead login is not deleted (the person decides)", store.path.exists())
    try:
        await bridge.tokens.refresh_if_expiring(10 ** 9)
        check("the keep-alive reports it", False)
    except rh_client.LoginRequired:
        check("the keep-alive reports it", True)

    for found in list(app.bridges.values()):
        await found.stop()
    app.bridges.clear()


def _raises(func, kind):
    try:
        func()
    except kind:
        return True
    except Exception:
        return False
    return False


def part_two():
    """The same thing through the dashboard API."""
    shutil.rmtree("storage/data", ignore_errors=True)
    shutil.rmtree("storage/logs", ignore_errors=True)
    base = "http://127.0.0.1:9335"
    headers = {"Host": "127.0.0.1:9335", "Origin": base, "x-profitbridge": "1"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host", "127.0.0.1", "--port", "9335",
                               "--log-level", "warning"], env={**os.environ})
    try:
        client = httpx2.Client(timeout=60, headers=headers)
        for _ in range(60):
            try:
                if client.get(f"{base}/health").status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)

        client.post(f"{base}/api/signup", json={"email": "web@example.com", "password": "password123", "name": "Web"})
        client.post(f"{base}/api/broker/country", json={"country": "US"})
        status = client.get(f"{base}/api/robinhood/status").json()
        check("status: not connected, both ways offered", status["logged_in"] is False and status["method"] == "agentic"
              and status["signin"]["state"] == "idle" and status["signin"]["enabled"] is True, status)

        r = client.post(f"{base}/api/robinhood/signin", json={"username": "", "password": ""})
        check("empty fields are refused", r.status_code == 400)
        r = client.post(f"{base}/api/robinhood/signin", json={"username": "plain@example.com", "password": "nope-nope"})
        check("a wrong password is reported on the page", r.status_code == 200 and r.json()["state"] == "error"
              and "did not accept" in r.json()["error"], r.text[:200])
        check("... and nothing is connected", client.get(f"{base}/api/session").json()["robinhood_connected"] is False)

        # a text-message code, the way the page does it
        r = client.post(f"{base}/api/robinhood/signin", json={"username": "sms@example.com", "password": PASSWORD})
        check("the page is told a code is needed", r.json()["state"] == "code" and r.json()["need"]["via"] == "sms", r.text[:200])
        check("the status route says the same", client.get(f"{base}/api/robinhood/status").json()["signin"]["state"] == "code")
        r = client.post(f"{base}/api/robinhood/signin", json={"username": "sms@example.com", "password": PASSWORD})
        check("a second sign-in cannot start while one is waiting", r.status_code == 409)
        r = client.post(f"{base}/api/robinhood/signin/code", json={"code": "12"})
        check("a code that is too short is refused", r.status_code == 400)
        r = client.post(f"{base}/api/robinhood/signin/code", json={"code": "999999"})
        check("a wrong code asks again", r.json()["state"] == "code" and "not accepted" in (r.json()["need"]["problem"] or ""), r.text[:250])
        r = client.post(f"{base}/api/robinhood/signin/code", json={"code": "654 321"})
        check("the right code connects", r.json()["state"] == "done", r.text[:250])

        status = client.get(f"{base}/api/robinhood/status").json()
        check("status: connected with email and password", status["logged_in"] is True and status["method"] == "login"
              and status["username"] == "sm•••@example.com" and status["has_refresh_token"] is True and not status["login_problem"], status)
        check("status never shows a token or the password", PASSWORD not in json.dumps(status) and "acc-" not in json.dumps(status))
        check("status lists each connection on its own", status["connections"]["login"]["logged_in"] is True
              and status["connections"]["login"]["username"] == "sm•••@example.com" and status["connections"]["agentic"]["logged_in"] is False, status.get("connections"))
        r = client.post(f"{base}/api/robinhood/refresh", json={"which": "agentic"})
        check("a connection that is not there cannot be refreshed", r.status_code in (400, 401), r.text[:200])
        session = client.get(f"{base}/api/session").json()
        check("the session says Robinhood is connected", session["robinhood_connected"] is True and session["broker_connected"] is True)

        r = client.get(f"{base}/api/portfolio?range=1d&refresh=true").json()
        check("the dashboard reads the portfolio", r["connected"] is True and r["live"] and r["live"]["value"] and r["live"]["buying_power"] == 25000.0
              and any(h["symbol"] == "MARA" for h in r["live"]["holdings"]), {k: r.get(k) for k in ("connected", "problem", "error")})
        check("closed trades come from ProfitBridge's own orders", r["trades_source"] == "bridge")
        r = client.get(f"{base}/api/trade/snapshot").json()
        check("the trade desk loads without an error", r.get("tradable") is True and r["trading_account"] == "5QT11111"
              and not r["positions"]["error"] and not r["open_orders"]["error"] and not r["option_positions"]["error"], r.get("detail") or r.get("open_orders"))
        check("every account of the login can take orders", [a["tradable"] for a in r["accounts"]] == [True, True], r.get("accounts"))
        r = client.get(f"{base}/api/trade/quote?symbol=SOXL").json()
        check("quotes on the trade desk", r["quote"]["last"] == 40.0 and r["quote"]["ask"] == 40.01, r.get("quote"))
        r = client.get(f"{base}/api/robinhood/data/positions").json()
        check("the Robinhood page shows positions", r["is_error"] is False and r["account"] == "5QT11111", r)
        r = client.get(f"{base}/api/robinhood/data/approvals").json()
        check("the approvals tab explains itself", r["is_error"] is True and "Agentic" in json.dumps(r["content"]))
        r = client.get(f"{base}/api/tools").json()
        check("the tools list is this connection's own", any(t["name"] == "place_equity_order" for t in r["items"]) and len(r["items"]) < 40, len(r["items"]))
        check("reloading tools needs no network", client.post(f"{base}/api/tools/refresh").json()["count"] == len(r["items"]))

        # ---- the account menu: choose which accounts ProfitBridge shows
        menu = client.get(f"{base}/api/robinhood/accounts").json()
        check("the account menu lists every account, all shown at first", [(a["account_number"], a["shown"], a["trading"]) for a in menu["accounts"]]
              == [("5QT11111", True, True), ("8RA22222", True, False)] and menu["can_choose_trading"] is True, menu)
        menu = client.post(f"{base}/api/robinhood/accounts", json={"shown": ["5QT11111"]}).json()
        check("an account can be switched off", [a["shown"] for a in menu["accounts"]] == [True, False], menu)
        r = client.get(f"{base}/api/trade/snapshot").json()
        check("a hidden account is gone from the trade desk", [a["account_number"] for a in r["accounts"]] == ["5QT11111"], r.get("accounts"))
        check("... and from the account menus of the data tabs", [a["account_number"] for a in client.get(f"{base}/api/trade/accounts").json()["accounts"]] == ["5QT11111"])
        check("a hidden account cannot be opened by its number", client.get(f"{base}/api/trade/snapshot?account=8RA22222").status_code == 400)
        check("... nor its data", client.get(f"{base}/api/robinhood/data/portfolio?account=8RA22222").status_code == 400)
        menu = client.post(f"{base}/api/robinhood/accounts", json={"shown": []}).json()
        check("the trading account cannot be switched off", menu["accounts"][0]["shown"] is True and menu["accounts"][1]["shown"] is False)
        check("the account is still connected at Robinhood (only hidden here)", len(menu["accounts"]) == 2)
        r = client.post(f"{base}/api/robinhood/accounts/trading", json={"account": "NOPE0000"})
        check("an unknown account cannot become the trading account", r.status_code == 400)
        menu = client.post(f"{base}/api/robinhood/accounts/trading", json={"account": "8RA22222"}).json()
        check("another account can be chosen for trading, and is shown again", menu["trading_account"] == "8RA22222"
              and [(a["trading"], a["shown"]) for a in menu["accounts"]] == [(False, True), (True, True)], menu)
        r = client.get(f"{base}/api/portfolio?range=1d&refresh=true").json()
        check("the dashboard follows the chosen trading account", r["live"]["account"] == "8RA22222" and r["live"]["buying_power"] == 900.0, r.get("live"))
        client.post(f"{base}/api/robinhood/accounts/trading", json={"account": "5QT11111"})
        menu = client.post(f"{base}/api/robinhood/accounts", json={"shown": ["5QT11111", "8RA22222"]}).json()
        check("switching everything back on works", all(a["shown"] for a in menu["accounts"]) and menu["trading_account"] == "5QT11111")
        r = client.get(f"{base}/api/trade/snapshot").json()
        check("both accounts are back on the trade desk", len(r["accounts"]) == 2 and r["trading_account"] == "5QT11111")

        # ---- every ticker subscription runs in an account of its own choice
        r = client.post(f"{base}/api/admin/tickers", json={"symbol": "SPY", "market": "US"})
        check("a ticker can be added", r.status_code == 200, r.text[:200])
        auto = client.get(f"{base}/api/auto").json()
        check("the auto page offers both accounts with their own money", auto["can_choose_account"] is True and auto["trading_account"] == "5QT11111"
              and [(a["account_number"], a["available"]) for a in auto["accounts"]] == [("5QT11111", 25000.0), ("8RA22222", 900.0)], auto.get("accounts"))
        r = client.post(f"{base}/api/auto/SPY", json={"action": "subscribe", "amount": 5000, "account": "8RA22222"})
        check("the balance of the chosen account is what counts", r.status_code == 400 and "$900.00" in r.json()["detail"] and "...2222" in r.json()["detail"], r.text[:250])
        r = client.post(f"{base}/api/auto/SPY", json={"action": "subscribe", "amount": 800, "account": "NOPE0000"})
        check("an unknown account is refused", r.status_code == 400 and "cannot be used" in r.json()["detail"], r.text[:200])
        r = client.post(f"{base}/api/auto/SPY", json={"action": "subscribe", "amount": 800, "account": "8RA22222"})
        check("subscribing in the second account works", r.status_code == 200, r.text[:250])
        auto = client.get(f"{base}/api/auto").json()
        row = next(t for t in auto["tickers"] if t["symbol"] == "SPY")
        check("the subscription shows its account", row["subscription"]["account"] == "8RA22222", row["subscription"])
        check("its money is set aside in that account only", [(a["available"], a["reserved"]) for a in auto["accounts"]] == [(25000.0, 0), (100.0, 800.0)], auto["accounts"])
        menu = client.post(f"{base}/api/robinhood/accounts", json={"shown": ["5QT11111"]}).json()
        check("an account a subscription trades in cannot be hidden", menu["accounts"][1]["shown"] is True and menu["accounts"][1]["subscriptions"] == ["SPY"], menu["accounts"][1])
        client.post(f"{base}/api/robinhood/accounts/trading", json={"account": "8RA22222"})
        client.post(f"{base}/api/robinhood/accounts/trading", json={"account": "5QT11111"})
        auto = client.get(f"{base}/api/auto").json()
        check("changing the trading account does not move a subscription", next(t for t in auto["tickers"] if t["symbol"] == "SPY")["subscription"]["account"] == "8RA22222")
        r = client.post(f"{base}/api/auto/SPY", json={"action": "account", "account": "5QT11111"})
        check("a subscription can be moved to another account", r.status_code == 200, r.text[:250])
        auto = client.get(f"{base}/api/auto").json()
        check("... and its money moves with it", [(a["available"], a["reserved"]) for a in auto["accounts"]] == [(24200.0, 800.0), (900.0, 0)], auto["accounts"])
        r = client.post(f"{base}/api/auto/SPY", json={"action": "account", "account": "8RA22222"})
        r = client.post(f"{base}/api/auto/SPY", json={"action": "amount", "amount": 5000})
        check("a new size is checked against the subscription's own account", r.status_code == 400 and "...2222" in r.json()["detail"], r.text[:250])
        r = client.post(f"{base}/api/auto/SPY", json={"action": "unsubscribe"})
        check("unsubscribing frees the account again", r.status_code == 200 and client.get(f"{base}/api/robinhood/accounts").json()["accounts"][1]["subscriptions"] == [])
        client.post(f"{base}/api/robinhood/accounts", json={"shown": ["5QT11111", "8RA22222"]})

        r = client.post(f"{base}/api/test-order", json={"payload": {"symbol": "SOXL", "side": "buy", "qty": 1}})
        check("a dry-run test order passes", r.json().get("status") == "dry_run", r.text[:250])
        r = client.post(f"{base}/api/test-order", json={"payload": {"symbol": "SOXL", "side": "buy", "qty": 1}, "live": True,
                                                        "confirm": "PLACE", "manual": True})
        check("a live order from the trade desk is placed", r.json().get("placed") is True, r.text[:300])
        r = client.post(f"{base}/api/trade/review", json={"payload": {"symbol": "SPY", "side": "buy", "qty": 1}})
        check("Review works without Robinhood's preview", r.status_code == 200 and r.json()["result"]["is_error"] is False, r.text[:300])
        filled = False
        for _ in range(20):                         # the tracker follows the order to its fill
            time.sleep(0.5)
            rows = client.get(f"{base}/api/orders").json()
            items = rows.get("items") or rows.get("orders") or []
            if any(i.get("status") == "filled" for i in items):
                filled = True
                break
        check("the order tracker sees the fill", filled)
        r = client.post(f"{base}/api/robinhood/refresh")
        check("Refresh token on the page renews the login", r.status_code == 200 and r.json()["logged_in"] is True, r.text[:200])

        # the server restarts: the login is still there and still used
        server.terminate()
        server.wait(timeout=15)
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "bootstrap.application:app", "--host", "127.0.0.1", "--port", "9335",
                                   "--log-level", "warning"], env={**os.environ})
        for _ in range(60):
            try:
                if client.get(f"{base}/health").status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        r = client.get(f"{base}/api/portfolio?range=1d&refresh=true").json()
        check("after a restart the connection is simply still there", r["connected"] is True and r["live"]["buying_power"] is not None, r.get("problem"))

        # log in again with the approve-in-app flow, cancel, then let it finish
        r = client.post(f"{base}/api/robinhood/signin", json={"username": "prompt@example.com", "password": PASSWORD})
        check("the page is told to approve in the app", r.json()["state"] == "approve", r.text[:200])
        r = client.post(f"{base}/api/robinhood/signin/cancel")
        check("cancel stops the sign-in", r.json()["state"] == "idle")
        check("... and the working login is still used", client.get(f"{base}/api/robinhood/status").json()["username"] == "sm•••@example.com")
        r = client.post(f"{base}/api/robinhood/signin", json={"username": "prompt@example.com", "password": PASSWORD})
        mock_do("approve")
        state = r.json()
        for _ in range(40):
            if state["state"] in ("done", "error"):
                break
            time.sleep(0.5)
            state = client.get(f"{base}/api/robinhood/status").json()["signin"]
        check("after the tap in the app it connects by itself", state["state"] == "done", state)
        check("the new login replaced the old one", client.get(f"{base}/api/robinhood/status").json()["username"] == "pr•••@example.com")

        # both connections side by side: an Agentic login file appears next to the email + password one
        user_dir = next((ROOT / "storage/data/users").iterdir())
        (user_dir / "robinhood_auth.json").write_text(json.dumps({"tokens": {"access_token": "agentic-test-token", "refresh_token": "x"},
                                                                  "client_info": {"client_id": "test"}, "logged_in_at": time.time()}), encoding="utf-8")
        status = client.get(f"{base}/api/robinhood/status").json()
        check("status: both connected", status["method"] == "both" and status["connections"]["agentic"]["logged_in"] is True
              and status["connections"]["login"]["logged_in"] is True, status.get("method"))
        r = client.get(f"{base}/api/portfolio?range=1d&refresh=true").json()
        check("the dashboard keeps working while the Agentic server cannot be reached", r["connected"] is True and r["live"]["buying_power"] is not None, r.get("problem") or r.get("error"))
        r = client.post(f"{base}/api/robinhood/logout", json={"confirm": "DISCONNECT", "which": "agentic"})
        check("one connection can be disconnected on its own", r.status_code == 200 and r.json()["method"] == "login" and r.json()["logged_in"] is True, r.text[:200])
        check("... and its file is gone, the other one is not", not (user_dir / "robinhood_auth.json").exists() and (user_dir / "robinhood_login_auth.json").exists())
        r = client.get(f"{base}/api/trade/snapshot").json()
        check("the remaining connection still trades", r.get("tradable") is True and r["trading_account"] == "5QT11111", r.get("detail"))

        # disconnect
        revoked = mock_state()["count"]["revoked"]
        r = client.post(f"{base}/api/robinhood/logout", json={"confirm": "DISCONNECT"})
        check("disconnect works", r.status_code == 200 and r.json()["logged_in"] is False and r.json()["method"] == "agentic", r.text[:200])
        check("disconnect ends the session at Robinhood too", mock_state()["count"]["revoked"] >= revoked + 1)
        check("the session agrees", client.get(f"{base}/api/session").json()["robinhood_connected"] is False)
        r = client.get(f"{base}/api/portfolio?range=1d").json()
        check("the dashboard says Robinhood is not connected", r["connected"] is False)

        # too many attempts
        codes = []
        for _ in range(6):
            codes.append(client.post(f"{base}/api/robinhood/signin", json={"username": "plain@example.com", "password": "bad-bad-bad"}).status_code)
        check("sign-in attempts are limited per person", 429 in codes, codes)

        log_text = (ROOT / "storage/logs/bridge.log").read_text(encoding="utf-8", errors="replace")
        check("the password never reaches the log", PASSWORD not in log_text and "bad-bad-bad" not in log_text)
        check("no token reaches the log", "acc-" not in log_text and "ref-" not in log_text)
        check("the sign-ins are in the log", "Robinhood connected with email and password" in log_text)
        files = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "storage/data").rglob("*.json"))
        check("the password is in no file", PASSWORD not in files)
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except Exception:
            server.kill()


try:
    asyncio.run(part_one())
    part_two()
finally:
    if mock_proc is not None:
        mock_proc.terminate()

print(f"\n{len(ok)} passed, {len(bad)} failed")
if bad:
    print("FAILED:", *bad, sep="\n  ")
sys.exit(1 if bad else 0)
