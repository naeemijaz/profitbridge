"""What happened: alerts, orders and logs, with CSV and text exports."""

from __future__ import annotations

import csv
import io
import json
import re
import time

from fastapi import Depends, HTTPException
from fastapi.responses import Response

import config
from app.models import accounts
from app.models import database as db
from app.http.kernel import admin_only, api



# ============================================================================= alerts / orders / logs
@api.get("/alerts")
async def alerts(status: str = "", q: str = "", date_from: str = "", date_to: str = "", page: int = 1, size: int = 50):
    try:
        return db.list_alerts(status=status, q=q, date_from=date_from, date_to=date_to, page=page, size=size)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@api.get("/alerts/export.csv")
async def alerts_csv(status: str = "", q: str = "", date_from: str = "", date_to: str = ""):
    rows = db.all_alerts_for_export(status=status, q=q, date_from=date_from, date_to=date_to)
    out = io.StringIO()
    columns = ["id", "time", "status", "reason", "ip", "asset", "symbol", "side", "qty", "ref_id", "payload"]
    writer = csv.writer(out)
    writer.writerow(columns)
    for r in rows:
        r = dict(r, time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])), payload=json.dumps(r.get("payload")))
        writer.writerow([r.get(c, "") for c in columns])
    name = f"profitbridge-alerts-{time.strftime('%Y%m%d-%H%M%S')}.csv"
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.get("/alerts/{alert_id}")
async def alert(alert_id: int):
    row = db.get_alert(alert_id)
    if not row:
        raise HTTPException(status_code=404, detail="Alert not found")
    return row


@api.get("/orders")
async def order_list(status: str = "", asset: str = "", live: str = "", q: str = "", date_from: str = "",
                     date_to: str = "", page: int = 1, size: int = 50):
    try:
        return db.list_orders(status=status, asset=asset, live=live, q=q, date_from=date_from, date_to=date_to,
                              page=page, size=size)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@api.get("/orders/export.csv")
async def orders_csv(status: str = "", asset: str = "", live: str = "", q: str = "", date_from: str = "",
                     date_to: str = ""):
    rows = db.all_orders_for_export(status=status, asset=asset, live=live, q=q, date_from=date_from, date_to=date_to)
    out = io.StringIO()
    columns = ["id", "time", "source", "live", "status", "summary", "asset", "symbol", "side", "qty", "order_type",
               "limit_price", "stop_price", "tool", "error", "note", "ref_id", "option_id"]
    writer = csv.writer(out)
    writer.writerow(columns)
    for r in rows:
        r = dict(r, time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])))
        writer.writerow([r.get(c, "") for c in columns])
    name = f"profitbridge-orders-{time.strftime('%Y%m%d-%H%M%S')}.csv"
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.get("/orders/{order_id}")
async def order_detail(order_id: int):
    row = db.get_order(order_id)
    if not row:
        raise HTTPException(status_code=404, detail="Order not found")
    return row


def _members_view() -> bool:
    """Members see their activity; administrators see every technical line."""
    return not accounts.require().is_admin


@api.get("/logs")
async def logs(level: str = "", q: str = "", after_id: int = 0, before_id: int = 0, limit: int = 200):
    activity = _members_view()
    return {"activity": activity,
            "items": db.list_logs(level=level, q=q, after_id=after_id, before_id=before_id, limit=limit, activity=activity)}


@api.get("/logs/export.txt")
async def logs_txt(level: str = "", q: str = ""):
    activity = _members_view()
    rows = db.all_logs_for_export(level=level, q=q, activity=activity)
    if activity:
        lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['ts']))} {r['level']:<8} {r['message']}"
                 for r in reversed(rows)]
    else:
        lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['ts']))} {r['level']:<8} {r['logger']}: {r['message']}"
                 for r in reversed(rows)]
    name = f"profitbridge-{'activity' if activity else 'logs'}-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    return Response("\n".join(lines) + "\n", media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ============================================================================= server log (administrators)
_ENTRY_START = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d{3} (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+([^:]+): ?(.*)$")
_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


def _server_log_entries(tail_bytes: int = 2_000_000) -> list[dict]:
    """The newest part of storage/logs/bridge.log as entries (a traceback stays with its line).
    This file has every account's lines, plus lines that belong to no account (start-up, webhook)."""
    path = config.LOG_DIR / "bridge.log"
    if not path.exists():
        return []
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - tail_bytes))
        text = fh.read().decode("utf-8", errors="replace")
    lines = text.splitlines()
    if size > tail_bytes and lines:
        lines = lines[1:]                      # the first line was cut in half
    entries: list[dict] = []
    for raw in lines:
        m = _ENTRY_START.match(raw)
        if m:
            entries.append({"time": m.group(1), "level": m.group(2), "logger": m.group(3).strip(), "message": m.group(4)})
        elif entries:
            entries[-1]["message"] += "\n" + raw
    return entries


@api.get("/admin/server-log", dependencies=[Depends(admin_only)])
async def server_log(level: str = "", q: str = "", limit: int = 300):
    floor = _LEVELS.get(level.upper(), 0)
    needle = q.lower()
    out = [e for e in _server_log_entries()
           if _LEVELS.get(e["level"], 0) >= floor and (not needle or needle in (e["message"] + " " + e["logger"]).lower())]
    limit = max(1, min(int(limit), 2000))
    return {"file": str(config.LOG_DIR / "bridge.log"), "items": list(reversed(out[-limit:]))}


@api.get("/admin/server-log.txt", dependencies=[Depends(admin_only)])
async def server_log_txt():
    path = config.LOG_DIR / "bridge.log"
    body = path.read_bytes() if path.exists() else b""
    name = f"profitbridge-server-log-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    return Response(body, media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
