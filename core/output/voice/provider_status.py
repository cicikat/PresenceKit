"""Provider readiness and safe configuration projections."""
from core.output.voice.provider_config import get_provider_config, selected_gsv_models
_GSV_PROVIDER = "gsv"
_OPENAI_COMPAT_PROVIDER = "openai_compatible"
def get_provider_status(cfg: dict | None = None, *, voice_resolver=None) -> dict:
    """Safe provider state for the admin panel; never includes credentials."""
    provider, selected = get_provider_config(cfg)
    supported = provider in {_GSV_PROVIDER, _OPENAI_COMPAT_PROVIDER}
    if provider == _GSV_PROVIDER:
        ready = bool(selected.get("api_url") and selected.get("ref_audio"))
        reason = "" if ready else "GSV requires api_url and ref_audio"
        if ready and selected.get("gsv_version", "auto") != "auto":
            models = selected_gsv_models(selected)
            ready = bool(models)
            reason = "" if ready else "Selected GSV version requires both GPT and SoVITS weights"
        if selected.get("node_url"):
            from core.output.gsv_node import GsvNodeError, node_url_allowed, resource_ids, validate_options
            try:
                if not node_url_allowed(str(selected["node_url"])) or not selected.get("api_key"):
                    raise GsvNodeError("node_config_invalid")
                reference, prompt_text, _ = voice_resolver(selected, "neutral")
                validate_options(selected, prompt_text)
                resource_ids(selected, reference, selected_gsv_models(selected))
                ready, reason = True, ""
            except GsvNodeError as error:
                ready, reason = False, error.code
            except (AttributeError, TypeError, ValueError):
                ready, reason = False, "node_config_invalid"
    elif provider == _OPENAI_COMPAT_PROVIDER:
        ready = bool(selected.get("base_url"))
        reason = "" if ready else "openai_compatible requires base_url (api_key optional for unauthenticated local deployments)"
    else:
        ready = False
        reason = f"Unknown TTS provider: {provider}"
    return {
        "provider": provider,
        "supported": supported,
        "ready": ready,
        "reason": reason,
        "api_key_configured": bool(selected.get("api_key")),
        "transport": "private_node" if provider == _GSV_PROVIDER and selected.get("node_url") else provider,
    }
