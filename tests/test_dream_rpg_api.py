import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.data_paths import DEFAULT_CHAR_ID


UID = "rpg_api_user"


def _proposal(request_id: str):
    outcomes = ("critical_failure", "failure", "success_with_cost", "success", "critical_success")
    return {"request_id": request_id, "decision": "automatic_success", "check_type": "move", "reason_code": "obvious", "outcome_branches": {"success": {"projections": {"public": [{"fact_id": "door", "value": "open"}], "player": [], "character": [], "kp_private": []}}}}


def _app(monkeypatch):
    from admin.routers import dream, dream_rpg
    from core.config_loader import get_config
    from core.dream.dream_pipeline import enter_dream

    cfg = get_config()
    monkeypatch.setattr(dream_rpg, "_uid", lambda: UID)
    monkeypatch.setattr('admin.routers.dream_common._owner_uid', lambda: UID)
    result = asyncio.run(enter_dream(UID, char_id=DEFAULT_CHAR_ID, dream_mode="rpg", script_id="prison_demo"))
    assert result["ok"]

    async def fake_chat(messages, **kwargs):
        if kwargs.get("call_category") == "rpg_kp":
            return json.dumps(_proposal("server"))
        return "角色回应"

    monkeypatch.setattr("core.llm_client.chat", fake_chat)
    app = FastAPI()
    app.include_router(dream.router)
    app.include_router(dream_rpg.router)
    for route in [*dream.router.routes, *dream_rpg.router.routes]:
        for dependency in route.dependant.dependencies:
            if hasattr(dependency.call, "_required_scopes"):
                app.dependency_overrides[dependency.call] = lambda: True
    return app, result["dream_id"]


def test_rpg_turn_lanes_idempotency_and_archive(sandbox, monkeypatch):
    app, dream_id = _app(monkeypatch)
    with TestClient(app) as client:
        first = client.post("/dream/rpg/turn", json={"dream_id": dream_id, "request_id": "turn1", "lane": "character", "message": "open the door", "expected_scene_revision": 0})
        assert first.status_code == 200, first.text
        payload = first.json()
        assert payload["status"] == "completed"
        replay = client.post("/dream/rpg/turn", json={"dream_id": dream_id, "request_id": "turn1", "lane": "character", "message": "open the door", "expected_scene_revision": 0})
        assert replay.status_code == 200
        secret = client.post("/dream/rpg/turn", json={"dream_id": dream_id, "request_id": "turn2", "lane": "kp", "message": "secret check", "expected_scene_revision": 1})
        assert secret.status_code == 200
        transcript = client.get("/dream/rpg/transcript", params={"dream_id": dream_id})
        assert transcript.status_code == 200
        assert any(row["lane"] == "kp" for row in transcript.json()["items"])
        exited = client.post("/dream/exit")
        assert exited.status_code == 200
        replay = client.get(f"/dream/archive/{dream_id}")
        assert replay.status_code == 200
        assert replay.json()["metadata"]["dream_mode"] == "rpg"


def test_reconnect_after_lost_roll_response(sandbox, monkeypatch):
    """A reconnect must recover the committed roll even after revision advanced."""
    from tests.test_dream_rpg_engine import _roll
    from core.dream.rpg_store import read_dice

    app, did = _app(monkeypatch)

    async def kp(*args, **kwargs):
        return json.dumps(_roll())

    monkeypatch.setattr("core.llm_client.chat", kp)
    body = dict(dream_id=did, request_id="snow", lane="kp", message="调查照片",
                expected_scene_revision=0)
    with TestClient(app) as client:
        client.post("/dream/rpg/turn", json=body)  # lose the response
    with TestClient(app) as client:
        session = client.get("/dream/rpg/state").json()["session"]
        assert session["dream_id"] == did and session["scene_revision"] == 1
        recovered = client.post("/dream/rpg/turn", json=body).json()
        assert recovered["status"] == "completed"
        assert recovered["entries"][-1]["content"].startswith("检定")
        dice = read_dice(UID, did, char_id=DEFAULT_CHAR_ID)
        assert len(dice) == 1 and recovered["dice_roll_ids"] == [dice[0]["dice_id"]]
        rows = client.get("/dream/rpg/transcript", params={"dream_id": did}).json()["items"]
        assert [r["correlation_id"] for r in rows if r["kind"] == "resolution"] == ["snow"]
        conflict = client.post("/dream/rpg/turn", json=dict(body, request_id="another"))
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "RPG_REVISION_CONFLICT"


