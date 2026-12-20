import asyncio

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from steadesk.sessions import session_store

router = APIRouter()


class RenameSessionRequest(BaseModel):
    title: str


class UndoRequest(BaseModel):
    ids: list[str]


@router.get("/api/sessions")
async def list_sessions():
    return session_store.list_sessions()


@router.get("/api/search")
async def search_chats(q: str):
    """Chats that contain the text, with the place it was found."""
    text = q.strip()
    return {"results": await asyncio.to_thread(session_store.search, text) if len(text) >= 2 else []}


@router.get("/api/activity")
async def list_activity(limit: int = Query(500, ge=1, le=10_000)):
    return {"entries": await asyncio.to_thread(session_store.activity, limit)}


@router.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    meta = session_store.get(session_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Session not found")
    transcript = session_store.load_transcript(session_id)
    return {"session": meta, "transcript": transcript}


@router.get("/api/sessions/{session_id}/frames/{name}")
async def get_frame(session_id: str, name: str):
    """A step's saved screen (JPEG). <img> tags pass the API token as ?token=."""
    path = session_store.frame_path(session_id, name)   # invalid ids/names → 400
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Frame not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/sessions/{session_id}/changes")
async def list_changes(session_id: str):
    """Files this chat's tasks changed through the files tool, oldest first."""
    return {"changes": session_store.changes(session_id).list()}


@router.post("/api/sessions/{session_id}/changes/undo")
async def undo_changes(session_id: str, body: UndoRequest):
    log = session_store.changes(session_id)
    failed = await asyncio.to_thread(log.undo, body.ids) if log.file.exists() else []
    return {"failed": failed, "changes": log.list()}


@router.patch("/api/sessions/{session_id}")
async def rename_session(session_id: str, body: RenameSessionRequest):
    meta = session_store.get(session_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Session not found")
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty")
    session_store.update(session_id, title=title)
    return session_store.get(session_id)


@router.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str):
    session_store.delete(session_id)
