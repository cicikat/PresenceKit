"""Rule packs own dice, skill modifiers and combat effects, including after retry."""
import json
import re
from pathlib import Path

import pytest

from core.dream import rpg_dice, rpg_party, rpg_rules, rpg_store
from core.dream.rpg_models import RollSpec
from tests.test_dream_lifecycle_boundary import CHAR, UID, rig
from tests.test_dream_rpg_engine import _roll
from tests.test_dream_rpg_party import ENTER, _party, _state, table


SIDES = {"light": 6, "d20": 20, "d100": 100, "survival": 10, "custom": 12}
CUSTOM = dict(version=1, id="custom", sides=12, direction="high", critical=2, damage=4)


@pytest.mark.parametrize("raw", [
    dict(version=2, id="light"), dict(version=True, id="light"), dict(version=1, id="unknown"),
    dict(version=1, id="d20", sides=10), dict(version=1, id="custom"),
    dict(CUSTOM, sides=5), dict(CUSTOM, sides=101), dict(CUSTOM, direction="random"),
    dict(CUSTOM, critical=0), dict(CUSTOM, sides=6, critical=4), dict(CUSTOM, damage=True),
    dict(CUSTOM, damage=6), dict(CUSTOM, expression="1d6"),
])
def test_rules_reject_invalid_or_executable_configuration(raw):
    with pytest.raises(ValueError):
        rpg_rules.validate(raw)


def _resolve(monkeypatch, rules, faces, party=None, **overrides):
    def fixed(spec, *, seed, nonce):
        assert spec.dice_sides == SIDES[rules["id"]]
        assert spec.dice_count == len(faces)
        return faces

    monkeypatch.setattr(rpg_dice, "roll_faces", fixed)
    raw = dict(dice_count=3, dice_sides=8, modifier=42, dc=12, actor="player", skill="observe")
    spec = RollSpec.model_validate({**raw, **overrides})
    cards = rpg_party.freeze(party or _party(), {})
    return rpg_rules.resolve(rpg_rules.validate(rules), spec, cards, seed="a" * 64, nonce="b" * 32)


@pytest.mark.parametrize("name,face,dc,expected", [
    ("d100", 5, 40, "critical_success"),
    ("d100", 60, 40, "success"),  # observe 4 subtracts 20
    ("d100", 61, 40, "success_with_cost"),
    ("d100", 62, 40, "failure"),
    ("d100", 96, 40, "critical_failure"),
    ("d20", 1, 12, "critical_failure"),
    ("d20", 6, 12, "failure"),
    ("d20", 7, 12, "success_with_cost"),
    ("d20", 8, 12, "success"),
    ("d20", 20, 12, "critical_success"),
    ("light", 3, 7, "success"),
    ("survival", 8, 4, "success"),
    ("custom", 11, 12, "critical_success"),
])
def test_fixed_faces_obey_pack_instead_of_model(monkeypatch, name, face, dc, expected):
    pack = CUSTOM if name == "custom" else dict(version=1, id=name)
    roll, effect = _resolve(monkeypatch, pack, (face,), dc=dc)
    assert roll.faces == (face,) and roll.outcome == expected
    assert effect == {}


def test_opposed_skill_tie_favors_defender_and_only_combat_damages(monkeypatch):
    d20 = dict(version=1, id="d20")
    roll, effect = _resolve(monkeypatch, d20, (8, 11), opposed=True)  # 8+4 == 11+1
    assert roll.outcome == "failure" and effect == {}
    roll, effect = _resolve(monkeypatch, d20, (9, 9), opposed=True, combat=True, skill="fight")
    assert roll.outcome == "failure"
    assert effect == dict(first="player", target="player", damage=2)
    party = _party()
    party["character"]["attributes"].update(agility=2, mind=0)
    roll, effect = _resolve(monkeypatch, CUSTOM, (9, 6), party, actor="character",
                            opposed=True, combat=True, skill="fight")
    assert roll.outcome == "success"
    assert effect == dict(first="character", target="player", damage=4)


@pytest.mark.parametrize("skill,opposed", [("fight", False), ("observe", True)])
def test_combat_requires_opposed_fight(monkeypatch, skill, opposed):
    with pytest.raises(ValueError):
        _resolve(monkeypatch, CUSTOM, (9, 6), skill=skill, opposed=opposed, combat=True)


