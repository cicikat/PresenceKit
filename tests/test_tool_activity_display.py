import asyncio
import json
import time
from types import SimpleNamespace

from core import tool_activity


def test_owner_request_links_only_its_receipts_and_resets_context(monkeypatch):
    links = []
    events = []
    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    monkeypatch.setattr('core.memory.action_trace.finalize_display', lambda *args: None)
    monkeypatch.setattr('core.memory.action_trace.link_display_turn', lambda *args: links.append(args))
    async def send(event):
        events.append(event)
    monkeypatch.setattr('channels.desktop_ws._send_json', send)
    async def execute(*args, **kwargs):
        return SimpleNamespace(status='tool_executed', confirmation_request=None)
    @tool_activity.associate_owner_turn
    async def turn(*, request_id):
        await tool_activity.execute_visible(execute, 'get_time', {}, 'owner', 'owner', False, None,
                                            origin='assistant_loop', char_id='char')
        return {'turn_id': 'turn-' + request_id}
    async def run():
        await turn(request_id='req_a')
        await turn(request_id='req_b')
        await tool_activity.execute_visible(execute, 'get_time', {}, 'owner', 'owner', False, None,
                                            origin='assistant_loop', char_id='char')
    asyncio.run(run())
    assert [item[1:] for item in links] == [('turn-req_a', 'req_a'), ('turn-req_b', 'req_b')]
    assert links[0][0][0][2] != links[1][0][0][2]
    assert events[0]['request_id'] == 'req_a'
    assert events[2]['request_id'] == 'req_b'
    assert 'request_id' not in events[-1]


def test_link_display_preserves_status_and_never_recreates_evicted_receipts(sandbox, monkeypatch):
    from core.memory import action_trace
    monkeypatch.setattr(action_trace, '_enabled', lambda: True)
    event = {'event_id': 'existing', 'chain_id': 'chain', 'char_id': 'char', 'source': 'reality',
             'origin': 'chat', 'tool_name': 'get_time', 'status': 'unknown', 'ts': time.time()}
    action_trace.finalize_display('owner', 'char', event)
    action_trace.link_display_turn([('owner', 'char', 'existing'), ('owner', 'char', 'evicted')], 'turn', 'req')
    rows = action_trace.recent('owner', 'char', max_items=30)
    assert len(rows) == 1
    assert rows[0]['display_activity'] == {**event, 'turn_id': 'turn', 'request_id': 'req'}


def test_chain_and_status_without_arguments_or_results(monkeypatch):
    events = []
    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    monkeypatch.setattr('core.memory.action_trace.finalize_display', lambda *args: None)
    async def send(event):
        events.append(event)
    monkeypatch.setattr('channels.desktop_ws._send_json', send)
    async def execute(*args, **kwargs):
        return SimpleNamespace(status='tool_executed', confirmation_request=None, result='private result')
    @tool_activity.display_chain
    async def chain():
        for name in ['get_time', 'weather']:
            await tool_activity.execute_visible(execute, name, {'secret': 'private argument'}, 'owner', 'owner', False, None, origin='autonomy_loop', char_id='char')
    asyncio.run(chain())
    assert [item['status'] for item in events] == ['running', 'success', 'running', 'success']
    assert len({item['chain_id'] for item in events}) == 1
    assert len({item['event_id'] for item in events}) == 2
    assert 'private' not in str(events)


def test_tool_activity_send_timeout_does_not_block_execution(monkeypatch, enabled_client_channels):
    from channels import desktop_ws

    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    monkeypatch.setattr('core.memory.action_trace.finalize_display', lambda *args: None)
    monkeypatch.setattr(desktop_ws, '_SEND_TIMEOUT_S', 0.05)
    monkeypatch.setattr(desktop_ws, '_TOOL_STATUS_SEND_TIMEOUT_S', 0.05)

    class _HangingWS:
        async def send_text(self, _text):
            await asyncio.sleep(1)

        async def close(self, code=1000, reason=""):
            return

    desktop_ws._current_ws = _HangingWS()

    async def execute(*args, **kwargs):
        return SimpleNamespace(status='tool_executed', confirmation_request=None, result='ok')

    try:
        started = time.perf_counter()
        outcome = asyncio.run(tool_activity.execute_visible(
            execute, 'get_time', {}, 'owner', 'owner', False, None,
            origin='assistant_loop', char_id='char',
        ))
        assert outcome.status == 'tool_executed'
        assert time.perf_counter() - started < 0.4
        assert desktop_ws.is_connected() is False
    finally:
        desktop_ws._current_ws = None


