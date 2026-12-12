"""PK16 examples use real space/tool storage and synthetic application identities."""
import json

import pytest

from core import studio_spaces as spaces, tool_dispatcher
from core.tools import studio_space_tools as tools
from tests.fixtures.public_assets import TEST_CHAR_ID as CID


UID = "view_owner"
WHO = {"user_id": UID, "char_id": CID}


@pytest.fixture
def letter(sandbox):
    board = spaces.create_space(name="收件箱", **WHO)
    note = spaces.add_item(board["id"], title="信封", item_type="note",
                           data={"text": "开头\n" + "纸" * 350 + "在这里读到信尾。"}, **WHO)
    return board["id"], note["id"]


def draft(key, title="雨夜书桌"):
    return dict(action="draft", html=(
        f'<main title="{title}" data-theme="night"><section title="来信">'
        f'<article data-item="{key}" data-preview="title" data-span="2"></article>'
        '</section></main>'),
        css="main {column-count: 2; background-color:#182539; color:#fdfdfd; accent-color:#b4ccee;}")


def get(sid):
    return spaces.get_space(sid, **WHO)


async def act(sid, rev, request, **who):
    outcome = await tool_dispatcher.execute_structured(
        "space_update", {"space_id": sid, "expected_revision": rev, "view": request},
        who.get("uid", UID), UID, False, object(), origin="assistant_loop", char_id=who.get("cid", CID),
    )
    assert outcome.result and "{" in outcome.result, outcome
    data = json.JSONDecoder().raw_decode(outcome.result[outcome.result.index("{"):])[0]
    assert outcome.status == ("tool_executed" if data.get("ok") else "tool_failed")
    return data


async def publish(sid, key, title):
    before = get(sid)
    review = await act(sid, before["revision"], draft(key, title))
    assert review["ok"], review
    assert "receipt" in review and review["checks"]["mobile_columns"] == 1
    assert get(sid).get("view_v1") == before.get("view_v1")
    assert title not in json.dumps(get(sid), ensure_ascii=False)
    receipt = {"action": "publish", "receipt": review["receipt"]}
    applied = await act(sid, review["revision"], receipt)
    assert applied["ok"], applied
    return applied


@pytest.mark.asyncio
async def test_letter_preview_publish_and_rollback(letter):
    sid, key = letter
    prior = get(sid)["items"]
    fetched = json.loads(await tools.space_get_tool(sid, **WHO))
    assert "space_update" in fetched["view_hint"]
    first = await publish(sid, key, "雨夜书桌")
    current = get(sid)
    assert current["items"] == prior and current["items"][0]["data"]["text"].endswith("读到信尾。")
    page = current["view_v1"]
    assert page["sections"][0]["items"] == [{"item_id": key, "preview": "title", "span": 2}]
    assert page["foreground"] == "#FDFDFD" and page["columns"] == 2 and page["version"] == 1
    assert page["revision"] == first["revision"] and "html" not in page
    second = await publish(sid, key, "晨光")
    assert get(sid)["view_v1"]["title"] == "晨光"
    assert not (await act(sid, first["revision"], dict(action="rollback")))["ok"]
    restored = await act(sid, second["revision"], dict(action="rollback"))
    assert restored["ok"] and get(sid)["view_v1"]["title"] == "雨夜书桌"
    assert (await act(sid, restored["revision"], dict(action="reset")))["ok"]
    assert get(sid)["items"] == prior and "view_v1" not in get(sid)


