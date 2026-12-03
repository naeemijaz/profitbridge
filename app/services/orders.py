"""
Turns a TradingView alert into a broker tool call (Robinhood in the US, Groww in India).

1. parse_signal()   - read + check the alert JSON
2. Guards           - cooldown, duplicate id, daily limit
3. build_tool_call() - fill the template from orders.json with the alert values
4. validate_args()  - check the filled arguments against Robinhood's own tool schema
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import jsonschema

import config

SIDES = {"buy", "sell"}
ORDER_TYPES = {"market", "limit", "stop_market", "stop_limit"}
ORDER_TYPE_ALIASES = {"stop": "stop_market", "stoplimit": "stop_limit", "mkt": "market", "lmt": "limit"}
OPTION_TYPES = {"call", "put"}
POSITION_EFFECTS = {"open", "close"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# US tickers are short (SPY). Indian trading symbols are longer and may contain & (M&M).
SYMBOL_RE = re.compile(r"^[A-Z0-9.\-/&]{1,24}$")
PLACEHOLDER_ONLY = re.compile(r"^\{([a-zA-Z0-9_]+)\}$")
PLACEHOLDER_ANY = re.compile(r"\{([a-zA-Z0-9_]+)\}")

# Fields that never go into templates or logs.
PRIVATE_FIELDS = {"secret", "passphrase"}
# Never taken from the alert (set by the bridge itself).
RESERVED_FIELDS = {"account_number", "ref_id"}


class SignalError(ValueError):
    """The alert is wrong or not allowed. Sent back as HTTP 400."""


class TemplateError(ValueError):
    """orders.json is wrong or the alert is missing a field the template needs."""


@dataclass
class Signal:
    asset: str
    symbol: str
    side: str
    qty: float
    order_type: str
    limit_price: float | None = None
    stop_price: float | None = None
    price: float | None = None
    alert_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    ref_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    received_at: float = field(default_factory=time.time)

    def summary(self) -> str:
        price = f" @ {self.limit_price}" if self.limit_price is not None else ""
        what = self.symbol
        if self.asset == "option":
            e = self.extra
            if e.get("expiration"):
                what = f"{self.symbol} {e.get('expiration')} {_fmt_num(float(e.get('strike')))} {str(e.get('option_type')).upper()}"
            what += f" to {e.get('position_effect', 'open')}"
        return f"{self.side.upper()} {_fmt_num(self.qty)} {what} ({self.asset}, {self.order_type}{price})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset": self.asset,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "order_type": self.order_type,
            "limit_price": self.limit_price,
            "stop_price": self.stop_price,
            "price": self.price,
            "alert_id": self.alert_id,
            "extra": self.extra,
            "ref_id": self.ref_id,
        }


# =============================================================================
# 1. Parse the alert
# =============================================================================
def _fmt_num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _number(value: Any, name: str, required: bool = False) -> float | None:
    if value is None or (isinstance(value, str) and value.strip() in ("", "NaN", "nan")):
        if required:
            raise SignalError(f"'{name}' is required")
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except ValueError:
        raise SignalError(f"'{name}' must be a number, got {value!r}") from None
    if math.isnan(number) or math.isinf(number):
        raise SignalError(f"'{name}' must be a real number")
    return number


def parse_signal(payload: dict[str, Any], *, available_assets: set[str], enforce_limits: bool = True) -> Signal:
    """enforce_limits=False is used for orders you place by hand in the dashboard."""
    if not isinstance(payload, dict):
        raise SignalError("Alert message must be a JSON object")

    asset = str(payload.get("asset") or "stock").strip().lower()
    if asset not in available_assets:
        raise SignalError(f"asset '{asset}' has no template in orders.json (have: {', '.join(sorted(available_assets))})")

    # TradingView {{ticker}} can be "AAPL" or with exchange "NASDAQ:AAPL"
    raw_symbol = str(payload.get("symbol") or payload.get("ticker") or "").strip().upper()
    symbol = raw_symbol.split(":")[-1]
    if not symbol or not SYMBOL_RE.match(symbol):
        raise SignalError(f"bad symbol {raw_symbol!r}")
    if enforce_limits and config.ALLOWED_SYMBOLS and symbol not in config.ALLOWED_SYMBOLS:
        raise SignalError(f"symbol {symbol} is not in ALLOWED_SYMBOLS")

    side = str(payload.get("side") or payload.get("action") or "").strip().lower()
    if side not in SIDES:
        raise SignalError(f"side must be buy or sell, got {side!r}")

    qty_value = payload.get("qty", payload.get("quantity", payload.get("contracts")))
    qty = _number(qty_value, "qty", required=True)
    assert qty is not None
    if qty <= 0:
        raise SignalError("qty must be more than 0")
    if not float(qty).is_integer():
        from app import brokers

        if not brokers.info()["fractional"]:
            raise SignalError(f"{brokers.broker_label()} trades whole shares only, so qty must be a whole number")
    if enforce_limits and config.MAX_QTY and qty > config.MAX_QTY:
        raise SignalError(f"qty {_fmt_num(qty)} is above MAX_QTY ({_fmt_num(config.MAX_QTY)})")

    order_type = str(payload.get("order_type") or payload.get("type") or "market").strip().lower().replace("-", "_")
    order_type = ORDER_TYPE_ALIASES.get(order_type, order_type)
    if order_type not in ORDER_TYPES:
        raise SignalError(f"order_type must be one of {', '.join(sorted(ORDER_TYPES))}")

    limit_price = _number(payload.get("limit_price"), "limit_price")
    stop_price = _number(payload.get("stop_price"), "stop_price")
    price = _number(payload.get("price"), "price")
    if order_type in ("limit", "stop_limit") and limit_price is None:
        raise SignalError(f"{order_type} order needs 'limit_price'")
    if order_type in ("stop_market", "stop_limit") and stop_price is None:
        raise SignalError(f"{order_type} order needs 'stop_price'")
    for name, value in (("limit_price", limit_price), ("stop_price", stop_price), ("price", price)):
        if value is not None and value <= 0:
            raise SignalError(f"{name} must be more than 0")

    if enforce_limits and config.MAX_ORDER_USD:
        from app import brokers

        sign = brokers.symbol()
        ref_price = limit_price or price or stop_price
        if ref_price is None:
            raise SignalError("MAX_ORDER_USD is on, so the alert must include 'price' (use {{close}})")
        multiplier = 100 if asset == "option" else 1
        value = ref_price * qty * multiplier
        if value > config.MAX_ORDER_USD:
            raise SignalError(f"order value {sign}{value:,.2f} is above the largest order value "
                              f"({sign}{config.MAX_ORDER_USD:,.2f})")

    known = {
        "asset", "symbol", "ticker", "side", "action", "qty", "quantity", "contracts",
        "order_type", "type", "limit_price", "stop_price", "price", "id",
    } | PRIVATE_FIELDS | RESERVED_FIELDS
    extra = {k: v for k, v in payload.items() if k not in known}

    if asset == "option":
        from app import brokers

        if not brokers.info()["options"]:
            raise SignalError(f"{brokers.broker_label()} option orders are not supported in ProfitBridge yet")
        _check_option_fields(extra, side, qty)
    else:
        _check_session(extra, order_type, qty)

    alert_id = payload.get("id")
    return Signal(
        asset=asset,
        symbol=symbol,
        side=side,
        qty=qty,
        order_type=order_type,
        limit_price=limit_price,
        stop_price=stop_price,
        price=price,
        alert_id=str(alert_id) if alert_id not in (None, "") else None,
        extra=extra,
    )


MARKET_HOURS = {"regular_hours", "extended_hours", "all_day_hours"}
MARKET_HOURS_ALIASES = {"regular": "regular_hours", "extended": "extended_hours", "pre": "extended_hours", "post": "extended_hours",
                        "after_hours": "extended_hours", "overnight": "all_day_hours", "24h": "all_day_hours", "24_hour": "all_day_hours"}


def _check_session(extra: dict[str, Any], order_type: str, qty: float) -> None:
    """Robinhood runs only limit orders outside regular hours, and only for whole shares."""
    raw = extra.get("market_hours")
    if raw in (None, ""):
        return
    session = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    session = MARKET_HOURS_ALIASES.get(session, session)
    if session not in MARKET_HOURS:
        raise SignalError("market_hours must be regular_hours, extended_hours or all_day_hours")
    extra["market_hours"] = session
    if session != "regular_hours":
        name = "extended hours" if session == "extended_hours" else "the 24 hour market"
        if order_type != "limit":
            raise SignalError(f"Only limit orders run in {name}. Use order_type limit with a limit_price")
        if not float(qty).is_integer():
            raise SignalError(f"Only whole shares can be traded in {name}")


def _check_option_fields(extra: dict[str, Any], side: str, qty: float) -> None:
    """Options need either option_id, or expiration + strike + option_type."""
    if not float(qty).is_integer():
        raise SignalError("option qty must be a whole number of contracts")

    effect = str(extra.get("position_effect") or ("open" if side == "buy" else "close")).strip().lower()
    if effect not in POSITION_EFFECTS:
        raise SignalError("position_effect must be open or close")
    extra["position_effect"] = effect

    if extra.get("option_id"):
        extra["option_id"] = str(extra["option_id"]).strip()
        return

    expiration = str(extra.get("expiration") or "").strip()
    if not DATE_RE.match(expiration):
        raise SignalError("option alert needs 'expiration' as YYYY-MM-DD (or an 'option_id')")
    strike = _number(extra.get("strike"), "strike", required=True)
    assert strike is not None
    if strike <= 0:
        raise SignalError("strike must be more than 0")
    option_type = str(extra.get("option_type") or "").strip().lower()
    if option_type not in OPTION_TYPES:
        raise SignalError("option_type must be call or put")
    extra.update(expiration=expiration, strike=strike, option_type=option_type)


def price_str(value: float | None) -> str | None:
    """Robinhood wants prices as text: 2 decimals from $1 up, 4 decimals below $1."""
    if value is None:
        return None
    return f"{value:.2f}" if value >= 1 else f"{value:.4f}"


# =============================================================================
# 2. Guards
# =============================================================================
class Guards:
    """In-memory protection against repeated / runaway alerts."""

    def __init__(self) -> None:
        self._last_seen: dict[tuple[str, str], float] = {}
        self._ids: dict[str, float] = {}
        self._day = dt.date.today()
        self._live_today = 0

    def check(self, signal: Signal) -> None:
        now = time.time()
        self._roll_day()

        # forget ids older than a day
        for key in [k for k, t in self._ids.items() if now - t > 86400]:
            del self._ids[key]
        if signal.alert_id and signal.alert_id in self._ids:
            raise SignalError(f"duplicate alert id {signal.alert_id}")

        key = self._key(signal)
        last = self._last_seen.get(key)
        if config.COOLDOWN_SECONDS and last and now - last < config.COOLDOWN_SECONDS:
            raise SignalError(
                f"{signal.side} {signal.symbol} again within COOLDOWN_SECONDS ({config.COOLDOWN_SECONDS}s), ignored"
            )

        if not config.DRY_RUN and config.MAX_ORDERS_PER_DAY and self._live_today >= config.MAX_ORDERS_PER_DAY:
            raise SignalError(f"MAX_ORDERS_PER_DAY ({config.MAX_ORDERS_PER_DAY}) reached for today")

    @staticmethod
    def _key(signal: Signal) -> tuple:
        e = signal.extra
        return (signal.asset, signal.symbol, signal.side,
                e.get("option_id"), e.get("expiration"), e.get("strike"), e.get("option_type"))

    def accept(self, signal: Signal) -> None:
        self._last_seen[self._key(signal)] = time.time()
        if signal.alert_id:
            self._ids[signal.alert_id] = time.time()

    def count_live_order(self) -> None:
        self._roll_day()
        self._live_today += 1

    @property
    def live_today(self) -> int:
        self._roll_day()
        return self._live_today

    def _roll_day(self) -> None:
        today = dt.date.today()
        if today != self._day:
            self._day = today
            self._live_today = 0


# =============================================================================
# 3. Templates (orders.json)
# =============================================================================
def load_templates() -> dict[str, dict[str, Any]]:
    if not config.ORDERS_FILE.exists():
        raise TemplateError(f"{config.ORDERS_FILE.name} is missing")
    try:
        raw = json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise TemplateError(f"{config.ORDERS_FILE.name} is not valid JSON: {exc}") from None
    templates = {k.lower(): v for k, v in raw.items() if not k.startswith("_") and isinstance(v, dict)}
    if not templates:
        raise TemplateError(f"{config.ORDERS_FILE.name} has no order templates")
    return templates


def is_placeholder_tool(name: str | None) -> bool:
    return not name or name.strip().upper().startswith("CHANGE_ME")


def template_context(signal: Signal, account_number: str | None = None) -> dict[str, Any]:
    qty = signal.qty
    ctx: dict[str, Any] = {
        k: v for k, v in signal.extra.items() if k not in PRIVATE_FIELDS and k not in RESERVED_FIELDS
    }
    strike = signal.extra.get("strike")
    ctx.update(
        {
            "asset": signal.asset,
            "symbol": signal.symbol,
            "side": signal.side,
            "side_upper": signal.side.upper(),
            "qty": int(qty) if float(qty).is_integer() else qty,
            "qty_str": _fmt_num(qty),
            "order_type": signal.order_type,
            "order_type_upper": signal.order_type.upper(),
            "limit_price": signal.limit_price,
            "stop_price": signal.stop_price,
            "limit_price_str": price_str(signal.limit_price),
            "stop_price_str": price_str(signal.stop_price),
            "price": signal.price,
            "ref_id": signal.ref_id,
            "account_number": account_number,
            "strike_str": None if strike is None else f"{float(strike):.4f}",
        }
    )
    return ctx


def render(template: Any, ctx: dict[str, Any]) -> Any:
    """Fill {placeholders}.

    "{qty}" on its own keeps the real type (number stays a number).
    If that value is empty (e.g. no limit_price on a market order) the key is
    left out completely. Text with placeholders inside ("{symbol}-USD") must
    have every value.
    """
    _missing = object()

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            out = {}
            for key, value in node.items():
                filled = walk(value)
                if filled is not _missing:
                    out[key] = filled
            return out
        if isinstance(node, list):
            return [v for v in (walk(item) for item in node) if v is not _missing]
        if isinstance(node, str):
            whole = PLACEHOLDER_ONLY.match(node)
            if whole:
                value = ctx.get(whole.group(1))
                return _missing if value is None else value

            def sub(match: re.Match[str]) -> str:
                value = ctx.get(match.group(1))
                if value is None:
                    raise TemplateError(f"alert has no value for '{{{match.group(1)}}}' used in \"{node}\"")
                return str(value)

            return PLACEHOLDER_ANY.sub(sub, node)
        return node

    return walk(copy.deepcopy(template))


def needs_option_lookup(signal: Signal, templates: dict[str, dict[str, Any]]) -> bool:
    """True when the template wants {option_id} and the alert did not send one."""
    entry = templates.get(signal.asset) or {}
    return "{option_id}" in json.dumps(entry) and not signal.extra.get("option_id")


def needs_account(templates: dict[str, dict[str, Any]], asset: str) -> bool:
    return "{account_number}" in json.dumps(templates.get(asset) or {})


def build_tool_call(
    signal: Signal, templates: dict[str, dict[str, Any]], account_number: str | None = None
) -> tuple[str, dict[str, Any]]:
    entry = templates.get(signal.asset)
    if not entry:
        raise TemplateError(f"no template for asset '{signal.asset}'")

    tool = entry.get("tool")
    if is_placeholder_tool(tool):
        raise TemplateError(
            f"orders.json '{signal.asset}.tool' is not set yet. Run 'python manage.py tools' and put the real tool name."
        )

    # optional: different arguments per order type
    by_type = entry.get("arguments_by_order_type") or {}
    template = by_type.get(signal.order_type, entry.get("arguments"))
    if not isinstance(template, dict):
        raise TemplateError(f"orders.json '{signal.asset}.arguments' must be an object")

    if "{account_number}" in json.dumps(template) and not account_number:
        raise TemplateError("No trading account number. Choose the trading account in Settings "
                            "(Robinhood), or connect Groww on the Broker page.")
    if "{option_id}" in json.dumps(template) and not signal.extra.get("option_id"):
        raise TemplateError("option_id is missing (the option contract was not looked up)")

    return str(tool), render(template, template_context(signal, account_number))


# =============================================================================
# 4. Check against Robinhood's schema
# =============================================================================
def find_tool(tools: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    for tool in tools:
        if tool.get("name") == name:
            return tool
    return None


def validate_args(schema: dict[str, Any] | None, arguments: dict[str, Any]) -> list[str]:
    """Return a list of problems (empty = OK)."""
    if not schema:
        return []
    validator_cls = jsonschema.validators.validator_for(schema)
    validator = validator_cls(schema)
    problems = []
    for error in sorted(validator.iter_errors(arguments), key=lambda e: list(e.path)):
        where = ".".join(str(p) for p in error.path) or "(root)"
        problems.append(f"{where}: {error.message}")
    return problems