def test_group_does_not_emit_owner_display(monkeypatch):
    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    async def execute(*args, **kwargs): return 'ok'
    assert asyncio.run(tool_activity.execute_visible(execute, 'get_time', {}, 'owner', 'group', True, None, origin='assistant_loop', char_id='char')) == 'ok'


def test_only_trusted_action_footer_becomes_narration():
    from admin.routers.chat_log import _parse_day
    entries = _parse_day('## 12:00\n**角色**：做了一件事：get_time\n> emotion:neutral intensity:1 trigger:action_trace turn_id:receipt\n---\n')
    assert entries[0]['entry_kind'] == 'narration'
    assert entries[0]['turn_id'] == 'receipt'
    entries = _parse_day('## 12:00\n**角色**：做了一件事：get_time\n> emotion:neutral intensity:1\n---\n')
    assert 'entry_kind' not in entries[0]


def test_receipt_history_recovers_without_a_chat_file(sandbox, monkeypatch, tmp_path):
    from datetime import datetime
    from core.memory import action_trace
    from admin.routers import chat_log
    import time
    monkeypatch.setattr(action_trace, '_enabled', lambda: True)
    from tests.fixtures.session_grants import issue
    grant = issue(monkeypatch, owner='owner', char='char')
    event = {'type': 'tool_activity', 'event_id': 'a', 'chain_id': 'c', 'char_id': 'char',
             'source': 'reality', 'origin': 'autonomy', 'tool_name': 'get_time', 'status': 'error', 'ts': time.time()}
    action_trace.finalize_display('owner', 'char', event)
    day = datetime.fromtimestamp(event['ts']).strftime('%Y-%m-%d')
    assert day in asyncio.run(chat_log.list_dates(x_presence_session=grant.session_id))['dates']
    result = asyncio.run(chat_log.get_day(day, x_presence_session=grant.session_id))
    assert result['entries'][0]['tool_activity'] == event
    action_trace.finalize_display('owner', 'char', {**event, 'status': 'success'})
    assert len(asyncio.run(chat_log.get_day(day, x_presence_session=grant.session_id))['entries']) == 1


def _summary_harness(monkeypatch):
    """Shared harness: capture published events and the args the tool sees."""
    published = []
    seen_args = []
    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    monkeypatch.setattr('core.memory.action_trace.finalize_display', lambda *args: None)

    async def send(event):
        published.append(event)

    monkeypatch.setattr('channels.desktop_ws._send_json', send)

    async def execute(tool_name, tool_args, *args, **kwargs):
        seen_args.append(dict(tool_args))
        return SimpleNamespace(status='tool_executed', confirmation_request=None)

    return published, seen_args, execute


def test_purpose_becomes_event_summary_and_is_stripped_from_tool_args(monkeypatch):
    published, seen_args, execute = _summary_harness(monkeypatch)
    original = {'purpose': '生成交互小清单', 'date': 'today'}
    asyncio.run(tool_activity.execute_visible(
        execute, 'get_schedule', original, 'owner', 'owner', False, None,
        origin='assistant_loop', char_id='char'))
    # The tool itself never sees the reserved key, and the caller's dict
    # is not mutated.
    assert seen_args == [{'date': 'today'}]
    assert original == {'purpose': '生成交互小清单', 'date': 'today'}
    # Both publishes (running, then final) carry the summary.
    assert [item.get('summary') for item in published] == ['生成交互小清单', '生成交互小清单']
    assert [item['status'] for item in published] == ['running', 'success']


def test_summary_alias_is_stripped_and_used_when_purpose_absent(monkeypatch):
    published, seen_args, execute = _summary_harness(monkeypatch)
    asyncio.run(tool_activity.execute_visible(
        execute, 'get_time', {'summary': '看一眼现在几点'}, 'owner', 'owner', False, None,
        origin='assistant_loop', char_id='char'))
    assert seen_args == [{}]
    assert published[0]['summary'] == '看一眼现在几点'


def test_no_purpose_event_shape_is_unchanged(monkeypatch):
    published, seen_args, execute = _summary_harness(monkeypatch)
    asyncio.run(tool_activity.execute_visible(
        execute, 'get_time', {'tz': 'local'}, 'owner', 'owner', False, None,
        origin='assistant_loop', char_id='char'))
    assert seen_args == [{'tz': 'local'}]
    assert published and all('summary' not in item for item in published)