@pytest.mark.asyncio
async def test_draft_races_permission_and_receipt(letter, monkeypatch):
    sid, key = letter
    preview = await act(sid, 2, draft(key))
    assert preview["ok"]
    assert not (await act(sid, 3, dict(action="publish", receipt="forged")))["ok"]
    inspect = await act(sid, 3, dict(action="inspect"))
    assert inspect["receipt"] == preview["receipt"]
    assert "view_v1" not in get(sid)
    assert not (await act(sid, 3, dict(action="inspect"), cid="other"))["ok"]
    assert not (await act(sid, 3, dict(action="inspect"), uid="other"))["ok"]
    spaces.update_space(sid, name="编辑过", **WHO)
    assert not (await act(sid, 4, dict(action="publish", receipt=preview["receipt"])))["ok"]
    assert "view_v1" not in get(sid)
    with monkeypatch.context() as m:
        m.setattr("core.config_loader.get_config", lambda: {"tools": {"space_update": False}})
        assert "view_hint" not in json.loads(await tools.space_get_tool(sid, **WHO))
        assert not json.loads(await tools.space_update_tool(sid, view=draft(key), expected_revision=4, **WHO))["ok"]
    assert get(sid)["revision"] == 4


@pytest.mark.asyncio
async def test_private_draft_does_not_publish_by_layout(letter):
    from core.tools import chat_artifacts
    sid, key = letter
    art = json.loads(chat_artifacts.write_artifact("private.html", "不可见", private_draft=True, **WHO))
    record = chat_artifacts.get_artifact_record(art["id"], uid=UID, char_id=CID)
    assert not chat_artifacts.is_owner_visible(record)
    attempt = await act(sid, 2, draft(art["id"]))
    assert attempt["code"] == "view_reference"
    assert not chat_artifacts.is_owner_visible(record)
    assert len(get(sid)["items"]) == 1
    item = spaces.add_item(sid, item_type="artifact_ref", ref=art["id"], **WHO)
    await publish(sid, item["id"], "已由角色放入")
    assert get(sid)["view_v1"]
    spaces.delete_item(sid, item["id"], **WHO)
    assert "view_v1" not in get(sid)
    assert not chat_artifacts.is_owner_visible(record)


@pytest.mark.asyncio
async def test_live_self_grant_revision_invalidates_design(letter):
    from core import character_self
    sid, _ = letter
    assert character_self.create_self("notes/mock.md", "保留内容", **WHO)["ok"]
    item = spaces.add_item(sid, item_type="self_ref", ref="notes/mock.md", **WHO)
    await publish(sid, item["id"], "书架")
    assert get(sid)["view_v1"]
    character_self.set_grant(UID, CID, False)
    assert "view_v1" not in get(sid)
    character_self.set_grant(UID, CID, True)
    assert "view_v1" not in get(sid)


@pytest.mark.asyncio
async def test_bad_template_is_inert_and_last_version_survives(letter):
    sid, key = letter
    page = {"title": "书桌", "sections": [{"title": "抽屉", "items": [{"item_id": key, "preview": "full"}]}]}
    review = await act(sid, 2, dict(action="draft", page=page))
    assert review["ok"]
    assert (await act(sid, 3, dict(action="publish", receipt=review["receipt"])))["ok"]
    valid = draft(key)
    for invalid in (
        dict(valid, html=valid["html"].replace("</main>", "<script>1</script></main>")),
        dict(valid, css="main{background-color:url(https://invalid.example)}"),
        dict(valid, css="main{column-count:1}"),
        dict(valid, html="<!DOCTYPE main>" + valid["html"]),
        dict(valid, html=valid["html"].replace("<article ", '<article onclick="bad" ')),
        dict(valid, html=valid["html"] * 501),
        dict(action="draft", page=dict(page, sections=page["sections"] * 2)),
        dict(action="draft", page=dict(page, background="#111111", foreground="#111112")),
        dict(action="draft", page=dict(page, columns=True)),
        dict(action="draft", page=dict(page, javascript="do not run")),
    ):
        result = json.loads(await tools.space_update_tool(sid, view=invalid, expected_revision=4, **WHO))
        assert not result["ok"], invalid
        assert get(sid)["view_v1"]["title"] == "书桌"
        assert get(sid)["revision"] == 4
    spaces.update_item(sid, key, expected_revision=1, title="新的信封", **WHO)
    assert "view_v1" not in get(sid)


