"""Typed recall regressions: bodies, provenance and revocation via real owners."""
import time

from core.memory import episodic_memory, event_store, user_facts, unified_facts
from core.memory.scope import MemoryScope
from core.memory.session_working_memory import fuse_channels
from core.memory.working_recall import render_fused_events


def seed():
    scope = MemoryScope.reality_scope("owner", "character")
    assert user_facts.save_user_facts(scope.uid, {"known_projects": "typed project"}, char_id=scope.character_id)
    fid = next(f["fact_id"] for f in unified_facts.retrieve_facts(
        scope.uid, char_id=scope.character_id, task_category="code"))
    assert event_store.append_event(scope, dict(event_id=fid, turn_id="turn",
        actor="user", kind="user_message", memory_text="event body", occurred_at=time.time())).ok
    episodic_memory.write_episode(scope.uid, {"id": fid, "timestamp": time.time(),
        "source_event_ids": [fid], "narrative_summary": "episode body"}, char_id=scope.character_id)
    candidates = fuse_channels({"Q1_current": [fid], "Q6_user_facts": [fid], "Q7_long_term": [fid]})
    return scope, fid, candidates


def test_same_id_has_three_bodies_and_exact_typed_trace(sandbox):
    scope, fid, candidates = seed()
    result = render_fused_events(scope, candidates, task_category="code")
    assert all(body in result["text"] for body in ("event body", "typed project", "episode body"))
    assert {(r["source_type"], r["source_id"]) for r in result["typed_refs"]} == {
        (kind, fid) for kind in ("event", "fact", "episode")}
    for ref in result["typed_refs"]:
        assert f"source_type={ref['source_type']} source_id={ref['source_id']}" in result["text"]


def test_revocation_removes_event_and_derived_but_keeps_unrelated_fact(sandbox):
    scope, fid, candidates = seed()
    event_store.tombstone_event(scope, fid)
    result = render_fused_events(scope, candidates, task_category="code")
    assert "event body" not in result["text"] and "episode body" not in result["text"]
    assert "typed project" in result["text"]
    assert [r["source_type"] for r in result["typed_refs"]] == ["fact"]


def test_source_failure_preserves_other_sources(sandbox, monkeypatch):
    scope, fid, candidates = seed()
    def failed(*args, **kwargs):
        raise RuntimeError("source unavailable")
    monkeypatch.setattr(unified_facts, "retrieve_facts", failed)
    result = render_fused_events(scope, candidates, task_category="code")
    assert "event body" in result["text"] and "episode body" in result["text"]
    assert "typed project" not in result["text"]


def test_scope_and_budget_rejections_never_appear_in_trace(sandbox):
    scope, fid, candidates = seed()
    for candidate in candidates:
        candidate["scope"] = {"uid": "another", "char_id": scope.character_id, "space_id": ""}
    assert not render_fused_events(scope, candidates, task_category="code")["typed_refs"]
    assert not render_fused_events(scope, fuse_channels({"Q1_current": [fid]}), max_chars=10)["typed_refs"]


def test_final_assembly_trace_excludes_budget_removed_evidence(sandbox):
    from core.prompt_assembly import explain_assembly
    scope, fid, candidates = seed()
    rendered = render_fused_events(scope, candidates, task_category="code")
    message = {"role": "user", "_layer": "6b_event_search", "content": rendered["text"],
               "_typed_evidence": rendered["evidence"]}
    report = explain_assembly([message])
    assert report["entries"][0]["typed_refs"] == rendered["typed_refs"]
    message["content"] = "budget removed evidence"
    assert explain_assembly([message])["entries"][0]["typed_refs"] == []


def test_duplicates_do_not_consume_ranks():
    """Retrieval duplicates must not demote distinct hits or spend the prompt budget twice."""
    clean = {"Q1_current": ["a", "b"], "Q2_reply": ["b"]}
    noisy = {**clean, "Q1_current": ["a", "a", "", "b"]}
    assert fuse_channels(noisy) == fuse_channels(clean)


def test_hydration_deduplicates_after_scope_filtering(sandbox):
    """A foreign candidate cannot shadow the local hit. Different evidence types survive."""
    scope, fid, candidates = seed()
    foreign = {**candidates[0], "scope": {"uid": scope.uid, "char_id": "peer", "space_id": ""}}
    expected = render_fused_events(scope, candidates, task_category="code")
    actual = render_fused_events(scope, [foreign, *candidates, *candidates], task_category="code")
    assert len(expected["typed_refs"]) == 3
    assert actual == expected
