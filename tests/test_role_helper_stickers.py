"""Exercise actual sticker uploads, the role route and the existing channel handoff."""
import asyncio
import hashlib
import json
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core import character_loader, config_loader, model_registry, role_helper, userdata_assets
from core.output import sticker, sticker_choice
from core.sticker_assets import sticker_candidates
from core.sticker_catalog import sticker_metadata_path
from tests.test_slim_executor import _worker


@pytest.fixture
def smart(monkeypatch, sandbox):
    mp = _worker(monkeypatch)
    mp["routing_profiles"]["a"]["role_helper"] = "mini"
    mp["fallback_routes"] = {"a": {"role_helper": "legacy"}}
    config = config_loader.get_config()
    config["sticker"] = {"enabled": True, "smart": True}
    monkeypatch.setattr(character_loader, "_active_character_id", lambda: "c1")
    monkeypatch.setattr(character_loader, "load", lambda _: SimpleNamespace(presence_ext={}))
    monkeypatch.setattr(sticker_choice, "_seen", deque(maxlen=512))
    monkeypatch.setattr(sticker_choice, "_recent", deque(maxlen=5))
    send = AsyncMock(return_value={})
    monkeypatch.setattr("channels.registry.broadcast", send)
    request = AsyncMock(return_value='{"send":true,"tag":"雀跃","id":"B01"}')
    monkeypatch.setattr("core.llm_client.chat", request)
    return SimpleNamespace(config=config["sticker"], profile=mp["routing_profiles"]["a"],
                           request=request, send=send)


def upload():
    userdata_assets.store_upload(category="sticker", logical_id="wave", filename="wave.png",
                                 content=b"fixture", emotion="happy")
    path, = sticker_candidates("开心", None)
    sidecar = sticker_metadata_path(path)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(json.dumps(dict(version=1, short_id="B01", tags=["雀跃", "拍手"],
                                       description="笑得眼睛弯弯", sha256=hashlib.sha256(b"fixture").hexdigest())),
                       encoding="utf-8")
    return path


async def choose(turn="turn1", **overrides):
    kwargs = dict(visible_reply="好耶！", recipient_id="u1", turn_id=turn, char_id="c1")
    await sticker.maybe_send_sticker("<feel>PRIVATE</feel>internal", **{**kwargs, **overrides})


async def test_route_explicit_or_no_request(smart):
    assert not model_registry.resolve_fallback_route("role_helper", char_id="c1")["preset"]
    assert model_registry._resolve_preset_name("role_helper", "c1") == "mini"
    del smart.profile["role_helper"]
    with pytest.raises(ValueError, match="role_helper_route_unconfigured"):
        await role_helper.ask_role_helper([{"role":"user","content":"test"}], char_id="c1")
    with pytest.raises(ValueError, match="role_helper_route_unconfigured"):
        model_registry._resolve_preset_name("role_helper", "c1")
    assert not role_helper.role_helper_ready("c1")
    smart.request.assert_not_awaited()


async def test_send_neutral_once_no_private_text_or_foreign_path(smart):
    upload()
    await asyncio.gather(choose(), choose())
    smart.request.assert_awaited_once()
    args, kwargs = smart.request.await_args
    assert kwargs["call_category"] == "role_helper" and kwargs["char_id"] == "c1"
    assert "PRIVATE" not in str(args) and "wave.png" not in str(args)
    assert "笑得眼睛弯弯" in str(args) and "好耶" in str(args)
    smart.send.assert_awaited_once()
    args, kwargs = smart.send.await_args
    assert args == ("", "u1") and kwargs["exclude_channels"] == {"qq"}
    assert kwargs["sticker"] == {"kind":"sticker","emotion":"开心","data_url":"data:image/png;base64,Zml4dHVyZQ=="}
    await choose("next")
    smart.send.assert_awaited_once()


async def test_no_call_on_disabled_missing_or_wrong_scope(smart):
    await choose("empty")
    upload()
    await choose("wrong_id", recipient_id="other")
    await choose("wrong_char", char_id="other")
    await choose("group", is_group=True)
    await choose("wrong_destination", target_id="other")
    smart.config["enabled"] = False
    await choose("disabled")
    smart.config["enabled"] = True
    del smart.profile["role_helper"]
    await choose("no_route")
    smart.request.assert_not_awaited()
    smart.send.assert_not_awaited()


@pytest.mark.parametrize("raw", ['{"send":false}', '{"send":true,"tag":"反义","id":"B01"}',
                                 '{"send":true,"tag":"雀跃","id":"../secret"}', "not json", TimeoutError()])
