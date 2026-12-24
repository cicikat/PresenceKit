"""Character-authored file receipts must come from a real authorized write."""
import time
from types import SimpleNamespace

import pytest

from core import character_self, tool_audit
from core.agent_runtime import intentions
from core.autonomy import runner, store
from core.autonomy.models import Job, Opportunity, Signal
from tests.fixtures.public_assets import public_character_package

UID, CID = "artist-owner", "artist"
NOTE = "notes/ink.md"
SCOPE = {"user_id": UID, "char_id": CID}


@pytest.fixture
def studio(sandbox, monkeypatch):
    target = sandbox.character_card_write_path(CID)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(public_character_package()[0][1])
    monkeypatch.setattr("core.asset_registry._registry", None)
    monkeypatch.setattr("core.xiaohongshu_service.status", lambda: {"installed": False})
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    config = store.load(UID, CID)["config"]
    config.update(enabled=True, talk_enabled=False, character_intents_enabled=True)
    assert store.replace_config(UID, CID, config)
    return clock


def call(name, **args):
    return {"id": f"call-{name}", "name": name, "arguments": args}


def ready(row, name):
    return call("revise_character_intent", intent_id=row["id"], revision=row["revision"],
                action="ready", tool=name, target=NOTE)


async def opportunity(monkeypatch, *calls):
    steps = iter(calls)
    seen = []

    async def model(messages, tools, **kwargs):
        seen.append(({t["function"]["name"] for t in tools}, list(messages)))
        request = next(steps, None)
        if callable(request):
            request = request()
        return SimpleNamespace(tool_calls=[request] if request else [], continuation_items=[],
                               assistant_message={"role": "assistant"})

    monkeypatch.setattr("core.llm_client.chat_turn", model)
    signal = Signal(source="interval", reason="quiet", expiry=time.time() + 500)
    job = Job(uid=UID, char_id=CID, source="interval", opportunity=Opportunity.merge([signal]).to_dict())
    result = await runner.run_job(job)
    assert seen, result.disposition
    assert not result.talk_sent
    return seen[0], result


@pytest.mark.asyncio
async def test_private_note_survives_one_write_budget(studio, monkeypatch):
    """The default write quota splits prepare and create across two real opportunities."""
    config = store.load(UID, CID)["config"]
    config["character_intents_enabled"] = False
    assert store.replace_config(UID, CID, config)
    (names, _), _ = await opportunity(monkeypatch)
    assert "self_create" in names and "propose_character_intent" not in names
    config["character_intents_enabled"] = True
    assert store.replace_config(UID, CID, config)
    (names, _), _ = await opportunity(monkeypatch, call("propose_character_intent", goal="试试湿画法"))
    assert {"self_read", "self_create", "self_update", "propose_character_intent"} <= names
    row = intentions.snapshot(UID, CID)[0][0]
    await opportunity(monkeypatch, ready(row, "self_create"))
    assert intentions.snapshot(UID, CID)[0][0]["status"] == "ready"
    (_, messages), _ = await opportunity(monkeypatch, call("self_create", path=NOTE, content="薄涂积水"))
    assert any(NOTE in item["content"] for item in messages if item.get("_layer") == "character_intent_context")
    assert character_self.read_self(NOTE, **SCOPE)["content"] == "薄涂积水"
    completed = intentions.snapshot(UID, CID)[0][0]
    assert completed["status"] == "done"
    assert completed["result_evidence"] == [{"kind": "self_file", "revision": 1}]
    receipt = tool_audit.query(UID, CID, tool="self_create")[0]
    assert receipt["status"] == "success" and receipt["after"] == 1
    assert NOTE not in str(receipt) and "薄涂" not in str(receipt)
    assert not intentions.snapshot(UID, "other")[0]


def arm_update():
    row = intentions.propose(UID, CID, goal="整理笔记", motivation="", anchors=[])["intent"]
    return intentions.revise(UID, CID, identity=row["id"], revision=row["revision"],
                             action="ready", run_id="prepare", tool="self_update", target=NOTE)


