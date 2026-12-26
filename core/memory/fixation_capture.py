"""
core/memory/fixation_capture.py — fixation 阶段 1：实时捕获与重试（拆分自 fixation_pipeline，行为不变）。
"""

import time
from core.error_handler import log_error
from core.memory.scope import MemoryScope
from core.data_paths import DEFAULT_CHAR_ID
import logging

logger = logging.getLogger("core.memory.fixation_pipeline")


class _FacadeProxy:
    """惰性门面代理：fixation 家族内部互调一律经 fixation_pipeline 门面解析，
    保证 patch 在门面模块上的符号能穿透到每个子模块调用点（与 handler 转发同一契约）。"""

    def __getattr__(self, name):
        from core.memory import fixation_pipeline
        return getattr(fixation_pipeline, name)


_facade = _FacadeProxy()

from core.memory.fixation_state import (_TRIGGER_AUDIT_EXTRA_FIELDS, _forward_audit_extras, _get_scope_from_payload)




# 会话型触发器：主动说给用户听、期待用户回应，其 assistant 正文写入 short_term
# 保留对话连续性。纯维护型触发（episodic_sweep / hidden_state_decay 等）不发言，
# 不调用 capture_turn，无需列出。
CONVERSATIONAL_TRIGGERS: frozenset[str] = frozenset({
    "autonomy",
    # 花园伴生事件（G4：dry/ask 已改落 history 记录，不再主动发消息）
    "garden_bloom", "garden_harvest_expired",
    "garden_handle_gift", "garden_handle_self", "garden_vase_wilted",
    # 时间类问候 / 碎碎念
    "morning_greeting", "night_reminder", "random_message", "weather_alert",
    "daily_journal", "spontaneous_recall",
    # 关心 / 追问
    "period_reminder", "topic_followup", "overflow", "presence_nag",
    # 生日系列
    "birthday_midnight", "birthday_eve", "birthday_afternoon", "birthday_night",
    # 时间节点 / 节日
    "timenode", "festival", "holiday_boost",
    # 备忘录到点提醒
    "reminders",
    # Apple Watch 事件
    "hr_critical", "hr_high", "sleep_end",
    # 传感器主动开口
    "sensor_aware",
    # 出梦 / 来信
    "dream_exit", "letter_writer",
})




