"""Rules for the mouse, keyboard and browser, and the agent loop around them.

No test moves the real mouse: the desktop is a stand-in that records what it is told.
"""

from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from steadesk import settings as settings_module
from steadesk.llms.views import ChatLLMResponse, ToolCall
from steadesk.platform.base import BaseDesktop
from steadesk.safety import gui, policy
from steadesk.safety.approvals import ApprovalGate
from steadesk.safety.control import TaskControl
from steadesk.safety.gui import Target, classify_browser, classify_desktop, off_limits
from steadesk.settings import Settings

OWN = 4242


class FakeDesktop(SimpleNamespace):
    """`at` answers what is under a click, `focus` what would receive typing."""

    def target_at(self, loc):
        return self.at

    target_under_cursor = lambda self: self.at  # noqa: E731
    focused_target = lambda self: self.focus  # noqa: E731
    map_shortcut = lambda self, keys: [k.strip().lower() for k in keys]  # noqa: E731


def judge(args, at=None, focus=None, **settings):
    return classify_desktop(args, FakeDesktop(at=at, focus=focus), Settings(**settings))


def click(label="", role="button", app="Mail", target=None):
    return judge({"action": "click", "loc": (1, 1), "target": target}, at=Target(app=app, pid=1, role=role, label=label))


@pytest.mark.parametrize("label,reason", [
    ("Send", "Sends"), ("Delete", "Deletes"), ("Move to Trash", "Deletes"), ("Empty Trash", "Deletes"),
    ("Don’t Save", "Deletes"), ("Buy Now", "money"), ("Place your order", "money"), ("Yes, delete it", "Deletes"),
    ("Confirm and pay", "money"), ("Install", "access"), ("Post", "Sends"), ("Uninstall…", "Deletes"), ("Allow", "access"),
])
def test_risky_buttons_ask(label, reason):
    verdict = click(label)
    assert verdict.tier == "write" and verdict.sensitive and reason in verdict.reason
    assert label[:5] in verdict.summary and "Mail" in verdict.summary


@pytest.mark.parametrize("label", [
    "", "Open", "Cancel", "Don’t Send", "Order by date", "Post code", "Posted today", "Sender", "Payment history",
    "Deleted items", "Allowance", "Next", "Downloads", "Formatting", "Save", "Submit-a-thon notes", "Remove filter",
])
def test_ordinary_buttons_do_not_ask(label):
    assert click(label).tier == "read", label


def test_what_the_model_says_it_clicks_counts():
    assert click("", role="", target="the Send button").tier == "write"
    assert click("Delete everything we wrote", role="text").tier == "read"   # words in a document
    assert click("Delete", role="text", target="Delete button").tier == "write"
    assert judge({"action": "click", "loc": (1, 1), "target": "Pay now"}).tier == "write"  # the OS couldn't tell


def test_always_allow_is_per_button_and_app():
    assert click("Send").key != click("Delete").key != click("Send", app="Slack").key


@pytest.mark.parametrize("args", [
    {"action": "click", "loc": (1, 1)}, {"action": "click", "loc": (1, 1), "button": "right"},
    {"action": "scroll", "loc": (1, 1)}, {"action": "drag", "loc": (1, 1)}, {"action": "type", "text": "x"},
    {"action": "shortcut", "text": "command+enter"}, {"action": "hold_key", "text": "shift"},
    {"action": "multi_edit", "elements": [[1, 1, "x"]]}, {"action": "multi_select", "elements": [[1, 1]]},
])
def test_steadesk_and_blocked_apps_are_never_touched(args, monkeypatch):
    """The agent must not be able to press its own Approve button."""
    monkeypatch.setenv("STEADESK_APP_PID", str(OWN))
    own = Target(app="Steadesk", pid=OWN, role="button", label="Approve")
    assert judge(args, at=own, focus=own).tier == "blocked"
    vault = Target(app="1Password", pid=9)
    assert judge(args, at=vault, focus=vault).tier == "blocked"
    assert judge(args, at=vault, focus=vault, blocked_apps=[]).tier != "blocked"


