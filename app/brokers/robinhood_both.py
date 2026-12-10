"""
Robinhood with both connections at once.

A person can connect Robinhood in two ways (see robinhood.py and robinhood_login.py), and may
have both connected at the same time. Some accounts are only reachable through one of them:
the Agentic ("bot") account is traded through Robinhood's Agentic server, the ordinary
accounts through the email + password login. This file puts the two side by side:

    BothTokens    keeps both logins alive; one of them failing does not take the other down
    BothSession   one session for the rest of the app. Every call that names an account goes
                  to the connection that account belongs to; get_accounts is the two lists
                  merged into one

The login files stay separate, so connecting or disconnecting one never touches the other:

    storage/data/users/<id>/robinhood_auth.json         Agentic (OAuth, MCP)
    storage/data/users/<id>/robinhood_login_auth.json   email + password (REST)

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
LOGIN = rh_login.METHOD                     # "login"
LABELS = {AGENTIC: "Robinhood Agentic", LOGIN: "Email and password"}
OWNERS_SECONDS = 300                        # how long "which account belongs to which connection" is trusted

NOT_CONNECTED = "Robinhood is not connected. Connect it on the Robinhood page."


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes")


def _has_token(store: AuthStore) -> bool:
    return bool((store.read().get("tokens") or {}).get("access_token"))


def stores(user_id: int | None = None) -> dict[str, AuthStore]:
    """The two login files of a person."""
    return {AGENTIC: AuthStore(accounts.robinhood_file(user_id)),
            LOGIN: AuthStore(accounts.robinhood_login_file(user_id))}


def connected(user_id: int | None = None) -> list[str]:
    """Which connections this person has: [], ["agentic"], ["login"] or both."""
    found = stores(user_id)
    out = []
    if _has_token(found[AGENTIC]) and not rh_login.uses_login(found[AGENTIC].read()):
        out.append(AGENTIC)
    if _has_token(found[LOGIN]):
        out.append(LOGIN)
    return out


# =============================================================================
# Tokens
# =============================================================================
class BothTokens:
    """The two token managers behind one object (what Bridge.tokens is for Robinhood)."""

    def __init__(self, agentic: TokenManager | None = None, login: "rh_login.LoginTokens | None" = None):
        # The bridge passes both (it is built at start-up, before anybody is signed in);
        # the command line passes nothing and gets the current person's files.
        self.agentic = agentic or TokenManager(stores()[AGENTIC])
        self.login = login or rh_login.LoginTokens(stores()[LOGIN])
        self.store = self.agentic.store             # kept for code that only asks "is there a login file"
        self.problems: dict[str, str] = {}          # connection -> why its login needs attention

    def manager(self, which: str):
        return self.agentic if which == AGENTIC else self.login

    def connected(self) -> list[str]:
        out = []
        if _has_token(self.agentic.store) and not rh_login.uses_login(self.agentic.store.read()):
            out.append(AGENTIC)
        if _has_token(self.login.store):
            out.append(LOGIN)
        return out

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
    """What Bridge.rh is for Robinhood: one session over one or two connections."""

    broker = "robinhood"

    def __init__(self, tokens: BothTokens):
        self.tokens = tokens
        self.agentic = rh_client.SharedSession(tokens.agentic)
        self.login = rh_login.LoginSession(tokens.login)
        self._owners: dict[str, str] = {}           # account number -> connection that reaches it
        self._owners_at = 0.0
        self._merged: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------------- lifecycle
    def connected(self) -> list[str]:
        return self.tokens.connected()

    def one(self, which: str):
        return self.agentic if which == AGENTIC else self.login

    @asynccontextmanager
    async def use(self) -> AsyncIterator["BothSession"]:
        yield self

    async def close(self) -> None:
        await asyncio.gather(self.agentic.close(), self.login.close(), return_exceptions=True)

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
            for row in lists.get(LOGIN, []):
                number = str(row["account_number"])
                merged[number] = {"account_number": number, "type": row.get("type"), "nickname": row.get("nickname"),
                                  "option_level": row.get("option_level"), "connection": LOGIN, "can_trade": True,
                                  "default": _truthy(row.get("agentic_allowed")), "agent_account": False}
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
                out.append({**item, "agentic_allowed": item["default"], "connection_label": LABELS[item["connection"]]})
            self._merged = out
            self._owners = {a["account_number"]: a["connection"] for a in out}
            self._owners_at = time.time()
            return out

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
            raise rh_login.RobinhoodError(f"Robinhood account ...{account[-4:]} is not in either connection.")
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

        # No account in the call: market data and lookups. Either connection can answer;
        # if the first one cannot right now, the other one does.
        order = [AGENTIC, LOGIN]
        if name.startswith(rh_client.MUTATING_PREFIXES):
            return await self.one(order[0]).call_tool(name, arguments)        # never sent twice
        try:
            result = await self.one(order[0]).call_tool(name, arguments)
            if not getattr(result, "is_error", False):
                return result
        except LoginRequired:
            result = None
        except Exception as exc:  # noqa: BLE001
            log.info("%s could not answer %s (%s), asking the other connection", LABELS[order[0]], name, type(exc).__name__)
            result = None
        try:
            return await self.one(order[1]).call_tool(name, arguments)
        except Exception:
            if result is not None:
                return result
            raise
