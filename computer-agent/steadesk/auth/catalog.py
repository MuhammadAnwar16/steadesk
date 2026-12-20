"""Provider and model catalog.

Each provider authenticates with an API key read from the listed env vars
(see ``steadesk.auth.api_keys``). ``reasoning_levels`` map to the provider's
effort setting (Anthropic ``output_config.effort``, OpenAI ``reasoning.effort``).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ModelSpec:
    id: str
    label: str
    is_default: bool = False
    reasoning_levels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    id: str
    label: str
    api_key_env_vars: tuple[str, ...]  # first entry is where `steadesk.cli setup` saves the key
    api_key_url: str
    models: tuple[ModelSpec, ...]
    default_reasoning: str | None = None


_CLAUDE_EFFORT = ("low", "medium", "high", "xhigh", "max")
_OPENAI_EFFORT = ("low", "medium", "high")

ANTHROPIC = ProviderSpec(
    id="anthropic",
    label="Anthropic (Claude)",
    api_key_env_vars=("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    api_key_url="https://platform.claude.com/settings/keys",
    models=(
        ModelSpec(id="claude-opus-5-5", label="Claude Opus 5.5", is_default=True, reasoning_levels=_CLAUDE_EFFORT),
        ModelSpec(id="claude-sonnet-5-5", label="Claude Sonnet 5.5", reasoning_levels=_CLAUDE_EFFORT),
        ModelSpec(id="claude-haiku-5-5", label="Claude Haiku 5.5", reasoning_levels=_CLAUDE_EFFORT),
    ),
    default_reasoning="high",
)

OPENAI = ProviderSpec(
    id="openai",
    label="OpenAI",
    api_key_env_vars=("OPENAI_API_KEY",),
    api_key_url="https://platform.openai.com/api-keys",
    models=(
        ModelSpec(id="gpt-5.4", label="GPT-5.4", is_default=True, reasoning_levels=_OPENAI_EFFORT),
        ModelSpec(id="gpt-5.4-mini", label="GPT-5.4 Mini", reasoning_levels=_OPENAI_EFFORT),
        ModelSpec(id="gpt-5.2", label="GPT-5.2", reasoning_levels=_OPENAI_EFFORT),
    ),
    default_reasoning="medium",
)

PROVIDERS: tuple[ProviderSpec, ...] = (ANTHROPIC, OPENAI)
PROVIDER_MAP: dict[str, ProviderSpec] = {p.id: p for p in PROVIDERS}


def get_provider(provider_id: str) -> ProviderSpec | None:
    return PROVIDER_MAP.get(provider_id)


def get_default_model(provider_id: str) -> str | None:
    spec = PROVIDER_MAP.get(provider_id)
    if not spec:
        return None
    for m in spec.models:
        if m.is_default:
            return m.id
    return spec.models[0].id if spec.models else None


def find_provider_for_model(model_id: str) -> ProviderSpec | None:
    """Return the provider whose catalog lists *model_id*, if any."""
    for p in PROVIDERS:
        if any(m.id == model_id for m in p.models):
            return p
    return None
