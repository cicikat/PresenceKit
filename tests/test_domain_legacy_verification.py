"""Verify pre-closure migration rows and corruption detection without rewriting private state."""
import json

from core import character_document_library as library
from core.memory import unified_facts
from scripts import migrate_domain_stores as dm
from tests.test_memory_abcd_b03 import UID, CHAR, _seed_relationship, _seed_document


def test_legacy_physical_rows_verify_without_rewrite(sandbox, monkeypatch):
    _seed_relationship()
    doc = _seed_document(sandbox)
    physical = dm._physical_self_db_row

    def legacy_row(table, data, now):
        if table == dm.FACTS_TABLE:
            fact = dict(data["fact"])
            if fact["predicate"].startswith("relationship_fact:"):
                fact.pop("fact_id")
                fact["predicate"] = "relationship_fact"
                data = {**data, "fact": unified_facts.normalize_fact(**fact)}
            row = physical(table, data, now)
            row["value_text"] = json.dumps(data["fact"]["value"], ensure_ascii=False)
            return row
        return physical(table, data, now)

    with monkeypatch.context() as patch:
        patch.setattr(dm, "_physical_self_db_row", legacy_row)
        res = dm.run_migration(UID, CHAR)
        assert res["verification"]["ok"]

    # Unified facts still reads legacy plain relationship_fact rows cleanly.
    facts = unified_facts.retrieve_facts(UID, char_id=CHAR, task_category="relationship")
    assert any("主人" in str(f["value"]) for f in facts)

    # A damaged retained legacy target must fail verification without rewriting prior state.
    def corrupt(conn, principal):
        conn.execute(f'UPDATE "{dm.FACTS_TABLE}" SET value_text=?', ('"damaged"',))
        return {"result": "updated"}

    dm.self_db._execute(UID, CHAR, "db_update", dm.FACTS_TABLE, "tool", corrupt, write=True)
    assert dm.verify(UID, CHAR)["hash_mismatch"]
