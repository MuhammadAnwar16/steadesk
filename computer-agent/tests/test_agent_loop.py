"""Plan first, messages during a task, attachments, and file changes that can be undone.
The model is scripted and the Trash is a temp folder."""

from __future__ import annotations

import asyncio
import io
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from steadesk.llms.views import ChatLLMResponse, ToolCall
from steadesk.messages import HumanMessage, ImageMessage
from steadesk.orchestrator import changes as changes_module
from steadesk.orchestrator.changes import ChangeLog
from steadesk.safety import gui, policy
from steadesk.safety.approvals import ApprovalGate
from steadesk.safety.control import TaskControl
from steadesk.sessions.history import history_from_transcript
from steadesk.sessions.store import SessionStore
from steadesk.settings import Settings

needs_desktop_os = pytest.mark.skipif(sys.platform not in ("darwin", "win32"), reason="Agent needs macOS or Windows")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A temp home folder whose Trash is a folder in it."""
    home, bin_ = tmp_path / "me", tmp_path / "trash"
    home.mkdir()
    bin_.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    def trash(path):
        return path.rename(bin_ / path.name)

    monkeypatch.setattr(changes_module, "trash", trash)
    return home.resolve()


class Model:
    model_name, provider = "scripted", "test"

    def __init__(self, *turns, before=None):
        self.turns, self.before, self.calls = list(turns), before, []

    def invoke(self, messages, tools=None):
        self.calls.append((list(messages), tools))
        if self.before:
            self.before(len(self.calls))
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            return ChatLLMResponse(content=turn)
        return ChatLLMResponse(content="", tool_calls=[ToolCall(id=f"c{len(self.calls)}", name=turn[0], arguments=turn[1])])


DONE = ("done", {"answer": "ok"})


def go(model, approver=None, log=None, **kwargs):
    from steadesk.orchestrator.core import Agent

    agent = Agent(llm=model, approval_gate=ApprovalGate(approver))
    agent.desktop.change_log = log
    agent.desktop.focused_target = lambda: None
    return asyncio.run(agent.invoke("tidy up", **kwargs))


def texts(messages):
    return [m.content for m in messages if isinstance(m, HumanMessage)]


# ── Plan first ───────────────────────────────────────────────────────────


@needs_desktop_os
def test_the_edited_plan_is_what_the_agent_works_from():
    async def edit(request):
        assert request.tool == "plan" and not request.to_frame()["can_always"]
        request.text = "1. Only look"
        return "approve"

    model = Model("1. Delete everything", DONE)
    result = go(model, edit, plan_first=True)
    assert result.content == "ok"
    assert model.calls[0][1] is None, "no tools while planning"
    contents = [m.content for m in model.calls[1][0]]
    assert "1. Only look" in contents and "1. Delete everything" not in contents


@needs_desktop_os
def test_turning_the_plan_down_does_nothing():
    async def deny(request):
        return "deny"

    model = Model("1. Delete everything")
    result = go(model, deny, plan_first=True)
    assert result.is_done and "haven't done anything" in result.content and len(model.calls) == 1


# ── Messages ─────────────────────────────────────────────────────────────


@needs_desktop_os
def test_a_message_is_read_before_the_next_step_and_never_trimmed():
    control = TaskControl()
    look = ("shell", {"command": "echo hi"})
    model = Model(look, look, look, look, look, look, DONE,
                  before=lambda n: control.messages.append("use the blue one") if n == 1 else None)
    go(model, control=control)
    assert not any("blue" in t for t in texts(model.calls[0][0]))
    for messages, _ in model.calls[1:]:
        assert sum("blue" in t for t in texts(messages)) == 1


@needs_desktop_os
@pytest.mark.parametrize("ending", [DONE, "All finished"])
def test_a_message_at_the_last_moment_is_answered(ending):
    control = TaskControl()
    model = Model(ending, "Did that too", before=lambda n: control.messages.append("and this") if n == 1 else None)
    result = go(model, control=control)
    assert result.content == "Did that too" and control.closed
    assert "and this" in texts(model.calls[1][0])[-1]


def test_messages_are_part_of_the_history():
    pairs = history_from_transcript([
        {"type": "user", "content": "a"}, {"type": "message", "content": "b"}, {"type": "result", "content": "c"}])
    assert pairs == [("a\n\n(Added while you were working:) b", "c")]


# ── Attachments ──────────────────────────────────────────────────────────


def png(size=(3000, 1000)):
    out = io.BytesIO()
    Image.new("RGBA", size, (200, 0, 0, 255)).save(out, "PNG")
    return out.getvalue()


@needs_desktop_os
def test_attached_files_are_named_and_pictures_shown(tmp_path):
    picture, notes, broken = tmp_path / "a.png", tmp_path / "notes.txt", tmp_path / "b.png"
    picture.write_bytes(png())
    notes.write_text("x")
    broken.write_text("not a picture")
    model = Model(DONE)
    go(model, attachments=[str(picture), str(notes), str(broken)])
    messages = model.calls[0][0]
    assert all(str(p) in texts(messages)[0] for p in (picture, notes, broken))
    images = [m for m in messages if isinstance(m, ImageMessage)]
    assert len(images) == 1 and max(images[0].image.size) == 1568


def test_pasted_picture_is_saved_and_goes_with_the_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("STEADESK_HOME", str(tmp_path / "home"))
    from steadesk.api.routers import attachments

    app = FastAPI()
    app.include_router(attachments.router)
    with TestClient(app) as client:
        saved = client.post("/api/attachments?name=../../etc/Screen shot.png", content=png((5, 5)))
        assert client.post("/api/attachments", content=b"MZ not a picture").status_code == 400
    path = tmp_path / "home" / "uploads" / saved.json()["name"]
    assert saved.status_code == 200 and str(path) == saved.json()["path"] and path.exists()

    own = tmp_path / "mine.txt"
    own.write_text("keep")
    store = SessionStore(tmp_path / "sessions")
    store.create("s1", "q")
    store.append("s1", {"type": "user", "content": "q", "attachments": [str(path), str(own)]})
    store.delete("s1")
    assert not path.exists() and own.exists()


# ── File changes ─────────────────────────────────────────────────────────


def test_every_change_can_be_undone(home, tmp_path):
    (home / "a.txt").write_text("old")
    (home / "b.txt").write_text("b")
    (home / "Docs").mkdir()
    log = ChangeLog(tmp_path / "sessions", "s1", "t1")
    log.make_folder(home / "New")
    log.move(home / "a.txt", home / "New")
    log.write(home / "New" / "a.txt", "changed")
    log.copy(home / "b.txt", home / "Docs" / "c.txt")
    log.write(home / "made.txt", "x")
    log.trash(home / "b.txt")
    assert sorted(p.name for p in home.iterdir()) == ["Docs", "New", "made.txt"]

    entries = log.list()
    assert len(entries) == 6 and all(e["can_undo"] for e in entries)
    assert log.undo([e["id"] for e in entries]) == []
    assert (home / "a.txt").read_text() == "old" and (home / "b.txt").read_text() == "b"
    assert sorted(p.name for p in home.iterdir()) == ["Docs", "a.txt", "b.txt"]
    assert not any(e["can_undo"] for e in log.list())


def test_undo_never_overwrites(home, tmp_path):
    (home / "a.txt").write_text("1")
    log = ChangeLog(tmp_path / "sessions", "s1")
    log.move(home / "a.txt", home / "b.txt")
    (home / "a.txt").write_text("2")
    [entry] = log.list()
    assert "Something else" in log.undo([entry["id"]])[0]["error"]
    assert (home / "a.txt").read_text() == "2" and log.list()[0]["can_undo"]


def files(log, **args):
    from types import SimpleNamespace

    from steadesk.orchestrator.tools.files_tool import files as tool

    return asyncio.run(tool.invoke(desktop=SimpleNamespace(change_log=log), **args))


def test_files_tool_refuses_to_overwrite_and_reports_each_item(home, tmp_path):
    (home / "a.txt").write_text("1")
    (home / "b.txt").write_text("2")
    log = ChangeLog(tmp_path / "sessions", "s1")
    result = files(log, action="move", items=[{"path": "a.txt", "to": "b.txt"}, {"path": "~/b.txt", "to": "c.txt"}])
    assert not result.is_success and "already exists" in result.error and "c.txt" in result.error
    assert (home / "a.txt").read_text() == "1" and (home / "c.txt").read_text() == "2"
    assert not files(log, action="trash", items=[{"path": "~"}]).is_success


def test_risk_of_file_changes(home):
    (home / "a.txt").write_text("old")
    write = policy.classify("files", {"action": "write", "items": [{"path": "a.txt"}], "content": "new"})
    assert write.tier == "write" and not write.sensitive
    assert write.changes[0]["before"] == "old" and write.changes[0]["after"] == "new"
    assert write.changes[0]["path"].replace("\\", "/") == "~/a.txt"
    for args in ({"action": "trash", "items": [{"path": "a.txt"}]},
                 {"action": "write", "items": [{"path": ".zshrc"}], "content": "x"},
                 {"action": "copy", "items": [{"path": ".ssh/id_rsa", "to": "Public/k"}]},
                 {"action": "write", "items": [{"path": "x/../.steadesk/settings.json"}], "content": "{}"}):
        assert policy.classify("files", args).sensitive, args
    assert policy.classify("shell", {"command": "echo x >> ~/.zshrc"}).sensitive
    assert policy.classify_shell("rm -rf old > log.txt", posix=True).sensitive, "a redirect doesn't hide the delete"


def test_blocked_folders_hold_for_the_files_tool(home):
    settings = Settings(blocked_folders=["~/Documents/Private"])
    def call(action, path, to=None):
        return gui.off_limits("files", {"action": action, "items": [{"path": path, "to": to}]}, settings)

    (home / "Documents" / "Private").mkdir(parents=True)
    assert call("move", "Documents/x/../private/a", "b").tier == "blocked"
    assert call("copy", "a", "Documents/Private").tier == "blocked"
    assert call("trash", "Documents").tier == "blocked", "takes the blocked folder along"
    assert call("trash", "Documents/Privateer") is None
    if sys.platform != "win32":
        (home / "link").symlink_to(home / "Documents" / "Private")
        assert call("copy", "link/a", "b").tier == "blocked"


@pytest.mark.skipif(sys.platform == "win32", reason="macOS shell commands")
def test_the_card_lists_what_a_delete_will_take(home):
    for name in ("a.log", "b.log", "c.txt"):
        (home / name).write_text("")
    (home / "old").mkdir()
    (home / "old" / "x").write_text("")
    changes = policy.classify("shell", {"command": "rm -r ~/*.log ~/old ~/gone"}).changes
    assert [c["path"] for c in changes] == ["~/a.log", "~/b.log", "~/old", "~/gone"]
    assert changes[2]["note"] == "folder with 1 item" and changes[3]["note"] == "not found"
    assert policy.affected_files("rm $(cat list)") == []
