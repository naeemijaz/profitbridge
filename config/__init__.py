"""
Settings for ProfitBridge.

Two kinds of settings:

- server settings (port, public address, tunnel ...) come from the .env file and are the
  same for everybody. Only an administrator can change them.
- personal settings (dry run, pause, limits, trading account, webhook secret) belong to
  one account and are stored with that account. Code reads them the usual way
  (config.DRY_RUN, config.MAX_QTY ...) and gets the values of the user it is working for.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# config/__init__.py lives one level below the project root.
CONFIG_DIR = Path(__file__).resolve().parent
BASE_DIR = CONFIG_DIR.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    value = os.getenv(name, "").strip()
    return float(value) if value else default


def _int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    return int(value) if value else default


def _list(name: str) -> list[str]:
    value = os.getenv(name, "")
    return [item.strip().upper() for item in value.split(",") if item.strip()]


# ---------------------------------------------------------------- Groww (India)
GROWW_API_BASE = (os.getenv("GROWW_API_BASE", "https://api.groww.in").strip() or "https://api.groww.in").rstrip("/")

# ---------------------------------------------------------------- Robinhood (United States)
ROBINHOOD_MCP_URL = os.getenv("ROBINHOOD_MCP_URL", "https://agent.robinhood.com/mcp/trading").strip()
OAUTH_SCOPE = os.getenv("OAUTH_SCOPE", "internal").strip()
OAUTH_CLIENT_NAME = os.getenv("OAUTH_CLIENT_NAME", "ProfitBridge").strip()
OAUTH_CALLBACK_PORT = _int("OAUTH_CALLBACK_PORT", 8765)
# Where Robinhood sends the browser back after the person approves.
# The local catcher (used on a PC, and by the command-line login):
OAUTH_LOOPBACK_REDIRECT_URI = f"http://127.0.0.1:{OAUTH_CALLBACK_PORT}/callback"
# Empty = the local catcher. Robinhood's Agentic Trading only accepts 127.0.0.1 for this kind of
# app (tested 2026-12-03: https://profitbridge.ai/oauth/robinhood/callback ends on robinhood.com/oauth/error),
# so on a hosted install the person pastes the 127.0.0.1 address into the Connect page.
# Set it to https://<domain>/oauth/robinhood/callback only if Robinhood starts allowing that.
OAUTH_REDIRECT_URI = os.getenv("OAUTH_REDIRECT_URI", "").strip()
ROBINHOOD_CALLBACK_PATH = "/oauth/robinhood/callback"

# ---------------------------------------------------------------- webhook
HOST = os.getenv("HOST", "127.0.0.1").strip()
PORT = _int("PORT", 8000)

# Only accept requests from TradingView's published webhook IPs.
ONLY_TRADINGVIEW_IPS = _bool("ONLY_TRADINGVIEW_IPS", False)
# Set true when running behind Cloudflare Tunnel / ngrok / nginx so the real
# client IP is read from the forwarding header.
BEHIND_PROXY = _bool("BEHIND_PROXY", True)
TRADINGVIEW_IPS = {"52.89.214.238", "34.212.75.30", "54.218.53.128", "52.32.178.7"}
# Your public address (e.g. the Cloudflare Tunnel URL). Only used to show the
# webhook URL and alert messages in the dashboard.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")



def oauth_redirect_uri() -> str:
    """The return address the dashboard's Robinhood sign-in uses (read at call time, so a
    PUBLIC_URL changed in the dashboard takes effect without a restart)."""
    return OAUTH_REDIRECT_URI or OAUTH_LOOPBACK_REDIRECT_URI


# How much is written to storage/logs/bridge.log and the Logs page.
# INFO is the normal level. DEBUG adds every single call made to a broker.
LOG_LEVEL = (os.getenv("LOG_LEVEL", "INFO").strip() or "INFO").upper()

# ---------------------------------------------------------------- dashboard
# The dashboard opens only on this PC (http://127.0.0.1:PORT). Requests that come
# through the tunnel / internet are refused unless DASHBOARD_REMOTE=true.
DASHBOARD_REMOTE = _bool("DASHBOARD_REMOTE", False)
# Anyone can create an account on the sign-up page. false = only existing accounts can sign in.
ALLOW_SIGNUP = _bool("ALLOW_SIGNUP", True)
# Open the dashboard in the browser when the bridge starts.
OPEN_DASHBOARD = _bool("OPEN_DASHBOARD", True)

# Start the Cloudflare quick tunnel together with the bridge.
TUNNEL_AUTOSTART = _bool("TUNNEL_AUTOSTART", False)

# ---------------------------------------------------------------- personal settings (one set per account)
# python attribute -> (name, default). Read through __getattr__ below.
USER_SETTINGS: dict[str, tuple[str, Any]] = {
    "DRY_RUN": ("DRY_RUN", True),                     # true: everything runs except the real order call
    "TRADING_PAUSED": ("TRADING_PAUSED", False),      # true: alerts are recorded but ignored
    "COUNTRY": ("COUNTRY", "US"),                     # US -> Robinhood, IN -> Groww
    "MAX_QTY": ("MAX_QTY", 1.0),                      # largest share / contract count per order
    "MAX_ORDER_USD": ("MAX_ORDER_USD", 0.0),          # largest order value in the account currency; 0 = off
    "ALLOWED_SYMBOLS": ("ALLOWED_SYMBOLS", []),       # empty = any symbol
    "COOLDOWN_SECONDS": ("COOLDOWN_SECONDS", 5),      # same symbol + side ignored inside this window
    "MAX_ORDERS_PER_DAY": ("MAX_ORDERS_PER_DAY", 20),  # 0 = no limit
    "ACCOUNT_NUMBER": ("ROBINHOOD_ACCOUNT_NUMBER", ""),  # empty = the one account the agent may trade
}


def __getattr__(name: str) -> Any:
    """Personal settings of the user the code is working for (safe defaults when there is none)."""
    if name == "WEBHOOK_SECRET":
        from app.models import accounts
        return accounts.webhook_secret() if accounts.current.get() else ""
    if name in USER_SETTINGS:
        from app.models import accounts
        key, default = USER_SETTINGS[name]
        if accounts.current.get() is None:
            return default
        return accounts.settings().get(key, default)
    raise AttributeError(f"module 'config' has no attribute {name!r}")


def legacy_user_settings() -> dict[str, Any]:
    """Personal settings found in an old single-user .env (given to the first account)."""
    found: dict[str, Any] = {}
    for _, (key, _default) in USER_SETTINGS.items():
        raw = os.getenv(key)
        if raw is None or raw.strip() == "":
            continue
        try:
            found[key] = _convert(key, EDITABLE[key][1], raw)[0]
        except SettingsError:
            pass
    return found


def legacy_webhook_secret() -> str:
    secret = os.getenv("WEBHOOK_SECRET", "").strip()
    return secret if len(secret) >= 16 and not secret.lower().startswith("change") else ""


# ---------------------------------------------------------------- files and folders
#   storage/data   databases, broker logins, the saved tool list   (never in version control)
#   storage/logs   bridge.log and orders.jsonl
#   config/        orders.json and this file
#   public/        everything the browser downloads
STORAGE_DIR = BASE_DIR / "storage"
DATA_DIR = STORAGE_DIR / "data"
LOG_DIR = STORAGE_DIR / "logs"
PUBLIC_DIR = BASE_DIR / "public"
TOOLS_FILE = DATA_DIR / "tools.json"
ORDERS_FILE = CONFIG_DIR / "orders.json"
JOURNAL_FILE = LOG_DIR / "orders.jsonl"

DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


def _move_old_storage() -> None:
    """Installs from before the folders were tidied kept data/ and logs/ in the project root.

    They are moved into storage/ once, on the first start after the update, while nothing
    has opened a database yet. A file that already exists in the new place is left alone,
    and anything that cannot be moved stays where it is instead of being lost.
    """
    import shutil

    for old_name, new_dir in (("data", DATA_DIR), ("logs", LOG_DIR)):
        old_dir = BASE_DIR / old_name
        if not old_dir.is_dir() or old_dir == new_dir:
            continue
        moved = 0
        for source in sorted(old_dir.rglob("*")):
            if source.is_dir():
                continue
            target = new_dir / source.relative_to(old_dir)
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(source), str(target))
                moved += 1
            except OSError:
                pass            # in use by another copy of the bridge: leave it where it is
        for folder in sorted((p for p in old_dir.rglob("*") if p.is_dir()), reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass
        try:
            old_dir.rmdir()
        except OSError:
            pass
        if moved:
            print(f"Moved {moved} file(s) from {old_name}/ to storage/{old_name}/")


_move_old_storage()


# ---------------------------------------------------------------- editing settings from the dashboard
ENV_FILE = BASE_DIR / ".env"

# name -> (python attribute, kind, needs restart)
EDITABLE: dict[str, tuple[str, str, bool]] = {
    # personal
    "COUNTRY": ("COUNTRY", "country", False),
    "DRY_RUN": ("DRY_RUN", "bool", False),
    "MAX_QTY": ("MAX_QTY", "float_pos", False),
    "MAX_ORDER_USD": ("MAX_ORDER_USD", "float_zero", False),
    "ALLOWED_SYMBOLS": ("ALLOWED_SYMBOLS", "list", False),
    "COOLDOWN_SECONDS": ("COOLDOWN_SECONDS", "int_zero", False),
    "MAX_ORDERS_PER_DAY": ("MAX_ORDERS_PER_DAY", "int_zero", False),
    "ROBINHOOD_ACCOUNT_NUMBER": ("ACCOUNT_NUMBER", "account", False),
    "WEBHOOK_SECRET": ("WEBHOOK_SECRET", "secret", False),
    "TRADING_PAUSED": ("TRADING_PAUSED", "bool", False),
    # server (administrator only, stored in .env)
    "ONLY_TRADINGVIEW_IPS": ("ONLY_TRADINGVIEW_IPS", "bool", False),
    "BEHIND_PROXY": ("BEHIND_PROXY", "bool", False),
    "PUBLIC_URL": ("PUBLIC_URL", "url", False),
    "PORT": ("PORT", "port", True),
    "OPEN_DASHBOARD": ("OPEN_DASHBOARD", "bool", False),
    "TUNNEL_AUTOSTART": ("TUNNEL_AUTOSTART", "bool", False),
    "ALLOW_SIGNUP": ("ALLOW_SIGNUP", "bool", False),
}
SERVER_SETTINGS = ("ONLY_TRADINGVIEW_IPS", "BEHIND_PROXY", "PUBLIC_URL", "PORT", "OPEN_DASHBOARD", "TUNNEL_AUTOSTART", "ALLOW_SIGNUP")
PERSONAL_SETTINGS = tuple(name for name in EDITABLE if name not in SERVER_SETTINGS)


class SettingsError(ValueError):
    pass


def _convert(env_name: str, kind: str, raw: Any) -> tuple[Any, str]:
    """Return (python value, text for .env)."""
    text = "" if raw is None else str(raw).strip()
    if kind == "bool":
        value = raw if isinstance(raw, bool) else text.lower() in ("1", "true", "yes", "on")
        return value, "true" if value else "false"
    if kind in ("float_pos", "float_zero"):
        try:
            value = float(text)
        except ValueError:
            raise SettingsError(f"{env_name} must be a number") from None
        if value < 0 or (kind == "float_pos" and value == 0):
            raise SettingsError(f"{env_name} must be more than 0" if kind == "float_pos" else f"{env_name} cannot be negative")
        return value, (str(int(value)) if value.is_integer() else str(value))
    if kind in ("int_zero", "port"):
        try:
            value = int(float(text))
        except ValueError:
            raise SettingsError(f"{env_name} must be a whole number") from None
        if value < 0 or (kind == "port" and not 1 <= value <= 65535):
            raise SettingsError(f"{env_name} is out of range")
        return value, str(value)
    if kind == "list":
        items = raw if isinstance(raw, list) else re.split(r"[,\s]+", text)
        value = [str(i).strip().upper() for i in items if str(i).strip()]
        for item in value:
            if not re.match(r"^[A-Z0-9.\-/]{1,20}$", item):
                raise SettingsError(f"'{item}' is not a valid symbol")
        return value, ",".join(value)
    if kind == "country":
        from app import brokers

        value = brokers.clean_country(text)
        return value, value
    if kind == "account":
        if text and not re.match(r"^[A-Za-z0-9]{4,32}$", text):
            raise SettingsError("Account number can only contain letters and digits")
        return text, text
    if kind == "url":
        text = text.rstrip("/")
        if text and not re.match(r"^https?://[^\s]+$", text):
            raise SettingsError("Public URL must start with https://")
        return text, text
    if kind == "secret":
        if len(text) < 16 or not re.match(r"^[A-Za-z0-9_\-]+$", text):
            raise SettingsError("Webhook secret needs at least 16 letters, digits, - or _")
        return text, text
    if kind == "password":
        if text and len(text) < 6:
            raise SettingsError("Dashboard password needs at least 6 characters (or leave it empty)")
        if any(c in text for c in "\r\n"):
            raise SettingsError("Password cannot contain line breaks")
        return text, text
    raise SettingsError(f"Unknown setting {env_name}")


def _write_env(changes: dict[str, str]) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    done: set[str] = set()
    out = []
    for line in lines:
        match = re.match(r"^\s*([A-Z_][A-Z0-9_]*)\s*=", line)
        if match and match.group(1) in changes:
            name = match.group(1)
            if name in done:
                continue  # drop duplicates
            out.append(f"{name}={changes[name]}")
            done.add(name)
        else:
            out.append(line)
    for name, text in changes.items():
        if name not in done:
            out.append(f"{name}={text}")
    tmp = ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, ENV_FILE)


def update_settings(values: dict[str, Any]) -> list[str]:
    """Validate, save and apply right away. Returns names that need a restart.

    Personal settings are saved with the current account, server settings in .env.
    """
    from app.models import accounts

    module = sys.modules[__name__]
    converted: dict[str, tuple[str, Any, str]] = {}
    for name, raw in values.items():
        if name not in EDITABLE:
            raise SettingsError(f"{name} cannot be changed here")
        attr, kind, _ = EDITABLE[name]
        value, text = _convert(name, kind, raw)
        converted[name] = (attr, value, text)

    personal = {name: value for name, (_, value, _) in converted.items() if name in PERSONAL_SETTINGS}
    if "WEBHOOK_SECRET" in personal:
        try:
            accounts.set_webhook_secret(personal.pop("WEBHOOK_SECRET"))
        except accounts.AccountError as exc:
            raise SettingsError(str(exc)) from None
    if personal:
        accounts.save_settings(personal)

    server = {name: item for name, item in converted.items() if name in SERVER_SETTINGS}
    restart = []
    if server:
        _write_env({name: text for name, (_, _, text) in server.items()})
        for name, (attr, value, text) in server.items():
            os.environ[name] = text
            if EDITABLE[name][2]:
                if getattr(module, attr) != value:
                    restart.append(name)
                continue
            setattr(module, attr, value)
    return restart


def current_settings() -> dict[str, Any]:
    module = sys.modules[__name__]
    return {name: getattr(module, attr) for name, (attr, _, _) in EDITABLE.items()}
