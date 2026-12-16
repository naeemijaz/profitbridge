"""
User accounts for ProfitBridge.

Every person has an own account (email + password). Everything else hangs on it:

  data/accounts.db                     users and browser sessions (this module)
  data/users/<id>/bridge.db            that user's alerts, orders, logs, portfolio history
  data/users/<id>/robinhood_auth.json  that user's Robinhood login (country: United States)
  data/users/<id>/groww_auth.json      that user's Groww login     (country: India)

`current` holds the user a piece of code is working for (a web request, a webhook,
a background task). The database, the settings and the Robinhood login all read it,
so one user can never see or touch another user's data.
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import config

log = logging.getLogger("bridge.accounts")

DB_FILE = config.DATA_DIR / "accounts.db"
USERS_DIR = config.DATA_DIR / "users"
SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,24}$")
MIN_PASSWORD = 8

# scrypt work factors (about 60 ms per check, 32 MB of memory)
_SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024, "dklen": 32}


@dataclass(frozen=True)
class User:
    id: int
    email: str
    name: str
    is_admin: bool
    disabled: bool = False

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "email": self.email, "name": self.name, "is_admin": self.is_admin}


class AccountError(ValueError):
    """A message that is safe to show to the person using the app."""


class NoUser(RuntimeError):
    """Code that needs a user ran without one. This is a bug, never a user error."""


current: contextvars.ContextVar[User | None] = contextvars.ContextVar("profitbridge_user", default=None)


def require() -> User:
    user = current.get()
    if user is None:
        raise NoUser("No user is active for this operation")
    return user


def context_for(user: User) -> contextvars.Context:
    """A context in which `current` is this user (for background tasks)."""
    ctx = contextvars.copy_context()
    ctx.run(current.set, user)
    return ctx


def user_dir(user_id: int | None = None) -> Path:
    path = USERS_DIR / str(require().id if user_id is None else int(user_id))
    path.mkdir(parents=True, exist_ok=True)
    return path


# ----------------------------------------------------------------------------- database
_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    email          TEXT    NOT NULL UNIQUE,
    name           TEXT    NOT NULL DEFAULT '',
    password_hash  TEXT    NOT NULL,
    salt           TEXT    NOT NULL,
    is_admin       INTEGER NOT NULL DEFAULT 0,
    disabled       INTEGER NOT NULL DEFAULT 0,
    created_at     REAL    NOT NULL,
    last_login_at  REAL,
    webhook_secret TEXT    NOT NULL UNIQUE,
    settings       TEXT    NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    created_at  REAL    NOT NULL,
    expires_at  REAL    NOT NULL,
    ip          TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

-- what each person did with their account, for the administrator: sign-up, every sign-in
-- (also the wrong passwords), sign-out, password changes ... with the address and browser
CREATE TABLE IF NOT EXISTS user_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    ts          REAL    NOT NULL,
    kind        TEXT    NOT NULL,     -- signup | login | login_failed | logout | password | admin ...
    ip          TEXT,
    agent       TEXT,                 -- the browser's User-Agent
    detail      TEXT
);
CREATE INDEX IF NOT EXISTS idx_user_events_user ON user_events(user_id, id);
CREATE INDEX IF NOT EXISTS idx_user_events_ip ON user_events(ip);

-- shared settings of the whole app (signal secret, reinvest buffer ...)
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- tickers the administrator offers. TradingView sends their buy / sell signals to the admin webhook.
CREATE TABLE IF NOT EXISTS tickers (
    symbol      TEXT PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT '',
    market      TEXT NOT NULL DEFAULT 'US',     -- US (Robinhood) or IN (Groww); only that country's people can follow it
    enabled     INTEGER NOT NULL DEFAULT 1,     -- 0: no new buys, sells still go out so people can exit
    created_at  REAL NOT NULL
);

-- one row per person per ticker: how much money they put in and where it stands now
CREATE TABLE IF NOT EXISTS subscriptions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    symbol          TEXT    NOT NULL,
    capital_start   REAL    NOT NULL,           -- what the person said they invest
    capital         REAL    NOT NULL,           -- money of this subscription now (grows / shrinks with profit)
    cash_left       REAL    NOT NULL,           -- part of capital not in shares right now
    qty             REAL    NOT NULL DEFAULT 0, -- shares held by this subscription
    cost            REAL    NOT NULL DEFAULT 0, -- what those shares cost
    state           TEXT    NOT NULL DEFAULT 'flat',   -- flat | buying | long | selling
    pending_order   INTEGER,                    -- order id in the person's own database
    realized        REAL    NOT NULL DEFAULT 0,
    trades          INTEGER NOT NULL DEFAULT 0,
    wins            INTEGER NOT NULL DEFAULT 0,
    active          INTEGER NOT NULL DEFAULT 1, -- 0: paused by the person
    last_note       TEXT,
    created_at      REAL    NOT NULL,
    updated_at      REAL    NOT NULL,
    account         TEXT,                       -- broker account this subscription buys and sells in (NULL: not chosen yet)
    UNIQUE(user_id, symbol)
);
CREATE INDEX IF NOT EXISTS idx_subs_symbol ON subscriptions(symbol);

-- every signal TradingView sent, and what happened in each subscribed account
CREATE TABLE IF NOT EXISTS signals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    symbol      TEXT,
    side        TEXT,
    price       REAL,
    ip          TEXT,
    status      TEXT    NOT NULL,     -- received | done | ignored | rejected
    detail      TEXT,
    payload     TEXT,
    placed      INTEGER NOT NULL DEFAULT 0,
    skipped     INTEGER NOT NULL DEFAULT 0,
    failed      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS signal_results (
    signal_id   INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    status      TEXT    NOT NULL,     -- placed | skipped | failed
    qty         REAL,
    order_id    INTEGER,
    detail      TEXT,
    ts          REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_signal_results ON signal_results(signal_id);
"""


