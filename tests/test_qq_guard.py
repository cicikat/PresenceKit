import asyncio
import json
from types import SimpleNamespace

import pytest

from core import qq_adapter as bridge, qq_service as service


@pytest.fixture
def wire(sandbox, monkeypatch):
    frames = []
    config = {"qq": {"enabled": True, "outbound_mode": "all"}}
    monkeypatch.setattr(service, "get_config", lambda: config)
    monkeypatch.setattr(service, "_service", None)
    monkeypatch.setattr(bridge, "_self_id", "11")
    monkeypatch.setattr(bridge, "_pending_responses", {})

    async def write(payload):
        frames.append(json.loads(payload))
        if frames[-1]["action"].startswith("send_"):
            await bridge._handle_raw_message(json.dumps(dict(echo=frames[-1]["echo"], status="ok",
                                                             retcode=0, data={"message_id": len(frames)})))

    monkeypatch.setattr(bridge, "_ws", SimpleNamespace(closed=False, send_str=write))
    return frames


async def test_same_millisecond_out_of_order(wire, monkeypatch):
    monkeypatch.setattr(bridge, "time", SimpleNamespace(time=lambda: 123))
    tasks = [asyncio.create_task(bridge.ws_call("get_status", {"n": n}, timeout=1)) for n in range(8)]
    await asyncio.sleep(0)
    for frame in reversed(wire):
        reply = json.dumps({"status": "ok", "echo": frame["echo"], "data": frame["params"]})
        await bridge._handle_raw_message(reply)
        await bridge._handle_raw_message(reply)
    results = await asyncio.gather(*tasks)
    assert len({f["echo"] for f in wire}) == 8
    assert [r["data"]["n"] for r in results] == list(range(8))


async def test_burst_keeps_private_capacity(wire):
    service.get_config()["qq"]["limits"] = {"group": 1}
    await asyncio.gather(*(bridge.send_message(str(20 + n % 2), f"group-{n}", True) for n in range(100)))
    await bridge.send_message("77", "private")
    assert [f["params"].get("group_id") for f in wire].count(20) == 1
    assert [f["params"].get("group_id") for f in wire].count(21) == 1
    assert len(wire) == 3 and wire[-1]["params"]["user_id"] == 77


async def test_risk_stops_every_entry(wire, monkeypatch, tmp_path):
    async def risk(payload):
        wire.append(json.loads(payload))
        await bridge._handle_raw_message(json.dumps(dict(echo=wire[-1]["echo"], status="failed",
                                                         retcode=9999, wording="账号风险验证")))
    bridge._ws.send_str = risk
    await bridge.send_message("22", "first", True)
    await bridge.send_record("34", "base64://AA==")
    await bridge.ws_call("send_private_forward_msg", {"user_id": 36, "messages": ["x"]}, timeout=.1)
    image = tmp_path / "pic"
    image.write_bytes(b"image")
    await bridge.send_image("35", str(image))
    monkeypatch.setattr(bridge, "get_config", lambda: {"notify": {"enabled": True, "target_qq": "44", "message": "hello"}})
    await bridge.send_startup_notify()
    await bridge.send_message("47", "later")
    assert len(wire) == 1


async def test_disconnect_unknown_late_ack_and_replay(wire):
    from core import qq_guard

    async def drop(payload):
        wire.append(json.loads(payload))
        bridge._ws.closed = True
        await bridge.disconnect()

    old = bridge._ws
    old.send_str = drop
    with service.reply_scope("33", True, source="inbound-1"):
        assert not await bridge.send_message("33", "only", True)
    await bridge._handle_raw_message(json.dumps(dict(echo=wire[0]["echo"], status="ok",
                                                     retcode=0, data={"message_id": 123})), socket=old)
    assert qq_guard.snapshot("11")["states"] == {"unknown": 1}
    bridge._ws = old
    bridge._self_id = "11"
    old.closed = False
    with service.reply_scope("33", True, source="inbound-1"):
        assert not await bridge.send_message("33", "only", True)
    assert len(wire) == 1


