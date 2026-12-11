"""Catch missing trusted adapters before a registered tool reaches production."""
import inspect
import json
from contextlib import contextmanager
import sqlite3

import pytest

from core.tool_dispatcher import _TOOL_REGISTRY, execute_structured
from core.tool_discovery import CATEGORIES, ToolDiscovery


def test_registered_invocation_contract():
    failures = []
    for name, spec in _TOOL_REGISTRY.items():
        schema = spec.get('parameters') or {}
        properties = schema.get('properties') or {}
        if not set(schema.get('required') or ()).issubset(properties):
            failures.append((name, 'required outside properties'))
        if not spec.get('autonomy_only') and spec.get('category') not in CATEGORIES:
            failures.append((name, 'undiscoverable category'))
        if spec.get('invoke') or spec.get('self_management') or spec.get('self_management_read'):
            continue
        for parameter in inspect.signature(spec['func']).parameters.values():
            if (parameter.default is inspect.Parameter.empty
                    and parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD,
                                           parameter.KEYWORD_ONLY)
                    and parameter.name not in properties):
                failures.append((name, parameter.name))
    assert not failures, failures


@pytest.mark.asyncio
async def test_activity_query_dispatches_with_trusted_scope(sandbox):
    from core.activity import store
    session = store.create_session('owner', 'companion', 'chess')
    result = await execute_structured('query_activity_records', {}, 'owner', 'owner', False,
                                      None, origin='assistant_loop', char_id='companion')
    assert result.status == 'tool_executed', result
    assert session.session_id in result.result
    # Dispatcher prefixes a human-readable receipt; its result still contains valid JSON.
    payload = json.loads(result.result.split('结果：', 1)[1])
    assert payload['total'] == 1


def test_pin_tools_are_discoverable_and_load_with_memory():
    from core.tool_runtime.registry import get_loop_direct_tool_names
    names = {'pin_tool_result', 'unpin_tool_result', 'list_tool_result_pins'}
    schemas = [{'type': 'function', 'function': {'name': name, 'parameters': {}}} for name in names]
    discovery = ToolDiscovery(schemas, _TOOL_REGISTRY, direct=get_loop_direct_tool_names())
    [entry] = discovery.schemas()
    assert entry['function']['name'] == 'load_tools_memory'
    assert all(name in entry['function']['description'] for name in names)
    assert discovery.load('load_tools_memory', {})[1]
    assert {s['function']['name'] for s in discovery.schemas()} == names


def test_candidate_read_recovers_from_sqlite_failure(monkeypatch):
    from core import tool_result_pins as pins
    monkeypatch.setattr(pins, '_owner', lambda uid: True)
    @contextmanager
    def broken(*args, **kwargs):
        raise sqlite3.OperationalError('locked')
        yield
    monkeypatch.setattr(pins, '_db', broken)
    assert pins.candidates('owner', 'companion') == []


@pytest.mark.parametrize('name', ['list_tool_result_pins', 'get_listening_state',
                                'get_listening_queue', 'get_listening_history', 'device_workspace_list'])
@pytest.mark.asyncio
async def test_empty_compatibility_key_never_reaches_zero_argument_tool(name, sandbox, monkeypatch):
    called = []
    async def boundary():
        called.append(True)
        return 'ok'
    spec = dict(_TOOL_REGISTRY[name], func=boundary)
    spec.pop('invoke', None)
    monkeypatch.setitem(_TOOL_REGISTRY, name, spec)
    monkeypatch.setattr('core.tool_runtime.policy.execution_admission', lambda *args: None)
    monkeypatch.setattr('core.tool_runtime.policy.early_admission', lambda *args: None)
    monkeypatch.setattr('core.tool_runtime.policy.permission_admission', lambda *args: None)
    result = await execute_structured(name, {'_noop': ''}, 'owner', 'owner', False, None,
                                      origin='assistant_loop', char_id='companion')
    assert result.status == 'tool_executed' and called == [True]
    rejected = await execute_structured(name, {'user_id': 'other'}, 'owner', 'owner', False, None,
                                        origin='assistant_loop', char_id='companion')
    assert rejected.status != 'tool_executed' and called == [True]
