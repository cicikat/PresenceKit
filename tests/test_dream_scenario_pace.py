"""Main-plot pace is local to a graph and independent of script disclosure."""
import pytest

from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_scenario_graph import route, ENTER, publish


async def snapshot(client):
    return (await client.get("/dream/state")).json()["scenario"]


async def command(client, did, mode, paused):
    current = await snapshot(client)
    body = dict(dream_id=did, pace=dict(current["graph"]["pace"], mode=mode, paused=paused))
    result = await client.post("/dream/chat", json=body)
    assert result.is_success, result.text
    assert (await client.post("/dream/chat", json=body)).status_code == 409
    assert (await client.post("/dream/chat", json=dict(body, message="退出"))).status_code in (409, 422)
    return result.json()["pace"]


@pytest.mark.parametrize("mode,marker", [("free", "自由交谈"), ("guided", "可拒绝"), ("strict", "必经条件")])
async def test_refusal_respects_boundaries_and_pause_freezes_deadlines(route, mode, marker):
    async with route.client as client:
        await publish(client)
        entered = await client.post("/dream/enter", json=dict(ENTER, scenario_graph_version=1))
        did = entered.json()["dream_id"]
        initial = await snapshot(client)
        assert initial["graph"]["pace"]["mode"] == "guided"
        assert initial["scenario_injection_mode"] == "strict_stage"
        assert (await command(client, did, mode, True))["paused"]
        route.model.assert_not_awaited()
        route.model.return_value = '我们再等等。<scenario_control>{"hit":["E1"]}</scenario_control>'
        for text in ("聊聊音乐", "雨好大", "我想休息"):
            result = await client.post("/dream/chat", json=dict(message=text))
            assert result.is_success and result.json()["reply"] == "我们再等等。"
            prompt = str(route.model.await_args.args[0])
            assert "主线已暂停" in prompt and "调查来信" not in prompt and "相信来客" not in prompt
            paused = await snapshot(client)
            assert paused["current_stage_id"] == "hall" and paused["stage_turns"] == paused["stall_turns"] == 0
        assert not (await command(client, did, mode, False))["paused"]
        assert route.model.await_count == 3
        assert (await client.post("/dream/chat", json=dict(message="我拒绝调查。"))).is_success
        refusal = await snapshot(client)
        assert refusal["current_stage_id"] == "hall" and refusal["stage_turns"] == 0
        assert marker in str(route.model.await_args.args[0])
        assert (await client.post("/dream/chat", json=dict(message="我相信来客。"))).is_success
        assert (await snapshot(client))["current_stage_id"] == "guest"
        assert route.model.await_count == 5
        assert (await client.post("/dream/exit")).is_success


async def test_pace_is_not_a_general_dream_write(route):
    async with route.client as client:
        did = (await client.post("/dream/enter", json={})).json()["dream_id"]
        result = await client.post("/dream/chat", json=dict(dream_id=did,
                                   pace=dict(mode="strict", paused=True, version=1)))
        assert result.status_code == 409
        route.model.assert_not_awaited()
        assert (await client.post("/dream/exit")).is_success
