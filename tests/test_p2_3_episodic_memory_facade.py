"""Compatibility checks for the episodic-memory split facade."""


def test_facade_functions_share_live_globals(monkeypatch):
    import core.memory.episodic_memory as facade

    calls = []
    monkeypatch.setattr(facade, "_load_memories", lambda *a, **k: [{"episode_id": "e"}])
    monkeypatch.setattr(facade, "_load_index", lambda *a, **k: {})
    monkeypatch.setattr(facade, "select_episodes", lambda *a, **k: calls.append((a, k)) or [])
    assert facade.retrieve("u", topic="t") == []
    assert calls and calls[0][1]["topic"] == "t"


def test_facade_preserves_shared_error_type_and_legacy_hooks():
    import core.memory.episodic_memory as facade

    assert facade.EpisodicCorruptError is facade._store_impl.EpisodicCorruptError
    assert callable(facade._load_memories)
    assert callable(facade._save_memories)
    assert callable(facade._rebuild_index)
    assert facade.write_episode.__globals__ is facade.__dict__
