"""
core/dream/world_loader.py — Dream world package loader.

Each world package lives in characters/dream_worlds/{world_id}/ with:
  ruleset.md     — D2 world ruleset text (shown above D3, below D1)
  mes_example.md — D3 dream mes_example (独立于现实角色卡 mes_example)
  vocab.json     — proprietary terms for depth-defense vocab strip

Used exclusively by dream_prompt.py + distill_impression.py + dream_afterglow.py.
NEVER imported by core/pipeline.py or core/memory/fixation_pipeline.py (I2).

Lorebook:
  match_dream_lore() is a pure function — takes entries list + message + history,
  returns matched content strings. Dream lorebook data stored separately from
  the reality lorebook (characters/reality/lorebook.yaml).
"""

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.authored_asset_resolver import LayeredAsset, resolve_layered_directories
from core.sandbox import get_paths

logger = logging.getLogger(__name__)

_FALLBACK_WORLD = "reality_derived"
_DEFAULT_DIR = "_default"


def _worlds_base() -> Path:
    """Resolve fresh on every call instead of freezing at import time.

    core.sandbox.get_paths() is designed to be re-checked on each use (its whole
    point is that core.sandbox._instance can be swapped per test); caching the
    result in a module-level constant made that swap invisible to this loader
    whenever it was first imported after the swap had already happened.
    """
    return get_paths().dream_worlds_dir()


def _world_layers() -> tuple[Path, Path | None]:
    """Return layered roots, retaining the test seam that patches _worlds_base()."""
    paths = get_paths()
    current = _worlds_base()
    selected = paths.dream_worlds_dir()
    if current != selected:
        return current, None
    return paths.dream_world_read_dirs()


def resolve_dream_worlds() -> list[LayeredAsset]:
    user_dir, bundled_dir = _world_layers()
    return resolve_layered_directories(
        user_dir,
        bundled_dir,
        logical_asset="dream_world",
    )


def resolve_dream_world(world_id: str) -> LayeredAsset | None:
    return next((item for item in resolve_dream_worlds() if item.logical_id == world_id), None)


def cast_options(world_id: str) -> dict:
    """Read only packages whose reviewed manifest still matches the immutable version."""
    if not world_id.startswith("cast_"):
        return {}
    item = resolve_dream_world(world_id)
    if item is None:
        return {}
    try:
        from core.dream.world_cast import Cast, _digest
        raw = json.loads((item.path / "cast.json").read_text(encoding="utf-8"))
        revision = raw.pop("revision")
        if revision != _digest(raw) or world_id != "cast_" + revision[:24]:
            return {}
        plan = Cast.model_validate(raw)
        entries = sorted(plan.entries, key=lambda row: row.order)
        return {**raw, "revision": revision, "rendered": plan.render(),
                "openings": [row.text for row in entries if row.kind == "opening"],
                "traits": [row.model_dump() for row in entries if row.kind == "optional"]}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def discover_worlds() -> list[str]:
    """Return sorted list of available world_ids by scanning characters/dream_worlds/."""
    worlds = [item.logical_id for item in resolve_dream_worlds() if not item.logical_id.startswith("_")]
    return worlds or [_FALLBACK_WORLD]


@dataclass
class WorldPackage:
    world_id: str
    ruleset: str
    mes_example: str
    vocab_terms: list[str] = field(default_factory=list)


def load_world(world_id: str) -> WorldPackage:
    """
    Load a world package from characters/dream_worlds/{world_id}/.
    Falls back to reality_derived if world directory does not exist.
    Falls back to _default/ for missing or empty ruleset, mes_example, vocab.
    """
    if world_id.startswith("cast_"):
        options = cast_options(world_id)
        rules, examples, _ = options.get("rendered", ("", "", []))
        return WorldPackage(world_id, rules, examples)
    item = resolve_dream_world(world_id)
    if item is None:
        logger.warning(
            f"[world_loader] unknown world_id={world_id!r}, "
            f"falling back to {_FALLBACK_WORLD}"
        )
        world_id = _FALLBACK_WORLD
        item = resolve_dream_world(world_id)
    base = item.path if item is not None else _worlds_base() / world_id
    default_item = resolve_dream_world(_DEFAULT_DIR)
    default_base = default_item.path if default_item is not None else base.parent / _DEFAULT_DIR

    ruleset = _read_text_or_none(base / "ruleset.md")
    if ruleset is None:
        logger.info(
            f"[world_loader] fallback world_id={world_id!r} field=ruleset source=_default"
        )
        ruleset = _read_text(default_base / "ruleset.md")

    mes_example = _read_text_or_none(base / "mes_example.md")
    if mes_example is None:
        logger.info(
            f"[world_loader] fallback world_id={world_id!r} field=mes_example source=_default"
        )
        mes_example = _read_text(default_base / "mes_example.md")

    vocab_terms = _read_vocab_or_none(base / "vocab.json")
    if vocab_terms is None:
        logger.info(
            f"[world_loader] fallback world_id={world_id!r} field=vocab source=_default"
        )
        vocab_terms = _read_vocab(default_base / "vocab.json")

    return WorldPackage(
        world_id=world_id,
        ruleset=ruleset,
        mes_example=mes_example,
        vocab_terms=vocab_terms,
    )


