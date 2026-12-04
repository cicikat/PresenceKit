"""Scheduler delivery operations; functions resolve compatibility dependencies via loop facade."""
import asyncio
import uuid
import logging
import time
from datetime import datetime, date
from typing import Optional
from core.character_context import selected_character_id_or_none as _active_char_id_or_none
from core.owner_config import configured_owner_id as _owner_id
from core.error_handler import log_error
from core.sandbox import get_paths, safe_user_id

_TRIGGER_OUTLET_REJECTED_KINDS: frozenset[str] = frozenset(
    {"tool", "activity", "plugin", "dream"}
)

async def _send(content: str, behavior: dict | None = None):
    """广播到所有活跃通道。"""
    oid = _owner_id()
    if not oid:
        logger.warning("[scheduler] owner_id 未配置，跳过发送")
        return
    from channels.registry import broadcast
    await broadcast(content, oid, behavior=behavior)

async def _pipeline_send(
    prompt: str,
    search_query: str = "",
    trigger_name: str = "",
    behavior: dict | None = None,
    behavior_factory=None,
    fanout="all",
    output_mode: str = "speak",   # "speak" | "return"
    record_turn: bool = True,
    kind: str = "scheduled",   # stimulus kind — must be in _TRIGGER_OUTLET_ALLOWED_KINDS
    char_id: str | None = None,
    recall_policy: str = "seed",   # C: "seed" | "anchored" | "none" — see fetch_context()
    perceive_event=None,
    pipeline_outcome: dict | None = None,
    write_trigger_stub: bool = True,
) -> Optional[str]:
    """LOW-TRUST STIMULUS / TRIGGER-ONLY REALITY REPLY outlet.

    This function is the compatibility exit for non-migrated scheduler/sensor triggers
    entering the run_llm → record_assistant_turn → fanout path. It is NOT a general
    event bus. Migrated conversational triggers are converted to autonomy signals.
    Only kinds in _TRIGGER_OUTLET_ALLOWED_KINDS ("trigger", "sensor", "scheduled", "wake")
    are accepted; any other kind raises ValueError before touching the LLM pipeline.

    Pipeline 未注入时降级直接发送 prompt 原文并打 warning。
    search_query 指定时用于 fetch_context，否则用 prompt。
    trigger_name 用于优先级判断：高优先级触发器不受活跃窗口限制。
    output_mode="return"：post_process 写记忆，但不调 _send，返回 reply 文本。
    output_mode="speak"（默认）：发送后返回 reply 文本；被策略拦截或失败时返回 None。

    P1 gate：perceive_event 统一入口（Dream Guard + TTL dedup），通过后用 conversation_lock
    覆盖 fetch_context → build_prompt → run_llm → record_assistant_turn，并与 owner chat
    串行，避免同 uid 并发 LLM。perceive_event=true 日志标识已通过 gate。
    """
    # Kind guard: reject disallowed / unknown kinds before any work is done.
    _assert_trigger_outlet_kind(kind)

    # Direct scheduler speech is retired.  A migrated trigger may still reach
    # this compatibility surface while old checks are being removed, but it is
    # converted to a durable autonomy fact before any pipeline, gate, or
    # channel work can occur.  Prompt text is deliberately discarded: it is
    # legacy template material, not evidence for a new user-visible message.
    try:
        from core.scheduler.gating import (
            MIGRATED_TRIGGERS,
            MAINTENANCE_ONLY_TRIGGERS,
            canonical_trigger_name,
        )
        trigger_name = canonical_trigger_name(trigger_name)
        migrated = trigger_name in MIGRATED_TRIGGERS
        maintenance_only = trigger_name in MAINTENANCE_ONLY_TRIGGERS
    except Exception:
        migrated = False
        maintenance_only = False
    if maintenance_only:
        # Maintenance workers own their state/artifacts and must never create
        # a visible Reality turn through this compatibility outlet.
        logger.info("[scheduler] maintenance trigger=%s has no speech outlet", trigger_name)
        return None
    if migrated:
        oid = _owner_id()
        resolved_char_id = char_id or _active_char_id_or_none()
        if not oid or not resolved_char_id:
            logger.warning("[scheduler] cannot queue migrated trigger=%s without owner and character", trigger_name)
            return None
        from core.autonomy.signal_adapters import emit_trigger_signal
        priority = 0.9 if trigger_name in _HIGH_PRIORITY_TRIGGERS else 0.2
        queued, status = emit_trigger_signal(
            oid,
            resolved_char_id,
            trigger_name,
            evidence=[{"fact": "legacy_trigger_candidate", "trigger": trigger_name}],
            priority=priority,
            urgency=priority,
        )
        logger.info(
            "[scheduler] migrated trigger=%s queued_autonomy_signal=%s status=%s",
            trigger_name,
            queued,
            status,
        )
        return None

    # R2-C: active-window and DND decisions are authoritative in gating._decide().
    # _pipeline_send is execution-only; it does not re-gate proposer-path winners.
    oid = _owner_id()
    if not oid:
        logger.warning("[scheduler._pipeline_send] owner_id 未配置，跳过")
        return None

    try:
        from core.pipeline_registry import get as _get_pipeline
        _pipeline = _get_pipeline()
        if _pipeline is None:
            logger.warning("[scheduler._pipeline_send] pipeline 未注入，降级直接发送")
            if output_mode != "return":
                fallback_behavior = behavior_factory(prompt) if behavior_factory else behavior
                await _send(prompt, behavior=fallback_behavior)
                return prompt
            return None

        # ── perceive_event gate ───────────────────────────────────────────────
        # Dream Guard (fail-closed) + TTL dedup: same trigger within 60s → DUPLICATE.
        # Payload uses only trigger_name so the hash is stable across calls in the
        # same time bucket.  correlation_id is logged for tracing but not hashed.
        import uuid as _uuid
        correlation_id = str(_uuid.uuid4())
        resolved_char_id = char_id or _active_char_id_or_none()

        from core.perceive_event import PerceiveEvent, receive_perceive_event, PerceiveStatus
        pe_event = perceive_event or PerceiveEvent(
            source="scheduler",
            uid=oid,
            channel="system",
            kind=kind,
            char_id=resolved_char_id,
            payload={"trigger_name": trigger_name},
        )
        pe_result = await receive_perceive_event(pe_event)
        if pipeline_outcome is not None:
            pipeline_outcome["perceive_status"] = pe_result.status.value
            pipeline_outcome["event_id"] = pe_result.event_id
            pipeline_outcome["dedupe_key"] = pe_result.dedupe_key
        if pe_result.status != PerceiveStatus.ACCEPTED:
            logger.info(
                "[scheduler._pipeline_send] gate=%s trigger=%s uid=%s char_id=%s "
                "correlation_id=%s dedupe_key=%s",
                pe_result.status, trigger_name, oid, resolved_char_id,
                correlation_id, pe_result.dedupe_key,
            )
            return None

        logger.info(
            "[scheduler._pipeline_send] perceive_event=true trigger=%s uid=%s char_id=%s "
            "correlation_id=%s event_id=%s",
            trigger_name, oid, resolved_char_id, correlation_id, pe_result.event_id,
        )

        # Audit extras: threaded into record_assistant_turn → post_process → capture_turn
        # → _write_trigger_audit_log so the audit record carries tracing provenance.
        _audit_extras: dict = {
            "event_id": pe_result.event_id,
            "dedupe_key": pe_result.dedupe_key,
            "gate_result": pe_result.status,
            "dream_guard_status": "ALLOW",
            "source": pe_event.source,
            "kind": "stimulus",
            "trust": pe_event.trust,
            "did_generate_reply": True,
        }
        _external_audit = pe_event.payload.get("wake_bridge_audit")
        if isinstance(_external_audit, dict):
            _audit_extras.update({
                key: str(_external_audit[key])[:128]
                for key in ("provider", "external_id_hash", "raw_hash")
                if _external_audit.get(key)
            })

        from core.scheduler.triggers.birthday import _is_birthday_period
        if _is_birthday_period():
            prompt = prompt + "\n（今天是她的生日，4月24日）"
        # ── N1: turn-level scope freeze ──────────────────────────────────────
        # Resolve active character exactly once per trigger turn; fetch_context /
        # build_prompt / post_process all consume this frozen scope so a mid-turn
        # character switch cannot split reads and writes across two characters.
        try:
            if resolved_char_id:
                from core.memory.scope import MemoryScope
                _frozen_scope = MemoryScope.reality_scope(oid, resolved_char_id)
            else:
                _frozen_scope = _pipeline.character_state.reality_scope(oid)
        except (ValueError, RuntimeError) as _scope_err:
            logger.error(
                "[scheduler._pipeline_send] scope freeze 失败，本次触发中止 trigger=%s: %s",
                trigger_name, _scope_err,
            )
            return None

        # ── conversation_lock: fetch_context → build_prompt → run_llm → record ──
        # bypass_gate=True because we already hold conversation_lock here.
        from core.conversation_gate import conversation_lock as _conv_lock
        async with _conv_lock(oid):
            context = await _pipeline.context.fetch(
                oid, search_query or prompt, frozen_scope=_frozen_scope,
                recall_policy=recall_policy, query_free_fallback=True,
            )
            # Tag this build_prompt() call as proactive so prompt_capture records
            # the trigger origin, seed prompt, and search query alongside the layers.
            try:
                from core.observe.prompt_capture import set_capture_origin as _set_capture_origin
                _set_capture_origin({
                    "origin": "proactive",
                    "trigger_name": trigger_name,
                    "seed_prompt": prompt,
                    "search_query": search_query or "",
                    "recall_policy": recall_policy,
                })
            except Exception:
                pass
            messages, _ = _pipeline.build_prompt(
                oid, prompt, context, char_id=_frozen_scope.character_id
            )
            reply = await _pipeline.generation.run_llm(
                messages, is_proactive=True, char_id=_frozen_scope.character_id,
            )
            if reply:
                try:
                    from core.observe.prompt_capture import update_llm_output as _upd_prompt_out
                    _upd_prompt_out(oid, reply)
                except Exception:
                    pass
                # 在 assistant 回复落盘前写一条最低权重的 user stub，
                # 让后续轮次的 LLM 有上下文锚点（"角色上次是因为 X 主动说话的"）。
                # _source="trigger_stub" 使 _score_turn_group 对其评 0 分，远场不占位。
                if write_trigger_stub:
                    try:
                        from core.memory import short_term as _st_stub
                        _stub_char = _frozen_scope.character_id if _frozen_scope else None
                        if _stub_char:
                            _stub_content = f"[触发: {trigger_name}]" if trigger_name else "[系统触发]"
                            _st_stub.append(oid, "user", _stub_content, char_id=_stub_char, source="trigger_stub")
                    except Exception as _stub_err:
                        logger.warning("[scheduler._pipeline_send] stub write failed: %s", _stub_err)

                turn_result = None
                if record_turn:
                    from core.turn_sink import TurnSource, record_assistant_turn
                    from core.write_envelope import stamp_sensor, stamp_trigger
                    if trigger_name == "sensor_aware":
                        source = TurnSource.SENSOR
                        _envelope = stamp_sensor()
                    elif trigger_name in ("hr_high", "hr_critical", "sleep_end"):
                        source = TurnSource.WATCH
                        _envelope = stamp_sensor()
                    else:
                        source = TurnSource.TRIGGER
                        _envelope = stamp_trigger()
                    resolved_behavior = behavior_factory(reply) if behavior_factory else behavior
                    turn_result = await record_assistant_turn(
                        assistant_text=reply,
                        uid=oid,
                        source=source,
                        trigger_name=trigger_name or "scheduler",
                        fanout=[] if output_mode == "return" else fanout,
                        payload={"behavior": resolved_behavior} if resolved_behavior else None,
                        bypass_gate=True,  # already inside conversation_lock
                        effects=_pipeline.effects,
                        envelope=_envelope,
                        audit_extras=_audit_extras,
                        frozen_scope=_frozen_scope,
                        event_context=getattr(pe_result, "context", None),
                    )
                if output_mode == "return":
                    return reply
                if turn_result and turn_result.fanout_failures:
                    logger.warning(
                        "[scheduler._pipeline_send] fanout 部分失败: %s",
                        turn_result.fanout_failures,
                    )
                if pipeline_outcome is not None:
                    pipeline_outcome["sent"] = True
                return reply
            else:
                logger.warning("[scheduler._pipeline_send] LLM 返回空内容")
                if pipeline_outcome is not None:
                    pipeline_outcome["sent"] = False
    except Exception as e:
        log_error("scheduler._pipeline_send", e)
    return None

