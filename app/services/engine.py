"""
The order engine: everything that turns a checked signal into a real order.

  journal()          save an order attempt to storage/logs/orders.jsonl and the orders table
  execute_signal()   build the broker call, validate it, and (unless dry run) send it
  Bridge             one per account: its broker session, order queue, token keep-alive
                     and the task that follows every placed order until it is finished
  get_bridge()       the bridge of an account, started on first use

The engine never imports the web layer. bootstrap/application.py hands these functions
to the controllers, so there is only one direction of dependency.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app import brokers
from app.brokers import groww as groww_client
from app.brokers import robinhood as rh_client
from app.brokers import groww_multi as gw_multi
from app.brokers import robinhood_both as rh_both
from app.brokers import robinhood_login as rh_login
from app.brokers.robinhood import LoginRequired, TokenManager
from app.models import accounts
from app.models import database as db
from app.services import orders
from app.services import signals
import config

log = logging.getLogger("bridge")


def journal(entry: dict[str, Any], *, source: str = "webhook", live: bool = False) -> dict[str, Any]:
    """Save an order attempt: logs/orders.jsonl + the orders table."""
    entry.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    user = accounts.current.get()
    ordered = {"time": entry["time"], "user": user.id if user else None, "source": source, "live": live, **entry}
    try:
        with config.JOURNAL_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ordered, default=str) + "\n")
    except OSError:
        log.exception("Could not write %s", config.JOURNAL_FILE)
    if entry.get("summary"):
        try:
            entry["db_id"] = db.add_order(entry, source=source, live=live)
        except Exception:
            log.exception("Could not save order to the database")
    return entry


def save_alert(**fields: Any) -> None:
    try:
        db.add_alert(**fields)
    except Exception:
        log.exception("Could not save alert to the database")


# ----------------------------------------------------------------------------- order engine
_tools_cache: dict[str, Any] = {"at": 0.0, "tools": []}
TOOLS_CACHE_SECONDS = 600


def is_groww(session) -> bool:
    return isinstance(session, (groww_client.GrowwSession, gw_multi.MultiSession))


def has_fixed_tools(session) -> bool:
    """Groww and the Robinhood email + password connection answer a fixed list of tools that
    lives in their own file. Only Robinhood's Agentic server has a list to fetch."""
    return callable(getattr(session, "saved_tools", None))


async def _fresh_tools(session) -> list[dict[str, Any]]:
    if has_fixed_tools(session):
        return session.saved_tools()
    if time.time() - _tools_cache["at"] > TOOLS_CACHE_SECONDS or not _tools_cache["tools"]:
        tools = await rh_client._list_tools(session)
        rh_client.save_tools(tools)
        _tools_cache.update(at=time.time(), tools=tools)
    return _tools_cache["tools"]


