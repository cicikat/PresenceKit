"""Real admin writes → same-process mobile bootstrap and publisher credentials."""
import json
import time
from pathlib import Path

import pytest

from admin.routers import settings_relay
from core import character_context, mobile_relay
from tests.test_pk23b_mobile_relay import (
    OFF, ORIGIN, PATH, PUBLISHER, READER, backend,  # noqa: F401
)

API = "/settings/relay/mobile"
HEADERS = {"Authorization": "Bearer test-admin", "Origin": "https://api.example.org"}
ENV = "PRESENCEKIT_MOBILE_RELAY_ADMIN_DIR"


@pytest.fixture
def panel(backend, monkeypatch, tmp_path):
    directory = tmp_path / "private-relay"
    directory.mkdir(mode=0o700)
    monkeypatch.delenv(mobile_relay.FILE_ENV)
    monkeypatch.setenv(ENV, str(directory))
    monkeypatch.setattr(character_context, "configured_character_id", lambda: "role-a")
    backend.client.app.include_router(settings_relay.router)
    backend.directory = directory
    return backend


def status(b):
    r = b.client.get(API, headers=HEADERS)
    assert r.status_code == 200, r.text
    assert "no-store" in r.headers["cache-control"]
    assert all(key not in r.text for key in (READER, PUBLISHER, "topic_seed", "publish_token", "read_token"))
    return r.json()


def act(b, action, expected=200, **fields):
    rev = fields.pop("version", None) or status(b)["version"]
    r = b.client.put(API, headers=HEADERS, json={"action": action, "version": rev, **fields})
    assert r.status_code == expected, r.text
    assert all(key not in r.text for key in (READER, PUBLISHER, "topic_seed", "publish_token", "read_token"))
    return r.json()


def keys(**overrides):
    return dict(dict(base_url=ORIGIN, read_token=READER, publish_token=PUBLISHER,
                     expires_at=int(time.time()) + 3600), **overrides)


def test_admin_to_mobile_and_rotation(panel, caplog):
    b = panel
    assert status(b)["state"] == "empty"
    draft = act(b, "prepare")
    assert b.client.get(PATH).json() == OFF
    live = act(b, "save", **keys())
    assert live["topic"] == draft["pending_topic"]
    assert live["state"] == "active" and not b.dns.await_count
    lease = b.client.get(PATH).json()["relay"]
    assert lease["topic"] == live["topic"] and lease["token"] == READER
    assert mobile_relay.resolve("owner", "role-a").publish_token == PUBLISHER
    assert mobile_relay.resolve("owner", "role-b") is None
    act(b, "renew", expires_at=int(time.time()) + 7200)
    assert b.client.get(PATH).json()["relay"]["token"] == READER
    pending = act(b, "prepare")
    assert pending["pending_topic"] != live["topic"]
    assert b.client.get(PATH).json()["relay"]["topic"] == live["topic"]
    act(b, "save", 422, **keys())
    rotated = act(b, "save", **keys(read_token=READER+"-2", publish_token=PUBLISHER+"-2"))
    assert rotated["topic"] == pending["pending_topic"]
    assert b.client.get(PATH).json()["relay"]["token"] == READER+"-2"
    assert act(b, "revoke")["state"] == "revoked"
    assert b.client.get(PATH).json() == OFF
    for path in b.directory.glob("*.json"):
        assert all(key not in path.read_text() for key in (READER, PUBLISHER, "topic_seed"))
    assert READER not in caplog.text and PUBLISHER not in caplog.text


def test_admin_scope_and_transport(panel):
    b = panel
    for credential in ("fixture-mobile", "fixture-desktop", "fixture-generic", "fixture-dev"):
        headers = {**HEADERS, "Authorization": "Bearer " + credential}
        assert b.client.get(API, headers=headers).status_code == 403
        assert b.client.put(API, headers=headers, json={}).status_code == 403
    for origin in ("", "https://foreign.example.org"):
        assert b.client.put(API, headers={**HEADERS, "Origin": origin}, json={}).status_code == 403
    assert b.client.get("http://api.example.org"+API, headers=HEADERS).status_code == 403
    assert not list(b.directory.iterdir())

def test_managed_relay_diagnostics_keeps_admin_scope_and_secure_origin(panel):
    path = "/settings/relay/diagnostics"
    good = panel.client.get(path, headers=HEADERS)
    assert good.status_code == 200, good.text
    assert good.json()["relay"] == "empty"
    assert good.headers["cache-control"] == "no-store"
    mobile = {**HEADERS, "Authorization": "Bearer fixture-mobile"}
    foreign = {**HEADERS, "Origin": "https://foreign.example.org"}
    assert panel.client.get(path, headers=mobile).status_code == 403
    assert panel.client.get(path, headers=foreign).status_code == 403
    assert panel.client.get("http://api.example.org" + path, headers=HEADERS).status_code == 403


