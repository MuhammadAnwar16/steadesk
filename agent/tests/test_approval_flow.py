"""End-to-end approval flow through the real tasks router, with a stand-in agent.

The real Agent needs Windows; this swaps it for a fake that asks the approval gate
once, so the router, WebSocket frames, approval endpoint and stop handling run for real.
"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from steadesk.safety import policy

RISKY = "Remove-Item $HOME\\old-report.txt"


USAGE = {"total_tokens": 1200, "cost_usd": 0.0123, "llm_calls": 1}


class FakeAgent:
    def __init__(self, llm=None, auto_minimize=False, mcp_manager=None, approval_gate=None):
        self.gate = approval_gate
        self.desktop = SimpleNamespace(scale_image=lambda: None)

    async def invoke(self, query, usage_callback=None, step_callback=None, budget_usd=None, **kwargs):
        if usage_callback:
            usage_callback({**USAGE, "budget_usd": budget_usd})
        command = query.removeprefix("run: ") if query.startswith("run: ") else RISKY
        allowed, refusal = await self.gate.check("shell", {"command": command},
                                                 policy.classify("shell", {"command": command}))
        if step_callback:
            step_callback({"stepNumber": 1, "action": {"name": "shell", "params": {"command": RISKY}},
                           "observation": "ok", "isError": False, "frame": "t-001.jpg"})
        content = "deleted" if allowed else refusal
        return SimpleNamespace(is_done=True, content=content, error=None, usage={**USAGE, "budget_usd": budget_usd})


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Stand-ins for the Windows agent and the full app (MCP, keyring) before importing the router.
    monkeypatch.setitem(sys.modules, "steadesk.orchestrator.core", types.SimpleNamespace(Agent=FakeAgent))
    monkeypatch.setitem(sys.modules, "steadesk.api.app", types.SimpleNamespace(mcp_manager=None))
    monkeypatch.delitem(sys.modules, "steadesk.api.routers.tasks", raising=False)
    from steadesk.api.routers import tasks
    from steadesk.sessions.store import SessionStore

    monkeypatch.setattr(tasks, "build_runtime_llm", lambda **_: SimpleNamespace(llm=None))
    sessions = SessionStore(tmp_path / "sessions")
    monkeypatch.setattr(tasks, "session_store", sessions)
    app = FastAPI()
    app.include_router(tasks.router)
    with TestClient(app) as c:
        c.sessions = sessions
        yield c


def _frames_until(ws, kind):
    frames = []
    while True:
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] == kind:
            return frame, frames


def _start(client, **body):
    r = client.post("/api/tasks", json={"query": "clean up", **body})
    assert r.status_code == 200
    return r.json()


def test_approve_runs_the_action(client):
    ids = _start(client)
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        approval = req["approval"]
        assert approval["tool"] == "shell" and approval["summary"] == RISKY
        assert approval["reason"] == "Deletes files or folders" and approval["tier"] == "write"

        r = client.post(f"/api/tasks/{ids['task_id']}/approvals/{approval['id']}", json={"decision": "approve"})
        assert r.status_code == 204
        resolved, _ = _frames_until(ws, "approval_resolved")
        assert resolved["approval"] == {"id": approval["id"], "decision": "approve"}
        done, _ = _frames_until(ws, "done")
        assert done["result"] == "deleted"

    # Answering twice is a conflict, not an error the UI must handle specially.
    again = client.post(f"/api/tasks/{ids['task_id']}/approvals/{approval['id']}", json={"decision": "deny"})
    assert again.status_code == 409


def test_deny_tells_the_model(client):
    ids = _start(client)
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        client.post(f"/api/tasks/{ids['task_id']}/approvals/{req['approval']['id']}", json={"decision": "deny"})
        done, _ = _frames_until(ws, "done")
        assert "[DENIED]" in done["result"]


def test_always_allow_carries_to_follow_up(client):
    first = _start(client)
    with client.websocket_connect(f"/api/ws/{first['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        client.post(f"/api/tasks/{first['task_id']}/approvals/{req['approval']['id']}", json={"decision": "always"})
        _frames_until(ws, "done")

    follow = _start(client, session_id=first["session_id"])
    with client.websocket_connect(f"/api/ws/{follow['task_id']}") as ws:
        done, frames = _frames_until(ws, "done")
        assert done["result"] == "deleted"
        assert not any(f["type"] == "approval_request" for f in frames)


def test_trust_mode_skips_approval(client):
    ids = _start(client, trust_mode=True, query="run: mkdir new")
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        done, frames = _frames_until(ws, "done")
        assert done["result"] == "deleted"
        assert not any(f["type"] == "approval_request" for f in frames)


def test_trust_mode_still_asks_before_deleting(client):
    ids = _start(client, trust_mode=True)
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        assert req["approval"]["can_always"] is True
        client.post(f"/api/tasks/{ids['task_id']}/approvals/{req['approval']['id']}", json={"decision": "deny"})
        _frames_until(ws, "done")


def test_pause_and_resume_reach_the_app(client):
    ids = _start(client)
    url = f"/api/tasks/{ids['task_id']}"
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        assert client.post(f"{url}/pause").status_code == 204
        assert _frames_until(ws, "paused")[0]["paused"] is True
        # A reconnecting app learns that it is paused
        with client.websocket_connect(f"/api/ws/{ids['task_id']}") as again:
            assert _frames_until(again, "paused")[0]["paused"] is True
        assert client.post(f"{url}/resume").status_code == 204
        assert _frames_until(ws, "paused")[0]["paused"] is False
        client.post(f"{url}/approvals/{req['approval']['id']}", json={"decision": "deny"})
        _frames_until(ws, "done")
    assert client.post(f"{url}/pause").status_code == 409
    assert client.post("/api/tasks/nope/pause").status_code == 404


def test_stop_denies_pending_approval(client):
    ids = _start(client)
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        _frames_until(ws, "approval_request")
        assert client.delete(f"/api/tasks/{ids['task_id']}").status_code == 204
        resolved, _ = _frames_until(ws, "approval_resolved")
        assert resolved["approval"]["decision"] == "deny"


def test_bad_session_id_rejected(client):
    from steadesk.safety.paths import PathEscapeError

    # The real app maps this to HTTP 400 (exception handler in steadesk/api/app.py).
    with pytest.raises(PathEscapeError):
        client.post("/api/tasks", json={"query": "x", "session_id": "../../etc/passwd"})


def test_usage_and_frames_reach_the_app_and_the_session(client):
    ids = _start(client, trust_mode=True, budget_usd=0.5, query="run: mkdir new")
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        done, frames = _frames_until(ws, "done")
    # Usage frames sent before the socket attached are folded into the final frame.
    assert done["usage"]["cost_usd"] == 0.0123 and done["usage"]["budget_usd"] == 0.5
    step = next(f for f in frames if f["type"] == "step")["step"]
    assert step["frame"] == "t-001.jpg"

    transcript = client.sessions.load_transcript(ids["session_id"])
    assert next(e for e in transcript if e["type"] == "step")["frame"] == "t-001.jpg"
    assert next(e for e in transcript if e["type"] == "result")["usage"]["total_tokens"] == 1200
    meta = client.sessions.get(ids["session_id"])
    assert meta["usage"] == {"total_tokens": 1200, "cost_usd": 0.0123, "tasks": 1, "cost_partial": False}


def test_budget_must_be_positive(client):
    r = client.post("/api/tasks", json={"query": "x", "budget_usd": 0})
    assert r.status_code == 422


def test_message_to_a_running_task(client):
    ids = _start(client, attachments=["/tmp/x.txt"])
    url = f"/api/tasks/{ids['task_id']}/messages"
    with client.websocket_connect(f"/api/ws/{ids['task_id']}") as ws:
        req, _ = _frames_until(ws, "approval_request")
        assert client.post(url, json={"text": "  "}).status_code == 400
        assert client.post(url, json={"text": "only the old one"}).status_code == 204
        frame, _ = _frames_until(ws, "message")
        assert frame["message"] == "only the old one"
        client.post(f"/api/tasks/{ids['task_id']}/approvals/{req['approval']['id']}", json={"decision": "deny"})
        _frames_until(ws, "done")
    assert client.post(url, json={"text": "late"}).status_code == 409
    kinds = [e["type"] for e in client.sessions.load_transcript(ids["session_id"])]
    assert kinds[:3] == ["user", "message", "approval"]
