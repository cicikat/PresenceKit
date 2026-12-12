"""Authenticated desktop admission without a cache toggle, no external model traffic."""
from types import SimpleNamespace
from uuid import uuid4
import time

from core.input_provenance import InputProvenance, bind
from core.owner_chat.models import PromptLayoutRoute
from core.owner_chat.prompt_cache_layout import layout_options
from tests.test_owner_prompt_cache_layout import client, build
from tests.test_tool_discovery import harness, turn


def test_desktop_actual_grant_without_prefix(client, harness, monkeypatch):
    from core.owner_chat import service
    from core.memory import short_term
    from tests.fixtures.session_grants import issue
    from core.config_loader import get_config
    cfg = get_config()
    cfg["scheduler"] = {"owner_id": "owner"}
    opts = {"enabled": True, "character_ids": ["fixture"]}
    cfg["tool_loop"].update(prompt_orchestration=opts, stable_owner_prompt_prefix=False)
    monkeypatch.setattr("admin.reality_admission.require_reality_turn", lambda owner: None)
    grant = issue(monkeypatch, owner="owner", char="fixture", label="fixture")
    script, requests, _, run = harness
    diagnostics = []

    def record(uid, **kw):
        diagnostics.extend(item for item in kw.get("steps", []) if "directory" in item)

    monkeypatch.setattr("core.observe.prompt_capture.record_call_detail", record)

    async def execute(message, channel, **kw):
        scope = kw["frozen_scope"]
        item = SimpleNamespace(user_id=scope.uid, provenance_channel=channel, live_origin_channel=channel,
                               turn_source="user_chat", provenance_source="", prompt_context_note="",
                               prompt_layout_route=kw.get("prompt_layout_route"))
        options = layout_options(item, {})
        assert not options.get("stable_owner_prompt_prefix")
        script.append(turn(content="好"))
        await run.tools.run(build("fixture"), uid=scope.uid, char_id=scope.character_id,
                            session_state=object(), **options)
        token = uuid4().hex
        short_term.append(scope.uid, "assistant", "fixture", token, char_id=scope.character_id)
        return {"reply":"fixture", "turn_id":token, "msg_id":token, "char_id":scope.character_id}

    monkeypatch.setattr(service, "run_owner_chat_turn", execute)

    def headers():
        return {"Authorization":"Bearer fixture", "X-Presence-Session":grant.session_id,
                "X-Presence-Chat-Request":f"dc-{int(time.time()*1000)}-{uuid4().hex}"}
    body = {"message": "test", "prompt_layout_route": "authenticated_desktop", "authenticated_owner_desktop": True}
    assert client.post("/desktop/chat", json=body).status_code != 200
    assert client.post("/desktop/chat", json=body, headers={**headers(), "X-Presence-Session": "fake"}).status_code != 200
    assert not requests
    for flag, selected, extra in ((False, True, False), (True, False, False), (True, True, False), (True, True, True)):
        opts.update(enabled=flag, character_ids=["fixture" if selected else "other"], pk21_enabled=extra)
        assert client.post("/desktop/chat", json=body, headers=headers()).status_code == 200
    assert [d["projection_version"] for d in diagnostics] == [0, 0, 20, 21]
    assert [d["directory"] for d in diagnostics] == ["legacy", "legacy", "compact", "compact"]
    assert ["load_tools_category" in r["names"] for r in requests] == [False, False, True, True]
    assert all("owner" not in str(d.values()) and "fixture" not in str(d) for d in diagnostics if "legacy" in d["kind"])


def test_desktop_marker_not_a_client_flag(monkeypatch):
    cfg = {"scheduler": {"owner_id": "owner"}, "tool_loop": {"prompt_orchestration": {"enabled": True}}}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    item = SimpleNamespace(user_id="owner", provenance_channel="desktop", live_origin_channel="desktop",
                           turn_source="user_chat", provenance_source="", prompt_context_note="",
                           prompt_layout_route="authenticated_desktop")
    assert not layout_options(item, {})
    item.prompt_layout_route = PromptLayoutRoute.AUTHENTICATED_DESKTOP
    assert layout_options(item, {}) == {"authenticated_owner_desktop": True}
    with bind(InputProvenance("integration", "fixture", "desktop")):
        assert not layout_options(item, {})
    assert not layout_options(item, {"stage_presence": True})
    item.live_origin_channel = "mobile"
    assert not layout_options(item, {})
