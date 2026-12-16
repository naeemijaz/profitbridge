"""
Robinhood with several connections at once.

A person can connect Robinhood in two ways (see robinhood.py and robinhood_login.py), and may
have both connected at the same time. The email + password way can be used more than once:
a second or third Robinhood login (another person's, say) sits next to the first. Some accounts are only reachable through one of them:
the Agentic ("bot") account is traded through Robinhood's Agentic server, the ordinary
accounts through the email + password login. This file puts the two side by side:

    BothTokens    keeps both logins alive; one of them failing does not take the other down
    BothSession   one session for the rest of the app. Every call that names an account goes
                  to the connection that account belongs to; get_accounts is the two lists
                  merged into one

The login files stay separate, so connecting or disconnecting one never touches the other:

    storage/data/users/<id>/robinhood_auth.json         Agentic (OAuth, MCP)
    storage/data/users/<id>/robinhood_login_auth.json   email + password (REST)
    storage/data/users/<id>/robinhood_login2_auth.json  a second email + password login, and so on

With one connection only, BothSession simply passes everything through to it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from app.brokers import robinhood as rh_client
from app.brokers import robinhood_login as rh_login
from app.brokers.robinhood import AuthStore, LoginRequired, TokenManager
from app.models import accounts

log = logging.getLogger("rh_client")

AGENTIC = "agentic"
LOGIN = rh_login.METHOD                     # "login": the first email + password login
LOGINS = accounts.ROBINHOOD_LOGIN_SLOTS     # "login", "login2", ...: every place for such a login
NAMES = [AGENTIC, *LOGINS]
LABELS = {AGENTIC: "Robinhood Agentic", LOGIN: "Email and password",
          **{slot: f"Email and password ({n})" for n, slot in enumerate(LOGINS[1:], start=2)}}


def is_login(name: str) -> bool:
    return name in LOGINS
OWNERS_SECONDS = 300                        # how long "which account belongs to which connection" is trusted

NOT_CONNECTED = "Robinhood is not connected. Connect it on the Robinhood page."


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes")


def _has_token(store: AuthStore) -> bool:
    return bool((store.read().get("tokens") or {}).get("access_token"))


def stores(user_id: int | None = None) -> dict[str, AuthStore]:
    """Every login file a person can have."""
    return {AGENTIC: AuthStore(accounts.robinhood_file(user_id)),
            **{slot: AuthStore(accounts.robinhood_login_file(user_id, slot)) for slot in LOGINS}}


def _live(found: dict[str, AuthStore]) -> list[str]:
    out = []
    if _has_token(found[AGENTIC]) and not rh_login.uses_login(found[AGENTIC].read()):
        out.append(AGENTIC)
    out.extend(slot for slot in LOGINS if slot in found and _has_token(found[slot]))
    return out


def connected(user_id: int | None = None) -> list[str]:
    """Which connections this person has, e.g. [], ["agentic"], ["login"], ["agentic", "login", "login2"]."""
    return _live(stores(user_id))


def free_login(user_id: int | None = None) -> str | None:
    """Where the next email + password login goes (None when every place is taken)."""
    live = connected(user_id)
    return next((slot for slot in LOGINS if slot not in live), None)


# =============================================================================
# Tokens
# =============================================================================
class BothTokens:
    """Every token manager behind one object (what Bridge.tokens is for Robinhood)."""

    def __init__(self, agentic: TokenManager | None = None,
                 login: "rh_login.LoginTokens | dict[str, rh_login.LoginTokens] | None" = None):
        # The bridge passes them all (it is built at start-up, before anybody is signed in);
        # the command line passes nothing and gets the current person's files.
        if agentic is None or login is None:
            found = stores()
        self.agentic = agentic or TokenManager(found[AGENTIC])
        if isinstance(login, dict):
            logins = dict(login)
        else:
            first = login or rh_login.LoginTokens(found[LOGIN])
            folder = first.store.path.parent           # the other logins live next to the first
            logins = {LOGIN: first, **{slot: rh_login.LoginTokens(AuthStore(folder / f"robinhood_{slot}_auth.json"))
                                       for slot in LOGINS[1:]}}
        self.managers: dict[str, Any] = {AGENTIC: self.agentic, **logins}
        self.login = self.managers[LOGIN]
        self.store = self.agentic.store             # kept for code that only asks "is there a login file"
        self.problems: dict[str, str] = {}          # connection -> why its login needs attention

    def manager(self, which: str):
        return self.managers[which]

    def connected(self) -> list[str]:
        return _live({name: manager.store for name, manager in self.managers.items()})

    def has_any(self) -> bool:
        return bool(self.connected())

    async def get_access_token(self) -> str:
        which = self.connected()
        if not which:
            raise LoginRequired(NOT_CONNECTED)
        return await self.manager(which[0]).get_access_token()

    async def refresh_if_expiring(self, within_seconds: float) -> bool:
        """The keep-alive of both logins. A login that needs attention is remembered in
        `problems`; LoginRequired is raised only when no connection is left working."""
        which = self.connected()
        if not which:
            self.problems.clear()
            return False
        renewed = False
        for name in which:
            try:
                renewed = await self.manager(name).refresh_if_expiring(within_seconds) or renewed
                self.problems.pop(name, None)
            except LoginRequired as exc:
                if self.problems.get(name) != str(exc):
                    log.warning("%s: %s", LABELS[name], exc)
                self.problems[name] = str(exc)
            except Exception as exc:  # noqa: BLE001 - network trouble: tried again in a few minutes
                log.info("%s keep-alive failed, will retry (%s)", LABELS[name], type(exc).__name__)
        for name in list(self.problems):
            if name not in which:
                self.problems.pop(name, None)
        if all(name in self.problems for name in which):
            raise LoginRequired(self.problems[which[0]])
        return renewed

    async def force_refresh(self, which: str | None = None) -> None:
        names = [which] if which else self.connected()
        if not names or any(name not in self.connected() for name in names):
            raise LoginRequired(NOT_CONNECTED)
        for name in names:
            await self.manager(name).force_refresh()
            self.problems.pop(name, None)


# =============================================================================
# Session
# =============================================================================
class BothSession:
    """What Bridge.rh is for Robinhood: one session over every connection the person has."""

    broker = "robinhood"

    def __init__(self, tokens: BothTokens):
        self.tokens = tokens
        self.sessions: dict[str, Any] = {AGENTIC: rh_client.SharedSession(tokens.agentic), **{
            slot: rh_login.LoginSession(tokens.manager(slot)) for slot in LOGINS if slot in tokens.managers}}
        self._owners: dict[str, str] = {}           # account number -> connection that reaches it
        self._owners_at = 0.0
        self._merged: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- lifecycle
    @property
    def agentic(self):
        return self.sessions[AGENTIC]

    @agentic.setter
    def agentic(self, session) -> None:
        self.sessions[AGENTIC] = session

    @property
    def login(self):
        return self.sessions[LOGIN]

    @login.setter
    def login(self, session) -> None:
        self.sessions[LOGIN] = session

    def connected(self) -> list[str]:
        return self.tokens.connected()

    def one(self, which: str):
        return self.sessions[which]

    @asynccontextmanager
    async def use(self) -> AsyncIterator["BothSession"]:
        yield self

    async def close(self) -> None:
        await asyncio.gather(*(session.close() for session in self.sessions.values()), return_exceptions=True)

    invalidate = close

    async def close_one(self, which: str) -> None:
        """A login was replaced or removed: drop that connection's session and what was
        learned about the accounts."""
        try:
            await self.one(which).close()
        except Exception:  # noqa: BLE001
            pass
        self.forget()

    def forget(self) -> None:
        self._owners.clear()
        self._owners_at = 0.0
        self._merged = []

    # ---------------------------------------------------------------- accounts of both connections
    @staticmethod
    def _rows(result: Any) -> list[dict[str, Any]]:
        """Every account in a get_accounts answer, whatever shape the connection sent it in."""
        data = rh_client.result_to_dict(result)
        if data.get("is_error"):
            raise rh_login.RobinhoodError(str((data.get("content") or ["Robinhood did not list the accounts"])[0])[:300])
        rows: dict[str, dict[str, Any]] = {}

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                number = node.get("account_number")
                if number and not isinstance(number, (dict, list)):
                    rows.setdefault(str(number), node)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk([data.get("structured"), data.get("content")])
        return list(rows.values())

    async def _load(self, refresh: bool = False) -> list[dict[str, Any]]:
        """One list of every account both connections can reach, each with its owner.

        An account both connections list belongs to the Agentic one when Robinhood lets the
        agent trade it (that is the bot account), otherwise to the email + password login,
        which can trade it; Agentic can only look at it.
        """
        async with self._lock:
            if not refresh and self._merged and time.time() - self._owners_at < OWNERS_SECONDS:
                return self._merged
            which = self.connected()
            if not which:
                raise LoginRequired(NOT_CONNECTED)
            found = await asyncio.gather(*(self.one(name).call_tool("get_accounts", {}) for name in which),
                                         return_exceptions=True)
            lists: dict[str, list[dict[str, Any]]] = {}
            errors: list[BaseException] = []
            for name, item in zip(which, found):
                if isinstance(item, BaseException):
                    errors.append(item)
                    log.info("%s did not list its accounts (%s)", LABELS[name], type(item).__name__)
                    continue
                try:
                    lists[name] = self._rows(item)
                except rh_login.RobinhoodError as exc:
                    errors.append(exc)
            if not lists:
                raise errors[0] if errors else LoginRequired(NOT_CONNECTED)

            merged: dict[str, dict[str, Any]] = {}
            for slot in LOGINS:                 # the first login that lists an account trades it
                for row in lists.get(slot, []):
                    number = str(row["account_number"])
                    if number in merged:
                        continue
                    merged[number] = {"account_number": number, "type": row.get("type"), "nickname": row.get("nickname"),
                                      "option_level": row.get("option_level"), "connection": slot, "can_trade": True,
                                      # one default in all: the first login's own choice
                                      "default": _truthy(row.get("agentic_allowed")) and not any(a["default"] for a in merged.values()),
                                      "agent_account": False}
            for row in lists.get(AGENTIC, []):
                number = str(row["account_number"])
                allowed = _truthy(row.get("agentic_allowed"))
                if number in merged and not allowed:
                    continue                    # an ordinary account: the login trades it, Agentic only sees it
                merged[number] = {"account_number": number,
                                  "type": row.get("type") or row.get("brokerage_account_type") or row.get("account_type"),
                                  "nickname": row.get("nickname") or row.get("name"),
                                  "option_level": row.get("option_level") or None, "connection": AGENTIC,
                                  "can_trade": allowed, "default": False, "agent_account": allowed}
            # One default trading account: the login's individual account when there is one,
            # otherwise the account the agent may trade.
            if not any(a["default"] for a in merged.values()):
                bots = [a for a in merged.values() if a["agent_account"]]
                if len(bots) == 1:
                    bots[0]["default"] = True
            out = []
            for item in merged.values():
                out.append({**item, "agentic_allowed": item["default"], "connection_label": self.label(item["connection"])})
            self._merged = out
            self._owners = {a["account_number"]: a["connection"] for a in out}
            self._owners_at = time.time()
            return out

    def label(self, which: str) -> str:
        """A connection's name for people: with several logins, the (masked) email tells them apart."""
        if is_login(which) and sum(1 for name in self.connected() if is_login(name)) > 1:
            who = str(self.tokens.manager(which).store.read().get("username") or "")
            if who:
                return f"Email and password, {rh_login.mask_username(who)}"
        return LABELS[which]

    def owner_cached(self, account: str | None) -> str | None:
        """The connection of an account, if it is already known (no network)."""
        which = self.connected()
        if len(which) == 1:
            return which[0]
        return self._owners.get(str(account or ""))

    async def owner(self, account: str | None) -> str:
        which = self.connected()
        if not which:
            raise LoginRequired(NOT_CONNECTED)
        if len(which) == 1:
            return which[0]
        account = str(account or "")
        if account:
            for refresh in (False, True):
                await self._load(refresh)
                if account in self._owners:
                    return self._owners[account]
            raise rh_login.RobinhoodError(f"Robinhood account ...{account[-4:]} is not in any of your connections.")
        return AGENTIC if AGENTIC in which else which[0]

    async def target_for(self, account: str | None):
        """The underlying session an order for `account` goes through (the order engine asks
        for it, so the order is checked against that connection's own tool list)."""
        return self.one(await self.owner(account))

    # ---------------------------------------------------------------- calls
    async def list_tools(self, **kwargs: Any) -> Any:
        which = self.connected()
        if not which:
            raise LoginRequired(NOT_CONNECTED)
        return await self.one(AGENTIC if AGENTIC in which else which[0]).list_tools(**kwargs)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        try:
            return await self._call(name, arguments)
        except rh_login.RobinhoodError as exc:      # e.g. an account neither connection knows
            return rh_login.LoginResult(error=str(exc))

    async def _call(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        arguments = dict(arguments or {})
        which = self.connected()
        if not which:
            raise LoginRequired(NOT_CONNECTED)
        if name == "get_accounts":
            # always the merged list, so every account says which connection reaches it and
            # whether it can trade, with one connection or two
            return rh_login.LoginResult(await self._load(refresh=True))
        if len(which) == 1:
            return await self.one(which[0]).call_tool(name, arguments)

        account = arguments.get("account_number")
        if account:
            return await self.one(await self.owner(str(account))).call_tool(name, arguments)

        # No account in the call: market data and lookups. Any connection can answer;
        # if the first one cannot right now, the next one does.
        order = which                               # Agentic first, then the logins in order
        if name.startswith(rh_client.MUTATING_PREFIXES):
            return await self.one(order[0]).call_tool(name, arguments)        # never sent twice
        result: Any = None
        failure: BaseException | None = None
        for position, connection in enumerate(order):
            try:
                answer = await self.one(connection).call_tool(name, arguments)
            except Exception as exc:  # noqa: BLE001
                failure = exc
                if not isinstance(exc, LoginRequired):
                    log.info("%s could not answer %s (%s)%s", LABELS[connection], name, type(exc).__name__,
                             ", asking the next connection" if position + 1 < len(order) else "")
                continue
            if not getattr(answer, "is_error", False):
                return answer
            result = answer
        if result is not None:
            return result
        raise failure or LoginRequired(NOT_CONNECTED)
