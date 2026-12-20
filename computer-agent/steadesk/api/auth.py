"""Authentication for the local API.

The API can run shell commands and capture the screen, so binding to 127.0.0.1 is
not enough: any web page open in the user's browser can send requests to
localhost. Every request must therefore carry a per-launch secret token.

* The token comes from ``STEADESK_TOKEN`` if set, otherwise a fresh random token is
  generated at startup and written to ``~/.steadesk/api_token`` (owner-only).
* The desktop app's main process reads that file and attaches the token as
  ``Authorization: Bearer <token>``; WebSockets and ``<img>`` URLs, which cannot
  set headers, pass ``?token=``.
* Browser origins other than the app's are refused, as defence in depth.
"""

from __future__ import annotations

import hmac
import os
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

from steadesk.safety.files import steadesk_home, write_private

# Origins the Electron renderer runs on: the Vite dev server, and file:// in
# production, where Chromium sends "null" on fetches but "file://" on WebSockets.
# No website can have either as its own origin except a sandboxed iframe ("null").
ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "null",
    "file://",
]
ALLOWED_ORIGIN_REGEX = r"^http://(localhost|127\.0\.0\.1):\d+$"


def token_file() -> Path:
    return steadesk_home() / "api_token"


def load_or_create_token() -> str:
    """Return the API token, generating and persisting a new one unless STEADESK_TOKEN is set."""
    env = os.environ.get("STEADESK_TOKEN", "").strip()
    if env:
        return env
    token = secrets.token_urlsafe(32)
    write_private(token_file(), token)
    return token


def _origin_allowed(origin: str | None) -> bool:
    if origin is None:
        return True  # non-browser client (CLI, tests); the token still applies
    return origin in ALLOWED_ORIGINS or re.match(ALLOWED_ORIGIN_REGEX, origin) is not None


class TokenAuthMiddleware:
    """Reject any HTTP request or WebSocket under /api without the right token."""

    def __init__(self, app: ASGIApp, token: str, protected_prefix: str = "/api"):
        self.app = app
        self.token = token.encode()
        self.prefix = protected_prefix

    def _presented_token(self, scope: Scope) -> bytes | None:
        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"")
        if auth[:7].lower() == b"bearer ":
            return auth[7:].strip()
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        values = query.get("token")
        return values[0].encode() if values else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or not scope.get("path", "").startswith(self.prefix):
            return await self.app(scope, receive, send)
        # CORS preflight carries no credentials; CORSMiddleware (outside us) answers it.
        if scope["type"] == "http" and scope.get("method") == "OPTIONS":
            return await self.app(scope, receive, send)

        headers = dict(scope.get("headers") or [])
        origin = headers.get(b"origin")
        origin_ok = _origin_allowed(origin.decode("latin-1") if origin is not None else None)
        presented = self._presented_token(scope)
        token_ok = presented is not None and hmac.compare_digest(presented, self.token)

        if origin_ok and token_ok:
            return await self.app(scope, receive, send)

        if scope["type"] == "websocket":
            # Closing before accept makes the server refuse the handshake (HTTP 403).
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 4401 if origin_ok else 4403})
            return
        status = 403 if not origin_ok else 401
        body = b'{"detail":"Origin not allowed"}' if not origin_ok else b'{"detail":"Missing or invalid API token"}'
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
        await send({"type": "http.response.body", "body": body})
