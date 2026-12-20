"""Core pieces without a model or a GUI: context trimming, tool schemas,
the registry's argument handling, and session storage."""

from __future__ import annotations

import asyncio
import json

import pytest
from PIL import Image

from steadesk.messages import HumanMessage, SystemMessage, ToolCallMessage, ToolResultMessage
from steadesk.orchestrator.context import ContextManager
from steadesk.orchestrator.context.constants import BLOCK_LIMIT, SCREENSHOT_LIMIT
from steadesk.orchestrator.registry.core import Registry
from steadesk.orchestrator.tools.service import app, browser, desktop, done, excel, memory, shell, web_fetch, web_search
from steadesk.sessions.store import SessionStore

ALL_TOOLS = [desktop, app, shell, browser, web_search, web_fetch, excel, memory, done]


# ── Context trimming ──────────────────────────────────────────────────────

def _turn(ctx: ContextManager, n: int, tool: str = "shell", image: bool = False) -> None:
    ctx.append(ToolCallMessage(tool_call_id=f"c{n}", tool_name=tool, tool_input={}))
    ctx.append(ToolResultMessage(content=f"result {n}", tool_call_id=f"c{n}", tool_name=tool,
                                 image=Image.new("RGB", (4, 4)) if image else None))
    ctx.end_turn()


def test_old_turns_are_dropped_but_the_query_stays():
    ctx = ContextManager()
    ctx.append(SystemMessage(content="sys"))
    ctx.append(HumanMessage(content="task"))
    for n in range(BLOCK_LIMIT + 4):
        _turn(ctx, n)
    msgs = ctx.messages
    assert [m.content for m in msgs[:2]] == ["sys", "task"]
    kept = [m.content for m in msgs if isinstance(m, ToolResultMessage)]
    assert kept == [f"result {n}" for n in range(4, BLOCK_LIMIT + 4)]


def test_screenshots_expire_with_their_tool_call():
    ctx = ContextManager()
    ctx.append(HumanMessage(content="task"))
    _turn(ctx, 0, tool="desktop", image=True)
    for n in range(1, SCREENSHOT_LIMIT + 1):
        _turn(ctx, n)
    ids = {m.tool_call_id for m in ctx.messages if isinstance(m, (ToolCallMessage, ToolResultMessage))}
    assert "c0" not in ids, "the expired screenshot and its call must both go (an orphaned call breaks the API)"
    assert f"c{SCREENSHOT_LIMIT}" in ids


def test_recent_screenshot_is_kept():
    ctx = ContextManager()
    ctx.append(HumanMessage(content="task"))
    _turn(ctx, 0)
    _turn(ctx, 1, tool="desktop", image=True)
    assert any(isinstance(m, ToolResultMessage) and m.image is not None for m in ctx.messages)


# ── Tool schemas ──────────────────────────────────────────────────────────

def test_every_tool_has_a_valid_schema():
    schemas = Registry(ALL_TOOLS).get_tools_schema()
    names = [s["name"] for s in schemas]
    assert len(names) == len(set(names)) == len(ALL_TOOLS)
    for s in schemas:
        assert s["description"].strip(), s["name"]
        params = s["parameters"]
        assert params["type"] == "object" and isinstance(params.get("properties"), dict), s["name"]
        json.dumps(params)   # serialisable for the API
        # The controllers are injected by the registry, never asked of the model.
        assert "desktop" not in params["properties"] and "browser" not in params["properties"], s["name"]


def test_providers_accept_the_schemas():
    from steadesk.llms.anthropic import ChatAnthropic
    from steadesk.llms.openai import ChatOpenAI

    schemas = Registry(ALL_TOOLS).get_tools_schema()
    anthropic_tools = ChatAnthropic._format_tools(ChatAnthropic.__new__(ChatAnthropic), schemas)
    assert {t["name"] for t in anthropic_tools} == {s["name"] for s in schemas}
    assert all("input_schema" in t for t in anthropic_tools)
    openai_tools = ChatOpenAI._format_tools(schemas)
    assert all(t["type"] == "function" and t["parameters"]["type"] == "object" for t in openai_tools)


def test_shell_description_matches_this_os():
    import sys
    schema = next(s for s in Registry([shell]).get_tools_schema() if s["name"] == "shell")
    text = schema["description"].lower()
    assert ("powershell" in text) if sys.platform == "win32" else ("zsh" in text)


# ── Registry ──────────────────────────────────────────────────────────────

def test_registry_unknown_tool_and_bad_args():
    reg = Registry(ALL_TOOLS)
    r = asyncio.run(reg.execute("nope"))
    assert not r.is_success and "not found" in r.error
    r = asyncio.run(reg.execute("done"))          # missing required "answer"
    assert not r.is_success


def test_registry_injects_controllers_and_drops_unset_optionals():
    from steadesk.tool import Tool
    from steadesk.orchestrator.tools.base import SharedBaseModel
    from pydantic import Field

    class Args(SharedBaseModel):
        text: str = Field(...)
        repeat: int | None = Field(default=None)

    seen = {}

    @Tool("echo", args_schema=Args, description="echo")
    def echo(text: str, repeat: int = 2, desktop=None, browser=None, **kw):
        seen.update(desktop=desktop, browser=browser, extra=kw)
        return text * repeat

    reg = Registry([echo])
    r = asyncio.run(reg.execute("echo", desktop="REAL", browser=None, text="ab"))
    assert r.is_success and r.content == "abab"    # None optional did not override the default
    assert seen["desktop"] == "REAL"


# ── Session storage ───────────────────────────────────────────────────────

def test_session_crud_and_listing_order(tmp_path):
    store = SessionStore(tmp_path)
    store.create("a", "first question")
    store.create("b", "second question")
    store.update("a", status="done")               # touched last → listed first
    assert [s["id"] for s in store.list_sessions()] == ["a", "b"]
    assert store.get("a")["status"] == "done" and store.get("missing") is None
    store.delete("a")
    assert [s["id"] for s in store.list_sessions()] == ["b"]


def test_transcript_round_trip_skips_corrupt_lines(tmp_path):
    store = SessionStore(tmp_path)
    store.create("s", "q")
    store.append("s", {"type": "user", "content": "hi"})
    with open(store._transcript("s"), "a", encoding="utf-8") as f:
        f.write("{not json\n\n")
    store.append("s", {"type": "result", "content": "done"})
    assert [e["type"] for e in store.load_transcript("s")] == ["user", "result"]
    assert store.load_transcript("never-created") == []


def test_session_ids_cannot_escape(tmp_path):
    from steadesk.safety.paths import PathEscapeError
    store = SessionStore(tmp_path)
    for bad in ("../x", "a/b", "", "x" * 65):
        with pytest.raises(PathEscapeError):
            store.append(bad, {"type": "user"})
