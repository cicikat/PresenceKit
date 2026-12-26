"""
tests/test_tool_loop.py — Brief 28 · tool loop 多步工具执行器

覆盖 cc-tasks/28-tool-loop多步工具执行器.md §4 的 12 项测试。
LLM 全 mock：core.llm_client.chat_turn / chat / chat_stream 按脚本吐结果，
不发真实网络请求。tool_dispatcher.execute_structured 多数场景也 mock（脚本化 result/ask_confirm），
只有「action_trace 落痕」一项使用真实 dispatcher 走真实落盘（sandbox 隔离）。
"""

from __future__ import annotations

from tests.tool_registry import patch_registry
from tests.fixtures.public_assets import TEST_CHAR_ID

import asyncio
import json

import pytest

from core.llm_client import ChatTurn


# ── 公共 helper ──────────────────────────────────────────────────────────────

def _make_pipeline():
    from core.pipeline import Pipeline
    return Pipeline(character=None, lore_engine=None)


@pytest.fixture(autouse=True)
def _patch_char_name(monkeypatch):
    """_voice_reanchor() 需要 get_char_name()；测试不关心真实角色资产，固定返回一个名字。"""
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda char_id=None: "小星")


def _patch_tool_loop_config(monkeypatch, **overrides):
    cfg = {
        "tool_loop": {
            "max_steps": 5,
            "total_timeout_s": 90,
        },
        "tool_exposure": {"path_c": {
            "categories": ["info", "desktop", "memory"],
            "exclude_tools": ["toy_vibrate", "toy_stop", "toy_pattern", "write_toy_file"],
        }},
    }
    for key in ("categories", "exclude_tools"):
        if key in overrides:
            cfg["tool_exposure"]["path_c"][key] = overrides.pop(key)
    cfg["tool_loop"].update(overrides)
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    # model_registry imports get_config at module scope.  Isolate these loop
    # tests from any local model-specific tool preset in ignored config.yaml;
    # tests that exercise a binding replace these two fakes explicitly.
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: {"presets": {}})
    monkeypatch.setattr("core.model_registry._resolve_preset_name", lambda *args, **kwargs: "legacy")
    return cfg


def _patch_tools_schema(monkeypatch, names):
    from core.tool_dispatcher import _TOOL_REGISTRY
    for name in names:
        if name not in _TOOL_REGISTRY:
            monkeypatch.setitem(_TOOL_REGISTRY, name, {"category": "info"})
    schema = [
        {"type": "function", "function": {"name": n, "description": "", "parameters": {"type": "object", "properties": {}}}}
        for n in names
    ]
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", lambda categories=None, **kwargs: schema)


async def test_schema_internal_typeerror_is_not_retried_without_identity(sandbox, monkeypatch):
    """A provider bug must not trigger a second, identity-free schema request."""
    _patch_tool_loop_config(monkeypatch)
    calls = []
    def broken_schema(categories=None, *, char_id=None, uid=None, only_names=None, autonomy=False):
        calls.append((uid, char_id))
        raise TypeError("fixture schema implementation failed")
    monkeypatch.setattr("core.tool_dispatcher.get_tools_schema", broken_schema)
    with pytest.raises(TypeError, match="fixture schema implementation failed"):
        await _make_pipeline().tools.run(
            [{"role": "user", "content": "Read the fixture."}],
            uid="fixture-owner", char_id=TEST_CHAR_ID, session_state=object(),
        )
    assert calls == [("fixture-owner", TEST_CHAR_ID)]


def _script_chat_turn(monkeypatch, turns: list[ChatTurn]):
    calls: list[dict] = []
    it = iter(turns)

    async def _fake(messages, tools, **kw):
        # Simulate the model's discovery round before the business script.
        entries = [t["function"]["name"] for t in tools if t["function"]["name"].startswith("load_tools_")]
        if entries:
            tc = [{"id": name, "name": name, "arguments": {}} for name in entries]
            return ChatTurn(content="", tool_calls=tc, assistant_message={"role": "assistant", "content": None,
                "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": "{}"}} for c in tc]})
        calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        return next(it)

    monkeypatch.setattr("core.llm_client.chat_turn", _fake)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("self_enabled", [False, True])
async def test_missing_role_cannot_inherit_global_tool_surface_or_execute(sandbox, monkeypatch, self_enabled):
    """Unavailable role policy must not expose or execute globally enabled tools."""
    from core import asset_registry, character_loader
    from tests.fixtures.public_assets import install_public_character_cards
    install_public_character_cards(sandbox)
    monkeypatch.setattr(asset_registry, "_registry", None)
    monkeypatch.setattr(character_loader, "_character_cache", {})
    cfg = _patch_tool_loop_config(monkeypatch, categories=["info"], exclude_tools=[])
    cfg["self_management"] = {"enabled": self_enabled}
    path = asset_registry.get_registry().resolve(TEST_CHAR_ID, "character").path()
    path.unlink()
    executed = []
    observed = []
    requested = set()
    async def invoke(invocation):
        executed.append(invocation)
        return "executed"
    patch_registry(monkeypatch, {"fixture_policy_read": {
        "category": "info", "description": "Synthetic read", "effect": "read", "func": invoke, "invoke": invoke,
        "parameters": {"type": "object", "properties": {}},
    }})
    async def model(messages, tools, **kwargs):
        names = [s["function"]["name"] for s in tools]
        observed.extend(names)
        name = "fixture_policy_read" if "fixture_policy_read" in names else "load_tools_info"
        if name in names and name not in requested:
            requested.add(name)
            return ChatTurn(content="", tool_calls=[{"id": "probe", "name": name, "arguments": {}}], assistant_message={})
        return ChatTurn(content="done", tool_calls=[], assistant_message={})
    monkeypatch.setattr("core.llm_client.chat_turn", model)
    async def closing(*args, **kwargs):
        return "done"
    monkeypatch.setattr("core.llm_client.chat", closing)
    await _make_pipeline().tools.run([{"role": "user", "content": "hi"}], uid="owner", char_id=TEST_CHAR_ID, session_state=object())
    assert executed == []
    assert observed == []


async def test_conversation_stop_cancels_tool_loop_without_retry_or_closing_generation(sandbox, monkeypatch):
    """Explicit stop propagates out of the real tool runner without a fallback call."""
    from core import conversation_control as control, conversation_execution as execution
    from tests.fixtures.session_grants import issue
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ['read_diary'])
    grant = issue(monkeypatch, owner='fixture_owner', char=TEST_CHAR_ID, label='desktop_fixture')
    entered, closed = asyncio.Event(), asyncio.Event()
    calls = []

    async def model(*args, **kwargs):
        calls.append('tool_model')
        try:
            entered.set()
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def forbidden(*args, **kwargs):
        pytest.fail('stopped loop entered closing generation or fallback')

    monkeypatch.setattr('core.llm_client.chat_turn', model)
    monkeypatch.setattr('core.llm_client.chat', forbidden)
    pipeline = _make_pipeline()

    async def run():
        execution.started()
        return await pipeline.tools.run([{'role': 'user', 'content': 'fixture request'}],
            uid=grant.owner_id, char_id=grant.char_id, session_state=object())

    task = asyncio.create_task(execution.execute(grant=grant, request_id='loop_stop_fixture',
        payload={'message': 'fixture request'}, executor=run))
    await asyncio.wait_for(entered.wait(), 2)
    execution.stop_execution(grant.memory_scope, control.active(grant.memory_scope)[0]['execution_id'])
    result = await asyncio.wait_for(task, 2)
    assert result['state'] == 'stopped'
    assert closed.is_set()
    assert calls == ['tool_model']


def test_timeout_closes_only_missing_tool_receipts():
    from core.llm_protocol import canonical_tool_history
    from core.owner_chat.tool_loop_steps import close_timed_out_packet
    messages = [{'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': key, 'type': 'function', 'function': {'name': 'web_search', 'arguments': '{}'}}
        for key in ('first', 'second')]},
        {'role': 'tool', 'tool_call_id': 'first', 'content': 'preserved'}]
    close_timed_out_packet(messages)
    close_timed_out_packet(messages)
    assert len(messages) == 3 and messages[-1]['tool_call_id'] == 'second'
    assert '超时' in messages[-1]['content']
    canonical_tool_history(messages + [{'role': 'user', 'content': 'latest'}])