def _db() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=30)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript(SCHEMA)
            _migrate(_conn)
            _conn.commit()
        return _conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Columns added after the first release."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(tickers)")}
    if "market" not in have:
        # Everything that existed before the Groww update was a US ticker.
        conn.execute("ALTER TABLE tickers ADD COLUMN market TEXT NOT NULL DEFAULT 'US'")
    # who is behind an account: where it was created, and browser + last activity of every session
    have = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    for column in ("signup_ip", "signup_agent"):
        if column not in have:
            conn.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT")
    have = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if "agent" not in have:
        conn.execute("ALTER TABLE sessions ADD COLUMN agent TEXT")
    if "last_seen_at" not in have:
        conn.execute("ALTER TABLE sessions ADD COLUMN last_seen_at REAL")
    if "last_ip" not in have:
        conn.execute("ALTER TABLE sessions ADD COLUMN last_ip TEXT")
    have = {row[1] for row in conn.execute("PRAGMA table_info(subscriptions)")}
    if "account" not in have:
        # Subscriptions made before an account could be chosen: NULL means "the trading account",
        # and it is written in the first time the subscription is used.
        conn.execute("ALTER TABLE subscriptions ADD COLUMN account TEXT")


def _run(sql: str, params: tuple | list = ()) -> int:
    with _lock:
        cur = _db().execute(sql, params)
        _db().commit()
        return int(cur.lastrowid or 0)


def _rows(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        return [dict(r) for r in _db().execute(sql, params).fetchall()]


def _to_user(row: dict[str, Any]) -> User:
    return User(id=row["id"], email=row["email"], name=row["name"] or "", is_admin=bool(row["is_admin"]),
                disabled=bool(row["disabled"]))


# ----------------------------------------------------------------------------- passwords
def _hash_password(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), **_SCRYPT).hex()


def check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"The password needs at least {MIN_PASSWORD} characters")
    if len(password) > 200:
        raise AccountError("The password is too long")


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AccountError("Enter a valid email address")
    return email


# ----------------------------------------------------------------------------- users
def count_users() -> int:
    return _rows("SELECT COUNT(*) AS n FROM users")[0]["n"]


def get_user(user_id: int) -> User | None:
    rows = _rows("SELECT * FROM users WHERE id = ?", (user_id,))
    return _to_user(rows[0]) if rows else None


