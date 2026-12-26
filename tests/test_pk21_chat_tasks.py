"""Negotiated chat dispatch, actual tool and local worker with an offline client."""
import asyncio
import time
from uuid import uuid4

import httpx
import pytest

from core.agent_runtime import sandbox_tasks, task_manager
from core.agent_runtime.models import TaskPrincipal
from core.agent_runtime.sandbox_provider import LocalTempSandboxProvider
from tests.test_chat_delivery_receipts import UID, CHAR, fixture_app
from tests.test_sandbox_tasks_flow import _turn, _call
from tests.test_tool_discovery import call, turn
from tests.test_tool_loop import _make_pipeline, _patch_tools_schema, _script_chat_turn

PATH = "/v1/chat/tasks"
PRINCIPAL = TaskPrincipal.reality(UID, CHAR)


async def _headers(client, char=CHAR):
    headers={"Authorization": "Bearer desktop-fixture", "X-Presence-Tasks":"1"}
    grant = await client.post("/v1/sessions",headers=headers,json={"char_id":char})
    assert grant.status_code==201, grant.text
    return {**headers, "X-Presence-Session": grant.json()["session_id"]}


def _app(monkeypatch):
    from admin.routers import chat
    from tests.test_sandbox_tasks_flow import _enable
    app, cfg, model=fixture_app(monkeypatch)
    app.router.routes.extend(r for r in chat.router.routes if r.path.startswith(PATH))
    cfg.update(_enable(monkeypatch))
    cfg.update(tool_loop={"max_steps":3,"total_timeout_s":180}, tool_exposure={"path_c":{"categories":["info"]}})
    monkeypatch.setattr("core.config_loader.get_config",lambda:cfg)
    monkeypatch.setattr("core.model_registry._get_preset_config",lambda:{"presets":{}})
    monkeypatch.setattr("core.model_registry._resolve_preset_name",lambda *a,**kw:"legacy")
    monkeypatch.setattr("core.character_loader.load",lambda _:type("Char",(),{"presence_ext":{}})())
    monkeypatch.setattr("core.character_name_provider.get_char_name",lambda *a,**kw:"小星")
    return app,model


