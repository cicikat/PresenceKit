"""工单 02 回归：全局默认 → 角色覆盖的作用域与 effective 解析。

合成夹具：角色 A = fixture_character、角色 B = fixture_peer，走真实入口
（/settings/feature-flags 与 /admin/self-management 的 TestClient 请求、
studio_space_tools 与 self_wake 的实际消费者函数）。

覆盖：
1. 作用域注册表与管理面 FLAGS 白名单逐项对齐（不多不少）。
2. A 的显式覆盖只影响 A：B 继承全局、全局配置值不被角色保存改写。
3. 显式 false 区别于未设置；clear_overrides 恢复继承。
4. 全局开关按角色保存被拒（422），未知角色被拒（422），不静默回退 active。
5. 已接线消费者（创作空间工具闸门、自唤醒）按角色解析同一 resolver。
6. self-management 显式 char_id 绑定：未知角色 422；显式 B 的写入只落 B。
"""

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin.auth import TokenInfo
from admin.routers import settings_feature_flags as mod
from tests.fixtures.public_assets import (
    TEST_CHAR_ID,
    TEST_PEER_CHAR_ID,
    install_public_character_cards,
)

CHAR_A = TEST_CHAR_ID
CHAR_B = TEST_PEER_CHAR_ID
HEADERS = {"Authorization": "Bearer admin"}


def _client(tmp_path, monkeypatch, sandbox, initial: dict):
    install_public_character_cards(sandbox)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(initial), encoding="utf-8")
    read = lambda: yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    monkeypatch.setattr(mod, "CONFIG_FILE", path)
    monkeypatch.setattr(mod, "get_config", read)
    from core import config_loader

    monkeypatch.setattr(config_loader, "get_config", read)
    monkeypatch.setattr(config_loader, "reload_config", lambda: read())
    monkeypatch.setattr(
        "admin.auth.resolve_token",
        lambda token: TokenInfo("fixture", frozenset({token})),
    )
    # Same external-boundary stubs the existing feature-flag suite uses:
    # QQ operational state and screen-observation device state.
    from core import qq_service
    from core.perception import screen_observation

    monkeypatch.setattr(qq_service, "get_config", read)
    monkeypatch.setattr(
        screen_observation, "state", lambda: {"enabled": False, "active_device": None}
    )
    app = FastAPI()
    app.include_router(mod.router)
    return TestClient(app), path, read


def test_scope_registry_matches_admin_allowlist():
    from core.feature_flag_scope import FLAG_SCOPE

    assert set(FLAG_SCOPE) == set(mod.FLAGS)
    assert all(info["scope"] in {"global", "character"} for info in FLAG_SCOPE.values())
    assert FLAG_SCOPE["studio_spaces"]["scope"] == "character"
    assert FLAG_SCOPE["qq"]["scope"] == "global"
    assert FLAG_SCOPE["mcp_servers"]["scope"] == "global"


def test_character_override_only_affects_bound_character(tmp_path, monkeypatch, sandbox):
    client, path, read = _client(
        tmp_path, monkeypatch, sandbox, {"studio_spaces": {"enabled": True}}
    )
    with client:
        global_view = client.get("/settings/feature-flags", headers=HEADERS).json()
        assert global_view["context"]["mode"] == "global_default"
        assert global_view["flags"]["studio_spaces"]["source"] == "global"
        assert global_view["flags"]["studio_spaces"]["scope"] == "character"

        saved = client.put(
            "/settings/feature-flags",
            json={"flags": {"studio_spaces": False}, "char_id": CHAR_A},
            headers=HEADERS,
        )
        assert saved.status_code == 200
        flag_a = saved.json()["flags"]["studio_spaces"]
        assert flag_a["enabled"] is False
        assert flag_a["source"] == "character_override"
        assert flag_a["override_value"] is False
        assert flag_a["configured_value"] is True

        # Global default untouched by the character save; B inherits it.
        assert read()["studio_spaces"] == {"enabled": True}
        assert read()["feature_flag_overrides"] == {CHAR_A: {"studio_spaces": False}}
        assert read()["feature_flag_overrides_version"] == 1
        global_after = client.get("/settings/feature-flags", headers=HEADERS).json()
        assert global_after["flags"]["studio_spaces"]["enabled"] is True
        view_b = client.get(
            "/settings/feature-flags", params={"char_id": CHAR_B}, headers=HEADERS
        ).json()
        assert view_b["flags"]["studio_spaces"]["enabled"] is True
        assert view_b["flags"]["studio_spaces"]["source"] == "global_default"
        assert view_b["flags"]["studio_spaces"]["override_value"] is None


