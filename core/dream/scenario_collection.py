"""Scenario collection v1. Persist only read node IDs and unlocked ending IDs."""
from __future__ import annotations

import hashlib
import json
import re

from core.safe_write import safe_write_json
from core.sandbox import get_paths

_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PUBLIC = ("id", "kind", "title", "text", "art")


def _id(value):
    return isinstance(value, str) and bool(_ID.fullmatch(value))


def _subset(values, allowed):
    return (isinstance(values, list) and len(values) <= len(allowed)
            and all(_id(key) and key in allowed for key in values)
            and len(set(values)) == len(values))


def _revision(script):
    try:
        raw = json.dumps(script, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(raw.encode()).hexdigest()
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid collection script") from exc


def validate(script):
    if "collection" not in script:
        return
    config = script["collection"]
    if (script.get("graph_version") != 1 or not isinstance(config, dict)
            or config.keys() - {"carry", "endings"}):
        raise ValueError("collection requires graph v1 and an endings list")
    endings = config.get("endings")
    if not isinstance(endings, list) or not 1 <= len(endings) <= 64:
        raise ValueError("invalid collection endings")
    nodes = {stage["id"] for stage in script["stages"]}
    seen, rewards = set(), set()
    for i, row in enumerate(endings):
        if (not isinstance(row, dict) or row.keys() - {*_PUBLIC, "requires", "reward"}
                or not _id(row.get("id")) or row["id"] in seen
                or row.get("kind") not in ("normal", "missed", "hidden")
                or row.get("art") not in ("moon", "rain", "dawn")
                or not _subset(row.get("requires", []), nodes)):
            raise ValueError(f"invalid collection.endings[{i}]")
        seen.add(row["id"])
        for field, limit in (("title", 100), ("text", 2000)):
            value = row.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > limit or set("<>") & set(value):
                raise ValueError(f"invalid collection.endings[{i}].{field}")
        if "reward" in row:
            if not _id(row["reward"]):
                raise ValueError(f"invalid collection.endings[{i}].reward")
            rewards.add(row["reward"])
        if i == len(endings) - 1:
            if row["kind"] != "normal" or row.get("requires"):
                raise ValueError("last ending must be an unconditional normal ending")
        elif not row.get("requires"):
            raise ValueError(f"missing collection.endings[{i}].requires")
    if not _subset(config.get("carry", []), rewards):
        raise ValueError("collection.carry must reference authored rewards")
    _revision(script)


def _root(uid, char_id):
    owner = hashlib.sha256(str(uid).encode()).hexdigest()
    return get_paths().dreams_archive_dir(char_id=char_id) / "collections" / owner


def _load(uid, char_id, script):
    if not _id(script["id"]):
        raise ValueError("invalid collection script ID")
    path = _root(uid, char_id) / script["id"] / (_revision(script) + ".json")
    try:
        if path.is_symlink() or path.parent.is_symlink() or path.with_suffix(".json.tmp").is_symlink():
            raise ValueError("invalid collection path")
        data = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return path, {"read": [], "endings": []}
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError("unreadable collection") from exc
    if (not isinstance(data, dict) or data.keys() != {"read", "endings"}
            or not _subset(data["read"], {s["id"] for s in script["stages"]})
            or not _subset(data["endings"], {e["id"] for e in script["collection"]["endings"]})):
        raise ValueError("invalid collection data")
    return path, data


def _public(row):
    return {key: row[key] for key in _PUBLIC}


def _unlocked(script, data):
    by_id = {row["id"]: row for row in script["collection"]["endings"]}
    return [by_id[key] for key in data["endings"]]


def _rewards(rows):
    return list(dict.fromkeys(row["reward"] for row in rows if "reward" in row))


def begin(uid, char_id, script):
    """Capture the read set before the run, so arriving at a node never marks it skippable."""
    if "collection" not in script:
        return {}
    path, data = _load(uid, char_id, script)
    rewards = _rewards(_unlocked(script, data))
    return {"revision": path.stem, "read": data["read"],
            "items": [key for key in script["collection"].get("carry", []) if key in rewards]}


def prepare(uid, state):
    """Called under the existing conversation lock after deterministic stage adjudication."""
    script = state.get("frozen_script") or {}
    if "collection" not in script or state.get("dream_mode") != "scenario":
        return
    path, data = _load(uid, state["char_id"], script)
    run = state.get("collection_run")
    core = state["scenario_core"]
    visited = core.get("visited")
    if (not isinstance(run, dict) or run.get("revision") != path.stem or not visited
            or not _subset(visited, {s["id"] for s in script["stages"]})
            or visited[-1] != core["current_stage_id"]):
        raise ValueError("collection run does not match script")
    completed = core.get("ending_state") == "completed"
    read = visited if completed or core.get("stage_turns", 0) else visited[:-1]
    updated = {"read": list(dict.fromkeys([*data["read"], *read])), "endings": list(data["endings"])}
    if completed:
        ending = next(row for row in script["collection"]["endings"]
                      if all(key in visited for key in row.get("requires", [])))
        if ending["id"] not in updated["endings"]:
            updated["endings"].append(ending["id"])
        run = dict(run, ending_id=ending["id"])
        if "reward" in ending and ending["reward"] not in run["items"]:
            run["items"] = [*run["items"], ending["reward"]]
    state["collection_run"] = run
    return (path, updated) if updated != data else None


def commit(pending):
    if pending:
        path, updated = pending
        return safe_write_json(path, updated, keep_bak=False)
    return True


def validate_run(script, core, run):
    if "collection" not in script:
        if run:
            raise ValueError("unexpected collection")
        return
    endings = script["collection"]["endings"]
    if (run.get("revision") != _revision(script)
            or not _subset(run.get("read"), {s["id"] for s in script["stages"]})
            or not _subset(run.get("items"), set(_rewards(endings)))):
        raise ValueError("incomplete collection save")
    if core.get("ending_state") == "completed":
        ending = next(e for e in endings if set(e.get("requires", [])) <= set(core["visited"]))
        if run.get("ending_id") != ending["id"]:
            raise ValueError("ending mismatch")
    elif "ending_id" in run or not set(run["items"]) <= set(script["collection"].get("carry", [])):
        raise ValueError("unexpected ending or reward")


def graph(state):
    run = state.get("collection_run") or {}
    if not run:
        return {}
    core = state["scenario_core"]
    view = {"read": core["current_stage_id"] in run["read"], "items": list(run["items"])}
    if core.get("ending_state") == "completed":
        for row in state["frozen_script"]["collection"]["endings"]:
            if row["id"] == run.get("ending_id"):
                view["ending"] = _public(row)
                break
    return view


def galleries(uid, char_id):
    """Project unlocked IDs through the published version, never through raw saved fields."""
    from core.dream.scenario_loader import load_script

    result = {}
    try:
        books = list(_root(uid, char_id).iterdir())
    except OSError:
        return result
    for book in books:
        if not _id(book.name) or book.is_symlink():
            continue
        try:
            script = load_script(book.name)
            if script["id"] != book.name or "collection" not in script:
                continue
            _, data = _load(uid, char_id, script)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if data["read"] or data["endings"]:
            unlocked = _unlocked(script, data)
            result[book.name] = {"read": data["read"], "rewards": _rewards(unlocked),
                                 "endings": [_public(row) for row in unlocked]}
    return result