async def test_reply_parts_group_only_stop_and_confirmation(wire):
    from core import qq_guard
    from core.output import text_output

    async def ack(payload):
        wire.append(json.loads(payload))
        await bridge._handle_raw_message(json.dumps(dict(echo=wire[-1]["echo"], status="ok",
                                                         retcode=0, data={"message_id": 22})))
    bridge._ws.send_str = ack
    with service.reply_scope("33", True, source="msg", peer="42"):
        assert await text_output.send("33", ["a", "b"], True)
    assert [frame["params"]["message"] for frame in wire] == [[{"type": "text", "data": {"text": t}}] for t in ("a", "b")]
    await bridge._handle_raw_message(json.dumps(dict(post_type="notice", notice_type="group_ban",
                                                     self_id=11, user_id=11, group_id=44)))
    assert not await bridge.send_message("44", "blocked", True)
    assert await bridge.send_message("55", "other", True)
    await bridge._handle_raw_message(json.dumps(dict(post_type="notice", notice_type="group_ban",
                                                     sub_type="lift_ban", self_id=11, user_id=11, group_id=44)))
    assert await bridge.send_message("44", "fresh", True)
    assert qq_guard.snapshot("11")["states"] == {"confirmed": 4}


async def test_rate_deadline_and_repeated_human_followups(wire, monkeypatch):
    from core import qq_guard
    now = [100.]
    monkeypatch.setattr(qq_guard, "time", SimpleNamespace(time=lambda: now[0]))
    async def ack(payload):
        wire.append(json.loads(payload))
        result = (dict(status="failed", retcode=429, retry_after=90) if len(wire)==1
                  else dict(status="ok", retcode=0, data={"message_id": len(wire)}))
        await bridge._handle_raw_message(json.dumps(dict(echo=wire[-1]["echo"], **result)))

    bridge._ws.send_str = ack
    assert not await bridge.send_message("23", "first")
    qq_guard.control("11", resume=True)
    now[0] += 89
    assert not await bridge.send_message("24", "second")
    now[0] += 2
    for i in range(5):
        with service.reply_scope("33", True, source=f"m{i}", peer="22"):
            await bridge.send_message("33", f"changing{i}", True)
        now[0] += 12
    assert len(wire) == 6


async def test_admin_pause_recovery_invalidates_old_turn(wire):
    from admin.routers import settings_clients
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(settings_clients.router)
    path = "/settings/clients/qq-guard"
    route = next(r for r in app.routes if getattr(r, "path", "") == path)
    app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: None
    with TestClient(app) as client, service.reply_scope("22", True, source="one", peer="45"):
        data = dict(account="11", action="pause")
        assert client.post(path, json=data).json()["stops"][0]["reason"] == "manual"
        assert not await bridge.send_message("22", "blocked", True)
        data["action"] = "resume"
        assert client.post(path, json=data).status_code == 400
        data["verified"] = True
        assert client.post(path, json={**data, "account": "12"}).status_code == 409
        assert client.post(path, json=data).json()["denied"] == 1
        assert not await bridge.send_message("22", "stale", True)
        assert not wire


def test_restart_retains_account_pause_and_budgets(sandbox):
    import subprocess
    import sys
    from core import qq_guard
    assert qq_guard.reserve("1", "g", "11", "g:22", "sample", "msg")
    qq_guard.finish("1", "rejected", {"message": "risk"})
    script = """
import sys
from pathlib import Path
import core.sandbox as sandbox
from core import qq_guard
sandbox._instance = sandbox.DataPaths(mode="test", test_session_id="restart")
sandbox._instance._base = Path(sys.argv[1])
assert not qq_guard.reserve("2", "g2", "11", "p:66", "private")
qq_guard.control("11", resume=True)
assert not qq_guard.reserve("3", "g2", "11", "g:22", "different", "msg")
assert qq_guard.reserve("4", "g2", "11", "p:66", "private")
"""
    subprocess.run([sys.executable, "-c", script, str(sandbox._base)], timeout=30, check=True)


