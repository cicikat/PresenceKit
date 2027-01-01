import pytest

from core.dream import session_spec, turn_delivery
from core.dream.dream_pipeline import _adjudicate_scenario_progress


def test_independent_choices_and_legacy_caps():
    choices = dict(relationship="first", awareness="acting", body_view="off", recall=True)
    spec = session_spec.resolve("mirror", {"boundary_level": "threshold_break"}, choices)
    assert spec["gameplay"] == "free" and spec["generation"] == "mirror"
    e = spec["effective"]
    assert e["memory_access"] == "card_only" and e["recall"]
    assert e["release_caps"] and e["body_view"] == "off"
    assert "扮演" in session_spec.identity_text(e)
    assert session_spec.current({"session_spec": spec}) == spec


def test_saved_world_overrides_defaults():
    old = dict(frozen_world="garden", lucid_mode="non_lucid", amnesia=True, jailbreak_preset="x")
    result = session_spec.current(old)
    assert result == session_spec.current(old)
    e = result["effective"]
    assert e["world_layer"] == "garden" and e["awareness"] == "native"
    assert e["memory_access"] == "card_only" and e["jailbreak_presets"] == ["x"]


def test_arc_uses_evidence():
    result = _adjudicate_scenario_progress(
        dict(status="valid", progress_signal="satisfied", matched_exit_signs=["钥匙"]),
        current_stage={"arc":"critical"}, next_stage={"id":"door"}, ending_state=None,
        scenario_arc_mode="arc", current_bucket="low")
    assert result["advance_to"] == "door"


async def test_stream_protocol_prefix(monkeypatch):
    from core import llm_client
    from channels import ui_push
    sent = []
    async def stream(*args, **kwargs):
        for piece in ("你好<scen", "ario_control>", "secret", "</scenario_control>"):
            yield piece
    async def sink(*args, **kwargs):
        sent.append(args)
    monkeypatch.setattr(llm_client, "chat_stream", stream)
    monkeypatch.setattr(ui_push, "any_connected", lambda: True)
    for name in ("push_stream_start", "push_stream_delta", "push_stream_end"):
        monkeypatch.setattr(ui_push, name, sink)
    raw = await turn_delivery.generate([], "c", "id", lambda: True, {})
    assert sent == [("id",), ("id", "你好"), ("id",)]
    assert turn_delivery.visible(raw) == "你好"


from tests.test_dream_lifecycle_boundary import rig, UID, CHAR
from core.dream.dream_prompt import build_dream_prompt
from core.dream.dream_context import build_snapshot


async def test_live_session_api(rig, monkeypatch):
    from core.dream import dream_state, dream_log, initiative
    from core import character_loader
    monkeypatch.setattr("core.dream.dream_prompt.build_dream_prompt", build_dream_prompt)
    monkeypatch.setattr("core.dream.dream_context.build_snapshot", build_snapshot)
    rig.pl.character_state.character = character_loader.load(CHAR)
    rig.model.return_value = "我把伞递给你。"
    async with rig.client as client:
        entry = {"session_choices": {"relationship": "first", "awareness": "acting", "body_simulation": False,
                                     "body_view": "off", "jailbreak_presets": []}}
        preview = await client.post("/dream/enter", json=dict(entry, preview=True))
        assert preview.status_code == 200, preview.text
        assert not dream_state.read_state(UID).get("dream_id")
        response = await client.post("/dream/enter", json=entry)
        assert response.status_code == 200, response.text
        assert response.json()["session_spec"] == preview.json()["session_spec"]
        did = response.json()["dream_id"]
        job = initiative._openings.get((UID, did))
        if job:
            await job
        state = dream_state.read_state(UID)
        assert state.get("opening_message"), state.keys()
        assert len(dream_log.read_current(UID, char_id=CHAR)) == 1
        assert "relationship_state" not in state["context_snapshot"]
        projection = (await client.get("/dream/state")).json()
        assert projection["handoff"]["messages"][0]["opening"]
        assert projection["session_spec"]["effective"]["body_view"] == "off"
        candidate = initiative._drafts.get(UID)
        assert candidate
        await candidate["task"]
        assert len(dream_log.read_current(UID, char_id=CHAR)) == 1
        change = await client.patch("/dream/session", json={"dream_id": did, "changes": {"suggestions": False}})
        assert change.status_code == 200, change.text
        version = (await client.get("/dream/state")).json()["handoff"]["revision"]
        body = {"dream_id":did, "expected_revision":version, "message":"谢谢", "msg_id":"test_turn"}
        answer = await client.post("/dream/chat", json=body)
        assert answer.status_code == 200, answer.text
        assert (await client.post("/dream/chat", json=body)).json()["reply"] == answer.json()["reply"]
        assert len(dream_log.read_current(UID, char_id=CHAR)) == 3
        assert not dream_state.read_state(UID).get("body_state")
        assert dream_state.read_state(UID)["dream_history_cursor"]["turns"] == 1
        closed = await client.post("/dream/exit", json={"dream_id": did})
        assert closed.json()["assistant_turns"] == 1


