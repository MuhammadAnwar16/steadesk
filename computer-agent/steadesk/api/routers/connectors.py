"""Connectors: list, connect (token, browser sign-in or local program), disconnect."""

from __future__ import annotations

import asyncio
import logging
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from steadesk.plugins import oauth
from steadesk.plugins.catalog import ConnectorDef, get_connector, list_connectors
from steadesk.plugins.credentials import CredentialStore
from steadesk.plugins.manager import MCPManager, explain

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connectors", tags=["connectors"])

# Set by app.py at startup.
mcp_manager: MCPManager | None = None
cred_store: CredentialStore | None = None

_sign_ins: dict[str, asyncio.Task] = {}
_errors: dict[str, str] = {}  # why the last attempt failed, until the next one


class ConnectRequest(BaseModel):
    api_key: str | None = None


class ConnectorStatus(BaseModel):
    id: str
    name: str
    auth_type: str
    connected: bool
    tools: list[dict] = []
    missing: list[str] = []      # settings needed in .env before it can connect
    error: str | None = None
    token_label: str = ""
    token_url: str = ""
    token_hint: str = ""


class ConnectResponse(BaseModel):
    connected: bool = False
    auth_url: str | None = None
    tools: list[dict] = []


def _definition(connector_id: str) -> ConnectorDef:
    definition = get_connector(connector_id)
    if definition is None:
        raise HTTPException(404, f"Connector '{connector_id}' not found in catalog")
    if mcp_manager is None or cred_store is None:
        raise HTTPException(503, "Plugin system not initialized")
    return definition


@router.get("/", response_model=list[ConnectorStatus])
async def list_all_connectors():
    return [
        ConnectorStatus(
            id=c.id, name=c.name, auth_type=c.auth_type, connected=bool(mcp_manager and mcp_manager.is_connected(c.id)),
            tools=mcp_manager.tools(c.id) if mcp_manager else [], missing=c.missing, error=_errors.get(c.id),
            token_label=c.token_label, token_url=c.token_url, token_hint=c.token_hint,
        )
        for c in list_connectors()
    ]


@router.post("/{connector_id}/connect", response_model=ConnectResponse)
async def connect_connector(connector_id: str, body: ConnectRequest | None = None):
    """Connects at once, or returns ``auth_url`` for the browser; then poll the list for ``connected`` or ``error``."""
    definition = _definition(connector_id)
    _errors.pop(connector_id, None)
    if definition.missing:
        raise HTTPException(409, f"Set {' and '.join(definition.missing)} in .env first. See docs/connectors.md.")

    if definition.auth_type in ("sign_in", "google"):
        if running := _sign_ins.pop(connector_id, None):
            running.cancel()
        url: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        task = _sign_ins[connector_id] = asyncio.create_task(_sign_in(definition, url))
        await asyncio.wait({url, task}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        if not url.done():
            task.cancel()
            raise HTTPException(502, _errors.get(connector_id) or f"{definition.name} didn't answer.")
        return ConnectResponse(auth_url=url.result())

    if definition.auth_type == "token":
        token = (body.api_key or "").strip() if body else ""
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise HTTPException(400, f"Paste the {definition.token_label.lower()} again, without spaces or line breaks.")
        credentials = {"access_token": token}
    else:
        credentials = {"_marker": True}  # nothing secret; remembered for the next launch
    return ConnectResponse(connected=True, tools=await _open(definition, credentials))


async def _open(definition: ConnectorDef, credentials: dict) -> list[dict]:
    cred_store.set(definition.id, credentials)
    try:
        await mcp_manager.disconnect(definition.id)
        return await mcp_manager.connect(definition.id)
    except Exception as exc:
        cred_store.delete(definition.id)
        raise HTTPException(502, f"Couldn't connect. {explain(exc)}") from exc


async def _sign_in(definition: ConnectorDef, url: asyncio.Future) -> None:
    def open_url(address: str) -> None:
        if not url.done():
            url.set_result(address)

    try:
        if definition.auth_type == "google":
            credentials = await oauth.sign_in_google(
                definition, os.environ["GOOGLE_CLIENT_ID"], os.environ["GOOGLE_CLIENT_SECRET"], open_url)
        else:
            credentials = await oauth.sign_in(definition, open_url)
        await _open(definition, credentials)
    except HTTPException as exc:
        _errors[definition.id] = str(exc.detail)
    except Exception as exc:
        logger.warning("Sign-in to %s failed: %s", definition.id, type(exc).__name__)
        _errors[definition.id] = explain(exc)
    finally:
        if _sign_ins.get(definition.id) is asyncio.current_task():
            del _sign_ins[definition.id]


@router.delete("/{connector_id}")
async def disconnect_connector(connector_id: str):
    """Disconnect and forget the sign-in."""
    _definition(connector_id)
    _errors.pop(connector_id, None)
    await mcp_manager.disconnect(connector_id)
    cred_store.delete(connector_id)
    return {"disconnected": True}


@router.get("/{connector_id}/tools")
async def list_connector_tools(connector_id: str):
    _definition(connector_id)
    if not mcp_manager.is_connected(connector_id):
        raise HTTPException(404, f"Connector '{connector_id}' is not connected")
    return mcp_manager.tools(connector_id)