@pytest.mark.asyncio
async def test_real_http_scope_profiles_and_stale_cache(letter, sandbox, monkeypatch):
    import yaml
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import token_registry
    from admin.routers import studio

    sid, key = letter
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
        review = await act(sid, 2, draft(key, "未发表的版面名"))
        for token in ("desktop", "mobile"):
            raw = fetch(token)
            assert raw.status_code == 200, raw.text
            assert "view_v1" not in raw.json() and "未发表的版面名" not in raw.text and "receipt" not in raw.text
        result = await act(sid, 3, dict(action="publish", receipt=review["receipt"]))
        assert result["ok"]
        desktop = fetch("desktop").json()
        assert desktop == fetch("mobile").json()
        assert desktop["view_v1"]["title"] == "未发表的版面名"
        assert "_presentation" not in desktop
        assert desktop["items"][0]["data"]["text"].endswith("信尾。")
        with monkeypatch.context() as m:
            m.setattr("core.config_loader.get_config", lambda: {"studio_spaces": {"enabled": False}})
            assert "view_v1" not in fetch("desktop").json()
        spaces.delete_item(sid, key, **WHO)
        for token in ("desktop", "mobile"):
            board = fetch(token).json()
            assert board["items"] == [] and "view_v1" not in board


@pytest.mark.asyncio
async def test_long_role_returns_preserve_receipt_and_ids(letter):
    sid, _ = letter
    for i in range(26):
        spaces.add_item(sid, item_type="note", title=f"信封{i}", data={"text": "纸" * 400}, **WHO)
    board = get(sid)
    page = {"title": "手账", "sections": [{"title": "一周",
            "items": [{"item_id": x["id"]} for x in board["items"]]}]}
    draft_result = await act(sid, board["revision"], {"action": "draft", "page": page})
    assert draft_result["receipt"] and draft_result["checks"]["references"] == len(board["items"])
    assert draft_result["next_offset"] > 0
    second = await act(sid, draft_result["revision"],
                       {"action": "inspect", "offset": draft_result["next_offset"]})
    assert draft_result["receipt"] == second["receipt"]
    assert draft_result["preview"] != second["preview"]
    listing = await tool_dispatcher.execute_structured(
        "space_get", {"space_id": sid, "view_offset": 10}, UID, UID, False, object(),
        origin="assistant_loop", char_id=CID)
    records = json.JSONDecoder().raw_decode(listing.result[listing.result.index("{"):])[0]
    assert records["items"][0]["id"] == board["items"][10]["id"]
    assert "纸" not in listing.result
    assert records["next_offset"] > 10


def test_design_schema_only_after_loading_self(sandbox):
    from core.tool_discovery import ToolDiscovery
    registry = tool_dispatcher._TOOL_REGISTRY
    schemas = tool_dispatcher.get_tools_schema(categories=["self"], uid=UID, char_id=CID)
    discovery = ToolDiscovery(schemas, registry)
    assert "space_update" not in {s["function"]["name"] for s in discovery.schemas()}
    assert "column-count" not in json.dumps(discovery.schemas())
    assert discovery.load("load_tools_self", {})[1]
    expanded = {s["function"]["name"]: s["function"] for s in discovery.schemas()}
    assert "view" in expanded["space_update"]["parameters"]["properties"]


@pytest.mark.asyncio
async def test_fault_rejected_without_display_leak(letter, monkeypatch):
    sid, key = letter
    seen = []

    async def observe(event):
        seen.append(event)

    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    monkeypatch.setattr("channels.desktop_ws._send_json", observe)
    before = get(sid)
    invalid = draft(key, "draft-sentinel")
    invalid["css"] = "main { display: none }"
    result = await tool_dispatcher.execute_structured(
        "space_update", {"space_id": sid, "expected_revision": 2, "view": invalid, "summary": "draft-sentinel"},
        UID, UID, False, object(), origin="assistant_loop", char_id=CID,
    )
    assert result.status == "tool_failed"
    assert seen and "draft-sentinel" not in str(seen)
    assert get(sid) == before
