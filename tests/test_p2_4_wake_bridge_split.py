"""Facade compatibility and wake-delivery ordering regression coverage."""

import asyncio
import json

from core import wake_bridge
from core.wake.delivery_policy import retry_delay


def test_facade_exports_stable_wake_bridge_api():
    assert wake_bridge.WakeBridge
    assert wake_bridge.ExternalStimulus
    assert wake_bridge.FakeForumSource
    assert wake_bridge.query_state


def test_retry_policy_preserves_disposition_backoff_classes():
    assert retry_delay("active_window_filtered", 9) == 60
    assert retry_delay("dnd_filtered", 9) == 15 * 60
    assert retry_delay("blocked_dream", 9) == 5 * 60
    assert retry_delay("temporary_execution_error", 2) == 120


def test_facade_retry_hook_resolves_to_extracted_policy():
    assert wake_bridge._retry_delay("blocked_dream", 1) == retry_delay("blocked_dream", 1)


def test_real_submit_routes_through_gate_then_executes_and_persists(monkeypatch, sandbox):
    """Catch bypass/reordering of durable receipt, scheduler routing, and delivery."""
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "owner-1"}})
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: "char-a")
    order = []

    async def execute_prompt(**kwargs):
        order.append("prompt")
        assert kwargs["trigger_name"] == "external_forum_message"
        assert kwargs["write_trigger_stub"] is False
        assert kwargs["recall_policy"] == "none"
        outcome = kwargs["pipeline_outcome"]
        outcome["perceive_status"] = "accepted"
        outcome["sent"] = True
        from core.scheduler.execution import ExecuteResult
        return ExecuteResult(trigger_name=kwargs["trigger_name"], would_send_prompt="", dry_run=False, sent=True)

    async def route(uid, proposals, *, dry_run):
        order.append("gate")
        assert uid == "owner-1" and len(proposals) == 1
        proposal = proposals[0]
        assert proposal.trigger_name == "external_forum_message"
        assert proposal.char_id == "char-a"
        path = sandbox.wake_bridge_state("owner-1", char_id="char-a", provider="forum")
        # Receipt must be durably visible before scheduler execution.
        assert path.exists()
        state = json.loads(path.read_text(encoding="utf-8"))
        assert next(iter(state["events"].values()))["status"] == "processing"
        result = await proposal.execute(dry_run=dry_run)
        return proposal, "picked_highest_urgency", result

    monkeypatch.setattr("core.scheduler.execution.execute_prompt", execute_prompt)
    monkeypatch.setattr("core.scheduler.gating.decide_and_execute_event", route)
    event = {
        "provider": "forum", "external_id": "wake-test-1", "uid": "owner-1",
        "char_id": "char-a", "occurred_at": 1_700_000_000,
        "title": "synthetic event", "content": "synthetic content",
    }
    result = asyncio.run(wake_bridge.WakeBridge().submit_mapping(event))
    assert order == ["gate", "prompt"]
    assert result.status == "accepted" and result.sent is True
    path = sandbox.wake_bridge_state("owner-1", char_id="char-a", provider="forum")
    state = json.loads(path.read_text(encoding="utf-8"))
    record = next(iter(state["events"].values()))
    assert record["status"] == "consumed"
    assert record["last_disposition"] == "sent"


def test_submit_is_durable_and_duplicate_is_not_reexecuted(monkeypatch, sandbox):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": "owner-1"}})
    monkeypatch.setattr("core.character_context.selected_character_id_or_none", lambda: "char-a")
    event = {
        "provider": "forum", "external_id": "wake-duplicate", "uid": "owner-1",
        "char_id": "char-a", "occurred_at": 1_700_000_000, "content": "item",
    }
    bridge = wake_bridge.WakeBridge()
    first = asyncio.run(bridge.submit_mapping(event, attempt_immediately=False))
    second = asyncio.run(bridge.submit_mapping(event, attempt_immediately=False))
    assert first.status == "accepted"
    assert second.status == "duplicate"
    path = sandbox.wake_bridge_state("owner-1", char_id="char-a", provider="forum")
    state = json.loads(path.read_text(encoding="utf-8"))
    assert len(state["events"]) == 1
    record = next(iter(state["events"].values()))
    assert record["status"] == "pending"
    assert record["attempts"] == 0