@pytest.mark.asyncio
async def test_conflict_does_not_report_success_then_reread_merges(studio, monkeypatch):
    """An edit during evaluation wins until a later read obtains the owner's new text."""
    assert character_self.create_self(NOTE, "ink", **SCOPE)["revision"] == 1
    arm_update()

    def edit_during_evaluation():
        assert character_self.update_self(NOTE, "ink+owner", 1, **SCOPE)["ok"]
        return call("self_update", path=NOTE, content="ink+wash", expected_revision=1)

    await opportunity(monkeypatch, call("self_read", path=NOTE), edit_during_evaluation)
    row = intentions.snapshot(UID, CID)[0][0]
    assert row["status"] == "blocked" and not row["result_evidence"]
    assert character_self.read_self(NOTE, **SCOPE)["content"] == "ink+owner"
    assert tool_audit.query(UID, CID, tool="self_update")[0]["status"] == "failed"
    studio[0] += intentions.COOLDOWN_SECONDS + 1
    arm_update()
    await opportunity(monkeypatch, call("self_read", path=NOTE),
                      call("self_update", path=NOTE, content="ink+owner+wash", expected_revision=2))
    assert character_self.read_self(NOTE, **SCOPE)["content"] == "ink+owner+wash"
    assert intentions.observation(UID, CID)["recent_outcomes"][0]["file_revision"] == 3


@pytest.mark.asyncio
async def test_revoked_file_permission_blocks_prepared_action(studio, monkeypatch):
    """Disabling access after preparation must prevent the real self mutation."""
    character_self.create_self(NOTE, "ink", **SCOPE)
    arm_update()

    def revoked():
        character_self.set_grant(UID, CID, False)
        return call("self_update", path=NOTE, content="wash", expected_revision=1)

    await opportunity(monkeypatch, call("self_read", path=NOTE), revoked)
    assert intentions.snapshot(UID, CID)[0][0]["status"] != "done"
    character_self.set_grant(UID, CID, True)
    assert character_self.read_self(NOTE, **SCOPE)["content"] == "ink"


def test_restart_checks_revision_before_replaying_uncertain_writes(studio, sandbox):
    """A new interpreter resolves only the stamped action, never a similar pre-existing file."""
    import subprocess
    import sys

    from core.autonomy.intent_context import file_write_scope, IntentContext

    character_self.create_self(NOTE, "ink", **SCOPE)
    arm_update()
    args = {"path": NOTE, "content": "wash", "expected_revision": 1}
    claimed = intentions.claim(UID, CID, "wake", "self_update", args, timeout=10)
    context = IntentContext(UID, CID, "wake", {}, frozenset({"self_update"}))
    with file_write_scope(context, claimed):
        assert character_self.update_self(**args, **SCOPE)["revision"] == 2
    # Exit after the file commit but before intentions.finish(). An unrelated owner edit follows.
    assert character_self.update_self(NOTE, "user", 2, **SCOPE)["revision"] == 3
    program = """
from pathlib import Path
import sys
from core import sandbox
from core.autonomy.intent_context import reconcile_agent_tasks
from core.agent_runtime import intentions
base, uid, char_id = sys.argv[1:]
sandbox._instance = sandbox.DataPaths(mode='test', test_session_id='resume')
sandbox._instance._base = Path(base)
sandbox._instance._project_root = Path(base)
reconcile_agent_tasks(uid, char_id)
assert intentions.observation(uid, char_id)['states'] == {'done': 1}
"""
    subprocess.run([sys.executable, "-B", "-c", program, str(sandbox._base), UID, CID], check=True, timeout=30)
    assert intentions.observation(UID, CID)["recent_outcomes"][0]["file_revision"] == 2
    assert character_self.read_self(NOTE, **SCOPE)["content"] == "user"


def test_unknown_write_cannot_replay_changed_arguments(studio):
    """A lost execution cannot be retried just by changing the replacement content."""
    arm_update()
    args = {"path": NOTE, "content": "wash", "expected_revision": 1}
    claimed = intentions.claim(UID, CID, "wake", "self_update", args, timeout=10)
    intentions.finish(UID, CID, claimed, status="outcome_unknown", reason="timeout")
    with pytest.raises(intentions.IntentError, match="intent_previous_outcome_unresolved"):
        intentions.claim(UID, CID, "later", "self_update", {**args, "path": "./notes/ink.md", "content": "again"}, timeout=10)
    assert intentions.observation(UID, CID)["states"] == {"outcome_unknown": 1}


def test_cancelled_during_evaluation_cannot_become_an_unbound_write(studio):
    """A stale model response must not bypass an owner's cancellation."""
    row = arm_update()
    started = studio[0]
    studio[0] += 1
    intentions.revise(UID, CID, identity=row["id"], revision=row["revision"], action="abandon")
    with pytest.raises(intentions.IntentError, match="intent_cancelled"):
        intentions.claim(UID, CID, "stale", "self_update", {"path": NOTE, "content": "wash"},
                         timeout=10, run_started_at=started)
    assert intentions.observation(UID, CID)["states"] == {"abandoned": 1}
