import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from admin.routers import settings_llm_presets as api
from core import model_registry


def test_shared_profile_selection(monkeypatch):
    config = {"model_presets": {
        "active_routing": "main",
        "default_preset": "small",
        "presets": {
            "large": {"model": "A", "api_key": "private"},
            "small": {"model": "B", "base_url": "private"},
        },
        "routing_profiles": {"main": {"chat": "large"}, "lite": {"intent": "small"}},
    }}
    monkeypatch.setattr(model_registry, "get_config", lambda: config)
    monkeypatch.setattr(api, "read_config_file", lambda _: config)
    persist = AsyncMock()
    monkeypatch.setattr(api, "_persist_model_presets", persist)
    result = asyncio.run(api.get_desktop_model_routing())
    assert result["active_routing"] == "main"
    assert "private" not in str(result)
    assert [(p["name"], p["model"]) for p in result["profiles"]] == [
        ("main", "A"), ("lite", "B")
    ]
    with pytest.raises(HTTPException) as error:
        asyncio.run(api.set_desktop_model_routing(api.ActiveRoutingUpdate(active_routing="gone")))
    assert error.value.status_code == 422
    persist.assert_not_awaited()
    asyncio.run(api.set_desktop_model_routing(api.ActiveRoutingUpdate(active_routing="lite")))
    persist.assert_awaited_once_with(config)
    assert asyncio.run(api.get_desktop_model_routing())["active_routing"] == "lite"
    assert model_registry.resolve_category_info("chat")["model"] == "B"
