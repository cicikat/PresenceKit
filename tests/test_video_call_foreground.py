"""Synthetic regressions: no real camera, network inference, or transcript storage."""
import asyncio
import time

import httpx
import pytest

from admin.routers import video_call as camera_router
from core import video_call as camera
from tests.test_desktop_chat_receipts import app, request_id
from tests.fixtures.session_grants import issue
from tests.test_video_call import _config, _jpeg


@pytest.mark.parametrize("remote", [False, True])
async def test_pending_foreground_reserves_admission_before_frame(monkeypatch, remote):
    url = "http://100.64.10.5:11434/v1" if remote else "http://127.0.0.1:11434/v1"
    config = _config(url)
    config["image_presets"]["presets"]["local_vision"]["camera_private_endpoint"] = url
    monkeypatch.setattr("core.config_loader.get_config", lambda: config)
    monkeypatch.setattr(camera, "_camera_sessions", {})
    monkeypatch.setattr(camera, "_local_resource", asyncio.Lock())
    ids = ("fixture", "character", "desktop")
    camera.poll_camera(*ids, grant_id="a", scope_is_current=lambda: True)
    called = []
    async def model(messages, **kw):
        called.append(kw["vision_purpose"])
        return "fresh tool only"
    monkeypatch.setattr("core.llm_client.chat", model)
    task = asyncio.create_task(camera.observe_fresh_camera(*ids[:2]))
    await asyncio.sleep(0)
    try:
        assert camera.poll_camera(*ids, grant_id="other")["request"] is None
        for _ in range(2):
            skip = await camera.observe(_jpeg(), uid=ids[0], char_id=ids[1], token_label=ids[2], grant_id="a")
            assert (skip["status"], skip["detail"], skip["retry_after_seconds"]) == ("busy", "foreground_pending", 2)
        request = camera.poll_camera(*ids, grant_id="a")["request"]
        assert camera.accept_camera_frame(*ids, request["request_id"], _jpeg(), grant_id="a")
        assert (await task)["description"] == "fresh tool only"
        assert called == [camera.TOOL_PURPOSE]
        assert camera.current_camera_context(*ids, "a") is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_chat_uses_scoped_periodic_snapshot_without_consuming_it(app, monkeypatch):
    app.include_router(camera_router.router)
    monkeypatch.setattr(camera, "_camera_sessions", {})
    monkeypatch.setattr(camera, "_local_resource", asyncio.Lock())
    from core.config_loader import get_config
    config = {**get_config(), **_config()}
    monkeypatch.setattr("core.config_loader.get_config", lambda: config)
    grant = issue(monkeypatch, label="fixture-desktop")
    other = issue(monkeypatch, label="fixture-desktop")
    def headers(g):
        return {"Authorization": "Bearer fixture-desktop", "X-Presence-Session": g.session_id}
    async def model(*a, **kw):
        return "synthetic red mug"
    monkeypatch.setattr("core.llm_client.chat", model)
    turns = []
    async def turn(msg, channel, **kw):
        assert kw["trusted_user_text"] == msg == "hello"
        turns.append(kw["turn_context_texts"])
        if len(turns) == 1:
            raise RuntimeError("synthetic upstream failure")
        return {"reply": "ok", "msg_id": "wire", "turn_id": "canonical", "char_id": grant.char_id}
    monkeypatch.setattr("core.owner_chat.service.run_owner_chat_turn", turn)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post("/video-call/observe", headers=headers(grant), files={"file": ("x.jpg", _jpeg(), "image/jpeg")})
        assert res.status_code == 200 and res.json()["status"] == "ready"
        receipt = res.json()["observation_id"]
        before = camera._counts.copy()
        async def send(g=grant, **extra):
            return await client.post("/desktop/chat", headers={**headers(g), "X-Presence-Chat-Request": request_id()},
                                     json={"message": "hello", **extra})
        assert (await send(video_observation_id=receipt, video_call_camera_context=True)).status_code >= 400
        assert "synthetic red mug" in turns[-1][0]
        assert (await send(video_observation_id=receipt, video_call_camera_context=True)).status_code == 200
        assert "synthetic red mug" in turns[-1][0]
        assert (await send(other, video_observation_id=receipt, video_call_camera_context=True)).status_code == 200 and turns[-1] is None
        assert (await send()).status_code == 200 and turns[-1] is None
        ids = (grant.owner_id, grant.char_id, "fixture-desktop")
        assert all(camera.current_camera_context(*bad, grant.session_id) is None
                   for bad in (("other", ids[1], ids[2]), (ids[0], "other", ids[2]), (ids[0], ids[1], "other")))
        row = camera.camera_session(*ids[:2])
        snapshot = row["periodic_snapshot"]
        row["periodic_snapshot"] = (snapshot[0], time.monotonic() - camera.OBSERVATION_TTL_SECONDS - 1)
        assert (await send(video_call_camera_context=True)).status_code == 200 and turns[-1] is None
        assert (await send(video_call_camera_context=True, video_observation_id=receipt)).status_code == 200
        assert turns[-1] is None
        assert camera._counts["turn_context_attached"] - before["turn_context_attached"] == 2
        assert camera._counts["turn_context_missing"] - before["turn_context_missing"] == 3
        # Only legacy requests consume the original one-shot receipt.
        assert (await send(video_observation_id=receipt)).status_code == 200 and "synthetic red mug" in turns[-1][0]
        assert (await send(video_observation_id=receipt)).status_code == 200 and turns[-1] is None
        row["periodic_snapshot"] = snapshot
        await client.post("/video-call/close", headers=headers(other))
        assert camera.current_camera_context(*ids, grant.session_id)
        await client.post("/video-call/close", headers=headers(grant))
        assert (await send(video_call_camera_context=True)).status_code == 200 and turns[-1] is None