@pytest.mark.asyncio
@pytest.mark.parametrize("compact", [False, True])
async def test_dispatch_then_chat_offline_replay(sandbox,monkeypatch,compact):
    app,model=_app(monkeypatch)
    monkeypatch.setattr("core.tool_dispatcher.tool_loop_active", lambda uid: True)
    reply_prompts = []
    async def compose(messages, **kw):
        reply_prompts.append((messages, kw))
        if compact:
            raise TimeoutError()
        return "文件里已经写好 42 了。"
    monkeypatch.setattr("core.llm_client.chat", compose)
    _patch_tools_schema(monkeypatch,["start_sandbox_task"])
    if compact:
        from core.config_loader import get_config
        get_config()["tool_loop"].update(stable_owner_prompt_prefix=False,
            prompt_orchestration={"enabled": True, "pk21_enabled": True, "character_ids": [CHAR]})
        monkeypatch.setattr(model, "build_prompt", lambda uid, message, context, **kw:
            ([{"role": "user", "_layer": "12_user_message", "content": message}], {}))
    opening = [turn(call("load_tools_category", {"category": "cloud_tasks"}))] if compact else []
    expected_calls = 2 if compact else 1
    calls=_script_chat_turn(monkeypatch,opening + [turn(call("start_sandbox_task",{"goal":"write one file","request_id":"fixture-new-task"})),turn(content="好。")])
    if compact:
        script = iter([*opening, turn(call("start_sandbox_task",
            {"goal": "write one file", "request_id": "fixture-new-task"})), turn(content="\u597d\u3002")])
        async def scripted(messages, tools, **kwargs):
            calls.append({"messages": messages, "tools": tools})
            return next(script)
        monkeypatch.setattr("core.llm_client.chat_turn", scripted)
    model.tools=_make_pipeline().tools
    release=asyncio.Event()
    executions=[]

    async def worker(messages,tools,**kwargs):
        await release.wait()
        if not executions:
            executions.append("result.txt")
            return _turn(_call("c1","sandbox_write_file",path="result.txt",content="42"))
        return _turn(_call("c2","sandbox_submit_result",summary="已写入 42。",artifacts=["result.txt"]))

    # The mutable chat-turn sink is inherited by asyncio.create_task unless isolated.
    from core.tools import chat_artifacts
    sinks=[]
    original=chat_artifacts.begin_turn_collection
    def collect():
        original()
        sinks.append(chat_artifacts._turn_artifacts.get())
    monkeypatch.setattr(chat_artifacts,"begin_turn_collection",collect)
    sandbox_tasks.set_provider_override(LocalTempSandboxProvider())
    sandbox_tasks.set_chat_turn_override(worker)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            headers=await _headers(client)
            rid=f"dc-{int(time.time()*1000)}-{uuid4().hex}"
            req={**headers,"X-Presence-Chat-Request":rid}
            initiating={"message":"生成文件"}
            accepted=await client.post("/desktop/chat",headers=req,json=initiating)
            assert accepted.status_code==200, accepted.text
            assert "告诉你" in accepted.json()["reply"], accepted.text
            assert len(calls)==expected_calls
            again=await client.post("/desktop/chat",headers=req,json=initiating)
            assert again.status_code==200 and len(calls)==expected_calls
            running=(await client.get(PATH,headers=headers)).json()["tasks"]
            assert len(running)==1 and running[0]["status"]=="running" and "reply" not in running[0]
            assert running[0]["request_id"]==rid and running[0]["turn_id"]==accepted.json()["turn_id"]
            second=await client.post("/desktop/chat",headers={**headers,"X-Presence-Chat-Request":
                f"dc-{int(time.time()*1000)}-{uuid4().hex}"},json={"message":"聊别的"})
            assert second.json()["reply"]=="好。" and not executions
        release.set()
        await asyncio.wait_for(asyncio.gather(*(v["task"] for v in sandbox_tasks._running.values())),10)
        from core.agent_runtime import chat_task_replies
        for _ in range(100):
            if not chat_task_replies.pending(UID, CHAR, running[0]['task_id']):
                break
            await asyncio.sleep(0.01)
        assert len(reply_prompts) == 1
        prompt, options = reply_prompts[0]
        assert options['char_id'] == CHAR
        assert [m['content'] for m in prompt if m['role'] == 'user'][:2] == ['生成文件', '聊别的']
        assert '已写入 42。' in prompt[-1]['content']
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test") as client:
            headers=await _headers(client)
            assert (await client.get(PATH)).status_code==401
            wrong=await _headers(client,"fixture_peer")
            assert (await client.get(PATH,headers=wrong)).json()=={"tasks":[]}
            cards=(await client.get(PATH,headers=headers)).json()["tasks"]
            assert len(cards)==1 and cards[0]["status"]=="succeeded",cards
            card=cards[0]
            reply=card["reply"]
            assert reply["delivered_at"] is None
            assert reply["content"] == ("已写入 42。" if compact else "文件里已经写好 42 了。")
            assert len(reply["artifacts"])==1 and reply["artifacts"][0]["filename"]=="result.txt"
            assert (await client.get(PATH,headers=headers)).json()["tasks"]==cards
            ack={"task_id":card["task_id"],"msg_id":reply["msg_id"]}
            assert (await client.post(PATH+"/ack",headers=wrong,json=ack)).status_code==409
            for _ in range(2):
                assert (await client.post(PATH+"/ack",headers=headers,json=ack)).status_code==200
                saved=(await client.get(PATH,headers=headers)).json()["tasks"][0]
                assert saved["revision"]==card["revision"]+1
                assert saved["reply"]["delivered_at"] and saved["reply"]["msg_id"]==reply["msg_id"]
            assert executions==["result.txt"]
            assert not sinks[0] and sum(bool(items) for items in sinks)==1
            from core.autonomy.store import drain_pending_signals
            assert not any(s.source=="sandbox_task_completed" for s in drain_pending_signals(UID,CHAR))
    finally:
        release.set()
        sandbox_tasks.set_provider_override(None)
        sandbox_tasks.set_chat_turn_override(None)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed","cancelled","unknown","running_expired","queued_expired","succeeded"])
