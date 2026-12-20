"""Provider API keys for the desktop app: which are set up, add one, remove one.

A key only ever travels towards the backend. Responses say where it came from and
show its last four characters, never the key.
"""

from __future__ import annotations

import logging

import anthropic
import openai
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from steadesk.auth import (
    PROVIDERS,
    ProviderSpec,
    clear_api_key,
    get_provider,
    resolve_api_key,
    save_api_key,
    validate_api_key,
)

logger = logging.getLogger(__name__)
router = APIRouter()

CHECK_TIMEOUT_S = 10


class SaveKeyRequest(BaseModel):
    api_key: str


def _provider(provider_id: str) -> ProviderSpec:
    spec = get_provider(provider_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Unknown provider '{provider_id}'")
    return spec


def _status(spec: ProviderSpec) -> dict:
    found = resolve_api_key(spec.id)
    key = found.api_key or ""
    return {
        "id": spec.id,
        "label": spec.label,
        "key_url": spec.api_key_url,
        "configured": bool(key),
        "ending": key[-4:] if len(key) >= 20 else None,
        # Set in the shell or system: Steadesk uses it but can't change it
        "from_environment": found.from_environment,
    }


async def check_key(provider_id: str, api_key: str) -> bool | None:
    """Ask the provider for its model list, which is free and runs no model.

    True: accepted. False: the provider rejects the key. None: couldn't tell
    (offline, provider down, or a restricted key that may not list models).
    """
    options = {"api_key": api_key, "timeout": CHECK_TIMEOUT_S, "max_retries": 0}
    try:
        if provider_id == "anthropic":
            async with anthropic.AsyncAnthropic(**options) as client:
                await client.models.list(limit=1)
        else:
            async with openai.AsyncOpenAI(**options) as client:
                await client.models.list()
        return True
    except (anthropic.AuthenticationError, openai.AuthenticationError):
        return False
    except (anthropic.APIError, openai.APIError) as exc:
        logger.info("Could not check the %s key: %s", provider_id, type(exc).__name__)
        return None


@router.get("/api/keys")
async def list_keys():
    return {"providers": [_status(spec) for spec in PROVIDERS]}


@router.post("/api/keys/{provider_id}")
async def save_key(provider_id: str, body: SaveKeyRequest):
    """Check the key with its provider, then save it. `verified` is false if the check couldn't be made."""
    spec = _provider(provider_id)
    if resolve_api_key(spec.id).from_environment:
        raise HTTPException(status_code=409, detail=f"The {spec.label} key is set in your system's environment. Change it there.")
    key = body.api_key.strip()
    for other in PROVIDERS:
        if other.id != spec.id and _looks_like(other.id, key):
            raise HTTPException(status_code=400, detail=f"That looks like a key for {other.label}.")
    try:
        validate_api_key(key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    accepted = await check_key(spec.id, key)
    if accepted is False:
        raise HTTPException(status_code=400, detail=f"{spec.label} didn't accept this key. Check that you copied all of it.")
    try:
        save_api_key(spec.id, key)
    except OSError as exc:
        logger.error("Could not save the key: %s", exc)
        raise HTTPException(status_code=500, detail="Couldn't save the key on this computer.") from exc
    return {"provider": _status(spec), "verified": accepted is True}


@router.delete("/api/keys/{provider_id}", status_code=204)
async def remove_key(provider_id: str):
    spec = _provider(provider_id)
    if resolve_api_key(spec.id).from_environment:
        raise HTTPException(status_code=409, detail=f"The {spec.label} key is set in your system's environment. Remove it there.")
    try:
        clear_api_key(spec.id)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _looks_like(provider_id: str, key: str) -> bool:
    is_anthropic = key.startswith("sk-ant-")
    return is_anthropic if provider_id == "anthropic" else key.startswith("sk-") and not is_anthropic