def test_typing():
    def typed(focus, text="hello", **kw):
        return judge({"action": "type", "text": text, **kw}, focus=focus)

    assert typed(Target(app="Notes", role="text")).tier == "read"
    assert typed(Target(app="Notes"), "line one\nline two").tier == "read"
    secret = typed(Target(app="Safari", secure=True), "hunter2")
    assert secret.sensitive and "hunter2" not in secret.summary + secret.reason
    assert typed(Target(app="Safari", role="text", label="Card number"), "4111").sensitive
    terminal = typed(Target(app="Terminal"), "ls")
    assert terminal.tier == "write" and terminal.sensitive and not terminal.key
    assert typed(Target(app="Code", label="Terminal 1, zsh"), "ls").tier == "write"
    assert typed(Target(app="Terminal"), "rm -rf ~").tier == "blocked"
    assert typed(Target(app="Slack"), "hi").tier == "read"
    assert "hi" in typed(Target(app="Slack"), "hi", press_enter="true").summary
    assert typed(Target(app="Finder", default_button="Delete"), "x", press_enter="true").tier == "write"


@pytest.mark.parametrize("keys,focus,asks", [
    ("ctrl+enter", Target(app="Chrome"), True), ("command+shift+d", Target(app="Mail"), True),
    ("command+delete", Target(app="Finder"), True), ("enter", Target(app="Messages"), True),
    ("enter", Target(app="Terminal"), True), ("command+v", Target(app="Terminal"), True),
    ("win+r", Target(app="explorer"), True), ("space", Target(app="Mail", role="button", label="Send"), True),
    ("enter", Target(app="Finder", default_button="Empty Trash"), True),
    ("command+c", Target(app="Terminal"), False), ("command+v", Target(app="Notes"), False),
    ("enter", Target(app="Notes"), False), ("command+s", Target(app="Notes"), False), ("delete", Target(app="Notes"), False),
])
def test_shortcuts(keys, focus, asks):
    assert (judge({"action": "shortcut", "text": keys}, focus=focus).tier == "write") is asks


def test_dragging_in_finder_asks():
    assert judge({"action": "drag", "loc": (1, 1)}, at=Target(app="Finder", label="old")).tier == "write"
    assert judge({"action": "drag", "loc": (1, 1)}, at=Target(app="Maps")).tier == "read"


# ── Browser ──────────────────────────────────────────────────────────────

class FakeBrowser:
    def __init__(self, info=None, url="https://shop.example.com/cart"):
        self.info, self.url = info or {}, url

    def current_url(self):
        return self.url

    async def describe(self, ref, element=None):
        return self.info


def browse(args, info=None, url="https://shop.example.com/cart", **settings):
    return asyncio.run(classify_browser(args, FakeBrowser(info, url), Settings(**settings)))


def test_browser_actions():
    assert browse({"action": "click", "ref": "e1"}, {"label": "Place order"}).sensitive
    assert browse({"action": "click", "ref": "e1"}, {"label": "Details"}).tier == "read"
    assert browse({"action": "type", "ref": "e1", "text": "x"}, {"type": "password"}).sensitive
    assert browse({"action": "type", "ref": "e1", "text": "x", "submit": True}, {"submit": "Post"}).sensitive
    assert browse({"action": "type", "ref": "e1", "text": "x", "submit": True}, {"submit": "Search"}).tier == "read"
    assert browse({"action": "press_key", "key": "Enter"}, {"clickable": True, "label": "Buy now"}).sensitive
    assert browse({"action": "fill", "fields": [{"ref": "e1", "value": "1"}]}, {"label": "CVV"}).sensitive
    assert browse({"action": "upload", "paths": ["a.pdf"]}).sensitive
    assert browse({"action": "evaluate", "js": "document.title"}).tier == "write"
    assert browse({"action": "dialog", "accept": True}).tier == "write"
    assert browse({"action": "snapshot"}).tier == "read"
    assert browse({"action": "navigate", "url": "file:///etc/passwd"}).tier == "write"
    assert browse({"action": "navigate", "url": "example.com"}).tier == "read"


def test_blocked_sites():
    block = {"blocked_sites": ["https://www.MyBank.com/login"]}
    assert Settings(**block).blocked_sites == ["mybank.com"]
    assert browse({"action": "navigate", "url": "https://online.mybank.com"}, **block).tier == "blocked"
    assert browse({"action": "navigate", "url": "https://notmybank.com"}, **block).tier == "read"
    # Got there through a link: it may leave, but not read or click
    there = {"url": "https://mybank.com/x", **block}
    assert browse({"action": "snapshot"}, **there).tier == "blocked"
    assert browse({"action": "go_back"}, **there).tier == "read"
    assert off_limits("web_fetch", {"url": "https://mybank.com"}, Settings(**block)).tier == "blocked"


# ── Folders, apps, shell ─────────────────────────────────────────────────

