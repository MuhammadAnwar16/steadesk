"""GET /api/models — models the UI can offer, for providers that have an API key."""

from fastapi import APIRouter

from steadesk.auth import PROVIDERS, get_default_model, load_llm_config, resolve_api_key

router = APIRouter()


@router.get("/api/models")
async def list_models():
    config = load_llm_config()
    active_provider = config.provider if config else "anthropic"

    models: list[dict] = []
    for spec in PROVIDERS:
        if not resolve_api_key(spec.id).api_key:
            continue
        for m in spec.models:
            models.append({"id": m.id, "label": m.label, "provider": spec.id})

    default = (config.model if config and config.model else None) or get_default_model(active_provider)
    if models and default not in {m["id"] for m in models}:
        default = models[0]["id"]

    return {"provider": active_provider, "default": default, "models": models}
