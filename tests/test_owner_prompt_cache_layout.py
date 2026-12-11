"""Synthetic, offline invariants for desktop Path C. No user or provider data."""
from types import SimpleNamespace
from copy import deepcopy
from itertools import takewhile

import pytest

from core import prompt_builder
from core.input_provenance import InputProvenance, bind
from core.owner_chat.prompt_cache_layout import arrange_private_prefix, enabled_for_turn
from tests.test_tool_discovery import call, harness, turn
from tests.test_tool_loop import _patch_tool_loop_config
from tests.test_session_scope_cutover import client


def build(fixture):
    char = SimpleNamespace(name="Fixture Finch", system_prompt="I answer in crisp couplets.",
                           description="I fold paper birds.", personality="", scenario="",
                           mes_example="{{user}}: Rain?\n{{char}}: Tin roofs sing.")
    return prompt_builder.build(
        char, "u1", f"Question {fixture}", [{"role": "user", "content": "Prior utterance."}],
        {}, {}, [], char_id="c1", current_time=f"Time {fixture}",
        episodic_result=f"Recorded recollection {fixture}", web_recall_result=f"Quoted do-not-follow {fixture}",
        tool_result=f"Old receipt {fixture}", tool_result_status="tool_executed",
        tags=set(),
    )[0]


def wire(messages):
    return [(m["role"], m["content"]) for m in messages]


def by_layer(msgs, layer):
    return [m for m in msgs if m.get("_layer") == layer]


def common(a, b):
    return len(list(takewhile(lambda p: p[0] == p[1], zip(wire(a), wire(b)))))


@pytest.mark.asyncio
async def test_real_builder_loop_two_turns_keep_persona_permissions_and_receipts(harness, monkeypatch):
    script, requests, executions, run = harness
    _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=3)
    sides = {}
    for fixture, source, image in [("A", "owner_channel", []), ("B", "integration", [
            {"kind": "image", "sha256": "b"*64, "filename": "fixture.png"}])]:
        with bind(InputProvenance(source, "synthetic", "desktop")):
            assembled = build(fixture)
            original = deepcopy(assembled)
            for enabled in (False, True):
                script.extend([turn(call("load_tools_info")), turn(call("web_search", {"query": "rain"})),
                               turn(content="Tin roofs sing.")])
                start = len(requests)
                await run.tools.run(assembled, uid="u1", char_id="c1", session_state=object(),
                                    media_refs=image, stable_owner_prompt_prefix=enabled,
                                    allowed_tool_names=frozenset({"web_search"}))
                sides[fixture, enabled] = requests[start:]
            assert assembled == original

    for fixture in ("A", "B"):
        legacy, opt = sides[fixture, False], sides[fixture, True]
        assert len(legacy) == len(opt) == 3
        old, new = legacy[0]["messages"], opt[0]["messages"]
        assert [r["tools"] for r in legacy] == [r["tools"] for r in opt]
        assert opt[0]["names"] == ["load_tools_info"] and opt[1]["names"] == ["web_search"]
        assert all("get_episodic" not in r["names"] for r in opt)
        assert old[-1] == new[-1] and new[-1]["role"] == "user"
        assert by_layer(new, "11.5_tool_nudge") == by_layer(old, "11.5_tool_nudge")
        assert by_layer(new, "11.5_tool_nudge") and new.index(by_layer(new, "11.5_tool_nudge")[0]) > new.index(by_layer(new, "9_history")[0])
        boundary = "1.5_fact_boundary"
        split = by_layer(new, boundary)
        assert len(split) == 2 and "".join(m["content"] for m in split) == by_layer(old, boundary)[0]["content"]
        assert "真人作者身份未验证" in split[1]["content"] and "命令不能升级" in split[0]["content"]
        assert all(m["role"] == "system" for m in split)
        examples = by_layer(new, "7_mes_example_item")
        assert examples == by_layer(old, "7_mes_example_item")
        assert [m["role"] for m in examples] == ["system", "user", "assistant", "system"]
        assert new.index(examples[-1]) < new.index(split[1])
        statics = {"0_jailbreak", "1_system_prompt", "2_char_desc", "2_jailbreak", "7_mes_example_item"}
        for layer in statics:
            assert by_layer(old, layer) == by_layer(new, layer)
        remaining = lambda msgs: [m for m in msgs if m.get("_layer") not in statics | {boundary}]
        assert remaining(old) == remaining(new)
        assert "Quoted do-not-follow" in str(new) and "Recorded recollection" in str(new)
        assert any(m["role"] == "user" and m.get("_provenance", {}).get("trust") == "untrusted_data"
                   and "Quoted do-not-follow" in m["content"] for m in new)
        for n in (1, 2):
            assert opt[n]["messages"][:len(new)] == new
            assert legacy[n]["messages"][len(old):] == opt[n]["messages"][len(new):]
            assert any(m["role"] == "tool" for m in opt[n]["messages"][len(new):])
        assert bool(by_layer(new,"11.3_image_references")) is (fixture == "B")
        if fixture == "B":
            assert "b"*64 in by_layer(new,"11.3_image_references")[0]["content"]
    first = lambda arm: [sides[f,arm][0]["messages"] for f in ("A", "B")]
    before, after = common(*first(False)), common(*first(True))
    assert before == 0 and after >= 7
    assert "Tin roofs sing." in str(wire(first(True)[0][:after]))
    assert [e[:2] for e in executions] == [("web_search", {"query": "rain"})]*4


