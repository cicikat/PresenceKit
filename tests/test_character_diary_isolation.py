import hashlib
from datetime import date

import pytest

from core.tools import diary_reader


def test_local_diary_source_is_not_inherited(sandbox, monkeypatch):
    from core import config_loader
    root = sandbox.diary_fallback(char_id='alpha')
    root.mkdir(parents=True)
    (root / '2026-10-12.md').write_text('alpha only', encoding='utf-8')
    monkeypatch.setattr(config_loader, 'get_config', lambda: {'diary': {'obsidian_path': str(root)}})
    assert diary_reader.read_diary(date(2026, 10, 12), char_id='beta') == ''
    assert diary_reader.read_diary(date(2026, 10, 12), char_id='alpha') == 'alpha only'
    assert not sandbox.diary_fallback(char_id='beta').exists()


def test_character_inventory_counts_only_owned_database_rows(sandbox):
    import sqlite3
    from core.character_data import inventory
    path = sandbox.conversation_stats_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE activity(char_id TEXT)')
        db.execute("INSERT INTO activity VALUES('alpha')")
        db.execute("INSERT INTO activity VALUES('alpha')")
        db.execute("INSERT INTO activity VALUES('beta')")
    rows = {row['id']: row for row in inventory('alpha')['row_stores']}
    assert rows['conversation_stats']['count'] == 2
    assert 'food_memory' not in rows
    assert 'quote_notebook' not in rows
