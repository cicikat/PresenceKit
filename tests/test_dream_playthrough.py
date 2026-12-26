"""Check that each advertised mode survives a real HTTP turn, exit and replay."""
import json
from types import SimpleNamespace

import pytest

from admin.routers import dream_rpg
from core.dream import dream_pipeline, scenario_loader
from tests.test_dream_lifecycle_boundary import UID, rig
from tests.test_dream_rpg_api import _proposal


@pytest.mark.parametrize("mode,title,action,reply", [
    ("scenario", "雨夜庄园", "我拆开来信", "墨水晕开，露出书房的门牌。"),
    ("rpg", "雪山来信", "我敲响雪屋的门", "门开了，地上有一张照片。"),
    ("sandbox", "海边的家", "我在窗下种花", "潮水退了，花苗迎着风。"),
    ("mirror", "镜中花", "我在窗下种花", "镜里也开出一朵花。"),
])
async def test_open_turn_exit_replay(rig, tmp_path, monkeypatch, mode, title, action, reply):
    """Detect missing mode advertising, lost replies or a broken archive after exit."""
    app = rig.app
    app.include_router(dream_rpg.router)
    for route in dream_rpg.router.routes:
        for dep in route.dependant.dependencies:
            if hasattr(dep.call, "_required_scopes"):
                app.dependency_overrides[dep.call] = lambda: True
    monkeypatch.setattr(dream_rpg, "_uid", lambda: UID)
    monkeypatch.setattr(dream_pipeline, "time", SimpleNamespace(time=lambda: 1800000000))
    monkeypatch.setattr(scenario_loader, "_SCRIPTS_BASE", tmp_path)
    entry = {"dream_mode": mode, "entry_reason": title}
    if mode in ("scenario", "rpg"):
        entry["script_id"] = mode
        script = {"id": mode, "title": title, "stages": [{
            "id": "arrival", "name": title, "dramatic_task": action,
            "entry_pressure": "灯光渐暗。", "exit_signs": [reply],
        }]}
        (tmp_path / f"{mode}.yaml").write_text(json.dumps(script), encoding="utf-8")

    def answer(*args, **kwargs):
        if kwargs.get("call_category") == "rpg_kp":
            return json.dumps(dict(_proposal("server"), character_should_respond=True))
        return reply

    rig.model.side_effect = answer
    async with rig.client as client:
        caps = await client.get("/dream/capabilities")
        assert mode in caps.json()["supported_modes"]
        initial_char = rig.pl.character_state.active_character_id
        opened = await client.post("/dream/enter", json=entry)
        assert opened.status_code == 200, opened.text
        assert opened.json()["dream_mode"] == mode
        did = opened.json()["dream_id"]
        if mode in ("scenario", "rpg"):
            (tmp_path / f"{mode}.yaml").unlink()  # a running session owns its version
        body = {"dream_id": did, "message": action + " 蓝色邮票"}
        path = "/dream/chat"
        if mode == "rpg":
            path = "/dream/rpg/turn"
            body.update(request_id="snow1", lane="character", expected_scene_revision=0)
        turn = await client.post(path, json=body)
        assert turn.status_code == 200, turn.text
        if mode == "rpg":
            assert turn.json()["status"] == "completed", turn.text
            assert any(e["kind"] == "resolution" and e["content"] == "无需掷骰，成功\n\nopen"
                       for e in turn.json()["entries"])
            rig.pl.character_state.active_character_id = "another"
            assert (await client.post(path, json=body)).status_code == 409
            rig.pl.character_state.active_character_id = initial_char
            private = dict(body, request_id="snow2", lane="kp", message="暗线询问", expected_scene_revision=1)
            result = await client.post(path, json=private)
            assert result.json()["status"] == "completed"
            assert not result.json()["character_reply_generated"]
            assert all("暗线询问" not in str(call.args) for call in rig.model.await_args_list
                       if call.kwargs.get("call_category") == "chat")
        closed = await client.post("/dream/exit", json={"dream_id": did})
        assert closed.status_code == 200, closed.text
        replay = await client.get(f"/dream/archive/{did}")
        assert replay.status_code == 200, replay.text
        messages = json.dumps(replay.json()["messages"], ensure_ascii=False)
        assert action in messages and reply in messages, messages

        from core.dream.archive_reader import query
        from tests.fixtures.public_assets import TEST_CHAR_ID
        scope = {"dream_id": did, "char_id": TEST_CHAR_ID}
        def visible():
            return query(UID, TEST_CHAR_ID, keyword="蓝色邮票")["items"]

        assert bool(visible()) == (mode == "sandbox")
        assert not query(UID, TEST_CHAR_ID, keyword="暗线询问")["items"]
        if mode == "scenario":
            for allow in (True, False):
                preview = (await client.get("/dream/recall-access", params=scope)).json()
                decision = await client.post("/dream/recall-access", json={
                    **scope, "enabled": allow, "preview": preview["preview"],
                })
                assert decision.is_success, decision.text
                assert bool(visible()) == allow
