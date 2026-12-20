"""API-key credential resolution.

Steadesk authenticates to LLM providers with API keys only. Keys are read from the
process environment first, then the system keychain (macOS Keychain, Windows
Credential Manager), then the ``.env`` file in the data folder. ``save_api_key``
puts a key in the keychain and takes any older copy out of ``.env``; only if this
computer has no keychain does it write ``.env``, with owner-only permissions.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

import keyring
from dotenv import dotenv_values
from keyring.errors import KeyringError

from steadesk.auth.catalog import PROVIDERS, get_provider
from steadesk.auth.llm_config import CREDENTIALS_DIR, DATA_ROOT
from steadesk.safety.files import steadesk_home, write_private

logger = logging.getLogger(__name__)

ENV_FILE = DATA_ROOT / ".env"
# {provider: last four characters}. Says which keys are in the keychain, so it is
# only opened (which can show a system prompt) when there is something to read.
KEYCHAIN_INDEX = CREDENTIALS_DIR / "api_keys.json"
KEYCHAIN_SERVICE = "steadesk-api-keys"
_keychain_cache: dict[str, str] = {}

# What API keys are made of. Anything else is a paste mistake, could not be sent
# in a header, or would be read back differently from .env.
_KEY_CHARS = re.compile(r"[A-Za-z0-9._~+/=:-]{1,500}")


@dataclass(slots=True)
class ResolvedAPIKey:
    api_key: str | None
    source: str | None  # e.g. "ANTHROPIC_API_KEY (environment)" or "ANTHROPIC_API_KEY (.env)"

    @property
    def from_environment(self) -> bool:
        """Set outside Steadesk, so Steadesk can't change or remove it."""
        return bool(self.source and self.source.endswith("(environment)"))


def _env_vars_for(provider_id: str) -> tuple[str, ...]:
    spec = get_provider(provider_id)
    if spec is None:
        raise ValueError(f"Unknown provider: {provider_id}")
    return spec.api_key_env_vars


def _file_values() -> dict[str, str]:
    if not ENV_FILE.exists():
        return {}
    return {k: v.strip() for k, v in dotenv_values(ENV_FILE).items() if v and v.strip()}


def resolve_api_key(provider_id: str) -> ResolvedAPIKey:
    """Find the API key for *provider_id* in the environment or ``.env``."""
    env_vars = _env_vars_for(provider_id)
    saved = _file_values()
    for name in env_vars:
        value = (os.environ.get(name) or "").strip()
        # load_dotenv() copies .env into the environment; that is still a saved key.
        if value and value != saved.get(name):
            return ResolvedAPIKey(api_key=value, source=f"{name} (environment)")
    if key := _from_keychain(provider_id):
        return ResolvedAPIKey(api_key=key, source="system keychain")
    for name in env_vars:
        if saved.get(name):
            return ResolvedAPIKey(api_key=saved[name], source=f"{name} (.env)")
    return ResolvedAPIKey(api_key=None, source=None)


def _keychain_index() -> dict[str, str]:
    try:
        return dict(json.loads(KEYCHAIN_INDEX.read_text("utf-8")))
    except (OSError, ValueError):
        return {}


def _from_keychain(provider_id: str) -> str | None:
    ending = _keychain_index().get(provider_id)
    if ending is None:
        return None
    cached = _keychain_cache.get(provider_id)
    if cached and cached[-4:] == ending:  # otherwise another process changed it
        return cached
    try:
        key = keyring.get_password(KEYCHAIN_SERVICE, provider_id)
    except KeyringError as exc:
        logger.warning("The keychain couldn't be read: %s", type(exc).__name__)
        return None
    if key:
        _keychain_cache[provider_id] = key
    return key


def _index_keychain(provider_id: str, ending: str | None) -> None:
    index = _keychain_index()
    _keychain_cache.pop(provider_id, None)
    index.pop(provider_id, None)
    if ending is not None:
        index[provider_id] = ending
    write_private(KEYCHAIN_INDEX, json.dumps(index))


def _forget_loaded(env_vars: tuple[str, ...]) -> None:
    """Drop copies load_dotenv() made, or the old key would win over a changed one."""
    saved = _file_values()
    for name in env_vars:
        if saved.get(name) and (os.environ.get(name) or "").strip() == saved[name]:
            del os.environ[name]


def env_without_secrets() -> dict[str, str]:
    """The environment for commands the agent runs: no API keys or API token."""
    hidden = {name for p in PROVIDERS for name in p.api_key_env_vars} | {"STEADESK_TOKEN"}
    return {k: v for k, v in os.environ.items() if k.upper() not in hidden}


def _write_env_file(lines: list[str]) -> None:
    write_private(ENV_FILE, "".join(lines), private_dir=ENV_FILE.parent == steadesk_home())


def validate_api_key(api_key: str) -> None:
    """Raise ValueError (with a message for the user) if this can't be an API key."""
    if not api_key:
        raise ValueError("API key cannot be empty.")
    if not _KEY_CHARS.fullmatch(api_key):
        raise ValueError("That doesn't look like an API key. Copy it again, without spaces or line breaks.")


def save_api_key(provider_id: str, api_key: str) -> str:
    """Store the key and return where it went, for a message to the user."""
    api_key = api_key.strip()
    validate_api_key(api_key)
    _env_vars_for(provider_id)  # unknown provider: fail before storing anything
    try:
        keyring.set_password(KEYCHAIN_SERVICE, provider_id, api_key)
    except KeyringError as exc:
        logger.warning("No usable keychain (%s); saving the key in .env", type(exc).__name__)
        return str(_save_to_env_file(provider_id, api_key))
    _index_keychain(provider_id, api_key[-4:])
    _clear_env_file(provider_id)
    return "the system keychain"


def _save_to_env_file(provider_id: str, api_key: str) -> Path:
    env_vars = _env_vars_for(provider_id)
    name = env_vars[0]
    _forget_loaded(env_vars)
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines(keepends=True) if ENV_FILE.exists() else []
    pattern = re.compile(rf"^\s*(export\s+)?{re.escape(name)}\s*=")
    new_line = f"{name}={api_key}\n"
    replaced = False
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = new_line
            replaced = True
    if not replaced:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(new_line)
    _write_env_file(lines)
    return ENV_FILE


def clear_api_key(provider_id: str) -> bool:
    """Forget the provider's saved key. Returns True if there was one."""
    stored = provider_id in _keychain_index()
    if stored:
        try:
            keyring.delete_password(KEYCHAIN_SERVICE, provider_id)
        except KeyringError as exc:
            logger.warning("The key couldn't be deleted from the keychain: %s", type(exc).__name__)
            raise OSError("The system keychain refused to delete the key.") from exc
        _index_keychain(provider_id, None)
    return _clear_env_file(provider_id) or stored


def _clear_env_file(provider_id: str) -> bool:
    if not ENV_FILE.exists():
        return False
    names = _env_vars_for(provider_id)
    _forget_loaded(names)
    patterns = [re.compile(rf"^\s*(export\s+)?{re.escape(n)}\s*=") for n in names]
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not any(p.match(line) for p in patterns)]
    if len(kept) == len(lines):
        return False
    _write_env_file(kept)
    return True
