"""
Helper commands. They work for one account: the administrator by default, or
the account named with --user EMAIL (put it before the command).

On Windows type manage.bat; everywhere else python artisan.py.

  manage.bat users            list the accounts
  manage.bat --user ali@example.com status

  manage.bat country US       trade through Robinhood (United States)
  manage.bat country IN       trade through Groww (India)

  manage.bat login            one-time Robinhood login (opens your browser)
  manage.bat login --manual   login on a server with no browser (paste the URL back)
  manage.bat groww --api-key K --api-secret S        connect Groww (approve daily on Groww)
  manage.bat groww --api-key K --totp-secret BASE32  connect Groww (TOTP, no daily step)
  manage.bat status           is the login OK? when does the token expire?
  manage.bat accounts         your broker accounts (which one the agent can trade)
  manage.bat tools            your broker's tools (Robinhood: saved to storage/data/tools.json)
  manage.bat show TOOL        full details + argument schema of one tool
  manage.bat call TOOL '{}'   run one tool (read-only tools run directly, others ask first)
  manage.bat test --symbol AAPL --side buy --qty 1          dry run through orders.json
  manage.bat test --symbol AAPL --side buy --qty 1 --live   REAL order (asks first)
  manage.bat logout           delete the saved login

The third Groww flow (pasting a ready-made access token) is on the Groww page in the
dashboard only, because the token has to be copied from Groww by hand every morning.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time

from app.models import accounts
from app import brokers
import config
from app.brokers import groww as groww_client
from app.services import orders
from app.brokers import robinhood as rh_client
from app.brokers import robinhood_both as rh_both
from app.brokers import robinhood_login as rh_login
from app.brokers.robinhood import LoginRequired, TokenManager


GROWW_MODE_LABELS = {
    "token": "a pasted access token (paste a new one each day after 6:00 AM IST)",
    "approval": "API key + secret (approve the key daily on Groww)",
    "totp": "API key + TOTP (renews by itself)",
}


def _groww() -> bool:
    return brokers.broker() == brokers.GROWW


def _rh_by_login() -> bool:
    """Robinhood connected with email and password only (no Agentic connection next to it)."""
    return not _groww() and rh_both.connected() == [rh_both.LOGIN]


def _tokens():
    """The token manager of this account's broker."""
    if _groww():
        return groww_client.GrowwTokens()
    return rh_both.BothTokens()         # Robinhood: one or both connections


def _session():
    """A private session to the account's broker. Close it when you are done."""
    if _groww():
        return groww_client.GrowwSession(groww_client.GrowwTokens())
    return rh_both.BothSession(rh_both.BothTokens())      # routes each call to the right connection


async def _call_tool(name: str, arguments: dict) -> dict:
    session = _session()
    try:
        return rh_client.result_to_dict(await session.call_tool(name, arguments))
    finally:
        await session.close()


async def _tool_list() -> list:
    if _groww():
        return groww_client.TOOLS
    if _rh_by_login():
        return rh_login.TOOLS
    return await rh_client.list_tools(TokenManager())


def _saved_tools() -> list:
    if _groww():
        return groww_client.TOOLS
    return rh_login.TOOLS if _rh_by_login() else rh_client.load_saved_tools()


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def _confirm(question: str) -> bool:
    answer = input(f"{question}\nType YES to continue: ").strip()
    return answer == "YES"


def _short(text: str | None, width: int = 90) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= width else text[: width - 3] + "..."


# ----------------------------------------------------------------------------- commands
async def cmd_country(args) -> int:
    code = brokers.clean_country(args.country)
    accounts.save_settings({"COUNTRY": code})
    info = brokers.info()
    print(f"Country set to {info['label']}. Orders go through {info['broker_label']}, money is shown in {info['currency']}.")
    if not accounts.broker_file().exists():
        print("Next: " + ("python manage.py groww --api-key ... --api-secret ..." if code == "IN" else "python manage.py login"))
    return 0


