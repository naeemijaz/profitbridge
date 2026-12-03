"""What happened: alerts, orders and logs, with CSV and text exports."""

from __future__ import annotations

import csv
import io
import json
import time

from fastapi import HTTPException
from fastapi.responses import Response

from app.models import database as db
from app.http.kernel import api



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


@api.get("/logs")
async def logs(level: str = "", q: str = "", after_id: int = 0, before_id: int = 0, limit: int = 200):
    return {"items": db.list_logs(level=level, q=q, after_id=after_id, before_id=before_id, limit=limit)}


@api.get("/logs/export.txt")
async def logs_txt(level: str = "", q: str = ""):
    rows = db.all_logs_for_export(level=level, q=q)
    lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['ts']))} {r['level']:<8} {r['logger']}: {r['message']}"
             for r in reversed(rows)]
    name = f"profitbridge-logs-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    return Response("\n".join(lines) + "\n", media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
