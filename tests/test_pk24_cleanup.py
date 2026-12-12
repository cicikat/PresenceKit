"""The cleanup command may only modify backed-up PK-24 fields for one reviewed role."""
import json

import pytest

from core.memory.session_working_memory import SessionWorkingMemory, WorkingMemoryStore, _scope_key
from scripts.pk24_anchor_cleanup import run


def seed(root, role):
    mem = SessionWorkingMemory(WorkingMemoryStore(root), config={})
    scope = dict(owner_id="owner", character_id=role, session_id="fixture")
    state = mem.open_thread(**scope, topic="new", evidence_refs=["fixture-source"])
    state["active_thread"].update(commitments=["a", "b"], goal="goal")
    state["suspended_threads"] = [dict(decisions=["x"], thread_id="other")]
    state["closed_threads"] = [dict(open_questions=["q1", "q2"], thread_id="closed")]
    assert mem.save_state(state, expected_version=state["version"])
    return mem._store._path_for(_scope_key(**scope))


def test_two_roles_audit_backup_rollback_and_unrelated_files(tmp_path):
    root = tmp_path / "roles"
    a, b = seed(root, "first"), seed(root, "second")
    sentinel = root / "history.json"
    sentinel.write_bytes(b"unchanged")
    before = {f: f.read_bytes() for f in root.iterdir()}
    for role, target, other in (("first", a, b), ("second", b, a)):
        backup = tmp_path / ("private-" + role)
        audit = run(root, "owner", role)
        assert before == {f: f.read_bytes() for f in root.iterdir()}
        assert audit["mode"] == "audit" and audit["items"] == 6 and audit["threads"] == 3
        assert audit["files"] == audit["changed_files"] == 1
        assert "fixture-source" not in json.dumps(audit)
        receipt = run(root, "owner", role, backup=backup, apply=audit["plan"])
        assert receipt["verified"] and (backup / target.name).read_bytes() == before[target]
        after = json.loads(target.read_bytes())
        assert after["active_thread"]["topic"] == "new"
        assert after["message_thread_index"] == json.loads(before[target])["message_thread_index"]
        assert other.read_bytes() == before[other] and sentinel.read_bytes() == before[sentinel]
        assert run(root, "owner", role)["changed_files"] == 0
        assert run(root, "owner", role, backup=backup, restore=audit["plan"])["verified"]
        assert target.read_bytes() == before[target]


def test_wrong_scope_stale_digest_and_subsequent_activity_refuse_write(tmp_path):
    root, backup = tmp_path / "roles", tmp_path / "archive"
    target = seed(root, "first")
    plan = run(root, "owner", "first")["plan"]
    for owner, role in [("owner", "other"), ("other", "first")]:
        with pytest.raises(ValueError):
            run(root, owner, role, backup=backup, apply=plan)
    with pytest.raises(ValueError):
        run(root, "owner", "first", backup=root / "nested", apply=plan)
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError):
        run(root, "owner", "first", backup=backup, apply=plan)
    assert not backup.exists()
    plan = run(root, "owner", "first")["plan"]
    run(root, "owner", "first", backup=backup, apply=plan)
    modified = target.read_bytes() + b" "
    target.write_bytes(modified)
    with pytest.raises(ValueError):
        run(root, "owner", "first", backup=backup, restore=plan)
    assert target.read_bytes() == modified
