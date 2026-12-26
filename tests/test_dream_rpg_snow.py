"""Play the exportable snow pass module through the same routes as desktop."""
from pathlib import Path

import yaml

from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_rpg_party import _party, table
from tests.test_dream_rpg_views import _body, _session, _turn


async def test_snow_pass_supplies_and_map_without_model(table):
    source = Path(__file__).parent / "fixtures/dream_scenarios/snow_pass.yaml"
    script = yaml.safe_load(source.read_text(encoding="utf-8"))
    async with table.client as client:
        saved = await client.post("/dream/scenarios", json=dict(id=script["id"], document=script))
        assert saved.is_success, saved.text
        entered = await client.post("/dream/enter", json=dict(
            dream_mode="rpg", script_id=script["id"], rpg_party=_party()))
        assert entered.is_success, entered.text
        session = await _session(client)
        assert "radio" not in session["views"]["places"]
        steps = [("take", "brass"), ("equip", "coat"), ("move", "cellar"),
                 ("pickup", "nuts"), ("consume", "nuts"), ("move", "radio")]
        for i, (action, target) in enumerate(steps):
            response = await _turn(client, _body(session, f"walk_{i}", action, target))
            assert all(row["lane"] == "kp" for row in response["entries"])
            session = await _session(client)
        view = session["views"]
        assert view["place"] == "radio"
        assert view["map"]["supplies"] == 5
        assert view["map"]["quests"][0]["done"] == 3
        assert {item["id"] for item in view["map"]["inventory"]} == {"coat", "brass"}
        table.model.assert_not_awaited()
