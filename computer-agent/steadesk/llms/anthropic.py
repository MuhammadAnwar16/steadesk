"""Anthropic Messages API adapter (API-key auth only).

Design notes
------------
- Current Claude models (Opus 5.5, Sonnet 5.5, Haiku 5.5) use adaptive thinking and
  reject ``budget_tokens``, ``thinking: disabled`` and sampling params (``temperature``).
  Depth is controlled with ``output_config.effort``.
- Thinking blocks (with signatures) are captured in ``ChatLLMResponse.provider_content``
  and replayed unchanged on the next request, as tool use with thinking requires.
- Steadesk's ContextManager trims old turns/screenshots from the middle of the history,
  which invalidates the signatures of later thinking blocks. We therefore send
  ``block_binding.prefix_mismatch_behavior = "drop_block"`` so the API drops stale
  thinking blocks instead of rejecting the request.
- Requests always stream (avoids HTTP timeouts on long turns); ``invoke`` simply
  doesn't forward deltas.
"""

from __future__ import annotations

import json
from typing import Callable

from anthropic import Anthropic
from pydantic import BaseModel

from steadesk.llms.base import BaseChatLLM
from steadesk.llms.views import ChatLLMResponse, ChatLLMUsage, ToolCall
from steadesk.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    ImageMessage,
    SystemMessage,
    ToolCallMessage,
    ToolResultMessage,
)
from steadesk.orchestrator.context.constants import USER_QUERY_CACHE

THINKING_BINDING_BETA = "thinking-binding-controls-2026-08-01"
SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Models that accept server-side refusal fallbacks with the "default" routing form.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}

# Assistant block types we replay verbatim on the next turn.
_REPLAY_BLOCK_TYPES = {"thinking", "redacted_thinking", "text", "tool_use"}

EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ChatAnthropic(BaseChatLLM):
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        effort: str | None = "high",
        max_tokens: int = 32000,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        enable_fallbacks: bool = True,
    ):
        if effort is not None and effort not in EFFORT_LEVELS:
            raise ValueError(f"effort must be one of {EFFORT_LEVELS}, got {effort!r}")
        self.model = model
        self.api_key = api_key
        self.effort = effort
        self.max_tokens = max_tokens
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.enable_fallbacks = enable_fallbacks and model in _FALLBACK_MODELS
        self._client: Anthropic | None = None

    @property
    def client(self) -> Anthropic:
        if self._client is None:
            kwargs: dict = {"max_retries": self.max_retries}
            if self.api_key:
                kwargs["api_key"] = self.api_key
            if self.base_url:
                kwargs["base_url"] = self.base_url
            if self.timeout:
                kwargs["timeout"] = self.timeout
            self._client = Anthropic(**kwargs)
        return self._client

    @property
    def provider(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self.model

    # ── Request building ────────────────────────────────────────────────

    def _format_tools(self, tools: list[dict]) -> list[dict]:
        """Convert provider-agnostic tool schemas to Anthropic format."""
        formatted = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
            for t in tools
        ]
        if formatted:
            formatted[-1]["cache_control"] = {"type": "ephemeral"}
        return formatted

    @staticmethod
    def _assistant_content_for_batch(tool_calls: list[ToolCallMessage]) -> list[dict]:
        """Build the assistant turn for a batch of tool calls.

        If the provider's original content is available (thinking + text + tool_use
        blocks), replay it unchanged — keeping only tool_use blocks still in context.
        Otherwise rebuild text + tool_use blocks from our own messages.
        """
        live_ids = {tc.tool_call_id for tc in tool_calls}
        raw = tool_calls[0].provider_content
        if raw:
            content = []
            for block in raw:
                btype = block.get("type")
                if btype not in _REPLAY_BLOCK_TYPES:
                    continue
                if btype == "tool_use" and block.get("id") not in live_ids:
                    continue
                content.append(block)
            if any(b.get("type") == "tool_use" for b in content):
                return content

        content: list[dict] = []
        if tool_calls[0].content:
            content.append({"type": "text", "text": tool_calls[0].content})
        for tc in tool_calls:
            content.append({"type": "tool_use", "id": tc.tool_call_id, "name": tc.tool_name, "input": tc.tool_input})
        return content

    def serialize_messages(self, messages: list[BaseMessage]) -> tuple[str | None, list[dict]]:
        """Serialize Steadesk messages to Anthropic's (system, messages) format."""
        system_instruction = None
        serialized: list[dict] = []
        i = 0
        while i < len(messages):
            message = messages[i]
            if isinstance(message, SystemMessage):
                system_instruction = message.content
                i += 1
            elif isinstance(message, ToolCallMessage):
                # Group consecutive ToolCall/ToolResult messages of one turn into one
                # assistant message (all tool_use blocks) + one user message (all results).
                tool_calls: list[ToolCallMessage] = []
                tool_results: list[ToolResultMessage] = []
                j = i
                while j < len(messages) and isinstance(messages[j], (ToolCallMessage, ToolResultMessage)):
                    if isinstance(messages[j], ToolCallMessage):
                        tool_calls.append(messages[j])
                    else:
                        tool_results.append(messages[j])
                    j += 1

                serialized.append({"role": "assistant", "content": self._assistant_content_for_batch(tool_calls)})

                result_blocks = []
                for tr in tool_results:
                    result_content: list[dict] = [{"type": "text", "text": tr.content or "(no output)"}]
                    if tr.image is not None:
                        result_content.append({
                            "type": "image",
                            "source": {"type": "base64", "data": tr.image_to_base64(), "media_type": tr.mime_type},
                        })
                    block: dict = {"type": "tool_result", "tool_use_id": tr.tool_call_id, "content": result_content}
                    if tr.cache_control:
                        block["cache_control"] = tr.cache_control
                    result_blocks.append(block)
                if result_blocks:
                    serialized.append({"role": "user", "content": result_blocks})
                i = j
            elif isinstance(message, ToolResultMessage):
                # Orphaned result (its ToolCallMessage was trimmed) — skip it rather than crash.
                i += 1
            elif isinstance(message, HumanMessage):
                serialized.append({"role": "user", "content": [{"type": "text", "text": message.content}]})
                i += 1
            elif isinstance(message, AIMessage):
                serialized.append({"role": "assistant", "content": [{"type": "text", "text": message.content}]})
                i += 1
            elif isinstance(message, ImageMessage):
                serialized.append({"role": "user", "content": [
                    {"type": "text", "text": message.content},
                    {"type": "image", "source": {"type": "base64", "data": message.image_to_base64(), "media_type": message.mime_type}},
                ]})
                i += 1
            else:
                raise ValueError(f"Unsupported message type: {type(message)}")
        return system_instruction, serialized

    @staticmethod
    def _apply_query_cache(messages: list[dict]) -> None:
        """Add a cache breakpoint on the first user text block if budget allows.

        Max 4 breakpoints per request: system (1) + tools (1) are always used.
        """
        existing = sum(
            1 for msg in messages if isinstance(msg.get("content"), list)
            for block in msg["content"] if isinstance(block, dict) and "cache_control" in block
        )
        if existing >= 2:
            return
        for msg in messages:
            if msg.get("role") == "user" and isinstance(msg.get("content"), list):
                block = msg["content"][0]
                if block.get("type") == "text":
                    block["cache_control"] = {"type": "ephemeral"}
                    return

    def _build_params(self, messages: list[BaseMessage], tools: list[dict] | None) -> dict:
        system_instruction, serialized = self.serialize_messages(messages)
        if USER_QUERY_CACHE:
            self._apply_query_cache(serialized)

        betas = [THINKING_BINDING_BETA]
        extra_body: dict = {}
        if self.effort:
            extra_body["output_config"] = {"effort": self.effort}
        if self.enable_fallbacks:
            betas.append(SERVER_FALLBACK_BETA)
            extra_body["fallbacks"] = "default"

        params: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": serialized,
            "thinking": {
                "type": "adaptive",
                "display": "summarized",
                "block_binding": {"prefix_mismatch_behavior": "drop_block"},
            },
            "betas": betas,
            "extra_body": extra_body,
        }
        if system_instruction:
            params["system"] = [{"type": "text", "text": system_instruction, "cache_control": {"type": "ephemeral"}}]
        if tools:
            params["tools"] = self._format_tools(tools)
            params["tool_choice"] = {"type": "auto"}
        return params

    # ── Response parsing ────────────────────────────────────────────────

    @staticmethod
    def _parse(final) -> ChatLLMResponse:
        thinking_parts: list[str] = []
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        provider_content: list[dict] = []

        for block in final.content:
            btype = getattr(block, "type", None)
            if btype in _REPLAY_BLOCK_TYPES:
                provider_content.append(block.model_dump(mode="json", exclude_none=True))
            if btype == "text":
                text_parts.append(block.text)
            elif btype == "thinking":
                if block.thinking:
                    thinking_parts.append(block.thinking)
            elif btype == "tool_use":
                args = block.input if isinstance(block.input, dict) else json.loads(block.input or "{}")
                tool_calls.append(ToolCall(id=block.id, name=block.name, arguments=args, raw=str(block)))

        stop_reason = getattr(final, "stop_reason", None)
        if stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            text_parts.append(f"[The model declined this request{f' ({category})' if category else ''}.]")
            tool_calls = []
        elif stop_reason == "max_tokens" and tool_calls:
            # A truncated tool call can carry incomplete input — don't execute it.
            tool_calls = []
            text_parts.append("[Response was cut off at max_tokens before the tool call completed.]")

        usage = final.usage
        prompt = (usage.input_tokens or 0)
        cache_read = getattr(usage, "cache_read_input_tokens", None) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", None) or 0
        completion = usage.output_tokens or 0
        return ChatLLMResponse(
            content="\n".join(text_parts) or None,
            thinking="\n".join(thinking_parts) or None,
            tool_calls=tool_calls or None,
            provider_content=provider_content or None,
            stop_reason=stop_reason,
            usage=ChatLLMUsage(
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=prompt + cache_read + cache_write + completion,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
            ),
        )

    # ── Public API ──────────────────────────────────────────────────────

    def invoke_stream(
        self,
        messages: list[BaseMessage],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> ChatLLMResponse:
        """Stream a response, forwarding text deltas to ``on_delta``."""
        params = self._build_params(messages, tools)
        with self.client.beta.messages.stream(**params) as stream:
            for text in stream.text_stream:
                if text and on_delta:
                    on_delta(text)
            final = stream.get_final_message()
        return self._parse(final)

    def invoke(
        self,
        messages: list[BaseMessage],
        tools: list[dict] | None = None,
        structured_output: type[BaseModel] | None = None,
    ) -> ChatLLMResponse:
        """Blocking call (streams internally to avoid HTTP timeouts)."""
        return self.invoke_stream(messages, tools=tools, on_delta=None)