@pytest.mark.parametrize('stop', [False, True])
async def test_read_yields_to_intervening_chat_and_resumes_once(sandbox, monkeypatch, stop):
    from core import conversation_control as control, conversation_execution as execution
    from core.memory import short_term
    from core.owner_chat.tool_continuation import owner_gate
    from core.tool_dispatcher import ToolExecutionOutcome
    from tests.fixtures.session_grants import issue
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ['web_search'])
    grant = issue(monkeypatch, owner='fixture_owner', char=TEST_CHAR_ID, label='mobile_fixture')
    scope = grant.memory_scope
    calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content='', tool_calls=[{'id': 'query', 'name': 'web_search', 'arguments': {'query': 'weather'}}],
                 assistant_message={'role': 'assistant', 'content': None}),
        ChatTurn(content='查到了', tool_calls=[], assistant_message={'role': 'assistant', 'content': '查到了'}),
    ])
    finals = _patch_final_chat(monkeypatch, text='查到了最新天气')
    lock, entered, finish = asyncio.Lock(), asyncio.Event(), asyncio.Event()

    async def lookup(*args, **kwargs):
        entered.set()
        await finish.wait()
        return ToolExecutionOutcome(status='tool_executed', result='sunny')

    monkeypatch.setattr('core.tool_dispatcher.execute_structured', lookup)
    pipeline = _make_pipeline()

    async def run():
        execution.input_message('initial')
        async with owner_gate(lock, scope, True):
            execution.started()
            reply = await pipeline.tools.run([{'role': 'user', 'content': 'initial'}],
                uid=scope.uid, char_id=scope.character_id, session_state=object())
            assert lock.locked()
            return {'turn_id': control.active(scope)[0]['turn_id'], 'reply': reply}

    task = asyncio.create_task(execution.execute(grant=grant, request_id='query_fixture',
        payload={'message': 'initial'}, executor=run))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        row = control.snapshot(scope)['executions'][0]
        assert row['background'] and not lock.locked()
        async with lock:
            assert short_term.load_for_prompt(scope.uid, char_id=scope.character_id)[-1]['content'] == 'initial'
            for who in ('desktop', 'mobile'):
                for role in ('user', 'assistant'):
                    short_term.append(scope.uid, role, who + role, turn_id=who, char_id=scope.character_id)
            if stop:
                execution.stop_execution(scope, row['execution_id'])
                assert (await asyncio.wait_for(task, 2))['state'] == 'stopped'
                assert lock.locked() and len(calls) == 1 and not finals
                assert len(execution.stopped_turns(scope)) == 1
                return
            finish.set()
            await asyncio.sleep(0)
            assert len(calls) == 1
        result = await asyncio.wait_for(task, 5)
        assert result['turn_id'] == row['turn_id']
        assert not execution.stopped_turns(scope)
        assert not lock.locked() and len(calls) == 2
        for messages in (calls[1]['messages'], finals[-1]):
            assert [m['content'] for m in messages if m['role'] == 'user'] == ['initial', 'desktopuser', 'mobileuser']
            assert any('sunny' in str(m.get('content')) for m in messages if m['role'] == 'tool')
    finally:
        finish.set()
        await asyncio.gather(task, return_exceptions=True)


def _script_execute(monkeypatch, results: list[tuple]):
    from core.tool_dispatcher import ToolExecutionOutcome

    calls: list[dict] = []
    it = iter(results)

    def _as_outcome(item):
        if isinstance(item, ToolExecutionOutcome):
            return item
        result, ask_confirm = item
        if ask_confirm:
            return ToolExecutionOutcome(
                status="confirmation_required",
                result=result,
                confirmation_request=ask_confirm,
            )
        status = "tool_executed" if result else "tool_failed"
        return ToolExecutionOutcome(status=status, result=result)

    async def _fake(tool_name, tool_args, user_id, target_id, is_group, session_state, *, origin, char_id,
                     bypass_read_log=False, tool_status_observer=None, allowed_tool_names=None):
        calls.append({
            "tool_name": tool_name, "tool_args": tool_args,
            "user_id": user_id, "target_id": target_id,
            "is_group": is_group, "origin": origin, "char_id": char_id,
            "bypass_read_log": bypass_read_log,
        })
        return _as_outcome(next(it))

    monkeypatch.setattr("core.tool_dispatcher.execute_structured", _fake)
    return calls


def _patch_final_chat(monkeypatch, text: str):
    calls: list[list[dict]] = []

    async def _fake(messages, tools=None, max_tokens_override=None, use_vision=False, call_category="chat",
                     char_id=None, is_proactive=False):
        calls.append([dict(m) for m in messages])
        return text

    monkeypatch.setattr("core.llm_client.chat", _fake)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize('stream', [False, True])
@pytest.mark.parametrize('metadata_leak', [False, True])
async def test_empty_tool_free_closing_preserves_existing_natural_answer(monkeypatch, sandbox, stream, metadata_leak):
    """A successful tool turn must not lose its answer to an empty extra closing."""
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ['web_search'])
    natural = 'load_tools_memory' if metadata_leak else 'The fixture is ready.{false}'
    _script_chat_turn(monkeypatch, [
        ChatTurn(content='', tool_calls=[{'id': 'lookup', 'name': 'web_search', 'arguments': {}}],
                 assistant_message={'role': 'assistant', 'tool_calls': [{'id': 'lookup', 'type': 'function', 'function': {'name': 'web_search', 'arguments': '{}'}}]}),
        ChatTurn(content=natural, tool_calls=[], assistant_message={'role': 'assistant', 'content': natural}),
    ])
    executions = _script_execute(monkeypatch, [('Synthetic fixture status: ready.', None)])
    _patch_final_chat(monkeypatch, text='')
    async def empty_stream(*args, **kwargs):
        if False:
            yield ''
    monkeypatch.setattr('core.llm_client.chat_stream', empty_stream)
    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{'role': 'user', 'content': 'Read the fixture.'}], uid='fixture-owner',
        char_id=TEST_CHAR_ID, session_state=object(), stream=stream)
    text = ''.join([piece async for piece in result]) if stream else result
    assert text == ('' if metadata_leak else 'The fixture is ready.')
    assert len(executions) == 1


@pytest.mark.asyncio
async def test_per_turn_exclude_tools_hides_only_completed_fast_path_tool(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["get_time", "web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="direct response", tool_calls=[], assistant_message={"role": "assistant", "content": "direct response"}),
    ])

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "what time is it"}],
        uid="u1",
        char_id=TEST_CHAR_ID,
        session_state=object(),
        exclude_tools={"get_time"},
    )

    assert result == "direct response"
    exposed_names = [
        (schema.get("function") or schema).get("name")
        for schema in chat_turn_calls[0]["tools"]
    ]
    assert "get_time" not in exposed_names
    assert "web_search" in exposed_names


@pytest.mark.asyncio
async def test_without_per_turn_exclusion_native_fc_can_call_get_time(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["get_time", "web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "time_1", "name": "get_time", "arguments": {}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="已查到时间", tool_calls=[], assistant_message={"role": "assistant", "content": "已查到时间"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("工具已执行：get_time，结果：当前时间 10:00", None)])
    _patch_final_chat(monkeypatch, text="现在十点。")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "what time is it"}],
        uid="u1",
        char_id=TEST_CHAR_ID,
        session_state=object(),
        exclude_tools=set(),
    )

    assert result == "现在十点。"
    assert execute_calls[0]["tool_name"] == "get_time"
    exposed_names = [
        (schema.get("function") or schema).get("name")
        for schema in chat_turn_calls[0]["tools"]
    ]
    assert "get_time" in exposed_names


@pytest.mark.asyncio
async def test_same_life_records_query_runs_once_per_chat_turn(monkeypatch, sandbox):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["read_life_records"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(content="", tool_calls=[{"id": "read1", "name": "read_life_records", "arguments": {"date_from": "2026-09-26"}}], assistant_message={"role": "assistant", "content": None}),
        ChatTurn(content="", tool_calls=[{"id": "read2", "name": "read_life_records", "arguments": {"date_from": "2026-09-26"}}], assistant_message={"role": "assistant", "content": None}),
        ChatTurn(content="done", tool_calls=[], assistant_message={"role": "assistant", "content": "done"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("工具已执行：read_life_records，结果：找到记录", None)])
    _patch_final_chat(monkeypatch, text="已查到。")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查昨天记录"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(),
    )

    assert result == "已查到。"
    assert [call["tool_name"] for call in execute_calls] == ["read_life_records"]


