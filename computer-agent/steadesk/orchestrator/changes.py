"""File changes that can be undone.

The `files` tool writes one line here per change, so the app can list what a task
did to your files and put it back. Nothing is overwritten or removed for good:
deleting means the system Trash, and an edited file is copied aside first.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from steadesk.safety.files import ensure_private_dir
from steadesk.safety.paths import safe_id

_LOCK = threading.Lock()  # an undo rewrites the file a running task appends to


class ChangeError(Exception):
    """A change or undo that can't be made, with a message for the user and the model."""


def trash(path: Path) -> Path | None:
    """Move to the system Trash. Returns where it went, or None if the system doesn't say."""
    if sys.platform == "darwin":
        from Foundation import NSURL, NSFileManager

        ok, where, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            NSURL.fileURLWithPath_(str(path)), None, None)
        if not ok:
            raise ChangeError(f"Couldn't move {path.name} to the Trash: {error.localizedDescription() if error else 'unknown error'}")
        return Path(str(where.path()))
    if sys.platform == "win32":
        from win32com.shell import shell, shellcon

        code, aborted = shell.SHFileOperation((
            0, shellcon.FO_DELETE, str(path), None,
            shellcon.FOF_ALLOWUNDO | shellcon.FOF_NOCONFIRMATION | shellcon.FOF_SILENT | shellcon.FOF_NOERRORUI, None, None))
        if code or aborted or path.exists():
            raise ChangeError(f"Couldn't move {path.name} to the Recycle Bin.")
        return None
    raise ChangeError("Moving to the Trash isn't supported on this system.")


class ChangeLog:
    """Changes of one chat, one JSON object per line."""

    def __init__(self, base: Path, session_id: str, task_id: str = ""):
        folder = base / "changes"
        self.file = folder / f"{safe_id(session_id)}.jsonl"
        self.backups = folder / safe_id(session_id)
        self.task_id = task_id

    def _read(self) -> list[dict]:
        if not self.file.exists():
            return []
        return [json.loads(line) for line in self.file.read_text("utf-8").splitlines() if line.strip()]

    def list(self) -> list[dict]:
        return [{**c, "can_undo": not c.get("undone") and bool(c["action"] != "trash" or c.get("to"))} for c in self._read()]

    def _add(self, action: str, source: Path | None, to: Path | None, backup: Path | None = None) -> None:
        ensure_private_dir(self.file.parent)
        entry = {"id": uuid4().hex, "task_id": self.task_id, "time": datetime.now().isoformat(), "action": action,
                 "from": str(source) if source else None, "to": str(to) if to else None,
                 "backup": str(backup) if backup else None}
        with _LOCK, open(self.file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    # ── Making changes ───────────────────────────────────────────────────

    def move(self, source: Path, to: Path) -> Path:
        to = _destination(source, to)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, to)
        self._add("move", source, to)
        return to

    def copy(self, source: Path, to: Path) -> Path:
        to = _destination(source, to)
        to.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if source.is_dir() else shutil.copy2)(source, to)
        self._add("copy", source, to)
        return to

    def make_folder(self, path: Path) -> None:
        if path.exists():
            raise ChangeError(f"{path} already exists.")
        path.mkdir(parents=True)
        self._add("make_folder", None, path)

    def write(self, path: Path, content: str) -> None:
        if path.is_dir():
            raise ChangeError(f"{path} is a folder.")
        backup = None
        if path.exists():
            ensure_private_dir(self.backups)
            backup = self.backups / uuid4().hex
            shutil.copy2(path, backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self._add("write", None, path, backup)

    def trash(self, path: Path) -> None:
        if not os.path.lexists(path):
            raise ChangeError(f"{path} doesn't exist.")
        self._add("trash", path, trash(path))

    # ── Undoing ──────────────────────────────────────────────────────────

    def undo(self, ids: list[str]) -> list[dict]:
        """Undo these changes, the latest first. Returns [{id, error}] for the ones that couldn't be."""
        with _LOCK:
            return self._undo_all(ids)

    def _undo_all(self, ids: list[str]) -> list[dict]:
        entries, failed = self._read(), []
        for entry in reversed(entries):
            if entry["id"] not in ids or entry.get("undone"):
                continue
            try:
                self._undo(entry)
                entry["undone"] = True
            except (ChangeError, OSError) as exc:
                failed.append({"id": entry["id"], "error": str(exc)})
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        os.replace(tmp, self.file)
        return failed

    @staticmethod
    def _undo(entry: dict) -> None:
        source, to, backup = (Path(entry[k]) if entry.get(k) else None for k in ("from", "to", "backup"))
        action = entry["action"]
        if to is None:
            raise ChangeError("Restore it from the Recycle Bin.")
        if not to.exists():
            raise ChangeError(f"{to.name} isn't where Steadesk left it.")
        if action in ("move", "trash"):
            if source.exists():
                raise ChangeError(f"Something else is at {source} now.")
            source.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(to, source)
        elif action == "make_folder":
            try:
                to.rmdir()
            except OSError as exc:
                raise ChangeError(f"{to.name} isn't empty.") from exc
        elif backup:
            if not backup.exists():
                raise ChangeError("The copy of the original is gone.")
            shutil.copy2(backup, to)
        else:
            trash(to)  # a copy or a new file

    def delete(self) -> None:
        self.file.unlink(missing_ok=True)
        shutil.rmtree(self.backups, ignore_errors=True)


def _destination(source: Path, to: Path) -> Path:
    if not source.exists():
        raise ChangeError(f"{source} doesn't exist.")
    if to.is_dir():
        to = to / source.name  # "into this folder"
    if to.exists():
        raise ChangeError(f"{to} already exists. Choose another name; nothing was changed.")
    if source.is_dir() and to.resolve().is_relative_to(source.resolve()):
        raise ChangeError("A folder can't be moved or copied into itself.")
    return to
