"""Two runs of the same published world must not share their garden."""
from types import SimpleNamespace

from core.dream import branching
from tests.test_dream_events import advance, change, condition
from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_variables import action, open_world, player_payload, values
from tests.test_world_cast import URL, fragment


async def test_seaside_garden_two_runs_and_restore(rig, monkeypatch):
    monkeypatch.setattr(branching, "enabled", lambda: True)
    rig.pl.character_state.character = SimpleNamespace(name="Fixture", system_prompt="gardener")
    plan = dict(
        label="海边的家", capabilities=["choices", "status"],
        entries=[fragment(0, "world", "海风吹过院子，墙边有一块空花圃。")],
        clock=dict(start=1430, step=5),
        variables=[
            dict(id="seed", label="已播种", type="bool", initial=False,
                 visibility="public", writers=["player"]),
            dict(id="flower", label="花圃", type="string", initial="空地",
                 visibility="public", writers=["director"]),
        ],
        actions=[dict(id="plant", label="种花", changes=[change("seed", True)])],
        events=[dict(id="sprout", when={"all": [condition("seed", "eq", True),
                     condition("$day", "ge", 2)]}, changes=[change("flower", "发芽")])],
    )
    async with rig.client as client:
        first = await open_world(client, plan)
        world = (await client.get(URL)).json()["worlds"][0]["world"]
        before = await advance(client, first)
        assert player_payload(await client.post("/dream/chat", json=action(before, "save")))["saved"]
        planted = await advance(client, before, "var_plant")
        assert values(await advance(client, planted))["花圃"] == "发芽"
        assert (await client.post("/dream/exit")).json()["exited"]
        other = (await client.post("/dream/enter", json={"cast": {"world": world}})).json()["scene_card"]
        assert values(await advance(client, await advance(client, other)))["花圃"] == "空地"
        assert (await client.post("/dream/exit")).json()["exited"]
        spec = dict(dream_id=first["dream_id"], turn=1, slot=1)
        restored = await client.post("/dream/enter", json={"fork": spec})
        assert restored.is_success, restored.text
        card = restored.json()["scene_card"]
        assert card["time"] == "第1天 23:55" and values(card)["已播种"] == "否"
        assert values(await advance(client, card))["花圃"] == "空地"
        assert (await client.post("/dream/exit")).json()["exited"]