def test_stale_role_version_and_operator_precedence(panel, monkeypatch):
    b = panel
    initial = status(b)
    pending = act(b, "prepare")
    act(b, "save", 409, version=initial["version"], **keys())
    with monkeypatch.context() as m:
        m.setattr(character_context, "configured_character_id", lambda: "role-b")
        assert "pending_topic" not in status(b)
        act(b, "save", 409, version=pending["version"], **keys())
    live = act(b, "save", **keys())
    with monkeypatch.context() as m:
        m.setattr(character_context, "configured_character_id", lambda: "role-b")
        assert status(b)["state"] == "different_scope"
        assert live["topic"] not in json.dumps(status(b))
        act(b, "revoke", 409, version=live["version"])
    with monkeypatch.context() as m:
        m.setenv(mobile_relay.FILE_ENV, str(b.path))
        operator = status(b)
        assert operator["source"] == "operator" and not operator["editable"]
        assert operator["topic"] != live["topic"]
        act(b, "revoke", 409, version=live["version"])
        m.setenv(mobile_relay.FILE_ENV, "")
        assert status(b)["state"] == "invalid"
        assert b.client.get(PATH).json() == OFF
    assert status(b)["topic"] == live["topic"]
    monkeypatch.delenv(ENV)
    assert status(b)["source"] == "legacy" and not status(b)["editable"]
    act(b, "save", 409, version=live["version"], **keys())
    assert b.client.get(PATH).json() == {"mode": "legacy", "relay": None}


def test_no_probe_no_credential_echo_or_reuse(panel, caplog):
    b = panel
    draft = act(b, "prepare")
    for patch in ({"base_url": "https://127.0.0.1"}, {"base_url": "http://push.example.org"},
                  {"base_url": "https://push.example.org/?key=" + READER}, {"base_url": "https://push.internal"},
                  {"read_token": "***"}, {"read_token": ""}, {"read_token": PUBLISHER},
                  {"publish_token": b.cfg["relay_token"]}, {"read_token": "emt_fixture-mobile-reserved"},
                  {"expires_at": True}, {"expires_at": 0}, {"expires_at": "2099"},
                  {"publish_token": "prefix***suffix"}, {"owner_id": "override"}, {"path": "override"},
                  {"char_id": "role-b"}, {"topic_seed": "a0" * 32}, {"read_token": {"nested": READER}}):
        act(b, "save", 422, **keys(**patch))
    for raw in (b'{"x":"'+READER.encode(), b"x" * 5000, b"null", b'["bad"]'):
        r = b.client.put(API, headers={**HEADERS, "Content-Type": "application/json"}, content=raw)
        assert r.status_code == 422 and READER not in r.text
    assert status(b)["version"] == draft["version"]
    assert not b.dns.await_count
    assert READER not in caplog.text and PUBLISHER not in caplog.text


def test_reserved_auth_token_and_update_error(panel, monkeypatch, caplog):
    b = panel
    act(b, "prepare")
    with monkeypatch.context() as m:
        m.setattr("admin.auth.get_admin_secret", lambda: "admin-long-credential")
        m.setitem(HEADERS, "Authorization", "Bearer admin-long-credential")
        act(b, "save", 422, **keys(publish_token="admin-long-credential"))
    live = act(b, "save", **keys())
    act(b, "renew", 422, **keys(base_url="https://new.example.org"))
    act(b, "prepare")

    def failure(*args):
        raise OSError("private-path-" + READER)
    with monkeypatch.context() as m:
        m.setattr("core.mobile_relay_store.os.replace", failure)
        act(b, "save", 503, **keys(read_token=READER+"-2", publish_token=PUBLISHER+"-2"))
    assert READER not in caplog.text and not list(b.directory.glob(".relay-*"))
    assert b.client.get(PATH).json()["relay"]["topic"] == live["topic"]
    act(b, "cancel")
    assert status(b)["topic"] == live["topic"]


def test_expiration_and_untrusted_storage(panel, monkeypatch):
    b = panel
    act(b, "prepare")
    live = act(b, "save", **keys())
    with monkeypatch.context() as m:
        m.setattr(time, "time", lambda: live["expires_at"] + 1)
        assert status(b)["state"] == "expired"
        assert mobile_relay.resolve("owner", "role-a") is None
    with monkeypatch.context() as m:
        m.setenv(mobile_relay.INSTANCE_ENV, "other")
        assert status(b)["state"] == "invalid"
        assert b.client.get(PATH).json() == OFF
    for path in ("", ".", str(b.directory / "missing"), str(Path(__file__).resolve().parent)):
        with monkeypatch.context() as m:
            m.setenv(ENV, path)
            assert status(b)["state"] == "invalid"
            act(b, "revoke", 503, version=live["version"])
            assert b.client.get(PATH).json() == OFF
    assert status(b)["topic"] == live["topic"]