@pytest.mark.asyncio
async def test_identical_arguments_different_read_tools_never_share_results(monkeypatch, sandbox):
    """Catch the 329 collision through the actual owner tool loop."""
    _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    names = ["read_life_records", "list_self_capabilities", "read_self_action_history"]
    _patch_tools_schema(monkeypatch, names)
    _script_chat_turn(monkeypatch, [
        *[ChatTurn(content="", tool_calls=[{"id": name, "name": name, "arguments": {}}], assistant_message={}) for name in names],
        ChatTurn(content="done", tool_calls=[], assistant_message={}),
    ])
    executed = _script_execute(monkeypatch, [(f"distinct result {name}", None) for name in names])
    _patch_final_chat(monkeypatch, text="按实际记录回答。")
    result = await _make_pipeline().tools.run([{"role":"user","content":"查生活记录和权限"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object())
    assert [call["tool_name"] for call in executed] == names
    assert result == "按实际记录回答。"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["failure", "permission", "revision"])
async def test_read_reuse_requires_success_and_unchanged_grants_and_data(monkeypatch, sandbox, change):
    """Retry failed reads and reexecute when settings/data changed mid-turn."""
    from core.tool_dispatcher import ToolExecutionOutcome
    cfg = _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["read_life_records"])
    def turns():
        yield ChatTurn(content="", tool_calls=[{"id":"one","name":"read_life_records","arguments":{}}], assistant_message={})
        if change == "permission": cfg["life_records"] = {"character_readable":False}
        if change == "revision":
            path = sandbox.life_records_db(char_id=TEST_CHAR_ID);path.parent.mkdir(parents=True, exist_ok=True);path.write_bytes(b"revision changed")
        yield ChatTurn(content="", tool_calls=[{"id":"two","name":"read_life_records","arguments":{}}], assistant_message={})
        yield ChatTurn(content="done", tool_calls=[], assistant_message={})
    _script_chat_turn(monkeypatch, turns())
    first = ToolExecutionOutcome(status="tool_failed", result="temporarily unavailable") if change == "failure" else ("first result",None)
    executed = _script_execute(monkeypatch, [first, ("new result", None)])
    _patch_final_chat(monkeypatch, text="明确说明读取状态。")
    await _make_pipeline().tools.run([{"role":"user","content":"查生活记录"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object())
    assert len(executed) == 2


@pytest.mark.asyncio
async def test_meal_question_keeps_goal_and_real_grocery_details_without_self_db(monkeypatch,sandbox):
    """Actual dispatcher/storage -> final provider boundary retains goal and quantities.

    Only the model is scripted; real-model acceptance is recorded separately.
    """
    from core import life_records
    cfg=_patch_tool_loop_config(monkeypatch,exclude_tools=[])
    cfg['scheduler']={'owner_id':'u1'}
    cfg['life_records']={'enabled':True,'character_readable':True}
    monkeypatch.setattr(life_records,'get_config',lambda:cfg)
    life_records.sync('u1','fixture-device',{
        'owner_id':'u1','operation_id':'grocery-upload','record_id':'grocery-fixture','action':'upsert','base_revision':0,
        'record':{'category':'cart','occurred_on':'2026-11-14','captured_at':'2026-11-14T12:00:00Z',
                  'title':'购物食材','items':[],'note':'用户确认：米饭4份，青菜4份，鸡蛋12枚。','user_edited_fields':['note']}},char_id=TEST_CHAR_ID)
    _patch_tools_schema(monkeypatch,['read_life_records','self_db_tables'])
    model_calls=_script_chat_turn(monkeypatch,[
        ChatTurn(content='',tool_calls=[{'id':'index','name':'read_life_records','arguments':{}}],assistant_message={}),
        ChatTurn(content='',tool_calls=[{'id':'detail','name':'read_life_records','arguments':{'record_id':'grocery-fixture'}}],assistant_message={}),
        ChatTurn(content='可以根据份量估算。',tool_calls=[],assistant_message={}),
    ])
    closing=_patch_final_chat(monkeypatch,text='按每餐各一份米饭青菜和两枚鸡蛋，大约4餐，剩4枚鸡蛋。')
    question='前些天买的那些东西大概可以吃几餐？每餐米饭青菜各一份、鸡蛋两枚。'
    result=await _make_pipeline().tools.run([{'role':'user','content':question}],uid='u1',char_id=TEST_CHAR_ID,session_state=object())
    assert '4餐' in result
    final=closing[-1]
    assert any(row.get('role')=='user' and row.get('content')==question for row in final)
    evidence='\n'.join(row.get('content','') for row in final if row.get('role')=='tool')
    assert all(value in evidence for value in ['米饭4份','青菜4份','鸡蛋12枚'])
    assert any('status=detail' in row.get('content','') for row in final if row.get('role')=='tool')


@pytest.mark.asyncio
async def test_past_action_question_gets_audit_before_model_answer(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[])
    _patch_tools_schema(monkeypatch, ["get_time"])
    monkeypatch.setattr("core.tool_audit.query", lambda *args, **kwargs: [{
        "tool": "read_life_records", "status": "success", "time": "2026-09-26T01:00:00+00:00",
    }])
    monkeypatch.setattr("core.self_management.store.query_audit", lambda *args, **kwargs: [])
    calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="有记录", tool_calls=[], assistant_message={"role": "assistant", "content": "有记录"}),
    ])

    await _make_pipeline().tools.run(
        [{"role": "user", "content": "昨晚你调用了什么工具？"}], uid="u1",
        char_id=TEST_CHAR_ID, session_state=object(),
    )

    audit_messages = [message for message in calls[0]["messages"]
                      if message.get("_layer") == "11.4_tool_audit_grounding"]
    assert len(audit_messages) == 1
    assert "read_life_records" in audit_messages[0]["content"]


# ── 1. 自然终止（从未调用工具）───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_natural_termination_no_tool(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="直接回答，不用工具", tool_calls=[],
                 assistant_message={"role": "assistant", "content": "直接回答，不用工具"}),
    ])
    execute_calls = _script_execute(monkeypatch, [])

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "直接回答，不用工具"
    assert len(chat_turn_calls) == 1
    assert execute_calls == []


# ── 1b. 网关返回空自然终止 → 不带 tools 强制收尾 ───────────────────────────

@pytest.mark.asyncio
async def test_empty_natural_termination_falls_back_to_tool_free_final(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(content="", tool_calls=[], assistant_message={"role": "assistant", "content": ""}),
    ])
    execute_calls = _script_execute(monkeypatch, [])
    final_calls = _patch_final_chat(monkeypatch, text="降级后的正常回复")

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "降级后的正常回复"
    assert execute_calls == []
    assert len(final_calls) == 1
    assert any(
        m.get("role") == "system" and "工具用完了" in m.get("content", "")
        for m in final_calls[0]
    )


# ── 2 + 4. 两步循环自然终止（用过工具），含 voice_reanchor 收尾 ──────────────

@pytest.mark.asyncio
async def test_two_step_natural_termination_with_tool_includes_reanchor(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "天气"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="查到了", tool_calls=[], assistant_message={"role": "assistant", "content": "查到了"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("晴，25度", None)])
    final_calls = _patch_final_chat(monkeypatch, text="今天挺晴朗的～")

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "今天天气"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "今天挺晴朗的～"
    assert len(chat_turn_calls) == 2
    assert len(execute_calls) == 1
    assert execute_calls[0]["tool_name"] == "web_search"
    assert execute_calls[0]["origin"] == "assistant_loop"

    final_messages = final_calls[-1]
    tool_msgs = [m for m in final_messages if m.get("role") == "tool" and not m.get("tool_call_id", "").startswith("load_tools_")]
    assert len(tool_msgs) == 1
    assert tool_msgs[0]["tool_call_id"] == "call_1"
    assert "<<<TOOL_DATA_START>>>" in tool_msgs[0]["content"]
    assert "<<<TOOL_DATA_END>>>" in tool_msgs[0]["content"]
    assert "晴，25度" in tool_msgs[0]["content"]
    assert "请用" not in tool_msgs[0]["content"]

    reanchor_msgs = [
        m for m in final_messages
        if m.get("role") == "system" and "工具用完了" in m.get("content", "")
    ]
    assert len(reanchor_msgs) == 1


# ── 3. 步数耗尽 → 强制收尾（不带 tools），含 voice_reanchor ─────────────────

