"""World casting through mounted Dream routes, including the actual model request."""
import json

import pytest

from core import character_loader
from core.activity import dream_seed
from core.dream import dream_context, dream_prompt
from core.dream.archive_reader import query
from core.dream.dream_context import build_snapshot
from core.dream.dream_prompt import build_dream_prompt
from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_world_cast import URL, fragment


async def manor(client, *, with_npc=True):
    entries = [
        fragment(0, "world", "庄园外有座风车"),
        fragment(1, "job", "{{char}}是守塔人"),
        fragment(2, "opening", "风车转了三圈"),
    ]
    if with_npc:
        entries.append(fragment(3, "npc", "巡夜人总提着一盏铜灯"))
    plan = dict(label="雨夜庄园", entries=entries, capabilities=["status"])
    preview = await client.post(URL, json={"plan": plan})
    assert preview.is_success, preview.text
    published = await client.post(URL, json={"plan": plan, "confirm": preview.json()["revision"]})
    assert published.json()["saved"]
    world, = (await client.get(URL)).json()["worlds"]
    return world


@pytest.mark.parametrize("performance", ["self", "role", "immersive", "full", "npc"])
async def test_manor_cast_controls_real_prompts_and_recall(sandbox, rig, monkeypatch, performance):
    """A stranger must neither consume the next Reality seed nor leave a searchable scene."""
    # Restore the real snapshot and formatter replaced by the lifecycle timing fixture.
    monkeypatch.setattr(dream_context, "build_snapshot", build_snapshot)
    monkeypatch.setattr(dream_prompt, "build_dream_prompt", build_dream_prompt)
    actor = character_loader.load(CHAR)
    rig.pl.character_state.character = actor
    card = sandbox.character_card_write_path(CHAR)
    original = card.read_bytes()
    relation = sandbox.character_user_relations(char_id=CHAR)
    relation.parent.mkdir(parents=True, exist_ok=True)
    note = "曾一起修过红帆船"
    prior = json.dumps({"relations": {UID: {"note": note}}}).encode()
    relation.write_bytes(prior)
    seed = "下次去找白色鲸鱼"
    assert dream_seed.save_seed(UID, seed, char_id=CHAR)
    rig.model.return_value = "大厅里有一把黄铜钥匙。"
    familiar = performance in ("self", "role")

    async with rig.client as client:
        world = await manor(client)
        options = {entry["id"]: entry for entry in world["performances"]}
        assert set(options) == {"self", "role", "immersive", "full", "npc"}
        selected = options[performance]
        assert selected["identity"] and selected["capabilities"] == ["status"]
        assert selected["relationship"] == ("familiar" if familiar else "stranger")
        assert all(selected[field] is familiar for field in ("memory", "lucid", "recall"))
        cast = dict(world=world["world"], opening=world["openings"][0]["ref"], performance=performance)
        entered = await client.post("/dream/enter", json={"cast": cast})
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        assert dream_seed.load_seed(UID, char_id=CHAR) == (None if familiar else seed)
        for turn, text in enumerate(("有人吗？", "请带我进去。")):
            result = await client.post("/dream/chat", json={"dream_id": did, "message": text})
            assert result.is_success, result.text
            messages = rig.model.await_args.args[0]
            assert messages[-1]["content"] == text
            prompt = "\n".join(msg["content"] for msg in messages)
            assert (note in prompt) is familiar
            assert (seed in prompt) is familiar
            assert (actor.name in prompt) is (familiar or performance == "immersive")
            if performance == "npc":
                assert "巡夜人总提着一盏铜灯" in prompt
            if performance == "role":
                assert "守塔人" in prompt
            if turn:
                assert rig.model.return_value in prompt
        closed = await client.post("/dream/exit", json={"dream_id": did})
        assert closed.json()["exited"]
        replay = await client.get("/dream/archive/" + did)
        assert "黄铜钥匙" in replay.text
        assert bool(query(UID, CHAR, keyword="黄铜钥匙")["items"]) is familiar
        if not familiar:
            access = await client.get("/dream/recall-access", params={"char_id": CHAR, "dream_id": did})
            assert access.is_success and not access.json()["reviewable"]
            assert not access.json().get("preview")
            assert (await client.get("/dream/state")).json()["status"] == "REALITY_CHAT"
        assert card.read_bytes() == original and relation.read_bytes() == prior
        assert rig.pl.character_state.character is actor
        # Unconfigured entry must use the permanent identity and relationship again.
        normal = (await client.post("/dream/enter", json={})).json()
        assert normal["ok"]
        resumed = await client.post("/dream/chat", json={"dream_id": normal["dream_id"], "message": "你好"})
        assert resumed.is_success, resumed.text
        restored = rig.model.await_args.args[0][0]["content"]
        assert actor.name in restored and note in restored
        assert "巡夜人总提着一盏铜灯" not in restored
        assert (await client.post("/dream/exit")).json()["exited"]


async def test_reject_unavailable_actor_or_overridden_permissions(rig):
    """A forged configuration cannot broaden permissions or silently open the default dream."""
    async with rig.client as client:
        world = await manor(client, with_npc=False)
        assert "npc" not in {entry["id"] for entry in world["performances"]}
        for override in ({"performance": "npc"}, {"performance": "unknown"},
                         {"performance": "full", "memory": True},
                         {"performance": "immersive", "recall": True}):
            response = await client.post("/dream/enter", json={"cast": {"world": world["world"], **override}})
            assert response.status_code in (409, 422), response.text
        assert not (await client.get("/dream/state")).json()["dream_id"]