async def test_terminal_authority_and_reconciliation_only(sandbox,monkeypatch,status):
    from core.agent_runtime import chat_tasks
    from core.tool_activity import associate_owner_turn, execute_visible
    from core.session_scope import SessionGrant
    from types import SimpleNamespace
    _app(monkeypatch)
    grant=SessionGrant("session","desktop",UID,CHAR,"reality",1,2)
    launches=[]

    async def dispatch(*args, **kwargs):
        receipt,created=task_manager.create_task(PRINCIPAL,capability="device_file_agent",source="path_c",
            idempotency_key=uuid4().hex,ttl_seconds=600)
        if created:
            launches.append(receipt["task_id"])
        return SimpleNamespace(status="tool_executed",confirmation_request=None,result="{}")

    @chat_tasks.negotiated
    @associate_owner_turn
    async def send(*,request_id):
        await execute_visible(dispatch,"device_file_task_start",{},UID,UID,False,None,
                              origin="assistant_loop",char_id=CHAR)
        return {"turn_id":"job-turn"}

    await send(request_id="same-request",x_presence_tasks="1")
    job=launches[0]
    if status != "queued_expired":
        lease=task_manager.claim_next(PRINCIPAL,task_id=job,capabilities={"device_file_agent"})
    if status.endswith("_expired"):
        task_manager.recover_scope(PRINCIPAL,now=time.time()+610)
        status="unknown" if status=="running_expired" else "failed"
    elif status=="succeeded":
        import json
        from core.tools.chat_artifacts import write_artifact
        public,private,peer = [
            json.loads(write_artifact(name, "synthetic", user_id=UID, char_id=char, private_draft=draft))["id"]
            for name,char,draft in [("public.txt",CHAR,False),("private.txt",CHAR,True),("peer.txt","other",False)]
        ]
        task_manager.complete_task(PRINCIPAL,lease, result_metadata={
            "artifact_ids":[public,private,peer,public,"agent-task:not-an-attachment"]})
    elif status=="failed":
        task_manager.fail_task(PRINCIPAL,lease,error_code="invalid_action")
    elif status=="unknown":
        task_manager.unknown_task(PRINCIPAL,lease,error_code="outcome_unknown",recovery_reason="worker_lost")
    else:
        task_manager.request_cancel(PRINCIPAL,job)
        task_manager.acknowledge_cancel(PRINCIPAL,lease)
    await send(request_id="same-request",x_presence_tasks="1")
    cards=chat_tasks.list_cards(grant)
    assert len(launches)==len(cards)==1 and cards[0]["status"]==status
    assert ("reply" in cards[0]) == (status!="unknown")
    if status=="succeeded":
        assert [a["id"] for a in cards[0]["reply"]["artifacts"]]==[public]
        assert private not in str(cards) and peer not in str(cards)
    assert not chat_tasks.acknowledge(grant,{"task_id":job,"msg_id":"wrong"})
    assert chat_tasks.list_cards(grant)==cards
    if status=="unknown":
        from core.agent_runtime import task_store
        with task_store.scope_lock(UID, CHAR):
            state=task_store.load_unlocked(UID, CHAR)
            state["tasks"]=[]
            task_store.save_unlocked(UID, CHAR, state)
        with pytest.raises(task_manager.TaskManagerError, match="idempotency_conflict"):
            await send(request_id="same-request",x_presence_tasks="1")
        assert launches==[job] and chat_tasks.list_cards(grant)==cards


@pytest.mark.asyncio
async def test_main_workspace_receipt_is_idempotent(sandbox,monkeypatch,tmp_path):
    from core import tool_dispatcher
    from core.agent_runtime import chat_tasks
    from core.session_scope import SessionGrant
    from core.tool_activity import associate_owner_turn
    from tests.test_agent_runtime_agent_tasks import _config, _Session, _wait_terminal, UID as uid, CHAR as char
    import json
    root=tmp_path/"work"
    root.mkdir()
    cfg=_config(monkeypatch,root)
    cfg["scheduler"]={"owner_id":uid}
    plans=[]

    async def model(*args,**kwargs):
        plans.append(1)
        return json.dumps({"summary":"created","actions":[{"op":"create","path":"note.txt","content":"42"}]})

    monkeypatch.setattr("core.llm_client.chat",model)

    @chat_tasks.negotiated
    @associate_owner_turn
    async def submit(*,request_id):
        outcome=await tool_dispatcher.execute_structured("start_agent_task",{
            "goal":"Create the note.","workspace_id":"project","request_id":"fixture-1234"},
            uid,uid,False,_Session(),origin="assistant_loop",char_id=char)
        assert outcome.status=="tool_executed", outcome.result
        return {"turn_id":"fixture-turn","task_id":json.loads(outcome.result[outcome.result.index("{"):])["task_id"]}

    accepted=await submit(request_id="fixture-1234",x_presence_tasks="1")
    result=await _wait_terminal(accepted["task_id"])
    assert result["status"]=="succeeded" and (root/"note.txt").read_text()=="42"
    second=await submit(request_id="fixture-1234",x_presence_tasks="1")
    assert second["task_id"]==accepted["task_id"] and len(plans)==1
    cards=chat_tasks.list_cards(SessionGrant("session","desktop",uid,char,"reality",1,2))
    assert len(cards)==1 and cards[0]["status"]=="succeeded" and cards[0]["reply"]["msg_id"]
    assert "note.txt" not in str(cards)