@pytest.mark.parametrize("command,blocked", [
    ("cat ~/Documents/Private/a.txt", True), ("cat Documents/Private/a.txt", True), ("ls $HOME/Documents/Private", True),
    ('ls "$HOME/Documents/Private"', True), ("ls ~/documents/private", True), ("cat ~/Documents/Privateer.txt", False),
    ("ls ~/Documents", False), ("open -a 1Password", True), ("cat bitwarden-notes.txt", False),
])
def test_blocked_folders_and_apps_in_commands(command, blocked):
    verdict = off_limits("shell", {"command": command}, Settings(blocked_folders=["~/Documents/Private"]))
    assert (verdict is not None) is blocked


def test_blocked_apps_by_name():
    s = Settings()
    assert off_limits("app", {"mode": "launch", "name": "1pasword"}, s).tier == "blocked"
    assert off_limits("app", {"mode": "switch", "name": "KeePassXC.exe"}, s).tier == "blocked"
    assert off_limits("app", {"mode": "launch", "name": "Notes"}, s) is None
    assert gui.app_is_blocked("", s) is None


def test_always_allow_does_not_cover_a_command_added_behind():
    """`cp a b` allowed for the chat must not let `cp a b && rm c` through."""
    cp = policy.classify_shell("cp a b", posix=True)
    both = policy.classify_shell("cp a b && rm c", posix=True)
    assert cp.key != both.key and both.sensitive and both.reason == "Deletes files or folders"
    assert not cp.sensitive
    assert policy.classify_shell("find . -name x -delete", posix=True).sensitive


@pytest.mark.parametrize("command,asks", [("ps eww", True), ("ps auxe", True), ("ps -E", True), ("ps aux", False), ("ps -ax | grep node", False)])
def test_reading_other_programs_environment_asks(command, asks):
    assert (policy.classify_shell(command, posix=True).tier == "write") is asks


# ── Settings ─────────────────────────────────────────────────────────────

