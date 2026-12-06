"""Fact categories and shared embedding routing admission, without network IO."""
import pytest
from core.memory import unified_facts as facts
from core import task_routing as routing


@pytest.mark.parametrize("tag,category", [
    ("pref.food", "dietary_constraint"), ("status.project", "project_state"),
    ("health", "health"), ("habit", "habit"), ("stable", "stable"),
    ("pref.music", "music_preference"), ("pref.media", "media_preference"),
    ("misc", "unclassified"), ("unknown", "unclassified"),
])
def test_profile_tag_and_lineage_preserved(tag, category):
    raw = dict(text="source statement", tag=tag, source_message_ids=["event"],
               confidence=0.7, sensitivity="personal", effective_from=10,
               effective_to=100, supersedes_fact_id="old", source_record_id="record")
    row, = facts.adapt_profile_dict({"important_facts": [raw]}, uid="owner", char_id="character")
    assert row["category"] == category and row["tag"] == tag
    for key in ("source_message_ids", "confidence", "sensitivity", "effective_from",
                "effective_to", "supersedes_fact_id", "source_record_id"):
        assert row[key] == raw[key]
    assert row["status"] == ("pending" if category == "unclassified" else "confirmed")


def test_task_selection_does_not_leak_food_into_code():
    rows = facts.adapt_profile_dict({"important_facts": [
        {"text": "avoid peanuts", "tag": "pref.food"},
        {"text": "project uses Python", "tag": "status.project"},
        {"text": "unclassified private text", "tag": "misc"},
    ]}, uid="owner", char_id="character")
    assert [r["value"] for r in facts.select_for_task(rows, "food")] == ["avoid peanuts"]
    assert [r["value"] for r in facts.select_for_task(rows, "code")] == ["project uses Python"]
    assert facts.select_for_task(rows, None) == []


@pytest.mark.parametrize("overrides", [
    {"subject": "third_party"}, {"assertion_status": "quoted"},
    {"assertion_status": "hypothetical"}, {"effective_from": 1000},
    {"effective_to": 10}, {"status": "rejected"},
])
def test_unavailable_profile_facts_not_selected(overrides):
    rows = facts.adapt_profile_dict({"important_facts": [
        {"text": "fridge absent", "tag": "pref.food", **overrides}
    ]}, uid="owner", char_id="character")
    assert not facts.select_for_task(rows, "food", now=100)


def test_shared_semantic_geometry_and_provider_cache(monkeypatch):
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    monkeypatch.setattr(routing, "get_config", lambda: {"embedding": {"model": "test-model"}})
    batch, key = routing.fact_embedding_plan("query")
    # Geometry is the external embedding boundary; no text keyword classifier.
    categories = sorted({kind for kind, _ in routing._FACT_ROUTE_ANCHORS})
    basis = {kind: [float(i == j) for i in range(len(categories))]
             for j, kind in enumerate(categories)}
    vectors = [basis["food"]] + [basis[kind] for kind, _ in routing._FACT_ROUTE_ANCHORS]
    assert len(batch) == len(vectors)
    assert routing.fact_route_from_embedding(vectors, key)["task_category"] == "food"
    assert routing.fact_embedding_plan("another query")[0] == ["another query"]
    assert routing.fact_route_from_embedding([basis["code"]], key)["task_category"] == "code"
    assert routing.fact_route_from_embedding([basis["general"]], key)["task_category"] is None
    assert routing.fact_route_from_embedding([[1.] * len(categories)], key)["task_category"] is None


def test_missing_embedding_does_not_trigger_classifier(monkeypatch):
    monkeypatch.setattr(routing, "_fact_route_cache", {})
    assert routing.fact_route_from_embedding([], ())["task_category"] is None