def _append_event_ledger(
    *,
    uid: str,
    char_id: str,
    turn_id: str,
    user_msg: str,
    reply: str | None,
    visible_reply: str | None,
    raw_user_text: str | None,
    trigger_name: str,
    channel: str,
    source: str,
    media_refs: list[dict] | None,
    envelope,
    occurred_at: float,
    relation_hints: dict[str, str] | None = None,
    topics: set[str] | None = None,
    event_context=None,
    observer_started_at: float | None = None,
    input_modality: str = "",
    asr_low_confidence: bool = False,
    reply_sidecar: dict | None = None,
) -> dict[str, object]:
    """Best-effort dual-write of message evidence; never affects legacy memory."""
    try:
        from core.memory.event_store import append_event, append_topics

        scope = MemoryScope.reality_scope(uid, char_id)
        if event_context is not None:
            if event_context.scope != scope or event_context.turn_id != turn_id:
                raise ValueError("event_context scope or turn_id mismatch")
        ledger_source = source or str(getattr(getattr(envelope, "source", None), "value", "") or "")
        ledger_channel = channel or ("scheduler" if trigger_name else "unknown")
        common = {
            "turn_id": turn_id,
            "occurred_at": occurred_at,
            "ingested_at": time.time(),
            "realm": "reality",
            "channel": ledger_channel,
            "source": ledger_source,
            "ingress_event_id": str(getattr(event_context, "ingress_event_id", "") or ""),
            "causation_id": str(getattr(event_context, "causation_id", "") or ""),
            "media_refs_json": media_refs or [],
            "redaction_state": "memory_cleaned",
        }
        hints = {str(key): str(value) for key, value in (relation_hints or {}).items() if value}
        records: list[dict] = []
        if not trigger_name:
            raw_text = raw_user_text if raw_user_text is not None else user_msg
            records.append({
                **common,
                "event_id": f"{turn_id}:user",
                # The owner input happened at ingress, before model/tools.
                # Assistant evidence keeps the actual completion timestamp.
                "occurred_at": (event_context.occurred_at if event_context is not None
                                and event_context.occurred_at > 0 else occurred_at),
                "seq": 0,
                "actor": "user",
                "kind": "user_message",
                "raw_payload_json": (
                    {
                        **(
                            {"role": "user", "input_modality": "voice", "asr_low_confidence": bool(asr_low_confidence)}
                            if input_modality == "voice" else {"role": "user"}
                        ),
                        **({"reply_to": reply_sidecar} if reply_sidecar else {}),
                    }
                ),
                "raw_text": raw_text,
                "visible_text": raw_text,
                "memory_text": user_msg,
                # append_event 的正规 hint 通道是顶层 {relation}_event_id
                # 字段；直接传 relation_hints_json dict 会被存成 repr
                # 字符串、解析失败而丢边（既有隐患，本次一并修复）。
                **{
                    f"{key}_event_id": value
                    for key, value in hints.items()
                    if key in {"reply_to", "derived_from", "correction_of", "media_of"}
                },
            })
        if reply is not None:
            visible_text = visible_reply if visible_reply is not None else reply
            records.append({
                **common,
                "event_id": f"{turn_id}:assistant",
                "seq": len(records),
                "actor": "assistant",
                "kind": "trigger_assistant" if trigger_name else "assistant_message",
                "raw_payload_json": {"role": "assistant", "trigger_name": trigger_name},
                "raw_text": visible_text,
                "visible_text": visible_text,
                "memory_text": reply,
                **{
                    f"{key}_event_id": value
                    for key, value in hints.items()
                    if key in {"triggered_by", "derived_from", "correction_of", "media_of"}
                },
            })

        append_results = []
        for record in records:
            result = append_event(scope, record)
            append_results.append(result)
            if result.ok:
                if record["actor"] == "user":
                    try:
                        from core.memory.session_working_memory import (
                            SessionWorkingMemory, MessageRecord, store_for_scope, session_working_memory_settings,
                        )
                        if session_working_memory_settings(char_id=char_id)["enabled"]:
                            SessionWorkingMemory(store_for_scope(scope)).apply_turn(
                                owner_id=uid, character_id=char_id,
                                session_id=f"reality:{uid}:{char_id}",
                                message=MessageRecord(result.event_id, user_msg, ts=record["occurred_at"]),
                                reply_context=reply_sidecar)
                    except Exception:
                        logger.warning("working memory evidence update failed", exc_info=True)
                append_topics(scope, result.event_id, topics or set())
                continue
            try:
                from core.runtime_signal_observability import record as record_signal

                record_signal(
                    category="memory_event_ledger",
                    code="append_failed",
                    status="attention",
                    context={
                        "character": char_id,
                        "realm": "reality",
                        "kind": str(record["kind"]),
                        "error": result.error_code,
                    },
                )
            except Exception:
                pass
            logger.warning(
                "[fixation] event ledger append failed turn_id=%s kind=%s code=%s",
                turn_id,
                record["kind"],
                result.error_code,
            )
        succeeded = sum(1 for result in append_results if result.ok)
        failed_results = [result for result in append_results if not result.ok]
        disposition = (
            "committed" if append_results and succeeded == len(append_results)
            else "partial" if succeeded
            else "failed"
        )
        error_code = failed_results[0].error_code if failed_results else ""
        try:
            from core.event_context_observer import record as observe_context
            observe_context(
                stage="evidence",
                disposition=disposition,
                context=event_context,
                error_code=error_code,
                orphan=event_context is None,
                started_at=observer_started_at,
            )
        except Exception:
            pass
        return {
            "disposition": disposition,
            "attempted": len(append_results),
            "succeeded": succeeded,
            "error_code": error_code,
        }
    except Exception as exc:
        # The evidence ledger is additive in this phase. Its failure must not
        # block short_term, event_log, send, or the slow queue.
        try:
            from core.runtime_signal_observability import record as record_signal

            record_signal(
                category="memory_event_ledger",
                code="append_exception",
                status="attention",
                context={"character": char_id, "realm": "reality"},
            )
        except Exception:
            pass
        logger.warning("[fixation] event ledger dual-write failed: %s", exc)
        try:
            from core.event_context_observer import record as observe_context
            observe_context(
                stage="evidence",
                disposition="failed",
                context=event_context,
                error_code="identity_mismatch" if isinstance(exc, ValueError) else "append_failed",
                orphan=event_context is None,
                started_at=observer_started_at,
            )
        except Exception:
            pass
        return {
            "disposition": "failed", "attempted": 0, "succeeded": 0,
            "error_code": "identity_mismatch" if isinstance(exc, ValueError) else "append_failed",
        }