def _walk_dicts(node: Any):
    """Every dict inside a tool result, however deeply nested."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk_dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_dicts(item)


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes")


_account_cache = accounts.PerUser("trading_account")   # the tradable account, found once per user


async def resolve_account_number(session) -> str:
    """The account chosen in Settings, or the one account the broker lets the agent trade."""
    if is_groww(session):
        # one account per connected Groww login: the one the person chose, else the first
        if isinstance(session, gw_multi.MultiSession):
            return gw_multi.account_of(session.trading_slot())
        return session.account_number
    if config.ACCOUNT_NUMBER:
        return config.ACCOUNT_NUMBER
    if "number" in _account_cache:
        return _account_cache["number"]

    result = rh_client.result_to_dict(await session.call_tool("get_accounts", {}))
    tradable = []
    for item in _walk_dicts([result.get("content"), result.get("structured")]):
        number = item.get("account_number")
        if number and _truthy(item.get("agentic_allowed")) and str(number) not in tradable:
            tradable.append(str(number))
    if len(tradable) != 1:
        raise orders.TemplateError(
            f"Found {len(tradable)} accounts the agent may trade. Choose the trading account in Settings."
        )
    _account_cache["number"] = tradable[0]
    log.info("Using Robinhood account ...%s (the agent-tradable one)", tradable[0][-4:])
    return tradable[0]


async def resolve_option_id(session, signal: orders.Signal) -> str:
    """Find the option contract id from symbol + expiration + strike + call/put."""
    e = signal.extra
    strike = float(e["strike"])
    args = {
        "chain_symbol": signal.symbol,
        "expiration_dates": e["expiration"],
        "strike_price": f"{strike:.4f}",
        "type": e["option_type"],
        "state": "active",
    }
    result = rh_client.result_to_dict(await session.call_tool("get_option_instruments", args))
    if result["is_error"]:
        raise orders.TemplateError(f"Option lookup failed: {result['content']}")

    matches: dict[str, dict[str, Any]] = {}
    for item in _walk_dicts([result.get("content"), result.get("structured")]):
        option_id = item.get("id")
        if not option_id or not any(k in item for k in ("strike_price", "expiration_date", "type")):
            continue
        try:
            if "strike_price" in item and abs(float(item["strike_price"]) - strike) > 1e-6:
                continue
        except (TypeError, ValueError):
            continue
        if "expiration_date" in item and str(item["expiration_date"]) != e["expiration"]:
            continue
        if "type" in item and str(item["type"]).lower() != e["option_type"]:
            continue
        matches[str(option_id)] = item

    tradable = [i for i, item in matches.items() if str(item.get("tradability", "tradable")).lower() == "tradable"]
    found = tradable or list(matches)
    contract = f"{signal.symbol} {e['expiration']} {strike:g} {e['option_type']}"
    if not found:
        raise orders.TemplateError(f"No active option contract found for {contract}")
    if len(found) > 1:
        raise orders.TemplateError(
            f"{len(found)} contracts match {contract} (e.g. AM/PM index chains). Send 'option_id' in the alert instead."
        )
    return found[0]


def _robinhood_error(outcome: dict[str, Any], label: str = "Robinhood") -> str:
    """Plain message from a failed broker answer, e.g. 'Not enough buying power.'"""
    for item in outcome.get("content") or []:
        if isinstance(item, dict):
            for key in ("detail", "message", "error"):
                if isinstance(item.get(key), str):
                    return f"{label} refused the order: {item[key]}"
        if isinstance(item, str):
            start = item.find("{")
            if start >= 0:
                try:
                    body = json.loads(item[start:])
                    for key in ("detail", "message", "error"):
                        if isinstance(body.get(key), str):
                            return f"{label} refused the order: {body[key]}"
                except ValueError:
                    pass
            return f"{label} refused the order: {item[:300]}"
    return f"{label} refused the order."


def _approval_note(outcome: dict[str, Any]) -> str | None:
    for item in _walk_dicts([outcome.get("content"), outcome.get("structured")]):
        if _truthy(item.get("customer_approval_required")):
            return "Waiting for your approval in the Robinhood app (Trade approvals is on)"
    return None


def _num(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def order_facts(order: dict[str, Any]) -> dict[str, Any]:
    """The fields we track from an order as Robinhood reports it."""
    filled = _num(order.get("cumulative_quantity", order.get("processed_quantity", order.get("filled_quantity"))))
    avg = _num(order.get("average_price", order.get("average_fill_price")))
    state = str(order.get("state") or "").lower() or None
    if avg is None and state == "filled":
        avg = _num(order.get("price") or order.get("processed_premium"))
    return {"order_id": str(order.get("id")) if order.get("id") else None, "state": state,
            "filled_qty": filled, "avg_price": avg, "order": order}


def extract_rh(outcome: dict[str, Any]) -> dict[str, Any]:
    """Find the order (or the approval request) inside Robinhood's answer to a place_* call."""
    nodes = list(_walk_dicts([outcome.get("structured"), outcome.get("content")]))
    for d in nodes:
        order = d.get("order")
        if isinstance(order, dict) and order.get("id"):
            return order_facts(order)
    for d in nodes:
        approval = d.get("approval")
        if isinstance(approval, dict):
            approval_id = approval.get("approval_id") or approval.get("id")
            return {"approval_id": str(approval_id) if approval_id else None, "state": "awaiting_approval", "order": approval}
    for d in nodes:  # other shapes: the order itself at the top level
        if d.get("id") and d.get("state") and (d.get("symbol") or d.get("legs") or d.get("side")):
            return order_facts(d)
        if d.get("approval_id"):
            return {"approval_id": str(d["approval_id"]), "state": "awaiting_approval", "order": d}
    return {}


def apply_rh(entry: dict[str, Any], outcome: dict[str, Any]) -> None:
    """Set status / fill details on a journal entry from Robinhood's answer."""
    rh = extract_rh(outcome)
    entry["placed"] = True
    entry["rh"] = rh
    if rh.get("approval_id") or (not rh.get("order_id") and _approval_note(outcome)):
        entry["status"] = "awaiting_approval"
        entry["note"] = "Waiting for your approval in the Robinhood app (Trade approvals is on)."
    elif rh.get("order_id"):
        entry["status"] = db.status_from_state(rh.get("state"), rh.get("filled_qty"))
    else:
        entry["status"] = "sent"  # accepted, but no order id to follow


