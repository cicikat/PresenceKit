"""Versioned manual saves and recovery across the mounted solo Dream routes."""
import json
from types import SimpleNamespace

import pytest

from core import config_loader
from core.dream import branching, scene_cards
from tests.test_dream_events import advance, change, condition
from tests.test_dream_lifecycle_boundary import CHAR, rig
from tests.test_dream_variables import action, manor_plan, open_world, player_payload, values


@pytest.fixture
def enabled(rig, monkeypatch):
    config = dict(config_loader.get_config())
    config["dream"] = {**config.get("dream", {}), "branching_enabled": True}
    monkeypatch.setattr(config_loader, "get_config", lambda: config)
    rig.pl.character_state.character = SimpleNamespace(name="Fixture", system_prompt="role A")
    rig.model.return_value = "钟声在庄园里回荡。"
    return rig


def timed_manor():
    plan = manor_plan()
    plan["clock"] = {"start": 1070, "step": 10}
    plan["variables"].append(dict(id="bell", label="钟声", type="int", initial=0,
                                  visibility="public", writers=["director"]))
    plan["events"] = [dict(id="chime", when=condition("$minute", "ge", 1080),
                           changes=[change("bell", 1, "add")])]
    return plan


async def save(client, card):
    response = await client.post("/dream/chat", json=action(card, "save"))
    assert response.is_success, response.text
    payload = player_payload(response)
    assert payload["saved"] is True
    restored = payload["scene_card"]
    assert restored["turn"] == card["turn"] and values(restored) == values(card)
    assert restored["time"] == card["time"]


async def test_two_slots_on_one_turn_survive_interrupted_writes_and_restart(enabled, sandbox, monkeypatch):
    async with enabled.client as client:
        start = await open_world(client, timed_manor())
        assert not start.get("can_save")
        first = await advance(client, start)
        did = first["dream_id"]
        assert first["can_save"] and first["time"] == "第1天 18:00"
        assert values(first)["铜钥匙"] == "否" and values(first)["钟声"] == "1"
        enabled.model.reset_mock()
        with monkeypatch.context() as patch:
            expiry = int(first["token"].split(".")[0])
            patch.setattr(scene_cards, "time", SimpleNamespace(time=lambda: expiry))
            assert (await client.post("/dream/chat", json=action(first, "save"))).status_code == 409
        await save(client, first)
        await save(client, first)
        taken = await advance(client, first, "var_take")
        assert values(taken)["铜钥匙"] == "是" and values(taken)["信任"] == "15点"
        with monkeypatch.context() as patch:
            patch.setattr(branching, "safe_write_text", lambda *args, **kwargs: False)
            assert (await client.post("/dream/chat", json=action(taken, "save"))).status_code == 503
        await save(client, taken)
        assert player_payload(await client.post("/dream/exit"))["exited"]
        archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        original = archive.read_bytes()
        assert all(card["token"].encode() not in original for card in (first, taken))

        monkeypatch.setattr(scene_cards, "_KEY", b"r" * 32)
        page = player_payload(await client.get("/dream/archive/" + did))
        assert page["branchable_turns"] == [1]
        assert page["saves"] == [{"turn": 1, "slot": 1}, {"turn": 1, "slot": 2}]
        before = {"fork": {"dream_id": did, "turn": 1, "slot": 1}}
        enabled.pl.character_state.active_character_id = "fixture_other"
        wrong = await client.post("/dream/enter", json=dict(before, char_id=CHAR))
        assert wrong.status_code == 409
        enabled.pl.character_state.active_character_id = CHAR
        with monkeypatch.context() as patch:
            patch.setattr(branching, "safe_write_text", lambda *args, **kwargs: False)
            assert (await client.post("/dream/enter", json=before)).status_code == 503
        assert archive.read_bytes() == original

        for slot, expected in ((2, taken), (1, first)):
            spec = {"dream_id": did, "turn": 1, "slot": slot}
            response = await client.post("/dream/enter", json={"fork": spec})
            assert response.is_success, response.text
            fork = player_payload(response)
            assert fork["dream_id"] != did and fork["branch_from"] == spec
            card = fork["scene_card"]
            assert card["time"] == first["time"] and values(card) == values(expected)
            stale = dict(action(first, "var_take"), dream_id=card["dream_id"])
            assert (await client.post("/dream/chat", json=stale)).status_code == 409
            enabled.model.assert_not_awaited()
            if slot == 1:
                next_turn = await advance(client, card)
                assert next_turn["time"] == "第1天 18:10"
                assert values(next_turn)["钟声"] == "1" and values(next_turn)["铜钥匙"] == "否"
            assert player_payload(await client.post("/dream/exit"))["exited"]
            assert archive.read_bytes() == original


@pytest.mark.parametrize("missing", ["scene_ui", "time", "event_state", "values", "extensions"])
async def test_incomplete_v2_checkpoint_can_only_replay(enabled, sandbox, missing):
    async with enabled.client as client:
        first = await advance(client, await open_world(client, timed_manor()))
        did = first["dream_id"]
        assert player_payload(await client.post("/dream/exit"))["exited"]
        enabled.model.reset_mock()
        archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
        rows = [json.loads(line) for line in archive.read_bytes().splitlines()]
        assert rows[0]["opening"]
        frame = rows[2]["branch_point"]
        assert frame["v"] == 2
        if missing == "extensions":
            frame[missing] = {"future_node": {"v": 99}}
        elif missing == "scene_ui":
            frame["local"].pop(missing)
        else:
            frame["local"]["scene_ui"].pop(missing)
        # Keep the chain valid so that missing state alone must block recovery.
        frame.pop("digest")
        frame["digest"] = branching._hash(["", did, frame, rows[1]["content"], rows[2]["content"]])
        incomplete = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
        archive.write_bytes(incomplete)
        page = player_payload(await client.get("/dream/archive/" + did))
        assert page["messages"][-1]["content"] == rows[2]["content"]
        assert not page.get("branchable_turns") and not page.get("saves")
        assert page["readonly_reason"].strip()
        result = await client.post("/dream/enter", json={"fork": {"dream_id": did, "turn": 1}})
        assert result.status_code == 409 and archive.read_bytes() == incomplete
        enabled.model.assert_not_awaited()
