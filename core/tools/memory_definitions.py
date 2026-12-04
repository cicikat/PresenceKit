"""Memory tool definitions and invocation adapters.

Domain implementations and trusted invocation bindings have one owner.
"""

import core.tools.activity_records as _domain_core_tools_activity_records
import core.tools.event_tools as _domain_core_tools_event_tools
import core.tools.message_context as _domain_core_tools_message_context

from core.tools.memory_dossiers import get_memory_consolidation_status as _get_memory_consolidation_status_wrapper
from core import quote_notebook as _quote_notebook
from core.food_memory import read_food_preferences as _read_food_preferences
from core.tools.memory_dossiers import read_memory_dossier as _read_memory_dossier_wrapper
from core.tools.memory_dossiers import request_memory_consolidation as _request_memory_consolidation_wrapper
from core.tool_runtime.policy import _require_memory_read_scope
from core.tools.memory_dossiers import search_dossier_events as _search_dossier_events_wrapper
from core.tools.memory_dossiers import search_memory_dossiers as _search_memory_dossiers_wrapper
from core import tool_result_pins as _tool_result_pins
from core.tools.memory_dossiers import update_memory_dossier as _update_memory_dossier_wrapper
from core import character_name_provider
from core import config_loader
import json
import logging
logger = logging.getLogger("core.tool_dispatcher")


async def _read_diary_wrapper(user_id: str, date: str = "", *, char_id: str) -> str:
    from core.tools.character_recall import read_character_diary_for_user
    return await read_character_diary_for_user(user_id, char_id, date_str=date)


async def _backfill_diary_wrapper(user_id: str, date: str = "", *, char_id: str) -> str:
    from core.tools.diary_backfill import backfill_diary
    return await backfill_diary(user_id, char_id, date)


def _backfill_diary_principal_allowed(user_id, char_id, autonomy=False):
    owner_id = str(config_loader.get_config().get("scheduler", {}).get("owner_id") or "")
    return bool(not autonomy and owner_id and str(user_id) == owner_id)


def _hds_heart_rate_enabled() -> bool:
    from core.hds_local import character_read_enabled
    return bool(character_read_enabled())


async def _read_watch_wrapper(user_id: str, query: str = "", *, char_id: str) -> str:
    from core.tools.watch_tool import read_watch_for_user
    return read_watch_for_user(user_id, query, char_id=char_id)


async def _read_hds_heart_rate_wrapper(user_id: str, *, char_id: str) -> str:
    from core.hds_local import read_status
    return json.dumps(read_status(user_id, char_id=char_id), ensure_ascii=False)


async def _search_diary_wrapper(
    user_id: str, query: str = "", date: str = "", *, char_id: str,
) -> str:
    from core.tools.character_recall import search_character_diary_for_user
    return await search_character_diary_for_user(user_id, char_id, query, date_str=date)


async def _search_documents_wrapper(user_id: str, query: str = "", media_type: str = "", *, char_id: str):
    from core.tools.character_recall import search_documents_for_user
    return await search_documents_for_user(user_id, char_id, query, media_type)


async def _read_document_wrapper(user_id: str, document_id: str, offset: int = 0, mode: str = "context", query: str = "", limit: int = 6000, *, char_id: str):
    from core.tools.character_recall import read_document_for_user
    return await read_document_for_user(user_id, char_id, document_id, offset, mode=mode, query=query, limit=limit)


async def _search_character_notes_wrapper(user_id: str, query: str = "", *, char_id: str) -> str:
    from core.tools.character_recall import search_character_notes_for_user
    return await search_character_notes_for_user(user_id, char_id, query)


async def _read_document_notes_wrapper(user_id: str, *, char_id: str, **kwargs):
    from core.document_notes import read_for_user
    return await read_for_user(user_id, char_id=char_id, **kwargs)


async def _write_document_note_wrapper(user_id: str, *, char_id: str, **kwargs):
    from core.document_notes import write_for_user
    return await write_for_user(user_id, char_id=char_id, **kwargs)


