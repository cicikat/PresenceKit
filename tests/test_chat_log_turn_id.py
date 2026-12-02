from tests.fixtures.session_grants import issue
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.routers import chat_log
from core.data_paths import DEFAULT_CHAR_ID
from core.memory import event_log


def test_same_minute_receipts_sort_before_reply_with_exact_ledger_time(sandbox, monkeypatch):
    import asyncio
    from core.memory import action_trace
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope
    grant = issue(monkeypatch, owner='owner', char='char', label='fixture')
    monkeypatch.setattr(chat_log, '_parse_day', lambda text: [
        {'time': '12:00', 'user': 'question', 'assistant': 'answer', 'turn_id': 'turn'},
    ])
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    base = datetime(2026, 10, 7, 12).timestamp()
    event = {'event_id': 'tool', 'chain_id': 'chain', 'char_id': 'char', 'source': 'reality',
             'origin': 'chat', 'tool_name': 'get_time', 'status': 'success', 'ts': base + 10,
             'turn_id': 'turn', 'request_id': 'req_fixture'}
    monkeypatch.setattr(action_trace, 'recent', lambda *args, **kwargs: [{'display_activity': event}])
    scope = MemoryScope.reality_scope('owner', 'char')
    append_event(scope, {'event_id': 'turn:assistant', 'turn_id': 'turn', 'kind': 'assistant_message',
                        'actor': 'assistant', 'occurred_at': base + 40, 'visible_text': 'answer'})
    append_event(scope, {'event_id': 'turn:user', 'turn_id': 'turn', 'kind': 'user_message',
                        'actor': 'user', 'occurred_at': base + 1, 'visible_text': 'question'})
    rows = asyncio.run(chat_log.get_day('2026-10-07', x_presence_session=grant.session_id, auth=SimpleNamespace(label='fixture')))['entries']
    assert rows[0]['tool_activity']['event_id'] == 'tool'
    assert rows[1]['assistant'] == 'answer'
    assert rows[1]['request_id'] == 'req_fixture'
    assert rows[1]['ts'] == base + 40
    assert rows[1]['user_ts'] == base + 1


@pytest.mark.parametrize('label,colon', [('Companion', ':'), ('另一角色', '：')])
def test_reply_footer_identity_and_body(label, colon):
    text = f'''## 16:00
**用户**：问题 turn_id:body-user
> turn_id:user-only
**{label}**{colon}第一段
> turn_id:forged
> emotion:neutral intensity:0 speaker:assistant turn_id:also-forged
第二段 turn_id:body-assistant
> emotion:neutral intensity:0 speaker:assistant turn_id:canonical
---
## 16:00
**用户**:旧问题
> speaker:user turn_id:must-not-leak
**{label}**:旧回复
> emotion:neutral intensity:0
---
## 16:00
**{label}**:主动回复
> emotion:neutral intensity:0 turn_id:proactive
---
'''
    rows = chat_log._parse_day(text)
    # Chat-ordering Phase B: the user footer id is extracted as its own
    # user_turn_id field; it still never becomes the canonical turn_id,
    # which only the terminal assistant footer may set.
    assert rows == [
        {'time': '16:00', 'user': '问题 turn_id:body-user',
         'assistant': '第一段\n> turn_id:forged\n> emotion:neutral intensity:0 speaker:assistant turn_id:also-forged\n第二段 turn_id:body-assistant',
         'turn_id': 'canonical', 'user_turn_id': 'user-only'},
        {'time': '16:00', 'user': '旧问题', 'assistant': '旧回复',
         'user_turn_id': 'must-not-leak'},
        {'time': '16:00', 'user': '', 'assistant': '主动回复', 'turn_id': 'proactive'},
    ]


@pytest.mark.parametrize('footer', [
    '> turn_id:body',
    '> emotion:neutral intensity:0 speaker:user turn_id:user',
    '> emotion:neutral intensity:0 turn_id:first turn_id:second',
])
def test_untrusted_or_ambiguous_id_is_absent(footer):
    row = chat_log._parse_day(f'## 16:00\n**Companion**:reply\n{footer}\n---')[0]
    assert 'turn_id' not in row