def test_explicit_override_can_reenable_and_clear_restores_inheritance(
    tmp_path, monkeypatch, sandbox
):
    client, path, read = _client(
        tmp_path, monkeypatch, sandbox, {"studio_spaces": {"enabled": False}}
    )
    with client:
        saved = client.put(
            "/settings/feature-flags",
            json={"flags": {"studio_spaces": True}, "char_id": CHAR_A},
            headers=HEADERS,
        )
        assert saved.status_code == 200
        assert saved.json()["flags"]["studio_spaces"]["enabled"] is True
        assert saved.json()["flags"]["studio_spaces"]["source"] == "character_override"

        cleared = client.put(
            "/settings/feature-flags",
            json={"flags": {}, "char_id": CHAR_A, "clear_overrides": ["studio_spaces"]},
            headers=HEADERS,
        )
        assert cleared.status_code == 200
        flag = cleared.json()["flags"]["studio_spaces"]
        assert flag["enabled"] is False  # inherits the global default again
        assert flag["source"] == "global_default"
        assert flag["override_value"] is None
        assert CHAR_A not in (read().get("feature_flag_overrides") or {})


def test_global_flag_cannot_be_saved_per_character(tmp_path, monkeypatch, sandbox):
    client, path, read = _client(tmp_path, monkeypatch, sandbox, {"qq": {"enabled": False}})
    with client:
        resp = client.put(
            "/settings/feature-flags",
            json={"flags": {"qq": True}, "char_id": CHAR_A},
            headers=HEADERS,
        )
        assert resp.status_code == 422
        assert read()["qq"] == {"enabled": False}
        assert "feature_flag_overrides" not in read()


def test_unknown_character_is_rejected_not_fallback(tmp_path, monkeypatch, sandbox):
    client, path, read = _client(tmp_path, monkeypatch, sandbox, {})
    with client:
        assert client.get(
            "/settings/feature-flags", params={"char_id": "missing_char"}, headers=HEADERS
        ).status_code == 422
        assert client.put(
            "/settings/feature-flags",
            json={"flags": {"studio_spaces": False}, "char_id": "missing_char"},
            headers=HEADERS,
        ).status_code == 422
        assert "feature_flag_overrides" not in read()


def test_wired_consumers_resolve_per_character(tmp_path, monkeypatch, sandbox):
    client, path, read = _client(
        tmp_path,
        monkeypatch,
        sandbox,
        {"studio_spaces": {"enabled": True}, "self_wakeup": {"enabled": True}},
    )
    with client:
        resp = client.put(
            "/settings/feature-flags",
            json={
                "flags": {"studio_spaces": False, "self_wakeup": False},
                "char_id": CHAR_A,
            },
            headers=HEADERS,
        )
        assert resp.status_code == 200

    from core.agent_runtime.self_wake import self_wakeup_enabled
    from core.tools.studio_space_tools import _spaces_enabled

    assert _spaces_enabled(CHAR_A) is False
    assert _spaces_enabled(CHAR_B) is True
    assert _spaces_enabled() is True  # legacy global call unchanged
    assert self_wakeup_enabled(CHAR_A) is False
    assert self_wakeup_enabled(CHAR_B) is True
    assert self_wakeup_enabled() is True


def test_self_management_explicit_character_binding(tmp_path, monkeypatch, sandbox):
    install_public_character_cards(sandbox)
    monkeypatch.setattr("core.owner_config.configured_owner_id", lambda: "fixture-owner")
    monkeypatch.setattr(
        "admin.auth.resolve_token",
        lambda token: TokenInfo("fixture", frozenset({token})),
    )
    from admin.routers import self_management as sm_mod

    app = FastAPI()
    app.include_router(sm_mod.router)
    with TestClient(app) as client:
        assert client.get(
            "/admin/self-management", params={"char_id": "missing_char"}, headers=HEADERS
        ).status_code == 422
        ok = client.get(
            "/admin/self-management", params={"char_id": CHAR_B}, headers=HEADERS
        )
        assert ok.status_code == 200

        locked = client.post(
            "/admin/self-management/locks",
            json={
                "capability_id": "setting.autonomy.talk_enabled",
                "locked": True,
                "reason": "scope test",
                "char_id": CHAR_B,
            },
            headers=HEADERS,
        )
        assert locked.status_code == 200

    from core.self_management import store

    state_b = store.load("fixture-owner", CHAR_B)
    state_a = store.load("fixture-owner", CHAR_A)
    assert (state_b.get("locks") or {}).get("setting.autonomy.talk_enabled")
    assert not (state_a.get("locks") or {}).get("setting.autonomy.talk_enabled")


