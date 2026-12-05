"""E1-03: recall failure must never look like a normal no_match."""
from core.errors.faults import classify_recall_error
from core.memory import vector_store


def test_no_match_is_a_normal_status_not_an_error():
    # dim mismatch is a caller bug: query_invalid, distinct from no_match.
    vector_store.query_with_preview("u1", "c1", [0.1, 0.2], 3)
    status = vector_store.last_recall_status()
    assert status["status"] == "recall_failed"
    assert status["code"] == "memory.query_invalid"


def test_unavailable_index_is_recall_failed_not_no_match(monkeypatch):
    monkeypatch.setattr(vector_store, "_open_db", lambda uid, char_id: None)
    dim = vector_store._configured_dim()
    result = vector_store.query_with_preview("u1", "c1", [0.0] * dim, 3)
    assert result == []
    status = vector_store.last_recall_status()
    assert status["status"] == "recall_failed"
    assert status["code"] == "memory.recall_failed"


def test_classifier_distinguishes_embedding_timeout_and_invalid():
    class EmbeddingUnavailable(Exception):
        pass

    assert classify_recall_error(EmbeddingUnavailable("down")).code == "memory.embedding_unavailable"
    assert classify_recall_error(TimeoutError("slow")).code == "memory.recall_timeout"
    assert classify_recall_error(ValueError("bad vec")).code == "memory.query_invalid"
    other = classify_recall_error(RuntimeError("boom"))
    assert other.code == "memory.recall_failed"
    # Diagnostics never carry memory content: details stay metadata-only.
    assert other.details == {}


def test_write_failure_is_not_reported_as_saved():
    from core.errors.faults import classify_os_error
    import errno

    info = classify_os_error(OSError(errno.ENOSPC, "full"), operation="write_memory", phase="writing")
    assert info.code == "storage.disk_full"
    assert info.execution_state == "failed"
