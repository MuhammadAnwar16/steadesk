from pydantic import BaseModel

class ChatLLMUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    image_tokens: int|None = None
    cache_read_tokens: int|None = None   # prompt tokens served from the provider's cache
    cache_write_tokens: int|None = None  # prompt tokens written to the provider's cache
    # True when prompt_tokens already counts the cached tokens (OpenAI); Anthropic reports them separately.
    prompt_includes_cache: bool = False

class ToolCall(BaseModel):
    """Represents a single tool call from the LLM response."""
    id: str|None = None
    item_id: str|None = None  # Provider item ID (e.g. Codex 'fc_...' ID)
    name: str
    arguments: dict
    raw: str|None = None  # Provider's raw response object repr

class ChatLLMResponse(BaseModel):
    content: str|BaseModel|None = None
    thinking: str|None = None
    usage: ChatLLMUsage|None = None
    tool_calls: list[ToolCall]|None = None
    # Provider-native assistant content (e.g. Anthropic thinking blocks with signatures,
    # OpenAI encrypted reasoning items) that must be replayed unchanged on the next turn.
    provider_content: list[dict]|None = None
    stop_reason: str|None = None
