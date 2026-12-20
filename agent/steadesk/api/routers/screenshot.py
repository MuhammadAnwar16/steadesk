from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from PIL import ImageGrab

from steadesk.orchestrator.frames import encode_jpeg

router = APIRouter()


@router.get("/api/screenshot")
def screenshot(width: int | None = Query(default=None, ge=160, le=7680), quality: int = Query(default=80, ge=30, le=95)):
    """Live JPEG of the desktop. ``width`` downsizes it (the in-app live view polls with ~960)."""
    try:
        img = ImageGrab.grab()
    except Exception as exc:   # e.g. no Screen Recording permission on macOS
        raise HTTPException(status_code=503, detail=f"Screen capture failed: {exc}") from exc
    data = encode_jpeg(img, max_width=width or img.width, quality=quality)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