async def cmd_groww(args) -> int:
    if not _groww():
        accounts.save_settings({"COUNTRY": "IN"})
        print("Country set to India (Groww).")
    mode = "totp" if args.totp_secret else "approval"
    try:
        info = await groww_client.connect(mode=mode, api_key=args.api_key, api_secret=args.api_secret or "",
                                          totp_secret=args.totp_secret or "", exchange=args.exchange, product=args.product)
    except (groww_client.GrowwError, LoginRequired) as exc:
        print(f"Could not connect Groww: {exc}")
        return 1
    print(f"Groww connected ({info['mode']} flow). Orders use {info['exchange']} / {info['product']} in the CASH segment.")
    print("Next:  python manage.py status")
    return 0


async def cmd_login(args) -> int:
    if _groww():
        print("This account trades through Groww. Use:  python manage.py groww --api-key ... --api-secret ...")
        return 1
    print(f"Connecting to {config.ROBINHOOD_MCP_URL} ...")
    try:
        tools = await rh_client.login(manual=args.manual, open_browser=not args.no_browser)
    except (EOFError, KeyboardInterrupt):
        print("\nLogin cancelled.")
        return 1
    except BaseException as exc:  # SDK errors arrive wrapped in exception groups
        leaf = exc
        while getattr(leaf, "exceptions", None):
            leaf = leaf.exceptions[0]
        if isinstance(leaf, (EOFError, KeyboardInterrupt)):
            print("\nLogin cancelled.")
            return 1
        if isinstance(leaf, OSError) and getattr(leaf, "errno", None) in (98, 48, 10048):
            print(f"\nPort {config.OAUTH_CALLBACK_PORT} is busy. Close the other program or set OAUTH_CALLBACK_PORT in .env.")
            return 1
        print(f"\nLogin failed: {type(leaf).__name__}: {leaf}")
        print("Try again, or use:  python manage.py login --manual")
        return 1
    print(f"\nLogged in. Robinhood offers {len(tools)} tools (saved to data/tools.json).")
    print("Next:  python manage.py tools")
    return 0


async def cmd_signin(args) -> int:
    """Robinhood, the second way: email and password. The password is typed here, used once
    and not saved; codes Robinhood asks for are typed here too."""
    import getpass

    if _groww():
        accounts.save_settings({"COUNTRY": "US"})
        print("Country set to United States (Robinhood).")
    username = args.username or input("Robinhood email: ").strip()
    password = getpass.getpass("Robinhood password (not shown, not saved): ")

    async def ask(info: dict) -> str:
        if info.get("error"):
            print(info["error"])
        where = {"sms": "sent by text message", "email": "sent by email", "app": "from your authenticator app"}
        return await asyncio.to_thread(input, f"Code {where.get(info.get('via'), 'from Robinhood')}: ")

    def tell(info: dict) -> None:
        if info.get("step") == "approve":
            print("Open the Robinhood app on your phone and approve this sign-in. Waiting...")

    try:
        info = await rh_login.connect(username, password, ask=ask, tell=tell, mfa_code=args.mfa_code or "")
    except (EOFError, KeyboardInterrupt):
        print("\nSign-in cancelled.")
        return 1
    except (rh_login.RobinhoodError, LoginRequired) as exc:
        print(f"Could not connect Robinhood: {exc}")
        return 1
    print(f"Robinhood connected with email and password ({info['username']}).")
    print("If the bridge is running, restart it so it uses this login.  Next:  python manage.py status")
    return 0


async def _rh_login_status() -> int:
    store = rh_login.login_store()
    data = store.read()
    tokens = rh_login.LoginTokens(store)
    try:
        await tokens.get_access_token()
    except (LoginRequired, rh_login.RobinhoodError) as exc:
        print(exc)
        return 1
    expires_at = store.expires_at()
    left = "unknown" if expires_at is None else f"{int((expires_at - time.time()) / 60)} minutes"
    print(f"Logged in with email and password ({data.get('username') or 'Robinhood'}). Access token valid for: {left}")
    print(f"Renews by itself: {'yes' if (data.get('tokens') or {}).get('refresh_token') else 'NO (sign in again when it expires)'}")
    print(f"Mode: {'DRY RUN' if config.DRY_RUN else 'LIVE'}  |  MAX_QTY={config.MAX_QTY}")
    session = rh_login.LoginSession(tokens)
    try:
        result = rh_client.result_to_dict(await session.call_tool("get_accounts", {}))
    finally:
        await session.close()
    if result["is_error"]:
        print(f"Robinhood answered with an error: {result['content']}")
        return 1
    print(f"Robinhood connection OK ({len(result['content'][0])} account(s), {len(rh_login.TOOLS)} tools).")
    return 0


