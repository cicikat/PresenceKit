def test_event_store_facade_rebinds_split_functions_to_facade_globals(monkeypatch):
    from core.memory import event_store

    original_locks = event_store._LOCKS
    original_path_guard = event_store._PATH_GUARD
    original_verified_paths = event_store._VERIFIED_SCHEMA_PATHS

    assert event_store.append_event.__globals__ is vars(event_store)
    assert event_store._connect.__globals__ is vars(event_store)
    assert event_store._ensure_deterministic_edges.__globals__ is vars(event_store)
    assert event_store.schema_status.__globals__ is vars(event_store)
    assert event_store._LOCKS is original_locks
    assert event_store._PATH_GUARD is original_path_guard
    assert event_store._VERIFIED_SCHEMA_PATHS is original_verified_paths

    sentinel = object()
    monkeypatch.setattr(event_store, "_connect", lambda _path: sentinel)
    assert event_store.append_event.__globals__["_connect"](None) is sentinel

    replacement = lambda *_args: None
    monkeypatch.setattr(event_store, "_ensure_deterministic_edges", replacement)
    assert event_store.append_event.__globals__["_ensure_deterministic_edges"] is replacement