def test_settings_api(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from steadesk.api.routers import settings as router

    monkeypatch.setenv("STEADESK_HOME", str(tmp_path))
    app = FastAPI()
    app.include_router(router.router)
    client = TestClient(app)
    assert "1Password" in client.get("/api/settings").json()["blocked_apps"]
    saved = client.patch("/api/settings", json={"blocked_apps": [" Photos ", "photos", ""], "pause_on_mouse": False}).json()
    assert saved["blocked_apps"] == ["Photos"] and saved["pause_on_mouse"] is False
    assert settings_module.load_settings().blocked_apps == ["Photos"]
    for bad in ({"nope": 1}, {"replay_days": -1}, {"blocked_folders": ["/"]}):
        assert client.patch("/api/settings", json=bad).status_code == 400
    (tmp_path / "settings.json").write_text("not json")
    assert "1Password" in client.get("/api/settings").json()["blocked_apps"]  # unreadable: the safe defaults


def test_blocked_apps_are_covered_in_screenshots():
    desktop = SimpleNamespace(settings=Settings(), get_screen_size=lambda: SimpleNamespace(width=100, height=100))
    shot = Image.new("RGB", (200, 200), "white")  # Retina: twice the points
    windows = [(1, "Notes", (0, 0, 30, 30)), (2, "1Password", (0, 0, 60, 60)), (3, "Safari", (0, 0, 100, 100))]
    out = BaseDesktop.cover_blocked(desktop, shot, windows)
    assert out.getpixel((20, 20)) == (255, 255, 255)    # Notes, in front of it
    assert out.getpixel((100, 100)) == (90, 96, 94)     # covered
    assert out.getpixel((150, 150)) == (255, 255, 255)  # behind and beside it


# ── The agent loop ───────────────────────────────────────────────────────

needs_desktop_os = pytest.mark.skipif(sys.platform not in ("darwin", "win32"), reason="Agent needs macOS or Windows")


class ScriptedLLM:
    model_name, provider = "scripted", "test"

    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []

    def invoke(self, messages, tools=None):
        self.seen.append(messages[-1].content)
        calls = self.turns.pop(0)
        return ChatLLMResponse(content="", tool_calls=[
            ToolCall(id=f"c{len(self.turns)}{i}", name=n, arguments=a) for i, (n, a) in enumerate(calls)])


DONE = [("done", {"answer": "ok"})]
SHOT = ("desktop", {"action": "screenshot"})


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Run the real Agent with every input function of the desktop replaced."""
    monkeypatch.setenv("STEADESK_HOME", str(tmp_path / "home"))
    from steadesk.orchestrator.core import Agent

    def go(turns, *, approver=None, at=None, focus=None, control=None, on_click=None):
        agent = Agent(llm=ScriptedLLM(*turns), approval_gate=ApprovalGate(approver))
        d = agent.desktop
        log = []
        state = SimpleNamespace(at=at, focus=focus, cursor=(5, 5), log=log, agent=agent)

        def clicked(loc, *a, **k):
            log.append(("click", tuple(loc)))
            state.cursor = tuple(loc)
            if on_click:
                on_click(state)

        for name, fn in {
            "click": clicked, "type": lambda text, **k: log.append(("type", text)),
            "shortcut": lambda s: log.append(("keys", s)), "scale_image": lambda: Image.new("RGB", (10, 10)),
            "target_at": lambda loc: state.at, "focused_target": lambda: state.focus, "cursor": lambda: state.cursor,
            "activate_pid": lambda pid: log.append(("front", pid)), "move": None, "drag": None, "scroll": None,
        }.items():
            monkeypatch.setattr(d, name, fn)
        state.result = asyncio.run(agent.invoke("go", control=control))
        state.seen = agent.llm.seen
        return state

    return go


@needs_desktop_os
def test_declined_click_skips_the_typing_that_relied_on_it(run):
    async def deny(request):
        return "deny"

    s = run([[SHOT, ("desktop", {"action": "click", "loc": (3, 3), "target": "Send"}), ("desktop", {"action": "type", "text": "x"})], DONE],
            approver=deny, focus=Target(app="Mail", pid=7))
    assert s.log == [("front", 7)]
    assert "[SKIPPED]" in s.seen[-1]


@needs_desktop_os
def test_approved_click_returns_to_the_app_first(run):
    async def approve(request):
        return "approve"

    s = run([[SHOT, ("desktop", {"action": "click", "loc": (3, 3), "target": "Send"})], DONE],
            approver=approve, focus=Target(app="Mail", pid=7))
    assert s.log == [("front", 7), ("click", (3, 3))]


@needs_desktop_os
def test_approval_does_not_carry_over_to_a_different_button(run):
    """Something else moved under the pointer while the request was open."""
    holder = {}

    async def approve(request):
        holder["desktop"].target_at = lambda loc: Target(app="Mail", pid=7, role="button", label="Delete")
        return "approve"

    import steadesk.orchestrator.core as core
    real = core.gui.classify_desktop

    def spy(args, desktop, settings):
        holder["desktop"] = desktop
        return real(args, desktop, settings)

    core.gui.classify_desktop = spy
    try:
        s = run([[SHOT, ("desktop", {"action": "click", "loc": (3, 3)})], DONE], approver=approve,
                at=Target(app="Mail", pid=7, role="button", label="Send"), focus=Target(app="Mail", pid=7))
    finally:
        core.gui.classify_desktop = real
    assert not any(e[0] == "click" for e in s.log) and "changed while waiting" in s.seen[-1]


@needs_desktop_os
def test_moving_the_mouse_pauses_until_resumed(run):
    changes = []
    control = TaskControl()

    def on_change(paused, reason):
        changes.append((paused, reason))
        if paused:
            asyncio.get_running_loop().call_later(0.2, control.resume)

    control.on_change = on_change

    def user_grabs_mouse(state):
        # First click only: the user moves the pointer afterwards
        if len([e for e in state.log if e[0] == "click"]) == 1:
            state.agent.desktop.cursor = iter_cursor(state)

    def iter_cursor(state):
        spots = iter([(3, 3), (90, 90)])  # where the click left it, then where the user put it
        return lambda: next(spots, state.cursor)

    s = run([[SHOT, ("desktop", {"action": "click", "loc": (3, 3)}), ("desktop", {"action": "type", "text": "lost"})],
             [SHOT, ("desktop", {"action": "type", "text": "kept"})], DONE],
            focus=Target(app="Notes", pid=7), control=control, on_click=user_grabs_mouse)
    assert changes == [(True, "You moved the mouse"), (False, None)]
    assert s.log == [("click", (3, 3)), ("type", "kept")]
    assert s.result.is_done


@needs_desktop_os
def test_stop_does_not_wait_for_the_model(run):
    import threading
    import time

    control = TaskControl()
    release = threading.Event()

    class SlowLLM(ScriptedLLM):
        def invoke(self, messages, tools=None):
            control.stop_event.set()
            release.wait(5)
            return super().invoke(messages, tools)

    import steadesk.orchestrator.core as core
    agent = core.Agent(llm=SlowLLM(DONE))

    async def go():
        started = time.time()
        result = await agent.invoke("go", control=control)
        release.set()
        return result, time.time() - started

    result, took = asyncio.run(go())
    assert result.error == "stopped" and took < 2
