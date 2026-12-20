"""The connectors Steadesk supports.

Most are the service's own hosted MCP server, reached over HTTPS, so there is
nothing to install and no third-party code between Steadesk and your account.

How each one signs in (``auth_type``):
  token         you paste an access token
  sign_in       in the browser; the service registers Steadesk by itself
  google        in the browser, with your own Google client ID (see docs/connectors.md)
  local         a program you installed yourself, started by Steadesk
"""

from __future__ import annotations

import os
from dataclasses import dataclass

_GOOGLE = "https://www.googleapis.com/auth/"


@dataclass(frozen=True)
class ConnectorDef:
    """Definition of a single connector (no credentials stored here)."""

    id: str
    name: str
    auth_type: str
    url: str = ""                       # hosted MCP server (Streamable HTTP)
    command: tuple[str, ...] = ()       # local: program and arguments; $VAR is filled in from the environment
    scopes: tuple[str, ...] = ()        # google
    needs_env: tuple[str, ...] = ()     # settings in .env without which it can't connect
    token_label: str = ""
    token_url: str = ""                 # page where the user makes a token
    token_hint: str = ""

    @property
    def missing(self) -> list[str]:
        return [name for name in self.needs_env if not os.environ.get(name)]


_GOOGLE_ENV = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")

CATALOG: dict[str, ConnectorDef] = {c.id: c for c in (
    ConnectorDef(
        "gmail", "Gmail", "google", "https://gmailmcp.googleapis.com/mcp/v1", needs_env=_GOOGLE_ENV,
        scopes=(_GOOGLE + "gmail.readonly", _GOOGLE + "gmail.compose", _GOOGLE + "gmail.modify"),
    ),
    ConnectorDef(
        "gcalendar", "Google Calendar", "google", "https://calendarmcp.googleapis.com/mcp/v1", needs_env=_GOOGLE_ENV,
        scopes=(_GOOGLE + "calendar.calendarlist.readonly", _GOOGLE + "calendar.events.freebusy",
                _GOOGLE + "calendar.events.readonly", _GOOGLE + "calendar.events"),
    ),
    ConnectorDef(
        "gdrive", "Google Drive", "google", "https://drivemcp.googleapis.com/mcp/v1", needs_env=_GOOGLE_ENV,
        scopes=(_GOOGLE + "drive.readonly", _GOOGLE + "drive.file"),
    ),
    ConnectorDef(
        "github", "GitHub", "token", "https://api.githubcopilot.com/mcp/", token_label="Personal access token",
        token_url="https://github.com/settings/personal-access-tokens/new",
        token_hint="Steadesk can do what the token allows, so give it only the repositories and rights you need.",
    ),
    ConnectorDef("linear", "Linear", "sign_in", "https://mcp.linear.app/mcp"),
    ConnectorDef("notion", "Notion", "sign_in", "https://mcp.notion.com/mcp"),
    # github.com/marcelmarais/spotify-mcp-server, cloned, built and signed in by the user
    ConnectorDef("spotify", "Spotify", "local", command=("node", "$SPOTIFY_MCP_DIR/build/index.js"),
                 needs_env=("SPOTIFY_MCP_DIR",)),
)}


def get_connector(connector_id: str) -> ConnectorDef | None:
    return CATALOG.get(connector_id)


def list_connectors() -> list[ConnectorDef]:
    return list(CATALOG.values())
