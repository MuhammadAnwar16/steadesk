"""POST /api/attachments?name=... — keep a picture pasted into the message box."""

from fastapi import APIRouter, HTTPException, Request

from steadesk.orchestrator.attachments import MAX_BYTES, save_picture

router = APIRouter()


@router.post("/api/attachments")
async def add_attachment(request: Request, name: str = "picture"):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="The picture is larger than 25 MB.")
    try:
        path = save_picture(bytes(data), name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"path": str(path), "name": path.name}
