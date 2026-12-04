"""Failures must be actionable, scoped and queryable without leaking exceptions."""
import json
from types import SimpleNamespace

import pytest

from core import tool_dispatcher as td
from core.tool_audit import query


@pytest.mark.asyncio
async def test_dispatcher_failure_payloads_are_audited_and_private(sandbox, monkeypatch):
    async def broken(query):
        raise TypeError('secret=private-credential /private/path')
    monkeypatch.setitem(td._TOOL_REGISTRY, 'fixture_search', {
        'func': broken, 'category': 'info', 'parameters': {
            'type': 'object', 'properties': {'query': {'type': 'string'}}, 'required': ['query']},
    })
    async def dispatch(name, args):
        return await td.execute_structured(name, args, 'owner', 'owner', False, None,
                                            origin='assistant_loop', char_id='companion',
                                            allowed_tool_names=frozenset({'fixture_search'}))
    unknown = await dispatch('fixture_serch', {})
    assert unknown.failure_code == 'unknown_tool'
    assert unknown.suggestions == ('fixture_search',)
    missing = await dispatch('fixture_search', {})
    assert missing.failure_code == 'missing_parameters' and 'query' in missing.result
    invalid = await dispatch('fixture_search', {'query': 3})
    assert invalid.failure_code == 'arguments_invalid' and 'query' in invalid.result
    failed = await dispatch('fixture_search', {'query': 'private user text'})
    assert failed.failure_code == 'tool_failed' and 'TypeError' in failed.result
    rows = query('owner', 'companion')
    assert {r['error_code'] for r in rows} == {'unknown_tool', 'missing_parameters', 'arguments_invalid', 'tool_failed'}
    assert all(r['failure_reason'] for r in rows)
    assert next(r for r in rows if r['error_code'] == 'unknown_tool')['suggestions'] == ['fixture_search']
    assert not any(value in repr(rows) + failed.result for value in
                   ['private-credential', '/private/path', 'private user text'])


@pytest.mark.asyncio
async def test_unknown_suggestions_never_reveal_unexposed_tools(sandbox, monkeypatch):
    async def safe():
        return 'ok'
    monkeypatch.setitem(td._TOOL_REGISTRY, 'private_tool', {'func': safe, 'parameters': {}})
    result = await td.execute_structured('private_tol', {}, 'owner', 'owner', False, None,
                                         origin='assistant_loop', char_id='companion',
                                         allowed_tool_names=frozenset({'get_time'}))
    assert 'private_tool' not in result.result
    assert not result.suggestions


@pytest.mark.asyncio
async def test_autonomy_can_correct_misspelled_tool_within_step_budget(sandbox, monkeypatch):
    from core.autonomy import runner, store
    from core.autonomy.models import Job, Run
    state = store.load('owner', 'companion')
    state['config'].update(enabled=True, max_tools=2, max_steps=3)
    monkeypatch.setattr(runner, '_user_became_active', lambda uid: False)
    monkeypatch.setattr(runner.policy, 'admission', lambda *args: None)
    monkeypatch.setattr(runner.policy, 'allowed_tools', lambda *args: [
        {'type': 'function', 'function': {'name': 'get_time', 'parameters': {}}}])
    monkeypatch.setattr(runner.talk_gate, 'check', lambda *args, **kwargs: ('hard', 'suppressed_unanswered_cap'))
    requests = []
    async def chat(messages, *args, **kwargs):
        requests.append(list(messages))
        name = ['get_tme', 'get_time', None][len(requests) - 1]
        calls = [] if name is None else [{'id': str(len(requests)), 'name': name, 'arguments': {}}]
        return SimpleNamespace(tool_calls=calls, continuation_items=[], assistant_message={'role': 'assistant', 'content': ''})
    async def execute(*args, **kwargs):
        return 'clock result', 'ok'
    monkeypatch.setattr('core.llm_client.chat_turn', chat)
    monkeypatch.setattr(runner, '_execute_tool', execute)
    run = await runner._run_locked(Job(uid='owner', char_id='companion', source='manual'), state,
                                   Run(uid='owner', char_id='companion', source='manual', job_id='job'))
    assert run.disposition == 'completed_tools_only'
    assert any(m.get('role') == 'tool' and 'get_time' in m.get('content', '') for m in requests[1])
    assert query('owner', 'companion')[0]['error_code'] == 'unknown_tool'
