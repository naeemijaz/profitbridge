"""
Permanent storage (SQLite) for everything the bridge does. Every account has its own
database file, data/users/<id>/bridge.db, so the data of two users can never mix:

- alerts : every webhook request (accepted, rejected, wrong secret ...)
- orders : every order attempt and its Robinhood result (dry run, sent, failed ...)
- logs   : every log line from the bridge

Nothing is ever deleted automatically.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
import threading
import time
from typing import Any

from app.models import accounts

_lock = threading.RLock()
_conns: dict[int, sqlite3.Connection] = {}


def db_file(user_id: int | None = None):
    return accounts.user_dir(user_id) / "bridge.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    ip          TEXT,
    status      TEXT    NOT NULL,          -- accepted | rejected | unauthorized | invalid | blocked
    reason      TEXT,
    ref_id      TEXT,
    asset       TEXT,
    symbol      TEXT,
    side        TEXT,
    qty         REAL,
    payload     TEXT                       -- JSON, secret removed
);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    ref_id      TEXT,
    source      TEXT,                      -- webhook | dashboard | cli
    live        INTEGER NOT NULL DEFAULT 0,
    status      TEXT    NOT NULL,          -- dry_run | sent | failed | rejected | config_error | login_required | error
    summary     TEXT,
    asset       TEXT,
    symbol      TEXT,
    side        TEXT,
    qty         REAL,
    order_type  TEXT,
    limit_price REAL,
    stop_price  REAL,
    tool        TEXT,
    arguments   TEXT,                      -- JSON
    result      TEXT,                      -- JSON
    error       TEXT,
    note        TEXT,
    problems    TEXT,                      -- JSON
    option_id   TEXT,
    signal      TEXT                       -- JSON
);
CREATE INDEX IF NOT EXISTS idx_orders_ts ON orders(ts);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_ref ON orders(ref_id);

CREATE TABLE IF NOT EXISTS logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    level       TEXT    NOT NULL,
    logger      TEXT,
    message     TEXT
);
CREATE INDEX IF NOT EXISTS idx_logs_ts ON logs(ts);
CREATE INDEX IF NOT EXISTS idx_logs_level ON logs(level);

CREATE TABLE IF NOT EXISTS portfolio_points (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           REAL    NOT NULL,
    account      TEXT    NOT NULL,
    value        REAL    NOT NULL,          -- account value in USD
    cash         REAL,
    buying_power REAL,
    invested     REAL,                      -- market value of open positions
    open_pl      REAL,                      -- unrealized profit on open positions
    realized     REAL                       -- realized profit so far (all time)
);
CREATE INDEX IF NOT EXISTS idx_portfolio_account_ts ON portfolio_points(account, ts);
"""


