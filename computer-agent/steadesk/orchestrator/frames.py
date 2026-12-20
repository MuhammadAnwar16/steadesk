"""Saves what the agent saw at each step, so a task can be replayed later.

Frames are small JPEGs in ``.sessions/frames/<session_id>/``. A step gets a
frame when its tool returned an image (a screenshot the model looked at), or
when it acted on the screen (desktop / app / browser), in which case the
screen is captured right after the action.
"""

from __future__ import annotations

import logging

import base64
import io
import re
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

VISUAL_TOOLS = frozenset({"desktop", "app", "browser"})
FRAME_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}\.jpg$")
MAX_WIDTH = 1280
JPEG_QUALITY = 70


def to_image(raw) -> Image.Image | None:
    """Accept a PIL image, raw bytes or base64 text (what tools return)."""
    if raw is None:
        return None
    if isinstance(raw, Image.Image):
        return raw
    try:
        if isinstance(raw, str):
            raw = base64.b64decode(raw.split(",", 1)[-1])
        if isinstance(raw, (bytes, bytearray)):
            return Image.open(io.BytesIO(raw))
    except Exception:
        return None
    return None


def encode_jpeg(img: Image.Image, max_width: int = MAX_WIDTH, quality: int = JPEG_QUALITY) -> bytes:
    img = img.convert("RGB")
    if img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


class FrameRecorder:
    """Writes step frames for one task. Failures never break the task."""

    def __init__(self, directory: Path, prefix: str, capture=None):
        self.directory = directory
        self.prefix = prefix          # usually the task id, so frames of one chat don't collide
        self.capture = capture        # () -> PIL image, for steps without an image of their own

    def record(self, step_number: int, tool_name: str, image=None) -> str | None:
        """Save a frame for this step; return its file name, or None."""
        try:
            img = to_image(image)
            if img is None and tool_name in VISUAL_TOOLS and self.capture:
                img = self.capture()
            if img is None:
                return None
            self.directory.mkdir(parents=True, exist_ok=True)
            name = f"{self.prefix}-{step_number:03d}.jpg"
            (self.directory / name).write_bytes(encode_jpeg(img))
            return name
        except Exception as exc:   # screen capture can fail without permission
            logger.warning(f"could not save frame for step {step_number}: {exc}")
            return None