async def cmd_status(_args) -> int:
    if _groww():
        return await _groww_status()
    if _rh_by_login():
        return await _rh_login_status()
    if rh_both.LOGIN in rh_both.connected():       # both connections: report each
        await _rh_login_status()
        print("--- Robinhood Agentic ---")
    store = rh_client.AuthStore()
    data = store.read()
    if not (data.get("tokens") or {}).get("access_token"):
        print("Not logged in.  Run:  python manage.py login   (or:  python manage.py signin)")
        return 1
    tokens = TokenManager(store)
    try:
        await tokens.get_access_token()  # refreshes if close to expiry
    except LoginRequired as exc:
        print(exc)
        return 1
    expires_at = store.expires_at()
    left = "unknown" if expires_at is None else f"{int((expires_at - time.time()) / 60)} minutes"
    print(f"Logged in. Access token valid for: {left}")
    print(f"Refresh token saved: {'yes' if data['tokens'].get('refresh_token') else 'NO (you will need to log in again when it expires)'}")
    print(f"Mode: {'DRY RUN' if config.DRY_RUN else 'LIVE'}  |  MAX_QTY={config.MAX_QTY}")
    try:
        tools = await rh_client.list_tools(tokens)
        print(f"Robinhood connection OK ({len(tools)} tools).")
    except LoginRequired as exc:
        print(exc)
        return 1
    return 0


async def _groww_status() -> int:
    store = groww_client.AuthStore()
    data = store.read()
    if not groww_client.connected(data):
        print("Groww is not connected.  Run:  manage.bat groww --api-key ... --api-secret ...")
        print("                    or connect it on the Groww page in the dashboard.")
        return 1
    try:
        await groww_client.GrowwTokens(store).get_access_token()
    except (LoginRequired, groww_client.GrowwError) as exc:
        print(exc)
        return 1
    expires_at = store.expires_at()
    left = "unknown" if expires_at is None else f"{int((expires_at - time.time()) / 60)} minutes"
    print(f"Groww connected. Access token valid for: {left}")
    print(f"Sign-in: {GROWW_MODE_LABELS.get(data.get('mode') or 'approval', 'API key + secret')}")
    print(f"Orders use: {data.get('exchange', 'NSE')} / {data.get('product', 'CNC')} / CASH")
    print(f"Mode: {'DRY RUN' if config.DRY_RUN else 'LIVE'}  |  MAX_QTY={config.MAX_QTY}")
    result = await _call_tool("get_portfolio", {})
    if result["is_error"]:
        print(f"Groww connection problem: {result['content']}")
        return 1
    print("Groww connection OK.")
    return 0


async def cmd_accounts(_args) -> int:
    from bootstrap import application as app

    result = await _call_tool("get_accounts", {})
    if result["is_error"]:
        _print_json(result)
        return 1
    rows = []
    for item in app._walk_dicts([result.get("content"), result.get("structured")]):
        if item.get("account_number") and item["account_number"] not in [r["account_number"] for r in rows]:
            rows.append(item)
    if not rows:
        _print_json(result)
        return 0
    print(f"{'ACCOUNT':<16} {'AGENT CAN TRADE':<16} {'TYPE':<12} OPTIONS LEVEL")
    for row in rows:
        print(f"{str(row.get('account_number')):<16} {'YES' if app._truthy(row.get('agentic_allowed')) else 'no':<16} "
              f"{str(row.get('type') or row.get('brokerage_account_type') or ''):<12} {row.get('option_level') or '-'}")
    if not _groww():
        print("\nThe bridge trades the account marked YES. To fix it, add to .env:  ROBINHOOD_ACCOUNT_NUMBER=...")
    return 0


