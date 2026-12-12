"""Local, enum-only diagnostics. Never submit a push or issue a real device credential."""
from collections import OrderedDict
from types import SimpleNamespace
import time

from cryptography.fernet import Fernet
import pytest
import yaml

from admin.routers import settings_relay
from core import config_loader, mobile_delivery_trace as trace, mobile_push_devices as devices, mobile_realtime
from tests.test_pk23b_relay_admin import HEADERS, ENV, act, backend, keys, panel  # noqa: F401

PATH = "/settings/relay/diagnostics"
LEGACY = "/settings/relay"


@pytest.fixture
def diag(panel, monkeypatch, tmp_path):
    path = tmp_path / "instance.yaml"
    path.write_text(yaml.safe_dump(panel.cfg), encoding="utf-8")
    monkeypatch.setattr(config_loader, "_CONFIG_PATH", path)
    for attr in ("_config", "_base_config", "_config_mtime", "_base_config_mtime"):
        monkeypatch.setattr(config_loader, attr, None)
    config_loader.reload_config()
    monkeypatch.setattr(trace, "_traces", OrderedDict())
    monkeypatch.setattr(mobile_realtime, "snapshot", lambda: {"enabled": True, "active_connections": 0})
    monkeypatch.delenv("PRESENCEKIT_FCM_PROJECT", raising=False)
    monkeypatch.delenv("PRESENCEKIT_FCM_REGISTRY_KEY", raising=False)
    panel.file = path
    return panel


@pytest.fixture
def legacy(diag, monkeypatch):
    monkeypatch.delenv(ENV)
    return diag


def summary(b):
    r = b.client.get(PATH, headers=HEADERS)
    assert r.status_code == 200
    assert "no-store" in r.headers["cache-control"]
    assert all(s not in r.text for s in (
        "id_hash", "events", "attempt", "topic", "token", "role-a", "legacy.example",
        "publisher", "private-", "installation_id", "credential", "at_ms", "owner",
    ))
    assert b.dns.await_count == 0
    return r.json()


def test_strict_admin_only_and_managed_state_without_secrets(diag):
    assert summary(diag)["relay"] == "empty"
    for credential in ("fixture-mobile", "fixture-desktop", "fixture-dev", "fixture-generic"):
        assert diag.client.get(PATH, headers={"Authorization": "Bearer " + credential}).status_code == 403
    act(diag, "prepare")
    act(diag, "save", **keys())
    assert summary(diag)["relay"] == "active"
    act(diag, "prepare")
    act(diag, "cancel")
    assert summary(diag)["relay"] == "active"
    assert diag.client.put(LEGACY, headers=HEADERS, json={"relay_token": ""}).status_code == 409
    act(diag, "revoke")
    assert summary(diag)["relay"] == "revoked"


@pytest.mark.parametrize("fields,state", [
    ({}, "empty"), ({"relay_base_url": "https://relay.invalid"}, "partial"),
    ({"relay_token": "private-value"}, "partial"), ({"relay_topic": "private-name"}, "partial"),
    ({"relay_base_url": "https://relay.invalid", "relay_topic": "private-name"}, "configured"),
])
def test_legacy_config_is_not_provider_health(legacy, fields, state):
    legacy.cfg.clear()
    legacy.cfg.update(fields)
    legacy.file.write_text(yaml.safe_dump(fields), encoding="utf-8")
    config_loader.reload_config()
    data = summary(legacy)
    assert data["source"] == "legacy" and data["relay"] == state
    assert data["connection"] == "disconnected"
    assert data["recent"]["queue"] == data["recent"]["display"] == "unknown"


def test_legacy_address_change_requires_explicit_key_disposition(legacy):
    original = legacy.file.read_bytes()
    body = {"relay_base_url": "https://new.invalid"}
    assert legacy.client.put(LEGACY, headers=HEADERS, json=body).status_code == 409
    assert original == legacy.file.read_bytes()
    assert legacy.client.put(LEGACY, headers=HEADERS, json={**body, "relay_token": ""}).status_code == 200
    assert config_loader.get_config()["relay_token"] == ""
    clear = {"relay_base_url": "", "relay_topic": "", "relay_token": ""}
    assert legacy.client.put(LEGACY, headers=HEADERS, json=clear).status_code == 200
    assert summary(legacy)["relay"] == "empty"


def test_scoped_registration_not_a_claim_of_online_or_display(legacy, monkeypatch):
    assert summary(legacy)["fcm"] == "empty"
    monkeypatch.setenv("PRESENCEKIT_FCM_PROJECT", "private-project")
    assert summary(legacy)["fcm"] == "partial"
    monkeypatch.setenv("PRESENCEKIT_FCM_REGISTRY_KEY", Fernet.generate_key().decode())
    row = {"owner_id": "owner", "char_id": "role-b", "seen_at": time.time(), "credential": "private-cred"}
    monkeypatch.setattr(devices, "_load", lambda: {"private-device": row})
    monkeypatch.setattr(devices, "find_by_hash", lambda key: SimpleNamespace(profiles={"mobile"}))
    assert summary(legacy)["registration"] == "missing"
    row.update(char_id="role-a", seen_at=0)
    assert summary(legacy)["registration"] == "expired"
    row.update(seen_at=time.time())
    data = summary(legacy)
    assert data["registration"] == "registered" and data["connection"] == "disconnected"
    monkeypatch.setattr(devices, "_load", lambda: (_ for _ in ()).throw(ValueError("private-value")))
    assert summary(legacy)["registration"] == "unknown"


def test_delivery_correlated_by_last_queue_not_last_event(legacy):
    trace.mark("private-old", "queued", at_ms=1)
    trace.mark("private-new", "queued", at_ms=2)
    trace.mark("private-new", "push_enqueued")
    trace.mark("private-new", "fcm_send_failed", outcome="private-error")
    trace.mark("private-old", "acked")
    recent = summary(legacy)["recent"]
    assert (recent["queue"], recent["channel"], recent["service"]) == ("queued", "fcm", "failed")
    assert recent["fetch"] == recent["ack"] == recent["display"] == "unknown"
    trace.mark("private-new", "fcm_server_accepted")
    assert summary(legacy)["recent"]["service"] == "mixed"
    trace.mark("private-new", "push_fetched")
    trace.mark("private-new", "acked")
    recent = summary(legacy)["recent"]
    assert (recent["fetch"], recent["ack"], recent["display"]) == ("device", "acked", "unknown")
    trace.mark("private-new", "queued")
    trace.mark("private-new", "publish_started")
    trace.mark("private-new", "publish_finished", outcome="ok")
    trace.mark("private-new", "poll_finished")
    recent = summary(legacy)["recent"]
    assert (recent["channel"], recent["service"], recent["fetch"]) == ("relay", "accepted", "poll")
    assert recent["ack"] == recent["display"] == "unknown"