# ----------------------------------------------------------------------------- connection
def connect() -> sqlite3.Connection:
    """The database of the user the code is working for (accounts.current)."""
    user_id = accounts.require().id
    with _lock:
        conn = _conns.get(user_id)
        if conn is None:
            conn = sqlite3.connect(db_file(user_id), check_same_thread=False, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(SCHEMA)
            _migrate(conn)
            conn.commit()
            _conns[user_id] = conn
        return conn


# Columns added after the first release (Robinhood order tracking).
ORDER_COLUMNS = {
    "placed": "INTEGER NOT NULL DEFAULT 0",   # 1 = Robinhood accepted the order (or an approval request)
    "rh_order_id": "TEXT",
    "approval_id": "TEXT",
    "rh_state": "TEXT",                       # Robinhood's own state: queued, filled, cancelled ...
    "filled_qty": "REAL",
    "avg_price": "REAL",
    "rh_updated": "REAL",                     # last time the state was read from Robinhood
    "rh_order": "TEXT",                       # JSON: latest order as Robinhood reports it
    "account": "TEXT",
    "broker": "TEXT",                         # robinhood or groww: the broker this order belongs to
}
TERMINAL_STATUSES = ("filled", "cancelled", "rh_rejected", "approval_expired")
FINAL_STATES = {"filled": "filled", "cancelled": "cancelled", "canceled": "cancelled", "rejected": "rh_rejected",
                "failed": "rh_rejected", "voided": "cancelled", "expired": "cancelled"}


def _migrate(conn: sqlite3.Connection) -> None:
    have = {row[1] for row in conn.execute("PRAGMA table_info(orders)")}
    for name, ddl in ORDER_COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE orders ADD COLUMN {name} {ddl}")
    if "placed" not in have:  # first run after the update: old live orders were stored as 'sent'
        conn.execute("UPDATE orders SET placed = 1 WHERE live = 1 AND status = 'sent'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_orders_placed ON orders(placed, status)")
    # Orders stored before each order knew its broker: Groww's are recognisable by their account.
    conn.execute("UPDATE orders SET broker = CASE WHEN account = 'GROWW' OR arguments LIKE '%\"GROWW\"%'"
                 " OR arguments LIKE '%\"exchange\"%' THEN 'groww' ELSE 'robinhood' END WHERE broker IS NULL")


def _broker() -> str:
    """The broker of the person the code is working for. Every list and count of orders is for that
    broker only, so a person who trades in two countries never sees dollars and rupees mixed."""
    from app import brokers

    return brokers.broker()


def status_from_state(state: str | None, filled_qty: float | None = None) -> str:
    """Our status for a Robinhood order state."""
    key = str(state or "").strip().lower()
    if key in FINAL_STATES:
        return FINAL_STATES[key]
    if key == "partially_filled" or (filled_qty and filled_qty > 0):
        return "partially_filled"
    return "working"


def _execute(sql: str, params: tuple | list = ()) -> int:
    with _lock:
        conn = connect()
        cur = conn.execute(sql, params)
        conn.commit()
        return int(cur.lastrowid or 0)


def _query(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        rows = connect().execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def _dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str)


def _loads(text: str | None) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _num(value: Any) -> float | None:
    try:
        return None if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- writes
def add_alert(*, ip: str, status: str, reason: str | None = None, payload: Any = None,
              ref_id: str | None = None) -> int:
    data = payload if isinstance(payload, dict) else {}
    symbol = str(data.get("symbol") or data.get("ticker") or "").upper().split(":")[-1] or None
    side = str(data.get("side") or data.get("action") or "").lower() or None
    return _execute(
        "INSERT INTO alerts (ts, ip, status, reason, ref_id, asset, symbol, side, qty, payload) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (time.time(), ip, status, reason, ref_id, (str(data.get("asset") or "stock").lower() if symbol else None),
         symbol, side, _num(data.get("qty", data.get("quantity", data.get("contracts")))), _dumps(payload)),
    )


