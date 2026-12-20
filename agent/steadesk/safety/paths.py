"""Keep tool-supplied paths inside a base directory."""

from __future__ import annotations

import re
from pathlib import Path, PurePath

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PathEscapeError(ValueError):
    """A path pointed outside the directory it is confined to."""


def resolve_inside(base: Path, relative: str | PurePath) -> Path:
    """Return base/relative, refusing absolute paths, drive letters, '..' and symlink escapes."""
    text = str(relative).strip()
    if not text:
        raise PathEscapeError("Path is empty.")
    # Check both flavours so a Windows-style path is rejected on macOS and vice versa.
    candidate = PurePath(text)
    if candidate.is_absolute() or re.match(r"^[A-Za-z]:", text) or text.startswith(("/", "\\")):
        raise PathEscapeError(f"Absolute paths are not allowed: {text}")
    parts = re.split(r"[\\/]+", text)
    if any(part == ".." for part in parts):
        raise PathEscapeError(f"'..' is not allowed in paths: {text}")
    base_resolved = base.resolve()
    resolved = (base_resolved / Path(*parts)).resolve()
    if not resolved.is_relative_to(base_resolved):
        raise PathEscapeError(f"Path escapes {base_resolved.name}/: {text}")
    return resolved


def safe_id(value: str) -> str:
    """Validate an identifier that becomes part of a file name (e.g. a session id)."""
    if not isinstance(value, str) or not _SAFE_ID.match(value):
        raise PathEscapeError(f"Invalid id: {value!r}")
    return value