@pytest.mark.asyncio
async def test_steps_exhausted_forces_closing(monkeypatch):
    _patch_tool_loop_config(monkeypatch, max_steps=2)
    _patch_tools_schema(monkeypatch, ["web_search"])

    def _turn(i):
        return ChatTurn(
            content="",
            tool_calls=[{"id": f"call_{i}", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        )

    chat_turn_calls = _script_chat_turn(monkeypatch, [_turn(1), _turn(2)])
    execute_calls = _script_execute(monkeypatch, [("r1", None), ("r2", None)])
    final_calls = _patch_final_chat(monkeypatch, text="收尾回复")

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "查两次"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "收尾回复"
    assert len(chat_turn_calls) == 2
    assert len(execute_calls) == 2
    final_messages = final_calls[-1]
    assert any(
        m.get("role") == "system" and "工具用完了" in m.get("content", "")
        for m in final_messages
    )


# ── 5. exclude_tools：排除工具不出现在 schema 里 ────────────────────────────

@pytest.mark.asyncio
async def test_exclude_tools_filtered_from_schema(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=["toy_vibrate"])
    _patch_tools_schema(monkeypatch, ["web_search", "toy_vibrate"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="ok", tool_calls=[], assistant_message={"role": "assistant", "content": "ok"}),
    ])
    _script_execute(monkeypatch, [])

    pipeline = _make_pipeline()
    await pipeline.tools.run(
        [{"role": "user", "content": "hi"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    tool_names = {t["function"]["name"] for t in chat_turn_calls[0]["tools"]}
    assert "web_search" in tool_names
    assert "toy_vibrate" not in tool_names


# ── 6. 单步工具异常 → 不中断循环，失败文案回填 ──────────────────────────────

@pytest.mark.asyncio
async def test_single_tool_exception_does_not_abort_loop(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="虽然出错了但还是回答你", tool_calls=[],
                 assistant_message={"role": "assistant", "content": "虽然出错了但还是回答你"}),
    ])

    async def _raise(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr("core.tool_dispatcher.execute_structured", _raise)
    final_calls = _patch_final_chat(monkeypatch, text="收尾")

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "收尾"
    assert len(chat_turn_calls) == 2
    tool_msg = next(m for m in final_calls[-1] if m.get("tool_call_id") == "call_1")
    assert '"failure_code": "tool_failed"' in tool_msg['content']
    assert 'RuntimeError' in tool_msg['content']
    assert 'boom' not in tool_msg['content']


# ── 7. ask_confirm → 立即强制收尾，询问文字在回填里 ─────────────────────────

@pytest.mark.asyncio
async def test_ask_confirm_forces_immediate_stop(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["device_shutdown"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "device_shutdown", "arguments": {}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="不应该走到这一步", tool_calls=[],
                 assistant_message={"role": "assistant", "content": "x"}),
    ])
    ask_text = "你确定要关机（60秒后）吗？回复\"确认\"来执行，回复其他内容取消。"
    execute_calls = _script_execute(monkeypatch, [(None, ask_text)])

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "关机"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == ask_text
    assert len(chat_turn_calls) == 1  # 立即停止，不会有第二次决策
    assert len(execute_calls) == 1


# ── 8. tool_loop_active 总闸：开关/owner/preset 三项门控 ────────────────────

def test_tool_loop_active_gating(monkeypatch):
    from core.tool_dispatcher import tool_loop_active

    def _cfg(enabled=True, owner="u1"):
        return {"tool_loop": {"enabled": enabled}, "scheduler": {"owner_id": owner}}

    class _FakeMcFc:
        tool_call_mode = "function_calling"

    class _FakeMcXml:
        tool_call_mode = "xml_fallback"

    # tool_dispatcher.py 顶层 `from core.config_loader import get_config`——
    # 要打到 tool_loop_active() 实际用的那个名字，得 patch 模块内绑定的引用，
    # 而不是 core.config_loader.get_config 本体。
    monkeypatch.setattr("core.model_registry.get_model_client", lambda cat: _FakeMcFc())

    monkeypatch.setattr('core.config_loader.get_config', lambda: _cfg(enabled=False))
    assert tool_loop_active("u1") is False  # 总开关关

    monkeypatch.setattr('core.config_loader.get_config', lambda: _cfg(enabled=True, owner="u2"))
    assert tool_loop_active("u1") is False  # 非 owner

    monkeypatch.setattr('core.config_loader.get_config', lambda: _cfg(enabled=True, owner="u1"))
    assert tool_loop_active("u1") is True  # 三项全满足

    monkeypatch.setattr("core.model_registry.get_model_client", lambda cat: _FakeMcXml())
    assert tool_loop_active("u1") is False  # 小模型 xml_fallback 路径不激活


def test_tool_loop_active_character_override(monkeypatch):
    """109-a：角色卡 on/off 覆盖全局；缺失/非法值仍回落全局。"""
    from dataclasses import dataclass
    from core.tool_runtime import runtime_ports
    from core.tool_dispatcher import tool_loop_active

    @dataclass
    class _Char:
        presence_ext: dict

    class _FakeMcFc:
        tool_call_mode = "function_calling"

    monkeypatch.setattr(
        'core.config_loader.get_config',
        lambda: {"tool_loop": {"enabled": False}, "scheduler": {"owner_id": "u1"}},
    )
    monkeypatch.setattr("core.model_registry.get_model_client", lambda cat: _FakeMcFc())

    live_character = _Char({"tool_loop": "on"})
    monkeypatch.setattr(
        runtime_ports,
        "_ports",
        runtime_ports.ToolRuntimePorts(
            loaded_tool_loop_override_reader=lambda: live_character.presence_ext.get("tool_loop")
        ),
    )
    assert tool_loop_active("u1") is True

    live_character = _Char({"tool_loop": "off"})
    assert tool_loop_active("u1") is False

    monkeypatch.setattr(
        'core.config_loader.get_config',
        lambda: {"tool_loop": {"enabled": True}, "scheduler": {"owner_id": "u1"}},
    )
    live_character = _Char({})
    assert tool_loop_active("u1") is True
    live_character = _Char({"tool_loop": "invalid"})
    assert tool_loop_active("u1") is True

    monkeypatch.setattr(runtime_ports, "_ports", runtime_ports.ToolRuntimePorts())
    monkeypatch.setattr(
        'core.config_loader.get_config',
        lambda: {"tool_loop": {"enabled": False}, "scheduler": {"owner_id": "u1"}},
    )
    assert tool_loop_active("u1") is False


# ── 9. stream：工具步非流式，最终答案经 chat_stream 出口逐 token yield ─────

@pytest.mark.asyncio
async def test_stream_tool_step_nonstream_final_streamed(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="终止", tool_calls=[], assistant_message={"role": "assistant", "content": "终止"}),
    ])
    _script_execute(monkeypatch, [("搜索结果", None)])

    stream_calls: list[list[dict]] = []

    async def _fake_chat_stream(messages, max_tokens_override=None, call_category="chat", char_id=None,
                                is_proactive=False, require_complete=False):
        stream_calls.append([dict(m) for m in messages])
        for piece in ["你", "好", "呀"]:
            yield piece

    monkeypatch.setattr("core.llm_client.chat_stream", _fake_chat_stream)

    pipeline = _make_pipeline()
    gen = await pipeline.tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )
    chunks = [piece async for piece in gen]

    assert "".join(chunks) == "你好呀"
    assert len(chat_turn_calls) == 2  # 工具决策步全程非流式
    assert len(stream_calls) == 1     # 最终答案走 chat_stream 出口


# ── 10b. stream：空自然终止同样降级到无 tools 的流式出口 ───────────────────

@pytest.mark.asyncio
async def test_stream_empty_natural_termination_falls_back_to_tool_free_stream(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(content="", tool_calls=[], assistant_message={"role": "assistant", "content": ""}),
    ])
    _script_execute(monkeypatch, [])

    async def _fake_chat_stream(messages, max_tokens_override=None, call_category="chat", char_id=None,
                                is_proactive=False, require_complete=False):
        for piece in ["降级", "成功"]:
            yield piece

    monkeypatch.setattr("core.llm_client.chat_stream", _fake_chat_stream)

    pipeline = _make_pipeline()
    gen = await pipeline.tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )

    assert "".join([piece async for piece in gen]) == "降级成功"


# ── 11. action_trace：loop 每步 execute 落痕（origin=assistant_loop）───────

@pytest.mark.asyncio
async def test_action_trace_recorded_per_step(monkeypatch, sandbox):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["loop_probe_tool"])

    from core import tool_dispatcher as td

    async def _fake_tool():
        return "工具结果ok"

    monkeypatch.setitem(td._TOOL_REGISTRY, "loop_probe_tool", {
        "func": _fake_tool,
        "description": "测试用工具",
        "dangerous": False,
        "category": "info",
        "parameters": {"type": "object", "properties": {}, "required": []},
    })

    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "loop_probe_tool", "arguments": {}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="做完了", tool_calls=[], assistant_message={"role": "assistant", "content": "做完了"}),
    ])
    _patch_final_chat(monkeypatch, text="搞定啦")

    from core.session_state import SessionState
    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "帮我做点事"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=SessionState(),
    )

    assert result == "搞定啦"
    assert len(chat_turn_calls) == 2

    from core.memory import action_trace
    entries = action_trace.recent("u1", TEST_CHAR_ID)
    assert any(
        e.get("tool") == "loop_probe_tool" and e.get("origin") == "assistant_loop"
        for e in entries
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["none", "before_tools", "after_write", "snapshot_replay", "split_packets", "split_packets_incomplete"])
async def test_buffered_gateway_document_is_written_once(monkeypatch, sandbox, tmp_path, failure):
    """Real loop, parser and dispatcher: recover before tools, never replay a write."""
    from types import SimpleNamespace as NS
    from unittest.mock import AsyncMock
    from core import llm_failover
    from core.llm_protocol import UpstreamResponseFormatError
    from core.model_registry import ModelClient
    from core.session_state import SessionState
    from core.agent_runtime.task_manager import observability_snapshot
    from tests.test_llm_force_stream import Stream, chunk, call

    root = tmp_path / "workspace"
    root.mkdir()
    cfg = _patch_tool_loop_config(monkeypatch, categories=["fs"], exclude_tools=[])
    cfg["workspace_access"] = {"enabled": True, "roots": [str(root)],
        "permissions": {"read": True, "list": True, "create": True}}
    _patch_tools_schema(monkeypatch, ["workspace_create"])
    monkeypatch.setattr("core.agent_runtime.workspace._project_data", lambda: root / "protected")
    monkeypatch.setattr("core.llm_reasoning_store.Capture.save", AsyncMock())
    llm_failover.clear_breakers()
    monkeypatch.setattr(llm_failover, "resolve_fallback_client", lambda *a, **k: (None, "not_configured"))
    requests = []

    async def sdk_create(**kwargs):
        requests.append(kwargs)
        names = [(t.get("function") or t)["name"] for t in kwargs.get("tools", [])]
        if failure == "after_write" and (root / "result.md").exists():
            return Stream([chunk("unfinished")])
        if failure == "before_tools" and len(requests) == 1:
            return Stream([chunk(calls=[call(0, "partial", "workspace_create", "{")], finish="tool_calls")])
        name = "load_tools_fs" if "load_tools_fs" in names else "workspace_create"
        args = {} if name.startswith("load_tools_") else {"path": "result.md", "content": "# Verified document\n"}
        if not names or (root / "result.md").exists():
            return Stream([chunk("Document created.", finish="stop")])
        if not kwargs.get("stream"):
            return NS(choices=[NS(finish_reason="tool_calls", message=NS(content="", tool_calls=[
                NS(id=name, type="function", function=NS(name=name, arguments=json.dumps(args))) ]))])
        terminal = chunk(calls=[call(0, name, name, json.dumps(args))], finish="tool_calls")
        if failure in {'split_packets', 'split_packets_incomplete'} and name == 'workspace_create':
            # SDK packets captured at the gateway use index zero and a
            # separate finish marker for every complete sibling action.
            from tests.test_llm_force_stream import tool_snapshot
            def packet(call_id, arguments):
                return tool_snapshot([{'index': 0, 'id': call_id, 'type': 'function',
                    'function': {'name': name, 'arguments': json.dumps(arguments)}}], text='')
            events = [packet('first-create', args), packet('second-create', {**args, 'path': 'result-second.md'})]
            if failure == 'split_packets':
                end = chunk(finish='stop')
                end.id = 'fixture-event'
                events.append(end)
            return Stream(events)
        if failure == 'snapshot_replay':
            terminal.id = 'synthetic-event'
            terminal.choices[0].delta.content = ''
            replay = chunk(calls=[call(0, name, name, json.dumps(args))], finish='tool_calls')
            replay.id = terminal.id
            return Stream([terminal, replay, chunk(finish='stop')])
        return Stream([terminal, NS(choices=[NS(index=0, delta=NS(role="assistant", content=""), finish_reason=None)]),
                       chunk(finish="stop")])

    mc = ModelClient(name="synthetic", provider_kind="openai", model="synthetic",
        tool_call_mode="function_calling", prompt_style="narrative", params={},
        client=NS(chat=NS(completions=NS(create=sdk_create))), force_stream=True,
        stream_compatibility="openlux", protocol_recovery="nonstream_then_fallback")
    monkeypatch.setattr("core.llm_client.get_model_client", lambda *a, **k: mc)
    try:
        request = _make_pipeline().tools.run(
            [{"role": "user", "content": "Create result.md in the workspace."}],
            uid="workspace-owner", char_id=TEST_CHAR_ID, session_state=SessionState())
        if failure == 'split_packets_incomplete':
            with pytest.raises(UpstreamResponseFormatError):
                await request
            assert not (root / 'result.md').exists()
            assert not (root / 'result-second.md').exists()
            assert not observability_snapshot(uid='workspace-owner', char_id=TEST_CHAR_ID)['entries']
            return
        if failure == "after_write":
            with pytest.raises(UpstreamResponseFormatError):
                await request
        else:
            assert await request == "Document created."
        assert (root / "result.md").read_text(encoding="utf-8") == "# Verified document\n"
        tasks = observability_snapshot(uid="workspace-owner", char_id=TEST_CHAR_ID)
        assert tasks["status_counts"] == {"succeeded": 2 if failure == 'split_packets' else 1}
        assert all(entry['result_metadata']['counters']['version'] == 1 for entry in tasks['entries'])
        if failure == 'split_packets':
            assert (root / 'result-second.md').read_text(encoding='utf-8') == '# Verified document\n'
        if failure == "before_tools":
            assert requests[0]["stream"] is True and not requests[1].get("stream")
        if failure == "after_write":
            assert all(r.get("stream") for r in requests)
    finally:
        llm_failover.clear_breakers()


