"""
Robinhood Agentic Trading MCP client.

- login():        one-time browser login (OAuth 2.1 + PKCE, done by the official MCP SDK)
- TokenManager:   keeps the access token fresh with the refresh token, no browser needed
- mcp_session():  opens an authenticated MCP session to Robinhood
- list_tools() / call_tool()

Why refresh is handled here and not by the SDK: after a restart the SDK does not
know when a stored token expires, and it refreshes against a guessed URL
(<server>/token) instead of Robinhood's real token endpoint. So the webhook
server refreshes tokens itself, using the endpoint saved at login.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import webbrowser
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, AsyncIterator, Callable
from urllib.parse import parse_qs, urlparse

import httpx2
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

from app.models import accounts
import config

log = logging.getLogger("rh_client")

REFRESH_MARGIN_SECONDS = 120   # refresh when less than this is left
LOGIN_TIMEOUT_SECONDS = 600


class LoginRequired(Exception):
    """No usable Robinhood login for this account."""


# =============================================================================
# Auth file  (data/robinhood_auth.json)
# =============================================================================
class AuthStore:
    """Stores the OAuth client registration and tokens in one JSON file.

    Also implements the MCP SDK's TokenStorage protocol, so the SDK can use it
    during login.
    """

    def __init__(self, path=None):
        # default: the Robinhood login of the user the code is working for
        self.path = path or accounts.robinhood_file()

    # ---------------------------------------------------------------- raw file
    def read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.exception("Could not read %s", self.path)
            return {}

    def write(self, data: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass  # Windows
        os.replace(tmp, self.path)

    def update(self, **fields: Any) -> None:
        data = self.read()
        data.update(fields)
        self.write(data)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()

    # ---------------------------------------------------------------- SDK TokenStorage
    async def get_tokens(self) -> OAuthToken | None:
        raw = self.read().get("tokens")
        return OAuthToken.model_validate(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.update(tokens=tokens.model_dump(mode="json", exclude_none=True), obtained_at=time.time())

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self.read().get("client_info")
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.update(client_info=client_info.model_dump(mode="json", exclude_none=True))

    # ---------------------------------------------------------------- helpers
    def expires_at(self) -> float | None:
        data = self.read()
        tokens = data.get("tokens") or {}
        if not tokens.get("expires_in") or not data.get("obtained_at"):
            return None
        return float(data["obtained_at"]) + float(tokens["expires_in"])


# =============================================================================
# One-time login
# =============================================================================
class _CallbackCatcher:
    """Tiny one-shot HTTP server on 127.0.0.1 that catches the OAuth redirect."""

    def __init__(self, port: int):
        self.port = port
        self.future: asyncio.Future[dict[str, str]] | None = None
        self.server: asyncio.base_events.Server | None = None

    async def start(self) -> None:
        self.future = asyncio.get_running_loop().create_future()
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", self.port)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = (await reader.readline()).decode("latin-1")
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                pass
            parts = request_line.split(" ")
            path = parts[1] if len(parts) > 1 else "/"
            query = {k: v[0] for k, v in parse_qs(urlparse(path).query).items()}

            if "code" in query or "error" in query:
                ok = "code" in query
                body = (
                    "<h2>Robinhood is connected.</h2><p>You can close this tab and go back to ProfitBridge.</p>"
                    if ok
                    else f"<h2>Login failed</h2><p>{query.get('error')}: {query.get('error_description', '')}</p>"
                )
                if self.future and not self.future.done():
                    self.future.set_result(query)
            else:
                body = "<p>Waiting for Robinhood login...</p>"

            html = f"<!doctype html><meta charset='utf-8'><title>Bridge login</title>{body}".encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                + f"Content-Length: {len(html)}\r\nConnection: close\r\n\r\n".encode()
                + html
            )
            await writer.drain()
        finally:
            writer.close()

    async def wait(self) -> dict[str, str]:
        assert self.future is not None
        return await self.future

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()


def _parse_pasted_redirect(text: str) -> dict[str, str]:
    text = text.strip().strip('"').strip("'")
    query = urlparse(text).query if "://" in text or text.startswith("/") else text.lstrip("?")
    return {k: v[0] for k, v in parse_qs(query).items()}


async def login(
    manual: bool = False,
    open_browser: bool = True,
    url_callback: Callable[[str], None] | None = None,
    fresh: bool = True,
    pasted: "asyncio.Future[str] | None" = None,
    redirect_uri: str | None = None,
) -> list[dict[str, Any]]:
    """Run the browser login once. Saves tokens and returns the tool list.

    url_callback: called with the Robinhood login link (used by the dashboard).
    fresh: forget the old tokens first (otherwise a still-valid login is reused).
    pasted: a future the dashboard resolves with the redirected address when the person
            pastes it (used when the browser is not on the same computer as the bridge).
    redirect_uri: where Robinhood sends the browser back. Default: the local catcher on
            127.0.0.1. A hosted install passes https://<its domain>/oauth/robinhood/callback,
            and the web route resolves `pasted` with the address Robinhood sent.
    """
    # Work on a copy of the login file. The current login keeps working (orders, refreshes) while
    # the person signs in, and is only replaced once the new sign-in has really succeeded. An
    # abandoned, timed-out or failed sign-in leaves the old login exactly as it was.
    real = AuthStore()
    store = AuthStore(path=real.path.with_name(real.path.stem + ".signin.json"))
    store.path.parent.mkdir(parents=True, exist_ok=True)
    current = real.read()
    # The email + password sign-in (robinhood_login.py) keeps its login in this same file. Its
    # tokens belong to another client, so an Agentic sign-in starts from an empty copy; the
    # saved login itself stays untouched until this sign-in has succeeded.
    store.write({} if str(current.get("method") or "").lower() == "login" else current)
    try:
        return await _login_into(store, real, manual=manual, open_browser=open_browser, url_callback=url_callback,
                                 fresh=fresh, pasted=pasted, redirect_uri=redirect_uri)
    finally:
        store.clear()


async def _login_into(
    store: "AuthStore",
    real: "AuthStore",
    *,
    manual: bool,
    open_browser: bool,
    url_callback: Callable[[str], None] | None,
    fresh: bool,
    pasted: "asyncio.Future[str] | None",
    redirect_uri: str | None,
) -> list[dict[str, Any]]:
    """The sign-in itself, on the copy `store`. Copied over `real` only at the very end."""
    if fresh:
        # A fresh login asks for new tokens but keeps the client registration.
        data = store.read()
        data.pop("tokens", None)
        data.pop("obtained_at", None)
        store.write(data)

    redirect_uri = redirect_uri or config.OAUTH_LOOPBACK_REDIRECT_URI
    public = redirect_uri != config.OAUTH_LOOPBACK_REDIRECT_URI
    # Register exactly one return address. (Registering the domain together with 127.0.0.1 was
    # refused by Robinhood on 2026-12-03; a registration with only the domain is the clean test.)
    redirect_uris = [redirect_uri]

    # Robinhood only sends the browser to an address registered for this client. If the
    # address changed (for example the bridge moved from a PC to profitbridge.ai), register again.
    data = store.read()
    registered = [str(u) for u in ((data.get("client_info") or {}).get("redirect_uris") or [])]
    stale = set(registered) != {redirect_uri}
    if data.get("client_info") and stale:
        log.info("Robinhood return address is now %s: registering with Robinhood again", redirect_uri)
        for key in ("client_info", "tokens", "obtained_at"):
            data.pop(key, None)
        store.write(data)

    if public and pasted is None and not manual:
        raise RuntimeError(f"A sign-in that returns to {redirect_uri} can only be finished from the dashboard.")

    catcher = None if (manual or public) else _CallbackCatcher(config.OAUTH_CALLBACK_PORT)

    link_given_at: list[float] = []

    async def redirect_handler(authorization_url: str) -> None:
        nonlocal catcher
        link_given_at.append(time.time())
        log.info("Robinhood sign-in link created (returns to %s)", redirect_uri)
        if catcher:
            try:
                await catcher.start()
            except OSError:
                if pasted is None:
                    raise
                catcher = None      # port busy: the pasted address still works
        if url_callback:
            url_callback(authorization_url)
            return
        print("\n" + "=" * 78)
        print("Open this link in your browser and log in to Robinhood:\n")
        print(authorization_url)
        print("=" * 78)
        if manual:
            print(
                "\nAfter you approve, the browser goes to a 127.0.0.1 page that may not load."
                "\nThat is fine. Copy the WHOLE address from the address bar and paste it here."
            )
        else:
            print(f"\nWaiting for the login to finish (listening on 127.0.0.1:{config.OAUTH_CALLBACK_PORT})...")
            if open_browser:
                try:
                    webbrowser.open(authorization_url)
                except Exception:
                    pass

    async def callback_handler() -> AuthorizationCodeResult:
        if manual:
            text = await asyncio.to_thread(input, "\nPaste the redirected URL: ")
            query = _parse_pasted_redirect(text)
        elif pasted is not None:
            waiting = [pasted] + ([asyncio.ensure_future(catcher.wait())] if catcher else [])
            try:
                done, _ = await asyncio.wait(waiting, timeout=LOGIN_TIMEOUT_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for extra in waiting[1:]:
                    extra.cancel()
                if catcher:
                    await catcher.stop()
            if not done:
                raise asyncio.TimeoutError()
            result = next(iter(done)).result()
            query = _parse_pasted_redirect(result) if isinstance(result, str) else result
        else:
            assert catcher is not None
            try:
                query = await asyncio.wait_for(catcher.wait(), LOGIN_TIMEOUT_SECONDS)
            finally:
                await catcher.stop()

        if "error" in query:
            raise RuntimeError(f"Robinhood login failed: {query.get('error')} {query.get('error_description', '')}")
        if "code" not in query:
            raise RuntimeError("No ?code= found in the redirected URL.")
        waited = time.time() - link_given_at[-1] if link_given_at else 0.0
        log.info("Robinhood code received %.0f s after the sign-in link was created; exchanging it now", waited)
        return AuthorizationCodeResult(code=query["code"], state=query.get("state"), iss=query.get("iss"))

    provider = OAuthClientProvider(
        server_url=config.ROBINHOOD_MCP_URL,
        client_metadata=OAuthClientMetadata(
            client_name=config.OAUTH_CLIENT_NAME,
            redirect_uris=redirect_uris,
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            scope=config.OAUTH_SCOPE,
        ),
        storage=store,
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )

    client = create_mcp_http_client(auth=provider)
    try:
        async with client:
            async with streamable_http_client(config.ROBINHOOD_MCP_URL, http_client=client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await _list_tools(session)
    finally:
        if catcher:     # free the callback port whatever happened
            try:
                await catcher.stop()
            except Exception:  # noqa: BLE001
                pass

    # Save the real token endpoint so later refreshes go to the right place.
    metadata = provider.context.oauth_metadata
    if metadata and metadata.token_endpoint:
        store.update(token_endpoint=str(metadata.token_endpoint))
    store.update(server_url=config.ROBINHOOD_MCP_URL, logged_in_at=time.time())
    real.write(store.read())          # the new login replaces the old one only now
    save_tools(tools)
    return tools


# =============================================================================
# Token refresh (no browser)
# =============================================================================
class TokenManager:
    def __init__(self, store: AuthStore | None = None):
        self.store = store or AuthStore()
        self._lock = asyncio.Lock()

    def _require(self) -> dict[str, Any]:
        data = self.store.read()
        if not (data.get("tokens") or {}).get("access_token"):
            raise LoginRequired("Robinhood is not connected. Connect it on the Robinhood page.")
        if str(data.get("method") or "").lower() == "login":
            # Saved by the email + password sign-in: those tokens are not for the Agentic server.
            raise LoginRequired("Robinhood is connected with email and password. Restart ProfitBridge, "
                                "or connect Robinhood again.")
        return data

    async def get_access_token(self) -> str:
        async with self._lock:
            data = self._require()
            expires_at = self.store.expires_at()
            if expires_at is not None and expires_at - time.time() < REFRESH_MARGIN_SECONDS:
                data = await self._refresh(data)
            return data["tokens"]["access_token"]

    async def force_refresh(self) -> str:
        async with self._lock:
            data = await self._refresh(self._require())
            return data["tokens"]["access_token"]

    async def refresh_if_expiring(self, within_seconds: float) -> bool:
        """Used by the background keep-alive. Returns True if it refreshed."""
        async with self._lock:
            data = self._require()
            expires_at = self.store.expires_at()
            if expires_at is None or expires_at - time.time() > within_seconds:
                return False
            await self._refresh(data)
            return True

    async def _refresh(self, data: dict[str, Any]) -> dict[str, Any]:
        tokens = data.get("tokens") or {}
        refresh_token = tokens.get("refresh_token")
        client_id = (data.get("client_info") or {}).get("client_id")
        token_endpoint = data.get("token_endpoint")
        if not (refresh_token and client_id and token_endpoint):
            raise LoginRequired("The Robinhood login expired and cannot be renewed. Connect Robinhood again.")

        form = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "resource": data.get("server_url") or config.ROBINHOOD_MCP_URL,
        }
        async with httpx2.AsyncClient(timeout=30) as http:
            response = await http.post(token_endpoint, data=form, headers={"Accept": "application/json"})

        if response.status_code in (400, 401):
            # Refresh token expired or revoked: only a new browser login fixes it.
            log.error("Token refresh rejected (%s): %s", response.status_code, response.text[:300])
            raise LoginRequired("The Robinhood login expired. Connect Robinhood again.")
        response.raise_for_status()

        new_tokens = response.json()
        if not new_tokens.get("refresh_token"):
            new_tokens["refresh_token"] = refresh_token  # server may keep the old one
        data["tokens"] = new_tokens
        data["obtained_at"] = time.time()
        self.store.write(data)
        log.info("Robinhood access token refreshed (valid %ss)", new_tokens.get("expires_in", "?"))
        return data


# =============================================================================
# MCP session
# =============================================================================
def _is_unauthorized(exc: BaseException) -> bool:
    """True if a 401 is anywhere inside exc (exception groups, causes)."""
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        e = stack.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        response = getattr(e, "response", None)
        if getattr(response, "status_code", None) == 401:
            return True
        if "401" in str(e) and "nauthorized" in str(e):
            return True
        stack.extend(getattr(e, "exceptions", ()) or ())
        for linked in (e.__cause__, e.__context__):
            if linked is not None:
                stack.append(linked)
    return False


@asynccontextmanager
async def _open_session(token: str, seen: dict[str, Any] | None = None) -> AsyncIterator[ClientSession]:
    client = create_mcp_http_client(
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx2.Timeout(30, read=120),
    )

    # The SDK turns an HTTP 401 into a generic "Server returned an error response",
    # so watch the raw responses to know when the token was refused.
    async def on_response(response: httpx2.Response) -> None:
        if seen is not None and response.status_code in (401, 403):
            seen["status"] = response.status_code

    hooks = dict(client.event_hooks)
    hooks["response"] = [*hooks.get("response", []), on_response]
    client.event_hooks = hooks
    async with client:
        async with streamable_http_client(config.ROBINHOOD_MCP_URL, http_client=client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


@asynccontextmanager
async def mcp_session(tokens: TokenManager) -> AsyncIterator[ClientSession]:
    """Authenticated session. A 401 while *connecting* is fixed by one token
    refresh + reconnect. Nothing is retried after the session is handed out,
    so a tool call (an order) is never sent twice."""
    token = await tokens.get_access_token()

    for attempt in (1, 2):
        stack = AsyncExitStack()
        seen: dict[str, Any] = {}
        try:
            session = await stack.enter_async_context(_open_session(token, seen))
        except Exception as exc:
            await stack.aclose()
            refused = seen.get("status") == 401 or _is_unauthorized(exc)
            if attempt == 1 and refused:
                log.info("Robinhood answered 401, refreshing token and reconnecting")
                token = await tokens.force_refresh()
                continue
            if refused or seen.get("status") == 403:
                raise LoginRequired("Robinhood rejected the login. Connect Robinhood again.") from exc
            raise

        async with stack:
            yield session
        return


# =============================================================================
# Tools
# =============================================================================
async def _list_tools(session: ClientSession) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = await session.list_tools(cursor=cursor) if cursor else await session.list_tools()
        for tool in page.tools:
            annotations = tool.annotations.model_dump(by_alias=True, exclude_none=True) if tool.annotations else {}
            tools.append(
                {
                    "name": tool.name,
                    "title": tool.title,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "annotations": annotations,
                }
            )
        cursor = getattr(page, "next_cursor", None)
        if not cursor:
            return tools


async def list_tools(tokens: TokenManager) -> list[dict[str, Any]]:
    async with mcp_session(tokens) as session:
        tools = await _list_tools(session)
    save_tools(tools)
    return tools


def save_tools(tools: list[dict[str, Any]]) -> None:
    config.TOOLS_FILE.write_text(json.dumps(tools, indent=2), encoding="utf-8")


def load_saved_tools() -> list[dict[str, Any]]:
    if not config.TOOLS_FILE.exists():
        return []
    try:
        return json.loads(config.TOOLS_FILE.read_text(encoding="utf-8"))
    except ValueError:
        return []


def result_to_dict(result: Any) -> dict[str, Any]:
    """CallToolResult -> plain dict for logs and API responses."""
    content = []
    for item in getattr(result, "content", None) or []:
        if getattr(item, "type", None) == "text":
            text = item.text
            try:
                content.append(json.loads(text))
            except ValueError:
                content.append(text)
        else:
            content.append(item.model_dump(mode="json", by_alias=True, exclude_none=True))
    return {
        "is_error": bool(getattr(result, "is_error", False)),
        "content": content,
        "structured": getattr(result, "structured_content", None),
    }


async def call_tool(tokens: TokenManager, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    async with mcp_session(tokens) as session:
        result = await session.call_tool(name, arguments)
    return result_to_dict(result)


# =============================================================================
# Shared long-lived session
# =============================================================================
MUTATING_PREFIXES = ("place_", "cancel_", "exercise_", "decline_", "replace_")


class SharedSession:
    """One MCP session kept open and reused by every request.

    Opening a session costs several network round trips, so reusing it makes the
    dashboard and order placement much faster.

    - The session is opened and closed by one owner task (required by the MCP SDK).
    - It is reopened when the access token changes, when it gets old, or after an error.
    - Read-only calls are retried once on a fresh session.
    - Calls that change something (place_, cancel_ ...) are NEVER retried. If the
      session has been idle, it is pinged first so a dead connection is replaced
      before the order is sent, not during it.
    """

    MAX_AGE_SECONDS = 900
    IDLE_PING_SECONDS = 15

    def __init__(self, tokens: TokenManager):
        self.tokens = tokens
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._closing: asyncio.Event | None = None
        self._session: ClientSession | None = None
        self._token: str | None = None
        self._opened = 0.0
        self._last_ok = 0.0

    # ---------------------------------------------------------------- lifecycle
    async def _owner(self, ready: asyncio.Future, closing: asyncio.Event) -> None:
        try:
            async with mcp_session(self.tokens) as session:
                self._session = session
                if not ready.done():
                    ready.set_result(None)
                await closing.wait()
        except BaseException as exc:  # noqa: BLE001
            if not ready.done():
                ready.set_exception(exc)
            elif not isinstance(exc, asyncio.CancelledError):
                log.info("Robinhood session ended (%s); it will reconnect on the next call", type(exc).__name__)
        finally:
            if self._closing is closing:
                self._session = None

    def _current_token(self) -> str | None:
        return (self.tokens.store.read().get("tokens") or {}).get("access_token")

    async def _close_locked(self) -> None:
        task, closing = self._task, self._closing
        self._task = self._closing = self._session = None
        if task and not task.done():
            if closing:
                closing.set()
            try:
                await asyncio.wait_for(asyncio.shield(task), 5)
            except Exception:  # noqa: BLE001
                task.cancel()

    async def _ensure(self) -> ClientSession:
        async with self._lock:
            healthy = (
                self._session is not None
                and self._task is not None and not self._task.done()
                and time.time() - self._opened < self.MAX_AGE_SECONDS
                and self._token == self._current_token()
            )
            if healthy:
                return self._session  # type: ignore[return-value]
            await self._close_locked()
            ready: asyncio.Future = asyncio.get_running_loop().create_future()
            closing = asyncio.Event()
            self._closing = closing
            self._task = asyncio.create_task(self._owner(ready, closing))
            try:
                await ready
            except BaseException as exc:
                self._task = self._closing = None
                leaf = exc
                while getattr(leaf, "exceptions", None):
                    leaf = leaf.exceptions[0]
                raise leaf from None
            self._opened = self._last_ok = time.time()
            self._token = self._current_token()
            return self._session  # type: ignore[return-value]

    async def invalidate(self) -> None:
        async with self._lock:
            await self._close_locked()

    close = invalidate

    @asynccontextmanager
    async def use(self) -> AsyncIterator["SharedSession"]:
        """`async with shared.use() as session:` then `await session.call_tool(...)`."""
        yield self

    # ---------------------------------------------------------------- calls
    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        arguments = arguments or {}
        session = await self._ensure()
        if name.startswith(MUTATING_PREFIXES):
            if time.time() - self._last_ok > self.IDLE_PING_SECONDS:
                try:
                    await asyncio.wait_for(session.send_ping(), 8)
                except Exception:  # noqa: BLE001 - dead connection: replace it before sending
                    await self.invalidate()
                    session = await self._ensure()
            result = await asyncio.wait_for(session.call_tool(name, arguments), 90)
            self._last_ok = time.time()
            return result
        try:
            result = await asyncio.wait_for(session.call_tool(name, arguments), 45)
        except LoginRequired:
            raise
        except Exception as exc:  # noqa: BLE001 - read-only: one retry on a new session
            log.info("Robinhood call %s failed (%s), reconnecting", name, type(exc).__name__)
            await self.invalidate()
            session = await self._ensure()
            result = await asyncio.wait_for(session.call_tool(name, arguments), 45)
        self._last_ok = time.time()
        return result

    async def list_tools(self, **kwargs: Any) -> Any:
        session = await self._ensure()
        try:
            return await asyncio.wait_for(session.list_tools(**kwargs), 45)
        except Exception:  # noqa: BLE001
            await self.invalidate()
            session = await self._ensure()
            return await asyncio.wait_for(session.list_tools(**kwargs), 45)