def capture_turn(
    uid: str,
    user_msg: str,
    reply: str,
    emotion: str = "neutral",
    turn_id: str | None = None,
    trigger_name: str = "",
    envelope=None,
    *,
    char_id: str = DEFAULT_CHAR_ID,
    audit_extras: dict | None = None,
    source: str = "",
    event_channel: str = "",
    event_source: str = "",
    visible_reply: str | None = None,
    raw_user_text: str | None = None,
    media_refs: list[dict] | None = None,
    reply_context: dict | None = None,
    reply_to_event_id: str = "",
    triggered_by_event_id: str = "",
    derived_from_event_id: str = "",
    correction_of_event_id: str = "",
    media_of_event_id: str = "",
    event_context=None,
    observer_started_at: float | None = None,
    occurred_at: float | None = None,
    require_evidence: bool = False,
) -> str:
    """
    生成 turn_id，写 short_term + event_log。
    trigger_name 非空时为 scheduler/sensor/watch 触发路径：
      - 会话型触发（trigger_name in CONVERSATIONAL_TRIGGERS）：写 short_term assistant 行
        保留对话连续性，同时写 event_log + trigger_audit_log。
      - 非会话型触发（系统锚点等）：不写 short_term，只写 event_log + trigger_audit_log。
    P0 trigger boundary rule: trigger 的 user_msg 侧永远不是 history；
    会话型触发的 assistant 正文例外，以维持角色主动开口后的上下文连续性。

    调用约束：必须在 uid_lock 内、detect_emotion 完成后调用。
    envelope 未传时默认零值（fail-closed）。
    char_id 决定写入哪个角色桶，生产路径必须显式传入。
    source 透传给 event_log.append（Brief 79 §1）：本轮携带 web/dream/coplay 回流内容时
    标记来源，供 event_log_salvage 抢救链过滤，堵住外部信息绕过固化隔离重新进入
    important_facts 的通路。
    """
    from core.write_envelope import WriteEnvelope
    if envelope is None:
        envelope = WriteEnvelope()

    from core.memory import short_term, event_log

    # A3：语音输入打标（由 owner 入口经 audit_extras 传入；缺失即非语音）。
    _voice = bool(audit_extras) and audit_extras.get("input_modality") == "voice"
    _voice_low = _voice and bool(audit_extras.get("asr_low_confidence"))
    _voice_kw = {"input_modality": "voice", "asr_low_confidence": _voice_low} if _voice else {}

    ts = time.time() if occurred_at is None else occurred_at
    turn_id = turn_id or f"{uid}_{int(ts * 1000)}"
    from core.conversation_recovery import hidden
    from core.memory.scope import MemoryScope
    if hidden(MemoryScope.reality_scope(str(uid), char_id), turn_id):
        return turn_id

    if event_context is not None:
        expected_scope = MemoryScope.reality_scope(uid, char_id)
        if event_context.scope != expected_scope:
            raise ValueError("event_context scope does not match capture_turn")
        if event_context.turn_id and event_context.turn_id != turn_id:
            raise ValueError("event_context turn_id does not match capture_turn")
        if not event_context.turn_id:
            event_context = event_context.with_turn(turn_id)

    if not envelope.can_write_memory:
        return turn_id

    # 引用回复 sidecar（结构化落盘，正文恒纯净）：由 owner 入口核验后透传，
    # 这里只收敛为契约形状，分别写 short_term 条目与 user_event payload。
    from core.reply_context import reply_sidecar as _to_reply_sidecar
    _reply_sidecar = _to_reply_sidecar(reply_context)

    # Brief 54-B · 分段坍缩信号采集：必须用 scrub 之前的原始 reply——
    # scrub_reality_output_text 按行过滤、_sanitize_assistant_message 在 load() 时才生效，
    # 两者都可能吃掉换行或正文，破坏"是否分段"的判定依据。fail-open，异常不影响主写入路径。
    try:
        from core.memory.short_term import (
            note_segment_collapse_signal,
            DEFAULT_SEGMENT_MIN_LEN as _ac_seg_min_len_default,
            DEFAULT_SEGMENT_RECENT_N as _ac_seg_recent_n_default,
            DEFAULT_HINT_ROUNDS as _ac_hint_rounds_default,
        )
        from core.config_loader import get_config as _get_config_ac
        _ac_cfg = _get_config_ac().get("anti_collapse", {})
        if _ac_cfg.get("enabled", True) and reply:
            note_segment_collapse_signal(
                uid,
                reply,
                char_id=char_id,
                segment_min_len=_ac_cfg.get("segment_min_len", _ac_seg_min_len_default),
                segment_recent_n=_ac_cfg.get("segment_recent_n", _ac_seg_recent_n_default),
                hint_rounds=_ac_cfg.get("hint_rounds", _ac_hint_rounds_default),
            )
    except Exception as e:
        log_error("fixation_pipeline.note_segment_collapse_signal", e)

    # REALITY_MEMORY authority scrub — capture_turn is the final, authoritative scrub
    # point for all REALITY_MEMORY writes (short_term + event_log).  Upstream callers
    # (main.py QQ paths, turn_sink.record_assistant_turn) may have already pre-scrubbed
    # the same text, but this call must be kept: it is the defense-in-depth guard that
    # blocks action/narration from reaching short_term or event_log even when a new
    # reality outlet is added without upstream pre-scrubbing.
    # Invariants: (1) scrub_reality_output_text is idempotent — double-scrub is safe.
    #             (2) Dream output must never reach capture_turn; dream_pipeline does
    #                 not call this function.
    from core.reality_output_scrubber import scrub_reality_output_text as _scrub
    _scrubbed_reply = _scrub(reply)

    # Admit recovery before the first projection write. This bounded execution
    # snapshot is removed on completion and is never a chat retrieval source.
    from core.post_process import slow_queue, memory_outbox
    _repair_id = slow_queue.enqueue("capture_turn_retry", {
        "uid": uid, "char_id": char_id, "scope": MemoryScope.reality_scope(uid, char_id).to_payload(),
        "turn_id": turn_id, "user_content": user_msg, "reply": reply,
        "emotion": emotion, "trigger_name": trigger_name, "source": source,
        "event_channel": event_channel, "event_source": event_source,
        "visible_reply": visible_reply, "raw_user_text": raw_user_text,
        "media_refs": media_refs, "reply_context": _reply_sidecar, "audit_extras": {
            key: value for key, value in (audit_extras or {}).items()
            if key in _TRIGGER_AUDIT_EXTRA_FIELDS or key in {"input_modality", "asr_low_confidence"}
        },
        "event_context": event_context.to_payload() if event_context is not None else None,
        "envelope_source": envelope.source.value, "occurred_at": ts,
    })

    if trigger_name:
        # P0 trigger boundary: non-conversational triggers must NOT enter short_term.
        # Conversational triggers (those that speak to the user and expect a reply)
        # additionally write their assistant reply to short_term so that the next
        # user turn has context.  The forensic audit path is unchanged for all triggers.
        _facade._write_trigger_audit_log(
            uid, turn_id, trigger_name, _scrubbed_reply, emotion, char_id,
            **_facade._forward_audit_extras(audit_extras),
        )
        writes = [
            event_log.append(uid, "assistant", _scrubbed_reply, emotion=emotion, turn_id=turn_id, trigger_name=trigger_name, char_id=char_id, source=source, occurred_at=ts)
            if _scrubbed_reply is not None else True,
        ]
        if (trigger_name in CONVERSATIONAL_TRIGGERS or trigger_name.startswith("activity_comment:")) and _scrubbed_reply is not None:
            writes.append(
                short_term.append(uid, "assistant", _scrubbed_reply, turn_id=turn_id,
                                  **({"source": source} if source in {"dream_echo", "minecraft_echo"} else {}), char_id=char_id)
            )
    else:
        user_ts = event_context.occurred_at if event_context is not None and event_context.occurred_at > 0 else ts
        writes = [
            short_term.append(uid, "user", user_msg, turn_id=turn_id, char_id=char_id,
                              **({"source": source} if source in {"dream_echo", "minecraft_echo"} else {}),
                              occurred_at=user_ts,
                              **({"reply_to": _reply_sidecar} if _reply_sidecar else {}),
                              **_voice_kw),
            short_term.append(uid, "assistant", _scrubbed_reply, turn_id=turn_id,
                                  **({"source": source} if source in {"dream_echo", "minecraft_echo"} else {}), char_id=char_id, occurred_at=ts)
            if _scrubbed_reply is not None else True,
            event_log.append(uid, "user", user_msg, turn_id=turn_id, char_id=char_id, source=source, occurred_at=user_ts, **_voice_kw),
            event_log.append(uid, "assistant", _scrubbed_reply, emotion=emotion, turn_id=turn_id, char_id=char_id, source=source, occurred_at=ts)
            if _scrubbed_reply is not None else True,
        ]

    try:
        from core.tag_rules import get_tags
        _event_topics = set(get_tags(user_msg))
    except Exception:
        _event_topics = set()
    _ledger_result = _facade._append_event_ledger(
        uid=uid,
        char_id=char_id,
        turn_id=turn_id,
        user_msg=user_msg,
        reply=_scrubbed_reply,
        visible_reply=visible_reply,
        raw_user_text=raw_user_text,
        trigger_name=trigger_name,
        channel=event_channel,
        source=source or event_source,
        media_refs=media_refs,
        envelope=envelope,
        occurred_at=ts,
        relation_hints={
            "reply_to": reply_to_event_id or ((_reply_sidecar or {}).get("message_id") or ""),
            "triggered_by": triggered_by_event_id,
            "derived_from": derived_from_event_id,
            "correction_of": correction_of_event_id,
            "media_of": media_of_event_id,
        },
        topics=_event_topics,
        event_context=event_context,
        observer_started_at=observer_started_at,
        input_modality="voice" if _voice else "",
        asr_low_confidence=_voice_low,
        reply_sidecar=_reply_sidecar,
    )
    if not all(writes):
        raise RuntimeError(f"capture_turn 写入不完整: turn_id={turn_id} writes={writes}")
    memory_outbox.record_turn_stage(uid,char_id,turn_id,"critical_written")
    evidence_complete = (
        (not _ledger_result.get("attempted") and not _ledger_result.get("error_code"))
        or _ledger_result.get("disposition") == "committed"
    )
    if require_evidence and not evidence_complete:
        raise RuntimeError("capture_turn evidence projection incomplete")

    # Explicit owner corrections become versioned profile facts without waiting
    # for the periodic summarizer. Never consume assistant/media/isolated text.
    if not trigger_name and source in {"", "user_chat", "qq", "wechat"} and not _voice_low:
        try:
            from core.config_loader import get_config
            from core.write_envelope import SourceType
            if (str(uid) == str(get_config().get("scheduler", {}).get("owner_id", ""))
                    and envelope.source in {SourceType.USER_CHAT, SourceType.QQ, SourceType.WECHAT}):
                from core.memory.temporal_facts import extract, record
                from core.memory.turn_interpretation import interpret_turn, extractable_assertions
                own_text = "\n".join(extractable_assertions(interpret_turn(
                    raw_user_text if raw_user_text is not None else user_msg,
                    source_message_id=f"{turn_id}:user")))
                record(MemoryScope.reality_scope(uid, char_id), extract(
                    own_text,
                    source_id=f"{turn_id}:user",
                    occurred_at=event_context.occurred_at if event_context is not None else ts,
                ))
        except Exception as exc:
            log_error("fixation_pipeline.temporal_facts", exc)

    if not trigger_name and _scrubbed_reply and user_msg:
        from core.conversation_stats import record
        record("chat_round", uid=uid, char_id=char_id,
               event_id=f"round:{uid}:{char_id}:{turn_id}", ts=ts)

    if evidence_complete and _repair_id:
        memory_outbox.record_turn_stage(uid,char_id,turn_id,"evidence_projected" if _ledger_result.get("disposition")=="committed" else "evidence_not_required")
        memory_outbox.finish(_repair_id, succeeded=True)
    return turn_id