async def test_old_periodic_frame_or_revoked_grant_cannot_seed_context(monkeypatch):
    monkeypatch.setattr(camera, "_camera_sessions", {})
    monkeypatch.setattr(camera, "_local_resource", asyncio.Lock())
    monkeypatch.setattr("core.config_loader.get_config", _config)
    async def model(*args, **kw):
        return "expired image"
    monkeypatch.setattr("core.llm_client.chat", model)
    ids = ("u", "c", "desktop")
    valid = True
    kw = dict(uid=ids[0], char_id=ids[1], token_label=ids[2], grant_id="a", scope_is_current=lambda: valid,
              emit_signal=False)
    assert (await camera.observe(_jpeg(), **kw, frame_at=time.monotonic()-camera.OBSERVATION_TTL_SECONDS-1))["status"] == "ready"
    assert camera.current_camera_context(*ids, "a") is None
    assert (await camera.observe(_jpeg(), **kw))["status"] == "ready"
    assert camera.current_camera_context(*ids, "a")
    valid = False
    assert camera.current_camera_context(*ids, "a") is None
    valid = True
    assert camera.current_camera_context(*ids, "a") is None


async def test_periodic_queued_behind_tts_rechecks_foreground_reservation(monkeypatch):
    monkeypatch.setattr(camera, "_camera_sessions", {})
    monkeypatch.setattr(camera, "_local_resource", asyncio.Lock())
    monkeypatch.setattr("core.config_loader.get_config", _config)
    ids = ("tts-fixture", "character", "desktop")
    camera.poll_camera(*ids)
    async with camera.local_resource():
        queued = asyncio.create_task(camera.observe(_jpeg(), uid=ids[0], char_id=ids[1], token_label=ids[2]))
        await asyncio.sleep(0)
        foreground = asyncio.create_task(camera.observe_fresh_camera(*ids[:2]))
        await asyncio.sleep(0)
    try:
        assert (await queued)["detail"] == "foreground_pending"
        assert not camera.local_resource().locked()
    finally:
        foreground.cancel()
        await asyncio.gather(foreground, return_exceptions=True)
