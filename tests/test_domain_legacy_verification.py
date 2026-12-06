"""Verify pre-closure migration rows without rewriting private state.

The original representation used a shared relationship predicate, plain
document hashes and integer offsets. Verification must still detect corruption.
"""
import json

from core.memory import domain_migration as dm, unified_facts
from tests.test_memory_abcd_b03 import UID, CHAR, _seed_relationship, _seed_document


def test_legacy_physical_rows_verify_without_rewrite(sandbox, monkeypatch):
    _seed_relationship()
    _seed_document(sandbox)
    physical = dm._physical_row

    def legacy_row(table, data, now):
        if table == dm.FACTS_TABLE:
            fact = dict(data['fact'])
            if fact['predicate'].startswith('relationship_fact:'):
                fact.pop('fact_id')
                fact['predicate'] = 'relationship_fact'
                data = {**data, 'fact': unified_facts.normalize_fact(**fact)}
            row = physical(table, data, now)
            row['value_text'] = json.dumps(data['fact']['value'], ensure_ascii=False)
            return row
        row = physical(table, data, now)
        if table == dm.DOC_TABLE:
            row['doc_content_hash'] = data['row']['doc_content_hash']
        return row

    with monkeypatch.context() as patch:
        patch.setattr(dm, '_physical_row', legacy_row)
        dm.run_migration(UID, CHAR)
    before = {table: dm._all_rows(table, UID, CHAR)
              for table in (dm.FACTS_TABLE, dm.DOC_TABLE)}
    result = dm.verify(UID, CHAR)
    assert result['ok'], result
    assert before == {table: dm._all_rows(table, UID, CHAR) for table in before}
    # A damaged retained target must still fail, despite the legacy format.
    def corrupt(conn, principal):
        conn.execute(f'UPDATE "{dm.DOC_TABLE}" SET content=?', ('damaged',))
        return {'result': 'updated'}
    dm.self_db._execute(UID, CHAR, 'db_update', dm.DOC_TABLE, 'tool', corrupt, write=True)
    assert dm.verify(UID, CHAR)['hash_mismatch']