async def test_refusal_never_falls_back_to_random_or_main(smart, raw):
    upload()
    if isinstance(raw, Exception):
        smart.request.side_effect = raw
    else:
        smart.request.return_value = raw
    await choose()
    smart.request.assert_awaited_once()
    smart.send.assert_not_awaited()


@pytest.mark.parametrize("change", ["role", "off", "file", "newer"])
async def test_stale_decision_cannot_publish(monkeypatch, smart, change):
    path = upload()
    async def change_during_call(*args, **kwargs):
        if change == "role":
            monkeypatch.setattr(character_loader, "_active_character_id", lambda: "other")
        elif change == "off":
            smart.config["enabled"] = False
        elif change == "file":
            path.write_bytes(b"replacement")
        else:
            smart.request.side_effect = None
            smart.request.return_value = '{"send":false}'
            await choose("next")
        return '{"send":true,"tag":"雀跃","id":"B01"}'
    smart.request.side_effect = change_during_call
    await choose()
    smart.send.assert_not_awaited()


async def test_import_visible_response_deferred_provider_boundary_and_delivery(sandbox, monkeypatch):
    from core import api_call_log, sticker_pack_import
    from core.memory.scope import MemoryScope
    from core.pipeline import Pipeline
    from core.turn_sink import record_assistant_turn
    from core.write_envelope import stamp_user_chat
    from tests.test_llm_failover import _mc, _ok

    mp = _worker(monkeypatch)
    mp["routing_profiles"]["a"]["role_helper"] = "mini"
    config_loader.get_config()["sticker"] = {"enabled": True, "smart": True}
    monkeypatch.setattr(character_loader, "_active_character_id", lambda: "c1")
    monkeypatch.setattr(character_loader, "load", lambda _: SimpleNamespace(presence_ext={"sticker_pack":"retro-blob"}))
    monkeypatch.setattr(sticker_choice, "_seen", deque(maxlen=512))
    monkeypatch.setattr(sticker_choice, "_recent", deque(maxlen=5))
    monkeypatch.setattr("core.thinking.build_reasoning_kwargs", lambda *a, **k: {})
    monkeypatch.setattr(model_registry, "_model_clients", {})
    monkeypatch.setattr(model_registry, "_build_model_client", lambda name, **kw: _mc(name))
    monkeypatch.setattr("core.memory.mood_state.update", lambda *a, **k: None)
    entered, release, sent = asyncio.Event(), asyncio.Event(), asyncio.Event()
    requests, frames, rows = [], [], []
    async def provider(target, messages, **kwargs):
        requests.append((target.name, messages))
        entered.set()
        await release.wait()
        result = _ok('{"send":true,"tag":"开心","id":"B01"}')
        result.usage = {"prompt_tokens":120}
        return result
    async def broadcast(text, uid, **kwargs):
        if kwargs.get("sticker"):
            frames.append((uid, kwargs["sticker"]))
            sent.set()
        return {}
    monkeypatch.setattr("core.llm_protocol.create", provider)
    monkeypatch.setattr("channels.registry.broadcast", broadcast)
    monkeypatch.setattr(api_call_log, "safe_append_jsonl", lambda path,row: rows.append(row) or True)
    await sticker_pack_import.import_retro_blob_pack(pack="retro-blob", apply=True)
    pipeline = Pipeline(SimpleNamespace(name="Fixture Companion"), None, active_character_id="c1")
    result = await record_assistant_turn(
        uid="u1", assistant_text="<feel>PRIVATE</feel><say>太棒了！</say>", user_text="PRIVATE_REQUEST",
        visible_assistant_text="太棒了！", source="user_chat", effects=pipeline.effects, char_id="c1",
        envelope=stamp_user_chat(), fanout=[], frozen_scope=MemoryScope.reality_scope("u1", "c1"),
    )
    assert result.turn_id and not frames
    try:
        await asyncio.wait_for(entered.wait(), timeout=4)
        assert not frames and len(requests) == 1
        name, messages = requests[0]
        assert name == "mini" and "PRIVATE" not in str(messages)
        assert "太棒了" in str(messages) and "小团子咧嘴大笑" in str(messages)
        assert "B30" in str(messages) and "B01" in str(messages)
    finally:
        release.set()
    await asyncio.wait_for(sent.wait(), timeout=4)
    assert len(frames) == 1 and frames[0][0] == "u1"
    assert frames[0][1]["data_url"].startswith("data:image/png;base64,")
    assert any(row["purpose"] == "role_helper" and row["effective_preset"] == "mini"
               and row["prompt_cache"]["input_tokens"] == 120 for row in rows)