@pytest.mark.parametrize("change", ["ok", "generation", "remaining", "expiry", "message", "group"])
async def test_official_reply_rechecked_at_send(sandbox, change):
    from dataclasses import replace
    from core.social_qq import OfficialReply, AT
    from core.social_delivery import PublicView, SilentDelivery
    from core.social_disclosure import Disclosure, Rule, USES
    from core.social_topics import Topics
    from core.social_participation import Participation, Situation
    from test_social_qq import setup, ROOM

    room = replace(ROOM, platform="qq_official")
    env, runtime = setup(room)
    api = runtime.channels
    api.configure(room, replace(api.live(room), version=2, reply_kinds=frozenset({"group_text"}), receipt=True))
    frame = {"t": AT, "d": {"group_openid": room.place, "id": "x", "content": "hi",
                             "author": {"member_openid": "42"}, "timestamp": "1970-01-01T00:01:00Z"}}
    assert runtime.enqueue(env.session, frame)
    seq = await runtime.drain_one()
    policy = Disclosure(api, lambda: env.active)
    assert policy.authorize(room, seq, Rule(USES, ("42",), 300))
    assert api.contact(room, seq)
    role = Participation(Topics(policy))
    ticket = OfficialReply(env.session, room, "x", 150, 1)
    delivery = SilentDelivery(role, lambda: "reply_only", official_reply=lambda *_: ticket)
    delivery.configure(room, PublicView("test"), "mentions")
    handle = role.choose(room, seq, Situation("", "", "", ""), lambda _: "reply")
    draft = delivery.generate(handle, lambda _: {"text": "reply"})
    assert draft
    ticket = replace(ticket, **{"ok": {}, "generation": dict(connection=replace(env.session, generation=2)),
                                 "remaining": dict(remaining=0), "expiry": dict(expires=100),
                                 "message": dict(message_id="y"), "group": dict(room=replace(room, place="99"))}[change])
    assert delivery.simulate(draft) == ("confirmed" if change == "ok" else None)
    assert len(delivery.frames) == int(change == "ok")


async def test_source_and_part_identity_across_targets(wire, monkeypatch):
    from core.output import text_output
    from core import qq_guard
    monkeypatch.setattr(text_output, "_SEGMENT_DELAY", 0)
    for target, group in (("33", True), ("44", True), ("55", False)):
        for mid in ("first", "second"):
            with service.reply_scope(target, group, source=mid, created=service.time.time()-900):
                assert await text_output.send(target, ["好", "好"], group)
            with service.reply_scope(target, group, source=mid):
                assert not await text_output.send(target, ["重投"], group)
    assert len(wire) == 12
    assert all(f["params"]["message"] == [{"type": "text", "data": {"text": "好"}}] for f in wire)
    assert qq_guard.snapshot("11")["denied"] == 6


async def test_partial_timeout_late_ack_never_replays(wire, monkeypatch):
    from core import qq_guard
    from core.output import text_output
    send = bridge._ws.send_str
    async def emit(payload):
        if not wire:
            await send(payload)
        else:
            wire.append(json.loads(payload))
            raise asyncio.TimeoutError
    bridge._ws.send_str = emit
    monkeypatch.setattr(text_output, "_SEGMENT_DELAY", 0)
    with service.reply_scope("22", True, source="one"):
        assert not await text_output.send("22", ["好", "好", "尾段"], True)
    await bridge._handle_raw_message(json.dumps(dict(echo=wire[-1]["echo"], status="ok",
                                                     retcode=0, data={"message_id": 12})))
    with service.reply_scope("22", True, source="one"):
        assert not await text_output.send("22", ["再投"], True)
    assert len(wire) == 2
    assert qq_guard.snapshot("11")["states"] == {"confirmed": 1, "unknown": 1}


@pytest.mark.parametrize("reply,reason,scope", [
    (dict(retcode=400, wording="账号参数格式错误"), "format", None),
    (dict(retcode=999, wording="未知错误"), "unclassified", None),
    (dict(retcode=999, wording="已被禁言"), "group", "g:33"),
    (dict(retcode=999, wording="对方拒收"), "refused", "p:33"),
    (dict(retcode=429), "rate_pending", ""),
    (dict(retcode=429, scope="group"), "rate_pending", "g:33"),
    (dict(retcode=999, wording="账号验证"), "risk", ""),
])
async def test_refusal_scope_and_recovery(wire, reply, reason, scope):
    from core import qq_guard
    send = bridge._ws.send_str
    async def reject(payload):
        wire.append(json.loads(payload))
        await bridge._handle_raw_message(json.dumps(dict(echo=wire[-1]["echo"], status="failed", **reply)))
    bridge._ws.send_str = reject
    group = scope != "p:33"
    with service.reply_scope("33", group, source="first"):
        assert not await bridge.send_message("33", "original", group)
    snap = qq_guard.snapshot("11")
    assert snap["outcomes"][0]["reason"] == reason
    assert snap["stops"] == ([] if scope is None else [dict(target=scope, reason=reason, until=0)])
    bridge._ws.send_str = send
    assert bool(await bridge.send_message("33", "next", group)) == (scope is None)
    assert bool(await bridge.send_message("77", "private")) == (scope != "")
    if scope is not None:
        qq_guard.control("11", scope, resume=True)
    with service.reply_scope("33", group, source="first"):
        assert not await bridge.send_message("33", "retry", group)
    assert await bridge.send_message("33", "fresh", group)


