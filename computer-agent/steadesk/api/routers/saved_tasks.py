"""Saved and scheduled tasks. The app starts them; see steadesk.sessions.saved."""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from steadesk.sessions.saved import SavedTask, SavedTaskInput, saved_tasks

router = APIRouter()


class SettleRequest(BaseModel):
    outcome: Literal["started", "missed", "skipped"]


@router.get("/api/saved-tasks")
async def list_saved() -> list[SavedTask]:
    return saved_tasks.list()


@router.post("/api/saved-tasks")
async def add_saved(body: SavedTaskInput) -> SavedTask:
    return saved_tasks.add(body)


@router.patch("/api/saved-tasks/{task_id}")
async def change_saved(task_id: str, body: SavedTaskInput) -> SavedTask:
    return _found(saved_tasks.change, task_id, body)


@router.post("/api/saved-tasks/{task_id}/settle")
async def settle_saved(task_id: str, body: SettleRequest) -> SavedTask:
    return _found(saved_tasks.settle, task_id, body.outcome)


@router.delete("/api/saved-tasks/{task_id}", status_code=204)
async def remove_saved(task_id: str):
    saved_tasks.remove(task_id)


def _found(fn, *args) -> SavedTask:
    try:
        return fn(*args)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Saved task not found") from exc
