"""Exercise character-visible results and actual isolated persistence."""
import json

import pytest

from core import character_self, tool_dispatcher
from core.memory import user_profile
from tests.fixtures.public_assets import TEST_CHAR_ID

UID = "owner-one"
CID = TEST_CHAR_ID


@pytest.fixture
def call(sandbox, monkeypatch):
    monkeypatch.setattr("core.tool_runtime.policy._is_tool_enabled", lambda _: True)

    async def run(name, **args):
        result = await tool_dispatcher.execute_structured(
            name, args, UID, UID, False, None, origin="assistant_loop", char_id=CID,
        )
        receipt = result.result or ""
        return receipt[getattr(receipt, "body_start", 0):]

    return run


@pytest.mark.asyncio
async def test_vision_is_not_chat(call, monkeypatch):
    """Never identify the auxiliary VLM as the speaker or export URL credentials."""
    cfg = {
        "model_presets": {"default_preset": "a", "presets": {
            "a": {"model": "speaker", "base_url": "https://u:private@chat.example/private",
                  "params": {"temperature": 0.4}, "api_key": "private"}}},
        "image_presets": {"presets": {"b": {"kind": "vision", "model": "eyes",
                          "base_url": "https://eyes.example", "api_key": "private"}},
                          "routes": {"chat_upload": "b"}},
    }
    monkeypatch.setattr("core.model_registry.get_config", lambda: cfg)
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    result = await call("inspect_runtime")
    assert "speaker" in result and "private" not in result
    view = json.loads(result)
    assert view["chat"]["model"] == "speaker"
    assert view["auxiliary_vision"]["model"] == "eyes"
    assert "commits" not in view
    details = await call("inspect_runtime", section="models")
    assert "chat.example" in details and "0.4" in details and "private" not in details


@pytest.mark.asyncio
async def test_compare_and_recover(call, sandbox):
    """Stale edits cannot clobber a newer fact, and undo is itself logged."""
    user_profile.save(UID, {"location": "old", "pets": "cat"}, char_id=CID)
    args = dict(field="location", before="old", after="new", reason="updated address")
    result = await call("edit_profile", **args)
    assert user_profile.load(UID, char_id=CID)["location"] == "new", result
    assert "conflict" in await call("edit_profile", **dict(args, after="stale"))
    history = json.loads(await call("inspect_memory_edits"))
    change = history["changes"][0]
    assert change["before"] == "old" and change["after"] == "new"
    await call("edit_profile", field="location", before="new", after="old", reason="undo")
    assert user_profile.load(UID, char_id=CID)["pets"] == "cat"
    assert user_profile.load(UID, char_id=CID)["location"] == "old"
    latest = json.loads(await call("inspect_memory_edits"))
    assert latest["more"] and latest["changes"][0]["after"] == "old"
    assert json.loads(await call("inspect_memory_edits", offset=1))["changes"][0] == change
    character_self.set_grant(UID, CID, False)
    assert "self_revoked" in await call("edit_profile", **args)
    assert "old" not in await call("inspect_memory_edits")


@pytest.mark.asyncio
async def test_note_patch(call):
    """Journal stores just the replaced span, outside writable self files."""
    character_self.create_self("note.md", "keep old end", user_id=UID, char_id=CID)
    await call("self_update", path="note.md", content="keep new end", expected_revision=1)
    history = await call("inspect_memory_edits")
    assert "old" in history and "new" in history and "keep" not in history
    assert json.loads(history)["changes"][0]["offset"] == 5


@pytest.mark.asyncio
async def test_log_failure_blocks_overwrite(call, monkeypatch):
    """Loss of the recovery journal must leave both sources intact."""
    user_profile.save(UID, {"pets": "cat"}, char_id=CID)
    character_self.create_self("note.md", "original", user_id=UID, char_id=CID)
    monkeypatch.setattr("core.memory.character_edits.safe_append_jsonl", lambda *_: False)
    await call("self_update", path="note.md", content="changed", expected_revision=1)
    await call("edit_profile", field="pets", before="cat", after="dog", reason="correction")
    assert user_profile.load(UID, char_id=CID)["pets"] == "cat"
    assert "original" in await call("self_read", path="note.md")


