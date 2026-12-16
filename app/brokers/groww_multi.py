"""
Several Groww accounts side by side.

A person may connect more than one Groww login (their own and a family member's, say). Each
one keeps its own login file and shows up as one trading account:

    storage/data/users/<id>/groww_auth.json     ->  account "GROWW"
    storage/data/users/<id>/groww2_auth.json    ->  account "GROWW2"
    ...                                             up to accounts.MAX_CONNECTIONS

    MultiTokens    keeps every login alive; one of them failing does not take the others down
    MultiSession   one session for the rest of the app. A call that names an account goes to
                   that account's login; get_accounts lists all of them

With one login connected, everything simply goes to it.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from app.brokers import groww as gw
from app.brokers.groww import AuthStore, GrowwError, GrowwResult, GrowwTokens, LoginRequired
from app.models import accounts

log = logging.getLogger("groww")

SLOTS = accounts.GROWW_SLOTS                    # "groww", "groww2", ...
NOT_CONNECTED = "Groww is not connected. Connect it on the Groww page."
MUTATING = ("place_", "cancel_", "replace_", "modify_")


def account_of(slot: str) -> str:
    """The account number of a login: GROWW for the first, GROWW2, GROWW3, ... for the others."""
    return slot.upper()


def slot_of(account: Any) -> str | None:
    name = str(account or "").strip().lower()
    return name if name in SLOTS else None


def number_of(slot: str) -> int:
    return SLOTS.index(slot) + 1


def label_of(slot: str, data: dict[str, Any] | None = None) -> str:
    """What the person called this login, or "Groww", "Groww 2", ..."""
    given = str((data or {}).get("label") or "").strip()
    return given or ("Groww" if slot == SLOTS[0] else f"Groww {number_of(slot)}")


def stores(user_id: int | None = None) -> dict[str, AuthStore]:
    return {slot: AuthStore(accounts.groww_file(user_id, slot)) for slot in SLOTS}


def connected(user_id: int | None = None) -> list[str]:
    """The logins this person has connected, in order."""
    return [slot for slot, store in stores(user_id).items() if gw.connected(store.read())]


def free_slot(user_id: int | None = None) -> str | None:
    """Where the next login goes (None when every place is taken)."""
    live = connected(user_id)
    return next((slot for slot in SLOTS if slot not in live), None)


def trading_slot(live: list[str], user_id: int | None = None) -> str | None:
    """The login manual orders and the dashboard use: the one the person chose, else the first."""
    if not live:
        return None
    try:
        chosen = slot_of(accounts.settings(user_id).get("GROWW_ACCOUNT"))
    except Exception:  # noqa: BLE001 - nobody signed in (the command line): the first one
        chosen = None
    return chosen if chosen in live else live[0]


# =============================================================================
# Tokens
# =============================================================================
class MultiTokens:
    """Every Groww login of one person behind one object (what Bridge.tokens is for Groww)."""

    def __init__(self, found: dict[str, AuthStore] | None = None, user_id: int | None = None):
        self.user_id = user_id
        self.managers = {slot: GrowwTokens(store) for slot, store in (found or stores(user_id)).items()}
        self.problems: dict[str, str] = {}

    @property
    def store(self) -> AuthStore:                 # for code that only asks "is there a login file"
        live = self.connected()
        return self.managers[live[0] if live else SLOTS[0]].store

    def manager(self, slot: str) -> GrowwTokens:
        return self.managers[slot]

    def connected(self) -> list[str]:
        return [slot for slot, manager in self.managers.items() if gw.connected(manager.store.read())]

    def has_any(self) -> bool:
        return bool(self.connected())

    async def get_access_token(self) -> str:
        live = self.connected()
        if not live:
            raise LoginRequired(NOT_CONNECTED)
        return await self.managers[trading_slot(live, self.user_id)].get_access_token()

    async def refresh_if_expiring(self, within_seconds: float) -> bool:
        """The keep-alive of every login. One that needs attention is remembered in `problems`;
        LoginRequired is raised only when none is left working."""
        live = self.connected()
        for slot in list(self.problems):
            if slot not in live:
                self.problems.pop(slot, None)
        if not live:
            return False
        renewed = False
        for slot in live:
            try:
                renewed = await self.managers[slot].refresh_if_expiring(within_seconds) or renewed
                self.problems.pop(slot, None)
            except LoginRequired as exc:
                if self.problems.get(slot) != str(exc):
                    log.warning("%s: %s", label_of(slot, self.managers[slot].store.read()), exc)
                self.problems[slot] = str(exc)
            except Exception as exc:  # noqa: BLE001 - network trouble: tried again in a few minutes
                log.info("Groww keep-alive failed for %s, will retry (%s)", slot, type(exc).__name__)
        if all(slot in self.problems for slot in live):
            raise LoginRequired(self.problems[live[0]])
        return renewed

    async def force_refresh(self, which: str | None = None) -> str:
        live = self.connected()
        slots = [which] if which else live
        if not slots or any(slot not in live for slot in slots):
            raise LoginRequired(NOT_CONNECTED)
        token = ""
        for slot in slots:
            token = await self.managers[slot].force_refresh()
            self.problems.pop(slot, None)
        return token


# =============================================================================
# Session
# =============================================================================
class MultiSession:
    """What Bridge.rh is for Groww: one session over every connected Groww login."""

    broker = "groww"

    def __init__(self, tokens: MultiTokens):
        self.tokens = tokens
        self.sessions = {slot: gw.GrowwSession(manager, account_of(slot)) for slot, manager in tokens.managers.items()}

    # ---------------------------------------------------------------- lifecycle
    def connected(self) -> list[str]:
        return self.tokens.connected()

    def one(self, slot: str) -> gw.GrowwSession:
        return self.sessions[slot]

    @asynccontextmanager
    async def use(self) -> AsyncIterator["MultiSession"]:
        yield self

    async def close(self) -> None:
        await asyncio.gather(*(s.close() for s in self.sessions.values()), return_exceptions=True)

    invalidate = close

    async def close_one(self, slot: str) -> None:
        try:
            await self.sessions[slot].close()
        except Exception:  # noqa: BLE001
            pass

    async def list_tools(self, **kwargs: Any) -> Any:
        return await self.sessions[SLOTS[0]].list_tools(**kwargs)

    def saved_tools(self) -> list[dict[str, Any]]:
        return gw.TOOLS

    # ---------------------------------------------------------------- accounts
    def trading_slot(self) -> str:
        slot = trading_slot(self.connected(), self.tokens.user_id)
        if slot is None:
            raise LoginRequired(NOT_CONNECTED)
        return slot

    def accounts(self) -> list[dict[str, Any]]:
        """One row per connected login. `agentic_allowed` marks the trading account, which is
        how the rest of the app finds the default; every one of them can take orders."""
        live = self.connected()
        if not live:
            raise LoginRequired(NOT_CONNECTED)
        default = trading_slot(live, self.tokens.user_id)
        rows = []
        for slot in live:
            data = self.sessions[slot].store.read()
            rows.append({
                "account_number": account_of(slot), "type": "Groww trading account", "nickname": label_of(slot, data),
                "currency": "INR", "broker": "groww", "option_level": None, "connection": slot,
                "connection_label": label_of(slot, data), "can_trade": True, "agentic_allowed": slot == default,
            })
        return rows

    def _slot_for(self, account: Any) -> str:
        live = self.connected()
        if not live:
            raise LoginRequired(NOT_CONNECTED)
        if not account:
            return trading_slot(live, self.tokens.user_id) or live[0]
        slot = slot_of(account)
        if slot is None or slot not in live:
            raise GrowwError(f"The Groww account {account} is not connected. Connect it on the Groww page, "
                             "or choose another account.")
        return slot

    async def target_for(self, account: str | None) -> gw.GrowwSession:
        return self.sessions[self._slot_for(account)]

    # ---------------------------------------------------------------- calls
    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        arguments = dict(arguments or {})
        live = self.connected()
        if not live:
            raise LoginRequired(NOT_CONNECTED)
        if name == "get_accounts":
            return GrowwResult(self.accounts())
        account = arguments.get("account_number")
        try:
            first = self._slot_for(account)
        except GrowwError as exc:
            return GrowwResult(error=str(exc))
        if account or len(live) == 1 or name.startswith(MUTATING):
            return await self.sessions[first].call_tool(name, arguments)      # never sent twice
        # No account in the call: prices and lookups. Any login can answer; when the first one
        # cannot right now (its token ran out, say), the next one does.
        result: Any = None
        failure: BaseException | None = None
        for slot in [first, *(s for s in live if s != first)]:
            try:
                result = await self.sessions[slot].call_tool(name, arguments)
            except LoginRequired as exc:
                failure = exc
                continue
            if not getattr(result, "is_error", False):
                return result
        if result is not None:
            return result
        raise failure or LoginRequired(NOT_CONNECTED)