async def test_bound_empty_presets(rig, monkeypatch):
    async with rig.client as client:
        unbound = await client.patch("/dream/settings", json={"jailbreak_presets": []})
        assert unbound.status_code == 428
        old = await client.get("/dream/settings")
        assert old.json()["char_id"] == CHAR
        body = {"char_id":CHAR, "jailbreak_presets":[]}
        saved = await client.patch("/dream/settings", json=body, headers={"If-Match":old.headers["etag"]})
        assert saved.status_code == 200, saved.text
        assert (await client.get("/dream/settings")).json()["jailbreak_presets"] == []
        stale = await client.patch("/dream/settings", json=body, headers={"If-Match":old.headers["etag"]})
        assert stale.status_code == 412
        monkeypatch.setattr("core.dream.dream_settings.save", lambda *a, **kw: False)
        assert (await client.patch("/dream/settings", json=body)).status_code == 500


@pytest.mark.parametrize("retry_first", [True, False])
async def test_retry_after_opening_state_write_failure(rig, monkeypatch, retry_first):
    import asyncio
    from core.dream import dream_state, dream_log

    write = dream_state.safe_write_json

    def fail_opening(path, data):
        return False if data.get("opening_message") else write(path, data)

    async with rig.client as client:
        with monkeypatch.context() as patch:
            patch.setattr(dream_state, "safe_write_json", fail_opening)
            result = await client.post("/dream/enter", json={})
            did = result.json()["dream_id"]
            assert dream_state.read_state(UID)["opening_pending"]
            original, = dream_log.read_current(UID, char_id=CHAR)
        rig.initiative.return_value = "第二次生成"
        if retry_first:
            retry = await client.post("/dream/enter", json=dict(retry_opening=True, dream_id=did))
            assert retry.status_code == 200
            await asyncio.sleep(0)
            assert dream_log.read_current(UID, char_id=CHAR) == [original]
        else:
            sent = await client.post("/dream/chat", json=dict(message="继续走", dream_id=did))
            assert sent.status_code == 200
            rows = dream_log.read_current(UID, char_id=CHAR)
            assert rows[0] == original
            assert [row["content"] for row in rows[1:]] == ["继续走", "fiction"]
        opening = dream_state.read_state(UID)["opening_message"]
        assert opening["msg_id"] == original["msg_id"]
        assert opening["content"] == original["content"]
        rig.initiative.assert_awaited_once()


async def test_early_send_can_cross_only_opening_revision(rig):
    import asyncio
    from core.dream import dream_state, dream_log

    started, release = asyncio.Event(), asyncio.Event()
    async def opening(*args, **kwargs):
        started.set()
        await release.wait()
        return "雨停了。"

    rig.initiative.side_effect = opening
    async with rig.client as client:
        result = await client.post("/dream/enter", json={})
        assert result.status_code == 200
        await asyncio.wait_for(started.wait(), 5)
        state = dream_state.read_state(UID)
        body = dict(message="走吧", msg_id="early", dream_id=state["dream_id"],
                    expected_revision=state["state_version"])
        release.set()
        await asyncio.sleep(0)
        assert dream_state.read_state(UID)["opening_message"]["content"] == "雨停了。"
        for _ in range(2):
            assert (await client.post("/dream/chat", json=body)).status_code == 200
        assert (await client.post("/dream/chat", json=dict(body, msg_id="another"))).status_code == 409
        assert [row["content"] for row in dream_log.read_current(UID, char_id=CHAR)] == [
            "雨停了。", "走吧", "fiction"]


async def test_empty_opening_is_retryable(rig):
    from core.dream import dream_state, dream_log
    rig.initiative.side_effect = ["", "雨停了。"]
    async with rig.client as client:
        result = await client.post("/dream/enter", json={})
        did = result.json()["dream_id"]
        assert dream_state.read_state(UID)["opening_pending"]
        assert not dream_log.read_current(UID, char_id=CHAR)
        retry = await client.post("/dream/enter", json=dict(retry_opening=True, dream_id=did))
        assert retry.status_code == 200, retry.text
        import asyncio
        await asyncio.sleep(0)
        assert len(dream_log.read_current(UID, char_id=CHAR)) == 1
        assert dream_state.read_state(UID)["opening_message"]["content"] == "雨停了。"