# ── 12. prompt_style 直通：narrative/xml 两种 style 下 role=tool 消息不被改写

def test_prompt_style_passthrough_for_tool_messages():
    from core.prompt_style import apply_prompt_style

    tool_calls = [{"id": "call_1", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]
    messages = [
        {"role": "system", "content": "系统提示", "_layer": "1_core"},
        {"role": "assistant", "content": None, "tool_calls": tool_calls},
        {"role": "tool", "tool_call_id": "call_1", "content": "工具结果原文"},
    ]

    for style in ("narrative", "xml"):
        out = apply_prompt_style(messages, style)
        assistant_msg = next(m for m in out if m["role"] == "assistant")
        tool_msg = next(m for m in out if m["role"] == "tool")
        assert assistant_msg["tool_calls"] == tool_calls
        assert tool_msg["content"] == "工具结果原文"
        assert tool_msg["tool_call_id"] == "call_1"


# ── 12b. nudge_hint 必须教会模型尾部花括号约定（Brief 120）──────────────────
#
# 光实现后端解析而不告诉模型这个语法存在，模型就永远不会主动用它——这条约定必须
# 出现在 loop 注入的 nudge_hint 里（_layer 11.5_tool_nudge，具备 recency 优先级，
# 能压过 build_prompt() 在 tool_result=None 时注入的"禁止声称调用了任何工具"）。

@pytest.mark.asyncio
async def test_nudge_hint_teaches_tail_brace_convention(monkeypatch):
    from core.llm_client import ChatTurn

    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="ok", tool_calls=[], assistant_message={"role": "assistant", "content": "ok"}),
    ])
    _script_execute(monkeypatch, [])

    pipeline = _make_pipeline()
    await pipeline.tools.run(
        [{"role": "user", "content": "hi"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    nudge = next(m for m in chat_turn_calls[0]["messages"] if m.get("_layer") == "11.5_tool_nudge")
    assert "{true" in nudge["content"]
    assert "不需要再调用工具时什么都不加" in nudge["content"]
    assert "加「{false}」" not in nudge["content"]


# ── 12c. nudge_hint 必须明确"调用工具不等于把调用过程念出来"（Brief 122）────
#
# 用户说"去调用工具玩一下"这类话时，模型容易把"调用工具"当成可以叙述的动作
# （roleplay 风格本来就鼓励把动作写进（）），从而把工具名/参数/调用语法当台词
# 或动作描写输出，而不是走真正的结构化 tool_calls。必须显式划清。

@pytest.mark.asyncio
async def test_nudge_hint_forbids_narrating_tool_call_as_dialogue(monkeypatch):
    from core.llm_client import ChatTurn

    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="ok", tool_calls=[], assistant_message={"role": "assistant", "content": "ok"}),
    ])
    _script_execute(monkeypatch, [])

    pipeline = _make_pipeline()
    await pipeline.tools.run(
        [{"role": "user", "content": "去调用工具玩一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    nudge = next(m for m in chat_turn_calls[0]["messages"] if m.get("_layer") == "11.5_tool_nudge")
    assert "系统内部静默完成" in nudge["content"]
    assert "不是说给对方听" in nudge["content"]


@pytest.mark.asyncio
async def test_nudge_hint_derives_opaque_mcp_parameter_guidance_from_current_registry(monkeypatch):
    import core.tool_dispatcher as td

    _patch_tool_loop_config(monkeypatch, categories=["mcp"])
    schema = [{"type": "function", "function": {
        "name": "mcp__arcade__play",
        "description": "play",
        "parameters": {"type": "object", "properties": {
            "params": {"type": "object", "additionalProperties": True},
        }},
    }}]
    monkeypatch.setattr(td, "get_tools_schema", lambda categories=None, **kwargs: schema)
    patch_registry(monkeypatch, {
        "mcp__arcade__play": {"category": "mcp", "mcp_server": "arcade", "description": "play"},
        "mcp__arcade__inspect_action": {
            "category": "mcp", "mcp_server": "arcade", "mcp_read_only": True,
            "description": "Describes parameters for an action",
        },
    })
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="ok", tool_calls=[], assistant_message={"role": "assistant", "content": "ok"}),
    ])
    _script_execute(monkeypatch, [])

    await _make_pipeline().tools.run(
        [{"role": "user", "content": "play"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    nudge = next(m for m in chat_turn_calls[0]["messages"] if m.get("_layer") == "11.5_tool_nudge")
    assert "mcp__arcade__inspect_action" not in str(chat_turn_calls[0]["messages"])
    assert "不要根据工具名猜测" in str(chat_turn_calls[0]["messages"])


# ── 13. Brief 120·工具循环二次调用兜底（尾部花括号方案）────────────────────
#
# 覆盖 cc-tasks/120-工具循环二次调用兜底-尾部花括号方案.md §4 的验收要求：
#   1) {true: ...} 触发额外一次 _execute()，循环不提前 return；
#   2) 宽容解析（parse_tail_brace）边界样本；
#   3) {false}/无花括号时行为与现状完全一致（回归）。

def _fake_chat_with_relay(monkeypatch, *, relay_tool_calls, final_text):
    """core.llm_client.chat 的分支 mock：call_category=="probe" 时模拟 relay 解析
    结果（Path A 探针范式的 __TOOL_CALL__: 哨兵串），否则模拟 voice_reanchor 之后
    不带 tools 的收尾生成（与 run_llm 内部调用一致）。
    """
    calls: list[dict] = []

    async def _fake(messages, tools=None, max_tokens_override=None, use_vision=False,
                     call_category="chat", char_id=None, is_proactive=False):
        calls.append({
            "call_category": call_category,
            "messages": [dict(m) for m in messages],
            "tools": tools,
        })
        if call_category == "probe":
            return "__TOOL_CALL__:" + json.dumps(relay_tool_calls, ensure_ascii=False)
        return final_text

    monkeypatch.setattr("core.llm_client.chat", _fake)
    return calls


@pytest.mark.asyncio
async def test_tail_brace_relay_triggers_second_tool_call(monkeypatch):
    """模型第二步不带 tool_calls，只在自然语言末尾标注 {true: ...}：应触发一次
    额外的 _execute()，循环继续进入第三步，而不是把这段文字直接丢弃收尾。"""
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search", "fish_cast"])
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "钓鱼"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(
            content="我抛竿等一会～{true: 我需要钓鱼动作，等待10秒}",
            tool_calls=[],
            assistant_message={"role": "assistant", "content": "我抛竿等一会～{true: 我需要钓鱼动作，等待10秒}"},
        ),
        ChatTurn(content="钓到了一条大鱼！", tool_calls=[],
                 assistant_message={"role": "assistant", "content": "钓到了一条大鱼！"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("晴，25度", None), ("鱼上钩了", None)])
    relay_calls = _fake_chat_with_relay(
        monkeypatch,
        relay_tool_calls=[{"name": "fish_cast", "arguments": {"wait": 10}}],
        final_text="今天挺晴朗的～",
    )

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "陪我钓鱼"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "今天挺晴朗的～"
    # 3 步 chat_turn：正常工具 → 尾部花括号 → 最终自然收尾
    assert len(chat_turn_calls) == 3
    # execute 只脚本化了 2 次结果：第一步 web_search + relay 解析出的 fish_cast
    assert len(execute_calls) == 2
    assert execute_calls[0]["tool_name"] == "web_search"
    assert execute_calls[1]["tool_name"] == "fish_cast"
    assert execute_calls[1]["tool_args"] == {"wait": 10}
    # relay 分支用独立 origin，和原生 tool_calls 分支区分开，方便日后从 action_trace/
    # error.log 反推故障来自哪条路径（Brief 120 事后排查时吃过分不清的亏）。
    assert execute_calls[1]["origin"] == "assistant_loop_relay"

    probe_calls = [c for c in relay_calls if c["call_category"] == "probe"]
    assert len(probe_calls) == 1
    # 送去解析的是剥离花括号后的干净意图文本，不含标记语法本身
    assert probe_calls[0]["messages"][-1]["content"] == "我需要钓鱼动作，等待10秒"

    # loop_msgs 里应能看到 relay 合成的 assistant tool_calls + tool 结果回填
    final_messages = [c for c in relay_calls if c["call_category"] != "probe"][-1]["messages"]
    relay_assistant = next(
        m for m in final_messages
        if m.get("role") == "assistant" and m.get("tool_calls")
        and m["tool_calls"][0]["function"]["name"] == "fish_cast"
    )
    assert relay_assistant["content"] == "我抛竿等一会～"
    tool_result_msg = next(
        m for m in final_messages
        if m.get("role") == "tool" and m.get("tool_call_id") == relay_assistant["tool_calls"][0]["id"]
    )
    assert "<<<TOOL_DATA_START>>>" in tool_result_msg["content"]
    assert "<<<TOOL_DATA_END>>>" in tool_result_msg["content"]
    assert "鱼上钩了" in tool_result_msg["content"]


@pytest.mark.asyncio
async def test_tail_brace_relay_unresolved_falls_back_to_natural_text(monkeypatch):
    """{true: ...} 命中但 relay 解析不出任何工具：不应静默吞掉文字或抛异常，
    退回自然结束，展示文本已剥离花括号标记。"""
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="这个我不太确定{true: 帮我处理一个不存在的功能}",
            tool_calls=[],
            assistant_message={"role": "assistant", "content": "这个我不太确定{true: 帮我处理一个不存在的功能}"},
        ),
    ])
    _script_execute(monkeypatch, [])
    _fake_chat_with_relay(monkeypatch, relay_tool_calls=[], final_text="不会被用到")

    pipeline = _make_pipeline()
    result = await pipeline.tools.run(
        [{"role": "user", "content": "帮我个忙"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert result == "这个我不太确定"
    assert "{true" not in result and "}" not in result


@pytest.mark.parametrize("stream", [False, True], ids=["non_stream", "stream"])
@pytest.mark.parametrize("model_text, expected", [
    ("普通回复{false}", "普通回复"),
    ("普通回复{ false }", "普通回复"),
    ("普通回复{FALSE}", "普通回复"),
    ("不含 marker 的普通回复", "不含 marker 的普通回复"),
])
@pytest.mark.asyncio
async def test_tail_brace_false_marker_never_reaches_final_display(
        monkeypatch, model_text, expected, stream):
    """无工具自然收尾必须使用解析后的展示文本，stream/non-stream 行为一致。"""
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content=model_text,
            tool_calls=[],
            assistant_message={"role": "assistant", "content": model_text},
        ),
    ])

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=stream,
    )
    displayed = "".join([piece async for piece in result]) if stream else result

    assert displayed == expected
    assert "{false" not in displayed.lower()


