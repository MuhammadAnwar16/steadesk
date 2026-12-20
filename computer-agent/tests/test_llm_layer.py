"""Unit tests for the provider-independent LLM layer (no network, no Windows APIs).

Run:  python -m pytest tests -q
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from steadesk.auth import api_keys
from steadesk.auth import llm_config
from steadesk.llms import factory
from steadesk.llms.anthropic import ChatAnthropic
from steadesk.llms.openai import ChatOpenAI
from steadesk.messages import AIMessage, HumanMessage, SystemMessage, ToolCallMessage, ToolResultMessage
from steadesk.orchestrator.context import ContextManager
from steadesk.sessions.history import history_from_transcript


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture
def isolated_env(tmp_path, monkeypatch, keychain):
    """Point .env and llm_config.json at a temp dir and clear provider env vars."""
    monkeypatch.setattr(api_keys, "ENV_FILE", tmp_path / ".env")
    keychain.broken = True  # these tests cover the .env file
    monkeypatch.setattr(llm_config, "LLM_CONFIG_FILE", tmp_path / "llm_config.json")
    monkeypatch.setattr(llm_config, "CREDENTIALS_DIR", tmp_path)
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


class Block(SimpleNamespace):
    """Stand-in for an SDK content block / output item."""

    def model_dump(self, mode="json", exclude_none=True):
        return {k: v for k, v in vars(self).items() if not (exclude_none and v is None)}


# ── API keys ─────────────────────────────────────────────────────────────

def test_save_resolve_clear_api_key(isolated_env):
    assert api_keys.resolve_api_key("anthropic").api_key is None

    path = Path(api_keys.save_api_key("anthropic", "  sk-ant-api-test-123  "))
    assert path.read_text() == "ANTHROPIC_API_KEY=sk-ant-api-test-123\n"
    resolved = api_keys.resolve_api_key("anthropic")
    assert resolved.api_key == "sk-ant-api-test-123"
    assert resolved.source == "ANTHROPIC_API_KEY (.env)"

    # Saving again replaces the line instead of appending a duplicate.
    api_keys.save_api_key("anthropic", "sk-ant-api-new")
    assert path.read_text().count("ANTHROPIC_API_KEY=") == 1

    assert api_keys.clear_api_key("anthropic") is True
    assert api_keys.resolve_api_key("anthropic").api_key is None
    assert api_keys.clear_api_key("anthropic") is False


def test_environment_beats_env_file(isolated_env, monkeypatch):
    api_keys.save_api_key("openai", "from-file")
    monkeypatch.setenv("OPENAI_API_KEY", "from-env")
    assert api_keys.resolve_api_key("openai").api_key == "from-env"


def test_save_api_key_rejects_multiline(isolated_env):
    with pytest.raises(ValueError):
        api_keys.save_api_key("openai", "abc\nINJECTED=1")


# ── Factory ──────────────────────────────────────────────────────────────

def test_factory_defaults_to_claude_with_effort(isolated_env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    runtime = factory.build_runtime_llm()
    assert isinstance(runtime.llm, ChatAnthropic)
    assert runtime.model == "claude-opus-5-5"
    assert runtime.llm.effort == "high"


def test_factory_switches_provider_from_model_override(isolated_env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
    runtime = factory.build_runtime_llm(model_override="gpt-5.4")
    assert isinstance(runtime.llm, ChatOpenAI)
    assert runtime.provider == "openai"


def test_factory_missing_key_raises_helpful_error(isolated_env):
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        factory.build_runtime_llm()


def test_factory_rejects_removed_codex_provider(isolated_env, monkeypatch):
    llm_config.save_llm_config("openai-codex", "gpt-5.4")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    with pytest.raises(RuntimeError, match="steadesk.cli select"):
        factory.build_runtime_llm()


# ── Anthropic adapter ────────────────────────────────────────────────────

THINKING = {"type": "thinking", "thinking": "plan", "signature": "sig-abc"}


def _tool_turn(provider_content=None):
    return [
        SystemMessage(content="sys"),
        HumanMessage(content="do it"),
        ToolCallMessage(content="Taking a look.", tool_call_id="t1", tool_name="shell",
                        tool_input={"command": "ls"}, provider_content=provider_content),
        ToolResultMessage(content="a.txt", tool_call_id="t1", tool_name="shell"),
    ]


def test_anthropic_request_uses_current_api_shape():
    llm = ChatAnthropic(model="claude-opus-5-5", api_key="k", effort="medium")
    params = llm._build_params(_tool_turn(), tools=[{"name": "shell", "description": "d", "parameters": {"type": "object"}}])
    assert params["thinking"]["type"] == "adaptive"
    assert params["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert "temperature" not in params
    assert params["extra_body"]["output_config"] == {"effort": "medium"}
    assert params["extra_body"]["fallbacks"] == "default"
    assert "thinking-binding-controls-2026-08-01" in params["betas"]
    assert params["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert params["system"][0]["text"] == "sys"


def test_anthropic_haiku_gets_no_fallbacks():
    llm = ChatAnthropic(model="claude-haiku-5-5", api_key="k")
    params = llm._build_params([HumanMessage(content="hi")], tools=None)
    assert "fallbacks" not in params["extra_body"]
    assert "server-side-fallback-2026-07-01" not in params["betas"]


def test_anthropic_replays_thinking_and_drops_trimmed_tool_use():
    raw = [
        THINKING,
        {"type": "text", "text": "Taking a look."},
        {"type": "tool_use", "id": "t1", "name": "shell", "input": {"command": "ls"}},
        {"type": "tool_use", "id": "t_gone", "name": "desktop", "input": {"action": "screenshot"}},
        {"type": "fallback", "from": {}, "to": {}},
    ]
    serialized = ChatAnthropic(model="claude-opus-5-5")._build_params(_tool_turn(raw), None)["messages"]
    assistant = serialized[1]
    assert assistant["role"] == "assistant"
    assert assistant["content"][0] == THINKING  # unchanged, first
    ids = [b["id"] for b in assistant["content"] if b["type"] == "tool_use"]
    assert ids == ["t1"]
    assert all(b["type"] != "fallback" for b in assistant["content"])
    assert serialized[2]["content"][0]["type"] == "tool_result"


def test_anthropic_skips_orphaned_tool_result():
    msgs = [HumanMessage(content="q"), ToolResultMessage(content="x", tool_call_id="old", tool_name="shell")]
    _, serialized = ChatAnthropic(model="claude-opus-5-5").serialize_messages(msgs)
    assert len(serialized) == 1


def _final(content, stop_reason="tool_use", **usage):
    u = dict(input_tokens=100, output_tokens=20, cache_read_input_tokens=900, cache_creation_input_tokens=50)
    u.update(usage)
    return SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=None, usage=SimpleNamespace(**u))


def test_anthropic_parse_captures_thinking_usage_and_tools():
    final = _final([
        Block(type="thinking", thinking="considering", signature="s1"),
        Block(type="text", text="Running ls"),
        Block(type="tool_use", id="t1", name="shell", input={"command": "ls"}),
    ])
    resp = ChatAnthropic._parse(final)
    assert resp.content == "Running ls"
    assert resp.thinking == "considering"
    assert resp.tool_calls[0].name == "shell"
    assert [b["type"] for b in resp.provider_content] == ["thinking", "text", "tool_use"]
    assert resp.usage.cache_read_tokens == 900
    assert resp.usage.cache_write_tokens == 50
    assert resp.usage.total_tokens == 100 + 900 + 50 + 20


def test_anthropic_parse_does_not_run_truncated_tool_call():
    final = _final([Block(type="tool_use", id="t1", name="shell", input={})], stop_reason="max_tokens")
    resp = ChatAnthropic._parse(final)
    assert resp.tool_calls is None
    assert "max_tokens" in resp.content


def test_anthropic_parse_handles_refusal():
    final = _final([Block(type="text", text="")], stop_reason="refusal")
    final.stop_details = SimpleNamespace(category="cyber")
    resp = ChatAnthropic._parse(final)
    assert resp.tool_calls is None
    assert "declined" in resp.content and "cyber" in resp.content


def test_anthropic_invoke_stream_forwards_deltas():
    final = _final([Block(type="text", text="Hello world")], stop_reason="end_turn")
    seen = {}

    class FakeStream:
        text_stream = iter(["Hello ", "world"])

        def get_final_message(self):
            return final

    @contextmanager
    def fake_stream(**params):
        seen.update(params)
        yield FakeStream()

    llm = ChatAnthropic(model="claude-opus-5-5", api_key="k")
    llm._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=fake_stream)))
    deltas = []
    resp = llm.invoke_stream([HumanMessage(content="hi")], on_delta=deltas.append)
    assert deltas == ["Hello ", "world"]
    assert resp.content == "Hello world"
    assert seen["model"] == "claude-opus-5-5"


# ── OpenAI adapter ───────────────────────────────────────────────────────

def test_openai_replays_reasoning_before_function_call():
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}
    msgs = [
        SystemMessage(content="sys"),
        HumanMessage(content="q"),
        ToolCallMessage(tool_call_id="call_1", tool_item_id="fc_1", tool_name="shell",
                        tool_input={"command": "ls"}, provider_content=[reasoning]),
        ToolResultMessage(content="out", tool_call_id="call_1", tool_name="shell"),
        ToolResultMessage(content="stale", tool_call_id="call_trimmed", tool_name="shell"),
    ]
    instructions, items = ChatOpenAI(model="gpt-5.4")._serialize_messages(msgs)
    assert instructions == "sys"
    types = [i.get("type", i.get("role")) for i in items]
    assert types == ["user", "reasoning", "function_call", "function_call_output"]


def test_openai_parse_final():
    response = SimpleNamespace(
        status="completed",
        output=[
            Block(type="reasoning", id="rs_1", summary=[SimpleNamespace(text="thinking")], encrypted_content="enc"),
            Block(type="message", content=[SimpleNamespace(type="output_text", text="Done.")]),
            Block(type="function_call", id="fc_1", call_id="call_1", name="shell", arguments='{"command": "ls"}'),
        ],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15,
                              input_tokens_details=SimpleNamespace(cached_tokens=4)),
    )
    resp = ChatOpenAI._parse_final(response)
    assert resp.content == "Done."
    assert resp.thinking == "thinking"
    assert resp.tool_calls[0].arguments == {"command": "ls"}
    assert resp.provider_content[0]["encrypted_content"] == "enc"
    assert resp.usage.cache_read_tokens == 4


# ── Context + history ────────────────────────────────────────────────────

def test_pinned_history_survives_trimming():
    ctx = ContextManager()
    ctx.pin(SystemMessage(content="sys"))
    ctx.pin(HumanMessage(content="earlier question"))
    ctx.pin(AIMessage(content="earlier answer"))
    ctx.pin(HumanMessage(content="new question"))
    for n in range(6):
        ctx.append(ToolCallMessage(tool_call_id=f"t{n}", tool_name="shell", tool_input={}))
        ctx.append(ToolResultMessage(content="ok", tool_call_id=f"t{n}", tool_name="shell"))
        ctx.end_turn()
    contents = [m.content for m in ctx.messages[:4]]
    assert contents == ["sys", "earlier question", "earlier answer", "new question"]
    assert len(ctx.messages) == 4 + 3 * 2  # BLOCK_LIMIT=3 turns of call+result


def test_history_from_transcript():
    transcript = [
        {"type": "user", "content": "q1"},
        {"type": "step", "stepNumber": 1},
        {"type": "result", "content": "a1"},
        {"type": "user", "content": "q2"},
        {"type": "error", "content": "boom"},
        {"type": "user", "content": "q3"},  # still running / no outcome
    ]
    assert history_from_transcript(transcript) == [
        ("q1", "a1"),
        ("q2", "(The previous attempt failed: boom)"),
    ]
    assert history_from_transcript(transcript, max_turns=1) == [("q2", "(The previous attempt failed: boom)")]
