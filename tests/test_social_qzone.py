import pytest

from core import qq_guard, qzone_events as events, qzone_service as service
from core.autonomy import store
from test_qzone_events import UID, TEST_CHAR_ID, source
from test_qzone_pacing import paced


async def test_same_account_risk_fence(paced):
    _, _, calls = paced
    qq_guard.control("10001", reason="risk")
    result = await service.call("send_comment", {}, uid="test_owner", char_id=TEST_CHAR_ID)
    assert not result["ok"] and not calls
    assert (await service.call("get_emotion_list", {}, uid="test_owner", char_id=TEST_CHAR_ID))["ok"]
    qq_guard.control("10001", resume=True)
    qq_guard.control("10001")
    qq_guard.control("10001", "g:77", reason="group")
    qq_guard.control("10002", reason="risk")
    assert (await service.call("send_comment", {}, uid="test_owner", char_id=TEST_CHAR_ID))["ok"]


async def test_selective_baseline_nested_and_no_premature_body(source):
    from core.social_qzone import Feed
    cfg, clock, posts, comments, calls = source
    cfg["scheduler"]["owner_id"] = uid = "67890"
    view = Feed(uid, TEST_CHAR_ID, lambda: TEST_CHAR_ID)
    with events.selective(view):
        await events.tick(uid, TEST_CHAR_ID)
        assert not view.menu()
        clock[0] += 121
        posts[uid].insert(0, {"tid":"new", "created_time":clock[0], "content":"PRIVATE_POST", "cmtnum":0})
        comments["old"] = [
            {"commentId":"parent", "uin":"12345", "content":"BOT_ECHO",
             "replies":[{"commentId":"nested", "uin":"22222", "content":"DIRECT"}]},
            {"commentId":"other", "uin":"33333", "replyToUin":"22222", "content":"OTHER"}]
        await events.tick(uid, TEST_CHAR_ID)
        menu = view.menu()
        assert len(menu) == 3 and sum(r["owner"] for r in menu) == 1
        assert all(k not in str(menu) for k in ("PRIVATE_POST", "DIRECT", "OTHER", "BOT_ECHO", "22222"))
        assert not store.load(uid, TEST_CHAR_ID)["pending_signals"]
        assert "PRIVATE_POST" not in str(events._load(uid, TEST_CHAR_ID))
        handles = {r["kind"]:r["handle"] for r in menu}
        post, reply, other = handles["post"], handles["reply"], handles["comment"]
        view.dismiss(other)
        assert view.choices()["unread"] == 2
        assert not view.evidence(other) and not view.draft(other, "like")
        seen = []
        assert view.read(post, lambda fact: seen.append(fact) or True)
        assert seen[0]["content"] == "PRIVATE_POST" and "DIRECT" not in str(seen)
        assert view.evidence(post)[1] == "following"
        from core.social_channels import Channels, Grant, Interaction, actor_key
        from core.social_disclosure import Disclosure, Rule, USES
        from core.social_inbox import Inbox, Room, TextEvent
        room = Room(TEST_CHAR_ID, "onebot", "12345", "group")
        assert view.evidence(post)[0] != actor_key(room, uid)
        api = Channels(Inbox(TEST_CHAR_ID, clock=lambda: clock[0]))
        api.configure(room, Grant(1, "members", clock[0]+1000, frozenset(["text"]), "partial"))
        policy = Disclosure(api, lambda: TEST_CHAR_ID)
        question = TextEvent(room, "q", uid, "今天有什么新作品？")
        seq = api.receive(Interaction(question, "text", "members"))
        policy.authorize(room, seq, Rule(USES, (uid,), clock[0]+1000))
        assert not policy.invoke(room, [post], pytest.fail)
        inputs = []
        policy.invoke(room, [seq], lambda messages: inputs.extend(messages) or "你想看哪一类？")
        assert inputs and all(token not in str(inputs) for token in ("PRIVATE_POST", post, "qzone"))
        assert view.simulate(view.draft(post, "like"), outcome="confirmed") == "confirmed"
        assert view.evidence(post)[1] == "following"
        assert view.read(reply, lambda fact: seen.append(fact) or True)
        assert seen[-1]["parent_id"] == "parent" and seen[-1]["sender_id"] == "22222"
        assert view.evidence(reply)[1] == "addressed"
        draft = view.draft(reply, "comment", "hi")
        assert view.simulate(draft) == "unknown" and not view.simulate(draft)
        assert not view.draft(reply, "comment", "hi")
        assert view.evidence(reply)[1] == "addressed"
        assert view.simulate(view.draft(reply, "comment", "another"), outcome="confirmed") == "confirmed"
        assert view.evidence(reply)[1] == "exchange"
        assert view.frames[-1][1] == dict(target_uin=uid, target_tid="old", content="another",
                                          reply_comment_id="nested", reply_uin="22222")
        assert view.read(other, lambda _: True) and view.evidence(other)[1] == "observed"
        assert not any(name.startswith("send") for name, _ in calls)
        clock[0] += 121
        await events.tick(uid, TEST_CHAR_ID)
        assert len(view.menu()) == 3
    assert not view.menu()
    clock[0] += 121
    await events.tick(uid, TEST_CHAR_ID)
    assert not store.load(uid, TEST_CHAR_ID)["pending_signals"]