def _module(sandbox, monkeypatch, rules):
    directory = sandbox.dream_scenarios_dir()
    directory.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.dream.scenario_loader._SCRIPTS_BASE", directory)
    source = Path(__file__).parent / "fixtures" / "dream_scenarios" / "prison_demo.yaml"
    text = source.read_text(encoding="utf-8") + "\nrpg_rules: " + json.dumps(rules) + "\n"
    (directory / source.name).write_text(text, encoding="utf-8")


@pytest.mark.parametrize("version,with_cards", [(2, True), (1, False)])
async def test_unknown_rules_or_missing_cards_cannot_start(table, sandbox, monkeypatch, version, with_cards):
    _module(sandbox, monkeypatch, dict(version=version, id="d20"))
    body = dict(ENTER, rpg_party=_party()) if with_cards else ENTER
    async with table.client as client:
        denied = await client.post("/dream/enter", json=body)
        assert denied.status_code in (409, 422), denied.text
        assert not (await _state(client))["dream_id"]
        table.model.assert_not_awaited()


def _assert_private_roll(payload):
    encoded = json.dumps(payload, ensure_ascii=False)
    for key in ("dc", "faces", "roll_spec", "seed", "nonce"):
        assert f'"{key}":' not in encoded
    for row in payload.get("entries", payload.get("items", [])):
        assert not re.search(r"(?<!\d)(?:19|17|8)(?!\d)", row["content"])


async def test_combat_retry_recovers_one_private_roll_and_one_injury(table, sandbox, monkeypatch):
    rules = dict(version=1, id="d20")
    _module(sandbox, monkeypatch, rules)
    calls = []

    def fixed(spec, *, seed, nonce):
        calls.append((seed, nonce))
        return (17, 8)

    monkeypatch.setattr(rpg_dice, "roll_faces", fixed)
    proposal = _roll()
    proposal["check_type"] = "fight"
    proposal["roll_spec"].update(actor="player", skill="fight", opposed=True, combat=True, dc=19)
    table.model.return_value = json.dumps(proposal)
    async with table.client as client:
        listing = (await client.get("/dream/scenarios")).json()["scenarios"]
        assert next(s for s in listing if s["id"] == ENTER["script_id"])["rpg_rules"] == rules
        entered = await client.post("/dream/enter", json=dict(ENTER, rpg_party=_party()))
        assert entered.is_success, entered.text
        did = entered.json()["dream_id"]
        body = dict(dream_id=did, request_id="strike", lane="kp", message="发起对抗",
                    expected_scene_revision=0)
        before = await _state(client)
        assert before["rpg_rules"] == rules and before["rpg_party"]["character"]["hp"] == 12
        for _ in range(2):
            response = await client.post("/dream/rpg/turn", json=body)
            assert response.is_success and response.json()["status"] == "completed", response.text
            state = await _state(client)
            assert state["rpg_party"]["player"]["hp"] == 12
            victim = state["rpg_party"]["character"]
            assert victim["hp"] == 10 and "受伤" in victim["statuses"]
            _assert_private_roll(state)
            _assert_private_roll(response.json())
        transcript = await client.get("/dream/rpg/transcript", params={"dream_id": did})
        assert transcript.is_success and transcript.json()["items"]
        _assert_private_roll(transcript.json())
        dice = rpg_store.read_dice(UID, did, char_id=CHAR)
        assert len(calls) == len(dice) == 1 and dice[0]["faces"] == [17, 8]
        assert dice[0]["roll_spec"]["dice_count"] == 2
        assert dice[0]["roll_spec"]["dice_sides"] == 20
        assert response.json()["dice_roll_ids"] == [dice[0]["dice_id"]]
        table.model.assert_awaited_once()
        from core.dream.rpg_corrections import branch
        event = rpg_store.read_events(UID, did, char_id=CHAR)[0]
        branch(UID, did, event["round_id"], "战斗前", request_id="rewind",
               expected_revision=1, char_id=CHAR)
        restored = (await _state(client))["rpg_party"]["character"]
        assert restored == before["rpg_party"]["character"]
        assert len(rpg_store.read_dice(UID, did, char_id=CHAR)) == 1
