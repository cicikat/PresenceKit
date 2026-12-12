import json

import pytest

from core import studio_project, studio_spaces as spaces, tool_dispatcher
from core.tools import studio_space_tools as tools
from tests.test_studio_views import CID, UID, WHO, act, get, publish


@pytest.fixture
def project(sandbox):
    sid = spaces.create_space(name="收件箱", **WHO)["id"]
    first = spaces.create_file_item(sid, filename="信.html", content='<script type="module" src="星.mjs"></script>', **WHO)
    script = spaces.create_file_item(sid, filename="星.mjs", content='import * as THREE from "three";', **WHO)
    ids = [first["id"], script["id"]]
    return sid, dict(action="project_draft", entry_id=ids[0], item_ids=ids)


def desktop(sid):
    return spaces.get_space(sid, include_view_project=True, **WHO)


async def apply(sid, req):
    return await act(sid, get(sid)["revision"], req)


async def publish_project(sid, request):
    draft = await apply(sid, request)
    assert draft["ok"] and draft["manifest_checked"] and not draft["executed"], draft
    result = await apply(sid, dict(action="project_publish", receipt=draft["receipt"]))
    assert result["ok"], result
    return result


@pytest.mark.asyncio
async def test_real_dispatch_manifest_cas_native_fallback_and_rollback(project):
    sid, req = project
    assert studio_project.project_allowed(UID, CID)
    await publish(sid, req["entry_id"], "书桌")
    assert get(sid)["view_v1"]["title"] == "书桌"
    draft = await apply(sid, req)
    assert draft["ok"] and draft["file_count"] == 2, draft
    assert "view_project_v1" not in desktop(sid)
    assert (await apply(sid, dict(action="project_inspect")))["receipt"] == draft["receipt"]
    assert not (await apply(sid, dict(action="project_publish", receipt="bad")))["ok"]
    ok = await apply(sid, dict(action="project_publish", receipt=draft["receipt"]))
    assert ok["ok"] and ok["revision"] == draft["revision"] + 1
    assert "view_project_v1" not in get(sid)
    assert "THREE" not in await tools.space_get_tool(sid, **WHO)
    assert "THREE" not in json.dumps(spaces._load(UID, CID))
    public = desktop(sid)
    assert public["view_v1"]["title"] == "书桌"
    data = public["view_project_v1"]
    assert data["entry"] == "信.html" and "THREE" in data["files"]["星.mjs"]
    assert "_project_v1" not in public
    await apply(sid, dict(action="project_reset"))
    assert "view_project_v1" not in desktop(sid)
    assert (await apply(sid, dict(action="project_rollback")))["ok"]
    assert desktop(sid)["view_project_v1"]["files"] == data["files"]
    spaces._file_store_path(UID, CID, sid, req["item_ids"][1]).write_bytes(b"something else")
    assert "view_project_v1" not in desktop(sid)


@pytest.mark.asyncio
async def test_deny_permissions_and_malformed_manifest(project, monkeypatch):
    sid, req = project
    other = spaces.create_space(name="别处", **WHO)["id"]
    foreign = spaces.create_file_item(other, filename="信.html", content="private", **WHO)["id"]
    for fields in [dict(entry_id=foreign, item_ids=[foreign]), dict(item_ids=["../../secret"]),
                   dict(item_ids=[req["entry_id"]] * 2), dict(path="/"), dict(entry_id=req["item_ids"][1])]:
        assert not (await apply(sid, {**req, **fields}))["ok"]
    blocked = await tool_dispatcher.execute_structured(
        "space_update", {"space_id": sid, "expected_revision": 3, "view": req},
        UID, UID, False, object(), origin="assistant_loop", char_id=CID,
        allowed_tool_names=frozenset(("space_get", "space_update")))
    assert blocked.failure_code == "tool_not_allowed", blocked
    await publish_project(sid, req)
    assert "view_project_v1" in desktop(sid)
    for config in [{"tools": {"space_read_file": {"enabled": False}}},
                   {"studio_spaces": {"enabled": False}},
                   {"feature_flag_overrides": {CID: {"studio_spaces": False}}}]:
        with monkeypatch.context() as m:
            m.setattr("core.config_loader.get_config", lambda: config)
            assert "view_project_v1" not in desktop(sid)
            assert not json.loads(await tools.space_update_tool(sid, expected_revision=get(sid)["revision"],
                                                                view=req, **WHO))["ok"]
    assert "view_project_v1" in desktop(sid)
    draft = await apply(sid, req)
    spaces.create_file_item(sid, filename="别的.txt", content="private", **WHO)
    assert not (await apply(sid, dict(action="project_publish", receipt=draft["receipt"])))["ok"]
    assert "别的.txt" not in desktop(sid)["view_project_v1"]["files"]


@pytest.mark.asyncio
async def test_project_http_opt_in(project, sandbox, monkeypatch):
    import yaml
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import token_registry
    from admin.routers import studio

    sid, req = project
    tokens = {profile: f"emt_fixture_{profile}_pk16_token" for profile in ("desktop", "mobile", "sensor")}
    monkeypatch.setattr(token_registry, "_records", None)
    monkeypatch.setattr(token_registry, "_mtime", None)
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: "different-test-secret")
    monkeypatch.setattr("admin.auth.get_config", lambda: {"admin": {"unified_owner_auth": False}})
    monkeypatch.setattr(studio, "get_config", lambda: {"scheduler": {"owner_id": UID}})
    monkeypatch.setattr(studio, "active_char_id", lambda: CID)
    monkeypatch.setattr(studio, "resolve_requested_char_id", lambda requested, fallback: requested or fallback())
    path = sandbox.auth_tokens_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"tokens": [{
        "label": label, "hash": token_registry.hash_token(value), "disabled": False, "expires_at": None,
        "scopes": ["sensor.write" if label == "sensor" else f"profile:{label}"],
    } for label, value in tokens.items()]}), encoding="utf8")

    app = FastAPI()
    app.include_router(studio.router)
    with TestClient(app) as client:
        def fetch(profile, suffix=""):
            return client.get("/spaces/" + sid + suffix,
                              headers={"Authorization": f"Bearer {tokens[profile]}"})

        assert client.get("/spaces/" + sid).status_code == 401
        assert fetch("sensor").status_code == 403
        assert fetch("desktop", "?char_id=peer").status_code == 404
        await publish_project(sid, req)
        for profile in ("desktop", "mobile"):
            assert "view_project_v1" not in fetch(profile).json()
        assert fetch("sensor", "?include_view_project=true").status_code == 403
        assert fetch("desktop", "?include_view_project=true&char_id=peer").status_code == 404
        assert fetch("desktop", "?include_view_project=true").json()["view_project_v1"] == desktop(sid)["view_project_v1"]