@pytest.mark.parametrize("change", ["delete", "role", "account", "disable", "watch", "pause", "resume", "expire"])
async def test_inflight_qzone_revoke(source, change):
    from core.social_qzone import Feed
    cfg, clock, posts, comments, calls = source
    active = [TEST_CHAR_ID]
    view = Feed(UID, TEST_CHAR_ID, lambda: active[0])
    await events.tick(UID, TEST_CHAR_ID)
    clock[0] += 121
    posts["67890"].insert(0, {"tid":"former", "created_time":clock[0], "content":"legacy", "cmtnum":0})
    await events.tick(UID, TEST_CHAR_ID)
    old = store.drain_pending_signals(UID, TEST_CHAR_ID)[0].to_dict()
    with events.selective(view):
        assert not events.source_active(UID, TEST_CHAR_ID, [old])
        clock[0] += 121
        posts["67890"].insert(0, {"tid":"new", "created_time":clock[0], "content":"fresh", "cmtnum":0})
        await events.tick(UID, TEST_CHAR_ID)
        handle = view.menu()[0]["handle"]
        assert view.read(handle, lambda _: True)
        draft = view.draft(handle, "comment", "hi")
        assert draft
        if change == "delete":
            events.withdrawn(UID, TEST_CHAR_ID, "67890", "new")
        elif change == "role":
            active[0] = "different"
        elif change == "disable":
            cfg["qzone"]["events_enabled"] = False
        elif change == "watch":
            cfg["qzone"]["watched_user_ids"] = ["55555"]
        elif change == "account":
            cfg["qzone"]["account_id"] = "99999"
        elif change in ("pause", "resume"):
            qq_guard.control("12345", reason="risk")
            if change == "resume":
                qq_guard.control("12345", resume=True)
                assert view.draft(handle, "comment", "fresh")
        elif change == "expire":
            clock[0] += events.TTL
        assert not view.simulate(draft) and not view.frames
        if change not in ("pause", "resume"):
            assert not view.menu()
    assert not events.source_active(UID, TEST_CHAR_ID, [old])


async def test_claimed_legacy_job_cannot_preview_in_selective_mode(source, monkeypatch):
    from core.autonomy import runner
    from core.social_qzone import Feed
    _, clock, posts, _, _ = source
    await events.tick(UID, TEST_CHAR_ID)
    clock[0] += 121
    posts["67890"].insert(0, {"tid": "abc", "content": "EARLY_BODY", "created_time": clock[0], "cmtnum": 0})
    await events.tick(UID, TEST_CHAR_ID)
    old = store.drain_pending_signals(UID, TEST_CHAR_ID)[0].to_dict()
    job = runner.Job(UID, TEST_CHAR_ID, "manual", opportunity={"signals": [old]})
    run = runner.Run(UID, TEST_CHAR_ID, "manual", job.id)
    monkeypatch.setattr("core.llm_client.chat_turn", pytest.fail)
    with events.selective(Feed(UID, TEST_CHAR_ID, lambda: TEST_CHAR_ID)):
        result = await runner._run_locked(job, store.load(UID, TEST_CHAR_ID), run)
    assert result.disposition == runner.Disposition.EXPIRED.value and not result.prompt_snapshot


async def test_risk_while_waiting_for_bridge(paced, monkeypatch):
    _, _, calls = paced
    async def request(url, token, action, params):
        calls.append(action)
        qq_guard.control("10001", reason="risk")
        return {"ok": True, "data": {"user_id": "10001"}}
    monkeypatch.setattr(service, "request", request)
    result = await service.call("send_like", {}, uid="test_owner", char_id=TEST_CHAR_ID)
    assert not result["ok"] and calls == ["get_login_info"]
