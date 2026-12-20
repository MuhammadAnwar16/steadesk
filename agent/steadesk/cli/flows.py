from __future__ import annotations

from steadesk.auth.api_keys import clear_api_key, resolve_api_key, save_api_key
from steadesk.auth.catalog import PROVIDERS, ProviderSpec
from steadesk.auth.llm_config import load_llm_config, save_llm_config
from steadesk.cli.display import (
    confirm,
    error,
    info,
    select_menu,
    status_table,
    success,
    text_input,
)


def _cancelled() -> int:
    info("Cancelled.")
    return 0


def _mask(key: str) -> str:
    return f"{key[:7]}…{key[-4:]}" if len(key) > 12 else "…"


def _probe_provider_auth(provider: ProviderSpec) -> dict:
    """Report whether a provider has an API key configured (never prints the key)."""
    resolved = resolve_api_key(provider.id)
    return {
        "id": provider.id,
        "label": provider.label,
        "authenticated": bool(resolved.api_key),
        "source": resolved.source,
    }


def _provider_menu() -> ProviderSpec | None:
    return select_menu("Select provider", [{"name": f"{p.label}  ({p.id})", "value": p} for p in PROVIDERS])


def _model_menu(provider: ProviderSpec) -> str | None:
    choices = [
        {"name": f"{m.label}  ({m.id})" + ("  [default]" if m.is_default else ""), "value": m.id}
        for m in provider.models
    ]
    return select_menu("Select model", choices)


def _reasoning_menu(provider: ProviderSpec, model_id: str) -> str | None:
    """Show the effort menu if the model supports it. Returns the level or None."""
    model_spec = next((m for m in provider.models if m.id == model_id), None)
    if not model_spec or not model_spec.reasoning_levels:
        return None
    choices = [
        {"name": level.capitalize() + ("  [default]" if level == provider.default_reasoning else ""), "value": level}
        for level in model_spec.reasoning_levels
    ]
    return select_menu("Select reasoning effort", choices)


def _select_model_and_save(provider: ProviderSpec) -> int:
    model_id = _model_menu(provider)
    if model_id is None:
        return _cancelled()
    reasoning_level = _reasoning_menu(provider, model_id)
    path = save_llm_config(provider.id, model_id, reasoning_level)
    label = f"{provider.id} / {model_id}" + (f" / effort={reasoning_level}" if reasoning_level else "")
    success(f"Active config saved: {label} -> {path}")
    return 0


# ── Setup ─────────────────────────────────────────────────────────────

def setup_flow() -> int:
    provider = _provider_menu()
    if provider is None:
        return _cancelled()

    existing = resolve_api_key(provider.id)
    if existing.api_key:
        info(f"An API key is already configured via {existing.source} ({_mask(existing.api_key)}).")
        replace = confirm("Replace it?", default=False)
        if replace is None:
            return _cancelled()
        if not replace:
            return _select_model_and_save(provider) if confirm("Set this as your active provider?", default=True) else 0

    info(f"Create an API key at {provider.api_key_url}")
    key = text_input(f"Paste your {provider.label} API key:", password=True)
    if key is None:
        return _cancelled()
    try:
        path = save_api_key(provider.id, key)
    except ValueError as exc:
        error(str(exc))
        return 1
    success(f"Saved {provider.api_key_env_vars[0]} ({_mask(key.strip())}) to {path}")

    should_set = confirm("Set this as your active provider?", default=True)
    if should_set is None:
        return _cancelled()
    return _select_model_and_save(provider) if should_set else 0


# ── Select ────────────────────────────────────────────────────────────

def select_flow() -> int:
    authenticated = [p for p in PROVIDERS if _probe_provider_auth(p)["authenticated"]]
    if not authenticated:
        error("No providers have an API key configured. Run 'setup' first.")
        return 1
    if len(authenticated) == 1:
        provider = authenticated[0]
        info(f"Only one provider has a key: {provider.label}")
    else:
        provider = select_menu("Select provider", [{"name": f"{p.label}  ({p.id})", "value": p} for p in authenticated])
        if provider is None:
            return _cancelled()
    return _select_model_and_save(provider)


# ── Show ──────────────────────────────────────────────────────────────

def show_flow() -> int:
    config = load_llm_config()
    status_table(
        active_provider=config.provider if config else None,
        active_model=config.model if config else None,
        active_reasoning=config.reasoning_level if config else None,
        config_path=config.path if config else None,
        provider_statuses=[_probe_provider_auth(p) for p in PROVIDERS],
    )
    return 0


# ── Clear ─────────────────────────────────────────────────────────────

def clear_flow() -> int:
    provider = _provider_menu()
    if provider is None:
        return _cancelled()
    if not confirm(f"Remove the {provider.label} API key from .env?"):
        return _cancelled()
    if clear_api_key(provider.id):
        success(f"Removed {provider.label} API key from .env.")
    else:
        info(f"No {provider.label} key found in .env (keys set in your shell environment are not touched).")
    return 0