async def test_exact_platform_delay_survives_manual_pause(wire, monkeypatch):
    from core import qq_guard
    now = [10.]
    monkeypatch.setattr(qq_guard, "time", SimpleNamespace(time=lambda: now[0]))
    assert qq_guard.reserve("one", "g", "11", "g:33", "first")
    qq_guard.control("11")
    qq_guard.finish("one", "rejected", {"retcode": 429, "retry_after": 2})
    qq_guard.control("11", resume=True)
    assert qq_guard.snapshot("11")["stops"] == [dict(target="", reason="rate", until=12)]
    assert not await bridge.send_message("33", "early", True)
    now[0] = 12
    assert await bridge.send_message("33", "next", True)


async def test_panel_updates_all_scopes_and_public_profile(wire, monkeypatch):
    from admin.routers import settings_clients as settings
    from core import character_context, config_loader, qq_guard
    from core.social_delivery import PublicView
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    cfg = service.get_config()
    cfg["scheduler"] = {"owner_id": "77"}
    monkeypatch.setattr(settings, "get_config", lambda: cfg)
    monkeypatch.setattr(config_loader, "get_config", lambda: cfg)
    monkeypatch.setattr(character_context, "configured_character_id", lambda: "alpha")
    monkeypatch.setattr(settings, "read_config_file", lambda _: cfg)
    monkeypatch.setattr(settings, "write_config_file", lambda *_: None)
    monkeypatch.setattr(settings, "reload_config", lambda: None)
    app = FastAPI()
    app.include_router(settings.router)
    path = "/settings/clients"
    for route in app.routes:
        if getattr(route, "path", "") == path:
            app.dependency_overrides[route.dependant.dependencies[0].call] = lambda: None
    with TestClient(app) as client:
        limits = dict(owner=2, guest=1, group=1, groups=2)
        profile = dict(character="alpha", traits="calm", interests="art", style="direct", stance="independent")
        assert client.put(path, json={"qq_limits": {"group": 0}}).status_code == 422
        assert client.put(path, json={"qq_profile": {"character": "beta"}}).status_code == 409
        assert client.put(path, json={"qq_limits": limits, "qq_profile": profile}).status_code == 200
        data = client.get(path).json()
        assert data["qq_limits"] == limits and data["qq_profile"] == profile
        card = SimpleNamespace(name="role", personality="private")
        assert PublicView.for_character(card, "alpha").stance == "independent"
        assert PublicView.for_character(card, "beta") == PublicView("role")
        for target, group, expected in [("33", True, True), ("33", True, False), ("34", True, True),
                                       ("35", True, False), ("55", False, True), ("55", False, False),
                                       ("77", False, True), ("77", False, True), ("77", False, False)]:
            assert bool(await bridge.send_message(target, "好", group)) == expected
        assert {o["reason"] for o in client.get(path).json()["qq_guard"]["outcomes"]} == {
            "quota_group", "quota_groups", "quota_owner", "quota_guest"}
        assert client.put(path, json={"qq_limits": {}}).json()["qq_limits"] == {}
        assert await bridge.send_message("33", "好", True)
        assert qq_guard.snapshot("11")["states"] == {"confirmed": 6}

def test_existing_ledger_preserves_stops_and_replay_protection(sandbox):
    import sqlite3
    from core import qq_guard
    path = sandbox.qq_outbound_store()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    with db:
        db.execute("""CREATE TABLE attempts(request TEXT PRIMARY KEY, generation TEXT, account TEXT,
            target TEXT, source TEXT, payload TEXT, peer TEXT, at REAL, state TEXT, cost INTEGER)""")
        db.execute("INSERT INTO attempts VALUES('r','g','11','g:33','event','hash','22',?,'unknown',1)",
                   (qq_guard.time.time(),))
        db.execute("CREATE TABLE stops(account TEXT,target TEXT,reason TEXT,until REAL,PRIMARY KEY(account,target))")
        db.execute("INSERT INTO stops VALUES('11','','risk',0)")
    db.close()
    assert qq_guard.snapshot("11")["stops"] == [dict(target="", reason="risk", until=0)]
    qq_guard.control("11", resume=True)
    assert not qq_guard.reserve("a", "g", "11", "g:33", "new", source="event", part="text:0")
    assert qq_guard.reserve("b", "g", "11", "g:33", "new", source="fresh", part="text:0")
