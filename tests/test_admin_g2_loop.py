"""Admin card 11: real settings endpoints, prompt and scheduling consumers."""
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import yaml

from admin.routers import settings_tool_loop as router
from core import config_loader
from core.owner_chat.tool_loop_prompt import prepare_loop_messages
from core.owner_chat.tool_loop_steps import LoopBudget, steps_deadline
from core.tools.tool_result import ToolResult, sanitize_for_prompt, to_tool_result


@pytest.fixture
def panel(sandbox, tmp_path, monkeypatch):
    path = tmp_path / "loop.yaml"
    path.write_text("tool_loop: {}\n", encoding="utf-8")

    def read():
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def seed(**values):
        path.write_text(yaml.safe_dump({"tool_loop": values}), encoding="utf-8")

    monkeypatch.setattr(router, "CONFIG_FILE", path)
    monkeypatch.setattr(router, "_chat_preset_supports_fc", lambda: True)
    monkeypatch.setattr(config_loader, "get_config", read)
    monkeypatch.setattr(config_loader, "reload_config", read)
    monkeypatch.setattr(router, "get_config", read)
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "synthetic-admin-loop")
    app = FastAPI()
    app.include_router(router.router)
    with TestClient(app) as api:
        api.headers["Authorization"] = "Bearer synthetic-admin-loop"
        yield api, read, seed


def prompts(cfg, note=""):
    result = prepare_loop_messages(
        [{"role": "user", "content": "Hi"}], loop_context={"messages": []},
        uid="fixture", char_id="fixture_a", discovery=Obj(groups={}, loaded=set()),
        image_hint="", media_refs=[], tool_call_required=False, required_tool_names=[],
        self_management_context=None, tool_names=set(), cfg=cfg, mcp_opaque_params_note=note,
    )
    return [row["content"] for row in result if row.get("_layer") == "11.5_tool_nudge"]


PATH = "/settings/tool-loop"


@pytest.mark.parametrize("cfg,enabled", [({}, True), ({"nudge_hint": ""}, False),
                         ({"nudge_hint": False}, False), ({"nudge_hint": "legacy"}, True)])
def test_real_preview_and_legacy_preservation(panel, cfg, enabled):
    api, read, seed = panel
    seed(**cfg)
    assert bool(prompts(cfg)) == enabled
    assert "legacy" not in "".join(prompts(cfg))
    data = api.get(PATH).json()
    assert data["nudge_enabled"] == enabled
    assert prompts({}) == [data["nudge_preview"]]
    assert prompts({}, "MCP") == [data["nudge_preview"] + "\n\nMCP"]
    assert api.post(PATH, json={"retry_max_steps": 1}).status_code == 200
    assert read()["tool_loop"] == dict(cfg, retry_max_steps=1)
    assert api.post(PATH, json={"nudge_enabled": not enabled}).status_code == 200
    assert bool(prompts(read()["tool_loop"])) != enabled


def test_budget_dispatch_and_ingress(panel, monkeypatch):
    api, read, seed = panel
    seed(prompt_orchestration={"enabled": True, "character_ids": ["other"]})
    body = {"max_steps": 3, "total_timeout_s": 20, "closing_reserve_s": 30,
            "read_max_steps": 8, "retry_max_steps": 0, "slim_executor_enabled": True,
            "slim_executor_categories": ["memory"]}
    assert api.post(PATH, json=body).status_code == 200
    data = api.get(PATH).json()
    cfg = read()["tool_loop"]
    budget = LoopBudget.from_config(cfg, cfg["max_steps"])
    from core.owner_chat import tool_loop_steps, prompt_cache_layout
    monkeypatch.setattr(tool_loop_steps, "time", Obj(monotonic=lambda: 0))
    assert bool(prompt_cache_layout.authenticated_desktop_layout_options())
    assert not data["stable_owner_prompt_prefix"]
    state = data["effective"]
    assert state["orchestration_entry"] and not state["orchestration_character"]
    assert state["read_steps"] == min(budget.max_business_steps, budget.read_max_steps) == 3
    assert state["write_steps"] == budget.write_max_steps == 3
    assert state["retry_steps"] == budget.retry_max_steps == 0
    assert state["reserve_s"] == 20 - steps_deadline(20, cfg) == 4
    assert state["write_inherits"] and not state["read_inherits"]
    assert not state["executor_configured"]


@pytest.mark.parametrize("patch", [
    {"read_max_steps": -1}, {"write_max_steps": 100}, {"retry_max_steps": 5},
    {"closing_reserve_s": -1}, {"slim_executor_categories": ["made-up"]},
    {"nudge_hint": "legacy", "nudge_enabled": False},
])
def test_bad_advanced_settings_do_not_partially_apply(panel, patch):
    api, read, _ = panel
    before = read()
    assert api.post(PATH, json=dict(patch, enabled=True)).status_code == 422
    assert read() == before


def layer10(result):
    import core.prompt_builder  # initialise the production facade before its layers
    from core.prompt_signal_layers import build_tool_layers
    ctx = Obj(user_id="fixture", char_id="fixture_a", character=Obj(name="Fixture"),
              tool_result=result, action_trace_entries=[], tool_result_status="tool_executed",
              tool_result_generated_at=None, tool_call_required=False, required_tool_names=[],
              hardware_jobs_text=None)
    state = Obj(ctx=ctx, messages=[])
    build_tool_layers(state)
    return next(m["content"] for m in state.messages if m.get("_layer") == "10_tool_result")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["plain", "mcp", "structured", "precut"])