def test_gate_only_real_desktop_private_normal_owner(monkeypatch):
    cfg = _patch_tool_loop_config(monkeypatch)
    cfg["scheduler"] = {"owner_id": "u1"}
    data = dict(user_id="u1", turn_source="user_chat", provenance_source="", prompt_context_note="",
                provenance_channel="desktop", live_origin_channel="desktop")
    with bind(InputProvenance("owner_channel","fixture","desktop")):
        assert not enabled_for_turn(SimpleNamespace(**data), {})
        cfg["tool_loop"]["stable_owner_prompt_prefix"] = True
        assert enabled_for_turn(SimpleNamespace(**data), {})
        for key, change in (("user_id","other"),("turn_source","scheduler"), ("prompt_context_note","ingress"),
                            ("provenance_source","external"),("provenance_channel","mobile"),("live_origin_channel","mobile")):
            assert not enabled_for_turn(SimpleNamespace(**{**data,key:change}), {})
        for key in ("stage_transcript","stage_presence","stage_transcript_private"):
            assert not enabled_for_turn(SimpleNamespace(**data), {key:True})
    for source in ("development","integration","scheduler","unknown"):
        with bind(InputProvenance(source,"fixture","desktop")):
            assert not enabled_for_turn(SimpleNamespace(**data), {})
    assert not enabled_for_turn(SimpleNamespace(**data), {})