async def handler_capture_turn_retry(payload: dict) -> None:
    from core.memory import locks
    from core.write_envelope import WriteEnvelope, SourceType

    scope = _facade._get_scope_from_payload(payload, "handler_capture_turn_retry")
    uid = scope.uid
    char_id = scope.character_id
    # Only authorized captures are admitted; keep the original source. Legacy
    # DLQ payloads without a source retain their INGEST compatibility behavior.
    _env = WriteEnvelope(
        source=SourceType(payload.get("envelope_source") or SourceType.INGEST.value),
        can_write_memory=True,
        can_affect_mood=False,
    )
    event_context = None
    if payload.get("event_context") is not None:
        from core.event_context import EventContext
        event_context = EventContext.from_payload(payload["event_context"])
    async with locks.uid_lock(uid):
        capture_kwargs = {
            "turn_id": payload["turn_id"],
            "trigger_name": payload.get("trigger_name", ""),
            "envelope": _env,
            "char_id": char_id,
        }
        if payload.get("occurred_at") is not None:
            capture_kwargs["occurred_at"] = payload["occurred_at"]
            capture_kwargs["require_evidence"] = True
        if event_context is not None:
            capture_kwargs["event_context"] = event_context
        if payload.get("audit_extras"):
            capture_kwargs["audit_extras"] = payload["audit_extras"]
        for key in ("source", "event_channel", "event_source", "media_refs", "visible_reply", "raw_user_text", "reply_context"):
            if payload.get(key) is not None:
                capture_kwargs[key] = payload[key]
        _facade.capture_turn(
            uid,
            payload["user_content"],
            payload["reply"],
            payload.get("emotion", "neutral"),
            **capture_kwargs,
        )
    from core.conversation_execution import finish_recovered_input
    finish_recovered_input(scope, payload["turn_id"])
    logger.info(f"[fixation] capture_turn retry 完成: {payload['turn_id']}")
