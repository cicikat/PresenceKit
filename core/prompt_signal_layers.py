"""
Prompt 组装 · 信号、梦境余韵与工具层（原 core/prompt_builder.py 拆分，Phase 2）。

承载健康/传感器信号（层 3.5–3.9）、梦境余韵（层 6f/6g）、陪玩注入、
工具结果与动作痕迹（层 10/10.5/10.6）、反坍缩提示的组装，以及
watch 新鲜度、afterglow、实时感知等辅助函数。行为与拆分前逐字一致。
"""

import logging
import re

from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger("core.prompt_builder")


def _pt(value: str) -> str:
    """经 prompt_builder 门面解析本地化函数，保住门面 ``_pt`` 的 monkeypatch 穿透。"""
    from core import prompt_builder as _facade

    return _facade._pt(value)


def _pc(zh: str, en: str) -> str:
    """经 prompt_builder 门面解析本地化选择函数（同 _pt 的穿透约定）。"""
    from core import prompt_builder as _facade

    return _facade._pc(zh, en)


_WATCH_FRESH_DAYS = 3
_WATCH_TRIGGERS = {
    "topic.energy", "topic.health", "topic.activity", "query.body_state",
}
def _watch_segment_is_fresh(segment_time: str, *, today=None) -> bool:
    """Return whether a watch sleep segment is recent enough for layer 3.6."""
    try:
        from datetime import date
        from core.config_loader import get_config

        if today is None:
            today = date.today()
        raw_days = (get_config().get("watch") or {}).get(
            "fresh_days", _WATCH_FRESH_DAYS
        )
        fresh_days = max(0, int(raw_days))
        segment_date = date.fromisoformat(str(segment_time)[:10])
        age_days = (today - segment_date).days
        return 0 <= age_days <= fresh_days
    except Exception:
        return False





# tone → soft description for afterglow hint (see _format_afterglow_soft_hint)
_AG_TONE_DESC: dict[str, str] = {
    "comfort":  "warm, calm",
    "warm":     "warm, calm",
    "safe":     "warm, calm",
    "trusted":  "warm, calm",
    "calm":     "calm",
    "stress":   "uneasy",
    "fear":     "uneasy",
    "threat":   "uneasy",
}


