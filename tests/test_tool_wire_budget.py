"""Path C → native wire budget, using synthetic capabilities and no network."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from openai import AsyncOpenAI
import pytest

from core import llm_client
from core.model_registry import ModelClient
from core.tool_discovery import PREFIX, ToolDiscovery
from core.tool_dispatcher import _TOOL_REGISTRY, get_loop_direct_tool_names
from core.tool_runtime.registry import build_registry, temporary_registry
from tests.test_tool_loop import _make_pipeline, _patch_tool_loop_config
from tests.test_tool_schema_portable import _registry_tools

# Reviewed data only. This test cannot rewrite its own limits.
BASELINE = json.loads(Path(__file__).with_name("fixtures").joinpath("tool_wire_budget.json").read_text("utf-8"))
PHONE = "read_phone_usage"
PROTOCOLS = ("chat_completions", "responses", "anthropic_messages")
BASE_URL = "https://budget.invalid/v1"
CALLER = ("web_search", "device_workspace_list", "device_file_read",
          "generate_image", "list_self_wakeups", "get_ambient_state",
          "get_episodic", "read_artifact", "mcp_budget_search", PHONE)
# First and (where applicable) loaded request, before any business action.
CASES = {
    "chat": ("你好", "Hello", None),
    "recent": ("我刚在用什么软件？", "Which app did I just use?", "life"),
    "week": ("我这周在手机上用了多久？", "How much screen time this week?", "life"),
    "month": ("这个月的使用概览？", "Show my monthly phone usage.", "life"),
    "off": ("手机使用情况？", "Phone activity?", "life"),
    "file": ("读一下桌面的文件", "Read the desktop file.", "device_files"),
    "wake": ("有什么自唤醒计划？", "List your wakeups.", "character_plans"),
    "image": ("帮我画一张插画", "Please generate a portrait", None),
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sizes(text):
    return [len(text), len(text.encode())]


def _name(row):
    return row.get("function", row)["name"]


def _reply(protocol, loader):
    text = "收到，测试完成。"
    if protocol == "chat_completions":
        message = {"role": "assistant", "content": None if loader else text}
        if loader:
            message["tool_calls"] = [{"id": "call_1", "type": "function",
                                      "function": {"name": loader, "arguments": "{}"}}]
        return {"id": "chatcmpl-1", "object": "chat.completion", "created": 1, "model": "fixture",
                "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if loader else "stop"}]}
    if protocol == "responses":
        item = ({"type": "function_call", "call_id": "call_1", "name": loader, "arguments": "{}"}
                if loader else {"type": "message", "role": "assistant",
                                "content": [{"type": "output_text", "text": text, "annotations": []}]})
        return {"id": "resp_1", "object": "response", "model": "fixture",
                "created_at": 1, "status": "completed", "output": [item]}
    block = ({"type": "tool_use", "id": "call_1", "name": loader, "input": {}}
             if loader else {"type": "text", "text": text})
    return {"content": [block], "stop_reason": "tool_use" if loader else "end_turn"}


def _fixture(monkeypatch, language, enabled):
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[],
                                  categories=["info", "artifacts", "life", "media", "mcp", "memory"])
    cfg.update(prompt_language=language, scheduler={"owner_id": "tester"})
    monkeypatch.setattr("core.character_loader.load", lambda _: SimpleNamespace(presence_ext={}))
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **kw: "Fixture")
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: False)
    monkeypatch.setattr("core.agent_runtime.device_file_agent.allowed", lambda uid, cid: True)
    monkeypatch.setattr("core.image_gen.tools_enabled", lambda: True)
    monkeypatch.setattr("core.image_gen.exposed_preset_names", lambda _: [{"name": "fixture-pro"}])
    monkeypatch.setattr("core.image_gen.discovery_note", lambda _: "fixture-pro")
    monkeypatch.setitem(_TOOL_REGISTRY, "mcp_budget_search", {
        "category": "mcp", "mcp_server": "budget", "mcp_tool": "search", "description": "Synthetic MCP catalogue",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
    })
    if PHONE in _TOOL_REGISTRY:
        monkeypatch.setattr("core.perception.phone_usage.can_read", lambda uid, char_id: enabled)
        monkeypatch.setattr("core.perception.phone_usage.history_enabled", lambda char_id: enabled)


async def _capture(monkeypatch, language, protocol, case):
    zh, en, group = CASES[case]
    _fixture(monkeypatch, language, case != "off")
    requests, layers = [], []

    def transport(request):
        assert request.url.host == "budget.invalid"
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=_reply(protocol, PREFIX + group if len(requests) == 1 and group else None))

    chat_turn = llm_client.chat_turn

    async def observe(messages, tools, **kwargs):
        layers.append([m.copy() for m in messages if m["role"] == "system"])
        return await chat_turn(messages, tools, **kwargs)

    native = protocol == "anthropic_messages"
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        client = http if native else AsyncOpenAI(base_url=BASE_URL, api_key="fixture", http_client=http, max_retries=0)
        model = ModelClient(name="fixture", provider_kind="anthropic" if native else "openai",
                            model="fixture", tool_call_mode="function_calling", prompt_style="narrative",
                            params={"max_tokens": 64}, client=client, api_protocol=protocol,
                            base_url=BASE_URL, api_key="fixture")
        monkeypatch.setattr(llm_client, "get_model_client", lambda *a, **kw: model)
        monkeypatch.setattr(llm_client, "chat_turn", observe)
        await _make_pipeline().tools.run([{"role": "user", "content": zh if language == "zh" else en}],
                                         uid="tester", char_id="fixture_character", session_state=object(),
                                         allowed_tool_names=frozenset(CALLER))
    assert len(requests) == len(layers) == (2 if group else 1)
    for req, headings in zip(requests, layers):
        wire = _json({k: req[k] for k in ("input", "messages", "system") if k in req})
        for heading in headings:
            if wire.count(_json(heading["content"])[1:-1]) != 1:
                raise AssertionError(f"missing or duplicated at provider boundary: {heading.get('_layer')}")
    return [(r["tools"], l) for r, l in zip(requests, layers)]


def _limit(label, actual, baseline, extra=0, lengths=None):
    # A character allowance never buys more than three UTF-8 bytes.
    limit = [baseline[0] + extra, baseline[1] + 3 * extra]
    if actual[0] > limit[0] or actual[1] > limit[1]:
        raise AssertionError(f"{label}: [chars, bytes] {actual} > {limit}; changed tool lengths: {lengths}")


def _check(tools, layers, language, protocol, surface, enabled):
    expected = BASELINE["names"][surface]
    current = [_name(row) for row in tools]
    loaded = surface == "recent" and enabled
    # An unrelated direct definition can't replace another tool even at identical size.
    direct = sum(not name.startswith(PREFIX) for name in current)
    assert direct == sum(not name.startswith(PREFIX) for name in expected) + int(loaded), ("direct", current)
    assert [name for name in current if name != PHONE] == expected
    assert current.count(PHONE) == int(loaded)
    if not loaded:
        advertised = [_name(t) for t in tools if PHONE in _json(t)]
        assert advertised == (["load_tools_life"] if enabled else [])
    if not enabled and PHONE in _json(layers):
        raise AssertionError("phone reader leaked through routing text")

    wire = BASELINE["wire"][protocol + "/" + language]
    schema = _sizes(_json(tools))
    prior = wire["tools"][surface]
    changed = {_name(t): len(_json(t)) for t in tools if len(_json(t)) != wire["per_tool"].get(_name(t))}
    extra = 900 if loaded else (120 if enabled else 0)
    _limit("schema", schema, prior, extra, changed)

    reference = BASELINE["layers"][language]["image" if surface == "image" else "default"]
    assert [row.get("_layer") for row in layers] == ["11.6_tool_discovery", "11.5_tool_nudge"]
    combined, ceiling = list(schema), list(prior)
    for row in layers:
        key = row["_layer"]
        size = _sizes(row["content"])
        _limit(key, size, reference[key])
        for i in range(2):
            combined[i] += size[i]
            ceiling[i] += reference[key][i]
    _limit("combined", combined, ceiling, extra, changed)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ("zh", "en"))
@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_native_tool_wire_budget(monkeypatch, language, protocol):
    """Same public assets, real loader roundtrip, SDK serializers and outbound HTTP bytes."""
    for case in CASES:
        with monkeypatch.context() as patch:
            rows = await _capture(patch, language, protocol, case)
        for index, (tools, layers) in enumerate(rows):
            surface = "image" if case == "image" else "chat"
            if index:
                surface = case if case in ("file", "wake") else "recent"
            _check(tools, layers, language, protocol, surface, case != "off" and PHONE in _TOOL_REGISTRY)


def _sequence(rows):
    names = "\n".join(_name(row) for row in rows if _name(row) != PHONE)
    return sha256(names.encode()).hexdigest()


def test_static_tool_catalogue_budget(monkeypatch):
    """All builtins, not just the smaller, authenticated provider fixtures."""
    monkeypatch.setattr("core.prompt_language.language", lambda: "zh")
    catalogue = {}
    build_registry(catalogue)
    with temporary_registry(catalogue):
        tools = _registry_tools()
        surface = ToolDiscovery(tools, _TOOL_REGISTRY, direct=get_loop_direct_tool_names())
    # PK15: the synthetic, all-builtins catalogue includes a gated image action.
    # Keep the old sequence intact and pin the exact additional member and position.
    # Pin all three Dream reads and keep the complete pre-Dream ordering check.
    assert _sequence(tools) == "e039ad0692bfe9a638ae67cd3d00bf16975c74ab6b91f37858900ea98c48ad16"
    old_tools = [row for row in tools if _name(row) not in {"list_dreams", "search_dreams", "recall_dream"}]
    assert _sequence(old_tools) == "8a39603562e930127ec7e338f11deb24a2252aa094ece79c788851c0bab20296"
    previous = [row for row in old_tools if _name(row) != "attach_web_image"]
    assert _sequence(previous) == "5e06c74445304456b573957e7a29a9343bd984a3eebb70da3c4cd33211c68ccc"
    first = surface.schemas()
    assert len(first) <= 26 and len(surface.direct) <= 5
    assert PHONE not in [_name(t) for t in first]
    assert [_name(t) for t in first if "attach_web_image" in _json(t)] == ["load_tools_info"]
    assert _sequence(first) == "9b30c8000f72dd6bd0b9a6e8dd4bc828a2d1d0d7fa24016338959a81feeefb87"
    _limit("first", _sizes(_json(first)), [19536, 35924], 120)
    _limit("guidance", _sizes(surface.guidance()), [651, 1373])
    # No catalogue savings by silently erasing the name of an eligible tool.
    for group, members in surface.groups.items():
        entry = next(t for t in first if _name(t) == PREFIX + group)
        for member in members:
            if _name(member) not in entry["function"]["description"]:
                raise AssertionError(f"omitted {group} member: {_name(member)}")
    assert surface.load("load_tools_life", {})[1]
    loaded = surface.schemas()
    assert _sequence(loaded) == "4b58d56854208ff9352de046b8168840f2e30251e08be1384624cd2cef5cd3d4"
    _limit("loaded", _sizes(_json(loaded)), [21986, 38564], 900)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault,reason", [("copy", "schema"), ("promote", "direct")])
async def test_wire_gate_detects_regressions(monkeypatch, fault, reason):
    if fault == "copy":
        spec = _TOOL_REGISTRY["device_workspace_list"]
        monkeypatch.setitem(spec, "description", spec["description"] * 3)
    else:
        monkeypatch.setitem(_TOOL_REGISTRY["get_ambient_state"], "loop_direct", True)
    first, *_ = await _capture(monkeypatch, "zh", "chat_completions", "chat")
    with pytest.raises(AssertionError, match=reason):
        _check(*first, "zh", "chat_completions", "chat", PHONE in _TOOL_REGISTRY)


def test_web_image_discovery_requires_same_turn_session_and_principal(monkeypatch):
    from core.tools import web_image_attachment as web
    from core.tool_dispatcher import get_tools_schema

    name = "attach_web_image"
    _fixture(monkeypatch, "zh", True)

    def surface(uid="tester", char="fixture", autonomy=False):
        tools = get_tools_schema(categories=["info"], uid=uid, char_id=char,
                                 only_names=frozenset([name]), autonomy=autonomy)
        return ToolDiscovery(tools, _TOOL_REGISTRY, direct=get_loop_direct_tool_names())

    scope = SimpleNamespace(uid="tester", character_id="fixture", domain="reality")
    event = SimpleNamespace(actor="user", kind="user_message")
    grant = dict(scope=scope, provenance="mobile", live_channel="mobile", event_context=event)
    assert not surface().schemas()
    with web.bind_session("fixture-session"):
        with web.owner_turn(raw_text="/搜图 小猫", enabled=False, **grant):
            assert not surface().schemas()
        with web.owner_turn(raw_text="你好", enabled=True, **grant):
            assert not surface().schemas()
        with web.owner_turn(raw_text="/搜图 小猫", enabled=True, **grant):
            current = surface()
            assert [_name(t) for t in current.schemas()] == ["load_tools_info"]
            assert current.load("load_tools_info", {})[1]
            assert [_name(t) for t in current.schemas()] == [name]
            assert not surface(uid="other").schemas()
            assert not surface(char="other").schemas()
            assert not surface(autonomy=True).schemas()
            with web.bind_session("other-session"):
                assert not surface().schemas()
        assert not surface().schemas()
