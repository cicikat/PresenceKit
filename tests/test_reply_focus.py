"""Bubble focus is server-verified, bounded and does not duplicate nearby history."""
from core.memory import event_store
from core.memory.scope import MemoryScope
from core.reply_context import resolve_reply_context, reply_sidecar, render_reply_context
from tests.test_reply_context_boundary import _build, _apply_build_stubs
import asyncio
from datetime import datetime
from types import SimpleNamespace


def seed(text):
    event_store.append_event(MemoryScope.reality_scope('u', 'c'), dict(
        event_id='anchor:assistant', turn_id='anchor', seq=0, occurred_at=1700000000.,
        actor='assistant', kind='assistant_message', channel='desktop', source='user_chat', visible_text=text))


def resolve(**fields):
    return resolve_reply_context({'message_id': 'anchor:assistant', **fields}, user_id='u', char_id='c')


def test_verified_focus_uses_full_server_text_and_original_whitespace(sandbox):
    seed('前文' * 650 + '\n原文 中间\n还有后半段')
    context = resolve(focus_text='原文中间', segment_index=1)
    assert context['focus_text'] == '原文 中间'
    assert context['segment_index'] == 1
    assert reply_sidecar(context)['focus_text'] == '原文 中间'


def test_forged_focus_and_invalid_segment_silently_degrade(sandbox):
    seed('第一泡\n第二泡\n第三泡')
    context = resolve(focus_text='伪造原文', segment_index=1)
    assert context['verification_status'] == 'verified'
    assert 'focus_text' not in context and 'segment_index' not in context
    for index in [True, -1, 9000]:
        assert 'focus_text' not in resolve(segment_index=index)
    old = resolve()
    assert 'focus_text' not in old


def test_index_only_and_repeated_bubble_are_verified(sandbox):
    seed('相同的话\n重点泡\n相同的话')
    assert resolve(segment_index=1)['focus_text'] == '重点泡'
    repeated = resolve(focus_text='相同的话', segment_index=2)
    assert repeated['segment_index'] == 2


def test_near_history_highlights_focus_without_repeating_full_reply(sandbox, monkeypatch):
    _apply_build_stubs(monkeypatch)
    full = '第一泡独有上下文\n第二泡重点\n第三泡独有上下文'
    seed(full)
    context = resolve(focus_text='第二泡重点', segment_index=1)
    messages, _ = _build(monkeypatch, reply_context=context, history=[
        {'role': 'assistant', 'content': full, '_turn_id': 'anchor'}])
    layer = next(m['content'] for m in messages if m.get('_layer') == '12_turn_context')
    assert '第二泡重点' in layer and '重点' in layer
    assert '第一泡独有上下文' not in layer and '第三泡独有上下文' not in layer
    assert any(full in m['content'] for m in messages if m.get('_layer') == '9_history')


def test_far_history_is_bounded_and_provides_read_index(sandbox, monkeypatch):
    _apply_build_stubs(monkeypatch)
    seed('前文' * 300 + '\n旧重点\n' + '后文' * 300)
    context = resolve(focus_text='旧重点', segment_index=1)
    messages, _ = _build(monkeypatch, reply_context=context, history=[])
    layer = next(m['content'] for m in messages if m.get('_layer') == '12_turn_context')
    assert '旧重点' in layer and 'anchor:assistant' in layer and 'read_message_context' in layer
    assert len(layer) < 600
    assert '后文' * 100 not in layer


def test_focus_survives_capture_and_day_reload(sandbox, monkeypatch):
    from tests.fixtures.session_grants import issue
    from core.memory import short_term, event_query
    from core.memory.fixation_pipeline import capture_turn
    from core.write_envelope import stamp_user_chat
    from admin.routers import chat_log
    seed('第一泡\n选中的第二泡\n第三泡')
    context = resolve(focus_text='选中的第二泡', segment_index=1)
    grant = issue(monkeypatch, owner='u', char='c', label='fixture')
    capture_turn('u', '我说的是这句', '好的', turn_id='reply-turn',
                 envelope=stamp_user_chat(), char_id='c', reply_context=context)
    user = next(m for m in short_term.load('u', char_id='c') if m.get('role') == 'user')
    assert user['reply_to']['focus_text'] == '选中的第二泡'
    assert user['reply_to']['segment_index'] == 1
    event = event_query.get_event(grant.memory_scope, 'reply-turn:user', include_isolated=True)
    assert event['visible_text'] == '我说的是这句'
    assert event['reply_to']['focus_text'] == '选中的第二泡'
    day = asyncio.run(chat_log.get_day(datetime.now().strftime('%Y-%m-%d'),
                     x_presence_session=grant.session_id, auth=SimpleNamespace(label='fixture')))
    row = next(row for row in day['entries'] if row.get('turn_id') == 'reply-turn')
    assert row['reply_to']['focus_text'] == '选中的第二泡'
    assert row['user'] == '我说的是这句'
