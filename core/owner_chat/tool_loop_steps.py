"""Multi-step tool-loop state machine, independent of concrete tool domains."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import time
from typing import Any

from core.tool_runtime.preflight import CORRECTABLE_FAILURE_CODES

logger = logging.getLogger("core.pipeline")


@dataclass
class ToolLoopStepState:
    loop_msgs: list[dict]
    tools: list[dict]
    discovery: Any
    used_tool: bool = False
    successful_tool_call: bool = False
    outcome: tuple[str, str] | None = None
    pending_call: dict | None = None
    budget: "LoopBudget | None" = None
    round_outcomes: list = field(default_factory=list)
    read_plan: Any = None


@dataclass
class LoopBudget:
    """Four-ledger tool-loop budget (Batch 04 · B2, WORKORDER §14).

    Ledgers: discovery (category loads), retry (rounds whose calls all
    failed with a model-correctable failure: unknown tool / bad arguments),
    read and write (business rounds).  Discovery and retry live outside the
    business envelope; read and write are ledgered separately but share the
    envelope ``max_business_steps`` — splitting the ledgers never inflates
    the total business rounds beyond the configured ``max_steps``.  A
    correctable-failure round charges the retry ledger while it has room
    and falls back to the business ledger once the retry budget is spent,
    so invalid retries are bounded and can never loop forever.
    """

    max_business_steps: int
    retry_max_steps: int = 2
    read_max_steps: int | None = None
    write_max_steps: int | None = None
    discovery_steps: int = 0
    retry_steps: int = 0
    read_steps: int = 0
    write_steps: int = 0
    rounds_used: int = 0
    last_kind: str = ""

    def __post_init__(self) -> None:
        if self.read_max_steps is None:
            self.read_max_steps = self.max_business_steps
        if self.write_max_steps is None:
            self.write_max_steps = self.max_business_steps
        for name in ("max_business_steps", "retry_max_steps", "read_max_steps", "write_max_steps"):
            try:
                value = max(0, int(getattr(self, name)))
            except (TypeError, ValueError):
                value = 0
            setattr(self, name, value)

    @classmethod
    def from_config(cls, cfg: dict, max_steps: int) -> "LoopBudget":
        return cls(
            max_business_steps=max_steps,
            retry_max_steps=cfg.get("retry_max_steps", 2),
            read_max_steps=cfg.get("read_max_steps", max_steps),
            write_max_steps=cfg.get("write_max_steps", max_steps),
        )

    @property
    def business_steps(self) -> int:
        return self.read_steps + self.write_steps

    def hard_cap(self, discovery_cap: int) -> int:
        """Absolute round ceiling across every ledger (fallback rounds incl.)."""
        return discovery_cap + self.max_business_steps + 2 * self.retry_max_steps

    def should_continue(self, discovery_cap: int) -> bool:
        if self.rounds_used >= self.hard_cap(discovery_cap):
            return False
        if (self.business_steps < self.max_business_steps and
                (self.read_steps < self.read_max_steps or self.write_steps < self.write_max_steps)):
            return True
        if (self.read_steps >= (self.read_max_steps or 0)
                and self.write_steps >= (self.write_max_steps or 0)):
            return False
        if self.last_kind == "discovery" and self.discovery_steps < discovery_cap:
            return True
        if self.last_kind == "retry" and self.retry_steps < self.retry_max_steps:
            return True
        return False

    def charge(self, kind: str, *, correctable: bool, discovery_cap: int) -> str:
        """Charge one executed round to a ledger; returns the ledger used."""
        self.rounds_used += 1
        if kind == "discovery" and self.discovery_steps < discovery_cap:
            self.discovery_steps += 1
            self.last_kind = "discovery"
            return "discovery"
        if correctable and kind != "discovery" and self.retry_steps < self.retry_max_steps:
            self.retry_steps += 1
            self.last_kind = "retry"
            return "retry"
        if kind == "write":
            self.write_steps += 1
        else:
            self.read_steps += 1
        self.last_kind = "read" if kind != "write" else "write"
        return self.last_kind


def effective_reserve(total_timeout_s: float, cfg: dict) -> float:
    reserve = float(cfg.get("closing_reserve_s", 30))
    return reserve if total_timeout_s > reserve * 2 else total_timeout_s * 0.2


def steps_deadline(total_timeout_s: float, cfg: dict) -> float:
    """Monotonic deadline for tool steps; the closing generation keeps the
    ``closing_reserve_s`` reserve (20% of the budget when the total is too
    small for the configured reserve to fit twice)."""
    keep = effective_reserve(total_timeout_s, cfg)
    return time.monotonic() + max(0.0, total_timeout_s - keep)


def tool_message_content(result, ask_confirm, *, generated_at=None,
                         discovery_result=False, status=None) -> str:
    """Keep confirmation state outside the untrusted tool-data frame."""
    from core.prompt_language import text as pt
    from core.tools.tool_result import frame_tool_message
    if discovery_result:
        return result or pt("分类未加载；未执行任何业务操作。")
    if ask_confirm:
        return ask_confirm
    if result:
        from core.tool_grounding import classify_tool_outcome
        kind = classify_tool_outcome(status)
        validity = (
            "current_turn" if kind == "ok"
            else "outcome_unknown" if status == "outcome_unknown"
            else "unconfirmed" if kind == "info"
            else "execution_failed"
        )
        return frame_tool_message(result, generated_at=generated_at, validity=validity)
    return pt("（工具无结果或执行失败）")


def close_timed_out_packet(messages):
    """A provider rejects a closing prompt with unanswered function calls."""
    answered = set()
    for message in reversed(messages):
        if message.get("role") == "tool":
            answered.add(message.get("tool_call_id"))
            continue
        for call in message.get("tool_calls") or []:
            if call.get("id") and call["id"] not in answered:
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": "本轮等待超时，未取得可确认的结果。请勿假设操作成功或重复执行。"})
        break


def private_context_fields(tool_registry, tool_name: str) -> dict[str, bool]:
    flag = (tool_registry.get(tool_name) or {}).get("private_context_flag")
    return {flag: True} if isinstance(flag, str) and flag.startswith("_private_") else {}


async def run_tool_steps(
    state: ToolLoopStepState,
    *,
    uid: str,
    char_id: str,
    is_group: bool,
    is_proactive: bool,
    session_state,
    max_steps: int,
    caller_allowed_tool_names: frozenset[str] | None,
    categories: list[str],
    tool_registry,
    discovery_prefix: str,
    record_discovery,
    format_mcp_opaque_params_note,
    llm_client,
    log_error,
    parse_tail_brace,
    resolve_relay_intent,
    get_tool_loop_relay_prompt,
    execute_with_ephemeral_status,
    bypass_read_log: bool,
    pin_tool: str,
    pin_hashes: frozenset[str],
    tool_event_observer,
    waiting_after_s: float,
    budget: LoopBudget | None = None,
    deadline: float | None = None,
) -> None:
    """Run the bounded tool/receipt loop and store its terminal state in ``state``."""
    from core.prompt_language import text as pt
    from core.tool_dispatcher import ToolExecutionOutcome, is_side_effect_tool
    from core.tool_runtime.read_cache import ReadCache
    from core.llm_turn_route import current_route

    if budget is None:
        budget = LoopBudget(max_business_steps=max_steps)
    state.budget = budget
    discovery_cap = len(state.discovery.groups)
    life_record_reads = ReadCache(uid, char_id, origin="owner_chat")
    action_receipts: dict[str, ToolExecutionOutcome] = {}

    def dispatched():
        from core.tool_activity import has_dispatched
        if not has_dispatched():
            return False
        from core.prompt_language import choose
        state.outcome = ("dispatched", choose(
            "我先去处理，弄好了回来告诉你。", "I'll work on it and let you know when it's ready."))
        return True

    async def call_tool(call, *, index, total, origin, delegate=None):
        name = call["name"]
        if name not in (delegate if delegate is not None else offered_names):
            record_discovery(category="tool_loop_discovery", code="unoffered_call", status="attention")
            from core.tool_runtime.outcome import rejected_call
            groups = state.discovery.groups
            pool = {((item.get('function') or item)['name'])
                    for schemas in [state.discovery.direct, *groups.values()] for item in schemas}
            category = next((cat for cat, schemas in groups.items()
                             if any((item.get('function') or item)['name'] == name for item in schemas)), None)
            hint = (f"先调用 load_tools_category(category={category})；本次未执行。"
                    if category and "load_tools_category" in offered_names else None)
            return rejected_call(name, call['arguments'], uid, char_id, origin=origin,
                                 offered_names=offered_names, available_names=pool, category=category,
                                 reason_override=hint)
        kind = "discovery" if name.startswith(discovery_prefix) else "write" if is_side_effect_tool(name) else "read"
        exhausted = (budget.rounds_used >= budget.hard_cap(discovery_cap) or
            (kind == "discovery" and budget.discovery_steps >= discovery_cap) or
            (kind != "discovery" and (budget.business_steps >= budget.max_business_steps or
             (kind == "write" and budget.write_steps >= budget.write_max_steps) or
             (kind == "read" and budget.read_steps >= budget.read_max_steps))))
        if exhausted:
            return ToolExecutionOutcome(status="tool_failed", failure_code="budget_exhausted",
                result="该类工具的执行预算已耗尽，本次未执行。")
        if name.startswith(discovery_prefix):
            result, loaded = state.discovery.load(name, call["arguments"])
            next_schemas = state.discovery.schemas()
            record_discovery(
                category="tool_loop_discovery", code="category_loaded" if loaded else "invalid_discovery",
                status="ok" if loaded else "attention",
                context={"loaded_count": len(state.discovery.loaded), "schema_count": len(next_schemas)},
            )
            if not loaded:
                from core.tool_runtime.outcome import rejected_call
                return rejected_call(name, call['arguments'], uid, char_id, origin=origin,
                                     offered_names=offered_names, code='arguments_invalid',
                                     reason_override=('使用 load_tools_category 指定一个未加载的 category。'
                                         if name == "load_tools_category" else
                                         '分类未加载。请使用当前分类入口及空对象参数，已加载分类无需重复加载。'))
            if loaded:
                note = format_mcp_opaque_params_note(next_schemas)
                if note:
                    result += "\n" + note
            return ToolExecutionOutcome(status="discovery", result=result)

        state.used_tool = True
        from core.owner_chat.result_refs import resolve_parameters
        try:
            canonical = resolve_parameters(uid, char_id, call["arguments"])
        except ValueError:
            from core.tool_runtime.outcome import failure_outcome
            return failure_outcome("reference_expired_or_wrong_type", "编号已失效或类型不符；重新查询当前记录，未执行操作。")
        action_key = json.dumps([name, canonical], sort_keys=True, ensure_ascii=False)
        route = current_route()
        if (route is not None and route.effective is not None
                and is_side_effect_tool(name) and action_key in action_receipts):
            record_discovery(category="tool_loop_dedupe", code="action_receipt_reused", status="ok")
            return action_receipts[action_key]
        read_key = life_record_reads.key(name, canonical)
        previous = life_record_reads.get(read_key)
        if previous is not None:
            record_discovery(category="tool_loop_dedupe", code="same_read_reused", status="ok",
                             context={"tool": name})
            return ToolExecutionOutcome(
                status=previous.status,
                result=(previous.result or "") + pt(
                    "\n同一查询本轮已经读取，数据版本未变，没有新增证据。需要继续时使用返回的记录 ID、分页位置或新的筛选条件。"
                ),
            )

        state.pending_call = call
        spec = tool_registry.get(name) or {}
        can_yield = (kind == "read" and not is_group and not is_proactive
                     and background_read(name, spec))
        async with outside_gate(can_yield):
            tool_outcome = await execute_with_ephemeral_status(
                call_id=call["id"], tool_name=name, tool_args=canonical,
                index=index, total=total, origin=origin, uid=uid, char_id=char_id,
                is_group=is_group, session_state=session_state,
                bypass_read_log=bypass_read_log, pin_tool=pin_tool,
                pin_hashes=pin_hashes,
                caller_allowed_tool_names=delegate if delegate is not None else caller_allowed_tool_names,
                tool_event_observer=tool_event_observer, waiting_after_s=waiting_after_s,
            )
        state.pending_call = None
        action_receipts[action_key] = tool_outcome
        if read_key is not None:
            life_record_reads.put(
                name, canonical, tool_outcome,
                successful=tool_outcome.status == "tool_executed", expected_key=read_key,
            )
        else:
            life_record_reads.clear()
        return tool_outcome

    def charge(calls):
        outcomes = state.round_outcomes
        state.round_outcomes = []
        if calls and all(call["name"].startswith(discovery_prefix) for call in calls):
            kind = "discovery"
        elif any(is_side_effect_tool(call["name"]) for call in calls):
            kind = "write"
        else:
            kind = "read"
        correctable = bool(outcomes) and all(
            getattr(o, "failure_code", None) in CORRECTABLE_FAILURE_CODES
            or o.status == "tool_unknown"
            for o in outcomes
        )
        budget.charge(kind, correctable=correctable, discovery_cap=discovery_cap)

    from core.owner_chat.dispatch_packet import DISPATCH_TOOL_NAME
    from core.owner_chat.slim_dispatch import run_reads
    from core.owner_chat.tool_continuation import background_read, outside_gate, refresh_context
    from core.owner_chat.result_presentation import for_model
    route = current_route()
    while budget.should_continue(discovery_cap):
        if deadline is not None and time.monotonic() >= deadline:
            break
        state.tools = state.discovery.schemas()
        plan = state.read_plan if budget.rounds_used == 0 else None
        if plan:
            state.tools = [*state.tools, plan.control()]
        if route:
            route.phase = "decision" if budget.rounds_used == 0 else "continuation"
        record_discovery(category="tool_loop_discovery", code="request_surface", status="ok",
                         context={"schema_count": len(state.tools), "loaded_count": len(state.discovery.loaded)})
        if len(state.tools) > 20:
            record_discovery(category="tool_loop_capacity", code="tool_schema_over_budget", status="attention",
                             context={"tool_count": len(state.tools), "category_count": len(state.discovery.loaded)})
        offered_names = {(tool.get("function") or tool)["name"] for tool in state.tools} - {DISPATCH_TOOL_NAME}
        refresh_context(state.loop_msgs)
        turn = await llm_client.chat_turn(
            state.loop_msgs, state.tools, char_id=char_id, is_proactive=is_proactive,
        )
        from core.context_continuity import acknowledge
        acknowledge(state.loop_msgs)
        if not turn.tool_calls:
            if not turn.content.strip():
                logger.warning(
                    "[pipeline.run_agentic_loop] empty assistant completion without tool_calls; "
                    "falling back to tool-free final generation"
                )
                state.outcome = ("empty", "")
                return
            display_text, intent_text = parse_tail_brace(turn.content)
            if intent_text:
                relay_calls = await resolve_relay_intent(
                    intent_text, llm_client=llm_client, tools=state.tools,
                    categories=categories, char_id=char_id,
                    is_proactive=is_proactive, get_relay_prompt=get_tool_loop_relay_prompt,
                )
                if relay_calls:
                    logger.info(
                        "[pipeline.run_agentic_loop] tail-brace relay 触发: intent=%r resolved=%s",
                        intent_text, [call["name"] for call in relay_calls],
                    )
                    state.loop_msgs.append({
                        "role": "assistant", "content": display_text,
                        "tool_calls": [
                            {"id": call["id"], "type": "function", "function": {
                                "name": call["name"],
                                "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                            }} for call in relay_calls
                        ],
                    })
                    for index, call in enumerate(relay_calls, start=1):
                        if call["name"] == "manage_self_capability":
                            from core.tool_runtime.outcome import rejected_call
                            failed = rejected_call(call['name'], call['arguments'], uid, char_id,
                                origin='assistant_loop_relay', offered_names=(), code='tool_not_allowed',
                                reason_override='该操作必须使用原生工具调用，未执行。')
                            state.round_outcomes.append(failed)
                            state.loop_msgs.append({
                                "role": "tool", "tool_call_id": call["id"],
                                "content": failed.result,
                            })
                            continue
                        try:
                            tool_outcome = await call_tool(
                                call, index=index, total=len(relay_calls), origin="assistant_loop_relay",
                            )
                        except Exception as error:
                            if state.pending_call and is_side_effect_tool(call["name"]):
                                state.outcome = ("unknown", "")
                                return
                            log_error("pipeline.run_agentic_loop.relay_execute", error)
                            from core.tool_runtime.outcome import rejected_call
                            tool_outcome = rejected_call(call['name'], call['arguments'], uid, char_id,
                                origin='assistant_loop_relay', offered_names=offered_names, code='tool_failed',
                                reason_override=f'{type(error).__name__}：工具执行链内部失败，未取得可确认的结果。')
                        state.round_outcomes.append(tool_outcome)
                        result, ask_confirm = tool_outcome.result, tool_outcome.confirmation_request
                        if tool_outcome.status == "outcome_unknown":
                            state.outcome = ("unknown", "")
                            return
                        if tool_outcome.status == "tool_executed" and not ask_confirm:
                            state.successful_tool_call = True
                        state.loop_msgs.append({
                            "role": "tool", "tool_call_id": call["id"],
                            **private_context_fields(tool_registry, call["name"]),
                            "content": tool_message_content(
                                await for_model(call["name"], result, tool_outcome.status), ask_confirm, generated_at=time.time(),
                                discovery_result=call["name"].startswith(discovery_prefix),
                                status=tool_outcome.status,
                            ),
                        })
                        if ask_confirm:
                            state.outcome = ("confirm", ask_confirm)
                            return
                    if dispatched():
                        return
                    charge(relay_calls)
                    continue
                state.outcome = ("natural", display_text)
                return
            state.outcome = ("natural", display_text)
            return

        from core.llm_protocol import canonical_tool_history
        history = canonical_tool_history(
            turn.continuation_items or [turn.assistant_message], validate=False,
        )
        if any(call["name"] == DISPATCH_TOOL_NAME for call in turn.tool_calls):
            state.loop_msgs.extend({**m, "_private_executor": True} for m in history)
            status, evidence = "not_offered", []
            if len(turn.tool_calls) != 1:
                status = "mixed_packet"
            elif plan:
                async with outside_gate(not is_group and not is_proactive):
                    status, evidence = await run_reads(
                        plan, turn.tool_calls[0]["arguments"], char_id=char_id, registry=tool_registry,
                        llm_client=llm_client, call_tool=call_tool, budget=budget, deadline=deadline, route=route,
                    )
            retry_main = (plan and plan.single and not evidence and
                          status not in {"unknown", "invalid_packet", "mixed_packet", "not_offered", "deadline"})
            if retry_main:
                # Offer the main model a single recovery; never rerun a write, a mixed
                # batch, an unknown outcome or an already evidenced read.
                state.discovery.escalate(turn.tool_calls[0]["arguments"]["tool"])
                status = "retry_on_main:" + status
            if route:
                route.delegation = status
            record_discovery(category="tool_delegation", code=status,
                             status="ok" if status == "success" else "attention",
                             context={"read_count": len(evidence)})
            if status == "unknown":
                state.outcome = ("unknown", "")
                return
            for call in turn.tool_calls:
                state.loop_msgs.append({
                    "role": "tool", "tool_call_id": call["id"], "_private_executor": True,
                    "content": tool_message_content(
                        json.dumps({"status": status, "reads": evidence}, ensure_ascii=False), None,
                        generated_at=time.time(), status="tool_executed" if evidence else "tool_failed"),
                })
            if retry_main:
                budget.charge("read", correctable=True, discovery_cap=discovery_cap)
                continue
            for _ in range(max(1, len(evidence))):
                budget.charge("read", correctable=False, discovery_cap=discovery_cap)
            if state.used_tool:
                state.successful_tool_call = bool(evidence)
                state.outcome = ("delegated", "")
                return
            continue
        state.loop_msgs.extend(history)
        for index, call in enumerate(turn.tool_calls, start=1):
            try:
                tool_outcome = await call_tool(
                    call, index=index, total=len(turn.tool_calls),
                    origin=("assistant_self_management" if call["name"] == "manage_self_capability" else "assistant_loop"),
                )
            except Exception as error:
                from core.conversation_control import ControlError
                from core.session_scope import SessionScopeError
                if isinstance(error, (ControlError, SessionScopeError)):
                    raise
                if state.pending_call and is_side_effect_tool(call["name"]):
                    state.outcome = ("unknown", "")
                    return
                log_error("pipeline.run_agentic_loop.execute", error)
                from core.tool_runtime.outcome import rejected_call
                tool_outcome = rejected_call(call['name'], call['arguments'], uid, char_id,
                    origin='assistant_loop', offered_names=offered_names, code='tool_failed',
                    reason_override=f'{type(error).__name__}：工具执行链内部失败，未取得可确认的结果。')
            state.round_outcomes.append(tool_outcome)
            result, ask_confirm = tool_outcome.result, tool_outcome.confirmation_request
            if tool_outcome.status == "outcome_unknown":
                state.outcome = ("unknown", "")
                return
            if tool_outcome.status == "tool_executed" and not ask_confirm:
                state.successful_tool_call = True
            state.loop_msgs.append({
                "role": "tool", "tool_call_id": call["id"],
                **private_context_fields(tool_registry, call["name"]),
                "_continuity_receipt": getattr(result, "continuity_receipt", None),
                "content": tool_message_content(
                    await for_model(call["name"], result, tool_outcome.status), ask_confirm, generated_at=time.time(),
                    discovery_result=call["name"].startswith(discovery_prefix),
                    status=tool_outcome.status,
                ),
            })
            if ask_confirm:
                state.outcome = ("confirm", ask_confirm)
                return
        if dispatched():
            return
        charge(turn.tool_calls)

    record_discovery(category="tool_loop_discovery", code="budget_exhausted", status="attention",
                     context={"business_steps": budget.business_steps,
                              "discovery_steps": budget.discovery_steps,
                              "retry_steps": budget.retry_steps,
                              "read_steps": budget.read_steps,
                              "write_steps": budget.write_steps})
    state.outcome = ("exhausted", "")
