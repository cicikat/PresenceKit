"""Orchestrate a tool-enabled generation turn through existing model and tool adapters."""

import asyncio
import logging
import time

from core.prompt_language import text as _pt
from core.owner_chat.slim_dispatch import prepare_reads
from core.owner_chat.tool_loop_prompt import (
    _voice_reanchor, prepare_loop_messages, without_loop_instructions,
)
from core.tool_activity import display_chain
from core import turn_evidence
from core.llm_turn_route import scoped_tool_turn
from core.owner_chat.tool_loop_relay import resolve_relay_intent
from core.owner_chat.tool_loop_status import execute_with_ephemeral_status
from core.owner_chat.tool_loop_steps import LoopBudget, ToolLoopStepState, run_tool_steps, steps_deadline


logger = logging.getLogger("core.pipeline")
_TOOL_EPHEMERAL_WAITING_AFTER_S = 3.0


class ToolTurnRunner:
    def __init__(self, *, run_llm, run_llm_stream, guard_tool_meta_leak,
                 guard_unverified_claim, anti_collapse_prefix_retry):
        callbacks = (run_llm, run_llm_stream, guard_tool_meta_leak,
                     guard_unverified_claim, anti_collapse_prefix_retry)
        if not all(callable(callback) for callback in callbacks):
            raise TypeError("ToolTurnRunner requires all five generation capabilities")
        self._run_llm = run_llm
        self._run_llm_stream = run_llm_stream
        self._guard_tool_meta_leak = guard_tool_meta_leak
        self._guard_unverified_claim = guard_unverified_claim
        self._anti_collapse_prefix_retry = anti_collapse_prefix_retry
        self._begin_turn_collection = None
        self._bind_tool_turn = None
        self._end_tool_turn = None
        self.waiting_after_s = _TOOL_EPHEMERAL_WAITING_AFTER_S

    def bind_lifecycle(self, *, begin_turn_collection, bind_tool_turn, end_tool_turn):
        """Bind narrow turn hooks after construction without widening core capabilities."""
        self._begin_turn_collection = begin_turn_collection
        self._bind_tool_turn = bind_tool_turn
        self._end_tool_turn = end_tool_turn

    @display_chain
    @scoped_tool_turn
    @turn_evidence.isolated_refs
    async def run(
        self,
        messages: list[dict],
        *,
        uid: str,
        char_id: str,
        session_state,
        is_group: bool = False,
        stream: bool = False,
        is_proactive: bool = False,
        owner_trigger: bool = False,
        exclude_tools: set[str] | None = None,
        tool_event_observer=None,
        stable_owner_prompt_prefix: bool = False,
        authenticated_owner_desktop: bool = False,
        tool_call_required: bool = False,
        required_tool_names: list[str] | set[str] | tuple[str, ...] = (),
        allowed_tool_categories: frozenset[str] | None = None,
        allowed_tool_names: frozenset[str] | None = None,
        media_refs: list[dict] | None = None,
    ):
        """主生成多步调用工具再回答，只在 tool_dispatcher.tool_loop_active(uid) 为真时被调用。

        stream=False 时返回 str；stream=True 时返回 async generator（仅最终答案流式，
        工具决策步骤全程非流式——chat_turn 需要 tools 参数，与 chat_stream 的既有约束冲突）。

        origin 固定传 "assistant_loop"（tool_dispatcher._EXECUTE_ALLOWED_ORIGINS 白名单项）。
        is_proactive: 本次是否 scheduler 主动消息（Brief 32）。
        tool_event_observer: 可选 UI-only 瞬态状态观察者，不进入 turn sink 或任何记忆路径。
        """
        run_llm = self._run_llm
        run_llm_stream = self._run_llm_stream
        guard_tool_meta_leak = self._guard_tool_meta_leak
        guard_unverified_claim = self._guard_unverified_claim
        anti_collapse_prefix_retry = self._anti_collapse_prefix_retry
        waiting_after_s = self.waiting_after_s
        from core import llm_client, thinking
        from core.config_loader import get_config
        from core.error_handler import log_error
        # Owner chat already starts collection; QQ / scheduler Path C still needs it.
        if self._begin_turn_collection is not None:
            self._begin_turn_collection()
        from core.tool_dispatcher import (
            format_mcp_opaque_params_note,
            get_tools_schema,
            get_tool_loop_relay_prompt,
            parse_tail_brace,
            _TOOL_REGISTRY,
            get_loop_direct_tool_names,
            get_loop_context,
        )

        # Brief 82 · 决策 7：本轮最后一条用户消息命中显式重读短语时，放行本轮全部
        # persist 工具已读指纹（多步调用复用同一次探测结果，短语与工具目标同轮）。
        from core.memory.tool_read_log import detect_bypass_intent as _detect_bypass_reread
        _last_user_text = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), ""
        )
        _drinking_invited = self._bind_tool_turn(
            _last_user_text, uid=uid, char_id=char_id, is_group=is_group, is_proactive=is_proactive,
        ) if self._bind_tool_turn is not None else True
        _bypass_read_log = _detect_bypass_reread(
            _last_user_text if isinstance(_last_user_text, str) else ""
        )

        # Brief 32：monologue 注入只做一次（首步前），loop 内逐步复用同一份 loop_msgs，
        # 之后每步的 chat_turn() 不会重复触发（native 路线则每步都在 chat_turn 内部叠加）。
        config = get_config()
        cfg = config.get("tool_loop", {})
        owner_id = str((config.get("scheduler") or {}).get("owner_id") or "")
        from core.input_provenance import current as current_ingress
        ingress = current_ingress()
        admitted = (ingress.source == "owner_channel" if ingress
                    else authenticated_owner_desktop or stable_owner_prompt_prefix)
        eligible = bool(admitted and owner_id and str(uid) == owner_id
                        and not (is_group or is_proactive or owner_trigger)
                        and messages and messages[-1].get("_layer") == "12_user_message"
                        and messages[-1].get("role") == "user")
        refs = turn_evidence.begin(uid, char_id, cfg, eligible=eligible)
        if refs:
            from core.owner_chat.prompt_projection import project
            messages, projection = project(messages, refs)
        elif not (is_group or is_proactive or owner_trigger):
            from core.prompt_history_projection import recent_message_times
            messages = recent_message_times(messages)
        messages = await thinking.maybe_apply(
            messages, call_category="chat", char_id=char_id, is_proactive=is_proactive,
        )

        max_steps = int(cfg.get("max_steps", 5))
        total_timeout_s = float(cfg.get("total_timeout_s", 300))
        # Batch 04 · B2：预算分账与收尾预留（构造细节在 tool_loop_steps）。
        _loop_budget = LoopBudget.from_config(cfg, max_steps)
        _steps_deadline = steps_deadline(total_timeout_s, cfg)
        # All owner channels consume the same explicit Path C exposure.
        from core.tool_exposure import filter_schemas as _filter_exposure, resolve as _resolve_exposure
        _exposure = _resolve_exposure("path_c", char_id=char_id)
        categories = sorted(allowed_tool_categories) if allowed_tool_categories is not None else list(_exposure.categories)
        excluded_tool_names = set(_exposure.exclude_tools)
        excluded_tool_names.update(exclude_tools or ())
        pin_tool = next((name for name, spec in _TOOL_REGISTRY.items()
                         if spec.get("requires_image_refs")), "")
        pin_hashes = frozenset(
            ref["sha256"] for ref in (media_refs or ())
            if isinstance(ref, dict) and ref.get("kind") == "image"
            and isinstance(ref.get("sha256"), str) and ref["sha256"]
        ) if not (is_group or is_proactive) else frozenset()
        if pin_tool and not pin_hashes:
            excluded_tool_names.add(pin_tool)
        direct_tool_names = get_loop_direct_tool_names()
        if is_group or is_proactive:
            excluded_tool_names.update(
                name for name, spec in _TOOL_REGISTRY.items() if spec.get("loop_owner_only")
            )
        if not _drinking_invited:
            excluded_tool_names.add("drink_with_user")

        _raw_tools = get_tools_schema(categories=categories, char_id=char_id, uid=uid)
        tools = [
            t for t in _filter_exposure(_raw_tools, _exposure)
            if (t.get("function") or t).get("name") not in excluded_tool_names
        ]
        if is_group:
            tools = [
                tool for tool in tools
                if _TOOL_REGISTRY.get((tool.get("function") or tool).get("name"), {}).get("allow_in_group", True)
            ]
        caller_allowed_tool_names = allowed_tool_names
        if caller_allowed_tool_names is not None:
            tools = [
                tool for tool in tools
                if (tool.get("function") or tool).get("name") in caller_allowed_tool_names
            ]
        # This internal gateway is not part of the ordinary registry exposure.
        # It is appended only when this character has at least one mutable,
        # currently available user grant.
        self_management_context = None
        try:
            from core.self_management.service import view as _self_management_view
            from core.self_management.policy import can_agent_manage as _can_agent_manage, feature_enabled as _self_management_enabled
            _self_management_state = _self_management_view(uid, char_id) if not _exposure.character_load_failed and _self_management_enabled() else {"capabilities": []}
            _rows = _self_management_state.get("capabilities", [])
            _mutable_rows = [row for row in _rows if _can_agent_manage(uid, char_id, row["capability_id"])[0]]
            _gateway_name = "manage_self_capability"
            _gateway_allowed_by_call = (
                _gateway_name not in excluded_tool_names
                and (
                    caller_allowed_tool_names is None
                    or _gateway_name in caller_allowed_tool_names
                )
            )
            if _mutable_rows and _gateway_allowed_by_call:
                _info = _TOOL_REGISTRY[_gateway_name]
                tools.append({"type": "function", "function": {"name": "manage_self_capability", "description": _info["description"], "parameters": _info["parameters"]}})
                self_management_context = {
                    "revision": _self_management_state.get("revision", 0),
                    "capabilities": [{"id": row["capability_id"], "current": row.get("agent_selected_state"), "effective": row.get("effective"), "effective_value": row.get("effective_value"), "constraints": (row.get("grant") or {}).get("constraints", {})} for row in _mutable_rows],
                }
            if not _exposure.character_load_failed and _self_management_enabled():
                for _read_name in ("list_self_capabilities", "read_self_action_history"):
                    if (_read_name not in excluded_tool_names
                            and (caller_allowed_tool_names is None or _read_name in caller_allowed_tool_names)):
                        _info = _TOOL_REGISTRY[_read_name]
                        tools.append({"type": "function", "function": {
                            "name": _read_name, "description": _info["description"],
                            "parameters": _info["parameters"],
                        }})
        except Exception:
            logger.warning("[pipeline.run_agentic_loop] self-management schema unavailable", exc_info=True)
        # A named tool preset is a final, model-specific *exposure* filter.  It
        # cannot bypass category, per-character, MCP policy, or global
        # execution gates above; it only makes this model receive fewer schemas.
        from core.model_registry import _get_preset_config, _resolve_preset_name
        from core.tool_presets import resolve_tool_allowlist

        model_presets = _get_preset_config()
        chat_preset_name = _resolve_preset_name("chat", char_id=char_id)
        model_preset = model_presets.get("presets", {}).get(chat_preset_name, {})
        preset_allowed_tool_names, applied_tool_preset = resolve_tool_allowlist(cfg, model_preset)
        if preset_allowed_tool_names is not None:
            tools = [
                tool for tool in tools
                # MCP is configured by its own server lifecycle/allowlist.
                # The built-in tool page must not turn currently connected
                # dynamic entries into an incomplete, persistent MCP catalogue.
                if _TOOL_REGISTRY.get((tool.get("function") or tool).get("name", ""), {}).get("category") == "mcp"
                or (tool.get("function") or tool).get("name") in preset_allowed_tool_names
            ]
            logger.info(
                "[pipeline.run_agentic_loop] applied tool preset=%r model_preset=%r exposed=%d",
                applied_tool_preset, chat_preset_name, len(tools),
            )
        from core.tool_discovery import ToolDiscovery, PREFIX as _discovery_prefix
        _final_tool_names = {(tool.get("function") or tool).get("name") for tool in tools}
        if "manage_self_capability" not in _final_tool_names:
            self_management_context = None
        from core.runtime_signal_observability import record as _record_discovery
        loop_context = get_loop_context({
            "uid": uid, "char_id": char_id, "is_group": is_group,
            "is_proactive": is_proactive, "tool_names": _final_tool_names,
            "last_user_text": _last_user_text,
        })
        from core.llm_turn_route import current_route
        route = current_route()
        plan, reason = prepare_reads(
            cfg, char_id, tools, _TOOL_REGISTRY,
            single=bool(refs), eligible=bool(owner_id) and str(uid) == owner_id
                     and not (is_group or is_proactive or owner_trigger or tool_call_required
                          or required_tool_names or _exposure.character_load_failed)
                     and _loop_budget.read_max_steps > 0,
        )
        if route:
            route.entry = ("group" if is_group else "proactive" if is_proactive or owner_trigger
                           else "owner" if owner_id and str(uid) == owner_id else "other")
            route.delegation = reason
        if refs and refs.pk21:
            refs.read_plan = plan
        if refs and not (tool_call_required or required_tool_names):
            from core.owner_chat.compact_discovery import Directory
            discovery = Directory(tools, _TOOL_REGISTRY, notes=loop_context["discovery_notes"],
                                  management=self_management_context, plan=plan, direct=direct_tool_names)
            self_management_context = None
        else:
            discovery = ToolDiscovery(
                tools, _TOOL_REGISTRY, notes=loop_context["discovery_notes"],
                direct=direct_tool_names,
            )
        image_surface = loop_context["observability"].get("image_surface", "absent")
        image_hint = "\n".join(loop_context["presentation_hints"])
        if image_surface == "direct":
            # Presentation only, after every caller/model/character filter.
            discovery.loaded.add("media")
        tools = discovery.schemas()
        try:
            # 附带工单 C：验视面板要的是全量——把本轮实际发送的工具 JSON
            # 全文挂到 prompt 快照上（fail-open，观测不得影响生成）。
            from core.observe.prompt_capture import record_call_detail as _record_call_detail
            _record_call_detail(uid, tools=[*tools, plan.control()] if plan and refs else tools, steps=([projection] if refs else []) + [{
                "kind": "owner_loop_surface" if refs else "legacy_loop_surface",
                **turn_evidence.diagnostic(cfg, char_id, eligible, refs, tool_call_required or required_tool_names),
                "schema_count": len(tools) + int(bool(plan)),
                "categories": sorted(discovery.groups),
                "loaded_categories": sorted(discovery.loaded),
            }])
        except Exception:
            logger.warning("[pipeline.run_agentic_loop] prompt capture of tools failed", exc_info=True)
        _record_discovery(category="tool_loop_discovery", code="initial_surface", status="ok",
                          context={"category_count": len(discovery.groups), "schema_count": len(tools),
                                   "image_surface": image_surface})
        mcp_opaque_params_note = format_mcp_opaque_params_note(tools)

        loop_msgs = prepare_loop_messages(
            messages, loop_context=loop_context, uid=uid, char_id=char_id, discovery=discovery,
            image_hint=image_hint, media_refs=media_refs, tool_call_required=tool_call_required,
            required_tool_names=required_tool_names, self_management_context=self_management_context,
            tool_names=_final_tool_names, cfg=cfg, mcp_opaque_params_note=mcp_opaque_params_note,
        )
        if refs:
            from core.prompt_rule_projection import compact_headers
            loop_msgs = compact_headers(loop_msgs)
        if (stable_owner_prompt_prefix or refs) and not is_group and not is_proactive:
            from core.owner_chat.prompt_cache_layout import arrange_private_prefix
            loop_msgs = arrange_private_prefix(loop_msgs)

        state = ToolLoopStepState(
            loop_msgs=loop_msgs, tools=tools, discovery=discovery, read_plan=plan,
            outcome=("exhausted", ""),
        )

        async def _run_steps() -> None:
            await run_tool_steps(
                state, uid=uid, char_id=char_id, is_group=is_group,
                is_proactive=is_proactive, session_state=session_state,
                max_steps=max_steps,
                caller_allowed_tool_names=caller_allowed_tool_names,
                categories=categories, tool_registry=_TOOL_REGISTRY,
                discovery_prefix=_discovery_prefix,
                record_discovery=_record_discovery,
                format_mcp_opaque_params_note=format_mcp_opaque_params_note,
                llm_client=llm_client, log_error=log_error,
                parse_tail_brace=parse_tail_brace,
                resolve_relay_intent=resolve_relay_intent,
                get_tool_loop_relay_prompt=get_tool_loop_relay_prompt,
                execute_with_ephemeral_status=execute_with_ephemeral_status,
                bypass_read_log=_bypass_read_log, pin_tool=pin_tool,
                pin_hashes=pin_hashes,
                tool_event_observer=tool_event_observer,
                waiting_after_s=waiting_after_s, budget=_loop_budget, deadline=_steps_deadline,
            )

        # wait_for() cannot distinguish its own deadline from an inner
        # TimeoutError (Python 3.11+ aliases asyncio.TimeoutError to TimeoutError).
        # A chat_turn 90s timeout would otherwise be logged as a 720s budget miss.
        _loop_started = time.monotonic()
        try:
            await asyncio.wait_for(_run_steps(), timeout=total_timeout_s)
        except (asyncio.TimeoutError, TimeoutError):
            from core.owner_chat.tool_continuation import resume_gate
            from core.owner_chat.tool_loop_steps import close_timed_out_packet
            await resume_gate()
            close_timed_out_packet(state.loop_msgs)
            if state.pending_call:
                from core.tool_runtime.outcome import rejected_call
                rejected_call(state.pending_call['name'], state.pending_call['arguments'], uid, char_id,
                              origin='assistant_loop', offered_names=(), code='timeout')
            elapsed = time.monotonic() - _loop_started
            remaining = total_timeout_s - elapsed
            if remaining > 0.05:
                logger.warning(
                    "[pipeline.run_agentic_loop] 内层调用超时 elapsed=%.1fs remaining=%.1fs，按步数耗尽处理",
                    elapsed, remaining,
                )
                _record_discovery(
                    category="tool_loop_discovery",
                    code="inner_timeout",
                    status="attention",
                    context={"elapsed_s": round(elapsed, 1), "remaining_s": round(remaining, 1)},
                )
            else:
                logger.warning(
                    "[pipeline.run_agentic_loop] 总预算 %.0fs 超时，按步数耗尽处理", total_timeout_s
                )
                _record_discovery(category="tool_loop_discovery", code="timeout", status="attention")
            from core.tool_dispatcher import is_side_effect_tool
            pending_write = state.pending_call and is_side_effect_tool(state.pending_call["name"])
            state.outcome = ("unknown" if pending_write else "exhausted", "")
        finally:
            if self._end_tool_turn is not None:
                self._end_tool_turn()

        from core.owner_chat.tool_continuation import refresh_context
        refresh_context(state.loop_msgs)
        if route:
            route.phase = "closing"
        loop_msgs = state.loop_msgs
        tools = state.tools
        used_tool = state.used_tool
        successful_tool_call = state.successful_tool_call
        outcome = state.outcome or ("exhausted", "")
        try:
            from core.observe.prompt_capture import record_call_detail as _record_steps_detail
            _record_steps_detail(uid, tools=tools, steps=[{
                "kind": "legacy_loop_result",
                "used_tool": used_tool,
                "successful_tool_call": successful_tool_call,
                "outcome": outcome[0],
                # Full final loop transcript: every message actually sent
                # across the loop's steps, in order (panel 附带工单 C).
                "messages": [] if any(m.get("_private_dream") for m in loop_msgs) else [
                    {"role": m.get("role", ""), "layer": m.get("_layer", ""),
                     "content": m.get("content", "")}
                    for m in loop_msgs if not m.get("_private_executor") and not m.get("_private_phone_usage")
                ],
            }])
        except Exception:
            logger.warning("[pipeline.run_agentic_loop] prompt capture of loop steps failed", exc_info=True)

        async def _single_chunk(text: str):
            if text:
                yield text

        kind, text = outcome
        from core.control_markers import strip_control_markers
        if kind == "unknown":
            from core.prompt_language import choose
            text = choose(
                "这次操作的结果还无法确认。请先核实实际结果，再决定下一步。",
                "The outcome of this operation is still unknown. Please verify it before taking another action.",
            )
            return _single_chunk(text) if stream else text
        if kind in {"confirm", "dispatched"}:
            text = strip_control_markers(text)
            return _single_chunk(text) if stream else text

        if kind == "natural" and not used_tool:
            # 从未调用过工具：等价于原有单发生成，反坍缩检查照旧过一遍。
            final_text = await anti_collapse_prefix_retry(
                loop_msgs, text, char_id=char_id, is_proactive=is_proactive,
            )
            from core.control_markers import strip_control_markers
            final_text = await guard_unverified_claim(
                loop_msgs, strip_control_markers(final_text),
                successful_tool_call=successful_tool_call,
                char_id=char_id, is_proactive=is_proactive,
            )
            final_text = await guard_tool_meta_leak(
                loop_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
            )
            return _single_chunk(final_text) if stream else final_text

        # natural（用过工具）或 exhausted：强制收尾，注入声音锚定，走不带 tools 的出口。
        # 工具已关闭，收尾生成不得再携带鼓励输出 relay 标记的专用指令。
        loop_msgs[:] = without_loop_instructions(loop_msgs)
        if kind == "exhausted":
            loop_msgs.append({"role": "system", "content": _pt(
                "检索执行状态：本轮预算已耗尽。请围绕用户原始问题，基于已返回的证据回答；"
                "能估算则说明假设，不能得出结论则说明已查到什么、还缺什么。不得将未查到等同于不存在，也不要替换用户的任务目标。"),
                "_layer": "11_tool_grounding"})
        loop_msgs.append({"role": "system", "content": _voice_reanchor(char_id)})

        def _closing_candidate(closing: str) -> str:
            candidate = strip_control_markers(closing)
            if not candidate.strip() and kind == 'natural':
                retained = strip_control_markers(text)
                if retained.strip():
                    logger.warning(
                        '[pipeline.run_agentic_loop] stage=closing empty tool-free reply; '
                        'validating retained natural answer chars=%d', len(retained),
                    )
                    return retained
            return candidate

        if stream:
            async def _grounded_stream():
                _pieces: list[str] = []
                async for _piece in run_llm_stream(
                    loop_msgs, char_id=char_id, is_proactive=is_proactive, user_id=uid, require_complete=True,
                ):
                    _pieces.append(_piece)
                from core.control_markers import strip_control_markers
                _guarded = await guard_unverified_claim(
                    loop_msgs, _closing_candidate("".join(_pieces)),
                    successful_tool_call=successful_tool_call,
                    char_id=char_id, is_proactive=is_proactive,
                )
                _guarded = await guard_tool_meta_leak(
                    loop_msgs, _guarded, char_id=char_id, is_proactive=is_proactive,
                )
                if _guarded:
                    yield _guarded
            return _grounded_stream()
        final_text = await run_llm(
            loop_msgs, is_proactive=is_proactive, char_id=char_id, require_complete=True,
        )
        final_text = await guard_unverified_claim(
            loop_msgs, _closing_candidate(final_text),
            successful_tool_call=successful_tool_call,
            char_id=char_id, is_proactive=is_proactive,
        )
        return await guard_tool_meta_leak(
            loop_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
        )
