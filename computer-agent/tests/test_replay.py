"""Step frames for replay: what gets saved, where, and how the API serves it."""

from __future__ import annotations

import base64
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from steadesk.orchestrator.frames import FrameRecorder, encode_jpeg
from steadesk.safety.paths import PathEscapeError
from steadesk.sessions.store import SessionStore


def _img(w=2560, h=1600, color=(30, 90, 200)):
    return Image.new("RGB", (w, h), color)


def test_tool_image_is_saved_downscaled(tmp_path):
    rec = FrameRecorder(tmp_path, prefix="task1")
    name = rec.record(3, "desktop", _img())
    assert name == "task1-003.jpg"
    saved = Image.open(tmp_path / name)
    assert saved.size == (1280, 800) and saved.format == "JPEG"


def test_accepts_bytes_and_base64(tmp_path):
    png = io.BytesIO(); _img(200, 100).save(png, format="PNG")
    rec = FrameRecorder(tmp_path, prefix="t")
    assert rec.record(1, "browser", png.getvalue()) == "t-001.jpg"
    assert rec.record(2, "browser", "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()) == "t-002.jpg"


def test_visual_tools_capture_the_screen_others_do_not(tmp_path):
    shots = []
    rec = FrameRecorder(tmp_path, prefix="t", capture=lambda: shots.append(1) or _img(640, 400))
    assert rec.record(1, "desktop") == "t-001.jpg"     # a click: capture what it led to
    assert rec.record(2, "shell") is None              # text tools get no frame
    assert rec.record(3, "excel") is None
    assert len(shots) == 1


def test_capture_failure_never_breaks_the_task(tmp_path):
    def boom():
        raise OSError("screen recording not allowed")
    assert FrameRecorder(tmp_path, prefix="t", capture=boom).record(1, "app") is None


def test_session_frames_paths_and_cleanup(tmp_path):
    store = SessionStore(tmp_path)
    sid = "abc-123"
    store.create(sid, "q")
    rec = FrameRecorder(store.frames_dir(sid), prefix="task")
    name = rec.record(1, "desktop", _img(100, 100))
    assert store.frame_path(sid, name).is_file()
    for bad in ("../sessions.json", "x.png", "a/b.jpg", ".jpg"):
        with pytest.raises(PathEscapeError):
            store.frame_path(sid, bad)
    with pytest.raises(PathEscapeError):
        store.frames_dir("../../etc")
    store.delete(sid)
    assert not store.frames_dir(sid).exists()


def test_frame_endpoint(tmp_path, monkeypatch):
    from steadesk.api.routers import sessions as sessions_router

    store = SessionStore(tmp_path)
    store.create("s1", "q")
    name = FrameRecorder(store.frames_dir("s1"), prefix="t").record(1, "desktop", _img(64, 64))
    monkeypatch.setattr(sessions_router, "session_store", store)
    api = FastAPI()
    api.include_router(sessions_router.router)

    @api.exception_handler(PathEscapeError)
    async def _bad(_req, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    c = TestClient(api)
    r = c.get(f"/api/sessions/s1/frames/{name}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert c.get("/api/sessions/s1/frames/t-999.jpg").status_code == 404
    assert c.get("/api/sessions/s1/frames/evil.png").status_code == 400


def test_encode_jpeg_keeps_small_images(tmp_path):
    data = encode_jpeg(_img(300, 200), max_width=960)
    assert Image.open(io.BytesIO(data)).size == (300, 200)


def test_session_usage_totals(tmp_path):
    store = SessionStore(tmp_path)
    store.create("s", "q")
    store.add_usage("s", {"total_tokens": 1000, "cost_usd": 0.01})
    store.add_usage("s", {"total_tokens": 500, "cost_usd": None})
    store.add_usage("s", None)
    assert store.get("s")["usage"] == {"total_tokens": 1500, "cost_usd": 0.01, "tasks": 2, "cost_partial": True}


def test_old_replay_pictures_are_deleted_but_chats_stay(tmp_path):
    import os
    import time

    from steadesk.sessions.store import SessionStore

    store = SessionStore(tmp_path)
    store.create("s1", "hello")
    folder = store.frames_dir("s1")
    folder.mkdir(parents=True)
    for name, days in (("t-001.jpg", 40), ("t-002.jpg", 1), ("notes.txt", 40)):
        (folder / name).write_bytes(b"x")
        os.utime(folder / name, (time.time() - days * 86400,) * 2)
    assert store.delete_old_frames(0) == 0
    assert store.delete_old_frames(30) == 1
    assert sorted(p.name for p in folder.iterdir()) == ["notes.txt", "t-002.jpg"]
    assert store.get("s1")
