"""Provider selection and configuration projection for voice synthesis."""
from pathlib import Path
from typing import Protocol

_GSV_PROVIDER = "gsv"
_OPENAI_COMPAT_PROVIDER = "openai_compatible"
_PROVIDER_ALIASES = {"gpt_sovits": _GSV_PROVIDER, "gsv": _GSV_PROVIDER}
_DEFAULT_GPT_MODEL = "不训练直接推v3底模！"
_DEFAULT_SOVITS_MODEL = "不训练直接推v2ProPlus底模！"
_GSV_VERSIONS = frozenset({"v2", "v3", "v2Pro", "v2ProPlus"})

def _active_provider_name(cfg: dict) -> str:
    requested = str(cfg.get("provider") or _GSV_PROVIDER).strip().lower()
    return _PROVIDER_ALIASES.get(requested, requested)



def get_provider_config(cfg: dict | None = None) -> tuple[str, dict]:
    """Return active provider settings with legacy top-level GSV fields mapped in.

    Existing ``tts.api_url`` / ``ref_audio`` configurations remain authoritative
    whenever the new ``tts.providers.gsv`` block has not overridden a field.
    """
    if cfg is None:
        from core.output import voice_adapter
        cfg = voice_adapter.get_config().get("tts", {})
    cfg = dict(cfg)
    provider = _active_provider_name(cfg)
    provider_blocks = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
    legacy_gsv = {
        key: cfg[key]
        for key in (
            "api_url", "ref_audio", "prompt_text", "reference_texts", "speed", "emotion_enabled",
            "emotions", "how_to_cut", "top_k", "top_p", "temperature", "prompt_language",
            "ref_free", "if_freeze", "sample_steps", "if_sr", "pause_second",
            "gpt_model_path", "sovits_model_path", "gpt_model_fallback", "sovits_model_fallback",
            "gsv_version", "version_models",
            "external_segment_enabled", "segment_pause_seconds", "segment_max_chars",
        )
        if key in cfg
    }
    selected = dict(legacy_gsv if provider == _GSV_PROVIDER else {})
    selected.update(provider_blocks.get(provider) or {})
    return provider, selected



def reference_prompt_text(cfg: dict, ref_audio: str, *, emotion_text: str = "") -> str:
    """Use the saved text for the selected audio, including emotion overrides."""
    if emotion_text:
        return emotion_text.strip()
    texts = cfg.get("reference_texts")
    if isinstance(texts, dict) and texts:
        for key in (ref_audio, Path(ref_audio).name, Path(ref_audio).stem):
            if key in texts:
                return str(texts[key]).strip()
        return ""
    return str(cfg.get("prompt_text") or "").strip()



def selected_gsv_models(cfg: dict) -> tuple[str, str] | None:
    """Choose a saved version pair; legacy auto keeps its existing fallbacks."""
    version = str(cfg.get("gsv_version") or "auto")
    if version == "auto":
        if cfg.get("node_url"):
            gpt, sovits = cfg.get("gpt_model_path"), cfg.get("sovits_model_path")
            return (str(gpt), str(sovits)) if gpt and sovits else None
        return (
            str(cfg.get("gpt_model_path") or cfg.get("gpt_model_fallback") or _DEFAULT_GPT_MODEL),
            str(cfg.get("sovits_model_path") or cfg.get("sovits_model_fallback") or _DEFAULT_SOVITS_MODEL),
        )
    if version not in _GSV_VERSIONS:
        return None
    routes = cfg.get("version_models")
    pair = routes.get(version) if isinstance(routes, dict) else None
    if not isinstance(pair, dict):
        return None
    gpt = str(pair.get("gpt_model_path") or "").strip()
    sovits = str(pair.get("sovits_model_path") or "").strip()
    return (gpt, sovits) if gpt and sovits else None


from core.output.voice.segmentation import (
    _GSV_HARD_BOUNDARIES, _GSV_SOFT_BOUNDARIES,
    _GSV_DEFAULT_SEGMENT_MAX_CHARS, _GSV_DEFAULT_SEGMENT_PAUSE_SECONDS,
    _is_cjk_character, _sanitize_tts_text, _split_sentence_boundaries,
    _split_long_segment, _split_language_runs, split_gsv_segments, _join_pcm_wavs,
)
