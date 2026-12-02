"""Chat-ordering work order (2026-12-03) Phase A + Phase B regressions.

Phase A: history_revision separation, authoritative desktop request_id,
WS turn_id binding. Phase B: turn-level grouping, monotonic no-ts ordering,
durable tool display beyond the 30-entry Prompt ring, Markdown-safe parsing.
Each test drives a real entry point (control API, _parse_day, get_day,
desktop_ws push) and asserts observable output ordering/fields.
"""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from admin.routers import chat_log
from core import conversation_control as control
from core.memory import event_log
from core.memory.scope import MemoryScope
from tests.fixtures.session_grants import issue


@pytest.fixture
def scope(sandbox):
    return MemoryScope.reality_scope('owner_fixture', 'character_fixture')


# ── Phase A ──────────────────────────────────────────────────────────────

def test_history_revision_only_advances_on_real_history_changes(scope):
    """queued/running/committing bump revision but never history_revision."""
    row = control.admit(scope, label='desktop_fixture', request_id='req_a', digest='d')
    snap = control.snapshot(scope)
    assert snap['revision'] > 0 and snap['history_revision'] == 0
    control.transition(scope, row['execution_id'], 'running')
    control.transition(scope, row['execution_id'], 'committing')
    snap = control.snapshot(scope)
    assert snap['history_revision'] == 0
    control.transition(scope, row['execution_id'], 'completed', turn_id='turn_a')
    snap = control.snapshot(scope)
    assert snap['history_revision'] == 1
    page = control.mutations(scope, after=0)
    assert page['history_revision'] == 1
    flags = [(m['state'], m['history']) for m in page['mutations'] if m['kind'] == 'execution_state']
    assert flags[0] == ('queued', False)
    assert flags[-1] == ('completed', True)


def test_history_revision_counts_stop_delete_restore(scope):
    row = control.admit(scope, label='mobile_fixture', request_id='req_b', digest='d')
    control.transition(scope, row['execution_id'], 'running')
    control.transition(scope, row['execution_id'], 'stop_requested')
    control.transition(scope, row['execution_id'], 'stopped', turn_id='turn_b')
    assert control.snapshot(scope)['history_revision'] == 1
    with control.connection(scope) as db:
        control._mutation(db, 'turn_deleted', {'turn_id': 'turn_b', 'state': 'completed'})
        control._mutation(db, 'turn_restored', {'turn_id': 'turn_b', 'state': 'restored'})
    assert control.snapshot(scope)['history_revision'] == 3


@pytest.mark.asyncio
async def test_conversation_changed_hint_carries_history_revision_and_kind(scope, monkeypatch):
    sent = []
    published = []

    async def fake_send(payload):
        sent.append(payload)
        return True

    monkeypatch.setattr('channels.desktop_ws._send_json', fake_send)
    monkeypatch.setattr('core.mobile_realtime.publish', lambda env: published.append(env))
    await control._notify(scope, 7, history_revision=3, kind='turn_deleted')
    assert sent[0]['type'] == 'conversation_changed'
    assert sent[0]['revision'] == 7 and sent[0]['history_revision'] == 3
    assert sent[0]['kind'] == 'turn_deleted'
    assert published[0]['history_revision'] == 3 and published[0]['kind'] == 'turn_deleted'


def _day_harness(monkeypatch, parsed, date='2026-10-07'):
    grant = issue(monkeypatch, owner='owner', char='char', label='fixture')
    monkeypatch.setattr(chat_log, '_parse_day', lambda text: parsed)
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    directory = event_log._event_log_read_dir('owner', char_id='char')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f'{date}.md').write_text('fixture', encoding='utf-8')
    return grant


def _get_day(monkeypatch, parsed, date='2026-10-07'):
    grant = _day_harness(monkeypatch, parsed, date)
    return asyncio.run(chat_log.get_day(
        date, x_presence_session=grant.session_id,
        auth=SimpleNamespace(label='fixture')))['entries']