def test_group_path_also_strips_purpose(monkeypatch):
    # Non-owner/group executions skip the display event entirely, but the
    # reserved key must still never reach the tool itself.
    monkeypatch.setattr('core.config_loader.get_config', lambda: {'scheduler': {'owner_id': 'owner'}})
    seen_args = []

    async def execute(tool_name, tool_args, *args, **kwargs):
        seen_args.append(dict(tool_args))
        return 'ok'

    result = asyncio.run(tool_activity.execute_visible(
        execute, 'get_time', {'purpose': '群里查时间'}, 'owner', 'group', True, None,
        origin='assistant_loop', char_id='char'))
    assert result == 'ok'
    assert seen_args == [{}]


def test_with_purpose_parameter_injects_without_mutating_or_overriding():
    from core.tool_runtime.exposure import _with_purpose_parameter
    base = {'type': 'object', 'properties': {'date': {'type': 'string'}}, 'required': ['date']}
    merged = _with_purpose_parameter(base)
    assert merged['properties']['purpose']['type'] == 'string'
    assert 'purpose' not in merged['required']
    assert 'purpose' not in base['properties']
    own = {'type': 'object', 'properties': {'purpose': {'type': 'string', 'description': 'tool-owned'}}}
    assert _with_purpose_parameter(own) is own
    bare = _with_purpose_parameter({'type': 'object'})
    assert bare['properties']['purpose']['type'] == 'string'


def test_receipt_history_replay_keeps_summary(sandbox, monkeypatch):
    from datetime import datetime
    from core.memory import action_trace
    from admin.routers import chat_log
    import time
    monkeypatch.setattr(action_trace, '_enabled', lambda: True)
    from tests.fixtures.session_grants import issue
    grant = issue(monkeypatch, owner='owner', char='char')
    event = {'type': 'tool_activity', 'event_id': 'with-summary', 'chain_id': 'c', 'char_id': 'char',
             'source': 'reality', 'origin': 'chat', 'tool_name': 'get_schedule', 'status': 'success',
             'summary': '生成交互小清单', 'ts': time.time()}
    action_trace.finalize_display('owner', 'char', event)
    day = datetime.fromtimestamp(event['ts']).strftime('%Y-%m-%d')
    result = asyncio.run(chat_log.get_day(day, x_presence_session=grant.session_id))
    activities = [entry['tool_activity'] for entry in result['entries'] if 'tool_activity' in entry]
    assert activities and activities[0]['summary'] == '生成交互小清单'

def test_generated_template_title_is_hidden_without_touching_tool_input(monkeypatch):
    published, seen_args, execute = _summary_harness(monkeypatch)
    payload = {"purpose": "为主人打开资料", "query": "主人原文不应被改写", "summary": "查阅《主人公》"}
    asyncio.run(tool_activity.execute_visible(
        execute, "search", payload, "owner", "owner", False, None,
        origin="assistant_loop", char_id="char"))
    assert seen_args == [{"query": "主人原文不应被改写"}]
    assert [event.get("summary") for event in published] == ["查阅《主人公》"] * 2


def test_private_draft_activity_does_not_echo_filename(monkeypatch):
    published, seen_args, execute = _summary_harness(monkeypatch)
    payload = {"purpose": "保存 draft-secret.txt", "filename": "draft-secret.txt",
               "content": "private", "private_draft": True}
    asyncio.run(tool_activity.execute_visible(
        execute, "write_artifact", payload, "owner", "owner", False, None,
        origin="assistant_loop", char_id="char"))
    assert seen_args[0]["filename"] == "draft-secret.txt"
    assert len(published) == 2 and all("draft-secret" not in str(event) for event in published)


def test_tool_activity_hides_private_title_before_explicit_share_completes(sandbox, monkeypatch):
    from core.tools import chat_artifacts

    published, _, execute = _summary_harness(monkeypatch)
    draft = json.loads(chat_artifacts.write_artifact(
        "draft-secret.txt", "private", user_id="owner", char_id="char", private_draft=True))
    payload = {"purpose": "add draft-secret.txt", "type": "artifact_ref", "ref": draft["id"]}
    asyncio.run(tool_activity.execute_visible(
        execute, "space_add_item", payload, "owner", "owner", False, None,
        origin="assistant_loop", char_id="char"))
    assert len(published) == 2 and all("draft-secret" not in str(event) for event in published)