async def _compose_trigger_reply(
    oid: str,
    char_id: str | None,
    prompt: str,
    *,
    search_query: str = "",
    recall_policy: str = "anchored",
    execute_self: bool = False,
) -> str | None:
    """只生成、不落盘不发送：让角色按 prompt（导演注释）写出一条回复文本。

    与 _pipeline_send 的生成段同构（scope freeze -> conversation_lock ->
    fetch_context -> build_prompt -> run_llm），但不写 trigger stub、不调
    record_assistant_turn、不经 MIGRATED_TRIGGERS 分流与 perceive_event dedupe
    （投递侧 talk_gate 有 correlation 去重）。conversation_lock 不可重入，
    必须在返回前释放，调用方随后的 talk_gate.send 才能再取锁。
    失败或空回复返回 None。
    """
    try:
        from core.pipeline_registry import get as _get_pipeline
        _pipeline = _get_pipeline()
        if _pipeline is None:
            logger.warning("[scheduler._compose_trigger_reply] pipeline 未注入")
            return None
        resolved_char_id = char_id or _active_char_id_or_none()
        try:
            if resolved_char_id:
                from core.memory.scope import MemoryScope
                _frozen_scope = MemoryScope.reality_scope(oid, resolved_char_id)
            else:
                _frozen_scope = _pipeline.character_state.reality_scope(oid)
        except (ValueError, RuntimeError) as _scope_err:
            logger.error("[scheduler._compose_trigger_reply] scope freeze 失败: %s", _scope_err)
            return None
        from core.conversation_gate import conversation_lock as _conv_lock
        async with _conv_lock(oid):
            context = await _pipeline.context.fetch(
                oid, search_query or prompt, frozen_scope=_frozen_scope,
                recall_policy=recall_policy, query_free_fallback=True,
            )
            messages, _ = _pipeline.build_prompt(
                oid, prompt, context, char_id=_frozen_scope.character_id
            )
            if execute_self:
                from core.tool_dispatcher import _TOOL_REGISTRY
                from core.config_loader import get_config
                from core.character_loader import load as load_character
                from core.model_registry import get_model_client
                card = load_character(_frozen_scope.character_id)
                override = (card.presence_ext or {}).get("tool_loop")
                enabled = override == "on" or (
                    override != "off" and get_config().get("tool_loop", {}).get("enabled", False)
                )
                if not enabled or get_model_client("chat", char_id=_frozen_scope.character_id).tool_call_mode != "function_calling":
                    return None
                from core.session_state import SessionState
                allowed = frozenset(
                    name for name, spec in _TOOL_REGISTRY.items()
                    if spec.get("category") == "self"
                    or name in {"start_agent_task", "get_agent_task", "cancel_agent_task"}
                )
                reply = await _pipeline.tools.run(
                    messages, uid=oid, char_id=_frozen_scope.character_id,
                    session_state=SessionState(), is_proactive=True,
                    allowed_tool_names=allowed,
                )
            else:
                reply = await _pipeline.generation.run_llm(
                    messages, is_proactive=True, char_id=_frozen_scope.character_id,
                )
        reply = (reply or "").strip()
        return reply or None
    except Exception as e:
        log_error("scheduler._compose_trigger_reply", e)
        return None
