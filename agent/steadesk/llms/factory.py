"""Builds the runtime LLM client from config + API keys."""

from __future__ import annotations

from dataclasses import dataclass

from steadesk.auth import (
    find_provider_for_model,
    get_default_model,
    get_provider,
    load_llm_config,
    resolve_api_key,
)
from steadesk.llms.anthropic import ChatAnthropic
from steadesk.llms.openai import ChatOpenAI


@dataclass(slots=True)
class ResolvedLLMRuntime:
    llm: object
    provider: str
    model: str
    reasoning_level: str | None = None
    auth_source: str | None = None


def build_runtime_llm(
    *,
    model_override: str | None = None,
    default_provider: str = "anthropic",
    default_model: str | None = None,
) -> ResolvedLLMRuntime:
    """Resolve provider, model, effort and API key, and build the LLM client.

    Precedence: ``model_override`` (e.g. chosen in the UI) > ``.credentials/llm_config.json``
    > ``default_model``/catalog default. If the override names a model from another
    provider's catalog, that provider is used.
    """
    config = load_llm_config()
    provider_id = (config.provider if config else default_provider).strip()
    model = config.model if config else None
    reasoning = config.reasoning_level if config else None

    override = model_override.strip() if isinstance(model_override, str) and model_override.strip() else None
    if override:
        owner = find_provider_for_model(override)
        if owner and owner.id != provider_id:
            provider_id, reasoning = owner.id, None
        model = override

    spec = get_provider(provider_id)
    if spec is None:
        raise RuntimeError(
            f"Unsupported LLM provider '{provider_id}' in .credentials/llm_config.json. "
            "Run `python -m steadesk.cli select` to choose a supported provider."
        )
    model = model or default_model or get_default_model(provider_id)
    reasoning = reasoning or spec.default_reasoning

    key = resolve_api_key(provider_id)
    if not key.api_key:
        env_names = " or ".join(spec.api_key_env_vars)
        raise RuntimeError(
            f"No API key for {spec.label}. Add one in Steadesk's Settings, run "
            f"`python -m steadesk.cli setup`, or set {env_names}."
        )

    if provider_id == "anthropic":
        llm = ChatAnthropic(model=model, api_key=key.api_key, effort=reasoning)
    elif provider_id == "openai":
        llm = ChatOpenAI(model=model, api_key=key.api_key, reasoning_effort=reasoning)
    else:  # pragma: no cover - catalog and factory out of sync
        raise RuntimeError(f"Provider '{provider_id}' is in the catalog but not wired in factory.py")

    return ResolvedLLMRuntime(
        llm=llm, provider=provider_id, model=model, reasoning_level=reasoning, auth_source=key.source,
    )