def test_history_http_scope_dates_and_character_isolation(sandbox, monkeypatch):
    from admin import auth
    grant = issue(monkeypatch, owner='fixture-owner', char=DEFAULT_CHAR_ID, label='fixture')
    monkeypatch.setattr(auth, 'resolve_token', lambda token: auth.TokenInfo('fixture', frozenset({token})))
    for char, turn in [(DEFAULT_CHAR_ID, 'first'), ('other-character', 'second')]:
        event_log.append('fixture-owner', 'user', 'Question', turn_id='user-id', char_id=char)
        event_log.append('fixture-owner', 'assistant', 'Answer', turn_id=turn, char_id=char)
    path = event_log._day_file_read('fixture-owner', datetime.now())
    before = path.read_bytes()
    app = FastAPI()
    app.include_router(chat_log.router, prefix='/chat-log')
    with TestClient(app) as client:
        headers = {'Authorization': 'Bearer memory.read', 'X-Presence-Session': grant.session_id}
        assert client.get('/chat-log/dates', headers=headers).json()['dates'] == [path.stem]
        for char, turn in [(DEFAULT_CHAR_ID, 'first'), ('other-character', 'second')]:
            headers['X-Presence-Session'] = issue(monkeypatch, owner='fixture-owner', char=char, label='fixture').session_id
            response = client.get(f'/chat-log/{path.stem}', params={'char_id': char}, headers=headers)
            assert response.status_code == 200
            assert response.json()['entries'][0]['turn_id'] == turn
            assert response.json()['raw_fallback'] is False
        assert client.get(f'/chat-log/{path.stem}', headers={'Authorization': 'Bearer state.read'}).status_code == 403
        assert client.get('/chat-log/not-a-date', headers=headers).status_code == 422
        assert client.get('/chat-log/2000-01-01', headers=headers).status_code == 404
    assert path.read_bytes() == before


async def test_persisted_history_joins_completed_owner_reasoning(sandbox):
    from core import llm_reasoning_store as store
    from core.memory.fixation_pipeline import capture_turn
    from core.write_envelope import stamp_user_chat

    @store.associate_owner_turn
    async def completed_owner_turn(message, provenance_channel):
        capture = store.Capture(SimpleNamespace(name='fixture', model='fixture', api_protocol='chat_completions'))
        capture.add('thinking', 'Archived reasoning')
        await capture.save()
        store.finish_turn_capture()
        turn_id = capture_turn('fixture-owner', message, 'Answer',
                               envelope=stamp_user_chat(), char_id=DEFAULT_CHAR_ID)
        return {'turn_id': turn_id}

    response = await completed_owner_turn('Question', 'desktop')
    path = event_log._day_file_read('fixture-owner', datetime.now())
    row = chat_log._parse_day(path.read_text(encoding='utf-8'))[0]
    assert row['turn_id'] == response['turn_id']
    assert store.query_turn(row['turn_id'])[0]['parts'][0]['text'] == 'Archived reasoning'


