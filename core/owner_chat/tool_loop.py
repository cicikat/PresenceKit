"""Orchestrate a tool-enabled generation turn through existing model and tool adapters."""

import asyncio
import json
import logging
import time

from core.prompt_language import text as _pt

logger = logging.getLogger("core.pipeline")
_TOOL_EPHEMERAL_WAITING_AFTER_S = 3.0


def _drop_relay_nudge(messages: list[dict]) -> list[dict]:
    """Closing, tool-free generation must not still ask for `{true}` / `{false}`."""
    return [m for m in messages if m.get("_layer") != "11.5_tool_nudge"]


def _voice_reanchor(char_id: str) -> str:
    """Brief 28 · tool loop 收尾锚定：工具轮之后主生成容易滑进"报告腔"，
    用这条静态 system 提示把声音收回角色本身。char_name 走 get_char_name()，
    禁字面角色名（硬性规则8）。"""
    from core.character_name_provider import get_char_name
    char_name = get_char_name(char_id)
    return (
        f"工具用完了。接下来只以{char_name}的声音回复，"
        "把查到的东西揉进你自己的话里，不要报告腔、不要罗列。"
    )


from core.tool_activity import display_chain
from core.llm_turn_route import scoped_tool_turn
from core.owner_chat.tool_loop_relay import resolve_relay_intent
from core.owner_chat.tool_loop_status import execute_with_ephemeral_status
from core.owner_chat.tool_loop_steps import LoopBudget, ToolLoopStepState, run_tool_steps, steps_deadline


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

    async def _slim_dispatch_attempt(
        self, messages, *, uid, char_id, session_state, is_group, is_proactive,
        stream, slim_cfg, run_llm, guard_tool_meta_leak, guard_unverified_claim,
        anti_collapse_prefix_retry,
    ):
        """Gray slim-executor path (tool-loop slimming order, 2026-12-09).

        One dispatch call: the main model either answers naturally / calls
        tools directly (→ return None, legacy Path C loop runs unchanged) or
        issues a ``dispatch_tool_task`` packet. A packet is executed by the
        slim executor (packet + allowlisted schemas only); on success the
        main model gets exactly one closing call with the structured result.
        Any executor non-success (insufficient / escalate / failed) also
        falls back to the legacy loop — the gray path can only ever *save*
        tokens, never lose capability. Returns the final reply (str or
        async generator) or None for fallback.
        """
        from core import llm_client
        from core.owner_chat.dispatch_packet import (
            DISPATCH_TOOL_NAME, DISPATCH_TOOL_SCHEMA, DispatchPacket,
        )
        from core.owner_chat.slim_executor import SlimExecutor
        from core.tool_dispatcher import _TOOL_REGISTRY, execute_structured

        try:
            turn = await llm_client.chat_turn(
                messages, [DISPATCH_TOOL_SCHEMA],
                call_category="chat", char_id=char_id, is_proactive=is_proactive,
            )
        except Exception:
            logger.warning("[slim_executor] dispatch call failed, falling back", exc_info=True)
            return None
        dispatch_calls = [
            call for call in (turn.tool_calls or [])
            if call.get("name") == DISPATCH_TOOL_NAME
        ]
        if not dispatch_calls:
            return None
        packet = DispatchPacket.from_arguments(dispatch_calls[0].get("arguments"))
        gray_categories = {
            str(item) for item in (slim_cfg.get("categories") or [])
        }
        if gray_categories:
            packet_categories = {
                _TOOL_REGISTRY.get(name, {}).get("category")
                for name in packet.tool_allowlist
            }
            if not packet_categories <= gray_categories:
                logger.info(
                    "[slim_executor] packet categories %s outside gray set %s, falling back",
                    packet_categories, gray_categories,
                )
                return None

        allowed = frozenset(packet.tool_allowlist)

        async def _execute(name, args):
            return await execute_structured(
                name, args, uid, uid, is_group, session_state,
                origin="assistant_loop", char_id=char_id,
                allowed_tool_names=allowed,
            )

        async def _executor_llm(msgs, tools):
            return await llm_client.chat_turn(
                msgs, tools, call_category="chat",
                char_id=char_id, is_proactive=is_proactive,
            )

        executor = SlimExecutor(llm_turn=_executor_llm, execute_tool=_execute)
        try:
            outcome = await executor.run(packet, registry=_TOOL_REGISTRY)
        except Exception:
            logger.warning("[slim_executor] executor run failed, falling back", exc_info=True)
            return None
        try:
            from core.observe.prompt_capture import record_call_detail
            record_call_detail(uid, tools=outcome.tool_schemas, steps=[{
                "kind": "slim_dispatch",
                "packet": packet.to_dict(),
                "executor_messages": outcome.messages,
                "status": outcome.status,
                "gaps": outcome.gaps,
            }])
        except Exception:
            logger.warning("[slim_executor] prompt capture failed", exc_info=True)
        if outcome.status != "success":
            logger.info(
                "[slim_executor] outcome=%s gaps=%s, falling back to legacy loop",
                outcome.status, outcome.gaps,
            )
            return None

        # Closing: exactly one main-model call. Its messages keep the
        # original assembled prefix byte-identical (cache-friendly) and only
        # append the structured result + voice reanchor.
        closing_msgs = list(messages)
        closing_msgs.append({
            "role": "system",
            "content": _pt(
                "工具执行器已按你的派单完成，结果如下（结构化数据，不是台词）。"
                "据此用你自己的话回复，不要复述结构化字段：\n"
            ) + outcome.render_for_main(),
            "_layer": "11_tool_grounding",
        })
        closing_msgs.append({"role": "system", "content": _voice_reanchor(char_id)})
        final_text = await run_llm(
            closing_msgs, is_proactive=is_proactive, char_id=char_id, require_complete=True,
        )
        final_text = await anti_collapse_prefix_retry(
            closing_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
        )
        from core.control_markers import strip_control_markers
        final_text = await guard_unverified_claim(
            closing_msgs, strip_control_markers(final_text),
            successful_tool_call=True, char_id=char_id, is_proactive=is_proactive,
        )
        final_text = await guard_tool_meta_leak(
            closing_msgs, final_text, char_id=char_id, is_proactive=is_proactive,
        )

        async def _single_chunk(text: str):
            if text:
                yield text

        return _single_chunk(final_text) if stream else final_text

    @display_chain
    @scoped_tool_turn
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
        exclude_tools: set[str] | None = None,
        tool_event_observer=None,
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
        from core.tool_grounding import grounding_message, required_from_messages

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
        messages = await thinking.maybe_apply(
            messages, call_category="chat", char_id=char_id, is_proactive=is_proactive,
        )

        cfg = get_config().get("tool_loop", {})
        max_steps = int(cfg.get("max_steps", 5))
        total_timeout_s = float(cfg.get("total_timeout_s", 300))
        # Batch 04 · B2：预算分账与收尾预留（构造细节在 tool_loop_steps）。
        _loop_budget = LoopBudget.from_config(cfg, max_steps)
        _steps_deadline = steps_deadline(total_timeout_s, cfg)
        # Slim-executor gray path (default off; config tool_loop.slim_executor).
        # Owner private chat only for the gray phase. A non-None result is the
        # finished reply; None means the legacy loop below runs untouched.
        _slim_cfg = cfg.get("slim_executor") or {}
        if _slim_cfg.get("enabled") and not is_group:
            _slim_result = await self._slim_dispatch_attempt(
                messages, uid=uid, char_id=char_id, session_state=session_state,
                is_group=is_group, is_proactive=is_proactive, stream=stream,
                slim_cfg=_slim_cfg, run_llm=run_llm,
                guard_tool_meta_leak=guard_tool_meta_leak,
                guard_unverified_claim=guard_unverified_claim,
                anti_collapse_prefix_retry=anti_collapse_prefix_retry,
            )
            if _slim_result is not None:
                if self._end_tool_turn is not None:
                    self._end_tool_turn()
                return _slim_result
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
                name for name in direct_tool_names
                if _TOOL_REGISTRY.get(name, {}).get("loop_owner_only")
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
            _record_call_detail(uid, tools=tools, steps=[{
                "kind": "legacy_loop_surface",
                "schema_count": len(tools),
                "categories": sorted(discovery.groups),
                "loaded_categories": sorted(discovery.loaded),
            }])
        except Exception:
            logger.warning("[pipeline.run_agentic_loop] prompt capture of tools failed", exc_info=True)
        _record_discovery(category="tool_loop_discovery", code="initial_surface", status="ok",
                          context={"category_count": len(discovery.groups), "schema_count": len(tools),
                                   "image_surface": image_surface})
        mcp_opaque_params_note = format_mcp_opaque_params_note(tools)

        loop_msgs = list(messages)
        context_layers = {
            message.get("_layer") for message in loop_context["messages"] if message.get("_layer")
        }
        if context_layers:
            loop_msgs = [message for message in loop_msgs if message.get("_layer") not in context_layers]
        for context_message in loop_context["messages"]:
            placement = context_message.get("_loop_placement")
            message = {key: value for key, value in context_message.items() if key != "_loop_placement"}
            if placement == "prepend":
                loop_msgs.insert(0, message)
            elif placement != "after_nudge":
                loop_msgs.insert(max(0, len(loop_msgs) - 1), message)
        from core.tool_audit import is_recap_request, query as query_tool_audit
        latest_user_text = next((item.get("content") for item in reversed(messages)
                                 if item.get("role") == "user" and isinstance(item.get("content"), str)), "")
        if is_recap_request(latest_user_text):
            from core.self_management.store import query_audit
            tool_receipts = query_tool_audit(uid, char_id, time_range="7d", limit=30)
            self_receipts = query_audit(uid, char_id, time_range="7d")[:20]
            recap = json.dumps({"tool_calls": tool_receipts, "self_changes": self_receipts}, ensure_ascii=False)
            loop_msgs.insert(0, {"role": "system", "_layer": "11.4_tool_audit_grounding", "content": (
                "Recorded actions for this owner and character follow. Use these receipts before claiming what you did. "
                "The list is bounded; if a specific action is absent, say the available audit does not show it. "
                "Do not invent capability names, outcomes, or parameters. " + recap[:6000]
            )})
        loop_msgs.insert(0, {"role": "system", "_layer": "11.6_tool_discovery", "content": (
            _pt('凡折叠在 load_tools_<分类> 下的工具，必须先调用该分类入口，等下一轮拿到完整 schema 后再传参调用具体工具；禁止跳过加载直接猜测调用。')
            +
            _pt('工具按分类呈现。已经提供具体定义的工具可直接调用；只看到 load_tools_ 分类入口时，先加载分类，再在下一轮使用具体定义。每个入口列出了当前可用工具名与用途，不要把未加载误判为不可用。加载只提供定义，不是业务执行或成功证据。未提供定义的工具不得猜测参数。')
            + ((_pt('找工具的方向：') + discovery.routing_hint()) if discovery.routing_hint() else "")
            + ("\n" + image_hint if image_hint else "")
        )})
        image_refs = [
            ref for ref in (media_refs or [])
            if isinstance(ref, dict) and ref.get("kind") == "image" and ref.get("sha256")
        ]
        if image_refs:
            loop_msgs.insert(0, {"role": "system", "content": (
                _pt('本轮收到的图片可再次读取。需要更仔细查看时调用 reread_image；若本轮提供了固定角色形象参考图的工具，可根据对话判断图片是否用于今后生成自己的形象，合适时用下列指纹固定。不要猜测或编造指纹：\n') + "\n".join(
                    f"- {ref.get('filename', 'image')}: {ref['sha256']}" for ref in image_refs[-8:]
                )
            ), "_layer": "11.3_image_references"})
        if tool_call_required and not required_from_messages(loop_msgs):
            _grounding = grounding_message(
                required=True,
                tool_names=required_tool_names,
            )
            if _grounding:
                loop_msgs.insert(max(0, len(loop_msgs) - 1), _grounding)
        if self_management_context is not None:
            loop_msgs.insert(0, {"role": "system", "content": (_pt('可自主管理的功能状态：') + f'{json.dumps(self_management_context, ensure_ascii=False)}' + _pt('。需要时先加载self_management，再用manage_self_capability调整这些ID；携带当前revision和新的action_id，执行后读取有效状态确认结果。冻结、未授权或不在清单中的开关不能自行开启。')), "_layer": "11.4_self_management"})
        if "read_self_action_history" in _final_tool_names:
            loop_msgs.insert(0, {"role": "system", "content": (
                "When asked what Self Capability changes you made or which failed, read_self_action_history first. "
                "State only recorded capability IDs and outcomes; if the audit has no matching entry, say so. "
                "A successful operation can leave current_value=false."
            ), "_layer": "11.4_self_action_grounding"})
        # 工具意愿软提示（Brief 29 · 5，Brief 28 补丁；Brief 120 补充尾部花括号约定，
        # Brief 122 补充"调用过程本身不入台词"）：利用 recency 位置，插在用户消息
        # 之前；只在 loop 首步注入一次，不进 short_term history（loop_msgs 本就是
        # 一次性副本）。
        #
        # Brief 249：builder 的工具事实规则适用于后续每一步实际返回结果；
        # 不再用整轮“无工具结果”的禁令，再依赖本软提示提供例外。
        # nudge 只负责调用意愿/relay 表达，不授予能力，也不构成完成证据。
        #
        # Brief 122：用户说"去调用工具玩一下"这类话时，模型容易把"调用工具"本身
        # 当成一个可以叙述的动作——尤其 roleplay 风格本来就鼓励把动作写进（）——
        # 于是把工具名/参数/调用格式当台词或动作描写念出来，而不是真的走结构化
        # tool_calls。工具的 description/参数说明是写给"决策该不该调、传什么参数"
        # 用的内部资料，不是要转述给对方的台词，必须显式划清。
        if cfg.get("nudge_hint", True) and loop_msgs:
            loop_msgs.insert(len(loop_msgs) - 1, {
                "role": "system",
                "content": (
                    _pt('工具是你的手脚。需要查询、阅读、记录、修改或操作时，主动使用本轮可用工具，不要等对方反复催促，也不要凭记忆编造。先加载相应分类，再调用具体工具；拿到中间结果后继续完成必要步骤，直到实际完成或遇到明确阻碍。口头承诺、角色台词和动作描写不能代替执行；角色口吻用来回应真实结果。对方纠正目标、对象或来源时，立即按最新要求调整行动，停止为之前的理解辩解。修改以前交付的文件用 artifacts：定位原工件、读取正文、更新并核对结果；自己的私有笔记用 self；用户上传的资料用 search_documents/read_document；用户长消息原文才用 read_long_user_message，不能拿它代替你写过的文件。不知道文件位置就先查列表；只有真实缺少必要参数、工具未提供或执行被拒绝时才说明具体阻碍，不凭印象宣称没有权限，也不声称记得正文而省略读取。优先发起结构化工具调用；只有确实没法走结构化调用时，才在自然语言回复末尾附加「{true: 具体要做什么，参数是什么}」请求执行，不只用文字暗示。不需要再调用工具时什么都不加，不要输出内部协议标记。工具调用这个动作本身是系统内部静默完成的，不是说给对方听、也不是演给对方看的内容：禁止把工具名、参数、调用语法当成台词念出来或写进（）动作描写里；对方说「去调用工具玩一下」只是在推动你去做这件事，不是要你复述你打算怎么调。你的回复永远只是你这个角色本身的自然语言反应，调用细节只对系统可见。')
                    + ("\n\n" + mcp_opaque_params_note if mcp_opaque_params_note else "")
                ),
                "_layer": "11.5_tool_nudge",
            })
            loop_msgs[-2]['content'] += _pt(' 工具失败时先按纠错提示核对名称、加载顺序和参数；向用户用自然口吻说明真实阻碍，不念内部错误码、字段名或调用语法。')
        for context_message in loop_context["messages"]:
            if context_message.get("_loop_placement") == "after_nudge":
                message = {key: value for key, value in context_message.items() if key != "_loop_placement"}
                loop_msgs.insert(max(0, len(loop_msgs) - 1), message)

        state = ToolLoopStepState(
            loop_msgs=loop_msgs, tools=tools, discovery=discovery,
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
            state.outcome = ("exhausted", "")
        finally:
            if self._end_tool_turn is not None:
                self._end_tool_turn()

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
                "messages": [
                    {"role": m.get("role", ""), "layer": m.get("_layer", ""),
                     "content": m.get("content", "")}
                    for m in loop_msgs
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
        if kind == "confirm":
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
        loop_msgs[:] = _drop_relay_nudge(loop_msgs)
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
