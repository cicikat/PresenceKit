"""One synthesis policy for previews, the queue and actual role audio."""
from __future__ import annotations

from collections.abc import Mapping

SCENES = ("chat", "dream", "video_call", "desktop_pet", "mobile")
GSV_CONTROLS = ("api_url", "ref_audio", "reference_texts", "prompt_text",
                "speed", "emotion_enabled", "emotions")


def playback(tts: dict) -> dict:
    scenes = tts.get("auto_play") or {}
    return {key: bool(scenes.get(key, key == "desktop_pet" and tts.get("desktop_enabled")))
            for key in SCENES}


def _overlay(base: dict, preset: dict) -> dict:
    merged = {**base, **preset}
    blocks = dict(base.get("providers") or {})
    for name, overrides in (preset.get("providers") or {}).items():
        inherited = blocks.get(name) or {}
        block = {**inherited, **overrides}
        if any(key in overrides and overrides[key] != inherited.get(key)
               for key in ("base_url", "node_url", "api_url")) and "api_key" not in overrides:
            block.pop("api_key", None)
        blocks[name] = block
    if "gsv" in blocks:
        # A card's legacy fields beat global provider values but not its own provider block.
        explicit = (preset.get("providers") or {}).get("gsv") or {}
        blocks["gsv"] = {**blocks["gsv"], **{k: preset[k] for k in GSV_CONTROLS
                                            if k in preset and k not in explicit}}
    if blocks:
        merged["providers"] = blocks
    for key in ("desktop_enabled", "auto_play"):
        if key in base:
            merged[key] = base[key]
        else:
            merged.pop(key, None)
    return merged


def resolve(base: dict, char_id: str | None, card: str | None, *, inherit=False) -> tuple[dict, dict]:
    routes = base.get("role_routes")
    role = routes.get(char_id) if char_id and not inherit and isinstance(routes, Mapping) else None
    name = role or card
    presets = base.get("presets")
    preset = presets.get(name) if name and isinstance(presets, Mapping) else None
    exists = isinstance(preset, dict)
    source = ("role" if role else "card") if exists else "global"
    merged = _overlay(base, preset) if exists else dict(base)
    global_enabled = bool(base.get("enabled", False))
    preference = bool(merged.get("enabled", False))
    effective = global_enabled and preference
    if "enabled" in merged:
        merged["enabled"] = effective
    return merged, {
        "global_enabled": global_enabled, "configured_enabled": preference,
        "effective_enabled": effective, "source": source, "role_route": role,
        "card_preset": card, "missing_preset": name if not exists else None,
        "blocked_by": "global_off" if not global_enabled else "role_off" if not preference else None,
    }
