"""Admin v2 card 04: two ordinary public characters, temporary files and loopback-only HTTP."""
from __future__ import annotations

import json
import secrets
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from tests.fixtures.public_assets import TEST_CHAR_ID as A, TEST_PEER_CHAR_ID as B, install_public_character_cards

FLAGS = "/settings/feature-flags"
DREAM = "/dream/settings"
FLAG = "session_working_memory_anchor"
OWNER = "editor_fixture"
REFUSALS = {400, 409, 412, 422, 428}


@pytest.fixture
def editor(tmp_path, sandbox, monkeypatch):
    from admin import auth
    from admin.admin_server import app
    from admin.routers import settings_feature_flags, settings_misc
    from core import config_loader
    from core.dream import dream_settings

    install_public_character_cards(sandbox)
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({
        "scheduler": {"owner_id": OWNER}, "character": {"default": A},
        "session_working_memory": {"enabled": True, "anchor_enabled": True},
        "sticker": {"enabled": False},
    }), encoding="utf-8")

    def read():
        return yaml.safe_load(config.read_text(encoding="utf-8"))

    monkeypatch.setattr(config_loader, "_CONFIG_PATH", config)
    for key in ("_config", "_config_mtime", "_base_config", "_base_config_mtime"):
        monkeypatch.setattr(config_loader, key, None)
    config_loader.reload_config()
    for router in (settings_feature_flags, settings_misc):
        monkeypatch.setattr(router, "CONFIG_FILE", config, raising=False)
    monkeypatch.setattr(settings_feature_flags, "get_config", read)
    credential = secrets.token_hex(24)
    monkeypatch.setattr(auth, "resolve_token", lambda value:
                        auth.TokenInfo("fixture", frozenset({"admin", "activity", "memory.read", "state.read"}))
                        if value == credential else None)

    def activate(char):
        sandbox.active_prompt_assets().write_text(json.dumps({
            "active_character": char, "enabled_lorebooks": [], "enabled_jailbreaks": [],
        }), encoding="utf-8")

    activate(A)
    for char in (A, B):
        data = dream_settings.load(OWNER, char_id=char)
        data["scenario_injection_mode"] = "strict_stage"
        dream_settings.save(OWNER, data, char_id=char)

    with TestClient(app) as client:
        client.headers["Authorization"] = "Bearer " + credential
        yield SimpleNamespace(client=client, read=read, activate=activate)


def _dreams():
    from core.dream.dream_settings import load
    return tuple(load(OWNER, char_id=c)["scenario_injection_mode"] for c in (A, B))


def _flags(editor):
    from core.memory.session_working_memory import session_working_memory_settings
    data = editor.read()
    return tuple(session_working_memory_settings(data, char_id=c)["anchor_enabled"] for c in (A, B, None))


@pytest.mark.parametrize("path", [FLAGS, DREAM])
def test_conflicting_editor_id_is_not_a_valid_save(editor, path):
    client = editor.client
    original = editor.read()
    before = _dreams()
    assert client.get(path, params={"char_id": A}).status_code == 200
    if path == FLAGS:
        response = client.put(path, params={"char_id": A}, json={"char_id": B, "flags": {FLAG: False}})
    else:
        response = client.patch(path, params={"char_id": A},
                                json={"char_id": B, "scenario_injection_mode": "full_script"})
    assert (_dreams(), _flags(editor), response.status_code in REFUSALS) == (before, (True, True, True), True)
    assert editor.read() == original


@pytest.mark.parametrize("path", [FLAGS, DREAM])
def test_query_bound_form_never_falls_back_to_global_or_live_role(editor, path):
    client = editor.client
    query = {"char_id": A}
    original = editor.read()
    assert client.get(path, params=query).status_code == 200
    editor.activate(B)
    if path == FLAGS:
        response = client.put(path, params=query, json={"flags": {FLAG: False}})
    else:
        response = client.patch(path, params=query, json={"scenario_injection_mode": "full_script"})
    assert response.status_code in REFUSALS | {200}
    changed = response.status_code == 200
    assert _flags(editor) == (not (changed and path == FLAGS), True, True)
    assert _dreams() == (("full_script" if changed and path == DREAM else "strict_stage"), "strict_stage")
    if not changed:
        assert editor.read() == original


def test_legacy_unbound_dream_save_does_not_follow_a_switch(editor):
    client = editor.client
    assert client.get(DREAM).json()["scenario_injection_mode"] == "strict_stage"
    editor.activate(B)
    response = client.patch(DREAM, json={"scenario_injection_mode": "full_script"})
    assert response.status_code in REFUSALS | {200}
    assert _dreams() == (("full_script" if response.status_code == 200 else "strict_stage"), "strict_stage")


@pytest.mark.parametrize("kind", ["short-term", "all"])
def test_legacy_clear_must_not_target_another_card(editor, monkeypatch, kind):
    from core.memory import short_term, user_profile
    calls = []

    def record(uid, *, char_id):
        calls.append(char_id)

    # Never perform cleanup, even in a test profile.
    monkeypatch.setattr(short_term, "clear", record)
    monkeypatch.setattr(user_profile, "clear", record)
    profile = f"/users/{OWNER}/profile"
    history = f"/memory/{OWNER}/short-term"
    shown = editor.client.get(history if kind == "short-term" else profile)
    assert shown.status_code == 200 and shown.json()["char_id"] == A
    editor.activate(B)
    outcome = editor.client.delete(history if kind == "short-term" else f"/users/{OWNER}/memory")
    assert outcome.status_code in REFUSALS | {200}
    assert calls == ([] if outcome.status_code in REFUSALS else [A] * (1 if kind == "short-term" else 2))