def test_desktop_request_id_backfilled_from_executions_without_mobile_realtime(sandbox, scope, monkeypatch):
    """A desktop rid request completed via executions returns request_id in
    /chat-log even though session_scope and mobile_realtime have nothing."""
    row = control.admit(scope, label='desktop_fixture', request_id='req_desktop', digest='d')
    control.transition(scope, row['execution_id'], 'running')
    control.transition(scope, row['execution_id'], 'committing')
    control.transition(scope, row['execution_id'], 'completed', turn_id='turn_desk')
    monkeypatch.setattr('core.mobile_realtime.finals_for_turns', lambda *a, **k: {})
    grant = issue(monkeypatch, owner='owner_fixture', char='character_fixture', label='fixture')
    monkeypatch.setattr(chat_log, '_parse_day', lambda text: [
        {'time': '12:00', 'user': 'q', 'assistant': 'a', 'turn_id': 'turn_desk'},
    ])
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    directory = event_log._event_log_read_dir('owner_fixture', char_id='character_fixture')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / '2026-10-07.md').write_text('fixture', encoding='utf-8')
    rows = asyncio.run(chat_log.get_day(
        '2026-10-07', x_presence_session=grant.session_id,
        auth=SimpleNamespace(label='fixture')))['entries']
    assert rows[0]['request_id'] == 'req_desktop'


@pytest.mark.asyncio
async def test_ws_push_message_and_segments_carry_turn_id(monkeypatch):
    from channels import desktop_ws
    sent = []

    async def fake_send(payload, **kw):
        sent.append(payload)
        return True

    monkeypatch.setattr(desktop_ws, '_send_json', fake_send)
    await desktop_ws.push_message('hello', msg_id='m1', turn_id='turn_ws')
    await desktop_ws.push_segments('hello', [], msg_id='m1', turn_id='turn_ws')
    assert sent[0]['type'] == 'channel_message' and sent[0]['turn_id'] == 'turn_ws'
    assert sent[1]['type'] == 'message_segments' and sent[1]['turn_id'] == 'turn_ws'


# ── Phase B: _parse_day ──────────────────────────────────────────────────

def test_parse_day_body_separator_and_heading_are_not_truncated():
    text = ('## 21:30\n'
            '**用户**：讲讲计划\n'
            '**Companion**：第一部分\n'
            '---\n'
            '## 细节标题\n'
            '第二部分\n'
            '> emotion:neutral intensity:0 speaker:assistant turn_id:turn_md\n'
            '---\n')
    rows = chat_log._parse_day(text)
    assert len(rows) == 1
    assert rows[0]['turn_id'] == 'turn_md'
    assert '第一部分' in rows[0]['assistant']
    assert '## 细节标题' in rows[0]['assistant']
    assert '第二部分' in rows[0]['assistant']


def test_parse_day_unanswered_user_turn_id_kept_as_user_turn_id():
    rows = chat_log._parse_day(
        '## 12:00\n**用户**：还没回复的问题\n> speaker:user turn_id:user-side-1\n---')
    assert rows == [{'time': '12:00', 'user': '还没回复的问题', 'assistant': '',
                     'user_turn_id': 'user-side-1'}]


# ── Phase B: get_day chronology ──────────────────────────────────────────

def _ledger_turn(scope, turn_id, user_at, assistant_at):
    from core.memory.event_store import append_event
    append_event(scope, {'event_id': f'{turn_id}:user', 'turn_id': turn_id, 'kind': 'user_message',
                         'actor': 'user', 'occurred_at': user_at, 'visible_text': 'q'})
    append_event(scope, {'event_id': f'{turn_id}:assistant', 'turn_id': turn_id, 'kind': 'assistant_message',
                         'actor': 'assistant', 'occurred_at': assistant_at, 'visible_text': 'a'})


def test_same_minute_no_ts_entry_never_reversed_after_ts_entry(sandbox, monkeypatch):
    """Old key (minute, has_ts, ts) put the ts-bearing later turn first."""
    scope = MemoryScope.reality_scope('owner', 'char')
    base = datetime(2026, 10, 7, 12, 0).timestamp()
    _ledger_turn(scope, 'turn_late', base + 30, base + 40)
    rows = _get_day(monkeypatch, [
        {'time': '12:00', 'user': 'early', 'assistant': 'early reply', 'turn_id': 'turn_early'},
        {'time': '12:00', 'user': 'late', 'assistant': 'late reply', 'turn_id': 'turn_late'},
    ])
    assert [row['turn_id'] for row in rows] == ['turn_early', 'turn_late']


