"""Authored persona assets and example parsing."""

import logging
import re

from core.error_handler import log_error
from core.prompt_sections import character_description

logger = logging.getLogger("core.prompt_builder")


def _pt(value: str) -> str:
    """经 prompt_builder 门面解析本地化函数，保住门面 ``_pt`` 的 monkeypatch 穿透。"""
    from core import prompt_builder as _facade

    return _facade._pt(value)


def _pc(zh: str, en: str) -> str:
    """经 prompt_builder 门面解析本地化选择函数（同 _pt 的穿透约定）。"""
    from core import prompt_builder as _facade

    return _facade._pc(zh, en)


def _load_style_hint(*, char_id: str) -> str:
    """从observations.jsonl读取行为倾向，返回给author_note的提示词片段。"""
    try:
        import json
        from datetime import datetime as _dt
        from core.sandbox import get_paths
        obs_path = get_paths().observations(char_id=char_id)
        if not obs_path.exists():
            return ""
        lines = obs_path.read_text(encoding="utf-8").strip().splitlines()
        hour = _dt.now().hour
        is_night = hour >= 22 or hour <= 5
        hints = []
        for line in lines:
            item = json.loads(line)
            text = item.get("text", "")
            if is_night and any(w in text for w in ["晚上", "深夜", "脆弱", "情绪"]):
                hints.append(_pt('温柔克制'))
            if any(w in text for w in ["压力", "忙", "累", "焦虑"]):
                hints.append(_pt('轻柔'))
        if not hints:
            return ""
        hint = list(dict.fromkeys(hints))[0]
        return (_pt('此刻回话倾向：') + f'{hint}')
    except Exception:
        return ""



def _load_jailbreak(layer: int | None = None, *, char_id: str | None = None) -> str:
    """
    两套破限存储合并注入，按内容去重：
    1) stems 源：active_prompt_assets.json 的 enabled_jailbreaks 列表，
       按顺序加载 characters/reality/jailbreaks/{stem}.json。
    2) entries 源：characters/reality/jailbreak_entries.json（前端「偏好→世界→破限条目」
       EntryManager 管理的条目）。
    layer 指定时只返回该层的条目，None 时返回所有启用条目。
    保持 layer 0 / 2 / 11 注入顺序不变（由调用方控制）。
    两源内容重复（`content.strip()` 相同）时只注入一次。
    """
    from core.prompt_asset_selection import active_character, for_character
    char_id = char_id or active_character()
    parts: list[str] = []
    seen: set[str] = set()

    # EntryManager is authoritative for an entry it owns, including disabled
    # entries. Otherwise an enabled stem copy can silently undo a UI toggle.
    managed_entries: list[dict] = []
    try:
        import json
        from core.sandbox import get_paths
        entries_path = get_paths().jailbreak_entries(char_id=char_id)
        entries_data = json.loads(entries_path.read_text(encoding="utf-8")) if entries_path.exists() else {"entries": []}
        entries = entries_data.get("entries", [])
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            raise ValueError("invalid managed jailbreak entries")
        managed_entries = entries
    except Exception as e:
        log_error("prompt_builder._load_jailbreak.entries", e)
    managed_ids = {e["id"] for e in managed_entries if isinstance(e.get("id"), str) and e["id"]}

    def _add(content: str) -> None:
        content = content.strip()
        if content and content not in seen:
            seen.add(content)
            parts.append(content)

    try:
        import json
        from core.sandbox import get_paths
        paths = get_paths()

        assets_path = paths.active_prompt_assets()
        assets = for_character(char_id)
        enabled_jailbreaks: list = assets.get("enabled_jailbreaks", [])

        for stem in enabled_jailbreaks:
            from core.authored_asset_resolver import resolve_layered_file
            user_dir, bundled_dir = paths.jailbreak_read_dirs()
            resolved = resolve_layered_file(
                user_dir, bundled_dir, f"{stem}.json", logical_asset="reality_jailbreak"
            )
            if resolved is None:
                logger.warning("[prompt_builder] logical_asset=reality_jailbreak logical_id=%s missing", stem)
                continue
            file_path = resolved.path
            try:
                data = json.loads(file_path.read_text(encoding="utf-8"))
            except Exception as e:
                log_error(f"prompt_builder._load_jailbreak.{stem}", e)
                continue

            for e in data.get("entries", []):
                if e.get("id") and e["id"] in managed_ids:
                    continue
                if not e.get("enabled", True):
                    continue
                if layer is not None and e.get("layer", 0) != layer:
                    continue
                _add(e.get("content", ""))
    except Exception as e:
        log_error("prompt_builder._load_jailbreak.stems", e)

    try:
        import json
        from core.sandbox import get_paths
        for e in managed_entries:
            if not e.get("enabled", True):
                continue
            if layer is not None and e.get("layer", 0) != layer:
                continue
            _add(e.get("content", ""))
    except Exception as e:
        log_error("prompt_builder._load_jailbreak.entries", e)

    return "\n".join(parts)


def _parse_mes_example(mes_example: str, char_name: str) -> list[dict]:
    """
    解析  mes_example 格式为 OpenAI 消息列表。

    支持多段续行：{{user}}:/{{char}}: 开头的行开启新消息，其余行（含空行）
    追加到上一条 buffer，空行保留为 \\n\\n 段落分隔信号供 LLM 识别停顿。

    输入示例：
        <START>
        {{user}}: 你好
        {{char}}: 你好啊！
        第二段回复。
    """
    messages = []
    parts = re.split(r"<START>", mes_example, flags=re.IGNORECASE)
    for part in parts:
        part = part.strip()
        if not part:
            continue
        current_role = None
        current_buf: list[str] = []

        def _flush():
            if current_role and current_buf:
                content = "\n".join(current_buf).strip()
                if content:
                    messages.append({
                        "role": current_role,
                        "content": content,
                        "_layer": "7_mes_example_item",
                    })

        for line in part.split("\n"):
            stripped = line.strip()
            if stripped.startswith("{{user}}:"):
                _flush()
                current_role = "user"
                current_buf = [stripped[len("{{user}}:"):].strip()]
            elif stripped.startswith("{{char}}:"):
                _flush()
                current_role = "assistant"
                current_buf = [stripped[len("{{char}}:"):].strip()]
            else:
                # 续行（含空行）合并到上一条，保留原始 line 使空行成为段落分隔信号
                if current_role is not None:
                    current_buf.append(line)
        _flush()
    return messages