def _session_source(tokens):
    """The bridge's shared session, or a private one for command-line use."""
    user = accounts.current.get()
    own = bridges.get(user.id) if user else None
    if own is not None and tokens is own.tokens:
        return own.rh, False
    if isinstance(tokens, gw_multi.MultiTokens):
        return gw_multi.MultiSession(tokens), True
    if isinstance(tokens, groww_client.GrowwTokens):
        return groww_client.GrowwSession(tokens), True
    if isinstance(tokens, rh_both.BothTokens):
        return rh_both.BothSession(tokens), True
    if isinstance(tokens, rh_login.LoginTokens):
        return rh_login.LoginSession(tokens), True
    return rh_client.SharedSession(tokens), True


async def execute_signal(signal: orders.Signal, tokens, *, dry_run: bool, account: str | None = None) -> dict[str, Any]:
    """Build the tool call and (unless dry_run) send it. Returns the journal entry.

    `account`: the broker account the order goes to. Left out, it is the person's trading
    account. A ticker subscription passes the account that was chosen for it.

    Dry run also talks to the broker, but only with read-only tools (tool list,
    accounts, option lookup), so the arguments are checked against the real schema.
    """
    entry: dict[str, Any] = {"ref_id": signal.ref_id, "summary": signal.summary(), "signal": signal.to_dict()}
    rh, private = _session_source(tokens)
    label = brokers.broker_label()
    try:
        templates = orders.load_templates()
        template = templates.get(signal.asset) or {}
        if orders.is_placeholder_tool(template.get("tool")):
            raise orders.TemplateError(
                f"orders.json '{signal.asset}.tool' is not set yet. Run 'manage.bat tools' and put the real tool name."
            )

        async with rh.use() as session:
            if not orders.needs_account(templates, signal.asset):
                account = None
            elif not account:
                account = await resolve_account_number(session)
            if orders.needs_option_lookup(signal, templates):
                signal.extra["option_id"] = await resolve_option_id(session, signal)
                entry["option_id"] = signal.extra["option_id"]

            tool, arguments = orders.build_tool_call(signal, templates, account)
            entry.update(tool=tool, arguments=arguments)

            # With both Robinhood connections the order goes through the one the account
            # belongs to, and is checked against that connection's own tool list.
            if hasattr(session, "target_for"):
                session = await session.target_for(account)

            tool_info = orders.find_tool(await _fresh_tools(session), tool)
            if not tool_info:
                entry.update(status="rejected", error=f"{label} has no tool named '{tool}'."
                                                      + ("" if has_fixed_tools(session) else " Run 'manage.bat tools'."))
                return entry
            problems = orders.validate_args(tool_info.get("input_schema"), arguments)
            if problems:
                entry.update(status="rejected", error=f"arguments do not match {label}'s schema", problems=problems)
                return entry

            if dry_run:
                entry["status"] = "dry_run"
                return entry

            # ---- the only line that places a real order ----
            result = await session.call_tool(tool, arguments)

        outcome = rh_client.result_to_dict(result)
        entry["result"] = outcome
        if not outcome["is_error"]:
            apply_rh(entry, outcome)
            return entry
        entry["status"] = "failed"
        if outcome["is_error"]:
            entry["error"] = _robinhood_error(outcome, label)
            low = entry["error"].lower()
            if "buying power" in low or "insufficient" in low or "margin" in low:
                entry["note"] = (f"This account does not have enough money for the order. "
                                 f"Add money to it in the {label} app, then try again.")
        note = _approval_note(outcome)
        if note and not outcome["is_error"]:
            entry["note"] = note
        return entry

    except Exception as exc:
        # Errors raised inside the MCP session arrive wrapped in exception groups.
        leaf = _leaf_exception(exc)
        if isinstance(leaf, orders.TemplateError):
            entry.update(status="config_error", error=str(leaf))
        elif isinstance(leaf, LoginRequired):
            entry.update(status="login_required", error=str(leaf))
        else:  # network etc.
            log.exception("Order %s crashed", signal.ref_id)
            entry.update(status="error", error=f"{type(leaf).__name__}: {leaf}")
    finally:
        if private:
            await rh.close()
    return entry


def _leaf_exception(exc: BaseException) -> BaseException:
    while getattr(exc, "exceptions", None):
        exc = exc.exceptions[0]
    return exc


# ----------------------------------------------------------------------------- worker
@dataclass
class Job:
    signal: orders.Signal
    done: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())


