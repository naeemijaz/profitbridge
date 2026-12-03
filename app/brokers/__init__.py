"""
Which broker trades for which person.

ProfitBridge supports two countries. The person picks one when they connect:

    United States  ->  Robinhood  (Agentic Trading, MCP)   money in USD
    India          ->  Groww      (Trade API, REST)        money in INR

The country is a personal setting (config.COUNTRY), so two people can use the same
install with different brokers. Everything that differs between them is collected
here: the broker name, the currency, the market a ticker belongs to and the smallest
subscription.

Nothing in this module talks to a network. It only answers "who / what / how much".
"""

from __future__ import annotations

from typing import Any

ROBINHOOD = "robinhood"
GROWW = "groww"

# country code -> everything that depends on it
COUNTRIES: dict[str, dict[str, Any]] = {
    "US": {
        "code": "US",
        "label": "United States",
        "broker": ROBINHOOD,
        "broker_label": "Robinhood",
        "market": "US",
        "market_label": "US stocks",
        "currency": "USD",
        "symbol": "$",
        "min_invest": 500.0,
        "exchanges": ["NYSE", "NASDAQ"],
        "fractional": True,          # Robinhood allows fractional shares
        "options": True,
    },
    "IN": {
        "code": "IN",
        "label": "India",
        "broker": GROWW,
        "broker_label": "Groww",
        "market": "IN",
        "market_label": "Indian stocks (NSE / BSE)",
        "currency": "INR",
        "symbol": "₹",
        "min_invest": 5000.0,
        "exchanges": ["NSE", "BSE"],
        "fractional": False,         # India trades whole shares only
        "options": False,            # FNO is not wired up yet
    },
}

DEFAULT_COUNTRY = "US"
BROKER_COUNTRY = {info["broker"]: code for code, info in COUNTRIES.items()}


def clean_country(value: Any) -> str:
    """Accepts 'US', 'in', 'India', 'United States', 'robinhood', 'groww'."""
    text = str(value or "").strip().upper()
    if text in COUNTRIES:
        return text
    lowered = text.lower()
    if lowered in BROKER_COUNTRY:
        return BROKER_COUNTRY[lowered]
    for code, info in COUNTRIES.items():
        if lowered in (info["label"].lower(), info["broker_label"].lower(), info["market"].lower()):
            return code
    if lowered in ("usa", "united states of america", "america"):
        return "US"
    if lowered in ("ind", "bharat"):
        return "IN"
    return DEFAULT_COUNTRY


def country(user_id: int | None = None) -> str:
    """The country of the person the code is working for (US when nobody is signed in)."""
    from app.models import accounts

    if accounts.current.get() is None and user_id is None:
        return DEFAULT_COUNTRY
    try:
        return clean_country(accounts.settings(user_id).get("COUNTRY", DEFAULT_COUNTRY))
    except Exception:  # noqa: BLE001 - a missing account must never break a page
        return DEFAULT_COUNTRY


def info(user_id: int | None = None) -> dict[str, Any]:
    return COUNTRIES[country(user_id)]


def info_for(code_or_broker: Any) -> dict[str, Any]:
    return COUNTRIES[clean_country(code_or_broker)]


def broker(user_id: int | None = None) -> str:
    return info(user_id)["broker"]


def broker_label(user_id: int | None = None) -> str:
    return info(user_id)["broker_label"]


def market(user_id: int | None = None) -> str:
    """'US' or 'IN' - which tickers this person can trade."""
    return info(user_id)["market"]


def currency(user_id: int | None = None) -> str:
    return info(user_id)["currency"]


def symbol(user_id: int | None = None) -> str:
    return info(user_id)["symbol"]


def min_invest(user_id: int | None = None) -> float:
    return float(info(user_id)["min_invest"])


def min_invest_for(market_code: str) -> float:
    for item in COUNTRIES.values():
        if item["market"] == str(market_code).upper():
            return float(item["min_invest"])
    return float(COUNTRIES[DEFAULT_COUNTRY]["min_invest"])


def symbol_for_market(market_code: str) -> str:
    for item in COUNTRIES.values():
        if item["market"] == str(market_code).upper():
            return str(item["symbol"])
    return COUNTRIES[DEFAULT_COUNTRY]["symbol"]


def money(value: Any, user_id: int | None = None, market_code: str | None = None, decimals: int = 2) -> str:
    """'$5,000.00' or '₹5,000' - for messages the person reads."""
    sign = symbol_for_market(market_code) if market_code else symbol(user_id)
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    return f"{sign}{number:,.{decimals}f}"


def auth_file(user_id: int | None = None):
    """The login file of this person's broker."""
    from app.models import accounts

    return accounts.broker_file(user_id)


def connected(user_id: int | None = None) -> bool:
    try:
        return auth_file(user_id).exists()
    except Exception:  # noqa: BLE001
        return False


def public_info(user_id: int | None = None) -> dict[str, Any]:
    """What the dashboard needs to label things correctly."""
    item = info(user_id)
    return {
        "country": item["code"],
        "country_label": item["label"],
        "broker": item["broker"],
        "broker_label": item["broker_label"],
        "market": item["market"],
        "currency": item["currency"],
        "currency_symbol": item["symbol"],
        "min_invest": item["min_invest"],
        "fractional": item["fractional"],
        "options": item["options"],
        "exchanges": item["exchanges"],
    }


def choices() -> list[dict[str, Any]]:
    """For the country picker in the dashboard."""
    return [
        {"code": code, "label": item["label"], "broker": item["broker"], "broker_label": item["broker_label"],
         "currency": item["currency"], "currency_symbol": item["symbol"], "market_label": item["market_label"],
         "min_invest": item["min_invest"]}
        for code, item in COUNTRIES.items()
    ]
