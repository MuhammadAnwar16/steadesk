"""OpenAI Responses API adapter (API-key auth, official ``openai`` SDK).

- Stateless (``store=False``): the full history is sent each turn.
- Reasoning models return encrypted reasoning items; with ``store=False`` they must be
  replayed in ``input`` before the function calls they preceded. They're captured in
  ``ChatLLMResponse.provider_content`` and replayed by ``_serialize_messages``.
- ``prompt_cache_key`` (stable per client instance) improves OpenAI prefix-cache hits.
"""

from __future__ import annotations

import json
import uuid
from typing import Callable

from openai import OpenAI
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


class ChatOpenAI(BaseChatLLM):
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        reasoning_effort: str | None = "medium",
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        image_detail: str = "high",
    ):
        self.model = model
        self.api_key = api_key
        self.reasoning_effort = reasoning_effort
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.image_detail = image_detail
        self._cache_key = str(uuid.uuid4())
        self._client: OpenAI | None = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            kwargs: dict = {"max_retries": self.max_retries}
            if self.api_key:
                kwargs["api_key"] = self.api_key
            if self.base_url:
                kwargs["base_url"] = self.base_url
            if self.timeout:
                kwargs["timeout"] = self.timeout
            self._client = OpenAI(**kwargs)
        return self._client

    @property
    def provider(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self.model

    # ── Request building ────────────────────────────────────────────────

    def _image_part(self, message) -> dict:
        return {
            "type": "input_image",
            "image_url": f"data:{message.mime_type};base64,{message.image_to_base64()}",
            "detail": self.image_detail,
        }

    def _serialize_messages(self, messages: list[BaseMessage]) -> tuple[str | None, list[dict]]:
        instructions: str | None = None
        items: list[dict] = []
        live_call_ids = {m.tool_call_id for m in messages if isinstance(m, ToolCallMessage)}

        for message in messages:
            if isinstance(message, SystemMessage):
                instructions = message.content
            elif isinstance(message, HumanMessage):
                items.append({"role": "user", "content": message.content})
            elif isinstance(message, AIMessage):
                items.append({"role": "assistant", "content": message.content})
            elif isinstance(message, ToolCallMessage):
                # Replay reasoning items that preceded this batch of calls.
                for item in message.provider_content or []:
                    items.append(item)
                if message.content:
                    items.append({"role": "assistant", "content": message.content})
                call: dict = {
                    "type": "function_call",
                    "call_id": message.tool_call_id or "",
                    "name": message.tool_name,
                    "arguments": json.dumps(message.tool_input),
                }
                if message.tool_item_id:
                    call["id"] = message.tool_item_id
                items.append(call)
            elif isinstance(message, ToolResultMessage):
                if message.tool_call_id not in live_call_ids:
                    continue  # its call was trimmed from context
                output: str | list[dict] = message.content or "(no output)"
                if message.image is not None:
                    output = [{"type": "input_text", "text": message.content or ""}, self._image_part(message)]
                items.append({"type": "function_call_output", "call_id": message.tool_call_id, "output": output})
            elif isinstance(message, ImageMessage):
                parts: list[dict] = []
                if message.content:
                    parts.append({"type": "input_text", "text": message.content})
                parts.append(self._image_part(message))
                items.append({"role": "user", "content": parts})
            else:
                raise ValueError(f"Unsupported message type: {type(message)}")
        return instructions, items

    @staticmethod
    def _format_tools(tools: list[dict]) -> list[dict]:
        return [
            {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["parameters"]}
            for t in tools
        ]

    def _build_params(self, messages: list[BaseMessage], tools: list[dict] | None) -> dict:
        instructions, items = self._serialize_messages(messages)
        params: dict = {
            "model": self.model,
            "input": items,
            "store": False,
            "stream": True,
            "prompt_cache_key": self._cache_key,
        }
        if instructions:
            params["instructions"] = instructions
        if self.reasoning_effort:
            params["reasoning"] = {"effort": self.reasoning_effort, "summary": "auto"}
            params["include"] = ["reasoning.encrypted_content"]
        if tools:
            params["tools"] = self._format_tools(tools)
            params["tool_choice"] = "auto"
            params["parallel_tool_calls"] = True
        return params

    # ── Response parsing ────────────────────────────────────────────────

    @staticmethod
    def _parse_final(response) -> ChatLLMResponse:
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        reasoning_items: list[dict] = []

        for item in response.output or []:
            itype = getattr(item, "type", None)
            if itype == "reasoning":
                reasoning_items.append(item.model_dump(mode="json", exclude_none=True))
                for summary in getattr(item, "summary", None) or []:
                    if getattr(summary, "text", None):
                        thinking_parts.append(summary.text)
            elif itype == "message":
                for part in item.content or []:
                    if getattr(part, "type", None) == "output_text":
                        text_parts.append(part.text)
            elif itype == "function_call":
                try:
                    args = json.loads(item.arguments) if item.arguments else {}
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append(ToolCall(id=item.call_id, item_id=item.id, name=item.name, arguments=args, raw=item.arguments))

        usage = None
        if response.usage is not None:
            details = getattr(response.usage, "input_tokens_details", None)
            cached = getattr(details, "cached_tokens", None) if details else None
            usage = ChatLLMUsage(
                prompt_tokens=response.usage.input_tokens or 0,
                completion_tokens=response.usage.output_tokens or 0,
                total_tokens=response.usage.total_tokens or 0,
                cache_read_tokens=cached,
                prompt_includes_cache=True,
            )

        return ChatLLMResponse(
            content="".join(text_parts) or None,
            thinking="\n".join(thinking_parts) or None,
            tool_calls=tool_calls or None,
            provider_content=reasoning_items or None,
            stop_reason=getattr(response, "status", None),
            usage=usage,
        )

    # ── Public API ──────────────────────────────────────────────────────

    def invoke_stream(
        self,
        messages: list[BaseMessage],
        tools: list[dict] | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> ChatLLMResponse:
        params = self._build_params(messages, tools)
        final = None
        for event in self.client.responses.create(**params):
            etype = getattr(event, "type", "")
            if etype == "response.output_text.delta":
                if on_delta and event.delta:
                    on_delta(event.delta)
            elif etype in ("response.completed", "response.incomplete"):
                final = event.response
            elif etype == "response.failed":
                err = getattr(event.response, "error", None)
                raise RuntimeError(f"OpenAI response failed: {getattr(err, 'message', None) or err}")
            elif etype == "error":
                raise RuntimeError(f"OpenAI error: {getattr(event, 'message', None) or event}")
        if final is None:
            raise RuntimeError("OpenAI stream ended without a completed response")
        return self._parse_final(final)

    def invoke(
        self,
        messages: list[BaseMessage],
        tools: list[dict] | None = None,
        structured_output: type[BaseModel] | None = None,
    ) -> ChatLLMResponse:
        return self.invoke_stream(messages, tools=tools, on_delta=None)