class Bridge:
    """Everything that runs for one account: its broker session, order queue and trackers."""

    def __init__(self, user: accounts.User) -> None:
        self.user = user
        self.ctx = accounts.context_for(user)       # background tasks run as this user
        self.broker = brokers.broker(user.id)
        self.broker_label = brokers.info_for(self.broker)["broker_label"]
        if self.broker == brokers.GROWW:
            # one or several Groww logins, each its own account; one session routes every call
            self.tokens = gw_multi.MultiTokens(gw_multi.stores(user.id), user.id)
            self.rh = gw_multi.MultiSession(self.tokens)
        else:
            # Robinhood has two ways in, each with its own login file, and a person may have
            # one or both connected. One session routes every call to the right one.
            self.tokens = rh_both.BothTokens(
                TokenManager(rh_client.AuthStore(accounts.robinhood_file(user.id))),
                {slot: rh_login.LoginTokens(rh_client.AuthStore(accounts.robinhood_login_file(user.id, slot)))
                 for slot in rh_both.LOGINS})
            self.rh = rh_both.BothSession(self.tokens)
        self.guards = orders.Guards()
        self.queue: asyncio.Queue[Job] = asyncio.Queue(maxsize=100)
        self.last_result: dict[str, Any] | None = None
        self.login_problem: str | None = None
        self._tasks: list[asyncio.Task] = []
        self._track_now = asyncio.Event()
        self.signal_lock = asyncio.Lock()          # one admin signal at a time in this account
        self._next_check: dict[int, float] = {}

    def start(self) -> None:
        self.guards._live_today = self.ctx.run(db.live_orders_sent_today)  # survive restarts
        self._tasks = [asyncio.create_task(job(), context=self.ctx)
                       for job in (self._worker, self._keep_login_alive, self._track_orders)]

    async def run(self, func, *args):
        """Run a coroutine function as this bridge's user and wait for it."""
        return await asyncio.create_task(func(*args), context=self.ctx)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.rh.close()

    def track_soon(self) -> None:
        """Called right after an order is placed so its state is followed at once."""
        self._track_now.set()

    # ------------------------------------------------------------------ order tracking
    async def _track_orders(self) -> None:
        """Follow every real order at Robinhood until it is filled, cancelled or rejected."""
        try:
            self._backfill()
        except Exception:
            log.exception("Could not prepare old orders for tracking")
        while True:
            try:
                rows = db.orders_to_track()
                now = time.time()
                due = [r for r in rows if self._next_check.get(r["id"], 0) <= now]
                for row in due:
                    try:
                        await self._check_order(row)
                    except LoginRequired as exc:
                        self.login_problem = str(exc)
                        break
                    except Exception as exc:  # noqa: BLE001 - try again later
                        log.info("Could not read order #%s from %s yet (%s)", row["id"], self.broker_label,
                                 type(_leaf_exception(exc)).__name__)
                    age = now - row["ts"]
                    self._next_check[row["id"]] = time.time() + (2 if age < 120 else 6 if age < 1800 else 30 if age < 86400 else 300)
                for key in [k for k in self._next_check if k not in {r["id"] for r in rows}]:
                    del self._next_check[key]
                signals.reconcile()             # filled signal orders -> shares and money of the subscription
            except Exception:
                log.exception("Order tracking failed (will retry)")
            self._track_now.clear()
            try:
                await asyncio.wait_for(self._track_now.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass

    def _backfill(self) -> None:
        """Orders placed before tracking existed: read the order id from the saved answer."""
        for row in db.orders_to_track(max_age_days=30):
            if row.get("rh_order_id") or row.get("approval_id") or not isinstance(row.get("result"), dict):
                continue
            rh = extract_rh(row["result"])
            if rh.get("order_id") or rh.get("approval_id"):
                db.update_order_tracking(row["id"], rh_order_id=rh.get("order_id"), approval_id=rh.get("approval_id"),
                                         rh_state=rh.get("state"), account=(row.get("arguments") or {}).get("account_number"))

    async def _check_order(self, row: dict[str, Any]) -> None:
        account = row.get("account") or (row.get("arguments") or {}).get("account_number")
        if not account:
            return
        tool = "get_option_orders" if row.get("asset") == "option" else "get_equity_orders"
        order_id = row.get("rh_order_id")

        if not order_id and row.get("approval_id"):
            # An approved order is placed under its approval id (ref_id of the new order).
            since = time.strftime("%Y-%m-%d", time.gmtime(row["ts"] - 86400))
            data = rh_client.result_to_dict(await self.rh.call_tool(tool, {"account_number": account, "created_at_gte": since}))
            for d in _walk_dicts([data.get("structured"), data.get("content")]):
                if d.get("id") and str(d.get("ref_id")) == str(row["approval_id"]):
                    order_id = str(d["id"])
                    break
            if not order_id:
                if time.time() - row["ts"] > 86400:
                    db.update_order_tracking(row["id"], status="approval_expired", rh_updated=time.time(),
                                             note="The approval was not given within a day.")
                    log.info("Order #%s: approval expired", row["id"])
                return
            db.update_order_tracking(row["id"], rh_order_id=order_id)
            log.info("Order #%s was approved in the Robinhood app", row["id"])
        if not order_id:
            return

        data = rh_client.result_to_dict(await self.rh.call_tool(tool, {"account_number": account, "order_id": order_id}))
        if data["is_error"]:
            return
        order = next((d for d in _walk_dicts([data.get("structured"), data.get("content")]) if str(d.get("id")) == order_id), None)
        if not order:
            return
        facts = order_facts(order)
        status = db.status_from_state(facts["state"], facts["filled_qty"])
        changed = (status != row["status"] or facts["state"] != row.get("rh_state")
                   or facts["filled_qty"] != row.get("filled_qty") or facts["avg_price"] != row.get("avg_price"))
        if not changed:
            return
        note = row.get("note")
        if status != "awaiting_approval" and note and "approval" in note.lower():
            note = None
        db.update_order_tracking(row["id"], status=status, rh_state=facts["state"], filled_qty=facts["filled_qty"],
                                 avg_price=facts["avg_price"], rh_updated=time.time(), rh_order=order, note=note)
        if status != row["status"]:
            detail = ""
            if facts["filled_qty"]:
                detail = f" {facts['filled_qty']:g}" + (f" at {facts['avg_price']:g}" if facts["avg_price"] else "")
            log.info("Order #%s %s: %s%s", row["id"], row.get("summary") or "", status.replace("_", " "), detail)

    async def _worker(self) -> None:
        while True:
            job = await self.queue.get()
            try:
                dry_run = config.DRY_RUN
                entry = await execute_signal(job.signal, self.tokens, dry_run=dry_run)
                if entry.get("placed"):
                    self.guards.count_live_order()
                    self.login_problem = None
                if entry.get("status") == "login_required":
                    self.login_problem = entry.get("error")
                journal(entry, source="webhook", live=not dry_run)
                self.last_result = {k: entry.get(k) for k in ("time", "ref_id", "summary", "status", "error")}
                level = logging.INFO if entry.get("placed") or entry["status"] == "dry_run" else logging.WARNING
                if entry.get("placed"):
                    self.track_soon()
                log.log(level, "[%s] %s -> %s %s", entry["ref_id"][:8], entry["summary"], entry["status"],
                        entry.get("error") or entry.get("note") or "")
                if not job.done.done():
                    job.done.set_result(entry)
            except Exception as exc:  # never let the worker die
                log.exception("Worker error")
                if not job.done.done():
                    job.done.set_exception(exc)
            finally:
                self.queue.task_done()

    async def _keep_login_alive(self) -> None:
        """Refresh the access token before it expires so it never goes stale.

        Robinhood: the refresh token (both ways of connecting). Groww: a new access token from
        the API key.
        """
        last_warning = 0.0
        while True:
            try:
                has_any = getattr(self.tokens, "has_any", None)
                if not (has_any() if has_any else self.tokens.store.path.exists()):     # never connected
                    await asyncio.sleep(300)
                    continue
                if await self.tokens.refresh_if_expiring(within_seconds=900):
                    self.login_problem = None
            except LoginRequired as exc:
                self.login_problem = str(exc)
                if time.time() - last_warning > 3600:
                    log.warning("%s", exc)
                    last_warning = time.time()
            except Exception:
                log.exception("Token keep-alive failed (will retry)")
            await asyncio.sleep(300)


bridges: dict[int, Bridge] = {}


def get_bridge(user: accounts.User | None = None) -> Bridge:
    """The bridge of this user (default: the current one). Created and started on first use."""
    user = user or accounts.require()
    found = bridges.get(user.id)
    if found is None:
        found = bridges[user.id] = Bridge(user)
        found.start()
    return found


async def rebuild_bridge(user: accounts.User) -> Bridge:
    """After the country (and so the broker) changed: throw the old session away and start fresh."""
    await drop_bridge(user.id)
    return get_bridge(user)


async def drop_bridge(user_id: int) -> None:
    found = bridges.pop(user_id, None)
    if found:
        await found.stop()


# ----------------------------------------------------------------------------- what the signal runner needs
SIGNAL_CTX: dict[str, Any] = {
    "get_bridge": get_bridge, "execute_signal": execute_signal, "journal": journal,
    "resolve_account": resolve_account_number, "walk": _walk_dicts, "leaf": _leaf_exception,
}