def strip_vocab(text: str, world_id: str) -> str:
    """
    Remove world-specific proprietary terms from text.

    Second-layer depth defense —承重墙 (store isolation) is still the primary wall.
    Strips vocabulary terms loaded from the world package's vocab.json.
    """
    if not text:
        return text
    pkg = load_world(world_id)
    result = text
    for term in pkg.vocab_terms:
        if term:
            result = result.replace(term, "")
    return result


def match_dream_lore(
    entries: list[dict[str, Any]],
    user_message: str,
    recent_messages: list[dict[str, Any]] | None = None,
) -> list[str]:
    """
    Pure-function dream lorebook matcher.

    Accepts dream-specific entries (not the reality lorebook) and returns
    matched content strings. Same keyword-matching logic as LoreEngine.match()
    but as a stateless function — no reality state contamination.

    Entry format: {"keywords": [...], "content": "...", "regex": bool (optional)}
    """
    if not entries:
        return []

    from core.dream.world_lore import ReviewedLore
    if isinstance(entries, ReviewedLore):
        return entries.match(user_message, recent_messages)

    scan_parts = [user_message]
    if recent_messages:
        for msg in recent_messages[-5:]:
            c = msg.get("content", "")
            if c:
                scan_parts.append(c)
    full_text = " ".join(scan_parts)
    full_text_lower = full_text.lower()

    matched: list[dict[str, Any]] = []
    seen: set[str] = set()

    for entry in entries:
        content = entry.get("content", "")
        if not content or content in seen:
            continue

        is_regex = entry.get("regex", False)
        hit = False

        for kw in entry.get("keywords", []):
            if is_regex:
                try:
                    if re.search(kw, full_text, re.IGNORECASE):
                        hit = True
                        break
                except re.error:
                    logger.warning(f"[world_loader] invalid regex: {kw!r}")
            else:
                if kw.lower() in full_text_lower:
                    hit = True
                    break

        if hit:
            seen.add(content)
            matched.append({"insertion_order": entry.get("insertion_order", 0), "content": content})

    matched.sort(key=lambda e: e["insertion_order"])
    return [e["content"] for e in matched]


def load_dream_lore_entries(world_id: str) -> list[dict[str, Any]]:
    """
    Load dream-specific lorebook entries for a world.
    Reads characters/dream_worlds/{world_id}/lorebook.yaml.
    Returns empty list when file missing or empty.
    """
    if world_id.startswith("cast_"):
        return cast_options(world_id).get("rendered", ("", "", []))[2]
    item = resolve_dream_world(world_id)
    if item is None:
        world_id = _FALLBACK_WORLD
        item = resolve_dream_world(world_id)
    path = (item.path if item is not None else _worlds_base() / world_id) / "lorebook.yaml"
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict)]
        return []
    except ModuleNotFoundError:
        # YAML not available — fall back to empty
        return []
    except Exception as e:
        logger.debug(f"[world_loader] lorebook load skipped {path}: {e}")
        return []


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except Exception as e:
        logger.warning(f"[world_loader] cannot read {path}: {e}")
        return ""


def _read_text_or_none(path: Path) -> str | None:
    """Returns stripped text, or None if file missing/unreadable/empty after strip."""
    try:
        content = path.read_text(encoding="utf-8").strip()
        return content if content else None
    except Exception:
        return None


def _read_vocab(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(t) for t in data if t]
        return []
    except Exception:
        return []


def _read_vocab_or_none(path: Path) -> list[str] | None:
    """Returns vocab list, or None if file missing or invalid (non-list JSON)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(t) for t in data if t]
        return None
    except Exception:
        return None


BUILTIN_WORLD_LAYERS = frozenset({"reality_derived", "abo", "vampire", "cat", "flower_bud", "custom"})


def valid_world_layer_values() -> frozenset[str]:
    """Built-in worlds plus discovered authored worlds and the reserved default."""
    discovered = frozenset(discover_worlds())
    return BUILTIN_WORLD_LAYERS | discovered | {"_default"}