def test_cross_minute_tool_stays_bound_to_its_turn(sandbox, monkeypatch):
    """Tool at 22:45:58, reply at 22:46:02: tool stays adjacent to its turn."""
    from core.memory import action_trace
    scope = MemoryScope.reality_scope('owner', 'char')
    base = datetime(2026, 10, 7, 22, 45).timestamp()
    _ledger_turn(scope, 'turn_x', base + 5, base + 62)
    event = {'event_id': 'tool_x', 'chain_id': 'chain_x', 'char_id': 'char', 'source': 'reality',
             'origin': 'chat', 'tool_name': 'get_time', 'status': 'success', 'ts': base + 58,
             'turn_id': 'turn_x', 'request_id': 'req_x'}
    monkeypatch.setattr(action_trace, 'recent', lambda *a, **k: [{'display_activity': event}])
    rows = _get_day(monkeypatch, [
        {'time': '22:45', 'user': 'q', 'assistant': 'a', 'turn_id': 'turn_x'},
    ])
    kinds = ['tool' if 'tool_activity' in row else row.get('turn_id') for row in rows]
    assert kinds == ['tool', 'turn_x']
    assert rows[0]['tool_activity']['turn_id'] == 'turn_x'


def test_tools_survive_beyond_action_trace_ring(sandbox, scope, monkeypatch):
    """35 durable display rows all reach /chat-log; the Prompt ring stays 30."""
    from core.memory import action_trace
    assert action_trace._MAX_ENTRIES == 30
    base = datetime(2026, 10, 7, 10, 0).timestamp()
    for i in range(35):
        control.record_tool_display(scope, {
            'event_id': f'ev_{i}', 'chain_id': f'chain_{i}', 'char_id': 'character_fixture',
            'origin': 'autonomy', 'tool_name': 'get_time', 'status': 'success', 'ts': base + i * 60})
    # The finalize_display hook feeds the same durable index.
    action_trace.finalize_display('owner_fixture', 'character_fixture', {
        'event_id': 'ev_hook', 'chain_id': 'chain_hook', 'char_id': 'character_fixture',
        'source': 'reality', 'origin': 'chat', 'tool_name': 'weather', 'status': 'success',
        'ts': base + 35 * 60})
    assert any(item['event_id'] == 'ev_hook' for item in control.tool_displays(scope))
    grant = issue(monkeypatch, owner='owner_fixture', char='character_fixture', label='fixture')
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    directory = event_log._event_log_read_dir('owner_fixture', char_id='character_fixture')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / '2026-10-07.md').write_text('fixture', encoding='utf-8')
    rows = asyncio.run(chat_log.get_day(
        '2026-10-07', x_presence_session=grant.session_id,
        auth=SimpleNamespace(label='fixture')))['entries']
    tools = [row for row in rows if 'tool_activity' in row]
    assert len(tools) == 36
    assert tools[0]['tool_activity']['event_id'] == 'ev_0'
    assert tools[-1]['tool_activity']['event_id'] == 'ev_hook'


def test_mixed_stopped_autonomy_proactive_order_is_deterministic(sandbox, monkeypatch):
    from core import conversation_execution
    from core.memory import action_trace
    scope = MemoryScope.reality_scope('owner', 'char')
    base = datetime(2026, 10, 7, 10, 0).timestamp()
    _ledger_turn(scope, 'turn_1', base + 1, base + 5)
    _ledger_turn(scope, 'turn_pro', base + 38, base + 40)
    _ledger_turn(scope, 'turn_2', base + 61, base + 65)
    autonomy = {'event_id': 'tool_auto', 'chain_id': 'chain_auto', 'char_id': 'char',
                'source': 'reality', 'origin': 'autonomy', 'tool_name': 'weather',
                'status': 'success', 'ts': base + 20}
    monkeypatch.setattr(action_trace, 'recent', lambda *a, **k: [{'display_activity': autonomy}])
    monkeypatch.setattr(conversation_execution, 'stopped_turns', lambda scope: [{
        'turn_id': 'turn_stop', 'request_id': 'req_stop', 'user_text': 'half question',
        'assistant_text': 'half reply', 'created_at': base + 30, 'media_refs': '[]'}])
    rows = _get_day(monkeypatch, [
        {'time': '10:00', 'user': 'q1', 'assistant': 'a1', 'turn_id': 'turn_1'},
        {'time': '10:00', 'user': '', 'assistant': 'proactive', 'turn_id': 'turn_pro'},
        {'time': '10:01', 'user': 'q2', 'assistant': 'a2', 'turn_id': 'turn_2'},
    ])
    kinds = [('tool' if 'tool_activity' in row else row.get('turn_id')) for row in rows]
    assert kinds == ['turn_1', 'tool', 'turn_stop', 'turn_pro', 'turn_2']
    stopped = next(row for row in rows if row.get('turn_id') == 'turn_stop')
    assert stopped['state'] == 'stopped' and stopped['request_id'] == 'req_stop'