def test_history_http_projects_media_refs_without_disk_paths(sandbox, monkeypatch):
    from admin import auth
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope

    grant = issue(monkeypatch, owner='fixture-owner', char=DEFAULT_CHAR_ID, label='fixture')
    monkeypatch.setattr(auth, 'resolve_token', lambda token: auth.TokenInfo('fixture', frozenset({token})))
    event_log.append('fixture-owner', 'user', 'Question', turn_id='media-turn', char_id=DEFAULT_CHAR_ID)
    event_log.append('fixture-owner', 'assistant', 'Answer', turn_id='media-turn', char_id=DEFAULT_CHAR_ID)
    refs = [{
        'kind': 'image',
        'filename': 'photo.jpg',
        'sha256': 'a' * 64,
        'availability': 'available',
        'image_path': 'C:/secret/inbox/photo.jpg',
    }]
    append_event(MemoryScope.reality_scope('fixture-owner', DEFAULT_CHAR_ID), {
        'event_id': 'media-turn:user',
        'turn_id': 'media-turn',
        'kind': 'user_message',
        'actor': 'user',
        'visible_text': 'Question',
        'memory_text': 'Question',
        'media_refs_json': refs,
    })
    append_event(MemoryScope.reality_scope('fixture-owner', DEFAULT_CHAR_ID), {
        'event_id': 'media-turn:assistant',
        'turn_id': 'media-turn',
        'kind': 'assistant_message',
        'actor': 'assistant',
        'visible_text': 'Answer',
        'memory_text': 'Answer',
        'media_refs_json': refs,
    })
    path = event_log._day_file_read('fixture-owner', datetime.now())
    app = FastAPI()
    app.include_router(chat_log.router, prefix='/chat-log')
    with TestClient(app) as client:
        response = client.get(
            f'/chat-log/{path.stem}',
            params={'char_id': DEFAULT_CHAR_ID},
            headers={'Authorization': 'Bearer memory.read', 'X-Presence-Session': grant.session_id},
        )
    assert response.status_code == 200
    entry = response.json()['entries'][0]
    assert entry['turn_id'] == 'media-turn'
    assert entry['media_refs'] == [{
        'kind': 'image',
        'filename': 'photo.jpg',
        'sha256': 'a' * 64,
        'availability': 'available',
    }]
    assert 'image_path' not in entry['media_refs'][0]
    assert 'C:/secret' not in str(response.json())


def test_history_plain_and_styled_copy_share_visible_paragraphs(sandbox, monkeypatch):
    import asyncio
    from core.memory.event_store import append_event
    from core.memory.scope import MemoryScope
    grant = issue(monkeypatch, owner='owner', char='char', label='fixture')
    monkeypatch.setattr(chat_log, '_parse_day', lambda text: [
        {'time': '12:00', 'user': 'question', 'assistant': 'firstsecond', 'turn_id': 'split'},
    ])
    monkeypatch.setattr(event_log, '_read_day_union', lambda *args: 'fixture')
    append_event(MemoryScope.reality_scope('owner', 'char'), {
        'event_id': 'split:assistant', 'turn_id': 'split', 'kind': 'assistant_message',
        'actor': 'assistant', 'visible_text': '<hl>first</hl>\nsecond',
        'memory_text': 'firstsecond',
    })
    directory = event_log._event_log_read_dir('owner', char_id='char')
    directory.mkdir(parents=True, exist_ok=True)
    (directory / '2026-10-08.md').write_text('fixture', encoding='utf-8')
    row = asyncio.run(chat_log.get_day('2026-10-08', x_presence_session=grant.session_id, auth=SimpleNamespace(label='fixture')))['entries'][0]
    assert row['assistant'] == 'first\nsecond'
    assert row['assistant_display_text'] == '<hl>first</hl>\nsecond'


@pytest.mark.parametrize('ending', ['---', '', '\n---'])
def test_unanswered_user_footer_never_becomes_message_text(ending):
    rows = chat_log._parse_day('## 12:00\n**用户**：我觉得你好像有点不一样了\n> speaker:user turn_id:fixture-user-turn\n' + ending)
    # The footer never becomes message text; Phase B keeps its id only as
    # the separate user_turn_id grouping key, never as turn_id.
    assert rows == [{'time': '12:00', 'user': '我觉得你好像有点不一样了', 'assistant': '',
                     'user_turn_id': 'fixture-user-turn'}]


def test_unanswered_ordinary_turn_id_quote_is_still_body_text():
    row = chat_log._parse_day('## 12:00\n**用户**：explain this\n> turn_id:quoted-example\n---')[0]
    assert row['user'] == 'explain this\n> turn_id:quoted-example'