def _format_dream_afterglow_detail(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> str:
    """Return the active clear/fading dream summary, failing closed."""
    try:
        from core.dream.dream_afterglow import load_afterglow
        return load_afterglow(uid, char_id=char_id)
    except Exception as exc:
        logger.warning("[prompt_builder] dream afterglow detail read failed: %s", exc)
        return ""


def _format_afterglow_soft_hint(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> str:
    """Return a short soft-hint string if a fresh afterglow residue exists, else ''.

    Read-only.  Never raises.  Never writes memory / mood / profile / hidden state.
    Injects only when tone or at least one emotional_tag is in _AG_TONE_DESC (whitelist).
    Returns '' when: residue absent, TTL expired, tone not whitelisted and no whitelisted
    tag found, or any read error.
    """
    try:
        from core.memory.user_hidden_state import read_afterglow_residue
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        residue = read_afterglow_residue(uid, now, char_id=char_id)
        if residue is None:
            return ""
        tone_desc = _AG_TONE_DESC.get(residue.tone, "")
        if not tone_desc:
            # Tone not whitelisted — check tags for any whitelisted entry
            for tag in residue.emotional_tags:
                tone_desc = _AG_TONE_DESC.get(tag, "")
                if tone_desc:
                    break
        if not tone_desc:
            return ""
        return (
            (_pt('[recent_dream_afterglow]\n近期梦境余韵可能轻微影响用户此刻的语气：') + f'{tone_desc}' + '。')
        )
    except Exception as exc:
        logger.warning("[prompt_builder] afterglow soft hint read failed: %s", exc)
        return ""


_REALTIME_ACTIVITY_LABELS: dict[str, str] = {
    "coding": _pt('代码编辑器'),
    "code": _pt('代码编辑器'),
    "browsing": _pt('浏览器'),
    "browser": _pt('浏览器'),
    "gaming": _pt('游戏'),
    "game": _pt('游戏'),
    "video": _pt('视频'),
    "social": _pt('社交'),
    "document": _pt('文档'),
    "work": _pt('工作类应用'),
    "music": _pt('音乐'),
    "creative": _pt('创作类应用'),
    "idle": _pt('空闲'),
}


def _format_realtime_awareness(tags: set[str], *, now: float | None = None) -> str:
    """Build a short ephemeral sensor hint summarizing app/input activity (no window title)."""
    try:
        import time
        from core.memory import realtime_state

        snap = realtime_state.get()
        if snap is None:
            return ""

        current_time = time.time() if now is None else now
        stale_seconds = current_time - float(snap.get("received_at", 0))
        if stale_seconds < 0:
            return ""
        tag_hit = bool(tags & {"query.what_doing", "topic.activity"})
        input_data = snap.get("input", {})
        idle_seconds = int(input_data.get("idle_seconds", 9999))
        if not ((tag_hit and stale_seconds < 300) or (stale_seconds < 180 and idle_seconds < 120)):
            return ""

        parts: list[str] = []
        screen = snap.get("screen") or {}
        activity = _REALTIME_ACTIVITY_LABELS.get(
            str(screen.get("app_label", "")).casefold()
        )
        if activity:
            activity = _pt(activity)
            parts.append((_pt('前台类别为') + f'{activity}'))
        else:
            app = str(snap.get("focus", {}).get("app", "")).strip()
            # Process name is a coarse app summary. Strip path/control-like characters.
            app = re.sub(r"[^0-9A-Za-z._ +()-]", "", app)[:40]
            if app and app.casefold() != "unknown":
                parts.append((_pt('前台应用为 ') + f'{app}'))

        edit_hint = input_data.get("edit_hint")
        if edit_hint in ("typing_long", "editing"):
            parts.append(_pt('输入标记为持续输入或编辑'))
        elif edit_hint == "deleting":
            parts.append(_pt('输入标记为删除'))
        elif idle_seconds >= 120:
            parts.append(_pt('近期未检测到键鼠输入'))
        else:
            # 桌面端目前不发 edit_hint（known-issues）；改由后端内存短历史推导的
            # 定性键鼠频率短语补位（近 5 分钟，纯内存，无裸数字）。
            parts.extend(realtime_state.describe_input_activity(current_time))

        return (_pt('设备上报（接收于') + f'{int(max(0, stale_seconds))}' + _pt('秒前）：')) + "，".join(parts) if parts else ""
    except Exception as exc:
        logger.warning("[prompt_builder] realtime awareness read failed: %s", exc)
        return ""



def build_health_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_id = ctx.user_id
    char_id = ctx.char_id
    _tags = state.tags
    user_name = state.user_name
    _realtime_awareness = state.realtime_awareness
    # 层 3.5：生理期感知（mode=tagged，经期相关话题才注入）
    _period_triggers = {"topic.body", "emotion.physical_discomfort", "query.body_state", "emotion.down", "emotion.indirect"}
    if _tags & _period_triggers:
        try:
            from core.memory.health_state import get_period_info
            from datetime import date as _date, datetime as _datetime
            _period = get_period_info(user_id, char_id=char_id)
            _last = _period.get("last_period_date")
            if _last:
                _days = (_date.today() - _datetime.strptime(_last, "%Y-%m-%d").date()).days
                if 0 <= _days <= 7:
                    messages.append({
                        "role": "system",
                        "content": ('（' + f'{user_name}' + _pt('生理期第') + f'{_days + 1}' + _pt('天，态度更温柔些，不提冰/冷饮/剧烈运动。）')),
                        "_layer": "3.5_period",
                        "_provenance": {
                            "mode": "tagged",
                            "triggers_checked": sorted(_period_triggers),
                            "matched_tags": sorted(_tags & _period_triggers),
                        },
                    })
        except Exception:
            pass

    # 层 3.6：watch数据摘要（mode=tagged，体能/健康/睡眠相关话题才注入）
    if _tags & _WATCH_TRIGGERS:
        try:
            from core.memory.health_state import load as _load_health
            _up = _load_health(user_id, char_id=char_id)
            _segs = [s for s in _up.get("sleep_segments", []) if s.get("duration_minutes", 0) > 0]
            if _segs:
                _last_seg = _segs[-1]
                if not _watch_segment_is_fresh(_last_seg.get("time", "")):
                    raise ValueError("stale or invalid watch sleep segment")
                _dur = int(_last_seg.get("duration_minutes", 0))
                _h, _m = _dur // 60, _dur % 60
                _seg_date = _last_seg["time"][:10]
                _start = _last_seg.get("sleep_start", "")
                _end = _last_seg.get("sleep_end_time", "")
                messages.append({
                    "role": "system",
                    "content": ('（' + f'{user_name}' + _pt('最近一次睡眠：') + f'{_seg_date}' + ' ' + f'{_start}' + '–' + f'{_end}' + _pt('，共') + f'{_h}' + _pt('时') + f'{_m}' + _pt('分。可自然提起。）')),
                    "_layer": "3.6_watch",
                    "_provenance": {
                        "mode": "tagged",
                        "triggers_checked": sorted(_WATCH_TRIGGERS),
                        "matched_tags": sorted(_tags & _WATCH_TRIGGERS),
                    },
                })
        except Exception:
            pass

    # 层 3.7：手机传感器摘要（口袋角色回传）
    try:
        from core.memory.health_state import load as _load_health2
        _up2 = _load_health2(user_id, char_id=char_id)
        _sensor = _up2.get("phone_sensor_today") or {}
        _sensor_date = _sensor.get("date", "")
        try:
            from datetime import date as _date
            _sensor_age = (_date.today() - _date.fromisoformat(str(_sensor_date)[:10])).days
        except Exception:
            _sensor_age = 999
        if _sensor and 0 <= _sensor_age <= 3:
            _s_parts = []
            if _sensor.get("steps") is not None:
                _s_parts.append((f"{_sensor['steps']}" + _pt('步')))
            if _sensor.get("battery") is not None:
                # 只有确定在充电时才加后缀。charging 缺失是"没读到"，
                # 说成"未充电"就是替手机编一件它没说过的事。
                _charging_suffix = _pt('（正在充电）') if _sensor.get("charging") is True else ""
                _s_parts.append((_pt('电量') + f"{_sensor['battery']}" + '%' + f'{_charging_suffix}'))
            elif _sensor.get("charging") is True:
                _s_parts.append(_pt('手机正在充电'))
            if _sensor.get("location"):
                _s_parts.append(_sensor["location"])
            if _s_parts:
                messages.append({
                    "role": "system",
                    "content": ('（' + f'{user_name}' + _pt('的手机数据（') + f'{_sensor_date}' + '）：' + f"{'、'.join(_s_parts)}" + _pt('。自然提，别罗列。）')),
                    "_layer": "3.7_sensor",
                })
    except Exception:
        pass

    # 层 3.9：桌面实时感知（sidecar /sensor/realtime 快照）
    # mode=tagged/fresh：询问在做什么 / 活动相关话题时注入；或快照极新时主动注入。
    # 只注摘要（app / 输入行为），永不注入 visible_text / clickable_text 原文。
    # TTL：tag 触发允许 5 分钟内快照；无 tag 触发要求 3 分钟内且用户活跃。
    # _realtime_awareness 已在层 1.5 前计算，此处直接复用。
    try:
        from core.hds_local import prompt_hint as _heart_rate_hint
        if _heart_rate_message := _heart_rate_hint(user_id, char_id=char_id):
            messages.append(_heart_rate_message)
    except Exception:
        logger.debug("[prompt] heart-rate observation unavailable", exc_info=True)

    if _realtime_awareness:
        messages.append({
            "role": "system",
            "content": ('（' + f'{user_name}' + _pt('的') + f'{_realtime_awareness}' + _pt('。仅为设备观测，不能据此确定实际任务、注意力或内心；短时线索，别当长期事实。）')),
            "_layer": "3.9_screen_awareness",
            "_drop_priority": 25,
            "_provenance": {"mode": "fresh", "source": "realtime_state", "max_age_seconds": 300},
        })


def build_afterglow_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_id = ctx.user_id
    dream_impression_text = ctx.dream_impression_text
    char_id = ctx.char_id
    _format_afterglow_soft_hint = state.format_afterglow_soft_hint
    # 层 6f：梦境余韵（只读，非事实）
    # 0~5h 优先注入逐渐模糊的梦境摘要；摘要层不活跃后才由 residue 软提示接管，
    # 避免同一轮同时注入两种深度的 afterglow。
    _afterglow_detail = _format_dream_afterglow_detail(user_id, char_id=char_id)
    if _afterglow_detail:
        messages.append({
            "role": "system",
            "content": _afterglow_detail,
            "_layer": "6f_dream_afterglow",
            "_drop_priority": 10,
        })
    else:
        _afterglow_hint = _format_afterglow_soft_hint(user_id, char_id=char_id)
        if _afterglow_hint:
            messages.append({
                "role": "system",
                "content": _afterglow_hint,
                "_layer": "dream_afterglow_soft_hint",
                "_drop_priority": 10,
            })

    # 层 6g：梦境印象回流（ambient，非事实框定，最先裁剪）
    # 来自 impression_loader；仅当有未过期印象时注入。
    if dream_impression_text:
        messages.append({
            "role": "system",
            "content": dream_impression_text,
            "_layer": "6g_dream_impression",
            "_drop_priority": 20,
        })


def build_coplay_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    coplay_context_text = ctx.coplay_context_text
    coplay_residue_text = ctx.coplay_residue_text
    coplay_recall_text = ctx.coplay_recall_text
    # 层 coplay_context：陪玩模式 active 时的游戏进度 + 最近动态 + 剧透压制硬约束
    # （Brief 41）。已由 core.coplay.game_state.build_coplay_context_text() 整段
    # 拼好（含 <陪玩状态> 定界标签），active 状态才非空。
    # 内容很小（进度行 + 最近3条动态 + 一句硬约束），_drop_priority 放在 lore 之
    # 后（数字更大→更晚丢），token 预算真正吃紧前基本不会被裁到。
    if coplay_context_text:
        messages.append({
            "role": "system",
            "content": coplay_context_text,
            "_layer": "coplay_context",
            "_drop_priority": 85,
        })

    # 层 coplay_residue_soft_hint：陪玩结束后 4 小时内的软提示（Brief 42）。
    # 与 coplay_context 互斥（调用方保证：只在非 active 时才可能非空）。
    if coplay_residue_text:
        messages.append({
            "role": "system",
            "content": coplay_residue_text,
            "_layer": "coplay_residue_soft_hint",
            "_drop_priority": 12,
        })

    # 层 coplay_recall：聊天里提到玩过的游戏名/别名时，回忆上次游玩摘要
    # （Brief 42，game_log tag 门控注入）。与 coplay_context 互斥。
    if coplay_recall_text:
        messages.append({
            "role": "system",
            "content": coplay_recall_text,
            "_layer": "coplay_recall",
            "_drop_priority": 45,
        })


def build_tool_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    character = ctx.character
    tool_result = ctx.tool_result
    action_trace_entries = ctx.action_trace_entries
    tool_result_status = ctx.tool_result_status
    tool_result_generated_at = ctx.tool_result_generated_at
    tool_call_required = ctx.tool_call_required
    required_tool_names = ctx.required_tool_names
    hardware_jobs_text = ctx.hardware_jobs_text
    # 层 10：本轮工具执行结果（有工具调用时注入）
    # 格式说明：让模型以角色语气自然转述结果，不要暴露"工具"概念
    if tool_result:
        from core.tools.tool_result import to_tool_result, frame_tool_result
        _tr = to_tool_result(tool_result)
        _result_validity = (
            "current_turn" if tool_result_status in (None, "tool_executed")
            else "outcome_unknown" if tool_result_status == "outcome_unknown"
            else "unconfirmed" if tool_result_status in ("discovery", "info", "confirmation_required", "missing_parameters")
            else "execution_failed"
        )
        logger.debug(
            "[tool_result_raw] raw_len=%d safe_len=%d",
            len(_tr.raw_data),
            len(_tr.safe_summary),
        )
        messages.append({
            "role": "system",
            "content": frame_tool_result(
                _tr.safe_summary,
                char_name=character.name,
                generated_at=tool_result_generated_at,
                validity=_result_validity,
            ),
            "_layer": "10_tool_result",
            "_continuity_receipt": getattr(tool_result, 'continuity_receipt', None),
        })

    from core.tool_grounding import (
        grounding_message as _grounding_message,
        grounding_validity_for_status as _grounding_validity_for_status,
    )
    _grounding = _grounding_message(
        required=tool_call_required,
        tool_names=required_tool_names,
        result_validity=_grounding_validity_for_status(tool_result_status, bool(tool_result)),
    )
    if _grounding:
        messages.append(_grounding)

    # 层 10.5：工具动作痕迹（Brief 27 · action_trace）——跨轮"你最近做过的操作"
    # 不进裁剪优先链（够小且时效性强），但带 _layer 供裁剪逻辑感知。
    if action_trace_entries:
        from core.memory import action_trace
        _at_block = action_trace.format_trace_block(
            action_trace_entries, current_tool_result=tool_result,
        )
        if _at_block:
            messages.append({
                "role": "system",
                "content": _at_block,
                "_layer": "10.5_action_trace",
            })

    # 层 10.6：长时硬件动作状态。只接受 jobs 模块生成的系统文本，不接受用户或模型提供的时间。
    if hardware_jobs_text:
        messages.append({
            "role": "system",
            "content": hardware_jobs_text,
            "_layer": "10.6_hardware_jobs",
        })

    # 层 sandbox_status：云沙盒任务轻量状态条（只读，拼装在 sandbox_tasks 内）。
    from core.agent_runtime.sandbox_tasks import format_live_status_hint as _sandbox_hint
    if _sandbox_hint_text := _sandbox_hint(ctx.user_id, char_id=ctx.char_id):
        messages.append({"role": "system", "content": _sandbox_hint_text, "_layer": "sandbox_status", "_drop_priority": 90})
    from core.agent_runtime.self_wake import format_self_wake_hint as _self_wake_hint
    if _self_wake_hint_text := _self_wake_hint(ctx.user_id, char_id=ctx.char_id):
        messages.append({"role": "system", "content": _self_wake_hint_text, "_layer": "self_wake_status", "_drop_priority": 90})


def append_collapse_hints(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_id = ctx.user_id
    history = ctx.history
    char_id = ctx.char_id
    # S3 防字数坍缩 + S4 防分段坍缩（问题54-B）：长度维度 + 分段维度合并进独立的
    # anti_collapse_hint 层，各自维护 per-uid 持久化倒计时（触发后连续 hint_rounds 轮
    # 都注入，不再是"当轮注入下轮就撤"）。长度维度沿用 detect_reply_length_collapse 的
    # 无状态检测算法不变，只是外面套了一层衰减；分段维度的信号采集发生在
    # capture_turn()（用 scrub 前的原始文本，见 core/memory/fixation_pipeline.py），
    # 这里只读取+衰减，两个维度的衰减都在 get_anti_collapse_hint() 里统一处理。
    # 不叠加情感浓度权重——情感浓度高时 LLM 本就会无视纠偏提示，与本提示自然中和，无需额外系数
    try:
        from core.config_loader import get_config as _get_config_ac
        from core.memory.short_term import get_anti_collapse_hint as _get_ac_hint
        _ac_cfg = _get_config_ac().get("anti_collapse", {})
        if "thresholds" in _ac_cfg or "recent_n" in _ac_cfg:
            logger.warning(
                "[anti_collapse] 配置键 thresholds/recent_n 已废弃并被忽略，"
                "请改用 short_max/recent_n_long/recent_n_short"
            )
        if _ac_cfg.get("enabled", True):
            _ac_hint = _get_ac_hint(
                user_id,
                history,
                char_id=char_id,
                short_max=_ac_cfg.get("short_max", 60),
                recent_n_long=_ac_cfg.get("recent_n_long", 4),
                recent_n_short=_ac_cfg.get("recent_n_short", 7),
                hint_rounds=_ac_cfg.get("hint_rounds", 3),
            )
            if _ac_hint:
                logger.debug("[anti_collapse] hint_injected uid=%s char_id=%s", user_id, char_id)
                messages.append({
                    "role": "system",
                    "content": _ac_hint,
                    "_layer": "anti_collapse_hint",
                })
    except Exception:
        pass

    # ACT-2 · 流式路径反坍缩软降级：上一轮流式生成命中句首同质坍缩（S2 同源检测，
    # core.pipeline.Pipeline._check_stream_collapse 写入）时，流式当轮已放行、不可撤回，
    # 只能延到本轮注入纠偏提示；一次性信号，读到即消费清除，不做持久化倒计时。
    try:
        from core.memory.short_term import (
            consume_stream_collapse_signal as _consume_stream_collapse,
            is_filler_prefix as _is_filler_prefix_stream,
        )
        _stream_collapse_prefix = _consume_stream_collapse(user_id, char_id=char_id)
        if _stream_collapse_prefix:
            if _is_filler_prefix_stream(_stream_collapse_prefix):
                _stream_collapse_hint = (
                    _pt('（上一条回复开头是同一个语气词，这次第一个字直接进正文——从动作、称呼或要说的事本身开始。）')
                )
            else:
                _stream_collapse_hint = (
                    (_pt('（上一条回复开头用了「') + f'{_stream_collapse_prefix}' + _pt('」，这次禁止以相同句首开头，自然地换个切入方式。）'))
                )
            messages.append({
                "role": "system",
                "content": _stream_collapse_hint,
                "_layer": "stream_collapse_hint",
                "_drop_priority": 95,
            })
    except Exception:
        pass


