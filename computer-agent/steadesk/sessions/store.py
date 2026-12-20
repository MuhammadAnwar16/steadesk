"""Session persistence using JSONL transcripts + JSON index.

Storage layout (following OpenClaw's pattern):
    .sessions/
    ├── sessions.json                # {session_id: SessionMeta}
    └── transcripts/
        └── {session_id}.jsonl       # One JSON object per line

Transcript line types:
    {"type": "user",   "content": "...", "timestamp": "..."}
    {"type": "step",   "stepNumber": 1, "thought": "...", "action": {...}, "observation": "...", "isError": false, "timestamp": "..."}
    {"type": "message", "content": "...", "timestamp": "..."}          written while the task ran
    {"type": "approval", "approval": {..., "decision": "approve"}, "timestamp": "..."}
    {"type": "result", "content": "...", "usage": {...}, "timestamp": "..."}
    {"type": "error",  "content": "...", "usage": {...}, "timestamp": "..."}

Step entries may carry "frame": the file name of that step's screen in
``frames/{session_id}/`` (see steadesk.orchestrator.frames).
"""

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from steadesk.auth.llm_config import DATA_ROOT
from steadesk.safety.files import steadesk_home
from steadesk.safety.paths import PathEscapeError, safe_id
from steadesk.orchestrator.changes import ChangeLog
from steadesk.orchestrator.frames import FRAME_NAME


# Repo-relative so the store does not move with the process working directory.
SESSIONS_DIR = DATA_ROOT / ".sessions"


class SessionStore:
    def __init__(self, base_dir: Path = SESSIONS_DIR):
        self.base_dir = base_dir
        self.transcripts_dir = base_dir / "transcripts"
        self.index_path = base_dir / "sessions.json"
        self.frames_root = base_dir / "frames"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.transcripts_dir.mkdir(parents=True, exist_ok=True)

    # ── Index I/O ────────────────────────────────────────────

    def _load_index(self) -> dict[str, dict]:
        if self.index_path.exists():
            return json.loads(self.index_path.read_text(encoding="utf-8"))
        return {}

    def _save_index(self, index: dict[str, dict]):
        self.index_path.write_text(json.dumps(index, indent=2), encoding="utf-8")

    # ── Session CRUD ─────────────────────────────────────────

    def create(self, session_id: str, query: str, model: str | None = None) -> dict:
        now = datetime.now().isoformat()
        meta = {
            "id": session_id,
            "title": query[:60].strip(),
            "created_at": now,
            "updated_at": now,
            "status": "running",
            "model": model,
            "preview": query[:100],
        }
        index = self._load_index()
        index[session_id] = meta
        self._save_index(index)
        return meta

    def update(self, session_id: str, **kwargs):
        index = self._load_index()
        if session_id in index:
            index[session_id].update(kwargs)
            index[session_id]["updated_at"] = datetime.now().isoformat()
            self._save_index(index)

    def get(self, session_id: str) -> dict | None:
        return self._load_index().get(session_id)

    def list_sessions(self) -> list[dict]:
        index = self._load_index()
        return sorted(index.values(), key=lambda s: s.get("updated_at", ""), reverse=True)

    def delete(self, session_id: str):
        index = self._load_index()
        index.pop(session_id, None)
        self._save_index(index)
        uploads = (steadesk_home() / "uploads").resolve()
        for entry in self.load_transcript(session_id):
            for path in map(Path, entry.get("attachments") or []):
                if path.parent.resolve() == uploads:  # pasted into the chat; other files are the user's own
                    path.unlink(missing_ok=True)
        self._transcript(session_id).unlink(missing_ok=True)
        shutil.rmtree(self.frames_dir(session_id), ignore_errors=True)
        self.changes(session_id).delete()

    def add_usage(self, session_id: str, usage: dict | None):
        """Add one task's tokens and dollars to the session's running totals."""
        if not usage:
            return
        index = self._load_index()
        meta = index.get(session_id)
        if meta is None:
            return
        totals = meta.get("usage") or {"total_tokens": 0, "cost_usd": 0.0, "tasks": 0, "cost_partial": False}
        totals["total_tokens"] += usage.get("total_tokens") or 0
        if usage.get("cost_usd") is None:
            totals["cost_partial"] = True   # a model with no known price was used
        else:
            totals["cost_usd"] = round(totals["cost_usd"] + usage["cost_usd"], 6)
        totals["tasks"] += 1
        meta["usage"] = totals
        self._save_index(index)

    def changes(self, session_id: str) -> ChangeLog:
        return ChangeLog(self.base_dir, session_id)

    # ── Step frames (replay) ─────────────────────────────────

    def frames_dir(self, session_id: str) -> Path:
        return self.frames_root / safe_id(session_id)

    def frame_path(self, session_id: str, name: str) -> Path:
        if not FRAME_NAME.match(name):
            raise PathEscapeError(f"Invalid frame name: {name!r}")
        return self.frames_dir(session_id) / name

    def delete_old_frames(self, days: int) -> int:
        """Delete replay pictures older than `days`; the chats stay. 0 keeps everything."""
        if days <= 0 or not self.frames_root.exists():
            return 0
        before, deleted = time.time() - days * 86400, 0
        for picture in self.frames_root.glob("*/*"):
            try:
                if FRAME_NAME.match(picture.name) and picture.stat().st_mtime < before:
                    picture.unlink()
                    deleted += 1
            except OSError:
                continue  # in use or already gone; the next run gets it
        return deleted

    # ── Transcript I/O ───────────────────────────────────────

    def _transcript(self, session_id: str) -> Path:
        # Session ids arrive from API clients and become file names.
        return self.transcripts_dir / f"{safe_id(session_id)}.jsonl"

    def append(self, session_id: str, entry: dict):
        """Append a single JSON line to the session transcript."""
        transcript = self._transcript(session_id)
        with open(transcript, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def load_transcript(self, session_id: str) -> list[dict]:
        """Read all entries from a session transcript."""
        transcript = self._transcript(session_id)
        if not transcript.exists():
            return []
        entries = []
        for line in transcript.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return entries


    # ── Looking across chats ─────────────────────────────────

    def search(self, text: str, limit: int = 50) -> list[dict]:
        """Chats whose questions, messages or answers contain the text: [{id, snippet}], newest first."""
        needle, found = text.casefold(), []
        for meta in self.list_sessions():
            for entry in self.load_transcript(meta["id"]):
                content = entry.get("content")
                if entry.get("type") not in ("user", "message", "result") or not isinstance(content, str):
                    continue
                at = content.casefold().find(needle)
                if at >= 0:
                    start = max(0, at - 30)
                    snippet = " ".join(content[start:at + len(text) + 70].split())
                    found.append({"id": meta["id"], "snippet": ("…" if start else "") + snippet})
                    break
            if len(found) >= limit:
                break
        return found

    def activity(self, limit: int = 500) -> list[dict]:
        """What Steadesk did in all chats, newest first: steps and the user's answers to requests."""
        rows = []
        for meta in self.list_sessions():
            for entry in self.load_transcript(meta["id"]):
                kind = entry.get("type")
                if kind not in ("step", "approval") or not (kind == "approval" or entry.get("action")):
                    continue
                row = {"session_id": meta["id"], "chat": meta["title"], "type": kind, "time": entry.get("timestamp") or ""}
                if kind == "step":
                    row.update(action=entry["action"], is_error=bool(entry.get("isError")), tier=entry.get("tier"))
                else:
                    row["approval"] = entry.get("approval")
                rows.append(row)
        rows.sort(key=lambda r: r["time"], reverse=True)
        return rows[:limit]


# Singleton
session_store = SessionStore()
