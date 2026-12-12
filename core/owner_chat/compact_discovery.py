"""One native loader over the already-filtered ToolDiscovery groups."""
from __future__ import annotations

import json
from copy import deepcopy

from core.prompt_language import choose, text
from core.tool_discovery import DISCOVERY_GROUPS, PREFIX, ToolDiscovery

LOADER = PREFIX + "category"


def _name(schema):
    return (schema.get("function") or schema)["name"]


class Directory(ToolDiscovery):
    def __init__(self, tools, registry, *, notes, management, plan, direct=frozenset()):
        super().__init__(tools, registry, notes=notes)
        grouped = {_name(t) for group in self.groups.values() for t in group}
        self.direct = [deepcopy(t) for t in tools if _name(t) in direct and _name(t) not in grouped]
        self.management = management
        self.plan = plan
        for schema in self.groups.get("memory", []):
            fn = schema.get("function") or schema
            if fn["name"] == "search_events":
                fn["description"] = fn.get("description", "") + choose(
                    " query 可填本轮 r… 序号或 YYYY-MM-DD；多条按序号选，过期重查。",
                    " query accepts a turn-local r… reference or YYYY-MM-DD; select among matches, re-search stale refs.")
            if fn["name"] in {"expand_event_window", "get_related_events"}:
                fn["description"] = fn.get("description", "") + choose(
                    " event_id 可填本轮 r… 序号。", " event_id accepts a current r… reference.")

    def guidance(self):
        lines = [choose("按需调用 load_tools_category(category)，加载后才传业务参数。仅列出本轮可用类别：",
                        "Load definitions via load_tools_category(category) before passing business arguments:")]
        for category, label in DISCOVERY_GROUPS.items():
            if category in self.groups and category not in self.loaded:
                lines.append(f"{category}: {text(label)}")
        if self.plan:
            lines.append(choose("一次只读查询用 dispatch_tool_task；多步、判断和改写自己加载执行。",
                                "Use dispatch_tool_task for a single read. Load tools for reasoning, writes or multiple steps."))
        return "\n".join(lines)

    def schemas(self):
        result = list(self.direct)
        pending = sorted(self.groups.keys() - self.loaded)
        if pending:
            result.append({"type": "function", "function": {
                "name": LOADER, "description": choose("仅加载一类工具定义和当前限制。", "Load one category and current limits."),
                "parameters": {"type": "object", "properties": {
                    "category": {"type": "string", "enum": pending}},
                    "required": ["category"], "additionalProperties": False},
            }})
        for category in sorted(self.loaded):
            result.extend(self.groups.get(category, ()))
        return deepcopy(result)

    def load(self, name, arguments):
        if (name != LOADER or not isinstance(arguments, dict) or set(arguments) != {"category"}
                or not isinstance(arguments["category"], str)):
            return "", False
        group = arguments["category"]
        if group not in self.groups:
            return "", False
        result, ok = super().load(PREFIX + group, {})
        if not ok:
            return result, False
        from core.tools.tool_result import frame_tool_message
        if self.notes.get(group):
            result += "\n" + frame_tool_message(self.notes[group])
        if group == "self_management" and self.management is not None:
            state = {"revision": self.management["revision"],
                     "capabilities": [{k: v for k, v in row.items() if k != "constraints" or v}
                                      for row in self.management["capabilities"]]}
            result += choose("\n仅限清单，空限制省略。用当前 revision、新 action_id；操作后核实有效状态。",
                             "\nListed grants only; empty constraints omitted. Use this revision, new action_id and verify effective state.")
            result += "\n" + frame_tool_message(json.dumps(state, ensure_ascii=False, separators=(",", ":")))
        return result, True

    def escalate(self, name):
        """Expose the exact original schema, not an executor-authored replacement."""
        for category, group in self.groups.items():
            if any(_name(schema) == name for schema in group):
                self.loaded.add(category)
                return
