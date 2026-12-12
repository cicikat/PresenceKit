"""P0-05: actual settings API + isolated instance YAML + next runtime decision."""
from __future__ import annotations

import pytest
import yaml

from admin import token_registry
from admin.routers.settings_feature_flags import FLAGS
from core import config_loader
from core.agent_runtime import commitments, goal_loop, self_wake
from core.feature_flag_scope import CONSUMER_WIRED, FLAG_SCOPE
from core.memory.session_working_memory import session_working_memory_settings
from core.scheduler.triggers import private_exchange
from core.tools.studio_space_tools import _spaces_enabled
from tests.fixtures.public_assets import (
    TEST_CHAR_ID as A, TEST_PEER_CHAR_ID as B, install_public_character_cards,
)
from tests.test_admin_persistence_receipts import admin_client  # noqa: F401

PATH = "/settings/feature-flags"
OWNER = "synthetic_owner"
CONSUMERS = {
    "self_wakeup": self_wake.self_wakeup_enabled,
    "studio_spaces": _spaces_enabled,
    "goal_loop": goal_loop.goal_loop_enabled,
    "long_term_commitments": lambda role: commitments.enabled(OWNER, role),
    "session_working_memory": lambda role: session_working_memory_settings(char_id=role)["enabled"],
    "session_working_memory_anchor": lambda role: session_working_memory_settings(char_id=role)["anchor_enabled"],
}
SCOPED = {name for name in FLAGS if FLAG_SCOPE[name]["scope"] == "character"}
DORMANT = sorted(SCOPED - CONSUMER_WIRED)


def _seed(sandbox, *, global_value, legacy=False):
    install_public_character_cards(sandbox)
    cfg = {"admin": {"unified_owner_auth": False},
           "scheduler": {"owner_id": OWNER, "enabled": False}}
    for name in SCOPED:
        section, key, _ = FLAGS[name]
        block = cfg
        for part in section.split("."):
            block = block.setdefault(part, {})
        block[key] = global_value
    if legacy:
        cfg["feature_flag_overrides_version"] = 1
        cfg["feature_flag_overrides"] = {A: dict.fromkeys(DORMANT, not global_value)}
    path = config_loader.get_config_path()
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    return path


def _read(client, char=None):
    result = client.get(PATH, params={"char_id": char} if char else {})
    assert result.status_code == 200
    return result.json()["flags"]


def _consumed(role):
    return {key: read(role) for key, read in CONSUMERS.items()}


@pytest.mark.parametrize("default", [False, True])
def test_wired_flags_follow_actual_target_and_restore(admin_client, sandbox, default):
    assert set(CONSUMERS) == CONSUMER_WIRED
    assert CONSUMER_WIRED <= SCOPED
    path = _seed(sandbox, global_value=default)
    global_values = dict.fromkeys(CONSUMERS, default)
    changed = dict.fromkeys(CONSUMERS, not default)
    assert _consumed(A) == _consumed(B) == global_values
    response = admin_client.put(PATH, json={"char_id": A, "flags": changed})
    assert response.status_code == 200
    assert yaml.safe_load(path.read_text("utf-8"))["feature_flag_overrides"] == {A: changed}
    assert _consumed(A) == changed
    assert _consumed(B) == global_values
    assert not commitments.enabled("another_owner", A)
    for role, values in [(A, changed), (B, global_values), (None, global_values)]:
        view = _read(admin_client, role)
        assert {k: view[k]["enabled"] for k in CONSUMERS} == values
        assert all(view[k]["consumer_wired"] for k in CONSUMERS)
    response = admin_client.put(PATH, json={"char_id": A, "clear_overrides": list(changed)})
    assert response.status_code == 200
    assert _consumed(A) == _consumed(B) == global_values
    assert not yaml.safe_load(path.read_text("utf-8")).get("feature_flag_overrides", {}).get(A)


@pytest.mark.parametrize("name", DORMANT)
def test_unwired_new_override_rejected_without_mutation(admin_client, sandbox, name):
    path = _seed(sandbox, global_value=False)
    before = path.read_bytes()
    response = admin_client.put(PATH, json={"char_id": A, "flags": {name: True}})
    assert (response.status_code, path.read_bytes() == before) in {(409, True), (422, True)}


@pytest.mark.parametrize("default", [False, True])
def test_old_unwired_values_remain_visible_but_dormant_and_clearable(admin_client, sandbox, default):
    path = _seed(sandbox, global_value=default, legacy=True)
    before = path.read_bytes()
    role, peer, global_rows = (_read(admin_client, char) for char in (A, B, None))
    assert path.read_bytes() == before
    for name in DORMANT:
        assert role[name]["override_value"] is not default
        assert peer[name]["override_value"] is None
        assert peer[name]["enabled"] == global_rows[name]["enabled"] == default
    actual = private_exchange._cfg()["enabled"]
    assert actual is default
    result = admin_client.put(PATH, json={"char_id": A, "clear_overrides": DORMANT})
    assert result.status_code == 200
    assert not yaml.safe_load(path.read_text("utf-8")).get("feature_flag_overrides", {}).get(A)
    assert private_exchange._cfg()["enabled"] is default
    restored = _read(admin_client, A)
    assert all(restored[name]["override_value"] is None for name in DORMANT)
    wrong = [name for name in DORMANT if role[name]["enabled"] != default
             or role[name]["apply_mode"] == "hot_reload"]
    assert not wrong, f"Unwired overrides presented as active: {wrong}"


def test_denied_scope_cannot_change_or_clear_any_role_flag(admin_client, sandbox):
    path = _seed(sandbox, global_value=False, legacy=True)
    before = path.read_bytes()
    read_only = token_registry.create_token("auditor", scopes=["state.read"])
    headers = {"Authorization": "Bearer " + read_only}
    for body in ({"flags": dict.fromkeys(SCOPED, True)}, {"clear_overrides": sorted(SCOPED)}):
        r = admin_client.put(PATH, json={"char_id": A, **body}, headers=headers)
        assert r.status_code == 403
        assert path.read_bytes() == before