@pytest.mark.parametrize("failure,code", [
    ("missing", "RPG_KP_OUTPUT_INVALID"),
    ("timeout", "RPG_KP_TIMEOUT"),
    ("invalid_scene", "RPG_INVALID_SCENE_REFERENCE"),
])
def test_failed_turn_receipt_keeps_scene_and_allows_manual_retry(sandbox, monkeypatch, failure, code):
    """No phantom action, paid duplicate call or private fact on retry."""
    from tests.test_dream_rpg_engine import _roll
    from core.dream.rpg_models import KpProposal

    app, did = _app(monkeypatch)
    prompts = []

    async def kp(messages, **kwargs):
        prompts.append(messages)
        if len(prompts) == 1:
            if failure == "timeout":
                raise asyncio.TimeoutError
            proposal = _roll()
            if failure == "missing":
                del proposal["outcome_branches"]["failure"]
            else:
                proposal["scene_id"] = "missing_stage"
            return json.dumps(proposal)
        assert "作废的动作" not in str(messages)
        proposal = _proposal("new")
        projections = proposal["outcome_branches"]["success"]["projections"]
        projections["public"][0]["value"] = "雪屋的门开了。"
        projections["kp_private"] = [{"fact_id": "secret", "value": "藏在地板下"}]
        return json.dumps(proposal)

    monkeypatch.setattr("core.llm_client.chat", kp)
    body = dict(dream_id=did, request_id="lost", lane="character", message="作废的动作",
                expected_scene_revision=0)
    with TestClient(app) as client:
        failed = client.post("/dream/rpg/turn", json=body).json()
        assert failed["error"] == code and failed["status"] == "failed"
        assert client.post("/dream/rpg/turn", json=body).json() == failed
        assert len(prompts) == 1
        assert client.get("/dream/rpg/state").json()["session"]["scene_revision"] == 0
        assert not client.get("/dream/rpg/transcript", params={"dream_id": did}).json()["items"]
        result = client.post("/dream/rpg/turn", json=dict(body, request_id="retry", message="敲门")).json()
        assert result["status"] == "completed" and not result["dice_roll_ids"]
        assert "雪屋的门开了" in result["entries"][-1]["content"]
        assert "藏在地板下" not in str(result)
        contract = json.loads(prompts[-1][-1]["content"])
        assert contract["schema"] == KpProposal.model_json_schema()
        for example in contract["examples"]:
            KpProposal.model_validate(example)
        assert any(item["decision"] == "roll" for item in contract["examples"])


def test_lost_receipt_storage_cannot_repeat_model_call(sandbox, monkeypatch):
    """Fail closed on a lost failure receipt instead of charging for a retry."""
    from core.errors.registry import get_spec
    spec = get_spec("RPG_RECEIPT_WRITE_FAILED")
    assert spec.code == "execution.outcome_unknown" and not spec.retryable_default
    app, did = _app(monkeypatch)
    calls = []

    async def timeout(*args, **kwargs):
        calls.append(1)
        raise asyncio.TimeoutError

    monkeypatch.setattr("core.llm_client.chat", timeout)
    monkeypatch.setattr("core.dream.rpg_store.save_turn_receipts", lambda *a, **kw: False)
    body = dict(dream_id=did, request_id="disk", lane="kp", message="敲门", expected_scene_revision=0)
    with TestClient(app) as client:
        first = client.post("/dream/rpg/turn", json=body)
        assert first.json()["detail"]["code"] == "RPG_SESSION_UNCERTAIN"
        assert not client.post("/dream/rpg/turn", json=body).is_success
        assert len(calls) == 1
        assert client.get("/dream/rpg/state").json()["session"]["status"] == "uncertain"