# ── GPT review fixes (PR #103) ───────────────────────────────────────────

def test_no_ts_entry_not_pulled_before_earlier_minute_tool(sandbox, monkeypatch):
    """GPT review bug: 10:00 ts turn (anchor 10:00:10), 10:02 autonomy
    tool, 10:05 no-ts turn. Inheriting last_anchor without the minute
    floor pulled the 10:05 turn back before the 10:02 tool."""
    from core.memory import action_trace
    scope = MemoryScope.reality_scope('owner', 'char')
    base = datetime(2026, 10, 7, 10, 0).timestamp()
    _ledger_turn(scope, 'turn_a', base + 5, base + 10)
    autonomy = {'event_id': 'tool_mid', 'chain_id': 'chain_mid', 'char_id': 'char',
                'source': 'reality', 'origin': 'autonomy', 'tool_name': 'weather',
                'status': 'success', 'ts': base + 120}
    monkeypatch.setattr(action_trace, 'recent', lambda *a, **k: [{'display_activity': autonomy}])
    rows = _get_day(monkeypatch, [
        {'time': '10:00', 'user': 'q1', 'assistant': 'a1', 'turn_id': 'turn_a'},
        {'time': '10:05', 'user': 'old q', 'assistant': 'old a', 'turn_id': 'turn_old'},
    ])
    kinds = [('tool' if 'tool_activity' in row else row.get('turn_id')) for row in rows]
    assert kinds == ['turn_a', 'tool', 'turn_old']


def test_deleted_turn_tool_cards_are_filtered(sandbox, scope, monkeypatch):
    """GPT review hole: a turn hidden through the recovery visibility
    fence must leave no orphan tool cards from the durable tool_display
    index (its bubbles are already hidden by filter_log)."""
    from core import conversation_recovery as recovery
    base = datetime(2026, 10, 7, 10, 0).timestamp()
    for turn, ev in [('turn_del', 'ev_del'), ('turn_keep', 'ev_keep')]:
        control.record_tool_display(scope, {
            'event_id': ev, 'chain_id': 'chain', 'char_id': 'character_fixture',
            'origin': 'chat', 'tool_name': 'get_time', 'status': 'success',
            'ts': base + 60, 'turn_id': turn, 'request_id': f'req_{turn}'})
    with control.connection(scope) as db:
        recovery._schema(db)
        db.execute("INSERT INTO visibility(turn_id,deletion_id,hidden,revision) "
                   "VALUES('turn_del','del_fixture',1,1)")
    grant = issue(monkeypatch, owner='owner_fixture', char='character_fixture', label='fixture')
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    directory = event_log._event_log_read_dir('owner_fixture', char_id='character_fixture')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / '2026-10-07.md').write_text('fixture', encoding='utf-8')
    rows = asyncio.run(chat_log.get_day(
        '2026-10-07', x_presence_session=grant.session_id,
        auth=SimpleNamespace(label='fixture')))['entries']
    tools = [row['tool_activity']['event_id'] for row in rows if 'tool_activity' in row]
    assert tools == ['ev_keep']


