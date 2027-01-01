"""Two clients share only the current character's committed solo turn projection."""
import asyncio

from core.dream import dream_log
from tests.test_dream_lifecycle_boundary import CHAR, UID, enter, rig


async def test_second_device_recovers_after_lost_response_without_replaying_turn(rig):
    async with rig.client as api:
        did = await enter(api)
        start = (await api.get("/dream/state")).json()["handoff"]
        assert start["version"] == 1 and len(start["messages"]) == 1
        first = start["messages"][0]
        assert first == dict(opening=True, msg_id=first["msg_id"], role="assistant", content="窗外传来雨声。")
        body = dict(message="灯塔", dream_id=did, expected_revision=start["revision"])
        replies = await asyncio.gather(*(api.post("/dream/chat", json=body) for _ in range(2)))
        assert sorted(r.status_code for r in replies) == [200, 409]
        rig.model.assert_awaited_once()
        for _ in range(2):
            resumed = (await api.get("/dream/state")).json()["handoff"]
            assert resumed["revision"] > start["revision"]
            assert resumed["messages"] == [first, dict(role="user", content="灯塔"),
                                           dict(role="assistant", content="fiction")]
        assert (await api.post("/dream/chat", json=body)).status_code == 409
        assert (await api.post("/dream/chat", json=dict(body, message="/stop"))).status_code == 409
        rig.model.assert_awaited_once()
        assert (await api.post("/dream/exit")).is_success
        assert "handoff" not in (await api.get("/dream/state")).json()


async def test_revision_requires_session_and_exact_integer(rig):
    async with rig.client as api:
        did = await enter(api)
        for payload in [dict(expected_revision=1), dict(expected_revision=True, dream_id=did),
                        dict(expected_revision="1", dream_id=did), dict(expected_revision=-1, dream_id=did)]:
            assert (await api.post("/dream/chat", json=dict(message="旧请求", **payload))).status_code == 422
        rig.model.assert_not_awaited()


async def test_handoff_excludes_uncommitted_tail_and_other_character(rig):
    async with rig.client as api:
        did = await enter(api)
        assert (await api.post("/dream/chat", json=dict(message="已提交"))).is_success
        for role in ("user", "assistant"):
            assert dream_log.append_turn(UID, did, role, "未提交", char_id=CHAR)
        state = (await api.get("/dream/state")).json()
        assert [m["content"] for m in state["handoff"]["messages"]] == ["窗外传来雨声。", "已提交", "fiction"]
        rig.pl.character_state.active_character_id = "fixture_other"
        response = await api.get("/dream/state", params={"char_id": CHAR})
        assert "handoff" not in response.json() and "已提交" not in response.text


async def test_handoff_caps_pairs_and_shows_display_text_only(rig, monkeypatch):
    async with rig.client as api:
        await enter(api)
        monkeypatch.setattr("core.dream.turn_transforms.TurnTransforms.project",
                            lambda self, text, stage: "可见" if stage == "display" else text)
        for i in range(7):
            assert (await api.post("/dream/chat", json=dict(message=str(i)))).is_success
        messages = (await api.get("/dream/state")).json()["handoff"]["messages"]
        assert len(messages) == 12 and messages[0]["content"] == "1"
        assert all(m == {"role": "assistant", "content": "可见"} for m in messages[1::2])
        assert (await api.post("/dream/chat", json=dict(message="云" * 6100 + "尾"))).is_success
        messages = (await api.get("/dream/state")).json()["handoff"]["messages"]
        assert len(messages) == 2 and messages[0]["content"].endswith("尾")
        assert sum(len(m["content"]) for m in messages) <= 6000