async def _get_profile_wrapper(user_id: str, *, char_id: str) -> str:
    """召回用户画像。"""
    from core.memory import user_profile
    from core.memory.scope import MemoryScope
    from core.memory.temporal_facts import project
    stored_profile = user_profile.load(user_id, char_id=char_id)
    state = project(MemoryScope.reality_scope(user_id, char_id), stored_profile)
    profile = state["profile"]
    if not stored_profile and not state["_temporal_fact_decisions"]:
        return "暂无用户画像"
    parts = []
    if profile.get("nickname"):
        parts.append(f"称呼：{profile['nickname']}")
    if profile.get("location"):
        parts.append(f"位置：{profile['location']}")
    if profile.get("occupation"):
        parts.append(f"职业：{profile['occupation']}")
    parts.extend("当前事实：" + row["value"] for row in profile.get("_temporal_current", []))
    facts = profile.get("important_facts", [])
    if facts:
        parts.append("已知信息：" + "；".join(str(f) for f in facts[:10]))
    return "\n".join(parts) if parts else "暂无详细信息"


async def _get_episodic_wrapper(user_id: str, topic: str = "", *, char_id: str) -> str:
    """召回情景记忆。"""
    from core.memory.episodic_memory import retrieve, format_for_prompt
    # M4：查询不再顺手给被查到的记忆加强度（allow_strengthen=False）
    memories = retrieve(user_id=user_id, topic=topic, top_k=3, char_id=char_id, allow_strengthen=False)
    if not memories:
        return "暂无相关记忆"
    from core.memory import user_profile
    from core.memory.scope import MemoryScope
    from core.memory.temporal_facts import project
    text = format_for_prompt(memories, char_name=character_name_provider.get_char_name(char_id))
    return project(MemoryScope.reality_scope(user_id, char_id), user_profile.load(user_id, char_id=char_id),
                   {"episodic_result": text})["episodic_result"]


async def _read_long_user_message_wrapper(user_id: str, sequence: int, offset: int = 0,
                                          *, char_id: str) -> str:
    from core.memory.short_term import read_long_user_message
    return read_long_user_message(user_id, sequence, offset=offset, char_id=char_id)


async def _revise_memory_wrapper(user_id: str, episode_id: str, correction: str, *, char_id: str) -> str:
    from core.memory.episodic_memory import revise_episode
    correction_id = revise_episode(user_id, episode_id, correction, char_id=char_id)
    if not correction_id:
        return "没有找到可更正的那条记忆，或更正内容为空。"
    return f"已更正那段记忆：原条目已降级，补充了新的更正记录（{correction_id}）。"


async def _forget_episodic_wrapper(
    user_id: str,
    episode_id: str = "",
    topic: str = "",
    *,
    char_id: str,
) -> str:
    from core.memory.episodic_memory import forget_episodes

    episode_id = str(episode_id or "").strip()
    topic = str(topic or "").strip()
    if not episode_id and not topic:
        return "请提供要遗忘的 episode_id，或一个具体 topic。"
    forgotten = forget_episodes(
        user_id,
        episode_id=episode_id,
        topic=topic,
        char_id=char_id,
        origin={"source": "assistant_tool", "tool": "forget_episodic"},
    )
    if not forgotten:
        return "没有找到需要遗忘的情景记忆。"
    return f"已将 {len(forgotten)} 条情景记忆降级为不再主动召回的归档。"


async def _clear_midterm_wrapper(user_id: str, *, char_id: str) -> str:
    from core.memory.mid_term import clear

    removed = clear(
        user_id,
        char_id=char_id,
        origin={"source": "assistant_tool", "tool": "clear_midterm"},
    )
    return f"已清空当前 {removed} 条中期记忆。" if removed else "当前没有可清空的中期记忆。"


async def _revise_user_profile_wrapper(user_id: str, field: str, correction: str, *, char_id: str) -> str:
    from core.memory.user_identity import overwrite_dimension
    ok = await overwrite_dimension(
        user_id, field, correction, char_id=char_id,
        trigger_signal="user_profile_correction",
        origin={"source": "assistant_tool", "tool": "revise_user_profile"},
    )
    return "已更新用户画像中的这一项。" if ok else "这个画像字段不存在或内容无效，未能更新。"


