import json
import pytest
from core.memory import event_store
from core.memory.scope import MemoryScope
from core.reply_context import render_reply_context, resolve_reply_context
from core.tools.message_context import read_message_context


def seed(uid='u', char_id='c'):
    scope = MemoryScope.reality_scope(uid, char_id)
    for i in range(15):
        role = 'user' if i % 2 == 0 else 'assistant'
        event_store.append_event(scope, dict(event_id=f't{i}:{role}', turn_id=f't{i}', seq=i,
            occurred_at=1700000000+i, actor=role, kind=role+'_message', channel='desktop',
            source='user_chat', visible_text='同文'))
    event_store.append_event(scope, dict(event_id='external', occurred_at=1700000004.5,
        actor='assistant', kind='assistant_message', source='web', visible_text='隔离资料'))
    event_store.append_event(scope, dict(event_id='tool', occurred_at=1700000004.6,
        actor='assistant', kind='tool_result', source='user_chat', visible_text='工具记录'))


@pytest.mark.asyncio
async def test_pin_turns_remain_explicit_dialogue_but_not_automatic_recall(sandbox):
    scope=MemoryScope.reality_scope('u','c')
    event_store.append_event(scope,dict(event_id='pin:user',occurred_at=1700000000,actor='user',
        kind='user_message',source='tool_pin',visible_text='用户本轮原话'))
    from core.memory.event_query import get_event
    assert get_event(scope,'pin:user') is None
    assert '用户本轮原话' in (await read_message_context('u','pin:user',char_id='c')).safe_summary
    # 迁移（引用回复彻底解法第一步）：旧 build_reply_prefix 字符串断言改为
    # 结构化核验 + Prompt 渲染断言，防伪造语义不变（tool_pin 仍可核验）。
    assert '作者=用户' in render_reply_context(
        resolve_reply_context({'message_id':'pin:user'},user_id='u',char_id='c'))


@pytest.mark.asyncio
async def test_exact_anchor_and_bounded_direction(sandbox):
    seed()
    result = json.loads((await read_message_context('u', 't12:user', 'before', 10, char_id='c')).safe_summary)
    assert len(result['messages']) == 10
    assert result['messages'][0]['message_id'] == 't2:user'
    assert result['messages'][-1]['message_id'] == 't11:assistant'
    assert all('datetime' in item for item in result['messages'])
    after = json.loads((await read_message_context('u', 't12:user', 'after', 10, char_id='c')).safe_summary)
    assert [item['message_id'] for item in after['messages']] == ['t13:assistant', 't14:user']


@pytest.mark.asyncio
async def test_unavailable_scope_limit_tombstone(sandbox):
    seed()
    for uid, cid, anchor, count in [('other','c','t2:user',5), ('u','other','t2:user',5),
                                   ('u','c','external',5), ('u','c','t2:user',11)]:
        result = json.loads((await read_message_context(uid, anchor, count=count, char_id=cid)).safe_summary)
        assert result['status'] == 'outcome_unknown'
    event_store.tombstone_event(MemoryScope.reality_scope('u','c'), 't2:user')
    assert 'message_unavailable' in (await read_message_context('u','t2:user',char_id='c')).safe_summary


def test_quote_uses_server_author_time_and_text(sandbox):
    seed()
    # 迁移（引用回复彻底解法第一步）：verified 态仍只采信服务端权威
    # 作者/时间/原文，客户端伪造的 text/ts 不得进入上下文或渲染。
    context = resolve_reply_context({'message_id':'t2:user','text':'伪造','ts':1}, user_id='u', char_id='c')
    assert context['verification_status'] == 'verified'
    assert context['author'] == 'user' and context['text'] == '同文'
    rendered = render_reply_context(context)
    assert '作者=用户' in rendered and 'message_id=t2:user' in rendered and '同文' in rendered and '伪造' not in rendered
    # 跨 scope 查不到台账、且无合法客户端片段 → unavailable（旧「不可核验」）。
    unavailable = resolve_reply_context({'message_id':'t2:user'}, user_id='other', char_id='c')
    assert unavailable['verification_status'] == 'unavailable'
    assert '不可核验' in render_reply_context(unavailable)
    assert resolve_reply_context({'text':'hi','ts':float('nan')}) is None
