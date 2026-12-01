"""Read selected character identities for their existing, distinct contracts.

Strict activity admission, authored-card editing, and routing diagnostics retain
their own error/default policies. No runtime state or second authority is stored.
"""
import json
import logging
from pathlib import Path

from core.config_loader import get_config
from core.sandbox import get_paths as _get_paths
from core.data_paths import safe_character_id, CharacterIdError

logger = logging.getLogger(__name__)


class ActiveCharacterError(ValueError):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def active_character_id() -> str:
    try:
        raw = json.loads(_get_paths().active_prompt_assets().read_text(encoding="utf-8"))
        cid = raw.get("active_character") or ""
    except Exception:
        raise ActiveCharacterError(status_code=503, detail="active character unavailable")

    if not cid:
        raise ActiveCharacterError(status_code=503, detail="active_character missing")

    from core.asset_registry import get_registry
    try:
        safe_character_id(cid)
        get_registry().resolve(cid, "character")
    except ValueError:
        raise ActiveCharacterError(status_code=422, detail=f"unknown character id: {cid!r}")

    return cid


def configured_character_id() -> str:
    """Return the current active character id.

    Priority: active_prompt_assets.json > config.yaml character.default.
    """
    import json as _json
    from core.sandbox import get_paths as _get_paths
    try:
        active_id = _json.loads(
            _get_paths().active_prompt_assets().read_text(encoding="utf-8")
        ).get("active_character", "")
        if active_id:
            return safe_character_id(active_id)
    except CharacterIdError:
        raise
    except Exception:
        pass
    raw = get_config().get("character", {}).get("default", "")
    if not raw:
        return ""
    return _configured_id(raw)


def _configured_id(raw: str) -> str:
    """The historical config filename boundary; never truncate a known exact ID."""
    from core.asset_registry import get_registry
    reg = get_registry()
    if reg.id_exists(raw, "character"):
        return safe_character_id(raw)
    return safe_character_id(raw[:-5] if raw.endswith(".json") else raw)


def routing_character_id() -> str | None:
    """Read the selected character without making a failed admin read fatal."""
    try:
        from core.sandbox import get_paths

        active_id = json.loads(
            get_paths().active_prompt_assets().read_text(encoding="utf-8")
        ).get("active_character")
        if isinstance(active_id, str) and active_id:
            return safe_character_id(active_id)
    except CharacterIdError:
        raise
    except Exception as exc:
        logger.debug("[model-routing] unable to read active prompt assets: %s", exc)

    raw = get_config().get("character", {}).get("default")
    if not isinstance(raw, str) or not raw:
        return None
    return _configured_id(raw)


def selected_character_id_or_none() -> str | None:
    """Return the active character id from active_prompt_assets.json, or None if unavailable."""
    try:
        data = json.loads(_get_paths().active_prompt_assets().read_text(encoding="utf-8"))
        cid = data.get("active_character") or ""
        return safe_character_id(cid) if cid else None
    except CharacterIdError:
        raise
    except Exception:
        return None