def find_by_email(email: str) -> User | None:
    rows = _rows("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),))
    return _to_user(rows[0]) if rows else None


def first_admin() -> User | None:
    rows = _rows("SELECT * FROM users WHERE is_admin = 1 AND disabled = 0 ORDER BY id LIMIT 1")
    return _to_user(rows[0]) if rows else None


def all_users() -> list[User]:
    return [_to_user(r) for r in _rows("SELECT * FROM users ORDER BY id")]


def list_users() -> list[dict[str, Any]]:
    rows = _rows("SELECT id, email, name, is_admin, disabled, created_at, last_login_at, signup_ip FROM users ORDER BY id")
    from app import brokers

    seen = {r["user_id"]: r for r in _rows(
        "SELECT user_id, MAX(COALESCE(last_seen_at, created_at)) AS last_seen_at, COUNT(*) AS sessions FROM sessions"
        " WHERE expires_at > ? GROUP BY user_id", (time.time(),))}
    subs = {r["user_id"]: r["n"] for r in _rows("SELECT user_id, COUNT(*) AS n FROM subscriptions GROUP BY user_id")}
    for row in rows:
        row["is_admin"], row["disabled"] = bool(row["is_admin"]), bool(row["disabled"])
        row["last_seen_at"] = (seen.get(row["id"]) or {}).get("last_seen_at")
        row["sessions"] = (seen.get(row["id"]) or {}).get("sessions", 0)
        row["subscriptions"] = subs.get(row["id"], 0)
        row["last_ip"] = last_ip(row["id"])
        row["robinhood_connected"] = _any_login(row["id"], groww=False)
        row["groww_connected"] = _any_login(row["id"], robinhood=False)
        info = brokers.info(row["id"])
        row["country"] = info["code"]
        row["broker"] = info["broker"]
        row["broker_label"] = info["broker_label"]
        row["broker_connected"] = broker_file(row["id"]).exists()
    return rows


_split_done: set[str] = set()


def _split_robinhood_logins(folder: Path) -> None:
    """Robinhood's two connections each have a login file. For a short time the email + password
    login was kept in robinhood_auth.json (marked "method": "login"); move such a file to its
    own name, once, so both connections can exist side by side."""
    key = str(folder)
    if key in _split_done:
        return
    _split_done.add(key)
    old, new = folder / "robinhood_auth.json", folder / "robinhood_login_auth.json"
    try:
        if old.exists() and str(json.loads(old.read_text(encoding="utf-8")).get("method") or "").lower() == "login":
            if new.exists():
                old.unlink()
            else:
                os.replace(old, new)
    except (OSError, ValueError):
        pass


def robinhood_file(user_id: int | None = None) -> Path:
    """The Robinhood Agentic login (OAuth, MCP)."""
    folder = user_dir(user_id)
    _split_robinhood_logins(folder)
    return folder / "robinhood_auth.json"


MAX_CONNECTIONS = 5            # how many logins of one kind a person may have side by side
ROBINHOOD_LOGIN_SLOTS = ["login"] + [f"login{n}" for n in range(2, MAX_CONNECTIONS + 1)]
GROWW_SLOTS = ["groww"] + [f"groww{n}" for n in range(2, MAX_CONNECTIONS + 1)]


def robinhood_login_file(user_id: int | None = None, slot: str = "login") -> Path:
    """A Robinhood email + password login (REST). A person may have several, one file each:
    robinhood_login_auth.json, robinhood_login2_auth.json, ..."""
    folder = user_dir(user_id)
    _split_robinhood_logins(folder)
    if slot not in ROBINHOOD_LOGIN_SLOTS:
        raise ValueError(f"Unknown Robinhood connection '{slot}'")
    return folder / f"robinhood_{slot}_auth.json"


def groww_file(user_id: int | None = None, slot: str = "groww") -> Path:
    """A Groww login. A person may have several: groww_auth.json, groww2_auth.json, ..."""
    if slot not in GROWW_SLOTS:
        raise ValueError(f"Unknown Groww connection '{slot}'")
    return user_dir(user_id) / f"{slot}_auth.json"


def _any_login(user_id: int | None, robinhood: bool = True, groww: bool = True) -> bool:
    if robinhood and (robinhood_file(user_id).exists()
                      or any(robinhood_login_file(user_id, slot).exists() for slot in ROBINHOOD_LOGIN_SLOTS)):
        return True
    return groww and any(groww_file(user_id, slot).exists() for slot in GROWW_SLOTS)


def broker_file(user_id: int | None = None) -> Path:
    """The login file of this person's broker (Robinhood in the US, Groww in India)."""
    from app import brokers

    if brokers.broker(user_id) == brokers.GROWW:
        for slot in GROWW_SLOTS:
            if groww_file(user_id, slot).exists():
                return groww_file(user_id, slot)
        return groww_file(user_id)
    # Robinhood: any connection counts. The Agentic file is named first, for code that
    # only wants a path; when only an email + password login exists, that one is returned.
    agentic = robinhood_file(user_id)
    if not agentic.exists():
        for slot in ROBINHOOD_LOGIN_SLOTS:
            if robinhood_login_file(user_id, slot).exists():
                return robinhood_login_file(user_id, slot)
    return agentic


def broker_connected(user_id: int | None = None) -> bool:
    return broker_file(user_id).exists()


def any_broker_connected(user_id: int | None = None) -> bool:
    """True when either login file exists (used when the app starts)."""
    return _any_login(user_id)


def create_user(email: str, password: str, name: str = "") -> User:
    """Create an account. The very first account becomes the administrator and
    takes over the data of the single-user version (history, settings, Robinhood login)."""
    email = normalize_email(email)
    check_password_rules(password)
    name = " ".join((name or "").split())[:80]
    salt = secrets.token_hex(16)
    digest = _hash_password(password, salt)
    with _lock:
        if find_by_email(email):
            raise AccountError("An account with this email already exists. Sign in instead.")
        first = count_users() == 0
        settings: dict[str, Any] = {}
        secret = secrets.token_urlsafe(32)
        if first:
            settings = config.legacy_user_settings()
            legacy_secret = config.legacy_webhook_secret()
            if legacy_secret:
                secret = legacy_secret      # existing TradingView alerts keep working
        user_id = _run(
            "INSERT INTO users (email, name, password_hash, salt, is_admin, created_at, last_login_at, webhook_secret, settings)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (email, name, digest, salt, 1 if first else 0, time.time(), time.time(), secret, json.dumps(settings)))
        if first:
            _adopt_single_user_data(user_id)
    _settings_cache.pop(user_id, None)
    log.info("Account created: %s%s", email, " (administrator)" if first else "")
    user = get_user(user_id)
    assert user is not None
    return user


def _adopt_single_user_data(user_id: int) -> None:
    """Move the files of the old single-user install into the first account's folder."""
    target = user_dir(user_id)
    for name in ("bridge.db", "bridge.db-wal", "bridge.db-shm", "robinhood_auth.json"):
        source = config.DATA_DIR / name
        if source.exists() and not (target / name).exists():
            try:
                shutil.move(str(source), str(target / name))
            except OSError:
                log.exception("Could not move %s into the first account", name)


def verify_login(email: str, password: str) -> User | None:
    rows = _rows("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),))
    if not rows:
        _hash_password(password or "", "00" * 16)   # same work whether the email exists or not
        return None
    row = rows[0]
    if not hmac.compare_digest(_hash_password(password or "", row["salt"]), row["password_hash"]):
        return None
    if row["disabled"]:
        raise AccountError("This account is turned off. Ask the administrator.")
    _run("UPDATE users SET last_login_at = ? WHERE id = ?", (time.time(), row["id"]))
    return _to_user(row)


def change_password(user_id: int, old: str, new: str, keep_token: str | None = None) -> None:
    rows = _rows("SELECT * FROM users WHERE id = ?", (user_id,))
    if not rows or not hmac.compare_digest(_hash_password(old or "", rows[0]["salt"]), rows[0]["password_hash"]):
        raise AccountError("The current password is not correct")
    check_password_rules(new)
    salt = secrets.token_hex(16)
    _run("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (_hash_password(new, salt), salt, user_id))
    # every other browser is signed out
    keep = _token_hash(keep_token) if keep_token else ""
    _run("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, keep))


def update_profile(user_id: int, name: str) -> None:
    _run("UPDATE users SET name = ? WHERE id = ?", (" ".join((name or "").split())[:80], user_id))


def set_disabled(user_id: int, disabled: bool) -> None:
    _run("UPDATE users SET disabled = ? WHERE id = ?", (1 if disabled else 0, user_id))
    if disabled:
        _run("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def set_admin(user_id: int, is_admin: bool) -> None:
    _run("UPDATE users SET is_admin = ? WHERE id = ?", (1 if is_admin else 0, user_id))


# ----------------------------------------------------------------------------- sessions
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user: User, ip: str = "", agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    _run("DELETE FROM sessions WHERE expires_at < ?", (now,))
    _run("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, ip, agent, last_seen_at, last_ip) VALUES (?,?,?,?,?,?,?,?)",
         (_token_hash(token), user.id, now, now + SESSION_DAYS * 86400, ip[:64], (agent or "")[:300], now, ip[:64]))
    return token


def user_for_session(token: str | None) -> User | None:
    if not token or len(token) > 200:
        return None
    rows = _rows("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                 (_token_hash(token), time.time()))
    if not rows or rows[0]["disabled"]:
        return None
    return _to_user(rows[0])


_seen_written: dict[str, float] = {}
SEEN_EVERY_SECONDS = 60


def touch_session(token: str | None, ip: str = "", agent: str = "") -> None:
    """Remember that this browser was just active, and from where. Written at most once a
    minute per session, so it costs nothing on a busy dashboard."""
    if not token or len(token) > 200:
        return
    key = _token_hash(token)
    now = time.time()
    if now - _seen_written.get(key, 0.0) < SEEN_EVERY_SECONDS:
        return
    _seen_written[key] = now
    if len(_seen_written) > 5000:
        for old in [k for k, t in _seen_written.items() if now - t > 3600]:
            del _seen_written[old]
    _run("UPDATE sessions SET last_seen_at = ?, last_ip = ?, agent = COALESCE(NULLIF(agent, ''), ?) WHERE token_hash = ?",
         (now, ip[:64], (agent or "")[:300], key))


# ----------------------------------------------------------------------------- who is behind an account (for the administrator)
def add_event(user_id: int | None, kind: str, ip: str = "", agent: str = "", detail: str = "") -> None:
    """One line of an account's history: sign-up, sign-in, wrong password, sign-out ..."""
    if not user_id:
        return
    try:
        _run("INSERT INTO user_events (user_id, ts, kind, ip, agent, detail) VALUES (?,?,?,?,?,?)",
             (int(user_id), time.time(), kind[:40], (ip or "")[:64], (agent or "")[:300], (detail or "")[:300]))
    except sqlite3.Error:      # history must never get in the way of the action itself
        log.exception("Could not record the %s event", kind)


def set_signup_origin(user_id: int, ip: str, agent: str) -> None:
    _run("UPDATE users SET signup_ip = ?, signup_agent = ? WHERE id = ?", ((ip or "")[:64], (agent or "")[:300], user_id))


def last_ip(user_id: int) -> str | None:
    rows = _rows("SELECT COALESCE(NULLIF(last_ip, ''), ip) AS ip FROM sessions WHERE user_id = ? ORDER BY COALESCE(last_seen_at, created_at) DESC LIMIT 1", (user_id,))
    if rows and rows[0]["ip"]:
        return rows[0]["ip"]
    rows = _rows("SELECT ip FROM user_events WHERE user_id = ? AND ip != '' ORDER BY id DESC LIMIT 1", (user_id,))
    return rows[0]["ip"] if rows else None


def user_detail(user_id: int) -> dict[str, Any] | None:
    """Everything the app knows about one account, for the administrator's Users page."""
    rows = _rows("SELECT id, email, name, is_admin, disabled, created_at, last_login_at, signup_ip, signup_agent, settings"
                 " FROM users WHERE id = ?", (user_id,))
    if not rows:
        return None
    user = rows[0]
    try:
        settings = json.loads(user.pop("settings") or "{}")
    except ValueError:
        settings = {}
    user["is_admin"], user["disabled"] = bool(user["is_admin"]), bool(user["disabled"])
    now = time.time()
    sessions = _rows("SELECT created_at, expires_at, ip, COALESCE(NULLIF(last_ip, ''), ip) AS last_ip, agent,"
                     " COALESCE(last_seen_at, created_at) AS last_seen_at FROM sessions WHERE user_id = ? AND expires_at > ?"
                     " ORDER BY COALESCE(last_seen_at, created_at) DESC", (user_id, now))
    events = _rows("SELECT ts, kind, ip, agent, detail FROM user_events WHERE user_id = ? ORDER BY id DESC LIMIT 200", (user_id,))
    counts = {r["kind"]: r["n"] for r in _rows("SELECT kind, COUNT(*) AS n FROM user_events WHERE user_id = ? GROUP BY kind", (user_id,))}

    # every address this account was seen from, with how often and when
    addresses: dict[str, dict[str, Any]] = {}

    def saw(ip: str | None, ts: float | None, what: str) -> None:
        if not ip:
            return
        item = addresses.setdefault(ip, {"ip": ip, "times": 0, "first": ts, "last": ts, "used_for": []})
        item["times"] += 1
        if ts:
            item["first"] = min(item["first"] or ts, ts)
            item["last"] = max(item["last"] or ts, ts)
        if what not in item["used_for"]:
            item["used_for"].append(what)

    saw(user.get("signup_ip"), user["created_at"], "sign-up")
    for s in sessions:
        saw(s["ip"], s["created_at"], "sign-in")
        if s["last_ip"] != s["ip"]:
            saw(s["last_ip"], s["last_seen_at"], "browsing")
    for e in events:
        saw(e["ip"], e["ts"], {"signup": "sign-up", "login": "sign-in", "login_failed": "wrong password"}.get(e["kind"], e["kind"]))

    # other accounts seen from the same addresses: the same person twice, or people who share a network
    shared: dict[int, dict[str, Any]] = {}
    for ip in addresses:
        for row in _rows(
                "SELECT DISTINCT u.id, u.email, u.name FROM users u WHERE u.id != ? AND (u.signup_ip = ?"
                " OR u.id IN (SELECT user_id FROM sessions WHERE ip = ? OR last_ip = ?)"
                " OR u.id IN (SELECT user_id FROM user_events WHERE ip = ?))", (user_id, ip, ip, ip, ip)):
            shared.setdefault(row["id"], {**row, "ips": []})["ips"].append(ip)

    subs = user_subscriptions(user_id)
    results = {r["status"]: r["n"] for r in _rows("SELECT status, COUNT(*) AS n FROM signal_results WHERE user_id = ? GROUP BY status", (user_id,))}
    last_signals = _rows("SELECT r.ts, r.status, r.qty, r.detail, s.symbol, s.side FROM signal_results r JOIN signals s ON s.id = r.signal_id"
                         " WHERE r.user_id = ? ORDER BY r.ts DESC LIMIT 15", (user_id,))
    return {
        "user": user,
        "country": settings.get("COUNTRY") or None,
        "trading_paused": bool(settings.get("TRADING_PAUSED")),
        "dry_run": settings.get("DRY_RUN"),
        "trading_account": settings.get("ACCOUNT_NUMBER") or settings.get("ROBINHOOD_ACCOUNT_NUMBER") or None,
        "sessions": sessions,
        "events": events,
        "event_counts": counts,
        "addresses": sorted(addresses.values(), key=lambda a: a["last"] or 0, reverse=True),
        "same_address": list(shared.values()),
        "subscriptions": subs,
        "signal_results": results,
        "last_signals": last_signals,
        "last_seen_at": max([s["last_seen_at"] for s in sessions], default=None),
    }


def delete_session(token: str | None) -> None:
    if token:
        _run("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


# ----------------------------------------------------------------------------- sign-in throttling
_failures: dict[str, list[float]] = {}
MAX_FAILURES, FAILURE_WINDOW = 8, 15 * 60


def throttled(*keys: str) -> bool:
    now = time.time()
    for key in keys:
        recent = [t for t in _failures.get(key, []) if now - t < FAILURE_WINDOW]
        _failures[key] = recent
        if len(recent) >= MAX_FAILURES:
            return True
    return False


def note_failure(*keys: str) -> None:
    for key in keys:
        _failures.setdefault(key, []).append(time.time())
    if len(_failures) > 5000:      # forget old entries
        cutoff = time.time() - FAILURE_WINDOW
        for key in [k for k, v in _failures.items() if not v or v[-1] < cutoff]:
            del _failures[key]


def clear_failures(*keys: str) -> None:
    for key in keys:
        _failures.pop(key, None)


# ----------------------------------------------------------------------------- webhook secret
def webhook_secret(user_id: int | None = None) -> str:
    rows = _rows("SELECT webhook_secret FROM users WHERE id = ?", (require().id if user_id is None else user_id,))
    return rows[0]["webhook_secret"] if rows else ""


def set_webhook_secret(secret: str, user_id: int | None = None) -> None:
    uid = require().id if user_id is None else user_id
    try:
        _run("UPDATE users SET webhook_secret = ? WHERE id = ?", (secret, uid))
    except sqlite3.IntegrityError:
        raise AccountError("Choose a different secret") from None


def user_by_secret(secret: str) -> User | None:
    """The account a TradingView alert belongs to. The secret is 32 random bytes, unique per account."""
    if not secret or len(secret) < 16 or len(secret) > 200:
        return None
    rows = _rows("SELECT * FROM users WHERE webhook_secret = ?", (secret,))
    if not rows or not hmac.compare_digest(rows[0]["webhook_secret"].encode(), secret.encode()) or rows[0]["disabled"]:
        return None
    return _to_user(rows[0])


# ----------------------------------------------------------------------------- per-user settings
_settings_cache: dict[int, dict[str, Any]] = {}


def settings(user_id: int | None = None) -> dict[str, Any]:
    uid = require().id if user_id is None else user_id
    cached = _settings_cache.get(uid)
    if cached is None:
        rows = _rows("SELECT settings FROM users WHERE id = ?", (uid,))
        try:
            cached = json.loads(rows[0]["settings"]) if rows else {}
        except ValueError:
            cached = {}
        _settings_cache[uid] = cached
    return cached


def save_settings(values: dict[str, Any], user_id: int | None = None) -> None:
    uid = require().id if user_id is None else user_id
    merged = {**settings(uid), **values}
    _run("UPDATE users SET settings = ? WHERE id = ?", (json.dumps(merged), uid))
    _settings_cache[uid] = merged


# ----------------------------------------------------------------------------- per-user state in memory
_state: dict[tuple[int, str], dict[str, Any]] = {}


class PerUser:
    """A dict that is separate for every user (caches and progress of the current user)."""

    def __init__(self, name: str, factory=dict):
        self._name, self._factory = name, factory

    def _d(self) -> dict[str, Any]:
        key = (require().id, self._name)
        if key not in _state:
            _state[key] = self._factory()
        return _state[key]

    def __getitem__(self, key): return self._d()[key]
    def __setitem__(self, key, value): self._d()[key] = value
    def __contains__(self, key): return key in self._d()
    def __iter__(self): return iter(self._d())
    def keys(self): return self._d().keys()
    def items(self): return self._d().items()
    def get(self, key, default=None): return self._d().get(key, default)
    def update(self, *args, **kwargs): self._d().update(*args, **kwargs)
    def pop(self, key, default=None): return self._d().pop(key, default)
    def clear(self): self._d().clear()


# ----------------------------------------------------------------------------- app-wide values
def meta_get(key: str, default: str | None = None) -> str | None:
    rows = _rows("SELECT value FROM meta WHERE key = ?", (key,))
    return rows[0]["value"] if rows else default


def meta_set(key: str, value: str) -> None:
    _run("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def signal_secret() -> str:
    """The one secret TradingView puts in every alert. Made on first use; the first
    administrator's old personal secret is reused so existing alerts keep working."""
    secret = meta_get("signal_secret")
    if not secret:
        admin = first_admin()
        secret = webhook_secret(admin.id) if admin else ""
        if len(secret) < 16:
            secret = secrets.token_urlsafe(32)
        meta_set("signal_secret", secret)
    return secret


def reinvest_buffer() -> float:
    """Part of the capital kept back on every buy (0.05 = 5 %)."""
    try:
        return min(0.5, max(0.0, float(meta_get("reinvest_buffer", "0.05") or 0.05)))
    except ValueError:
        return 0.05


# ----------------------------------------------------------------------------- tickers
# US tickers are short (SOXL). Indian trading symbols can be longer and contain & (M&M, BAJAJ-AUTO).
TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-&]{0,23}$")


def list_tickers(enabled_only: bool = False, market: str | None = None) -> list[dict[str, Any]]:
    where = []
    params: list[Any] = []
    if enabled_only:
        where.append("t.enabled = 1")
    if market:
        where.append("t.market = ?")
        params.append(str(market).upper())
    rows = _rows(
        "SELECT t.symbol, t.name, t.market, t.enabled, t.created_at,"
        " (SELECT COUNT(*) FROM subscriptions s WHERE s.symbol = t.symbol) AS subscribers,"
        " (SELECT COUNT(*) FROM subscriptions s WHERE s.symbol = t.symbol AND s.active = 1) AS active,"
        " (SELECT COUNT(*) FROM subscriptions s WHERE s.symbol = t.symbol AND s.state != 'flat') AS holding,"
        " (SELECT COALESCE(SUM(capital), 0) FROM subscriptions s WHERE s.symbol = t.symbol) AS capital,"
        " (SELECT MAX(ts) FROM signals g WHERE g.symbol = t.symbol) AS last_signal"
        " FROM tickers t" + ((" WHERE " + " AND ".join(where)) if where else "") + " ORDER BY t.symbol", params)
    for row in rows:
        row["enabled"] = bool(row["enabled"])
        row["market"] = row.get("market") or "US"
    return rows


def get_ticker(symbol: str) -> dict[str, Any] | None:
    rows = _rows("SELECT * FROM tickers WHERE symbol = ?", (symbol,))
    if not rows:
        return None
    rows[0]["enabled"] = bool(rows[0]["enabled"])
    rows[0]["market"] = rows[0].get("market") or "US"
    return rows[0]


def add_ticker(symbol: str, name: str = "", market: str = "US") -> dict[str, Any]:
    symbol = (symbol or "").strip().upper().split(":")[-1]
    if not TICKER_RE.match(symbol):
        raise AccountError("Enter a valid ticker, for example SOXL (US) or RELIANCE (India)")
    if get_ticker(symbol):
        raise AccountError(f"{symbol} is already in the list")
    market = str(market or "US").upper()
    if market not in ("US", "IN"):
        raise AccountError("A ticker belongs to the US market or the Indian market")
    _run("INSERT INTO tickers (symbol, name, market, enabled, created_at) VALUES (?,?,?,1,?)",
         (symbol, " ".join((name or "").split())[:80], market, time.time()))
    return get_ticker(symbol) or {}


def update_ticker(symbol: str, *, enabled: bool | None = None, name: str | None = None) -> None:
    if enabled is not None:
        _run("UPDATE tickers SET enabled = ? WHERE symbol = ?", (1 if enabled else 0, symbol))
    if name is not None:
        _run("UPDATE tickers SET name = ? WHERE symbol = ?", (" ".join(name.split())[:80], symbol))


def delete_ticker(symbol: str) -> None:
    holding = _rows("SELECT COUNT(*) AS n FROM subscriptions WHERE symbol = ? AND state != 'flat'", (symbol,))[0]["n"]
    if holding:
        raise AccountError(f"{holding} subscriber(s) still hold {symbol}. Turn the ticker off and wait for a sell signal first.")
    _run("DELETE FROM subscriptions WHERE symbol = ?", (symbol,))
    _run("DELETE FROM tickers WHERE symbol = ?", (symbol,))


# ----------------------------------------------------------------------------- subscriptions
MIN_INVEST = 500.0          # kept for older code; the real minimum depends on the market


def min_invest(market: str | None = None) -> float:
    """Smallest subscription: $500 in the US, ₹5,000 in India."""
    from app import brokers

    return brokers.min_invest_for(market) if market else brokers.min_invest()


def _sub_row(row: dict[str, Any]) -> dict[str, Any]:
    row["active"] = bool(row["active"])
    row["profit"] = round(row["capital"] - row["capital_start"], 2)
    row["profit_pct"] = round(row["profit"] / row["capital_start"] * 100, 2) if row["capital_start"] else None
    return row


def get_subscription(user_id: int, symbol: str) -> dict[str, Any] | None:
    rows = _rows("SELECT * FROM subscriptions WHERE user_id = ? AND symbol = ?", (user_id, symbol))
    return _sub_row(rows[0]) if rows else None


def user_subscriptions(user_id: int, market: str | None = None) -> list[dict[str, Any]]:
    """A person's subscriptions. With `market`, only those whose ticker belongs to that market
    (a person who trades in two countries has subscriptions in both; each country shows its own)."""
    if market:
        return [_sub_row(r) for r in _rows(
            "SELECT s.* FROM subscriptions s LEFT JOIN tickers t ON t.symbol = s.symbol"
            " WHERE s.user_id = ? AND COALESCE(t.market, 'US') = ? ORDER BY s.symbol", (user_id, str(market).upper()))]
    return [_sub_row(r) for r in _rows("SELECT * FROM subscriptions WHERE user_id = ? ORDER BY symbol", (user_id,))]


def subscribers(symbol: str, market: str | None = None) -> list[dict[str, Any]]:
    """Everyone who follows this ticker. With `market`, only people whose broker trades that market."""
    from app import brokers

    rows = [_sub_row(r) for r in _rows(
        "SELECT s.* FROM subscriptions s JOIN users u ON u.id = s.user_id WHERE s.symbol = ? AND u.disabled = 0 ORDER BY s.id", (symbol,))]
    if not market:
        return rows
    return [r for r in rows if brokers.market(r["user_id"]) == str(market).upper()]


def _amount(value: Any, market: str | None = None) -> float:
    from app import brokers

    sign = brokers.symbol_for_market(market) if market else brokers.symbol()
    try:
        amount = round(float(str(value).replace(",", "").replace("$", "").replace("₹", "").strip()), 2)
    except (TypeError, ValueError):
        raise AccountError(f"Enter the amount, for example {sign}5000") from None
    smallest = min_invest(market)
    if amount < smallest:
        raise AccountError(f"The minimum subscription is {sign}{smallest:,.0f}")
    if amount > 1_000_000_000:
        raise AccountError("That amount is too large")
    return amount


def subscribe(user_id: int, symbol: str, amount: Any, account: str | None = None) -> dict[str, Any]:
    """`account`: the broker account this subscription buys and sells in."""
    from app import brokers

    ticker = get_ticker(symbol)
    if not ticker or not ticker["enabled"]:
        raise AccountError(f"{symbol} is not offered right now")
    if ticker["market"] != brokers.market(user_id):
        raise AccountError(f"{symbol} is a {ticker['market']} ticker. Your account trades the "
                           f"{brokers.market(user_id)} market through {brokers.broker_label(user_id)}.")
    amount = _amount(amount, ticker["market"])
    if get_subscription(user_id, symbol):
        raise AccountError(f"You are already subscribed to {symbol}")
    now = time.time()
    _run("INSERT INTO subscriptions (user_id, symbol, capital_start, capital, cash_left, created_at, updated_at, account)"
         " VALUES (?,?,?,?,?,?,?,?)", (user_id, symbol, amount, amount, amount, now, now, account or None))
    return get_subscription(user_id, symbol) or {}


def set_subscription_account(user_id: int, symbol: str, account: str) -> dict[str, Any]:
    """Move a subscription to another broker account. Only while it holds nothing."""
    sub = get_subscription(user_id, symbol)
    if not sub:
        raise AccountError(f"You are not subscribed to {symbol}")
    if sub["state"] != "flat":
        raise AccountError("The account can be changed only while no shares are held (after a sell)")
    _run("UPDATE subscriptions SET account = ?, updated_at = ? WHERE id = ?", (account, time.time(), sub["id"]))
    return get_subscription(user_id, symbol) or {}


def pin_subscription_accounts(user_id: int, account: str, market: str = "US") -> int:
    """Subscriptions of one market that never had an account chosen get `account` written in,
    so they stay where they have been trading when the person's default trading account changes."""
    ids = [sub["id"] for sub in user_subscriptions(user_id, market) if not sub.get("account")]
    for sub_id in ids:
        _run("UPDATE subscriptions SET account = ?, updated_at = ? WHERE id = ?", (account, time.time(), sub_id))
    return len(ids)


def change_amount(user_id: int, symbol: str, amount: Any) -> dict[str, Any]:
    sub = get_subscription(user_id, symbol)
    if not sub:
        raise AccountError(f"You are not subscribed to {symbol}")
    if sub["state"] != "flat":
        raise AccountError("The amount can be changed only while no shares are held (after a sell)")
    amount = _amount(amount, (get_ticker(symbol) or {}).get("market"))
    _run("UPDATE subscriptions SET capital_start = ?, capital = ?, cash_left = ?, realized = 0, trades = 0, wins = 0,"
         " last_note = NULL, updated_at = ? WHERE id = ?", (amount, amount, amount, time.time(), sub["id"]))
    return get_subscription(user_id, symbol) or {}


def set_subscription_active(user_id: int, symbol: str, active: bool) -> None:
    _run("UPDATE subscriptions SET active = ?, updated_at = ? WHERE user_id = ? AND symbol = ?", (1 if active else 0, time.time(), user_id, symbol))


def unsubscribe(user_id: int, symbol: str, keep_shares: bool = False) -> None:
    sub = get_subscription(user_id, symbol)
    if not sub:
        return
    if sub["state"] in ("buying", "selling"):
        raise AccountError("An order for this ticker is still working. Try again in a minute.")
    if sub["state"] == "long" and not keep_shares:
        raise AccountError(f"You hold {sub['qty']:g} {symbol} through this subscription. Confirm that you keep the shares.")
    _run("DELETE FROM subscriptions WHERE id = ?", (sub["id"],))


def update_subscription(sub_id: int, **fields: Any) -> None:
    allowed = {"capital", "cash_left", "qty", "cost", "state", "pending_order", "realized", "trades", "wins", "last_note", "account"}
    sets = [f"{k} = ?" for k in fields if k in allowed]
    if sets:
        _run(f"UPDATE subscriptions SET {', '.join(sets)}, updated_at = ? WHERE id = ?",
             [v for k, v in fields.items() if k in allowed] + [time.time(), sub_id])


def subscriptions_marker(user_id: int) -> str:
    row = _rows("SELECT COUNT(*) AS n, COALESCE(MAX(updated_at), 0) AS u FROM subscriptions WHERE user_id = ?", (user_id,))[0]
    return f"{row['n']}:{row['u']}"


# ----------------------------------------------------------------------------- signal history
def add_signal(**fields: Any) -> int:
    return _run("INSERT INTO signals (ts, symbol, side, price, ip, status, detail, payload) VALUES (?,?,?,?,?,?,?,?)",
                (time.time(), fields.get("symbol"), fields.get("side"), fields.get("price"), fields.get("ip"),
                 fields.get("status", "received"), fields.get("detail"), json.dumps(fields.get("payload"), default=str)))


def finish_signal(signal_id: int, status: str, detail: str | None, placed: int, skipped: int, failed: int) -> None:
    _run("UPDATE signals SET status = ?, detail = ?, placed = ?, skipped = ?, failed = ? WHERE id = ?",
         (status, detail, placed, skipped, failed, signal_id))


def add_signal_result(signal_id: int, user_id: int, status: str, qty: float | None = None,
                      order_id: int | None = None, detail: str | None = None) -> None:
    _run("INSERT INTO signal_results (signal_id, user_id, status, qty, order_id, detail, ts) VALUES (?,?,?,?,?,?,?)",
         (signal_id, user_id, status, qty, order_id, detail, time.time()))


def unfinished_signals() -> list[dict[str, Any]]:
    """Signals that were accepted but never got an outcome (the server stopped in between)."""
    return _rows("SELECT id, ts, symbol, side FROM signals WHERE status = 'received' ORDER BY id")


def signal_result_users(signal_id: int) -> set[int]:
    return {int(r["user_id"]) for r in _rows("SELECT user_id FROM signal_results WHERE signal_id = ?", (signal_id,))}


def signal_result_counts(signal_id: int) -> dict[str, int]:
    return {r["status"]: int(r["n"]) for r in
            _rows("SELECT status, COUNT(*) AS n FROM signal_results WHERE signal_id = ? GROUP BY status", (signal_id,))}


def list_signals(page: int = 1, size: int = 25) -> dict[str, Any]:
    size = max(1, min(int(size), 100))
    total = _rows("SELECT COUNT(*) AS n FROM signals")[0]["n"]
    rows = _rows("SELECT id, ts, symbol, side, price, ip, status, detail, placed, skipped, failed FROM signals ORDER BY id DESC LIMIT ? OFFSET ?",
                 (size, (max(1, int(page)) - 1) * size))
    return {"items": rows, "total": total, "page": page, "pages": max(1, -(-total // size))}


def get_signal(signal_id: int) -> dict[str, Any] | None:
    rows = _rows("SELECT * FROM signals WHERE id = ?", (signal_id,))
    if not rows:
        return None
    row = rows[0]
    try:
        row["payload"] = json.loads(row["payload"]) if row["payload"] else None
    except ValueError:
        pass
    row["results"] = _rows("SELECT r.status, r.qty, r.order_id, r.detail, r.ts, u.email, u.name, r.user_id FROM signal_results r"
                           " LEFT JOIN users u ON u.id = r.user_id WHERE r.signal_id = ? ORDER BY r.ts", (signal_id,))
    return row


def user_signal_results(user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    return _rows("SELECT r.status, r.qty, r.order_id, r.detail, r.ts, g.symbol, g.side, g.id AS signal_id FROM signal_results r"
                 " JOIN signals g ON g.id = r.signal_id WHERE r.user_id = ? ORDER BY r.ts DESC LIMIT ?", (user_id, limit))
