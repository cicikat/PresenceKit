from __future__ import annotations

from pathlib import Path


def test_facade_patch_reaches_rebound_store_functions(monkeypatch):
    import core.memory.dossiers as dossiers
    from core.memory.scope import MemoryScope

    scope = MemoryScope.reality_scope("dossiers-facade-owner", "fixture-character")
    expected = Path("/unused/dossier-facade-test.sqlite3")
    monkeypatch.setattr(dossiers, "_path", lambda _scope: expected)

    status = dossiers.schema_status(scope)

    assert status.exists is False
    assert status.error_code == "not_initialized"
    assert dossiers.initialize.__globals__ is dossiers.__dict__
    assert dossiers.apply_operations.__globals__ is dossiers.__dict__
    assert dossiers.search.__globals__ is dossiers.__dict__
    assert dossiers.claim_source_items.__globals__ is dossiers.__dict__
    assert dossiers.maintenance_status.__globals__ is dossiers.__dict__
    assert dossiers._locks is dossiers.__dict__["_locks"]
    assert dossiers._locks_guard is dossiers.__dict__["_locks_guard"]
