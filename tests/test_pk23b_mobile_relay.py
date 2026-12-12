"""PK-23B, real FastAPI + bearer registry and grants; no live DNS, relay or customer data."""
import asyncio
from dataclasses import replace
import json
import logging
import socket
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from admin import auth, token_registry
from admin.routers import chat, mobile
from channels import managed_relay, relay_publisher
from channels.mobile import MobileChannel
from core import mobile_relay as relay, session_scope
from tests.test_relay_publisher import _wait_for_publish_tasks


PATH = "/mobile/relay/config"
OFF = {"mode": "disabled", "relay": None}
ORIGIN = "https://push.example.org"
READER = "fake-reader-only-for-tests"
PUBLISHER = "fake-publisher-only-for-tests"


@pytest.fixture
def backend(sandbox, monkeypatch, tmp_path, enabled_client_channels):
    app = FastAPI()
    app.include_router(chat.router)
    app.include_router(mobile.router)
    monkeypatch.setattr(token_registry, "_records", None)
    monkeypatch.setattr(token_registry, "_mtime", None)
    monkeypatch.setattr(auth, "get_admin_secret", lambda: "test-admin")
    monkeypatch.setattr(auth, "unified_owner_auth_enabled", lambda: True)
    token_registry._write_raw([{
        "label": label, "hash": token_registry.hash_token("fixture-" + label), "scopes": scopes
    } for label, scopes in (
        ("mobile", ["profile:mobile"]), ("other", ["profile:mobile"]), ("desktop", ["profile:desktop"]),
        ("generic", ["chat"]), ("multi", ["profile:mobile", "profile:desktop"]),
        ("dev", ["profile:mobile", "development.run"]))])
    cfg = {"scheduler": {"owner_id": "owner"}, "relay_token": "legacy-publisher-secret",
           "relay_base_url": "https://legacy.example.org", "relay_topic": "never-fallback"}
    monkeypatch.setattr(relay, "get_config", lambda: cfg)
    monkeypatch.setattr(relay_publisher, "get_config", lambda: cfg)
    monkeypatch.setattr(session_scope, "_owner_id", lambda: cfg["scheduler"]["owner_id"])
    monkeypatch.setattr(session_scope, "_validate_character", lambda name: name)
    monkeypatch.setattr(session_scope, "_SESSIONS", {})
    monkeypatch.setattr(session_scope, "_TRACE", [])
    grant = session_scope.create_session(token_label="mobile", char_id="role-a")
    headers = {"Authorization": "Bearer fixture-mobile", "X-Presence-Session": grant.session_id}
    path = tmp_path / "scoped.json"
    monkeypatch.setenv(relay.FILE_ENV, str(path))
    monkeypatch.setenv(relay.INSTANCE_ENV, "instance-a")
    seed = "a1" * 32
    doc = {"instance_id": "instance-a", "owner_id": "owner", "char_id": "role-a",
           "base_url": ORIGIN + ":443/", "topic_seed": seed, "read_token": READER,
           "publish_token": PUBLISHER, "expires_at": int(time.time()) + 3 * 86400}

    def write(**changes):
        path.write_text(json.dumps({**doc, **changes}), encoding="utf-8")
        path.chmod(0o600)
    write()
    dns = AsyncMock(return_value=[(socket.AF_INET, 1, 6, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", dns)
    with TestClient(app, base_url="https://api.example.org", headers=headers) as client:
        yield SimpleNamespace(client=client, headers=headers, cfg=cfg, grant=grant,
                              path=path, write=write, dns=dns, seed=seed)


def test_bearer_scope_grant_and_no_secrets_in_errors(backend, caplog):
    caplog.set_level(logging.DEBUG)
    b = backend
    for credential, status in [("bad", 401), ("test-admin", 403), ("fixture-desktop", 403),
                               ("fixture-other", 403), ("fixture-generic", 403),
                               ("fixture-dev", 403), ("fixture-multi", 403)]:
        result = b.client.get(PATH, headers={"Authorization": "Bearer " + credential})
        assert result.status_code == status
        assert all(t not in result.text for t in (READER, PUBLISHER, "role-a", b.seed))
    for session, status in [("invalid", 404), ("", 422)]:
        assert b.client.get(PATH, headers={"X-Presence-Session": session}).status_code == status
    b.cfg["scheduler"]["owner_id"] = "changed"
    assert b.client.get(PATH).status_code == 403
    b.cfg["scheduler"]["owner_id"] = "owner"
    session_scope._SESSIONS[b.grant.session_id] = replace(b.grant, expires_at=1)
    assert b.client.get(PATH).status_code == 404
    assert b.dns.await_count == 0
    assert all(t not in caplog.text for t in (READER, PUBLISHER, "fixture-mobile", b.seed))


def test_bootstrap_origin_binding_rotation_revoke_and_lease(backend, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    b = backend
    first = b.client.get(PATH, params={"owner": "other", "char_id": "role-b", "base_url": "https://invalid.org"})
    assert first.status_code == 200
    assert "no-store" in first.headers["cache-control"] and "Authorization" in first.headers["vary"]
    old = relay.topic_for(b.seed, "instance-a", "owner", "role-a")
    assert first.json() == {"mode": "managed", "relay": {
        "base_url": ORIGIN, "topic": old, "token": READER, "expires_at": int(b.grant.expires_at)}}
    assert not any(item in first.text for item in (PUBLISHER, b.seed, "legacy-publisher-secret", "role-a"))
    assert all(t not in caplog.text for t in (READER, PUBLISHER, old, b.seed))
    assert b.client.get("http://api.example.org" + PATH).json() == OFF
    second = session_scope.create_session(token_label="mobile", char_id="role-b")
    assert b.client.get(PATH, headers={"X-Presence-Session": second.session_id}).json() == OFF
    assert len({old, relay.topic_for(b.seed, "instance-b", "owner", "role-a"),
                relay.topic_for(b.seed, "instance-a", "owner", "role-b"),
                relay.topic_for(b.seed, "instance-a", "other", "role-a")}) == 4
    monkeypatch.setenv(relay.INSTANCE_ENV, "instance-b")
    assert b.client.get(PATH).json() == OFF
    monkeypatch.setenv(relay.INSTANCE_ENV, "instance-a")
    end = int(time.time()) + 60
    b.write(topic_seed="b3"*32, read_token="new-subscription-secret", expires_at=end, base_url=ORIGIN+":8443")
    renewed = b.client.get(PATH).json()["relay"]
    assert renewed["topic"] != old and renewed["token"] != READER and renewed["expires_at"] == end
    assert renewed["base_url"] == ORIGIN + ":8443"
    b.write(expires_at=int(time.time()))
    assert b.client.get(PATH).json() == OFF
    b.path.write_text("{}", encoding="utf-8")
    assert b.client.get(PATH).json() == OFF
    b.path.unlink()
    assert b.client.get(PATH).json() == OFF
    monkeypatch.delenv(relay.FILE_ENV)
    assert b.client.get(PATH).json() == {"mode": "legacy", "relay": None}


def test_bad_origins_credentials_and_mixed_dns_are_not_delivered(backend):
    b = backend
    for origin in ("http://10.0.0.3", "https://127.0.0.1", "https://[::1]", "https://x.local",
                   "https://x.lan", "https://name:pass@push.example.org", ORIGIN + "?bad",
                   ORIGIN + "/path", ORIGIN + "#", ORIGIN + ":65536", ORIGIN + "\\@other.org"):
        b.write(base_url=origin)
        assert b.client.get(PATH).json() == OFF
    for token in ("", "abc", READER + "\n", PUBLISHER, "legacy-publisher-secret", "x"*513):
        b.write(read_token=token)
        assert b.client.get(PATH).json() == OFF
    monkey_admin = "synthetic-admin-secret-for-relay-test"
    token_registry._write_raw([{
        "label": "mobile", "hash": token_registry.hash_token("fixture-mobile"), "scopes": ["profile:mobile"]
    }, {
        "label": "administrator", "hash": token_registry.hash_token(monkey_admin), "scopes": ["admin"]
    }])
    b.write(read_token=monkey_admin)
    assert b.client.get(PATH).json() == OFF
    assert b.dns.await_count == 0
    b.write()
    b.dns.return_value.append((socket.AF_INET, 1, 6, "", ("10.0.0.5", 443)))
    assert b.client.get(PATH).json() == OFF
    b.dns.side_effect = socket.gaierror("private provider details")
    assert b.client.get(PATH).json() == OFF


@pytest.mark.asyncio
async def test_persistence_signal_only_and_no_other_scope_fallback(backend, sandbox, monkeypatch, caplog):
    channel = MobileChannel()
    caplog.set_level(logging.INFO)
    calls = []

    class FakeResponse:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    def post(session, url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    monkeypatch.setattr(managed_relay.aiohttp.ClientSession, "post", post)
    legacy = AsyncMock()
    monkeypatch.setattr(httpx.AsyncClient, "post", legacy)
    b = backend
    for idx, (owner, char) in enumerate([("owner", "role-a"), ("other", "role-a"), ("owner", "role-b"), ("owner", None)]):
        await channel.send("private message", owner, msg_id=f"turn-{idx}", char_id=char)
    await _wait_for_publish_tasks(relay_publisher)
    assert len(calls) == 1
    url, request = calls[0]
    assert url == ORIGIN + "/" + b.client.get(PATH).json()["relay"]["topic"]
    assert request["allow_redirects"] is False
    assert request["headers"] == {"Authorization": "Bearer " + PUBLISHER}
    assert set(request["json"]) == {"id", "seq", "user_id", "timestamp", "signal"}
    assert request["json"]["id"] == "turn-0" and request["json"]["signal"] == "new_message"
    assert all(k not in str(request["json"]) + url + caplog.text for k in (PUBLISHER, READER, "private message"))
    b.write(expires_at=1)
    await channel.send("still queued", "owner", char_id="role-a", msg_id="turn-4")
    await _wait_for_publish_tasks(relay_publisher)
    assert len(calls) == 1 and not legacy.await_count
    assert len(json.loads(sandbox.mobile_queue().read_text(encoding="utf-8"))) == 5


@pytest.mark.asyncio
async def test_no_send_after_queued_rotation_or_dns_revocation(backend, monkeypatch):
    b = backend
    lease = relay.resolve("owner", "role-a")
    assert lease and READER not in repr(lease) and PUBLISHER not in repr(lease)
    post = AsyncMock(return_value=200)
    monkeypatch.setattr(managed_relay, "post", post)
    item = {"user_id": "owner", "char_id": "role-a"}
    b.write(topic_seed="98"*32)
    assert await managed_relay.send(lease, item, {}, 1) == 403
    b.write()
    b.dns.return_value = [(socket.AF_INET, 1, 6, "", ("169.254.169.254", 443))]
    assert await managed_relay.send(lease, item, {}, 1) == 403
    assert not post.await_count


def test_real_session_route_dns_rotation_and_credential_revocation(backend):
    b = backend
    issued = b.client.post("/v1/sessions", json={"char_id": "role-a", "domain": "reality"})
    assert issued.status_code == 201
    scope = issued.json()
    assert (scope["owner_id"], scope["char_id"], scope["domain"]) == ("owner", "role-a", "reality")
    headers = {"X-Presence-Session": scope["session_id"]}
    assert b.client.get(PATH, headers=headers).json()["mode"] == "managed"
    assert b.client.get("http://api.example.org" + PATH,
                        headers={**headers, "X-Forwarded-Proto": "https"}).json() == OFF
    addresses = b.dns.return_value

    def rotate(*args, **kwargs):
        b.write(read_token="rotated-subscription-token")
        return addresses

    b.dns.side_effect = rotate
    assert b.client.get(PATH, headers=headers).json() == OFF

    def revoke(*args, **kwargs):
        token_registry._write_raw([])
        return addresses

    b.dns.side_effect = revoke
    assert b.client.get(PATH, headers=headers).json() == OFF
    assert b.client.get(PATH, headers=headers).status_code == 401


@pytest.mark.asyncio
async def test_resolver_sticks_to_verified_address_and_refuses_another_host():
    r = managed_relay._Resolver("push.example.org", ["8.8.8.8"])
    answer, = await r.resolve("push.example.org", 443)
    assert answer["host"] == "8.8.8.8" and answer["hostname"] == "push.example.org"
    with pytest.raises(OSError):
        await r.resolve("other.example.org", 443)
