"""Write secrets with owner-only permissions from the moment the file exists."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def steadesk_home() -> Path:
    """Per-user Steadesk folder (~/.steadesk, or $STEADESK_HOME) for tokens shared with the desktop app."""
    return Path(os.environ.get("STEADESK_HOME") or Path.home() / ".steadesk")


def data_root() -> Path:
    """Where keys, chats, memories and logs are kept.

    From source: the repository. In the installed app: ~/.steadesk, because files
    inside the app are lost on every update (and changing them breaks its signature).
    """
    return steadesk_home() if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]


def ensure_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass  # Windows ignores POSIX modes; the user profile ACL applies instead
    return path


def write_private(path: Path, data: str | bytes, *, private_dir: bool = True) -> Path:
    """Atomically replace `path` with `data`, readable and writable by the owner only.

    With private_dir (default) the parent folder is restricted to the owner too;
    pass False for files that live in a shared folder such as the repo root.
    """
    if private_dir:
        ensure_private_dir(path.parent)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path
