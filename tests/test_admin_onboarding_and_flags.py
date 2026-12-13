"""Regression tests for expanded feature flags, internal tool bulk enablement, and /onboarding."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import yaml

from admin.auth import TokenInfo
from admin.routers import (
    scheduler as scheduler_router,
    settings_feature_flags as flags_router,
    settings_llm as llm_router,
    settings_onboarding as onboarding_router,
    settings_tools as tools_router,
)

ROOT = Path(__file__).resolve().parents[1]


def _seed_config(path: Path) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "scheduler": {"owner_id": ""},
                "user": {"display_name": ""},
                "model_presets": {
                    "active_routing": "default",
                    "default_preset": "main-chat",
                    "presets": {
                        "main-chat": {
                            "provider_kind": "deepseek",
                            "api_protocol": "chat_completions",
                            "base_url": "https://api.deepseek.com",
                            "api_key": "YOUR_DEEPSEEK_API_KEY",
                            "model": "deepseek-chat",
                            "tool_call_mode": "function_calling",
                        }
                    },
                    "routing_profiles": {"default": {"chat": "main-chat"}},
                },
                "tools": {
                    "get_time": {"enabled": False},
                    "weather": {"enabled": False},
                    "read_xiaohongshu": {"enabled": False},
                    "exit_yandere": {"enabled": False},
                },
                "tool_loop": {"enabled": False},
                "mcp_servers": {"enabled": False},
                "fs_access": {"enabled": False, "backend_read": False, "external_read": False},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _patch_cfg(monkeypatch, path: Path) -> None:
    from core import config_loader, llm_client, qq_service

    read_cfg = lambda: yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    monkeypatch.setattr(config_loader, "get_config", read_cfg)
    monkeypatch.setattr(qq_service, "get_config", read_cfg)
    monkeypatch.setattr(config_loader, "get_config_path", lambda: path)
    monkeypatch.setattr(config_loader, "reload_config", lambda: read_cfg())

    async def _no_reload():
        return None

    monkeypatch.setattr(llm_client, "reload_client", _no_reload)
    for mod in (flags_router, tools_router, scheduler_router, llm_router, onboarding_router):
        if hasattr(mod, "CONFIG_FILE"):
            monkeypatch.setattr(mod, "CONFIG_FILE", path)
        if hasattr(mod, "get_config"):
            monkeypatch.setattr(mod, "get_config", read_cfg)
    monkeypatch.setattr("admin.routers.settings_llm_shared.get_config", read_cfg)
    monkeypatch.setattr("admin.routers.settings_llm_shared.config_file", lambda: path)
    monkeypatch.setattr("admin.auth.resolve_token", lambda _token: TokenInfo("fixture", frozenset({"admin"})))


def test_expanded_feature_flags_and_nested_sections(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    _seed_config(path)
    _patch_cfg(monkeypatch, path)
    from core.perception import screen_observation

    monkeypatch.setattr(screen_observation, "state", lambda: {"enabled": False, "active_device": None})

    app = FastAPI()
    app.include_router(flags_router.router)
    headers = {"Authorization": "Bearer admin"}

    with TestClient(app) as client:
        flags = client.get("/settings/feature-flags", headers=headers).json()["flags"]
        assert flags["session_working_memory"]["consumer_wired"]
        assert flags["session_working_memory_anchor"]["consumer_wired"]
        assert flags["session_working_memory_anchor"]["label"] == "历史话题摘录"
        for expected in (
            "memory_consolidation",
            "memory_incremental_digest",
            "memory_rumination",
            "memory_rumination_self_wake",
            "agent_tasks",
            "fs_backend_read",
            "fs_external_read",
            "pseudo_stream",
            "episodic_two_hop",
            "session_working_memory_anchor",
            "embodiment_heart",
            "character_doc_retain_raw",
            "dream_impression_recall",
            "qzone",
            "minecraft",
            "hds_local",
            "life_records",
            "image_gen",
            "vision",
            "stt_presets",
            "mobile_realtime",
            "desktop_channel",
            "mobile_channel",
            "logging_console_quiet",
            "notify",
            "thinking",
        ):
            assert expected in flags, expected

        assert flags["memory_incremental_digest"]["enabled"] is True
        assert flags["memory_rumination"]["enabled"] is False
        assert flags["logging_console_quiet"]["restart_required"] is True

        res = client.put(
            "/settings/feature-flags",
            json={
                "flags": {
                    "embodiment_heart": True,
                    "dream_impression_recall": False,
                    "memory_rumination": True,
                }
            },
            headers=headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["restart_required"] == []
        assert body["flags"]["embodiment_heart"]["enabled"] is True
        assert body["flags"]["dream_impression_recall"]["enabled"] is False
        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert saved["embodiment"]["heart"]["enabled"] is True
        assert saved["dream"]["impression"]["recall_enabled"] is False
        assert saved["memory_consolidation"]["rumination_enabled"] is True


def test_enable_all_internal_tools_skips_external_and_frozen(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    _seed_config(path)
    _patch_cfg(monkeypatch, path)

    app = FastAPI()
    app.include_router(tools_router.router)
    headers = {"Authorization": "Bearer admin"}

    with TestClient(app) as client:
        endpoint = "/settings/tools/enable-all-internal"
        original = path.read_bytes()
        assert client.post(endpoint, headers=headers).status_code == 422
        plan = client.post(endpoint + "/preview", headers=headers, json={"mode": "global"}).json()
        assert "get_time" in plan["global"]["enabled"]
        assert path.read_bytes() == original
        res = client.post(endpoint, headers=headers, json={"target": plan["target"], "receipt": plan["receipt"]})
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert "get_time" in data["enabled_tools"]
        assert "weather" in data["enabled_tools"]
        assert "read_xiaohongshu" in data["skipped_tools"]
        assert "exit_yandere" in data["skipped_tools"]
        assert "browser_automation" in data["skipped_tools"]

        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert saved["tool_loop"]["enabled"] is True
        assert saved["tool_preflight"]["enabled"] is True
        assert saved["action_trace"]["enabled"] is True
        assert saved["studio_spaces"]["enabled"] is True
        assert saved["self_management"]["enabled"] is True
        assert saved["fs_access"]["enabled"] is True
        assert saved["fs_access"]["backend_read"] is True
        assert saved["fs_access"]["external_read"] is False
        assert saved["mcp_servers"]["enabled"] is False
        assert saved["tools"]["get_time"]["enabled"] is True
        assert saved["tools"]["read_xiaohongshu"]["enabled"] is False
        assert saved["tools"]["exit_yandere"]["enabled"] is False


def test_onboarding_roundtrip_writes_owner_models_and_internal_tools(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    _seed_config(path)
    _patch_cfg(monkeypatch, path)

    app = FastAPI()
    app.include_router(onboarding_router.router)
    app.include_router(scheduler_router.router)
    headers = {"Authorization": "Bearer admin"}

    with TestClient(app) as client:
        bad = client.put(
            "/settings/onboarding",
            json={"owner_id": "bad id!"},
            headers=headers,
        )
        assert bad.status_code == 422

        payload = {
            "user_display_name": "小安",
            "owner_id": "1008611",
            "owner_birthday": "04-24",
            "chat_model": {
                "provider_kind": "deepseek",
                "api_protocol": "chat_completions",
                "base_url": "https://api.deepseek.com",
                "api_key": "sk-chat-secret-1234",
                "model": "deepseek-chat",
            },
            "multi_routing": {
                "enabled": True,
                "preset_name": "helper-fast",
                "provider_kind": "openai",
                "api_protocol": "chat_completions",
                "base_url": "https://fast.example.invalid/v1",
                "api_key": "sk-fast-secret-5678",
                "model": "gpt-4o-mini",
            },
            "tts": {
                "enabled": True,
                "desktop_enabled": True,
                "provider": "openai_compatible",
                "api_url": "https://tts.example.invalid/v1",
                "api_key": "sk-tts-secret-9012",
                "model": "tts-1",
                "voice": "alloy",
            },
            "vision": {
                "enabled": True,
                "provider": "glm",
                "api_protocol": "chat_completions",
                "base_url": "https://open.bigmodel.cn/api/paas/v4/",
                "api_key": "sk-vision-secret-3456",
                "model": "glm-4v-flash",
                "is_local": False,
            },
            "embedding": {
                "enabled": True,
                "base_url": "https://embed.example.invalid/v1",
                "api_key": "sk-embed-secret-7890",
                "model": "BAAI/bge-m3",
                "dim": 1024,
            },
            "enable_all_internal_tools": True,
        }
        original = path.read_bytes()
        plan = client.post("/settings/onboarding/preview", headers=headers, json=payload).json()
        assert len(plan["routing"]) == 10
        assert all(route["after"] == "helper-fast" for route in plan["routing"])
        assert client.put("/settings/onboarding", headers=headers, json=payload).status_code == 409
        assert path.read_bytes() == original
        payload["confirmation"] = {"receipt": plan["receipt"]}
        res = client.put("/settings/onboarding", json=payload, headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        ob = body["onboarding"]
        assert ob["user_display_name"] == "小安"
        assert ob["owner"]["owner_id"] == "1008611"
        assert ob["owner"]["configured"] is True
        assert ob["chat_model"]["configured"] is True
        assert ob["multi_routing"]["enabled"] is True
        assert ob["tts"]["enabled"] is True
        assert ob["vision"]["enabled"] is True
        assert ob["embedding"]["configured"] is True
        assert ob["internal_tools_enabled"] is True
        # Secrets are masked, never returned raw
        assert "sk-chat-secret-1234" not in str(body)

        saved = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert saved["user"]["display_name"] == "小安"
        assert saved["scheduler"]["owner_id"] == "1008611"
        assert saved["model_presets"]["routing_profiles"]["default"]["summary"] == "helper-fast"
        assert saved["model_presets"]["routing_profiles"]["default"]["chat"] == "main-chat"
        assert saved["tts"]["desktop_enabled"] is True
        assert saved["image_presets"]["presets"]["general"]["enabled"] is True
        assert saved["tool_loop"]["enabled"] is True


def test_onboarding_page_is_standalone_without_nav_entry():
    from admin.admin_server import app

    client = TestClient(app)
    res = client.get("/onboarding")
    assert res.status_code == 200
    assert "新用户快速配置问卷" in res.text

    index = (ROOT / "admin/static/index.html").read_text(encoding="utf-8")
    guide = (ROOT / "admin/static/pages/guide.html").read_text(encoding="utf-8")
    assert "/onboarding" not in index
    assert "onboarding.html" not in index
    assert "onboarding" not in guide

    workbench = (ROOT / "admin/static/pages/module-workbench.html").read_text(encoding="utf-8")
    assert 'data-action="enableAllInternalTools"' in workbench

    data_mgmt = (ROOT / "admin/static/pages/data-management.html").read_text(encoding="utf-8")
    assert 'id="memory-consolidation-incremental"' in data_mgmt
    assert 'id="memory-consolidation-rumination"' in data_mgmt
    assert 'id="memory-consolidation-rumination-wake"' in data_mgmt
