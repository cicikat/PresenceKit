"""Reviewed worlds are immutable solo assets and cannot replace the actor."""
import asyncio
from types import SimpleNamespace

from core.dream import dream_pipeline, dream_prompt, dream_state, world_loader
from tests.test_dream_legacy_access import client
from tests.test_dream_recall import CID, UID

URL = "/dream/world-casts"


def fragment(n, kind, text, keys=None):
    return dict(ref="a" * 64 + f":{n}", kind=kind, text=text, constant=not keys, keys=keys or [], order=n)


def plan():
    return dict(label="雨夜车站", capabilities=["choices", "status"], entries=[
        fragment(0, "job", "{{char}}是检票员"), fragment(1, "opening", "雨夜末班车"),
        fragment(2, "opening", "晨间站台"), fragment(3, "optional", "佩戴银徽章"),
        fragment(4, "world", "站台有钟", ["钟声"]),
    ])


def test_publish_freeze_and_project(sandbox, monkeypatch):
    """Preview does not save. A later version cannot rewrite a selected opening."""
    with client(monkeypatch) as api:
        draft = plan()
        preview = api.post(URL, json={"plan": draft}).json()
        assert not preview["saved"] and api.get(URL).json()["worlds"] == []
        body = {"plan": draft, "confirm": preview["revision"]}
        world = api.post(URL, json=body).json()["world"]
        assert api.post(URL, json=body).json()["existing"]
        saved, = api.get(URL).json()["worlds"]
        cast = dict(world=world, opening=saved["openings"][1]["ref"], traits=[saved["traits"][0]["ref"]])
        draft["entries"][0]["text"] = "新版本"
        assert api.post(URL, json=body).status_code == 409
        second = api.post(URL, json={"plan": draft}).json()
        assert second["versions"][0]["changed"] == 1
        assert api.post(URL, json={"plan": draft, "confirm": second["revision"]}).json()["world"] != world
        assert asyncio.run(dream_pipeline.enter_dream(UID, char_id=CID, cast=cast))["ok"]
        state = dream_state.read_state(UID)
        assert state["frozen_world"] == world
        entries = world_loader.load_dream_lore_entries(world)
        assert not world_loader.match_dream_lore(entries, "雨", [])
        lore = world_loader.match_dream_lore(entries, "钟声", [])
        messages = dream_prompt.build_dream_prompt(SimpleNamespace(name="旅人"), UID, "钟声", {}, [],
                                                   dream_state.get_local_state(state), lore, world_id=world)
        text = messages[0]["content"]
        assert all(s in text for s in ("旅人是检票员", "晨间站台", "佩戴银徽章", "站台有钟"))
        assert "新版本" not in text and "雨夜末班车" not in text
        second_turn = dream_prompt.build_dream_prompt(SimpleNamespace(name="旅人"), UID, "继续", {}, [],
                                                      dream_state.get_local_state(state), world_id=world, dream_turn=1)
        assert "晨间站台" not in second_turn[0]["content"]
        assert "旅人是检票员" in second_turn[0]["content"]
        assert not (asyncio.run(dream_pipeline.enter_dream(UID, char_id=CID, cast=cast)))["ok"]


def test_no_executable_or_unconditional_conversion(sandbox, monkeypatch):
    """Reject script material, unsupported activation and unreviewed macros before writing."""
    with client(monkeypatch) as api:
        for extra in ({"text": "<script>alert(1)</script>"}, {"constant": False},
                      {"probability": 30}, {"text": "{{run}}"}):
            draft = plan()
            draft["entries"][0].update(extra)
            assert api.post(URL, json={"plan": draft}).status_code == 422
        assert api.get(URL).json()["worlds"] == []
