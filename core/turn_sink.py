"""
Unified assistant turn sink.

This module is the single handoff point after Ye Xuan has produced a message:
record critical memory writes, fan out to channels, and leave slow memory work
on the existing post_process queue.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional, Sequence, Union
from uuid import uuid4
from functools import partial

logger = logging.getLogger(__name__)

_IDENTITY_STATS: dict[str, int] = {
    "attempted": 0,
    "persisted_turn_id": 0,
    "generated_transport_id": 0,
    "empty_transport_id": 0,
}


class TurnSource(str, Enum):
    USER_CHAT = "user_chat"
    TRIGGER = "trigger"
    SENSOR = "sensor"
    WATCH = "watch"


FanoutPolicy = Union[str, Sequence[str]]


@dataclass
class TurnResult:
    turn_id: str
    written_to_memory: bool
    fanout_targets: list[str]  # Channels whose send completed without error; not client ACKs.
    fanout_failures: dict[str, str] = field(default_factory=dict)
    post_process_scheduled: bool = False
    emotion: str = "neutral"
    artifacts: list[dict] = field(default_factory=list)
    msg_id: str = ""
    suppression_reason: str = ""


def _validate_inputs(
    assistant_text: str,
    source: TurnSource,
    trigger_name: Optional[str],
    user_text: Optional[str],
    media_refs: Optional[list[dict]] = None,
) -> None:
    if not assistant_text:
        raise ValueError("assistant_text cannot be empty")
    if source == TurnSource.USER_CHAT:
        # Upload captions are optional. Keep the actual empty caption in the
        # ledger, while still rejecting missing input and empty text-only turns.
        if user_text is None or (not user_text and not media_refs):
            raise ValueError("USER_CHAT requires user_text")
        if trigger_name:
            raise ValueError("USER_CHAT must not set trigger_name")
        return
    if not trigger_name:
        raise ValueError(f"{source.value} requires trigger_name")
    if user_text:
        raise ValueError(f"{source.value} must not set user_text")


@asynccontextmanager
async def _maybe_conversation_gate(uid: str, bypass_gate: bool):
    if bypass_gate:
        yield
        return

    from core.conversation_gate import conversation_lock

    async with conversation_lock(uid):
        yield


def _delivery_guard_reason(guard) -> str:
    if guard is None:
        return ""
    try:
        reason=guard()
        return reason if isinstance(reason,str) else "delivery_guard_error"
    except Exception:
        return "delivery_guard_error"


async def _fanout(
    *,
    assistant_text: str,
    uid: str,
    fanout: FanoutPolicy,
    behavior: Optional[dict],
    exclude_origin_channel: Optional[str] = None,
    durable_mobile_mirror: bool = True,
    ws_msg_id: Optional[str] = None,
    turn_id: Optional[str] = None,
    char_id: Optional[str] = None,
    source: Optional[TurnSource] = None,
    artifacts: Optional[list[dict]] = None,
    request_id: Optional[str] = None,
    delivery_guard: Callable[[], str] | None = None,
    delivery_channel: Callable[[str, str, str], bool] | None = None,
) -> tuple[list[str], dict[str, str]]:
    from channels import registry

    targets: list = []
    if fanout in ("all", "broadcast"):
        targets = registry.get_active()
        if exclude_origin_channel:
            targets = [ch for ch in targets if ch.name != exclude_origin_channel]

        _is_proactive = source is not None and source != TurnSource.USER_CHAT

        # Desktop broadcast-once: proactive turns must not fall back to
        # channel_queue.json when desktop WS isn't live. desktop.is_active also
        # returns True off a stale _fallback_active flag (set on any past
        # /desktop/chat request, no TTL — see channels/desktop.py), so a trigger
        # firing hours after the desktop app was last open would otherwise queue
        # to disk and get replayed all at once whenever the app next opens,
        # regardless of elapsed time. Proactive delivery to desktop should only
        # ever be "live once, silent drop if unreachable" — the turn is still
        # captured to memory/history independently of channel fanout.
        if _is_proactive:
            from channels import desktop_ws
            if not desktop_ws.is_connected():
                targets = [ch for ch in targets if getattr(ch, "name", "") != "desktop"]

        # Durable mobile fallback: every turn (USER_CHAT replies included, not just
        # proactive trigger/sensor/watch) must reach the mobile durable queue even
        # when the phone reads as offline (is_active=False / TTL lapsed).
        # mobile.send() only writes to the persistent queue + fires relay signal —
        # safe to call for an offline phone. is_active should gate live poll
        # responses, not whether we bother leaving a message in the queue.
        #
        # Delivery is deliberately independent from live fanout exclusion. A
        # mobile-originated HTTP turn still needs its durable copy if the app is
        # backgrounded before the response arrives; the client reconciles that
        # copy with the HTTP response by the canonical turn id.
        if durable_mobile_mirror:
            mobile_ch = registry.get("mobile")
            already = any(getattr(t, "name", "") == "mobile" for t in targets)
            if mobile_ch is not None and not already:
                targets.append(mobile_ch)
    elif isinstance(fanout, str):
        channel = registry.get(fanout)
        if channel is not None and channel.is_active:
            targets = [channel]
    else:
        for name in fanout:
            channel = registry.get(str(name))
            if channel is not None and channel.is_active:
                targets.append(channel)

    from core.control_markers import strip_control_markers
    from core.response_processor import strip_render_tags as _strip_tags

    # Visible output: strip render/NMP tags only so action descriptions survive
    # for chat texture.  Action descriptions are cleaned on the memory path
    # (memory_text in record_assistant_turn) — not here.
    # Control markers are internal protocol, never user-visible.
    _visible_text = _strip_tags(strip_control_markers(assistant_text))

    from core.client_channels import enabled
    targets = [ch for ch in targets if enabled(ch.name)]
    # Durable delivery must not wait for a live channel's network/action ACK.
    # Keep all other channels' relative ordering and failure accounting intact.
    targets.sort(key=lambda ch: ch.name != "mobile")
    sent_targets: list[str] = []
    failures: dict[str, str] = {}
    for channel in targets:
        name = getattr(channel, "name", channel.__class__.__name__)
        blocked=_delivery_guard_reason(delivery_guard)
        if blocked:
            failures[name]="delivery_guard:"+blocked
            if delivery_channel:delivery_channel(name,"failed",blocked)
            continue
        if delivery_channel and not delivery_channel(name,"attempted","attempted"):
            failures[name]="delivery_guard:delivery_receipt_unavailable"
            continue
        try:
            text_to_send = _visible_text
            send_kwargs = {"behavior": behavior}
            if name == "mobile":
                if source != TurnSource.USER_CHAT and not request_id:
                    send_kwargs["proactive_push"] = True
                from core.response_processor import inline_display_text
                styled = inline_display_text(strip_control_markers(assistant_text))
                if styled != _visible_text:
                    send_kwargs["display_text"] = styled
            if char_id is not None:
                send_kwargs["char_id"] = char_id
            # Desktop, mobile, and device share the canonical turn id so clients
            # can correlate the same assistant turn across transports (device
            # also needs this to match up channel_message with message_segments).
            if ws_msg_id is not None and name in ("desktop", "mobile", "device"):
                send_kwargs["msg_id"] = ws_msg_id
            if request_id and name in ("desktop", "mobile", "device"):
                send_kwargs["request_id"] = request_id
            # Explicit turn binding (chat-ordering Phase A): the real desktop
            # channel forwards it onto channel_message. Other channels (and
            # test doubles registered under the same name) do not accept the
            # kwarg, so only the production DesktopChannel receives it.
            if turn_id and name == "desktop" and channel.__class__.__name__ == "DesktopChannel":
                send_kwargs["turn_id"] = turn_id
            # Artifacts follow the sticker pattern: desktop/mobile only.
            # QQ and device send() do not accept this kwarg.
            if artifacts and name in ("desktop", "mobile"):
                send_kwargs["artifacts"] = artifacts
            await channel.send(text_to_send, uid, **send_kwargs)
            sent_targets.append(name)
            if delivery_channel:delivery_channel(name,"accepted","accepted")
        except asyncio.CancelledError:
            if delivery_channel:delivery_channel(name,"outcome_unknown","cancelled")
            raise
        except Exception as exc:
            failures[name] = str(exc)
            if delivery_channel:
                delivery_channel(name,"failed" if isinstance(exc,(ValueError,TypeError)) else "outcome_unknown","send_failed")
            logger.warning("[turn_sink] fanout failed channel=%s: %s", name, exc)

    if not targets:
        logger.warning("[turn_sink] no active fanout targets for policy=%r", fanout)

    return sent_targets, failures


async def record_assistant_turn(
    *,
    assistant_text: str,
    uid: str,
    source: TurnSource,
    trigger_name: Optional[str] = None,
    user_text: Optional[str] = None,
    fanout: FanoutPolicy = "all",
    payload: Optional[dict] = None,
    bypass_gate: bool = False,
    exclude_origin_channel: Optional[str] = None,
    durable_mobile_mirror: bool = True,
    effects=None,
    envelope=None,
    audit_extras: Optional[dict] = None,
    # QQ metadata is passed to the effect owner (R1-D).
    target_id: str = "",
    is_group: bool = False,
    pending_paths: Optional[list] = None,
    frozen_scope=None,
    char_id: Optional[str] = None,
    web_echo: bool = False,
    dream_injected: bool | None = None,
    shown_cues: tuple[str, ...] = (),
    forced_dream_id: str = "",
    coplay_echo: bool = False,
    loop_executed: bool = False,
    provenance_source: str = "",
    schedule_slow: bool = True,
    event_channel: str = "",
    visible_assistant_text: Optional[str] = None,
    raw_user_text: Optional[str] = None,
    media_refs: Optional[list[dict]] = None,
    reply_context: Optional[dict] = None,
    event_context=None,
    request_id: str = "",
    background_tasks=None,
    delivery_guard: Callable[[], str] | None = None,
    delivery_ready: Callable[[str, str, bool], bool] | None = None,
    delivery_channel: Callable[[str, str, str], bool] | None = None,
) -> TurnResult:
    """
    Record one completed assistant turn and deliver it to the requested channels.

    capture_turn owns disk writes through TurnEffects.capture_critical.
    source is retained here for validation and future audit; current persistence
    encodes non-user sources through trigger_name only.
    envelope 未传时默认零值（fail-closed）。

    Brief 37：只 await capture_critical()（毫秒级本地落盘），fanout 完成后再用
    asyncio.create_task() 调度 run_deferred_effects()（expression / appraisal /
    avatar / profile / slow_queue）——这些都是 LLM/网络往返或非关键写入，绝不能
    堵住 send。返回的 TurnResult.emotion 因此只是 critical 段的占位值
    "neutral"，真实情绪要等 run_deferred_effects 异步跑完才落进 mood_state /
    mid_term，调用方不应假设它反映本轮真实检测结果。

    QQ 路径（R1-D）：传入 target_id / is_group / pending_paths / frozen_scope，
    经由 TurnEffects 透传到 TTS/sticker side effects 和 scope
    freeze 链路。
    fanout=[] 时不执行 channel fanout（QQ visible send 由调用方在 adapter 内独立完成）。
    bypass_gate=True 时跳过 conversation_lock（QQ adapter 已在 conversation_lock 内）。
    loop_executed（Brief 28）：本轮是否走了 tool loop，透传给 post_process_slow。
    """
    from time import time_ns
    turn_ready_ms = time_ns() // 1_000_000
    if frozen_scope is not None:
        if frozen_scope.domain != "reality" or frozen_scope.uid != uid:
            raise ValueError("TurnSink frozen scope must match the Reality owner")
        if char_id is not None and char_id != frozen_scope.character_id:
            raise ValueError("TurnSink character conflicts with frozen scope")
        char_id = frozen_scope.character_id
    if event_context is not None:
        scope = event_context.scope
        if (scope.domain != "reality" or scope.uid != uid
                or (char_id is not None and scope.character_id != char_id)):
            raise ValueError("TurnSink event scope conflicts with turn identity")
    from core.session_scope import mark_request_side_effects_started
    mark_request_side_effects_started()
    from core.write_envelope import WriteEnvelope
    if envelope is None:
        envelope = WriteEnvelope()

    from core.gaming.recall import source_for
    if not provenance_source and (game_source := source_for(uid, char_id)):
        provenance_source = game_source
        coplay_echo = True
    from core.tools.dream_recall import isolated, signal
    if isolated(uid, char_id):
        provenance_source = "dream_echo"
        signal("isolated")
    source = TurnSource(source)
    if dream_injected:
        provenance_source = "dream_echo"
    _validate_inputs(assistant_text, source, trigger_name, user_text, media_refs)
    if effects is None:
        raise RuntimeError("Turn effects must be supplied by the caller")

    memory_input = user_text if source == TurnSource.USER_CHAT else (trigger_name or "")
    capture_trigger = "" if source == TurnSource.USER_CHAT else (trigger_name or "")
    behavior = payload.get("behavior") if payload else None
    from core.tools.chat_artifacts import drain_turn_artifacts
    artifacts = drain_turn_artifacts()
    mirror_artifacts = [card for card in artifacts if not card.get("source_host")]

    # Reality inlet pre-scrub (defense-in-depth): strip render markup then
    # action/narration content before passing to post_process.  This covers all
    # paths going through record_assistant_turn (desktop, scheduler, sensor, watch,
    # and QQ via R1-D).
    # The authoritative final scrub is in capture_turn — do not remove this call,
    # but also do not rely on it as the sole scrub guard.
    # (scrub_reality_output_text is idempotent; double-scrub with capture_turn is safe.)
    from core.control_markers import strip_control_markers
    from core.response_processor import strip_render_tags as _strip_tags
    from core.reality_output_scrubber import scrub_reality_output_text as _scrub
    memory_text = _scrub(_strip_tags(strip_control_markers(assistant_text))) or ""
    from core.response_processor import inline_display_text
    visible_text = inline_display_text(
        strip_control_markers(visible_assistant_text or assistant_text)
    )
    ledger_channel = event_channel or exclude_origin_channel or (
        "scheduler" if source != TurnSource.USER_CHAT else "unknown"
    )
    if event_context is None and char_id:
        # Compatibility adapter for established chat paths that predate the
        # gate. It has an explicit frozen scope and never resolves active role.
        try:
            from core.event_context import EventContext
            import uuid
            event_context = EventContext.from_ingress(
                uid=uid, char_id=char_id, ingress_event_id=str(uuid.uuid4()),
                dedupe_key="legacy-turn", source=source.value, channel=ledger_channel,
                kind="user_message" if source == TurnSource.USER_CHAT else "trigger",
                actor="user" if source == TurnSource.USER_CHAT else "system",
            )
            from core.event_context_observer import record as observe_context
            observe_context(
                stage="adapter", disposition="legacy_context",
                context=event_context, orphan=True,
            )
        except Exception:
            logger.debug("[turn_sink] EventContext compatibility adapter failed", exc_info=True)

    from core.expression_signal import explicit_expression
    audit_extras = {**(audit_extras or {}), "expression_signal": explicit_expression(assistant_text)}
    post_info: dict | None = None
    post_process_scheduled = False
    async with _maybe_conversation_gate(uid, bypass_gate):
        if delivery_guard is not None:
            blocked = _delivery_guard_reason(delivery_guard)
            if blocked:
                return TurnResult(turn_id="", written_to_memory=False,
                    fanout_targets=[], suppression_reason=blocked)
        # Brief 37: send 前只 await 落盘（post_process_critical），不再等
        # 认知评价等 LLM 往返。post_process_slow 在下面 fanout 完成后
        # 才用 create_task 调度，emotion/mood/slow_queue 全挪到 send 之后。
        post_info = await effects.capture_critical(
            uid,
            memory_input,
            memory_text,
            target_id=target_id,
            is_group=is_group,
            pending_paths=pending_paths,
            trigger_name=capture_trigger,
            envelope=envelope,
            audit_extras=audit_extras,
            frozen_scope=frozen_scope,
            web_echo=web_echo,
            coplay_echo=coplay_echo,
            provenance_source=provenance_source,
            event_channel=ledger_channel,
            event_source=source.value,
            **({"dream_injected": dream_injected} if dream_injected is not None else {}),
            visible_reply=visible_text,
            raw_user_text=raw_user_text,
            media_refs=media_refs,
            reply_context=reply_context,
            event_context=event_context,
        )

        if (shown_cues and frozen_scope and source == TurnSource.USER_CHAT and not is_group
                and not trigger_name and envelope.can_write_memory and (post_info or {}).get("critical_written")):
            try:
                from core.memory.rumination import consume_cue
                consume_cue(frozen_scope, shown_cues[0], reason="shown")
            except Exception:
                logger.warning("Rumination cue commit failed")

        if (forced_dream_id and char_id and source == TurnSource.USER_CHAT and not is_group
                and not trigger_name and envelope.can_write_memory and (post_info or {}).get("critical_written")):
            try:
                from core.dream.dream_state import consume_forced_impression_round
                consume_forced_impression_round(uid, reality_owner_turn=True, char_id=char_id,
                                                dream_id=forced_dream_id)
            except Exception:
                logger.warning("Dream impression round commit failed")

    # Canonical transport identity: prefer the persisted turn_id. When critical
    # post-process did not produce one, still mint an opaque id so mobile queue,
    # desktop WS and HTTP replies share a correlator. Do not wait for desktop WS.
    _persisted_turn_id = str((post_info or {}).get("turn_id") or "").strip()
    _ws_msg_id = _persisted_turn_id or uuid4().hex
    if durable_mobile_mirror and fanout in ('all', 'broadcast') and not is_group:
        from core.mobile_delivery_trace import mark
        mark(_ws_msg_id, 'turn_ready', at_ms=turn_ready_ms)
    _record_identity_outcome(persisted=bool(_persisted_turn_id), transport=bool(_ws_msg_id))
    if delivery_ready is not None:
        if not delivery_ready(_persisted_turn_id,_ws_msg_id,bool((post_info or {}).get("critical_written",False))):
            return TurnResult(turn_id=_persisted_turn_id,msg_id=_ws_msg_id,
                written_to_memory=bool((post_info or {}).get("critical_written",False)),
                fanout_targets=[],suppression_reason="delivery_receipt_unavailable")
    if delivery_guard is not None:
        blocked=_delivery_guard_reason(delivery_guard)
        if blocked:
            return TurnResult(turn_id=_persisted_turn_id,msg_id=_ws_msg_id,
                written_to_memory=bool((post_info or {}).get("critical_written",False)),
                fanout_targets=[],suppression_reason=blocked)
    if artifacts and char_id:
        from core.tools.chat_artifacts import link_turn_artifacts
        link_turn_artifacts(_ws_msg_id, artifacts, uid=uid, char_id=char_id)

    # R2 is a projection of this already-completed turn, never another executor.
    # Only main Reality deliveries opt in; activity/dream/private fanout stays out.
    if isinstance(fanout, str) and fanout in ("all", "broadcast") and (
        durable_mobile_mirror and not is_group and char_id and _persisted_turn_id
        and bool((post_info or {}).get("critical_written", False))
        and ledger_channel in {"mobile", "desktop", "qq", "scheduler", "sensor", "watch"}
        and (source != TurnSource.USER_CHAT or ledger_channel in {"mobile", "desktop", "qq"})
    ):
        try:
            from core.mobile_realtime import remember_final, publish
            from core.response_processor import strip_render_tags
            projected = remember_final(
                uid=uid, char_id=char_id, turn_id=_persisted_turn_id,
                content=strip_render_tags(visible_text), display_text=visible_text,
                request_id=request_id, artifacts=mirror_artifacts,
            )
            if projected is not None:
                publish(projected)
        except Exception:
            logger.warning("[turn_sink] mobile final projection failed", exc_info=True)

    targets, failures = await _fanout(
        assistant_text=visible_assistant_text or assistant_text,
        uid=uid,
        fanout=fanout,
        behavior=behavior,
        exclude_origin_channel=exclude_origin_channel,
        durable_mobile_mirror=durable_mobile_mirror,
        ws_msg_id=_ws_msg_id,
        turn_id=_persisted_turn_id or None,
        char_id=char_id,
        source=source,
        artifacts=mirror_artifacts or None,
        request_id=request_id or None,
        delivery_guard=delivery_guard,
        delivery_channel=delivery_channel,
    )

    # Delivery attempts alone are not proof; require a verified reply later.
    if (source == TurnSource.USER_CHAT and not is_group and _persisted_turn_id and char_id
            and (post_info or {}).get("critical_written") and ledger_channel in {"desktop", "mobile", "qq"}
            and not provenance_source and not web_echo and not coplay_echo):
        if ledger_channel in {"desktop", "mobile"} and schedule_slow:
            from core.voice_followup import after_reply
            after_reply(uid, char_id, _persisted_turn_id, delivery_guard)
        from core.agent_runtime import commitments
        if commitments.eligible(uid, char_id):
            await commitments.observe(commitments.on_turn, uid, char_id, _persisted_turn_id,
                                      ledger_channel, raw_user_text or user_text, visible_text, reply_context)

    # Brief 37: send（上面的 fanout）已经完成，慢段（expression / appraisal /
    # slow_queue 入队等）现在才调度，绝不 await——否则又把下一条消息的 send 堵住。
    if post_info is not None and schedule_slow:
        def _schedule_slow(call):
            if background_tasks is not None:
                async def after_send():
                    await call()
                background_tasks.add_task(after_send)
            else:
                asyncio.create_task(call())
        chat_image_batch = next((r.batch for r in media_refs or () if hasattr(r, "batch")), None)
        if (chat_image_batch and chat_image_batch.index_route and post_info.get("critical_written")
                and chat_image_batch.uid == uid and chat_image_batch.char_id == char_id
                and source == TurnSource.USER_CHAT and not is_group and envelope.can_write_memory):
            from core.chat_images import index_after_reply
            _schedule_slow(partial(index_after_reply, chat_image_batch))
        _schedule_slow(
            partial(effects.run_deferred_effects,
                uid,
                memory_input,
                memory_text,
                post_info,
                target_id=target_id,
                is_group=is_group,
                trigger_name=capture_trigger,
                envelope=envelope,
                audit_extras=audit_extras,
                web_echo=web_echo,
                coplay_echo=coplay_echo,
                loop_executed=loop_executed,
                provenance_source=provenance_source,
            )
        )
        post_process_scheduled = True

    # Narrative segments: push a parallel message_segments envelope to UI clients
    # (desktop + device) — but only to the ones actually included in this fanout.
    # Sending segments to a client that never got the corresponding channel_message
    # (e.g. an explicit fanout=[] call or an exclude_origin_channel gap)
    # would push an orphaned message that client can never correlate and consume,
    # violating the single-display-path invariant.
    if "desktop" in targets or "device" in targets:
        try:
            from channels import ui_push
            if ui_push.any_connected():
                # Join with "\n" (NOT " ") so paragraph boundaries survive.  The desktop
                # client splits channel_message content by \n+ into one bubble per
                # paragraph and maps message_segments content onto those bubbles by
                # index.  A space-join collapses a multi-paragraph reply into a single
                # part, so bubble #0's segmentedContent became the WHOLE message while
                # later bubbles kept their raw paragraph — rendering duplicated text
                # that looked like a double-send for multi-paragraph trigger messages.
                from core.control_markers import strip_control_markers
                from core.narrative_parser import build_say_segments
                _segment_source = strip_control_markers(assistant_text)
                _say_content, _say_segs = build_say_segments(_segment_source)
                from core.perform_mapper import enrich_say_segments
                _say_segs = await enrich_say_segments(_segment_source, _say_segs, char_id=char_id)
                segment_kwargs = {"msg_id": _ws_msg_id}
                if char_id is not None:
                    segment_kwargs["char_id"] = char_id
                if request_id:
                    segment_kwargs["request_id"] = request_id
                if _persisted_turn_id:
                    segment_kwargs["turn_id"] = _persisted_turn_id
                from channels import desktop_ws as _dws, device_ws as _dvws
                if "desktop" in targets and _dws.is_connected():
                    await _dws.push_segments(_say_content, _say_segs, **segment_kwargs)
                if "device" in targets and _dvws.is_connected():
                    await _dvws.push_segments(_say_content, _say_segs, **segment_kwargs)
        except Exception:
            logger.debug("[turn_sink] message_segments fanout failed", exc_info=True)

    return TurnResult(
        turn_id=_persisted_turn_id,
        written_to_memory=bool((post_info or {}).get("critical_written", False)),
        fanout_targets=targets,
        fanout_failures=failures,
        post_process_scheduled=post_process_scheduled,
        emotion=(post_info or {}).get("emotion", "neutral"),
        artifacts=artifacts,
        msg_id=_ws_msg_id,
        suppression_reason=next((value.removeprefix("delivery_guard:") for value in failures.values()
            if value.startswith("delivery_guard:")),"") if not targets else "",
    )


def _record_identity_outcome(*, persisted: bool, transport: bool) -> None:
    _IDENTITY_STATS["attempted"] += 1
    if persisted:
        _IDENTITY_STATS["persisted_turn_id"] += 1
    else:
        _IDENTITY_STATS["generated_transport_id"] += 1
    if not transport:
        _IDENTITY_STATS["empty_transport_id"] += 1


def identity_observability() -> dict[str, Any]:
    """Content-free coverage of transport identity minting. Never includes bodies."""
    attempted = int(_IDENTITY_STATS["attempted"])
    persisted = int(_IDENTITY_STATS["persisted_turn_id"])
    generated = int(_IDENTITY_STATS["generated_transport_id"])
    empty = int(_IDENTITY_STATS["empty_transport_id"])
    return {
        "scope": "process",
        "attempted": attempted,
        "persisted_turn_id": persisted,
        "generated_transport_id": generated,
        "empty_transport_id": empty,
        "persisted_coverage": (persisted / attempted) if attempted else None,
        "transport_coverage": ((attempted - empty) / attempted) if attempted else None,
    }


def _reset_identity_observability_for_tests() -> None:
    for key in _IDENTITY_STATS:
        _IDENTITY_STATS[key] = 0
