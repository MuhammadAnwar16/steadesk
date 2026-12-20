"""Signing in to a connector in the user's own browser.

The provider sends the browser back to a tiny server on 127.0.0.1 that exists
only during the sign-in. ``state`` and PKCE make sure the answer belongs to this
sign-in and can't be used by anyone else. Afterwards :class:`BearerAuth` keeps
the access token fresh; it never opens a browser by itself.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
import time
import urllib.parse
from typing import Callable

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from mcp.client.auth import OAuthClientProvider
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

from steadesk.plugins.catalog import ConnectorDef

GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
SIGN_IN_TIMEOUT_S = 300
EARLY_S = 60  # refresh this long before the token runs out

_PAGE = """<!doctype html><meta charset="utf-8"><title>Steadesk</title>
<style>:root{{color-scheme:light dark}}body{{font:16px system-ui,sans-serif;display:grid;place-items:center;height:100vh;margin:0}}</style>
<p>{}</p>"""


class SignInError(Exception):
    """The sign-in didn't work, or has to be done again. The message is for the user."""


class CallbackServer:
    """Waits on 127.0.0.1 for the browser to come back."""

    def __init__(self, state: str | None = None):
        self.state = state  # None: the MCP library checks it
        self.port = 0
        self._answer: asyncio.Future = asyncio.get_running_loop().create_future()

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}/callback"

    async def __aenter__(self) -> "CallbackServer":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.get("/callback")
        async def _callback(request: Request):
            code, state = request.query_params.get("code"), request.query_params.get("state")
            if self.state and not secrets.compare_digest(state or "", self.state):
                return HTMLResponse(_PAGE.format("This sign-in isn't the one Steadesk is waiting for."), status_code=400)
            if not self._answer.done():
                self._answer.set_result((code, state))
            if not code:
                return HTMLResponse(_PAGE.format("The sign-in was cancelled. You can close this tab."), status_code=400)
            return HTMLResponse(_PAGE.format("Signed in. You can close this tab and go back to Steadesk."))

        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", access_log=False))
        self._task = asyncio.create_task(self._server.serve())
        while not self._server.started:
            if self._task.done():
                raise SignInError("Couldn't start the sign-in on this computer.")
            await asyncio.sleep(0.02)
        self.port = self._server.servers[0].sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_) -> None:
        await asyncio.sleep(0.2)  # let the browser get its page
        self._server.should_exit = True
        await asyncio.wait({self._task}, timeout=5)

    async def answer(self) -> tuple[str, str | None]:
        try:
            code, state = await asyncio.wait_for(asyncio.shield(self._answer), SIGN_IN_TIMEOUT_S)
        except asyncio.TimeoutError:
            raise SignInError("The sign-in took too long. Try again.") from None
        if not code:
            raise SignInError("The sign-in was cancelled.")
        return code, state


def _credentials(tokens: dict, **client) -> dict:
    expires_in = tokens.get("expires_in")
    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token") or "",
        "expires_at": time.time() + int(expires_in) if expires_in else None,
        **client,
    }


async def sign_in_google(connector: ConnectorDef, client_id: str, client_secret: str, open_url: Callable[[str], None]) -> dict:
    """Google has no automatic registration: uses the user's own client ID."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    async with CallbackServer(secrets.token_urlsafe(32)) as callback:
        open_url(f"{GOOGLE_AUTHORIZE}?" + urllib.parse.urlencode({
            "client_id": client_id, "redirect_uri": callback.redirect_uri, "response_type": "code",
            "scope": " ".join(connector.scopes), "state": callback.state, "code_challenge": challenge,
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        }))
        code, _ = await callback.answer()
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(GOOGLE_TOKEN, data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": callback.redirect_uri,
                "client_id": client_id, "client_secret": client_secret, "code_verifier": verifier,
            })
    if response.status_code != 200:
        raise SignInError("Google didn't accept the sign-in. Check the client ID and secret.")
    return _credentials(response.json(), token_url=GOOGLE_TOKEN, client_id=client_id, client_secret=client_secret)


class _Memory:
    """What the MCP library keeps during the sign-in."""

    tokens: OAuthToken | None = None
    client: OAuthClientInformationFull | None = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


async def sign_in(connector: ConnectorDef, open_url: Callable[[str], None]) -> dict:
    """Services that register Steadesk by themselves; the MCP library finds out how."""
    memory = _Memory()
    async with CallbackServer() as callback:
        async def redirect(url: str) -> None:
            open_url(url)

        provider = OAuthClientProvider(
            connector.url,
            OAuthClientMetadata(client_name="Steadesk", redirect_uris=[callback.redirect_uri],
                                grant_types=["authorization_code", "refresh_token"], token_endpoint_auth_method="none"),
            memory, redirect_handler=redirect, callback_handler=callback.answer, timeout=SIGN_IN_TIMEOUT_S)
        async with httpx.AsyncClient(auth=provider, timeout=SIGN_IN_TIMEOUT_S + 30) as client:
            async with streamable_http_client(connector.url, http_client=client) as (read, write, _), ClientSession(read, write) as session:
                await session.initialize()
    if not memory.tokens or not memory.client:
        raise SignInError(f"{connector.name} didn't ask for a sign-in.")
    context = provider.context
    endpoint = (str(context.oauth_metadata.token_endpoint) if context.oauth_metadata
                else urllib.parse.urljoin(context.get_authorization_base_url(connector.url), "/token"))
    return _credentials(
        memory.tokens.model_dump(), token_url=endpoint, client_id=memory.client.client_id or "",
        client_secret=memory.client.client_secret or "", resource=context.get_resource_url())


class BearerAuth(httpx.Auth):
    """Sends the access token, and gets a new one when it has run out."""

    requires_response_body = True

    def __init__(self, name: str, credentials: dict, save: Callable[[dict], None]):
        self.name, self.credentials, self.save = name, credentials, save
        self._lock = asyncio.Lock()

    async def async_auth_flow(self, request: httpx.Request):
        expires = self.credentials.get("expires_at")
        if expires and time.time() > expires - EARLY_S:
            await self._refresh(self.credentials["access_token"])
        used = self.credentials["access_token"]
        request.headers["Authorization"] = f"Bearer {used}"
        response = yield request
        if response.status_code == 401:
            await self._refresh(used)
            request.headers["Authorization"] = f"Bearer {self.credentials['access_token']}"
            yield request

    async def _refresh(self, stale: str) -> None:
        async with self._lock:
            c = self.credentials
            if c["access_token"] != stale:
                return  # another request just did
            again = SignInError(f"{self.name} needs you to sign in again: open Connectors, disconnect it and connect it again.")
            if not c.get("refresh_token"):
                raise again
            data = {"grant_type": "refresh_token", "refresh_token": c["refresh_token"], "client_id": c["client_id"]}
            data |= {k: c[k] for k in ("client_secret", "resource") if c.get(k)}
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(c["token_url"], data=data)
            if response.status_code != 200:
                raise again
            tokens = response.json()
            c |= _credentials({"refresh_token": c["refresh_token"], **{k: v for k, v in tokens.items() if v}})
            self.save(c)