def test_link_display_turn_binds_sqlite_when_trace_row_evicted(sandbox, scope, monkeypatch):
    """GPT review edge: with the JSON trace row already evicted the
    per-bucket `changed` flag stays False, yet link_display_turn must
    still write the turn/request binding into tool_display."""
    from core.memory import action_trace
    monkeypatch.setattr(action_trace, '_enabled', lambda: True)
    control.record_tool_display(scope, {
        'event_id': 'ev_gone', 'chain_id': 'chain', 'char_id': 'character_fixture',
        'origin': 'chat', 'tool_name': 'get_time', 'status': 'success', 'ts': 1760000000.0})
    # No finalize_display: the JSON trace has no row for ev_gone.
    action_trace.link_display_turn([('owner_fixture', 'character_fixture', 'ev_gone')],
                                   'turn_link', 'req_link')
    rows = {item['event_id']: item for item in control.tool_displays(scope)}
    assert rows['ev_gone']['turn_id'] == 'turn_link'
    assert rows['ev_gone']['request_id'] == 'req_link'


def test_history_revision_backfill_matches_legacy_count(sandbox, scope):
    """GPT review perf debt: pre-column mutation rows (raw SQL, as an old
    database would hold them) are backfilled on first connection, the SQL
    is_history count matches the legacy payload-scan count, and new
    writes keep the flag correct."""
    import json as _json
    import sqlite3
    path = control._path(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(path)
    raw.execute('''CREATE TABLE mutations (
        revision INTEGER PRIMARY KEY AUTOINCREMENT,
        mutation_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
        payload TEXT NOT NULL, created_at REAL NOT NULL)''')
    legacy = [
        ('execution_state', {'state': 'queued'}),
        ('execution_state', {'state': 'completed'}),
        ('execution_state', {'state': 'running'}),
        ('turn_deleted', {'turn_id': 't1'}),
        ('execution_state', {'state': 'stopped'}),
        ('turn_restored', {'turn_id': 't1'}),
        ('execution_state', {'state': 'committing'}),
    ]
    for i, (kind, payload) in enumerate(legacy):
        raw.execute('INSERT INTO mutations(mutation_id,kind,payload,created_at) VALUES(?,?,?,?)',
                    (f'legacy-{i}', kind, _json.dumps(payload), 0.0))
    raw.commit()
    raw.close()
    expected = sum(1 for kind, payload in legacy if control.is_history_mutation(kind, payload))
    assert expected == 4
    # First control-API connection performs the migration/backfill.
    assert control.snapshot(scope)['history_revision'] == expected
    row = control.admit(scope, label='desktop_fixture', request_id='req_hist', digest='d')
    control.transition(scope, row['execution_id'], 'running')
    control.transition(scope, row['execution_id'], 'committing')
    assert control.snapshot(scope)['history_revision'] == expected
    control.transition(scope, row['execution_id'], 'completed', turn_id='turn_hist')
    assert control.snapshot(scope)['history_revision'] == expected + 1
    page = control.mutations(scope, after=0)
    assert page['history_revision'] == expected + 1
    assert sum(1 for m in page['mutations'] if m['history']) == expected + 1


def test_unanswered_turn_user_turn_id_anchors_its_tools(sandbox, monkeypatch):
    """Decided (GPT review, option 1): user_turn_id stays a separate
    read-only grouping key — a tool carrying the unanswered turn's
    lineage id anchors to that turn instead of floating at its own
    later ts, and the entry never gains a canonical turn_id."""
    from core.memory import action_trace
    scope = MemoryScope.reality_scope('owner', 'char')
    base = datetime(2026, 10, 7, 10, 0).timestamp()
    _ledger_turn(scope, 'turn_next', base + 1800, base + 1830)
    tool = {'event_id': 'tool_unans', 'chain_id': 'chain_u', 'char_id': 'char',
            'source': 'reality', 'origin': 'chat', 'tool_name': 'get_time',
            'status': 'success', 'ts': base + 2700, 'turn_id': 'turn_unans',
            'request_id': 'req_u'}
    monkeypatch.setattr(action_trace, 'recent', lambda *a, **k: [{'display_activity': tool}])
    rows = _get_day(monkeypatch, [
        {'time': '10:00', 'user': 'q without reply', 'assistant': '', 'user_turn_id': 'turn_unans'},
        {'time': '10:30', 'user': 'q2', 'assistant': 'a2', 'turn_id': 'turn_next'},
    ])
    kinds = [('tool' if 'tool_activity' in row else row.get('turn_id') or row.get('user_turn_id'))
             for row in rows]
    assert kinds == ['tool', 'turn_unans', 'turn_next']
    unans = next(row for row in rows if row.get('user_turn_id') == 'turn_unans')
    assert 'turn_id' not in unans
