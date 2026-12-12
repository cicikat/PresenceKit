"""One optional native control, after owner/character/model exposure filters."""
from __future__ import annotations

import time
from copy import deepcopy
from dataclasses import dataclass

from core.owner_chat.dispatch_packet import DISPATCH_TOOL_SCHEMA, DispatchPacket
from core.owner_chat.slim_executor import SlimExecutor
from core.tool_grading import GRADE_A, grade_tool


_READS = frozenset({"space_get", "self_list", "self_read", "list_self_wakeups", "search_events"})


def _read(name, spec):
    return (name in _READS and not spec.get("dangerous") and not spec.get("private_context_flag")
            and grade_tool(name, spec) == GRADE_A
            and (spec.get("effect") == "read" or (name == "search_events" and not spec.get("effect"))))


@dataclass(frozen=True)
class ReadPlan:
    preset: str
    schemas: dict

    def control(self):
        schema = deepcopy(DISPATCH_TOOL_SCHEMA)
        props = schema["function"]["parameters"]["properties"]
        props["tool_allowlist"]["items"]["enum"] = sorted(self.schemas)
        return schema


def prepare_reads(cfg, char_id, tools, registry, *, eligible):
    """Use the complete filtered surface BEFORE folding, never the global catalogue."""
    slim = cfg.get("slim_executor") or {}
    if not slim.get("enabled"):
        return None, "disabled"
    if not eligible:
        return None, "ineligible"
    from core.model_registry import resolve_category_info, _get_preset_config
    from core.tool_presets import resolve_tool_allowlist
    try:
        info = resolve_category_info("tool_executor", char_id=char_id)
        if info["source"] != "category":
            return None, "unconfigured"
        name = info["effective_preset"]
        preset = _get_preset_config()["presets"][name]
        if (not preset.get("model") or preset.get("api_protocol") == "systemone"
                or preset.get("tool_call_mode", "function_calling") != "function_calling"):
            return None, "incompatible"
        worker_allow, _ = resolve_tool_allowlist(cfg, preset)
        categories = set(slim.get("categories") or ())
        schemas = {}
        for item in tools:
            schema = item.get("function") or item
            key = schema["name"]
            spec = registry.get(key) or {}
            if (not _read(key, spec) or (categories and spec.get("category") not in categories)
                    or (worker_allow is not None and key not in worker_allow)):
                continue
            schemas[key] = {**spec, "parameters": schema.get("parameters"), "description": schema.get("description", "")}
        return (ReadPlan(name, schemas), "offered") if schemas else (None, "no_eligible_reads")
    except Exception:
        return None, "route_invalid"


class _StopReads(Exception):
    pass


async def run_reads(plan, arguments, *, char_id, registry, llm_client, call_tool, budget, deadline, route):
    """Return evidence only, never worker prose. No re-entry into an earlier turn."""
    from core.tools.tool_result import frame_tool_message, to_tool_result

    try:
        packet = DispatchPacket.from_arguments(arguments)
        allowed = frozenset(packet.tool_allowlist)
        invalid = (not allowed <= plan.schemas.keys() or len(allowed) != len(packet.tool_allowlist)
                   or not packet.params_draft.keys() <= allowed or packet.validate(plan.schemas))
    except (ValueError, TypeError, OverflowError):
        invalid = True
    if invalid:
        return "invalid_packet", []
    remaining = min(budget.read_max_steps - budget.read_steps, budget.max_business_steps - budget.business_steps)
    packet.max_steps = min(packet.max_steps, remaining)
    evidence = []
    status = "worker_failed"

    async def _turn(messages, tools):
        if deadline is not None and time.monotonic() >= deadline:
            raise _StopReads("deadline")
        if route:
            route.phase = "executor"
        return await llm_client.chat_turn(
            messages, tools, call_category="tool_executor", executor_preset=plan.preset, char_id=char_id,
        )

    async def _execute(name, args):
        if name not in allowed or not _read(name, registry.get(name) or {}):
            raise _StopReads("denied")
        if len(evidence) >= packet.max_steps or (deadline is not None and time.monotonic() >= deadline):
            raise _StopReads("read_limit")
        result = await call_tool(
            {"name": name, "arguments": args, "id": f"read-{len(evidence)}"},
            index=1, total=1, origin="assistant_loop", delegate=allowed,
        )
        if result.status != "tool_executed" or result.confirmation_request:
            raise _StopReads("unknown" if result.status == "outcome_unknown" else "read_failed")
        summary = to_tool_result(result.result, meta={"tool_name": name}).safe_summary
        evidence.append({"tool": name, "result": summary})
        return {"status": result.status, "result": frame_tool_message(summary)}

    try:
        outcome = await SlimExecutor(llm_turn=_turn, execute_tool=_execute).run(packet, registry=plan.schemas)
        status = outcome.status
    except _StopReads as exc:
        status = str(exc)
    except Exception:
        # Never log a private packet, model exception body or tool result.
        pass
    return status, evidence
