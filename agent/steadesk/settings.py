"""Settings the backend enforces: what Steadesk may not touch, and when it pauses.

Kept in ~/.steadesk/settings.json. Changed only through the app (the API needs the
token); the agent is asked for approval before any command that names the folder.
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, Field, ValidationError, field_validator

from steadesk.safety.files import steadesk_home, write_private

logger = logging.getLogger(__name__)

PASSWORD_MANAGERS = ["1Password", "Bitwarden", "Dashlane", "KeePassXC", "Keychain Access", "LastPass", "Passwords"]


class Settings(BaseModel):
    # Never clicked, typed into or opened, and covered in every screenshot
    blocked_apps: list[str] = Field(default_factory=lambda: list(PASSWORD_MANAGERS), max_length=100)
    blocked_folders: list[str] = Field(default_factory=list, max_length=100)
    blocked_sites: list[str] = Field(default_factory=list, max_length=100)
    pause_on_mouse: bool = True
    # Replay pictures older than this are deleted; 0 keeps them until the chat is deleted
    replay_days: int = Field(0, ge=0, le=3650)

    @field_validator("blocked_apps", "blocked_folders", "blocked_sites")
    @classmethod
    def _clean(cls, values: list[str]) -> list[str]:
        seen: dict[str, str] = {}
        for v in values:
            v = v.strip()
            if len(v) < 2 and v:
                raise ValueError("Use at least two characters.")
            if len(v) > 500:
                raise ValueError("That is too long.")
            if v:
                seen.setdefault(v.casefold(), v)
        return list(seen.values())

    @field_validator("blocked_sites")
    @classmethod
    def _hosts(cls, values: list[str]) -> list[str]:
        """Accept a pasted address and keep its host."""
        return [v.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].removeprefix("www.").lower() for v in values]


def _file():
    return steadesk_home() / "settings.json"


def load_settings() -> Settings:
    try:
        return Settings.model_validate(json.loads(_file().read_text("utf-8")))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError, ValidationError) as exc:
        logger.warning("settings.json could not be read, using the defaults: %s", type(exc).__name__)
        return Settings()


def save_settings(settings: Settings) -> Settings:
    write_private(_file(), settings.model_dump_json(indent=2))
    return settings