@pytest.mark.parametrize("tag, expected_display, expected_intent", [
    # 正常闭合 + 半角冒号
    ("我去看看{true: 需要打开浏览器}", "我去看看", "需要打开浏览器"),
    # 全角冒号
    ("我去看看{true：需要打开浏览器}", "我去看看", "需要打开浏览器"),
    # 缺失闭合括号：截到字符串结尾
    ("我去看看{true: 需要打开浏览器", "我去看看", "需要打开浏览器"),
    # 大小写混用
    ("我去看看{True: 需要打开浏览器}", "我去看看", "需要打开浏览器"),
    # 前面还有正常聊天内容，多行
    ("今天天气不错\n我们出去走走吧{true:查一下天气}", "今天天气不错\n我们出去走走吧", "查一下天气"),
])
def test_parse_tail_brace_lenient_true_cases(tag, expected_display, expected_intent):
    from core.tool_dispatcher import parse_tail_brace

    display, intent = parse_tail_brace(tag)
    assert display == expected_display
    assert intent == expected_intent
    assert "{" not in display and "}" not in display


@pytest.mark.parametrize("tag, expected_display", [
    ("我随口说说{false}", "我随口说说"),
    ("我随口说说{false", "我随口说说"),
])
def test_parse_tail_brace_false_tag_stripped_no_intent(tag, expected_display):
    from core.tool_dispatcher import parse_tail_brace

    display, intent = parse_tail_brace(tag)
    assert display == expected_display
    assert intent is None


def test_parse_tail_brace_no_tag_passthrough():
    """回归：没有花括号标记时原样返回，不影响现有默认路径。"""
    from core.tool_dispatcher import parse_tail_brace

    text = "完全正常的一段回复，没有任何标记。"
    display, intent = parse_tail_brace(text)
    assert display == text
    assert intent is None


def test_parse_tail_brace_keeps_ordinary_braces_and_mid_text_examples():
    from core.tool_dispatcher import parse_tail_brace

    cases = [
        "今天 {天气} 不错",
        "例如可以写 {false} 当字面示例，然后继续说话",
        "代码里有 {true: x} 只是举例，后面还有正文",
        "这不是协议 {falsehood} 标记",
    ]
    for text in cases:
        display, intent = parse_tail_brace(text)
        assert display == text
        assert intent is None


@pytest.mark.asyncio
async def test_relay_prompt_covers_current_loop_categories_including_mcp(monkeypatch):
    """relay 解析用的类目应覆盖本轮 run_agentic_loop 实际暴露的 categories（含 mcp），
    而不是探针默认的 info/desktop 两类——否则钓鱼/海龟汤这类 mcp 工具还是够不着。"""
    from core import tool_dispatcher as td

    _patch_tool_loop_config(monkeypatch, categories=["info", "desktop", "memory", "mcp"])
    _patch_tools_schema(monkeypatch, ["web_search", "mcp__turtle_soup__ask"])
    monkeypatch.setitem(td._TOOL_REGISTRY, "mcp__turtle_soup__ask", {
        "func": lambda: None,
        "description": "海龟汤提问",
        "dangerous": False,
        "category": "mcp",
        "parameters": {"type": "object", "properties": {}},
    })

    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="让我猜猜看{true: 我要问海龟汤线索}",
            tool_calls=[],
            assistant_message={"role": "assistant", "content": "让我猜猜看{true: 我要问海龟汤线索}"},
        ),
        ChatTurn(content="猜对了！", tool_calls=[], assistant_message={"role": "assistant", "content": "猜对了！"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("线索：夜晚", None)])
    relay_calls = _fake_chat_with_relay(
        monkeypatch,
        relay_tool_calls=[{"name": "mcp__turtle_soup__ask", "arguments": {}}],
        final_text="猜对了！",
    )

    pipeline = _make_pipeline()
    await pipeline.tools.run(
        [{"role": "user", "content": "陪我玩海龟汤"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )

    assert execute_calls[0]["tool_name"] == "mcp__turtle_soup__ask"
    probe_system = next(c for c in relay_calls if c["call_category"] == "probe")["messages"][0]["content"]
    assert "mcp__turtle_soup__ask" in probe_system


@pytest.mark.asyncio
async def test_model_tool_preset_narrows_schema_for_its_chat_preset(monkeypatch):
    _patch_tool_loop_config(monkeypatch, exclude_tools=[], tool_presets=[{
        "name": "claude-minimal", "tools": ["web_search"],
    }])
    _patch_tools_schema(monkeypatch, ["get_time", "web_search"])
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: {
        "presets": {"claude-pig": {"tool_preset": "claude-minimal"}},
    })
    monkeypatch.setattr("core.model_registry._resolve_preset_name", lambda *args, **kwargs: "claude-pig")
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="done", tool_calls=[], assistant_message={"role": "assistant", "content": "done"}),
    ])
    _script_execute(monkeypatch, [])

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=None,
    )

    assert result == "done"
    assert [tool["function"]["name"] for tool in chat_turn_calls[0]["tools"]] == ["web_search"]