def test_wake_goal_override_reaches_tools_and_execution(tmp_path, monkeypatch, sandbox):
    """Admin PUT must change what chat sees and can actually invoke, not just a badge."""
    import asyncio
    from core.agent_runtime import goal_loop, self_wake
    from core.tool_dispatcher import execute_structured, get_tools_schema

    uid = "fixture-owner"
    wake = {"pin_self_wakeup", "list_self_wakeups", "update_self_wakeup", "cancel_self_wakeup"}
    tools = wake | {"manage_goal"}
    client, _, _ = _client(tmp_path, monkeypatch, sandbox, {
        "self_wakeup": {"enabled": False}, "goal_loop": {"enabled": False},
    })

    def check(char_id, enabled):
        visible = {s["function"]["name"] for s in get_tools_schema(
            uid=uid, char_id=char_id, only_names=frozenset(tools))}
        assert visible == (tools if enabled else set())
        assert self_wake.self_wakeup_enabled(char_id) is enabled
        assert goal_loop.observability_snapshot(uid, char_id)["enabled"] is enabled
        for tool, args in (("list_self_wakeups", {}), ("manage_goal", {"action": "list"})):
            response = asyncio.run(execute_structured(
                tool, args, uid, uid, False, None, origin="assistant_loop", char_id=char_id))
            assert response.status == ("tool_executed" if enabled else "tool_failed")

    with client:
        for default in (False, True):
            flags = {name: default for name in ("self_wakeup", "goal_loop")}
            assert client.put("/settings/feature-flags", headers=HEADERS,
                              json={"flags": flags}).status_code == 200
            result = client.put("/settings/feature-flags", headers=HEADERS, json={
                "char_id": CHAR_A, "flags": {k: not v for k, v in flags.items()}})
            assert result.status_code == 200
            check(CHAR_A, not default)
            check(CHAR_B, default)
            for name in flags:
                value = result.json()["flags"][name]
                assert value["enabled"] is not default and value["consumer_wired"] is True
        assert client.put("/settings/feature-flags", headers=HEADERS, json={
            "char_id": CHAR_A, "flags": {}, "clear_overrides": list(flags)}).status_code == 200
        check(CHAR_A, True)


def test_goal_override_enforced_at_creation_and_due_claim(tmp_path, monkeypatch, sandbox):
    import asyncio
    from unittest.mock import AsyncMock
    import pytest
    from core.agent_runtime import goal_loop, self_wake

    uid = "fixture-owner"
    client, _, _ = _client(tmp_path, monkeypatch, sandbox, {
        "goal_loop": {"enabled": False}, "self_wakeup": {"enabled": True}})
    create = dict(description="test", source="user_request", auth_scope="existing",
                  steps=[{"title": "draft"}])
    runner = AsyncMock(return_value={"outcome": "silent_completed", "talk_sent": False, "summary": ""})
    monkeypatch.setattr(self_wake, "_run_wake_turn", runner)
    with client:
        def save(enabled):
            result = client.put("/settings/feature-flags", headers=HEADERS,
                                json={"char_id": CHAR_A, "flags": {"goal_loop": enabled}})
            assert result.status_code == 200
        save(True)
        with pytest.raises(goal_loop.GoalError, match="goal_loop_disabled"):
            goal_loop.create_goal(uid, CHAR_B, **create)
        created = goal_loop.create_goal(uid, CHAR_A, **create)
        assert goal_loop.drive_due_goals(uid, CHAR_A)["scheduled"] == 1
        pin = self_wake.list_pins(uid, CHAR_A)[0]
        save(False)

        def run():
            due = self_wake.list_pins(uid, CHAR_A)[0]["wake_at"] + 1
            return asyncio.run(self_wake.run_due_self_wakeups(scopes=[(uid, CHAR_A)], now=due))

        assert run()["ran"] == 0
        runner.assert_not_awaited()
        assert self_wake.list_pins(uid, CHAR_A) == [pin]
        assert self_wake.format_self_wake_hint(uid, CHAR_A) == ""
        assert goal_loop.get_goal(uid, CHAR_A, created["goal_id"])["status"] == "READY"
        save(True)
        assert run()["ran"] == 1
        runner.assert_awaited_once()