async def cmd_tools(args) -> int:
    tools = await _tool_list()
    if args.json:
        _print_json(tools)
        return 0
    where = "built in to groww_client.py" if _groww() else "full details in data/tools.json"
    print(f"{len(tools)} tools ({where})\n")
    for tool in tools:
        read_only = tool.get("annotations", {}).get("readOnlyHint")
        tag = "read " if read_only else "WRITE" if read_only is False else "  ?  "
        props = list((tool.get("input_schema") or {}).get("properties", {}).keys())
        print(f"[{tag}] {tool['name']}")
        print(f"        {_short(tool.get('description'))}")
        if props:
            print(f"        args: {', '.join(props)}")
    print("\nOrder tools usually say WRITE. Look at one with:  python manage.py show TOOL_NAME")
    return 0


async def cmd_show(args) -> int:
    tools = _saved_tools() or await _tool_list()
    tool = orders.find_tool(tools, args.tool)
    if not tool:
        print(f"No tool named {args.tool!r}. Run:  python manage.py tools")
        return 1
    _print_json(tool)
    return 0


async def cmd_call(args) -> int:
    try:
        arguments = json.loads(args.arguments or "{}")
    except ValueError as exc:
        print(f"Arguments must be JSON: {exc}")
        return 1
    tools = _saved_tools() or await _tool_list()
    tool = orders.find_tool(tools, args.tool)
    if not tool:
        print(f"No tool named {args.tool!r}. Run:  python manage.py tools")
        return 1
    problems = orders.validate_args(tool.get("input_schema"), arguments)
    if problems:
        print("These arguments do not match the tool's schema:")
        for p in problems:
            print("  -", p)
        return 1
    if not tool.get("annotations", {}).get("readOnlyHint"):
        if not _confirm(f"'{args.tool}' is not marked read-only and may place or change orders.\nArguments: {json.dumps(arguments)}"):
            print("Cancelled.")
            return 1
    _print_json(await _call_tool(args.tool, arguments))
    return 0


async def cmd_test(args) -> int:
    import app  # same engine the webhook uses

    payload = {
        "asset": args.asset,
        "symbol": args.symbol,
        "side": args.side,
        "qty": args.qty,
        "order_type": args.order_type,
        "limit_price": args.limit_price,
        "stop_price": args.stop_price,
        "price": args.price,
    }
    for item in args.field or []:
        key, _, value = item.partition("=")
        payload[key.strip()] = value.strip()

    try:
        templates = orders.load_templates()
        signal = orders.parse_signal({k: v for k, v in payload.items() if v is not None}, available_assets=set(templates))
    except (orders.SignalError, orders.TemplateError) as exc:
        print(f"Rejected: {exc}")
        return 1

    print(f"Signal: {signal.summary()}")
    if args.live:
        if not _confirm(f"\nThis sends a REAL order to {brokers.broker_label()}:  {signal.summary()}"):
            print("Cancelled.")
            return 1
    entry = await app.execute_signal(signal, _tokens(), dry_run=not args.live)
    app.journal(entry, source="cli", live=args.live)
    _print_json({k: v for k, v in entry.items() if k != "signal"})
    return 0 if entry.get("placed") or entry.get("status") == "dry_run" else 1


async def cmd_logout(_args) -> int:
    if _groww():
        groww_client.AuthStore().clear()
        print("Saved Groww API key deleted. (You can also delete the key itself on the Groww Cloud API keys page.)")
        return 0
    if rh_both.LOGIN in rh_both.connected():
        await rh_login.revoke(rh_login.login_store())
        rh_login.login_store().clear()
        print("Saved Robinhood email + password login deleted and the session ended at Robinhood.")
        if rh_both.AGENTIC not in rh_both.connected():
            return 0
    rh_client.AuthStore().clear()
    print("Saved Robinhood login deleted. (To fully revoke, remove the agent in the Robinhood app.)")
    return 0


