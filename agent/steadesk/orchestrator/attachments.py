"""Files the user gives to a task: pasted pictures are saved, dropped files keep their place."""

from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image, UnidentifiedImageError

from steadesk.messages import ImageMessage
from steadesk.safety.files import steadesk_home, write_private

MAX_FILES = 20
MAX_IMAGES = 8
MAX_BYTES = 25 * 1024 * 1024
MAX_EDGE = 1568  # larger pictures are scaled down by the providers anyway
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
Image.MAX_IMAGE_PIXELS = 100_000_000


def save_picture(data: bytes, name: str) -> Path:
    """Store a pasted picture in ~/.steadesk/uploads. ValueError if it isn't one."""
    if len(data) > MAX_BYTES:
        raise ValueError("The picture is larger than 25 MB.")
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
            suffix = "." + (image.format or "png").lower()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("That isn't a picture Steadesk can read.") from exc
    stem = re.sub(r"[^\w-]+", "-", Path(name).stem).strip("-")[:40] or "picture"
    return write_private(steadesk_home() / "uploads" / f"{stem}-{uuid4().hex[:8]}{suffix}", data)


def describe(paths: list[str]) -> tuple[str, list[ImageMessage]]:
    """Text naming the files, and the pictures themselves, for the model."""
    if not paths:
        return "", []
    images = []
    for path in map(Path, paths):
        if len(images) < MAX_IMAGES and path.suffix.lower() in IMAGE_TYPES and path.is_file() and path.stat().st_size <= MAX_BYTES:
            try:
                with Image.open(path) as image:
                    image.thumbnail((MAX_EDGE, MAX_EDGE))
                    images.append(ImageMessage(content=f"Attached picture: {path}", image=image.convert("RGB"), mime_type="image/jpeg"))
            except (OSError, Image.DecompressionBombError):
                continue  # named in the text, so the agent can still look at it
    return "\n\nThe user attached:\n" + "\n".join(f"- {p}" for p in paths), images
