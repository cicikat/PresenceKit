"""Calibrated aggregate-only fixture and native protocol requests. No snapshot dependency."""
import json
from types import SimpleNamespace

import httpx
from openai import AsyncOpenAI
import pytest

from core import llm_client, prompt_builder
from core.input_provenance import InputProvenance, bind
from core.memory.prompt_sources import Projection
from core.model_registry import ModelClient
from core.owner_chat.compact_discovery import LOADER
from core.prompt_assembly import category_of
from core.tool_discovery import CATEGORIES
from tests.test_pk20_orchestration import options, event, row
from tests.test_tool_wire_budget import _fixture, _reply, BASE_URL, PROTOCOLS, _make_pipeline


def _total(msgs):
    return sum(len(m["content"]) for m in msgs)


def _fill(count, size):
    return ["文" * (size // count + int(i < size % count)) for i in range(count)]


def _messages():
    char = SimpleNamespace(name="Fixture", system_prompt="我来自小世界。", description="纸船。",
                           personality="", scenario="", mes_example="{{user}}: 雨？\n{{char}}: 听。")
    history = [{"role": "assistant" if i % 2 else "user", "content": text,
                "_turn_id": str(i // 2), "timestamp": 1700000000} for i, text in enumerate(_fill(59, 13944 - 13))]
    ev = [event("synthetic-id-" + str(i).zfill(30), "旧事" + str(i) + "鱼" * 88) for i in range(6)]
    summaries = [(f"昨天的概述{i}：" + "纸"*54, ["synthetic-id-" + str(i).zfill(30), f"other-{i}"])
                 for i in range(11)]
    mid = Projection("\n".join(body + json.dumps(keys) for body, keys in summaries), summaries)
    msgs = prompt_builder.build(
        char, "tester", "你好", history, {}, {}, [], char_id="fixture_character", current_time="2026-12-13",
        event_search_result="\n".join(item["text"] for item in ev), typed_evidence=ev,
        mid_term_context=mid, thread_anchor_text=Projection("话题摘录：已经结束的旧事" + "旧"*300,
                                                           ["待办承诺：寄船"]), tags=set())[0]
    examples = [m for m in msgs if m.get("_layer") == "7_mes_example_item"]
    assert len(examples) == 4
    contents = _fill(24, 581 - _total([examples[0], examples[-1]]))
    offset = msgs.index(examples[1])
    msgs[offset:offset+2] = [row("7_mes_example_item", s, "assistant" if i % 2 else "user")
                             for i, s in enumerate(contents)]
    return msgs


def _reply_load(protocol, loader, args):
    data = _reply(protocol, loader)
    if loader and args:
        if protocol == "chat_completions":
            data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = json.dumps(args)
        elif protocol == "responses":
            data["output"][0]["arguments"] = json.dumps(args)
        else:
            data["content"][0]["input"] = args
    return data


def _chars(request):
    return len(json.dumps(request, ensure_ascii=False, separators=(",", ":")))


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_owner_aggregate_native_budget(monkeypatch, protocol):
    _fixture(monkeypatch, "zh", True)
    from core import config_loader
    cfg = config_loader.get_config()
    cfg["tool_exposure"]["path_c"]["categories"] = list(CATEGORIES)
    caps = [{"capability_id": "test-"+str(i).zfill(4), "effective": False,
             "agent_selected_state": "off", "effective_value": None,
             "grant": {"constraints": {"max": 3} if not i else {}}} for i in range(50)]
    monkeypatch.setattr("core.self_management.policy.feature_enabled", lambda: True)
    monkeypatch.setattr("core.self_management.policy.can_agent_manage", lambda *a: (True, ""))
    monkeypatch.setattr("core.self_management.service.view", lambda *a: {"revision": 7, "capabilities": caps})
    native = protocol == "anthropic_messages"
    requests, internal = [], []
    chat_turn = llm_client.chat_turn

    async def observe(messages, tools, **kwargs):
        internal.append(([m.copy() for m in messages], len(json.dumps(tools, ensure_ascii=False))))
        return await chat_turn(messages, tools, **kwargs)

    def transport(request):
        assert request.url.host == "budget.invalid"
        requests.append(json.loads(request.content))
        loading = len(requests) in {2, 4}
        name = LOADER if len(requests) == 4 else "load_tools_self_management"
        args = {"category": "self_management"} if name == LOADER else {}
        return httpx.Response(200, json=_reply_load(protocol, name if loading else None, args))

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        client = http if native else AsyncOpenAI(base_url=BASE_URL, api_key="fixture", http_client=http, max_retries=0)
        model = ModelClient(name="fixture", provider_kind="anthropic" if native else "openai",
                            model="fixture", tool_call_mode="function_calling", prompt_style="narrative",
                            params={"max_tokens": 64}, client=client, api_protocol=protocol,
                            base_url=BASE_URL, api_key="fixture")
        monkeypatch.setattr(llm_client, "get_model_client", lambda *a, **kw: model)
        monkeypatch.setattr(llm_client, "chat_turn", observe)
        with bind(InputProvenance("owner_channel", "offline", "desktop")):
            msgs = _messages()
            async def run():
                await _make_pipeline().tools.run(msgs, uid="tester", char_id="fixture_character",
                                                 session_state=object(), stable_owner_prompt_prefix=True)
            await run()
            before = internal[0][0]
            state_len = _total([m for m in before if m.get("_layer") == "11.4_self_management"])
            assert 0 < state_len < 8791
            caps[0]["effective_value"] = "值" * (8791 - state_len + 2)
            fill = 35707 - 265 - _total(before) - (8791 - state_len)
            assert fill >= 0
            msgs[-1:-1] = [row("5_profile", "资"*fill)]
            await run()
            cfg["tool_loop"].update(options("fixture_character"))
            await run()
    assert len(requests) == len(internal) == 5
    before, old_tool = internal[1]
    after, new_tool = internal[3]
    assert _total(before) == 35707 - 265
    assert _total([m for m in before if m.get("_layer") == "11.4_self_management"]) == 8791
    assert _total([m for m in before if m.get("_layer") == "9_history" and m["role"] != "system"]) == 13944
    assert len([m for m in after if m.get("_layer") == "7_mes_example_item"]) == 26
    assert _total([m for m in after if m.get("_layer") == "7_mes_example_item"]) == 581
    assert "test-0000" not in str(requests[3]) and "test-0000" in str(requests[4])
    assert "synthetic-id-" not in str(requests[3]) and "话题摘录" not in str(requests[3])
    assert "manage_self_capability" in str(requests[4]["tools"])
    assert '"max":3' in str(internal[4][0][-1]["content"])
    assert 0 < new_tool / 2.5 <= 1500 and _total(after)/1.7 + new_tool/2.5 <= 12000
    assert _chars(requests[3]["tools"]) / 2.5 <= 1500
    assert all(category_of(m.get("_layer")) == "current_message" for m in [after[-1]])
    protected = {"1.5_fact_boundary", "1_system_prompt", "2_char_desc", "7_mes_example_item"}
    assert [(m["role"], m["content"]) for m in after if m.get("_layer") in protected] == [
        (m["role"], m["content"]) for m in before if m.get("_layer") in protected]
    selected = ["11_author_note", "11.5_tool_nudge", "11.4_self_action_grounding",
                "11.6_tool_discovery", "thread_anchor", "mid_term", "6b_event_search", "9_history"]
    print(protocol, "layers", [(_total([m for m in before if m.get("_layer")==k]),
                               _total([m for m in after if m.get("_layer")==k])) for k in selected],
          "messages/tools", _total(before), old_tool, _total(after), new_tool, "wire",
          [_chars(r) for r in requests[1:]], "wire_tools", _chars(requests[3]["tools"]))