# ----------------------------------------------------------------------------- main
async def cmd_users(args) -> int:
    rows = accounts.list_users()
    if not rows:
        print("No accounts yet. Start the app (start.bat) and create the first account in the dashboard.")
        return 0
    for row in rows:
        flags = ", ".join(f for f, on in (("administrator", row["is_admin"]), ("turned off", row["disabled"]),
                                          (f"{row['broker_label']} connected", row["broker_connected"])) if on)
        print(f"{row['id']:>3}  {row['email']:<40} {row['country']:<4} {row['broker_label']:<10} {flags}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ProfitBridge helper")
    parser.add_argument("--user", help="email of the account to work with (default: the administrator)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("users", help="list the accounts").set_defaults(func=cmd_users)

    p = sub.add_parser("country", help="choose United States (Robinhood) or India (Groww)")
    p.add_argument("country", help="US or IN")
    p.set_defaults(func=cmd_country)

    p = sub.add_parser("groww", help="connect Groww with an API key")
    p.add_argument("--api-key", required=True)
    p.add_argument("--api-secret", help="the secret that belongs to the key (approve the key daily on Groww)")
    p.add_argument("--totp-secret", help="base32 TOTP secret instead of the API secret (no daily approval)")
    p.add_argument("--exchange", default="NSE", choices=["NSE", "BSE"])
    p.add_argument("--product", default="CNC", choices=["CNC", "MIS", "NRML"])
    p.set_defaults(func=cmd_groww)

    p = sub.add_parser("login", help="one-time Robinhood login")
    p.add_argument("--manual", action="store_true", help="paste the redirected URL instead of a local listener")
    p.add_argument("--no-browser", action="store_true", help="only print the link, do not open a browser")
    p.set_defaults(func=cmd_login)

    p = sub.add_parser("signin", help="connect Robinhood with email and password (the second way)")
    p.add_argument("--username", help="Robinhood email (asked for when left out)")
    p.add_argument("--mfa-code", help="current authenticator code, if you already know Robinhood will ask")
    p.set_defaults(func=cmd_signin)

    sub.add_parser("status", help="check login and connection").set_defaults(func=cmd_status)
    sub.add_parser("accounts", help="list your broker accounts").set_defaults(func=cmd_accounts)

    p = sub.add_parser("tools", help="list your broker's tools")
    p.add_argument("--json", action="store_true", help="print the full JSON")
    p.set_defaults(func=cmd_tools)

    p = sub.add_parser("show", help="show one tool's schema")
    p.add_argument("tool")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("call", help="call one tool directly")
    p.add_argument("tool")
    p.add_argument("arguments", nargs="?", default="{}", help="JSON object, e.g. '{\"symbol\":\"AAPL\"}'")
    p.set_defaults(func=cmd_call)

    p = sub.add_parser("test", help="send a test signal through orders.json")
    p.add_argument("--asset", default="stock")
    p.add_argument("--symbol", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--qty", required=True, type=float)
    p.add_argument("--order-type", default="market")
    p.add_argument("--limit-price", type=float)
    p.add_argument("--stop-price", type=float)
    p.add_argument("--price", type=float, help="current price, only for the MAX_ORDER_USD check")
    p.add_argument("--field", action="append",
                   help="extra alert value, e.g. --field expiration=2026-12-18 --field strike=600 --field option_type=call")
    p.add_argument("--live", action="store_true", help="REALLY send the order (asks for YES)")
    p.set_defaults(func=cmd_test)

    sub.add_parser("logout", help="delete saved login").set_defaults(func=cmd_logout)

    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # The SDK logs a full traceback on any login problem; we print a short message instead.
    logging.getLogger("mcp.client.auth").setLevel(logging.CRITICAL)
    if args.func is not cmd_users:
        user = accounts.find_by_email(args.user) if args.user else accounts.first_admin()
        if user is None:
            print(f"No account with the email {args.user}." if args.user
                  else "No account yet. Start the app (start.bat) and create the first account in the dashboard.")
            return 1
        accounts.current.set(user)
        print(f"Account: {user.email}")
    try:
        return asyncio.run(args.func(args))
    except LoginRequired as exc:
        print(exc)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