def add_order(entry: dict[str, Any], *, source: str, live: bool) -> int:
    signal = entry.get("signal") or {}
    rh = entry.get("rh") or {}
    arguments = entry.get("arguments") or {}
    return _execute(
        """INSERT INTO orders (ts, ref_id, source, live, status, summary, asset, symbol, side, qty, order_type,
           limit_price, stop_price, tool, arguments, result, error, note, problems, option_id, signal,
           placed, rh_order_id, approval_id, rh_state, filled_qty, avg_price, rh_updated, rh_order, account, broker)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (time.time(), entry.get("ref_id"), source, 1 if live else 0, entry.get("status") or "unknown",
         entry.get("summary"), signal.get("asset"), signal.get("symbol"), signal.get("side"), _num(signal.get("qty")),
         signal.get("order_type"), _num(signal.get("limit_price")), _num(signal.get("stop_price")),
         entry.get("tool"), _dumps(entry.get("arguments")), _dumps(entry.get("result")), entry.get("error"),
         entry.get("note"), _dumps(entry.get("problems")), entry.get("option_id"), _dumps(signal),
         1 if entry.get("placed") else 0, rh.get("order_id"), rh.get("approval_id"), rh.get("state"),
         rh.get("filled_qty"), rh.get("avg_price"), time.time() if rh else None, _dumps(rh.get("order")),
         arguments.get("account_number") if isinstance(arguments, dict) else None, entry.get("broker") or _broker()),
    )


def orders_to_track(max_age_days: int = 7) -> list[dict[str, Any]]:
    """Real orders Robinhood accepted that are not finished yet."""
    marks = ",".join("?" * len(TERMINAL_STATUSES))
    rows = _query(
        f"SELECT * FROM orders WHERE live = 1 AND placed = 1 AND status NOT IN ({marks}) AND ts >= ? AND broker = ? ORDER BY id",
        [*TERMINAL_STATUSES, time.time() - max_age_days * 86400, _broker()])
    return [_order_row(r) for r in rows]


def update_order_tracking(order_id: int, **fields: Any) -> None:
    allowed = {"status", "rh_order_id", "approval_id", "rh_state", "filled_qty", "avg_price", "rh_updated", "rh_order",
               "note", "error", "account"}
    sets, params = [], []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key} = ?")
        params.append(_dumps(value) if key == "rh_order" and value is not None else value)
    if sets:
        _execute(f"UPDATE orders SET {', '.join(sets)} WHERE id = ?", [*params, order_id])


def pulse() -> dict[str, Any]:
    """Tiny change marker the dashboard polls to know when to reload."""
    row = _query("SELECT (SELECT COALESCE(MAX(id), 0) FROM alerts) AS alerts, (SELECT COALESCE(MAX(id), 0) FROM orders) AS orders,"
                 " (SELECT COALESCE(MAX(rh_updated), 0) FROM orders) AS updated")[0]
    changed = _query("SELECT COUNT(*) AS n, COALESCE(SUM(filled_qty), 0) AS f FROM orders WHERE placed = 1 AND ts >= ?",
                     (time.time() - 7 * 86400,))[0]
    states = _query("SELECT GROUP_CONCAT(status) AS s FROM (SELECT status FROM orders WHERE placed = 1 ORDER BY id DESC LIMIT 50)")[0]
    return {"alerts": row["alerts"], "orders": row["orders"], "fills": f"{changed['n']}:{changed['f']}:{states['s']}"}


def add_log(ts: float, level: str, logger_name: str, message: str) -> None:
    _execute("INSERT INTO logs (ts, level, logger, message) VALUES (?,?,?,?)", (ts, level, logger_name, message))


# ----------------------------------------------------------------------------- reads
def _paged(table: str, where: list[str], params: list, page: int, size: int,
           order: str = "id DESC") -> dict[str, Any]:
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = _query(f"SELECT COUNT(*) AS n FROM {table}{clause}", params)[0]["n"]
    size = max(1, min(int(size), 500))
    page = max(1, int(page))
    rows = _query(f"SELECT * FROM {table}{clause} ORDER BY {order} LIMIT ? OFFSET ?", [*params, size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "pages": max(1, -(-total // size)), "items": rows}


def _date_range(where: list[str], params: list, date_from: str | None, date_to: str | None) -> None:
    if date_from:
        where.append("ts >= ?")
        params.append(dt.datetime.fromisoformat(date_from).timestamp())
    if date_to:
        where.append("ts < ?")
        params.append((dt.datetime.fromisoformat(date_to) + dt.timedelta(days=1)).timestamp())


def list_alerts(*, status: str = "", q: str = "", date_from: str = "", date_to: str = "",
                page: int = 1, size: int = 50) -> dict[str, Any]:
    where: list[str] = []
    params: list = []
    if status:
        where.append("status = ?")
        params.append(status)
    if q:
        where.append("(symbol LIKE ? OR reason LIKE ? OR ip LIKE ? OR ref_id LIKE ? OR payload LIKE ?)")
        params.extend([f"%{q}%"] * 5)
    _date_range(where, params, date_from or None, date_to or None)
    result = _paged("alerts", where, params, page, size)
    for row in result["items"]:
        row["payload"] = _loads(row["payload"])
    return result


def all_alerts_for_export(**filters: Any) -> list[dict[str, Any]]:
    result = list_alerts(**filters, page=1, size=500)
    items = result["items"]
    page = 2
    while page <= result["pages"]:
        items.extend(list_alerts(**filters, page=page, size=500)["items"])
        page += 1
    return items


def all_logs_for_export(level: str = "", q: str = "", activity: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    before = 0
    while True:
        chunk = list_logs(level=level, q=q, before_id=before, limit=1000, activity=activity)
        out.extend(chunk)
        if len(chunk) < 1000:
            return out
        before = chunk[-1]["id"]


def get_alert(alert_id: int) -> dict[str, Any] | None:
    rows = _query("SELECT * FROM alerts WHERE id = ?", (alert_id,))
    if not rows:
        return None
    row = rows[0]
    row["payload"] = _loads(row["payload"])
    if row.get("ref_id"):
        row["orders"] = [_order_row(o) for o in _query("SELECT * FROM orders WHERE ref_id = ? ORDER BY id", (row["ref_id"],))]
    return row


def _order_row(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("arguments", "result", "problems", "signal", "rh_order"):
        row[key] = _loads(row.get(key))
    return row


def list_orders(*, status: str = "", asset: str = "", live: str = "", q: str = "", date_from: str = "",
                date_to: str = "", page: int = 1, size: int = 50) -> dict[str, Any]:
    where: list[str] = ["broker = ?"]
    params: list = [_broker()]
    if status:
        where.append("status = ?")
        params.append(status)
    if asset:
        where.append("asset = ?")
        params.append(asset)
    if live in ("0", "1"):
        where.append("live = ?")
        params.append(int(live))
    if q:
        where.append("(symbol LIKE ? OR summary LIKE ? OR error LIKE ? OR ref_id LIKE ? OR tool LIKE ?)")
        params.extend([f"%{q}%"] * 5)
    _date_range(where, params, date_from or None, date_to or None)
    result = _paged("orders", where, params, page, size)
    result["items"] = [_order_row(r) for r in result["items"]]
    return result


def get_order(order_id: int) -> dict[str, Any] | None:
    rows = _query("SELECT * FROM orders WHERE id = ?", (order_id,))
    if not rows:
        return None
    row = _order_row(rows[0])
    if row.get("ref_id"):
        alerts = _query("SELECT * FROM alerts WHERE ref_id = ? ORDER BY id", (row["ref_id"],))
        for a in alerts:
            a["payload"] = _loads(a["payload"])
        row["alerts"] = alerts
    return row


def all_orders_for_export(**filters: Any) -> list[dict[str, Any]]:
    result = list_orders(**filters, page=1, size=500)
    items = result["items"]
    page = 2
    while page <= result["pages"]:
        items.extend(list_orders(**filters, page=page, size=500)["items"])
        page += 1
    return items


# What a member (not an administrator) sees on the Activity page: ProfitBridge's own lines about
# their account, first line only, without library errors, tracebacks or sign-in plumbing.
ACTIVITY_LOGGERS = ("bridge", "dashboard", "groww", "rh_client", "rh_login")
ACTIVITY_HIDDEN = (
    "%sign-in link created%", "%code received%", "%registering with Robinhood again%", "Logging at %",
    "Token refresh rejected%", "Token keep-alive failed%", "Worker error%", "Order tracking failed%",
    "Could not %", "%crashed%", "Request to %", "Response from %", "Calling %", "%Traceback%",
    # the email + password connection: every REST call and the sign-in plumbing
    "Robinhood POST %", "Robinhood GET %", "Robinhood answered %", "Robinhood asked to slow down%",
    "Robinhood asks to verify%", "Robinhood refused a verification code%", "Robinhood sign-in started%",
    "Robinhood login renewed%", "Robinhood did not confirm%",
)


def _activity_text(message: str) -> str:
    first = (message or "").split("\n", 1)[0].strip()
    return first[:500]


def list_logs(*, level: str = "", q: str = "", after_id: int = 0, before_id: int = 0,
              limit: int = 200, activity: bool = False) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list = []
    levels = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
    if activity:
        where.append(f"logger IN ({','.join('?' * len(ACTIVITY_LOGGERS))})")
        params.extend(ACTIVITY_LOGGERS)
        where.append("level IN ('INFO','WARNING','ERROR','CRITICAL')")
        for pattern in ACTIVITY_HIDDEN:
            where.append("message NOT LIKE ?")
            params.append(pattern)
    if level and level.upper() in levels:
        allowed = [name for name, n in levels.items() if n >= levels[level.upper()]]
        where.append(f"level IN ({','.join('?' * len(allowed))})")
        params.extend(allowed)
    if q:
        where.append("(message LIKE ? OR logger LIKE ?)")
        params.extend([f"%{q}%"] * 2)
    if after_id:
        where.append("id > ?")
        params.append(int(after_id))
    if before_id:
        where.append("id < ?")
        params.append(int(before_id))
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    limit = max(1, min(int(limit), 1000))
    order = "ASC" if after_id else "DESC"   # live tail: oldest first
    rows = _query(f"SELECT * FROM logs{clause} ORDER BY id {order} LIMIT ?", [*params, limit])
    if activity:
        rows = [{"id": r["id"], "ts": r["ts"], "level": r["level"], "message": _activity_text(r["message"])} for r in rows]
    return rows


# ----------------------------------------------------------------------------- stats
def _day_start(days_ago: int = 0) -> float:
    today = dt.datetime.combine(dt.date.today(), dt.time())
    return (today - dt.timedelta(days=days_ago)).timestamp()


def live_orders_sent_today() -> int:
    return _query("SELECT COUNT(*) AS n FROM orders WHERE live = 1 AND placed = 1 AND ts >= ? AND broker = ?",
                  (_day_start(), _broker()))[0]["n"]


def stats() -> dict[str, Any]:
    start = _day_start()
    mine = _broker()
    alerts_today = {r["status"]: r["n"] for r in _query(
        "SELECT status, COUNT(*) AS n FROM alerts WHERE ts >= ? GROUP BY status", (start,))}
    orders_today = {r["status"]: r["n"] for r in _query(
        "SELECT CASE WHEN placed = 1 THEN 'sent' ELSE status END AS status, COUNT(*) AS n FROM orders WHERE ts >= ? AND broker = ? GROUP BY 1",
        (start, mine))}
    totals = {
        "alerts": _query("SELECT COUNT(*) AS n FROM alerts")[0]["n"],
        "orders": _query("SELECT COUNT(*) AS n FROM orders WHERE broker = ?", (mine,))[0]["n"],
        "live_sent": _query("SELECT COUNT(*) AS n FROM orders WHERE live = 1 AND placed = 1 AND broker = ?", (mine,))[0]["n"],
        "logs": _query("SELECT COUNT(*) AS n FROM logs")[0]["n"],
        "errors_today": _query("SELECT COUNT(*) AS n FROM logs WHERE level IN ('ERROR','CRITICAL') AND ts >= ?",
                               (start,))[0]["n"],
    }

    days = 14
    series = []
    for i in range(days - 1, -1, -1):
        lo, hi = _day_start(i), _day_start(i - 1)
        a = _query("SELECT status, COUNT(*) AS n FROM alerts WHERE ts >= ? AND ts < ? GROUP BY status", (lo, hi))
        o = _query("SELECT CASE WHEN placed = 1 THEN 'sent' ELSE status END AS status, COUNT(*) AS n FROM orders"
                   " WHERE ts >= ? AND ts < ? AND broker = ? GROUP BY 1", (lo, hi, mine))
        a_map = {r["status"]: r["n"] for r in a}
        o_map = {r["status"]: r["n"] for r in o}
        series.append({
            "date": dt.date.fromtimestamp(lo).isoformat(),
            "alerts": sum(a_map.values()),
            "accepted": a_map.get("accepted", 0),
            "rejected": sum(v for k, v in a_map.items() if k != "accepted"),
            "sent": o_map.get("sent", 0),
            "dry_run": o_map.get("dry_run", 0),
            "failed": sum(v for k, v in o_map.items() if k not in ("sent", "dry_run")),
        })

    last_alert = _query("SELECT ts, ip FROM alerts WHERE status = 'accepted' ORDER BY id DESC LIMIT 1")
    remote_alerts = _query(
        "SELECT COUNT(*) AS n FROM alerts WHERE status = 'accepted' AND ip NOT IN ('127.0.0.1', '::1', 'localhost', '')")[0]["n"]
    top_symbols = _query(
        "SELECT symbol, COUNT(*) AS n FROM orders WHERE symbol IS NOT NULL AND ts >= ? AND broker = ? GROUP BY symbol ORDER BY n DESC LIMIT 6",
        (_day_start(29), mine))
    recent_orders = [_order_row(r) for r in _query("SELECT * FROM orders WHERE broker = ? ORDER BY id DESC LIMIT 8", (mine,))]
    recent_alerts = _query("SELECT id, ts, ip, status, reason, symbol, side, qty, asset, ref_id FROM alerts ORDER BY id DESC LIMIT 8")
    return {
        "alerts_today": alerts_today,
        "orders_today": orders_today,
        "totals": totals,
        "series": series,
        "top_symbols": top_symbols,
        "last_accepted_alert": last_alert[0] if last_alert else None,
        "remote_alerts": remote_alerts,
        "database_bytes": db_file().stat().st_size if db_file().exists() else 0,
        "recent_orders": recent_orders,
        "recent_alerts": recent_alerts,
    }


# ----------------------------------------------------------------------------- logging handler
class DBLogHandler(logging.Handler):
    """Writes log records into the logs table."""

    def __init__(self, level: int = logging.INFO):
        super().__init__(level)
        self._busy = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(self._busy, "on", False):  # never recurse
            return
        self._busy.on = True
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            if accounts.current.get() is not None:      # lines that belong to nobody stay in the log file
                add_log(record.created, record.levelname, record.name, message[:20000])
        except Exception:
            pass  # logging must never break the bridge
        finally:
            self._busy.on = False


# ----------------------------------------------------------------------------- portfolio history
def add_portfolio_point(account: str, *, value: float, cash: float | None = None, buying_power: float | None = None,
                        invested: float | None = None, open_pl: float | None = None, realized: float | None = None,
                        ts: float | None = None) -> None:
    _execute("INSERT INTO portfolio_points (ts, account, value, cash, buying_power, invested, open_pl, realized)"
             " VALUES (?,?,?,?,?,?,?,?)", (ts or time.time(), account, value, cash, buying_power, invested, open_pl, realized))


def last_portfolio_point(account: str) -> dict[str, Any] | None:
    rows = _query("SELECT * FROM portfolio_points WHERE account = ? ORDER BY ts DESC LIMIT 1", (account,))
    return rows[0] if rows else None


def portfolio_series(account: str, since: float = 0, max_points: int = 240) -> list[dict[str, Any]]:
    """Recorded account values from `since` until now, thinned to at most max_points (last value per time slot)."""
    first = _query("SELECT MIN(ts) AS t, MAX(ts) AS m, COUNT(*) AS n FROM portfolio_points WHERE account = ? AND ts >= ?",
                   (account, since))[0]
    if not first["n"]:
        return []
    columns = "ts, value, cash, invested, open_pl, realized"
    if first["n"] <= max_points:
        return _query(f"SELECT {columns} FROM portfolio_points WHERE account = ? AND ts >= ? ORDER BY ts", (account, since))
    slot = max(1.0, (first["m"] - first["t"]) / max_points)
    return _query(
        f"SELECT {columns} FROM portfolio_points WHERE id IN ("
        " SELECT MAX(id) FROM portfolio_points WHERE account = ? AND ts >= ? GROUP BY CAST((ts - ?) / ? AS INTEGER))"
        " ORDER BY ts", (account, since, first["t"], slot))


def filled_orders(account: str | None = None) -> list[dict[str, Any]]:
    """Real orders with a fill, oldest first (for profit and win-rate maths)."""
    where, params = "live = 1 AND placed = 1 AND filled_qty > 0 AND avg_price > 0 AND broker = ?", [_broker()]
    if account:
        where += " AND (account = ? OR account IS NULL)"
        params.append(account)
    return _query(f"SELECT id, ts, asset, symbol, side, option_id, filled_qty, avg_price, summary, account FROM orders"
                  f" WHERE {where} ORDER BY COALESCE(rh_updated, ts), id", params)


def execution_counts() -> dict[str, int]:
    row = _query(
        "SELECT COALESCE(SUM(filled_qty > 0), 0) AS executed,"
        " COALESCE(SUM(filled_qty > 0 AND ts >= ?), 0) AS executed_today,"
        " COALESCE(SUM(status IN ('working', 'partially_filled', 'awaiting_approval', 'sent')), 0) AS open_now,"
        " COUNT(*) AS placed FROM orders WHERE live = 1 AND placed = 1 AND broker = ?", (_day_start(), _broker()))[0]
    return {k: int(v or 0) for k, v in row.items()}