async def test_dispatch_to_actual_layer(sandbox, monkeypatch, kind):
    from core import tool_dispatcher as td
    from core.mcp_client import _format_result
    name = "mcp__fixture__lookup" if kind == "mcp" else "get_time"
    size = 4000 if kind == "mcp" else 2000
    tail = "BOUNDARY"
    text = "x" * (size - len(tail)) + tail
    data = {
        "plain": text + "hidden",
        "mcp": _format_result(Obj(content=[Obj(text=text + "hidden")])),
        "structured": ToolResult(raw_data="private-raw", safe_summary=text),
        "precut": ToolResult(raw_data="private-raw", safe_summary=sanitize_for_prompt(text + "hidden")),
    }[kind]
    monkeypatch.setitem(td._TOOL_REGISTRY, name, {"func": AsyncMock(return_value=data),
                        "category": "info", "effect": "read", "parameters": {"type": "object"}})
    monkeypatch.setattr("core.tool_runtime.invoker.invoke", AsyncMock(return_value=data))
    result = await td.execute_structured(name, {}, "fixture", "fixture", False, None, origin="user_live",
                                         char_id="fixture_a", bypass_read_log=True)
    assert result.status == "tool_executed"
    assert tail in result.result
    prompt = layer10(result.result)
    assert tail in prompt and "hidden" not in prompt and "private-raw" not in prompt
    assert prompt.count("已截断") == int(kind != "structured")


def test_untrusted_text_prefix_does_not_bypass_cap(sandbox):
    text = "工具已执行：mcp__fixture__lookup，结果：" + "x" * 2010 + "hidden"
    assert "hidden" not in layer10(text)


def test_oversized_structured_pagination_keeps_only_existing_cursor(sandbox):
    summary = json.dumps(dict(items=["x"*3000], next_cursor="fixture-next"))
    wrapped = to_tool_result(summary)
    assert wrapped.meta.get("truncated") is True
    safe = json.loads(wrapped.safe_summary)
    assert safe["truncated"] and safe["next_cursor"] == "fixture-next"
    assert len(wrapped.safe_summary) <= 2040


@pytest.mark.parametrize("route,configured", [("dedicated", True), ("wrong_mode", False), ("inherit", False)])
def test_role_effective_route_agrees_with_prepare_reads(panel, monkeypatch, route, configured):
    from core.owner_chat.slim_dispatch import prepare_reads
    from core.tool_runtime.registry import _TOOL_REGISTRY

    api, read, seed = panel
    seed(enabled=True, stable_owner_prompt_prefix=False,
         slim_executor={"enabled": True, "categories": ["memory"]},
         prompt_orchestration={"enabled": True, "character_ids": ["fixture_a"]})
    mp = {"active_routing": "other", "routing_profiles": {
        "other": {"chat": "general"},
        "fixture": {"chat": "general", **({} if route == "inherit" else {"tool_executor": "mini"})},
    }, "presets": {"general": {"model": "general"},
                   "mini": {"model": "test", "tool_call_mode": "text" if route == "wrong_mode" else "function_calling"}}}
    monkeypatch.setattr("core.character_context.routing_character_id", lambda: "fixture_a")
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: mp)
    monkeypatch.setattr("core.model_registry._char_model_routing", lambda char_id: "fixture" if char_id == "fixture_a" else "other")
    monkeypatch.setattr("core.model_registry.get_model_client", lambda *_a, **_kw: pytest.fail("not a model call"))
    monkeypatch.setitem(_TOOL_REGISTRY, "search_events", {"category": "memory", "effect": "read"})
    monkeypatch.setitem(_TOOL_REGISTRY, "space_get", {"category": "self", "effect": "read"})
    data = api.get(PATH).json()["effective"]
    assert data["orchestration_character"] and data["category_filter"] == ["memory"]
    assert data["executor_configured"] is configured
    tools = [{"name": "search_events"}, {"name": "space_get"}, {"name": "space_add_item"}]
    plan, _ = prepare_reads(read()["tool_loop"], "fixture_a", tools, _TOOL_REGISTRY, eligible=True, single=True)
    assert bool(plan) is configured
    if plan:
        assert list(plan.schemas) == ["search_events"]
    assert prepare_reads(read()["tool_loop"], "fixture_a", [], _TOOL_REGISTRY, eligible=True)[0] is None


def test_legacy_false_string_retains_truth_semantics_and_null_restores_limit(panel):
    api, read, seed = panel
    seed(nudge_hint="false", read_max_steps=1, max_steps=4)
    assert api.get(PATH).json()["nudge_enabled"] is True
    assert api.post(PATH, json={"read_max_steps": None}).status_code == 200
    assert read()["tool_loop"] == {"max_steps": 4, "nudge_hint": "false"}
    assert api.get(PATH).json()["effective"]["read_steps"] == 4


def test_bounded_receipt_keeps_metadata_without_using_raw_data(sandbox):
    from core.tools.tool_result import DispatchedSummary
    marker = {"kind": "test"}
    body = "X" * 2000 + "not-in-budget"
    result = ToolResult("private-raw", body, meta={"continuity_receipt": marker})
    value = DispatchedSummary.wrap("receipt:" + body, "get_time", result)
    prompt = layer10(value)
    assert value.continuity_receipt == marker
    assert "receipt:" + "X"*2000 in prompt
    assert "not-in-budget" not in prompt and "private-raw" not in prompt
    assert prompt.count("已截断") == 1
    assert "next_cursor" not in prompt
