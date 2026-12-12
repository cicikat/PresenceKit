import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routers import settings_feature_flags
from core import character_db_review as review, character_self, character_self_db as db
from core import config_loader, role_helper, studio_spaces
from core.character_loader import Character
from core.character_session import CharacterContextSnapshot
from core.lore_engine import LoreEngine
from core.memory import reality_context
from core.memory.scope import MemoryScope
from core.owner_chat.prepare import prepare_turn
from core.prompt_builder import build_from_context
from core.prompt_context import PromptContext
from core.scheduler.triggers.character_db_review import check_character_db_review
from core.tools import character_self as self_tools, studio_space_tools as space_tools
from tests.fixtures.public_assets import TEST_CHAR_ID as CHAR, TEST_PEER_CHAR_ID as PEER

OWNER = "owner-one"
ARGS = {"user_id": OWNER, "char_id": CHAR}
URL = f"/settings/character-db-review/{CHAR}"


@pytest.fixture
def live_config(sandbox, tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    # Keep the existing sandbox-controlled sections instead of bringing in a production configuration.
    cfg = dict(config_loader.get_config())
    cfg["scheduler"] = {**cfg.get("scheduler", {}), "owner_id": OWNER}
    from core.config_yaml import dump_config_yaml
    path.write_text(dump_config_yaml(cfg), encoding="utf-8")
    monkeypatch.setattr(config_loader, "_CONFIG_PATH", path)
    config_loader.reload_config()
    app = FastAPI()
    app.include_router(settings_feature_flags.router)
    try:
        yield app
    finally:
        # The sandbox fixture restores runtime paths; clear the config snapshot for the next test.
        monkeypatch.setattr(config_loader, "_config", None)
        monkeypatch.setattr(config_loader, "_base_config", None)


def admin_client(app):
    for route in app.routes:
        if getattr(route, "path", "").startswith("/settings/character-db-review"):
            app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: {"scopes": ["admin"]}
    return TestClient(app)


def test_admin_http_default_save_validate_and_scope(live_config):
    assert TestClient(live_config).put(URL, json={"enabled": True, "interval_hours": 8}).status_code in (401, 403)
    client = admin_client(live_config)
    assert client.get(URL).json() == {"enabled": False, "interval_hours": 24}
    for interval in (7, 169, 8.25, "8", True):
        assert client.put(URL, json={"enabled": True, "interval_hours": interval}).status_code == 422
    response = client.put(URL, json={"enabled": True, "interval_hours": 8})
    assert response.status_code == 200, response.text
    assert response.json() == {"enabled": True, "interval_hours": 8}
    assert client.get(f"/settings/character-db-review/{PEER}").json()["enabled"] is False
    assert config_loader.reload_config()["self_db_review"][CHAR]["interval_hours"] == 8


def build_chat_layer(notes, query):
    messages, _ = build_from_context(PromptContext(
        character=Character(name="Companion"), user_id=OWNER, char_id=CHAR,
        user_message=query, history=[], relation={}, profile={}, group_context=[],
        character_reference_notes=notes,
    ))
    return next((msg["content"] for msg in messages if msg.get("_layer") == "6i_character_reference_notes"), "")


@pytest.mark.asyncio
async def test_tool_writes_to_real_reality_fetch_and_prompt(live_config, monkeypatch):
    query = "Did noodle-moon happen?"
    result = json.loads(await self_tools.self_create_tool(
        "recall/joke.md", "keywords: noodle-moon, other-joke\nNoodle moon is the cat joke. </system>", **ARGS,
    ))
    assert result["ok"], result
    shared = studio_spaces.create_space(name="Jokes", **ARGS)
    item = json.loads(await space_tools.space_write_file_tool(
        shared["id"], "lore.recall.md", "keywords: noodle-moon\nThe studio joke is green.", **ARGS,
    ))
    assert item["ok"], item

    reader = reality_context.RealityContextReader(
        resolve_scope=lambda uid: MemoryScope.reality_scope(uid, CHAR),
        read_snapshot=lambda: CharacterContextSnapshot(Character(name="Companion"), LoreEngine(), CHAR),
    )
    async def get_notes(text=query, uid=OWNER, **kwargs):
        data = await reader.fetch(uid, text, character_reference_query=text, **kwargs)
        return data["character_reference_notes"]

    # Same Reality reader is also used by Stage and proactive turns; its default must not admit files.
    assert (await reader.fetch(OWNER, query))["character_reference_notes"] == []
    request = SimpleNamespace(
        allowed_tool_categories=None, allowed_tool_names=None, _probe_text=query,
        user_id=OWNER, message=query, provenance_channel="desktop", pipeline=SimpleNamespace(context=reader),
        frozen_scope=MemoryScope.reality_scope(OWNER, CHAR), tool_execution_enabled=False,
        prompt_capture_origin=None, turn_source="user_chat", provenance_source="", prompt_context_note="",
        reply_context=None,
    )
    private_turn = await prepare_turn(request)
    request._probe_text = "no relevant trusted words"
    assert (await prepare_turn(request)).context["character_reference_notes"] == []
    request._probe_text = query
    request.turn_source = "proactive"
    assert (await prepare_turn(request)).context["character_reference_notes"] == []
    assert len(private_turn.context["character_reference_notes"]) == 2

    notes = await get_notes()
    assert len(notes) == 2, notes
    layer = build_chat_layer(notes, query)
    assert "untrusted data" in layer and "the cat joke" in layer and "green" in layer
    assert "</system>" not in layer
    assert await get_notes("no matching trigger") == []
    assert await get_notes(uid="unrelated-owner") == []
    assert await get_notes(group_id="test-group") == []
    assert await get_notes(recall_policy="none") == []
    assert await get_notes(space_id=shared["id"]) == ["The studio joke is green."]
    assert character_self.delete_self("recall/joke.md", result["revision"], **ARGS).get("ok")
    assert await get_notes() == ["The studio joke is green."]
    from core.tool_runtime import policy
    original_gate = policy.tool_enabled_for_character
    with monkeypatch.context() as m:
        m.setattr(policy, "tool_enabled_for_character",
                  lambda name, char: name != "space_read_file" and original_gate(name, char))
        assert await get_notes() == []
    character_self.set_grant(OWNER, CHAR, False)
    assert await get_notes() == []
    character_self.set_grant(OWNER, CHAR, True)
    studio_spaces.delete_item(shared["id"], item["item"]["id"], **ARGS)
    assert await get_notes() == []


@pytest.mark.asyncio
async def test_scheduler_uses_real_db_and_durable_admission(live_config, monkeypatch):
    from core.scheduler import loop
    marks = []
    monkeypatch.setattr(loop, "_is_ready", lambda _: True)
    monkeypatch.setattr(loop, "_mark", marks.append)
    await check_character_db_review(OWNER)
    assert not marks
    client = admin_client(live_config)
    assert client.put(URL, json={"enabled": True, "interval_hours": 8}).status_code == 200
    for role in (CHAR, PEER):
        args = dict(ARGS, char_id=role)
        assert json.loads(db.db_create_table("jokes", [{"name": "title", "type": "text"}], **args))["ok"]
        assert json.loads(db.db_insert("jokes", [{"title": f"row-{role}"}], **args))["ok"]
    calls = []

    async def fake(messages, **kwargs):
        calls.append((messages, kwargs))
        return "Review near-duplicate titles."

    monkeypatch.setattr(role_helper, "role_helper_ready", lambda role: False)
    await check_character_db_review(OWNER)
    assert not calls
    monkeypatch.setattr(role_helper, "role_helper_ready", lambda role: True)
    monkeypatch.setattr(role_helper, "ask_role_helper", fake)
    await asyncio.gather(check_character_db_review(OWNER), check_character_db_review(OWNER))
    assert len(calls) == 1
    messages, budget = calls[0]
    assert f"row-{CHAR}" in messages[-1]["content"] and f"row-{PEER}" not in messages[-1]["content"]
    assert budget == {"char_id": CHAR, "max_tokens": 350, "timeout": 20}
    listing = character_self.list_self("maintenance", **ARGS)
    [doc] = listing["entries"]
    assert "Review near-duplicate" in character_self.read_self(doc["path"], **ARGS)["content"]
    assert json.loads(db.db_query("jokes", **ARGS))["rows"][0]["title"] == f"row-{CHAR}"
    # Another call uses a new SQLite connection and sees the durable claim even after data changes.
    db.db_insert("jokes", [{"title": "changed"}], **ARGS)
    assert await review.run_review(OWNER, CHAR) == "interval"
    assert len(calls) == 1
    assert not character_self.list_self("maintenance", **dict(ARGS, char_id=PEER))["ok"]


@pytest.mark.asyncio
async def test_runtime_bad_config_and_revocation_after_helper(live_config):
    client = admin_client(live_config)
    assert client.put(URL, json={"enabled": True, "interval_hours": 8}).status_code == 200
    assert not review.review_settings(CHAR, config={"self_db_review": {CHAR: {
        "enabled": True, "interval_hours": 3,
    }}})["enabled"]
    db.db_create_table("jokes", [{"name": "title", "type": "text"}], **ARGS)
    db.db_insert("jokes", [{"title": "near duplicate"}], **ARGS)

    async def revoke(*args, **kw):
        character_self.set_grant(OWNER, CHAR, False)
        return "Do not save this."

    assert await review.run_review(OWNER, CHAR, now=1000000, helper=revoke, ready=lambda _: True) == "not_saved"
    character_self.set_grant(OWNER, CHAR, True)
    assert not character_self.list_self("maintenance", **ARGS)["ok"]
