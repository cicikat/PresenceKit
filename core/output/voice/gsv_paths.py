"""Reference audio and model path resolution for GSV."""
import logging
from pathlib import Path
logger=logging.getLogger(__name__)
_PROJECT_ROOT = Path(__file__).parent.parent.parent.parent

def _resolve_audio_path(path: str, *, char_id: str | None = None) -> str:
    """Resolve ref_audio path: anchor relative paths, then fall back to same-stem variants."""
    if not path:
        return path
    if char_id:
        try:
            from core.userdata_assets import resolve_asset_path
            logical = resolve_asset_path(category="reference_audio", logical_id=str(path), char_id=char_id)
            if logical is not None:
                return str(logical.resolve())
        except Exception:
            pass
    p = Path(path) if Path(path).is_absolute() else _PROJECT_ROOT / path
    if p.exists():
        return str(p)
    # Try alternate extensions in priority order
    for ext in (".wav", ".mp3", ".MP3", ".flac", ".ogg"):
        alt = p.with_suffix(ext)
        if alt.exists():
            logger.debug(f"[voice_adapter] ref_audio fallback {p.name} → {alt.name}")
            return str(alt)
    # Glob same-stem prefix (handles names like 生气.mp4_xxx.wav)
    matches = sorted(p.parent.glob(f"{p.stem}*.wav")) + sorted(p.parent.glob(f"{p.stem}*.mp3"))
    if matches:
        logger.debug(f"[voice_adapter] ref_audio glob fallback {p.name} → {matches[0].name}")
        return str(matches[0])
    return str(p)


def _resolve_gsv_model_path(path: str, *, char_id: str | None = None, category: str = "gpt_model") -> str:
    """Resolve a local model path when it belongs to this project.

    GPT-SoVITS also accepts its own registered model IDs, so an unknown relative
    path deliberately passes through unchanged instead of being rejected here.
    """
    raw = str(path or "").strip()
    if not raw:
        return raw
    if char_id:
        try:
            from core.userdata_assets import resolve_asset_path
            logical = resolve_asset_path(category=category, logical_id=raw, char_id=char_id)
            if logical is not None:
                return str(logical.resolve())
        except Exception:
            pass
    local_path = Path(raw.replace("\\", "/"))
    candidate = local_path if local_path.is_absolute() else _PROJECT_ROOT / local_path
    return str(candidate.resolve()) if candidate.is_file() else raw


def _gsv_model_target(cfg: dict, key: str, fallback_key: str, default: str, *, char_id: str | None = None, category: str = "gpt_model") -> str:
    return _resolve_gsv_model_path(str(cfg.get(key) or cfg.get(fallback_key) or default), char_id=char_id, category=category)