def test_explicit_editor_matches_persisted_state_and_pk24_effective_values(editor):
    editor.activate(B)
    assert editor.client.put(FLAGS, json={"char_id": A, "flags": {FLAG: False}}).status_code == 200
    assert _flags(editor) == (False, True, True)
    assert editor.client.get(FLAGS, params={"char_id": A}).json()["flags"][FLAG]["enabled"] is False
    assert editor.client.get(FLAGS, params={"char_id": B}).json()["flags"][FLAG]["enabled"] is True
    assert editor.client.patch(DREAM, json={"char_id": A, "scenario_injection_mode": "full_script"}).status_code == 200
    assert _dreams() == ("full_script", "strict_stage")


def test_legacy_profile_reset_must_not_follow_a_role_change(editor, monkeypatch):
    from core.memory import user_profile, temporal_facts
    calls = []
    monkeypatch.setattr(user_profile, "save", lambda uid, data, *, char_id: calls.append(char_id))
    monkeypatch.setattr(temporal_facts, "record", lambda *args, **kwargs: None)
    path = f"/users/{OWNER}/profile"
    assert editor.client.get(path).json()["char_id"] == A
    editor.activate(B)
    reset = {
        "name": None, "location": None, "pets": None,
        "interests": None, "occupation": None, "important_facts": [],
    }
    assert editor.client.put(path, params={"char_id": A}, json=reset).status_code == 428
    assert calls == []
    response = editor.client.put(path, json=reset)
    assert response.status_code in REFUSALS | {200}
    assert calls == ([] if response.status_code in REFUSALS else [A])


@pytest.mark.parametrize("path", [FLAGS, DREAM])
def test_editor_cannot_overwrite_a_newer_revision(editor, path):
    """Two editors read the same A. The later stale save cannot undo the first."""
    client = editor.client
    query = {"char_id": A}
    read = client.get(path, params=query)
    assert read.status_code == 200
    headers = {"If-Match": read.headers["etag"]} if "etag" in read.headers else {}
    if path == FLAGS:
        submit = client.put
        first, stale = {"flags": {FLAG: False}}, {"flags": {FLAG: True}}
    else:
        submit = client.patch
        first, stale = {"scenario_injection_mode": "full_script"}, {"scenario_injection_mode": "strict_stage"}
    assert submit(path, params=query, headers=headers, json={**query, **first}).status_code == 200
    expected = editor.read(), _dreams(), _flags(editor)
    retry = submit(path, params=query, headers=headers, json={**query, **stale})
    assert (editor.read(), _dreams(), _flags(editor)) == expected
    assert retry.status_code in REFUSALS


@pytest.mark.parametrize("path", [FLAGS, DREAM])
def test_other_instance_and_other_role_revisions_cannot_write(editor, path, monkeypatch):
    from admin import editor_binding
    query = {"char_id": A}
    client = editor.client
    submit = client.put if path == FLAGS else client.patch
    body = {"flags": {FLAG: False}} if path == FLAGS else {"scenario_injection_mode": "full_script"}
    tag = client.get(path, params=query).headers["ETag"]
    previous = editor.read(), _dreams()
    headers = {"If-Match": tag}
    assert submit(path, headers=headers, json={**body, "char_id": B}).status_code == 412
    monkeypatch.setattr(editor_binding, "_INSTANCE", secrets.token_bytes(32))
    assert submit(path, headers=headers, json={**body, "char_id": A}).status_code == 412
    assert (editor.read(), _dreams()) == previous


def test_effective_state_projects_editor_and_keeps_live_default(editor, monkeypatch):
    from core.control_center import effective_state
    monkeypatch.setattr(effective_state, "build_global_effective_state",
                        lambda uid, cid: {"char_id": cid})
    path = "/admin/control-center/effective-state"
    editor.activate(B)
    assert editor.client.get(path, params={"char_id": A}).json()["char_id"] == A
    assert editor.client.get(path).json()["char_id"] == B
    assert editor.client.get(path, params={"char_id": "missing_fixture"}).status_code == 422


def test_cleanup_needs_matching_role_and_both_revisions_without_touching_data(editor, monkeypatch):
    from core.memory import short_term, user_profile
    calls = []
    for module in (short_term, user_profile):
        monkeypatch.setattr(module, "clear", lambda uid, *, char_id: calls.append(char_id))
    client = editor.client
    query = {"char_id": A}
    path, history = f"/users/{OWNER}/memory", f"/memory/{OWNER}/short-term"
    profile_tag = client.get(f"/users/{OWNER}/profile", params=query).headers["ETag"]
    history_tag = client.get(history, params=query).headers["ETag"]
    editor.activate(B)
    assert client.delete(path, params=query, headers={"If-Match": profile_tag}).status_code == 428
    assert client.delete(history, params={"char_id": B}, headers={"If-Match": history_tag}).status_code == 412
    assert calls == []
    assert client.delete(history, params=query, headers={"If-Match": history_tag}).status_code == 200
    assert calls == [A]
    headers = {"If-Match": profile_tag, "X-Presence-History-Match": history_tag}
    assert client.delete(path, params=query, headers=headers).status_code == 200
    assert calls == [A, A, A]
    monkeypatch.setattr(short_term, "load", lambda *args, **kwargs: [{"content": "changed"}])
    assert client.delete(path, params=query, headers=headers).status_code == 412
    assert calls == [A, A, A]


def test_role_bound_flag_form_missing_target_cannot_change_global(editor):
    client = editor.client
    tag = client.get(FLAGS, params={"char_id": A}).headers["ETag"]
    response = client.put(FLAGS, headers={"If-Match": tag}, json={"flags": {FLAG: False}})
    assert response.status_code == 412
    assert _flags(editor) == (True, True, True)
    assert client.put(FLAGS, json={"clear_overrides": [FLAG]}).status_code == 422
