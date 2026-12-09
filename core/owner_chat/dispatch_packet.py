"""Dispatch packet: the main model's work order to the slim executor.

The main model (full persona / memory / history) decides *what* is to be done
and issues one packet; the slim executor only carries it out inside the
packet's allowlist. Format mirrors the sandbox worker brief
(Task / Context / Expected outputs / Limits) with the three additions the
tool-loop slimming order requires: an explicit tool allowlist, the main
model's draft params, and the memory constraints the executor must obey.

Authority rules (cici, 2026-12-09):
- The main model has maximum authority. ``memory_constraints`` are binding
  *as written in the packet* — the main model may paraphrase, rewrite, merge
  or select from its memory; the executor must follow the packet version and
  must never reach past the packet into memory to overrule it.
- Fail-closed applies only to the packet itself: when the packet lacks the
  information needed to act (no command, empty allowlist, a tool whose
  required params are neither drafted nor fillable, a B-grade tool without
  supplied content), validation/execution stops with
  ``insufficient_constraint`` instead of guessing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

DISPATCH_TOOL_NAME = "dispatch_tool_task"

# Schema exposed to the main model for the dispatch step. Only this one
# meta-tool is offered on the slim path's first step, instead of the full
# registry surface.
DISPATCH_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": DISPATCH_TOOL_NAME,
        "description": (
            "把一件需要用工具完成的事派给执行器去办。你只需写清：要做什么（command）、"
            "允许用哪些工具（tool_allowlist，只写本件事真正需要的）、你已定好的参数"
            "（params_draft）、执行时必须遵守的记忆约束（memory_constraints，以你写的版本为准）、"
            "以及什么算做完（success_criteria）。执行器只在你给的工具范围内行动，"
            "缺信息会停下回报，不会自己翻记忆或扩权。凡成品内容要带你的语气/判断的工具"
            "（写记忆、发消息、写文件等），把完整内容放进 params_draft 并把 "
            "content_supplied 设为 true，执行器只负责投递。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "这一单要做什么（自然语言，你的原话）"},
                "tool_allowlist": {
                    "type": "array", "items": {"type": "string"},
                    "description": "本单允许使用的工具名，只含本单需要的（建议同一类内）",
                },
                "params_draft": {
                    "type": "object",
                    "description": "已定的参数，按工具名组织：{工具名: {参数: 值}}",
                },
                "memory_constraints": {
                    "type": "array", "items": {"type": "string"},
                    "description": "执行器必须逐条遵守的约束（格式要求、对象、禁忌等），以此版本为准",
                },
                "success_criteria": {"type": "string", "description": "什么算做完"},
                "content_supplied": {
                    "type": "boolean",
                    "description": "B 类工具的成品内容是否已在 params_draft 中给全（只投递不代写时为 true）",
                },
                "max_steps": {"type": "integer", "description": "执行器最多迭代步数，默认 3，硬顶 5"},
            },
            "required": ["command", "tool_allowlist"],
        },
    },
}

MAX_PACKET_STEPS = 5
DEFAULT_PACKET_STEPS = 3


@dataclass
class DispatchPacket:
    command: str
    tool_allowlist: list[str]
    params_draft: dict[str, dict[str, Any]] = field(default_factory=dict)
    memory_constraints: list[str] = field(default_factory=list)
    success_criteria: str = ""
    content_supplied: bool = False
    max_steps: int = DEFAULT_PACKET_STEPS

    @classmethod
    def from_arguments(cls, args: Any) -> "DispatchPacket":
        """Build a packet from a dispatch tool call's arguments (dict or JSON str)."""
        if isinstance(args, str):
            args = json.loads(args) if args.strip() else {}
        if not isinstance(args, dict):
            args = {}
        allowlist = args.get("tool_allowlist") or []
        if isinstance(allowlist, str):
            allowlist = [allowlist]
        params = args.get("params_draft") or {}
        if not isinstance(params, dict):
            params = {}
        constraints = args.get("memory_constraints") or []
        if isinstance(constraints, str):
            constraints = [constraints]
        try:
            max_steps = int(args.get("max_steps") or DEFAULT_PACKET_STEPS)
        except (TypeError, ValueError):
            max_steps = DEFAULT_PACKET_STEPS
        return cls(
            command=str(args.get("command") or "").strip(),
            tool_allowlist=[str(name).strip() for name in allowlist if str(name).strip()],
            params_draft={str(k): (v if isinstance(v, dict) else {}) for k, v in params.items()},
            memory_constraints=[str(c).strip() for c in constraints if str(c).strip()],
            success_criteria=str(args.get("success_criteria") or "").strip(),
            content_supplied=bool(args.get("content_supplied")),
            max_steps=max(1, min(max_steps, MAX_PACKET_STEPS)),
        )

    def validate(self, registry: dict) -> list[str]:
        """Return the list of packet-level gaps; empty means executable.

        Fail-closed scope is the packet only: unknown tools, an empty
        allowlist, a missing command, or a B-grade tool dispatched without
        supplied content are packet defects, not executor judgement calls.
        """
        gaps: list[str] = []
        if not self.command:
            gaps.append("command 为空：派单没有说明要做什么")
        if not self.tool_allowlist:
            gaps.append("tool_allowlist 为空：没有授权任何工具")
            return gaps
        from core.tool_grading import grade_tool, GRADE_B, GRADE_C
        for name in self.tool_allowlist:
            spec = registry.get(name)
            if spec is None:
                gaps.append(f"工具 {name} 不在注册表中")
                continue
            grade = grade_tool(name, spec)
            if grade == GRADE_C:
                gaps.append(f"工具 {name} 是开放类（C），不走瘦执行器")
            elif grade == GRADE_B and not self.content_supplied:
                required = (
                    (spec.get("parameters") or {}).get("required") or []
                )
                drafted = self.params_draft.get(name) or {}
                missing = [key for key in required if key not in drafted]
                if missing:
                    gaps.append(
                        f"B 类工具 {name} 缺主模型给全的参数/内容：{', '.join(missing)}"
                        "（执行器只投递不代写）"
                    )
        return gaps

    def render_brief(self) -> str:
        """Render the packet the way the executor sees it (sandbox-brief shape)."""
        parts = [f"Task: {self.command}"]
        if self.tool_allowlist:
            parts.append("Allowed tools (only these): " + ", ".join(self.tool_allowlist))
        drafted = {k: v for k, v in self.params_draft.items() if v}
        if drafted:
            parts.append(
                "Params already decided by the main model (use as-is, only fill gaps): "
                + json.dumps(drafted, ensure_ascii=False)
            )
        if self.memory_constraints:
            parts.append(
                "Memory constraints — binding exactly as written here; follow every one, "
                "do not look past this packet for other versions:\n"
                + "\n".join(f"- {item}" for item in self.memory_constraints)
            )
        if self.success_criteria:
            parts.append(f"Done when: {self.success_criteria}")
        parts.append(
            f"Limits: max {self.max_steps} steps. Return structured results only; "
            "never write user-facing prose."
        )
        return "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command,
            "tool_allowlist": list(self.tool_allowlist),
            "params_draft": self.params_draft,
            "memory_constraints": list(self.memory_constraints),
            "success_criteria": self.success_criteria,
            "content_supplied": self.content_supplied,
            "max_steps": self.max_steps,
        }