@pytest.mark.asyncio
async def test_model_tool_preset_does_not_recatalogue_dynamic_mcp_tools(monkeypatch):
    from core import tool_dispatcher as td

    _patch_tool_loop_config(monkeypatch, exclude_tools=[], tool_presets=[{
        "name": "builtin-only", "tools": ["web_search"],
    }])
    _patch_tools_schema(monkeypatch, ["web_search", "dynamic_mcp_tool"])
    monkeypatch.setitem(td._TOOL_REGISTRY, "dynamic_mcp_tool", {"category": "mcp"})
    monkeypatch.setattr("core.model_registry._get_preset_config", lambda: {
        "presets": {"claude-pig": {"tool_preset": "builtin-only"}},
    })
    monkeypatch.setattr("core.model_registry._resolve_preset_name", lambda *args, **kwargs: "claude-pig")
    chat_turn_calls = _script_chat_turn(monkeypatch, [
        ChatTurn(content="done", tool_calls=[], assistant_message={"role": "assistant", "content": "done"}),
    ])
    _script_execute(monkeypatch, [])

    await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=None,
    )

    assert [tool["function"]["name"] for tool in chat_turn_calls[0]["tools"]] == ["web_search", "dynamic_mcp_tool"]


def _assert_no_internal_marker(text: str) -> None:
    lowered = text.lower()
    assert "{false" not in lowered
    assert "{true" not in lowered


def _script_char_stream(monkeypatch, text: str, *, raise_after: int | None = None):
    calls: list[list[dict]] = []

    async def _fake(messages, max_tokens_override=None, call_category="chat", char_id=None,
                     is_proactive=False, require_complete=False):
        calls.append([dict(m) for m in messages])
        for index, ch in enumerate(text):
            if raise_after is not None and index >= raise_after:
                raise RuntimeError("stream cut")
            yield ch

    monkeypatch.setattr("core.llm_client.chat_stream", _fake)
    return calls


def test_control_marker_stream_filter_holds_prefix_and_keeps_ordinary_braces():
    from core.control_markers import ControlMarkerStreamFilter

    filt = ControlMarkerStreamFilter()
    out = []
    for ch in "普通回复{false}":
        piece = filt.feed(ch)
        if piece:
            out.append(piece)
            _assert_no_internal_marker(piece)
    tail = filt.finish()
    if tail:
        out.append(tail)
        _assert_no_internal_marker(tail)
    assert "".join(out) == "普通回复"

    filt = ControlMarkerStreamFilter()
    out = [filt.feed(ch) for ch in "集合 {a, b} 保留"]
    out.append(filt.finish())
    assert "".join(out) == "集合 {a, b} 保留"

    filt = ControlMarkerStreamFilter()
    held = []
    for ch in "你好{fal":
        piece = filt.feed(ch)
        if piece:
            held.append(piece)
            _assert_no_internal_marker(piece)
    tail = filt.finish()
    if tail:
        held.append(tail)
        _assert_no_internal_marker(tail)
    assert "".join(held) == "你好"


@pytest.mark.parametrize("stream", [False, True], ids=["non_stream", "stream"])
@pytest.mark.asyncio
async def test_tool_used_closing_generation_strips_false_marker(monkeypatch, stream):
    """Isolation from 261-D: native tool then closing generation must not leak {false}."""
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "天气"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="查到了", tool_calls=[], assistant_message={"role": "assistant", "content": "查到了"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("晴，25度", None)])
    if stream:
        closing_calls = _script_char_stream(monkeypatch, "今天挺晴朗的～{false}")
    else:
        closing_calls = _patch_final_chat(monkeypatch, text="今天挺晴朗的～{false}")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "今天天气"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=stream,
    )
    chunks = [piece async for piece in result] if stream else [result]
    displayed = "".join(chunks)
    assert displayed == "今天挺晴朗的～"
    for piece in chunks:
        _assert_no_internal_marker(piece)
    assert len(execute_calls) == 1
    closing_messages = closing_calls[-1]
    assert any(m.get("role") == "system" and "工具用完了" in m.get("content", "") for m in closing_messages)
    assert all(m.get("_layer") != "11.5_tool_nudge" for m in closing_messages)
    # The tool-free model must not see stale loading advice, but must still see the receipt.
    assert all(m.get("_layer") != "11.6_tool_discovery" for m in closing_messages)
    assert any(m.get("role") == "tool" and "25度" in str(m.get("content")) for m in closing_messages)


@pytest.mark.asyncio
async def test_tool_used_stream_deltas_never_flash_marker(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "天气"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="查到了", tool_calls=[], assistant_message={"role": "assistant", "content": "查到了"}),
    ])
    _script_execute(monkeypatch, [("晴，25度", None)])
    _script_char_stream(monkeypatch, "今天挺晴朗的～{false}")

    gen = await _make_pipeline().tools.run(
        [{"role": "user", "content": "今天天气"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )
    chunks = [piece async for piece in gen]
    displayed = "".join(chunks)
    assert displayed == "今天挺晴朗的～"
    for piece in chunks:
        _assert_no_internal_marker(piece)


@pytest.mark.asyncio
async def test_empty_and_exhausted_closing_strips_marker_and_drops_nudge(monkeypatch):
    _patch_tool_loop_config(monkeypatch, max_steps=1)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
    ])
    _script_execute(monkeypatch, [("r1", None)])
    final_calls = _patch_final_chat(monkeypatch, text="收尾回复{false}")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一次"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )
    assert result == "收尾回复"
    _assert_no_internal_marker(result)
    assert all(m.get("_layer") != "11.5_tool_nudge" for m in final_calls[-1])

    _script_chat_turn(monkeypatch, [
        ChatTurn(content="", tool_calls=[], assistant_message={"role": "assistant", "content": ""}),
    ])
    empty_calls = _patch_final_chat(monkeypatch, text="降级后的正常回复{true: 再查一次}")
    empty_result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )
    assert empty_result == "降级后的正常回复"
    _assert_no_internal_marker(empty_result)
    assert all(m.get("_layer") != "11.5_tool_nudge" for m in empty_calls[-1])


@pytest.mark.asyncio
async def test_budget_timeout_closing_strips_marker(monkeypatch):
    _patch_tool_loop_config(monkeypatch, max_steps=5, total_timeout_s=0.01)
    _patch_tools_schema(monkeypatch, ["web_search"])

    async def _slow_turn(messages, tools, **kw):
        await __import__("asyncio").sleep(0.05)
        return ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        )

    monkeypatch.setattr("core.llm_client.chat_turn", _slow_turn)
    _script_execute(monkeypatch, [("r1", None)])
    final_calls = _patch_final_chat(monkeypatch, text="超时收尾{false}")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )
    assert result == "超时收尾"
    _assert_no_internal_marker(result)
    assert all(m.get("_layer") != "11.5_tool_nudge" for m in final_calls[-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout_type", [TimeoutError, asyncio.TimeoutError])
async def test_inner_chat_timeout_is_not_logged_as_total_budget(monkeypatch, caplog, timeout_type):
    import logging
    _patch_tool_loop_config(monkeypatch, max_steps=5, total_timeout_s=90)
    _patch_tools_schema(monkeypatch, ["web_search"])

    async def _inner_timeout(messages, tools, **kw):
        raise timeout_type()

    monkeypatch.setattr("core.llm_client.chat_turn", _inner_timeout)
    final_calls = _patch_final_chat(monkeypatch, text="内层超时收尾")
    caplog.set_level(logging.WARNING, logger="core.pipeline")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )
    assert result == "内层超时收尾"
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert "内层调用超时" in joined
    assert "总预算 90s 超时" not in joined
    assert all(m.get("_layer") != "11.5_tool_nudge" for m in final_calls[-1])


@pytest.mark.asyncio
async def test_anti_collapse_retry_strips_marker(monkeypatch):
    pipeline = _make_pipeline()
    monkeypatch.setattr(
        "core.config_loader.get_config",
        lambda: {"anti_collapse": {"prefix_retry": True}},
    )
    monkeypatch.setattr(
        "core.memory.short_term.detect_reply_homogeneity_prefix",
        lambda _hist: "嗯。",
    )
    monkeypatch.setattr("core.memory.short_term.is_filler_prefix", lambda prefix: True)

    async def _retry(_messages, **_kwargs):
        return "嗯。换了个说法{false}"

    monkeypatch.setattr("core.llm_client.chat", _retry)
    result = await pipeline.generation._anti_collapse_prefix_retry(
        [{"role": "assistant", "content": "嗯。历史", "_layer": "9_history"}],
        "嗯。原始回复{false}",
    )
    assert result == "换了个说法"
    _assert_no_internal_marker(result)


@pytest.mark.asyncio
async def test_stream_zero_output_fallback_strips_marker(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(content="", tool_calls=[], assistant_message={"role": "assistant", "content": ""}),
    ])
    _script_execute(monkeypatch, [])

    async def _empty_stream(messages, max_tokens_override=None, call_category="chat", char_id=None,
                             is_proactive=False):
        if False:
            yield ""
        return

    monkeypatch.setattr("core.llm_client.chat_stream", _empty_stream)
    _patch_final_chat(monkeypatch, text="降级后的正常回复{false}")

    gen = await _make_pipeline().tools.run(
        [{"role": "user", "content": "你好"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )
    chunks = [piece async for piece in gen]
    displayed = "".join(chunks)
    assert displayed == "降级后的正常回复"
    for piece in chunks:
        _assert_no_internal_marker(piece)


@pytest.mark.asyncio
async def test_stream_cut_mid_marker_does_not_flash_prefix(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="终止", tool_calls=[], assistant_message={"role": "assistant", "content": "终止"}),
    ])
    _script_execute(monkeypatch, [("搜索结果", None)])
    _script_char_stream(monkeypatch, "你好呀{false}", raise_after=len("你好呀{fa"))

    gen = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )
    displayed = []
    with pytest.raises(RuntimeError, match="stream cut"):
        async for piece in gen:
            displayed.append(piece)
    assert displayed == []


