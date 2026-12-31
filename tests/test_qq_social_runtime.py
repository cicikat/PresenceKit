import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from aiohttp import web
from fastapi import FastAPI

from admin import auth
from admin.routers import settings_clients
from core import config_loader, llm_client, message_queue, qq_adapter, qq_guard, qq_service
from core.autonomy import runner
from core.character_loader import Character
from core.character_session import CharacterSession

PATH = "/settings/social/qq"


async def until(predicate):
    async def wait():
        while not predicate():
            await asyncio.sleep(0.01)
    await asyncio.wait_for(wait(), 5)


def entry(delivery="live", **changes):
    return {**dict(account="11", kind="group", target="33", label="atelier",
                   summary=True, watch=["22"], delivery=delivery), **changes}


@pytest.fixture
async def bridge(sandbox, monkeypatch, tmp_path):
    b = SimpleNamespace(frames=[], legacy=[], sessions=[], calls=[], action="recent",
                        intent="reply", generating=asyncio.Event(), pause=False, resume=asyncio.Event(), result="ok")
    for module, names in [(qq_service, ["_service"]),
                          (qq_adapter, ["_message_callback", "_self_id", "_ws", "_generation", "_blacklist"]),
                          (message_queue, ["_handler"]),
                          (config_loader, ["_config", "_config_mtime", "_base_config", "_base_config_mtime"])]:
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setattr(qq_adapter, "_pending_responses", {})
    monkeypatch.setattr(qq_adapter, "_connection_state", qq_adapter._connection_state.copy())
    monkeypatch.setattr(qq_adapter, "_startup_notify_sent", True)
    monkeypatch.setattr(message_queue, "_queues", {})
    monkeypatch.setattr(message_queue, "_tasks", {})
    monkeypatch.setattr(config_loader, "_CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(auth, "resolve_token", lambda raw: auth.TokenInfo("test", frozenset({raw})))

    def local_only(operation):
        assert operation in ("qq_connect", "qq_send")
        assert config_loader.get_config()["qq"]["host"] == "127.0.0.1"

    monkeypatch.setattr("core.no_outbound.assert_outbound_allowed", local_only)

    async def socket(request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        b.sessions.append(ws)
        async for frame in ws:
            payload = json.loads(frame.data)
            if payload["action"] == "get_login_info":
                await ws.send_json(dict(status="ok", echo=payload["echo"], data=dict(user_id=11)))
            else:
                b.frames.append(payload)
                await ws.send_json(dict(status=b.result, retcode=0 if b.result == "ok" else 400,
                                        echo=payload["echo"], data=dict(message_id=900+len(b.frames))))
        return ws

    app = web.Application()
    app.router.add_get("/", socket)
    server = web.AppRunner(app)
    await server.setup()
    site = web.TCPSite(server, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    cfg = dict(character=dict(default="alpha"), scheduler=dict(owner_id="99"),
               qq=dict(enabled=True, group_enabled=True, allow_other_users=True,
                       outbound_mode="reply_only", host="127.0.0.1", port=port,
                       public_profiles=dict(alpha=dict(traits="PUBLIC"))),
               model_presets=dict(active_routing="base", default_preset="main",
                                  routing_profiles=dict(base=dict(chat="main", intent="mini", summary="mini"),
                                                        alternate=dict(chat="mini", intent="main")),
                                  presets=dict(main=dict(model="synthetic"), mini=dict(model="small"))))
    config_loader.get_config_path().write_text(json.dumps(cfg), encoding="utf-8")
    config_loader.reload_config()
    sandbox.active_prompt_assets().parent.mkdir(exist_ok=True, parents=True)
    sandbox.active_prompt_assets().write_text(json.dumps(dict(active_character="alpha")), encoding="utf-8")

    async def chat(messages, *, call_category, char_id, preset_name):
        assert char_id == "alpha" and "PRIVATE" not in str(messages)
        data = json.loads(messages[-1]["content"])
        b.calls.append((call_category, preset_name, data))
        if call_category == "qq_social_summary":
            result = [dict(title="book", gist="binding", question="", ids=[d["id"] for d in data])]
        elif call_category == "qq_social_reply":
            assert "PUBLIC" in str(messages)
            b.generating.set()
            if b.pause:
                await b.resume.wait()
            result = dict(text="hand sewn")
        elif data["step"] == "menu":
            slot = next((s["slot"] for s in data["sessions"] if s["unread"]), 0)
            result = dict(choices=[dict(slot=slot, action=b.action)] if b.action else [])
        elif data["step"] == "reflect":
            result = dict(gist="private-plan" if data["content"] == "private source" else "bookbinding",
                          form="statement", changes={"respect": 1}, mood="curious", interest="more",
                          diary=True, shared=True)
        elif data["step"] == "summary":
            result = dict(expand=[], remember=[0]) if b.intent == "remember" else dict(expand=[0])
        else:
            result = dict(actions=[dict(id=data["messages"][-1]["id"], action=b.intent)])
        return json.dumps(result)

    monkeypatch.setattr(llm_client, "chat", chat)
    api = FastAPI()
    api.include_router(settings_clients.router)
    b.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test",
                               headers={"Authorization": "Bearer admin"}, trust_env=False)

    async def handler(message):
        b.legacy.append(message)

    async def start():
        b.state = CharacterSession(Character(name="artist", personality="PRIVATE"), None, "alpha")
        b.service = qq_service.install_service(handler, character_state=b.state)
        b.task = asyncio.create_task(b.service.run())
        await until(lambda: qq_adapter._self_id == "11")

    async def stop():
        b.task.cancel()
        await asyncio.gather(b.task, return_exceptions=True)

    async def save(*entries, routes=None):
        current = (await b.http.get(PATH)).raise_for_status().json()
        payload = dict(character=current["character"], revision=current["revision"],
                       routes=routes or {}, entries=entries)
        b.previous = payload
        response = await b.http.put(PATH, json=payload)
        assert response.status_code == 200, response.text
        return response.json()

    async def send(mid, text="thread", uid=22, group=33, age=0, nickname="visitor"):
        frame = dict(post_type="message", self_id=11, message_id=mid, message=text,
                     user_id=uid, sender=dict(user_id=uid, nickname=nickname), time=int(time.time())-age)
        if group:
            frame.update(message_type="group", group_id=group, sub_type="normal")
        else:
            frame.update(message_type="private", sub_type="friend")
        await b.sessions[-1].send_json(frame)

    async def tick(action="recent", intent="reply"):
        b.action, b.intent = action, intent
        rt = b.service.social
        await runner.tick("99", "alpha")
        await asyncio.wait_for(rt.activity, 5)
        assert not rt.error, (rt.error, b.calls)
        return rt

    b.save, b.send, b.tick, b.start, b.stop = save, send, tick, start, stop
    try:
        await start()
        yield b
    finally:
        await stop()
        await b.http.aclose()
        await server.cleanup()


@pytest.mark.parametrize("delivery", ["receive_only", "simulation", "live"])
async def test_startup_admin_tick_wire_and_restart(bridge, delivery):
    b = bridge
    view = await b.save(entry(delivery), routes={"decision": "alternate"})
    assert view["states"][0]["state"] == delivery, view
    assert view["effective"]["decision"]["effective_preset"] == "main"
    assert (await b.http.put(PATH, json=b.previous)).status_code == 409
    await b.send(1, "old", age=400)
    await b.send(2, "owner in group", uid=99)
    await b.send(3, "[CQ:at,qq=11] question", group=44)
    await b.send(4, "home", uid=99, group=None)
    rt = b.service.social
    room, = rt.entries
    await until(lambda: rt.api.choices().get(room) == 2 and len(b.legacy) == 2)
    assert not b.calls and not b.frames
    await b.stop()
    await b.start()
    assert b.service.social is not rt and rt.worker.done()
    rt = await b.tick("watched")
    menu = b.calls[0][2]["sessions"][0]
    assert menu["owner"] == menu["watched"] == 1 and menu["unread"] == 2
    assert b.calls[0][1] == "main"
    assert rt.box.evidence(room) == [("1", 1)] and rt.api.choices()[room] == 1
    assert len(b.frames) == int(delivery == "live")
    if delivery == "live":
        assert b.frames[0]["action"] == "send_group_msg"
        assert b.frames[0]["params"] == dict(group_id=33, message=[dict(type="text", data=dict(text="hand sewn"))])
        assert qq_guard.snapshot("11")["states"]["confirmed"] == 1
    else:
        assert not qq_guard.snapshot("11")["states"]
    with rt.box.transaction() as db:
        actions = [r[0] for r in db.execute("SELECT action FROM social_trace")]
    assert "shown" in actions
    assert ("result_confirmed" in actions) == (delivery == "live")
    assert ("result_simulated" in actions) == (delivery == "simulation")
    await b.tick("owner", "silent")
    assert not rt.api.choices() and len(b.legacy) == 2
    await b.save()
    await b.send(5, "[CQ:at,qq=11] legacy")
    await until(lambda: len(b.legacy) == 3)


async def test_summary_history_wait_and_conversation(bridge):
    b = bridge
    await b.save(entry(participation="continue"))
    rt = b.service.social
    room, = rt.entries
    await b.send(1)
    await b.send(2, "[CQ:at,qq=11] book?")
    await until(lambda: rt.api.choices().get(room) == 2)
    await b.tick("clear_ordinary")
    await b.tick("mentions", "silent")
    assert not b.frames and rt.api.choices()[room] == 1
    await b.tick("clear")
    assert not rt.api.choices() and rt.box.evidence(room) == [("2", 1)]
    await b.tick("history", "wait")
    assert rt.waiting[room]
    await b.tick("reconsider", "wait")
    await b.tick("cancel")
    assert not rt.waiting[room] and not b.frames
    await b.send(3, "[CQ:at,qq=11] paper?")
    await until(lambda: rt.api.choices().get(room))
    await b.tick("summary")
    assert len(b.frames) == 1 and ("3", 1) in rt.box.evidence(room)
    assert ("qq_social_summary", "mini") in [c[:2] for c in b.calls]
    await b.send(4, "[CQ:reply,id=901] another?")
    await until(lambda: rt.api.choices().get(room))
    await b.tick("replies")
    assert len(b.frames) == 2
    await b.tick("history")
    assert len(b.frames) == 2


@pytest.mark.parametrize("change", ["remove", "disconnect", "character", "recall"])
async def test_revoke_while_generating(bridge, change):
    b = bridge
    await b.save(entry())
    await b.send(1)
    rt = b.service.social
    await until(rt.api.choices)
    b.pause = True
    await runner.tick("99", "alpha")
    await asyncio.wait_for(b.generating.wait(), 5)
    if change == "remove":
        await b.save()
    elif change == "disconnect":
        await b.sessions[-1].close()
    elif change == "character":
        b.state._apply_character(Character(name="other"), "beta", clear_note=False)
        await b.service.apply()
    else:
        await b.sessions[-1].send_json(dict(post_type="notice", notice_type="group_recall",
                                           self_id=11, group_id=33, message_id=1, user_id=22))
        await until(lambda: not rt.box.evidence(next(iter(rt.entries))))
        b.resume.set()
    await until(rt.activity.done)
    assert not b.frames and not qq_guard.snapshot("11")["states"]


@pytest.mark.parametrize("private", [False, True])
async def test_independent_initiative(bridge, private):
    from admin.config_control import read_config_file, write_config_file
    b = bridge
    item = entry(kind="private" if private else "group", target="22" if private else "33", initiate=True)
    view = await b.save(item)
    assert not view["states"][0]["initiate"] and qq_service.outbound_mode() == "reply_only"
    await b.send(1, group=None if private else 33)
    await until(b.service.social.api.choices)
    await b.tick("recent", "silent")
    await b.tick("start")
    assert not b.frames
    path = config_loader.get_config_path()
    cfg = read_config_file(path)
    cfg["qq"]["outbound_mode"] = "all"
    write_config_file(path, cfg)
    config_loader.reload_config()
    await b.service.apply()
    await b.tick("start")
    assert len(b.frames) == 1
    assert b.frames[0]["params"]["user_id" if private else "group_id"] == (22 if private else 33)
    assert (await b.http.put(PATH, json=dict(character="alpha", revision=view["revision"], routes={},
                                            entries=[entry(kind="private", target="99")]))).status_code == 422

async def review(b, label="atelier"):
    data = (await b.http.get("/settings/social")).raise_for_status().json()
    return next(r for r in data["rooms"] if r["title"] == label)


async def update(b, action, *, label="atelier", **fields):
    view = await review(b, label)
    if action == "settings":
        fields = dict(settings={**view["settings"], **fields})
        fields["settings"].pop("revision")
    response = await b.http.post("/settings/social", json=dict(room=view["id"], action=action, **fields))
    assert response.status_code == 200, response.text
    return await review(b, label)


async def receive_turn(b, mid, intent="silent", *, action="recent", **params):
    await b.send(mid, **params)
    await until(b.service.social.api.choices)
    return await b.tick(action, intent)


async def test_identity_memory_and_private_context(bridge):
    b = bridge
    await b.save(entry(), entry(kind="private", target="22", label="friend"))
    await update(b, "settings", memory="durable", share=True, diary=True, hours=720)
    await b.send(1, "public source", nickname="blue")
    await until(b.service.social.api.choices)
    pending = await review(b)
    assert pending["unread"] == pending["watched_unread"] == 1 and not pending["people"]
    assert (await review(b))["unread"] == 1
    rt = await b.tick("recent", "remember")
    group = next(iter(rt.inbox.subs))
    assert rt.memory.personal_state(group) == ("curious", "more")
    assert rt.memory.diary_candidates(group)[0]["mode"] == "original"
    assert rt.history.review(group)[0].gist == "bookbinding"
    view = await review(b)
    assert view["moments"][0]["permanent"] and view["moments"][0]["shared"]
    assert "public source" not in str(view) and "bookbinding" not in str(view)
    await receive_turn(b, 2, nickname="green")
    view = await review(b)
    person, = view["people"]
    assert person["names"] == ["green", "blue"]
    await update(b, "alias", actor=person["id"], alias="editor")
    await receive_turn(b, 3, "reply", group=None)
    assert b.calls[-1][2]["context"]["shared_topics"] == ["bookbinding"]
    assert b.frames[-1]["params"]["user_id"] == 22
    await receive_turn(b, 4, "remember", group=None, text="private source")
    await b.stop()
    await b.start()
    await receive_turn(b, 5, "reply", group=None)
    private = b.calls[-1][2]["context"]
    assert private["history"][0]["reply"] == "hand sewn"
    assert private["history"][-1]["text"] == "private source"
    assert private["experiences"][0]["gist"] == "private-plan"
    await receive_turn(b, 6, "reply", nickname="green")
    group_data = b.calls[-1][2]["context"]
    assert group_data["aliases"] == ["editor"] and group_data["names"] == ["blue", "green"]
    assert group_data["experiences"][0]["changes"] == {"respect": 1}
    assert "private" not in str(group_data) and "history" not in group_data
    await receive_turn(b, 7, "reply", uid=23, nickname="green")
    other = b.calls[-1][2]["context"]
    assert not other["aliases"] and not other["experiences"]
    view = await review(b)
    person = next(p for p in view["people"] if p["alias"])
    source = person["observations"][0]["seq"]
    corrected = await update(b, "correct", actor=person["id"], source=source)
    assert not corrected["moments"]
    assert not b.service.social.memory.diary_candidates(group)
    await receive_turn(b, 8, "reply", group=None)
    assert not b.calls[-1][2]["context"]["shared_topics"]
    view = await update(b, "refuse", actor=person["id"])
    assert any(p["refused"] for p in view["people"])
    assert (await b.http.get(PATH)).json()["states"][1]["state"] == "contact_unavailable"
    await update(b, "resume", actor=person["id"])
    assert (await b.http.get(PATH)).json()["states"][1]["state"] == "live"
    await update(b, "forget", actor=person["id"])
    await b.stop()
    await b.start()
    assert len((await review(b))["people"]) == 1
    assert (await review(b))["settings"]["hours"] == 720
    await receive_turn(b, 9, "reply")
    assert not b.calls[-1][2]["context"]["aliases"]


@pytest.mark.parametrize("mode", ["cache", "durable", "off"])
async def test_summary_memory_expiry_recall_and_retraction(bridge, mode):
    b = bridge
    await b.save(entry())
    await update(b, "settings", memory=mode, diary=True, hours=1)
    await receive_turn(b, 1, action="clear")
    assert not (await review(b))["moments"]
    rt = await receive_turn(b, 2, "remember", action="summary", text="original-not-opened")
    group, = rt.entries
    assert not rt.box.evidence(group)
    candidates = rt.memory.diary_candidates(group)
    if mode == "off":
        assert not candidates
        return
    assert candidates[0]["mode"] == "summary"
    assert b.calls[-1][2]["content"] == "binding"
    rt.box.clock = lambda: time.time() + 3700
    assert not rt.box.snapshot(group).unread
    await b.stop()
    await b.start()
    view = await review(b)
    assert not view["counts"]["received"]
    assert len(view["moments"]) == int(mode == "durable")
    if mode == "durable":
        await b.sessions[-1].send_json(dict(post_type="notice", notice_type="group_recall",
                                           self_id=11, group_id=33, message_id=2, user_id=22))
        await until(lambda: not b.service.social.memory.diary_candidates(group))
        assert not (await review(b))["moments"]


async def test_permissions_and_delivery_reasons(bridge):
    b = bridge
    await b.save(entry("simulation"))
    await update(b, "settings", simulation=False, summaries=False, hours=None)
    await receive_turn(b, 1, "reply")
    await receive_turn(b, 2)
    view = await review(b)
    assert view["counts"]["silent"] == view["counts"]["reply_unavailable"] == 1
    assert not view["summary"] and not view["simulation"] and not b.frames
    await update(b, "settings", receiving=False)
    await b.stop()
    await b.start()
    assert (await review(b))["state"] == "disabled"
    await update(b, "settings", receiving=True, simulation=True, summaries=True)
    await receive_turn(b, 3, "reply")
    assert (await review(b))["counts"]["result_simulated"] == 1
    await receive_turn(b, 4, "remember")
    view = await review(b)
    await update(b, "retract", source=view["moments"][0]["source"])
    assert not (await review(b))["moments"]
