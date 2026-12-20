"""Connections to MCP servers (the connectors).

Each connection lives in a task of its own, because the MCP library has to be
closed by the task that opened it. It stays open until the user disconnects or
the app quits; one that breaks is dropped and opened again at the next call.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from steadesk.auth.api_keys import env_without_secrets
from steadesk.plugins.catalog import ConnectorDef, get_connector
from steadesk.plugins.credentials import CredentialStore
from steadesk.plugins.oauth import BearerAuth, SignInError

logger = logging.getLogger(__name__)

OPEN_TIMEOUT_S = 60
CALL_TIMEOUT_S = 120


@dataclass
class MCPConnection:
    session: ClientSession
    tools: list[dict]
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None


def explain(exc: BaseException) -> str:
    """The useful part of an error; the MCP library wraps them in groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return "It didn't accept the sign-in." if code in (401, 403) else f"The service answered with error {code}."
    if isinstance(exc, httpx.TransportError):
        return "The service couldn't be reached."
    return str(exc) or type(exc).__name__


class MCPManager:
    def __init__(self, credentials: CredentialStore | None = None):
        self._connections: dict[str, MCPConnection] = {}
        self._credentials = credentials or CredentialStore()
        self._lock = asyncio.Lock()

    # ── Opening and closing ──────────────────────────────────────────

    async def connect(self, connector_id: str) -> list[dict]:
        """Open the connection (or keep the open one) and return its tools. SignInError / ValueError if it can't."""
        async with self._lock:
            if connector_id in self._connections:
                return self._connections[connector_id].tools
            definition = get_connector(connector_id)
            if definition is None:
                raise ValueError(f"Connector '{connector_id}' is not in the catalog")
            opened: asyncio.Future[MCPConnection] = asyncio.get_running_loop().create_future()
            task = asyncio.create_task(self._hold(definition, opened))
            try:
                connection = await asyncio.wait_for(asyncio.shield(opened), OPEN_TIMEOUT_S)
            except asyncio.TimeoutError:
                task.cancel()
                raise SignInError(f"{definition.name} didn't answer.") from None
            connection.task = task
            self._connections[connector_id] = connection
            return connection.tools

    async def _hold(self, definition: ConnectorDef, opened: asyncio.Future) -> None:
        connection = None
        try:
            async with self._streams(definition) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                connection = MCPConnection(session, [
                    {"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema} for t in listed.tools])
                opened.set_result(connection)
                await connection.stop.wait()
        except Exception as exc:
            if not opened.done():
                opened.set_exception(SignInError(explain(exc)))
                opened.exception()  # seen, even when the caller gave up waiting
            elif not connection or not connection.stop.is_set():
                logger.warning("Connector %s stopped: %s", definition.id, explain(exc))
        finally:
            if connection and self._connections.get(definition.id) is connection:
                del self._connections[definition.id]

    @asynccontextmanager
    async def _streams(self, definition: ConnectorDef):
        if definition.auth_type == "local":
            command = _local_command(definition)
            params = StdioServerParameters(command=command[0], args=command[1:], env=env_without_secrets())
            async with stdio_client(server=params) as (read, write):
                yield read, write
            return
        credentials = self._credentials.get(definition.id) or {}
        if not credentials.get("access_token"):
            raise SignInError(f"Sign in to {definition.name} first.")
        auth = BearerAuth(definition.name, credentials, lambda c: self._credentials.set(definition.id, c))
        timeout = httpx.Timeout(30, read=CALL_TIMEOUT_S)
        async with httpx.AsyncClient(auth=auth, timeout=timeout) as client:
            async with streamable_http_client(definition.url, http_client=client) as (read, write, _):
                yield read, write

    async def disconnect(self, connector_id: str) -> None:
        connection = self._connections.pop(connector_id, None)
        if connection:
            connection.stop.set()
            _, running = await asyncio.wait({connection.task}, timeout=5)
            for task in running:
                task.cancel()

    async def shutdown(self) -> None:
        await asyncio.gather(*(self.disconnect(c) for c in list(self._connections)), return_exceptions=True)

    # ── Tools ────────────────────────────────────────────────────────

    async def call_tool(self, connector_id: str, tool_name: str, arguments: dict) -> str:
        """Run a tool and return its text. Raises with the service's message if it failed."""
        await self.connect(connector_id)  # opens it again if it broke
        session = self._connections[connector_id].session
        result = await asyncio.wait_for(session.call_tool(tool_name, arguments), CALL_TIMEOUT_S)
        text = "\n".join(block.text for block in result.content if hasattr(block, "text"))
        if result.isError:
            raise RuntimeError(text or "The connector reported an error.")
        return text

    def get_all_tools(self) -> list[dict]:
        """Tools of every open connector, named ``{connector_id}__{tool}``."""
        return [
            {
                "name": f"{connector_id}__{tool['name']}",
                "description": f"[{connector_id}] {tool['description']}",
                "parameters": tool["inputSchema"],
                "_connector_id": connector_id,
                "_original_name": tool["name"],
            }
            for connector_id, connection in self._connections.items() for tool in connection.tools
        ]

    def tools(self, connector_id: str) -> list[dict]:
        connection = self._connections.get(connector_id)
        return connection.tools if connection else []

    def is_connected(self, connector_id: str) -> bool:
        return connector_id in self._connections


def _local_command(definition: ConnectorDef) -> list[str]:
    if definition.missing:
        raise SignInError(f"Set {' and '.join(definition.missing)} in .env first.")
    command = [re.sub(r"\$([A-Z_][A-Z0-9_]*)", lambda m: os.environ.get(m.group(1), m.group(0)), a) for a in definition.command]
    if not Path(command[-1]).is_file():
        raise SignInError(f"{command[-1]} doesn't exist. Build the server first.")
    return command