@pytest.mark.asyncio
async def test_edited_fact_keeps_metadata(call):
    """A single correction must preserve tags, neighboring facts and unrelated fields."""
    facts = [{"text": "tea", "tag": "pref.food", "ts": 42}, "other"]
    user_profile.save(UID, {"important_facts": facts, "custom": 9}, char_id=CID)
    assert "tea" in await call("inspect_profile", offset=3)
    await call("edit_profile", field="important_facts.0", before="tea", after="coffee", reason="clarified")
    doc = user_profile.load(UID, char_id=CID)
    assert doc["important_facts"] == [dict(facts[0], text="coffee"), "other"]
    assert doc["custom"] == 9


@pytest.mark.asyncio
async def test_restart_history_survives_process(call, sandbox, tmp_path):
    """Consecutive starts must be visible after the writing process exits."""
    import subprocess
    import sys

    script = """
from pathlib import Path
import sys
from core.sandbox import get_paths
from core.runtime_inspection import record_start
get_paths()._base = Path(sys.argv[1])
assert record_start() and record_start()
"""
    for _ in range(2):
        subprocess.run([sys.executable, "-c", script, str(tmp_path)], check=True, timeout=20)
    starts = json.loads(await call("inspect_runtime", section="starts"))["service_starts"]
    assert len(starts) == 2 and starts[0] < starts[1]


@pytest.mark.asyncio
async def test_bound_fallback(call):
    """A successful chat fallback outranks the configured primary for this turn."""
    from types import SimpleNamespace
    from core.llm_turn_route import current_route, scoped_tool_turn

    @scoped_tool_turn
    async def query():
        primary = SimpleNamespace(name="main", model="primary")
        other = SimpleNamespace(name="backup", model="secondary")
        route = current_route()
        route.freeze(primary, other, "", "chat", CID, False)
        route.accept(primary, SimpleNamespace(ok=True, role="fallback", mc=other,
                                             failover_reason="timeout"), "chat", CID)
        return json.loads(await call("inspect_runtime"))

    assert (await query())["turn_chat"]["model"] == "secondary"
    assert json.loads(await call("inspect_runtime"))["turn_chat"] is None


@pytest.mark.asyncio
async def test_secret_fragment_not_revealed(call):
    """A diff without the surrounding credential key must still be masked."""
    character_self.create_self("note.md", "token=sk-self-redaction-secret-aaaaaaaa", user_id=UID, char_id=CID)
    await call("self_update", path="note.md", content="token=sk-self-redaction-secret-bbbbbbbb",
               expected_revision=1)
    row = json.loads(await call("inspect_memory_edits"))["changes"][0]
    assert "aaaaaaaa" not in row["before"] and "bbbbbbbb" not in row["after"]


@pytest.mark.asyncio
async def test_code_history_is_opt_in(call, monkeypatch):
    """Default inspection must not run Git, and commit titles must be sanitized."""
    from types import SimpleNamespace
    import core.runtime_inspection as runtime

    calls = []

    def log(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout="abc123 2026-01-01 fix routing token=sk-self-redaction-secret-aaaaaaaa")

    monkeypatch.setattr(runtime.subprocess, "run", log)
    monkeypatch.setattr(runtime.Path, "exists", lambda path, exists=runtime.Path.exists:
                        path.name == ".git" or exists(path))
    await call("inspect_runtime")
    assert not calls
    result = await call("inspect_runtime", section="changes")
    assert "fix routing" in result and "aaaaaaaa" not in result


@pytest.mark.asyncio
async def test_group_cannot_change_profile(sandbox, monkeypatch):
    """Group participants must never gain access to a private profile."""
    monkeypatch.setattr("core.tool_runtime.policy._is_tool_enabled", lambda _: True)
    user_profile.save(UID, {"name": "private-value"}, char_id=CID)
    for name, args in [("inspect_profile", {}), ("edit_profile", {
        "field": "name", "before": "private-value", "after": "replaced", "reason": "request",
    })]:
        result = await tool_dispatcher.execute_structured(
            name, args, UID, "group", True, None, origin="assistant_loop", char_id=CID,
        )
        assert "private-value" not in (result.result or "")
    assert user_profile.load(UID, char_id=CID)["name"] == "private-value"