@pytest.mark.browser
def test_browser_form(panel):
    """Real fragment + same-origin TestClient. Other dashboard endpoints are inert."""
    import os
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright, expect

    origin = HEADERS["Origin"]
    root = Path(__file__).resolve().parents[1] / "admin" / "static"
    seen, errors, outside = [], [], []

    def route(r):
        req = r.request
        parsed = urlsplit(req.url)
        if parsed.scheme + "://" + parsed.netloc != origin:
            outside.append(parsed.hostname)
            return r.abort()
        if parsed.path.startswith("/static/"):
            asset = (root / parsed.path[8:]).resolve()
            assert asset.is_relative_to(root)
            return r.fulfill(path=str(asset))
        if parsed.path in (API, "/settings/relay"):
            seen.append((req.method, parsed.path))
            response = panel.client.request(req.method, parsed.path, headers=req.headers,
                                            content=req.post_data_buffer)
            return r.fulfill(status=response.status_code, json=response.json())
        if parsed.path == "/settings/clients":
            empty = {"effective_state": "off"}
            return r.fulfill(json={"clients": dict.fromkeys(("mobile", "qq", "desktop", "wechat"), empty)})
        return r.fulfill(json={"flags": {}, "enabled": False})

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("PK_BROWSER") or None)
        try:
            for width, lang in ((320, "zh-CN"), (480, "en"), (1440, "zh-CN")):
                page = browser.new_page(viewport={"width": width, "height": 820})
                page.set_default_timeout(4500)
                page.route("**/*", route)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("dialog", lambda d: d.accept())
                cdp = page.context.new_cdp_session(page)
                cdp.send("Network.enable")
                cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
                cdp.send("Network.clearBrowserCache")
                page.goto(origin+"/static/index.html")
                page.evaluate("lang=>localStorage.setItem('presence.admin.language',lang)", lang)
                page.reload()
                page.evaluate("""async () => {
                    TOKEN='test-admin';
                    document.getElementById('auth-overlay').style.display='none';
                    document.getElementById('app').style.display='flex';
                    await gotoSection('client-settings','client-mobile');
                }""")
                selector = lambda action: page.locator(f'[data-mr="{action}"]')
                expect(selector("prepare")).to_be_visible()
                expect(page.locator("#mr-title")).to_have_text(
                    "Mobile notification relay" if lang == "en" else "手机通知中继")
                selector("prepare").focus()
                page.keyboard.press("Enter")
                expect(page.locator("#mr-pending")).to_be_focused()
                topic = page.locator("#mr-pending").input_value()
                assert topic.startswith("pk-")
                page.keyboard.press("Tab")
                expect(page.locator("#mr-base")).to_be_focused()
                box = page.locator("#mobile-relay")
                box.scroll_into_view_if_needed()
                assert box.evaluate("""el=>[el,...el.querySelectorAll('input,button')].every(e=>{
                    const r=e.getBoundingClientRect();return r.left>=-1 && r.right<=innerWidth+1
                })""")
                page.locator("#mr-base").fill(ORIGIN)
                page.locator("#mr-read").fill(READER)
                page.locator("#mr-publish").fill(PUBLISHER)
                page.locator("#mr-expiry").fill("2099-07-11T15:30")
                selector("save").click()
                expect(page.locator("#mr-topic")).to_have_value(topic)
                expect(page.locator("#mr-read")).to_have_value("")
                expect(page.locator("#mr-publish")).to_have_value("")
                assert READER not in page.content() and PUBLISHER not in page.content()
                selector("refresh").click()
                expect(selector("renew")).to_be_enabled()
                page.locator("#mr-expiry").fill("2099-08-11T15:30")
                selector("renew").click()
                expect(selector("prepare")).to_be_enabled()
                selector("prepare").click()
                expect(page.locator("#mr-pending")).to_be_visible()
                assert page.locator("#mr-pending").input_value() != topic
                selector("cancel").click()
                expect(selector("renew")).to_be_visible()
                selector("prepare").click()
                expect(page.locator("#mr-pending")).to_be_visible()
                rotated = page.locator("#mr-pending").input_value()
                page.locator("#mr-read").fill(READER+"-2")
                page.locator("#mr-publish").fill(PUBLISHER+"-2")
                page.locator("#mr-expiry").fill("2099-08-11T15:30")
                selector("save").click()
                expect(page.locator("#mr-topic")).to_have_value(rotated)
                assert panel.client.get(PATH).json()["relay"]["token"] == READER + "-2"
                selector("revoke").click()
                expect(page.locator("#mr-state")).to_contain_text("Revoked" if lang == "en" else "已撤销")
                assert panel.client.get(PATH).json() == OFF
                page.close()
            assert seen.count(("PUT", API)) == 24
            assert not [item for item in seen if item == ("PUT", "/settings/relay")]
            assert not errors and not outside
        finally:
            browser.close()