async def _exit_yandere_wrapper(*, user_id: str, char_id: str) -> str:
    from core.deployment_capabilities import is_remote_server
    if is_remote_server():
        return "disabled_remote_server_local_capability"
    import json
    from pathlib import Path
    from core import config_loader
    emerald_path = config_loader.get_config().get("emerald_desktop", {}).get("path", "")
    if not emerald_path:
        logger.warning("[exit_yandere] config.yaml 未配置 emerald_desktop.path，跳过")
        return "未配置旧 Emerald-desktop 路径"
    signal_file = Path(emerald_path) / "data" / "yandere_exit.signal"
    signal_file.parent.mkdir(parents=True, exist_ok=True)
    signal_file.write_text(json.dumps({"exit": True}), encoding="utf-8")
    return f"{character_name_provider.get_char_name(char_id)}平静下来了"


async def _invoke_read_document_notes(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    is_group = call.is_group
    owner_id = str(config_loader.get_config().get("scheduler", {}).get("owner_id") or "")
    if is_group or not owner_id or str(user_id) != owner_id:
        raise ValueError('document notes are owner-private only')
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_read_life_records(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    is_group = call.is_group
    if is_group:
        raise ValueError('owner memory tools are unavailable in group sessions')
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_get_profile(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_update_memory_dossier(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_backfill_diary(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_read_diary(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_get_listening_state(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_pin_character_image_reference(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    origin = call.origin
    is_group = call.is_group
    pin_reference_hashes = call.pin_reference_hashes
    digest = tool_args.get("sha256")
    if (origin != "assistant_loop" or is_group or not isinstance(digest, str)
            or digest not in pin_reference_hashes):
        raise ValueError("只能固定本轮私聊收到的图片。")
    result = await func(digest, user_id=user_id, char_id=char_id)

    return result


async def _invoke_read_hds_heart_rate(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_read_watch(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    _require_memory_read_scope(user_id, char_id)
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


async def _invoke_revise_memory(call):
    func = call.func
    tool_args = call.tool_args
    user_id = call.user_id
    char_id = call.char_id
    result = await func(user_id=user_id, char_id=char_id, **tool_args)

    return result


def register_tools(registry):
    from core.tools.memory_tool_definitions import register_tools as _register_memory_tools
    return _register_memory_tools(registry)


INVOCATION_ADAPTERS = {
    **dict.fromkeys(('read_document_notes', 'write_document_note'), _invoke_read_document_notes),
    **dict.fromkeys(('read_life_records', 'read_food_preferences', 'read_message_context', 'pin_tool_result', 'unpin_tool_result', 'list_tool_result_pins', 'save_quote', 'search_quotes', 'read_quote', 'write_quote_note', 'reread_image'), _invoke_read_life_records),
    **dict.fromkeys(('get_profile', 'get_episodic', 'read_long_user_message', 'search_memory_dossiers', 'read_memory_dossier', 'search_dossier_events', 'get_memory_consolidation_status', 'search_documents', 'read_document', 'search_character_notes', 'search_events', 'expand_event_window', 'get_related_events'), _invoke_get_profile),
    **dict.fromkeys(('update_memory_dossier', 'request_memory_consolidation'), _invoke_update_memory_dossier),
    **dict.fromkeys(('backfill_diary',), _invoke_backfill_diary),
    **dict.fromkeys(('read_diary', 'search_diary'), _invoke_read_diary),
    **dict.fromkeys(('get_listening_state', 'get_listening_queue', 'get_listening_history', 'get_track_note', 'write_track_note', 'choose_next_track', 'get_ambient_state'), _invoke_get_listening_state),
    **dict.fromkeys(('pin_character_image_reference',), _invoke_pin_character_image_reference),
    **dict.fromkeys(('read_hds_heart_rate',), _invoke_read_hds_heart_rate),
    **dict.fromkeys(('read_watch',), _invoke_read_watch),
    **dict.fromkeys(('revise_memory', 'forget_episodic', 'clear_midterm', 'revise_user_profile', 'phone_control_start', 'exit_yandere'), _invoke_revise_memory),
}


def register_invokers(registry):
    for name, adapter in INVOCATION_ADAPTERS.items():
        registry[name]["invoke"] = adapter