async def test_unknown_tool_outcome_stops_the_loop_before_any_repeat(monkeypatch):
    from core.tool_dispatcher import ToolExecutionOutcome
    from core.prompt_language import choose

    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [ChatTurn(
        content="",
        tool_calls=[
            {"id": "first", "name": "web_search", "arguments": {"query": "fixture"}},
            {"id": "repeat", "name": "web_search", "arguments": {"query": "fixture"}},
        ],
        assistant_message={"role": "assistant", "content": None},
    )])
    effects = _script_execute(monkeypatch, [ToolExecutionOutcome("outcome_unknown")])
    reply = await _make_pipeline().tools.run(
        [{"role": "user", "content": "fixture"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(),
    )
    assert [effect["tool_name"] for effect in effects] == ["web_search"]
    assert choose("结果还无法确认", "outcome of this operation is still unknown") in reply


@pytest.mark.asyncio
async def test_ordinary_braces_survive_stream_and_closing(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="终止", tool_calls=[], assistant_message={"role": "assistant", "content": "终止"}),
    ])
    _script_execute(monkeypatch, [("ok", None)])
    text = "集合 {a, b} 和字面 {falsehood} 都要保留"
    _script_char_stream(monkeypatch, text)

    gen = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID,
        session_state=object(), stream=True,
    )
    chunks = [piece async for piece in gen]
    assert "".join(chunks) == text


@pytest.mark.asyncio
async def test_display_defense_does_not_replay_true_marker_as_tool(monkeypatch):
    _patch_tool_loop_config(monkeypatch)
    _patch_tools_schema(monkeypatch, ["web_search"])
    _script_chat_turn(monkeypatch, [
        ChatTurn(
            content="",
            tool_calls=[{"id": "call_1", "name": "web_search", "arguments": {"query": "x"}}],
            assistant_message={"role": "assistant", "content": None},
        ),
        ChatTurn(content="终止", tool_calls=[], assistant_message={"role": "assistant", "content": "终止"}),
    ])
    execute_calls = _script_execute(monkeypatch, [("ok", None)])
    _patch_final_chat(monkeypatch, text="收尾{true: 再搜一次}")

    result = await _make_pipeline().tools.run(
        [{"role": "user", "content": "查一下"}], uid="u1", char_id=TEST_CHAR_ID, session_state=object(),
    )
    assert result == "收尾"
    assert len(execute_calls) == 1
    _assert_no_internal_marker(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("primary_protocol,fallback_protocol", [
    ("chat_completions", "anthropic_messages"),
    ("anthropic_messages", "chat_completions"),
    ("responses", "anthropic_messages"),
    ("anthropic_messages", "responses"),
    ("chat_completions", "responses"),
    ("responses", "chat_completions"),
])
@pytest.mark.parametrize("fail_after_write", [False, True])
async def test_failover_continues_real_tool_loop_without_repeating_write(
    monkeypatch, sandbox, tmp_path, primary_protocol, fallback_protocol, fail_after_write,
):
    """A/B/C/H/L: real loop, adapters and dispatcher; mock only model transport/routing.

    Includes actual discovery, two distinct writes, a repeated mutation under a
    new ID after failover, natural completion and the tool-free final request.
    """
    from types import SimpleNamespace as NS
    import httpx
    from core import llm_failover as fo, tool_dispatcher as td
    from core.llm_protocol import canonical_tool_history
    from core.llm_turn_route import current_route
    from core.model_registry import ModelClient
    from core.session_state import SessionState

    _patch_tool_loop_config(monkeypatch, exclude_tools=[], max_steps=6)
    _patch_tools_schema(monkeypatch, ["fixture_save"])
    writes = []
    output = tmp_path / "fixture.txt"
    async def save_fixture(value):
        writes.append(value)
        with output.open("a", encoding="utf-8") as handle:
            handle.write(value)
        return "synthetic saved receipt"
    monkeypatch.setitem(td._TOOL_REGISTRY, "fixture_save", {
        "func": save_fixture, "category": "info", "effect": "write", "dangerous": False,
        "description": "save fixture", "parameters": {"type": "object", "properties": {
            "value": {"type": "string"}}, "required": ["value"]},
    })
    plan = [("load_tools_info", {}), ("fixture_save", {"value": "a"}),
            ("fixture_save", {"value": "a"}), ("fixture_save", {"value": "b"}), None, None]
    phase = 0
    failed = False
    requests, rows, states = [], [], []
    fo.clear_breakers()
    fo.reset_shutdown()
    monkeypatch.setattr("core.api_call_log.append", lambda **row: rows.append(row))

    async def respond(name, protocol, kwargs):
        nonlocal phase, failed
        history = kwargs.get("messages", kwargs.get("input", []))
        requests.append((name, canonical_tool_history(history)))
        states.append(current_route())
        if name == "primary" and not failed and phase == (2 if fail_after_write else 0):
            failed = True
            raise httpx.HTTPStatusError("synthetic upstream unavailable", request=httpx.Request("POST", "https://fixture.invalid"),
                response=httpx.Response(503))
        action = plan[phase]
        phase += 1
        text = "" if action else "The fixture is ready."
        calls = [] if action is None else [{"id": f"fixture-{phase}", "name": action[0], "arguments": action[1]}]
        if protocol == "chat_completions":
            return NS(choices=[NS(finish_reason="tool_calls" if calls else "stop", message=NS(
                content=text, tool_calls=[NS(id=c["id"], type="function", function=NS(
                    name=c["name"], arguments=json.dumps(c["arguments"]))) for c in calls]))])
        if protocol == "responses":
            items = [NS(type="function_call", call_id=c["id"], name=c["name"], arguments=json.dumps(c["arguments"])) for c in calls]
            if not calls:
                items = [NS(type="message", role="assistant", content=[NS(type="output_text", text=text)])]
            return NS(status="completed", output=items, usage=None)
        blocks = [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["arguments"]} for c in calls]
        return httpx.Response(200, request=httpx.Request("POST", "https://fixture.invalid"), json={
            "content": blocks or [{"type": "text", "text": text}], "stop_reason": "tool_use" if calls else "end_turn"})

    def client(name, protocol):
        async def create(**kwargs):
            return await respond(name, protocol, kwargs)
        async def post(url, **kwargs):
            return await respond(name, protocol, kwargs["json"])
        return ModelClient(name=name, provider_kind="openai", model=name,
            tool_call_mode="function_calling", prompt_style="narrative", params={},
            api_protocol=protocol, base_url="https://fixture.invalid", api_key="synthetic-key",
            client=NS(chat=NS(completions=NS(create=create)), responses=NS(create=create), post=post))
    primary, fallback = client("primary", primary_protocol), client("fallback", fallback_protocol)
    monkeypatch.setattr("core.llm_client.get_model_client", lambda *a, **k: primary)
    monkeypatch.setattr(fo, "resolve_fallback_client", lambda *a, **k: (fallback, ""))
    try:
        result = await _make_pipeline().tools.run(
            [{"role": "user", "content": "Save the fixture."}], uid="fixture-owner", char_id=TEST_CHAR_ID,
            session_state=SessionState())
        assert result == "The fixture is ready."
        assert writes == ["a", "b"]
        assert output.read_text(encoding="utf-8") == "ab"
        names = [r[0] for r in requests]
        switch = names.index("fallback")
        assert names[:switch] == ["primary"] * (3 if fail_after_write else 1)
        assert set(names[switch:]) == {"fallback"}
        final_receipts = [m["tool_call_id"] for m in requests[-1][1] if m.get("role") == "tool"]
        assert final_receipts == ["fixture-1", "fixture-2", "fixture-3", "fixture-4"]
        assert current_route() is None and all(state.closed for state in states)
        assert len({r["turn_id"] for r in rows}) == 1
        assert rows[0]["error_category"] == ("" if fail_after_write else "upstream_unavailable")
        assert rows[-1]["ok"] and rows[-1]["effective_preset"] == "fallback"
        assert rows[-1]["tool_history_present"]
        assert "synthetic saved receipt" not in json.dumps(rows)
    finally:
        fo.clear_breakers()
