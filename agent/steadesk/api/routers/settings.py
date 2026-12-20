"""GET/PATCH /api/settings — what the agent may not touch, and when it pauses."""

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from steadesk.sessions import session_store
from steadesk.settings import Settings, load_settings, save_settings

router = APIRouter()


@router.get("/api/settings")
async def get_settings() -> Settings:
    return load_settings()


@router.patch("/api/settings")
async def change_settings(changes: dict) -> Settings:
    unknown = set(changes) - set(Settings.model_fields)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown setting: {', '.join(sorted(unknown))}")
    try:
        saved = save_settings(Settings.model_validate({**load_settings().model_dump(), **changes}))
    except ValidationError as exc:
        message = exc.errors()[0]["msg"].removeprefix("Value error, ")
        raise HTTPException(status_code=400, detail=message) from exc
    if "replay_days" in changes:
        await asyncio.to_thread(session_store.delete_old_frames, saved.replay_days)
    return saved