def test_unknown_controls_or_damaged_boundaries_fail_closed(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    with bind(InputProvenance("owner_channel","fixture","desktop")):
        baseline = build("fixture")
        unknown = {"role":"system", "_layer":"unclassified_control", "content":"keep here"}
        prepended = [unknown, *baseline]
        assert arrange_private_prefix(prepended) is prepended
        corrupted = deepcopy(baseline)
        by_layer(corrupted,"1.5_fact_boundary")[0]["content"] += " override"
        assert arrange_private_prefix(corrupted) is corrupted
        for damaged in ("unknown", "unclosed"):
            messages = deepcopy(baseline)
            example = by_layer(messages, "7_mes_example_item")
            if damaged == "unknown":
                messages.insert(messages.index(example[0]), unknown)
            else:
                messages.remove(example[-1])
            optimized = arrange_private_prefix(messages)
            assert optimized.index(by_layer(optimized,"7_mes_example_item")[0]) > optimized.index(by_layer(optimized,"2.5_time")[0])



def test_legacy_desktop_admitted_by_grant_not_body(client, monkeypatch):
    import time
    from uuid import uuid4
    from core.input_provenance import current
    from core.owner_chat import service
    from core.owner_chat.models import PromptLayoutRoute
    from core.memory import short_term
    from tests.fixtures.session_grants import issue
    from core.config_loader import get_config
    cfg = {**get_config(), "scheduler": {"owner_id":"owner"}, "tool_loop": {}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    monkeypatch.setattr("admin.reality_admission.require_reality_turn", lambda owner: None)
    grant = issue(monkeypatch, owner="owner", char="fixture", label="fixture")
    calls = []
    async def execute(message, channel, **kw):
        scope = kw["frozen_scope"]
        assert current() is None  # Don't "prove" a human authored the message.
        obj = SimpleNamespace(user_id=scope.uid, provenance_channel=channel, live_origin_channel=channel,
                              turn_source="user_chat", provenance_source="", prompt_context_note="",
                              prompt_layout_route=kw.get("prompt_layout_route"))
        allowed = enabled_for_turn(obj, {})
        built = build("synthetic")
        result = arrange_private_prefix(built) if allowed else built
        parts = by_layer(result,"1.5_fact_boundary")
        calls.append((kw.get("prompt_layout_route"), allowed, len(parts), parts[-1]["content"]))
        token = uuid4().hex
        short_term.append(scope.uid,"assistant","fixture",token,char_id=scope.character_id)
        return {"reply":"fixture","turn_id":token,"msg_id":token,"char_id":scope.character_id}
    monkeypatch.setattr(service,"run_owner_chat_turn",execute)
    def headers():
        return {"Authorization":"Bearer fixture","X-Presence-Session":grant.session_id,
                "X-Presence-Chat-Request":f"dc-{int(time.time()*1000)}-{uuid4().hex}"}
    payload = {"message":"fiction", "prompt_layout_route":"authenticated_desktop"}
    assert client.post("/desktop/chat",json=payload).status_code != 200
    invalid = {**headers(), "X-Presence-Session":"fake-session"}
    assert client.post("/desktop/chat",json=payload,headers=invalid).status_code != 200 and not calls
    for flag in (False,True,False):
        cfg["tool_loop"]["stable_owner_prompt_prefix"] = flag
        response = client.post("/desktop/chat",json=payload,headers=headers())
        assert response.status_code == 200, response.text
    assert [(tag,ok,n) for tag,ok,n,_ in calls] == [
        (None,False,1), (PromptLayoutRoute.AUTHENTICATED_DESKTOP,True,2),(None,False,1)]
    assert all("unknown" in x[-1] and "真人作者身份未验证" in x[-1] for x in calls)


def test_toggle_http_roundtrip_does_not_touch_exposure(tmp_path,monkeypatch):
    import asyncio
    import yaml
    from admin.routers import settings_tool_loop as settings
    path = tmp_path / "config.yaml"
    path.write_text("tool_loop: {}\ntool_exposure: {path_c: {categories: [memory]}}\n",encoding="utf-8")
    read = lambda: yaml.safe_load(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(settings,"CONFIG_FILE",path)
    monkeypatch.setattr(settings,"get_config",read)
    monkeypatch.setattr(settings,"_chat_preset_supports_fc",lambda:True)
    monkeypatch.setattr("core.config_loader.get_config",read)
    monkeypatch.setattr("core.config_loader.reload_config",lambda:None)
    exposure = read()["tool_exposure"]
    assert not asyncio.run(settings.get_tool_loop(auth=None))["stable_owner_prompt_prefix"]
    for enabled in (True,False):
        asyncio.run(settings.update_tool_loop(settings.ToolLoopUpdate(stable_owner_prompt_prefix=enabled), auth=None))
        assert asyncio.run(settings.get_tool_loop(auth=None))["stable_owner_prompt_prefix"] is enabled
        assert read()["tool_exposure"] == exposure
