"""Offline T6 migration. Explicit files only; dry-run by default, CAS on apply.

Private reports/backups belong outside tracked files. Run from the repository root.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml
from core.tool_exposure import _DEFAULTS, validate_character, validate_config


def expand(categories):
    if not isinstance(categories, list) or any(not isinstance(v, str) or not v.strip() for v in categories):
        raise ValueError("categories must be a list of non-empty strings")
    result = list(dict.fromkeys(v.strip() for v in categories))
    if "info" in result:
        result += [v for v in ("self", "schedule", "life", "qzone") if v not in result]
    return result


def convert(document: dict, kind: str) -> dict:
    result = deepcopy(document)
    if kind == "config":
        loop = result.get("tool_loop", {})
        root = result.setdefault("tool_exposure", {})
        for path in ("path_a", "path_c"):
            block = root.setdefault(path, {})
            cats = block.get("categories", loop.get("categories", _DEFAULTS[path]["categories"]) if path == "path_c" else _DEFAULTS[path]["categories"])
            block["categories"] = expand(cats)
            excludes = list(block.get("exclude_tools", []))
            if path == "path_c":
                excludes += loop.get("exclude_tools", [])
            block["exclude_tools"] = list(dict.fromkeys(excludes))
        loop.pop("categories", None)
        loop.pop("exclude_tools", None)
        validate_config(result)
    else:
        # The current loader consumes top-level presence_ext only.
        ext = result.get("presence_ext", {})
        if "tool_categories_path_c" not in ext and "tool_categories" in ext:
            ext["tool_categories_path_c"] = ext["tool_categories"]
        ext.pop("tool_categories", None)
        for key in ("tool_categories_path_a", "tool_categories_path_c"):
            if key in ext:
                ext[key] = expand(ext[key])
        validate_character(ext)
    return result


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def plan(path: Path, kind: str):
    raw = path.read_bytes()
    doc = json.loads(raw.decode("utf-8-sig")) if kind == "card" else yaml.safe_load(raw.decode("utf-8-sig"))
    converted = convert(doc, kind)
    after = raw if converted == doc else (
        json.dumps(converted, ensure_ascii=False, indent=2) + "\n" if kind == "card"
        else yaml.safe_dump(converted, allow_unicode=True, sort_keys=False)
    ).encode("utf-8")
    return raw, after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", action="append", type=Path, default=[])
    parser.add_argument("--card", action="append", type=Path, default=[])
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-dir", type=Path)
    args = parser.parse_args()
    targets = [(p.resolve(), kind) for kind in ("config", "card") for p in getattr(args, kind)]
    if not targets or len({p for p, _ in targets}) != len(targets):
        parser.error("provide unique explicit config/card files")
    plans = [(p, kind, *plan(p, kind)) for p, kind in targets]
    manifest = {"version": 1, "files": [
        {"path": str(p), "kind": kind, "before": digest(raw), "after": digest(after), "changed": raw != after}
        for p, kind, raw, after in plans
    ]}
    if not args.apply:
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    else:
        if not args.backup_dir:
            parser.error("--apply requires --backup-dir")
        if json.loads(args.manifest.read_text(encoding="utf-8")) != manifest:
            raise RuntimeError("manifest mismatch; regenerate after T5/further edits")
        args.backup_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
        # Preserve every original before changing any file. No runtime fallback.
        for index, (p, kind, raw, after) in enumerate(plans):
            (args.backup_dir / str(index)).write_bytes(raw)
        (args.backup_dir / "manifest.json").write_bytes(args.manifest.read_bytes())
        for p, kind, raw, after in plans:
            if p.read_bytes() != raw:
                raise RuntimeError("source changed during apply; inspect backup before retry")
            if raw != after:
                import os
                import stat
                import tempfile
                original_stat = p.stat()
                fd, name = tempfile.mkstemp(dir=p.parent, prefix=".t6-")
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(after)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.chmod(name, stat.S_IMODE(original_stat.st_mode))
                    if hasattr(os, "chown"):
                        os.chown(name, original_stat.st_uid, original_stat.st_gid)
                    if p.read_bytes() != raw:
                        raise RuntimeError("source changed before replace")
                    os.replace(name, p)
                finally:
                    Path(name).unlink(missing_ok=True)
                if digest(p.read_bytes()) != digest(after):
                    raise RuntimeError("post-write checksum mismatch")
    print(json.dumps({"files": len(plans), "changed": sum(raw != after for _, _, raw, after in plans), "applied": args.apply}))


if __name__ == "__main__":
    main()
