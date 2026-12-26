"""Private mystery editions. Previews are short-lived and never enter the scenario catalog."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from core.dream import rpg_store
from core.safe_write import safe_write_json

_ID = re.compile(r"improv_[0-9a-f]{32}")
_DRAFTS: dict[tuple[Path, str], tuple[float, dict]] = {}
_EXPIRY = 600


def _directory(uid, char_id):
    directory = rpg_store.session_dir(uid, "improv_modules", char_id=char_id)
    if directory.is_symlink():
        raise ValueError("模组目录不可用")
    return directory


def _public(script):
    return {"id": script["id"], "title": script["title"], "summary": script["summary"], "version": 1}


def _read(directory, script_id):
    from core.dream.scenario_loader import _validate_script

    if not isinstance(script_id, str) or not _ID.fullmatch(script_id):
        raise ValueError("模组编号无效")
    path = directory / (script_id + ".json")
    try:
        if path.is_symlink() or path.stat().st_size > 512_000:
            raise ValueError
        script = json.loads(path.read_text(encoding="utf-8"))
        if script["id"] != script_id or script["rpg_truth"]["version"] != 1:
            raise ValueError
        _validate_script(script, require_progressable=True)
        _public(script)
    except (KeyError, TypeError, AttributeError, RecursionError, OSError, ValueError):
        raise ValueError("找不到已确认的模组或版本不可用") from None
    return script


def load(uid, char_id, script_id):
    from core.dream.scenario_loader import load_script
    if not _ID.fullmatch(script_id):
        return load_script(script_id)
    return _read(_directory(uid, char_id), script_id)


async def handle(uid, char_id, request):
    from core.dream import rpg_mystery

    if not isinstance(request, dict):
        raise ValueError("请检查即兴开团参数")
    op = request.get("op")
    directory = _directory(uid, char_id)
    now = time.monotonic()
    for key, (expires, _) in list(_DRAFTS.items()):
        if now >= expires:
            _DRAFTS.pop(key, None)
    if op == "list" and len(request) == 1:
        editions = []
        for path in sorted(directory.glob("improv_*.json")):
            try:
                editions.append(_public(_read(directory, path.stem)))
            except ValueError:
                continue
        return {"ok": True, "modules": editions}
    if op == "generate":
        script_id = "improv_" + uuid.uuid4().hex
        script = await rpg_mystery.generate(request, char_id, script_id)
        owned = [key for key in _DRAFTS if key[0] == directory]
        for key in owned[:-7]:
            _DRAFTS.pop(key, None)
        _DRAFTS[directory, script_id] = (time.monotonic() + _EXPIRY, script)
        return {"ok": True, "preview": _public(script)}
    script_id = request.get("id")
    if (op not in ("cancel", "confirm") or set(request) != {"op", "id"}
            or not isinstance(script_id, str) or not _ID.fullmatch(script_id)):
        raise ValueError("无效的草案操作")
    key = (directory, script_id)
    if op == "cancel":
        _DRAFTS.pop(key, None)
        return {"ok": True}
    path = directory / (script_id + ".json")
    if path.exists() or path.is_symlink():
        return {"ok": True, "preview": _public(_read(directory, script_id))}
    if key not in _DRAFTS:
        raise ValueError("草案已取消或过期，请重新生成")
    _, script = _DRAFTS[key]
    if not safe_write_json(path, script, keep_bak=False):
        raise ValueError("模组无法保存，请重试")
    _DRAFTS.pop(key, None)
    return {"ok": True, "preview": _public(script)}
