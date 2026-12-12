"""Run an unmodified admin app in a disposable installation, with no provider or network."""
import json
import logging
import os
import secrets
import socket
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import yaml
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

ORIGIN = "http://fixture.invalid"
AUX = ("intent", "probe", "summary", "detect_emotion", "consolidation", "monologue",
       "sensor_judge", "scenario_reconcile", "perform", "ime_judge")


def seed(directory):
    file = directory / "config.yaml"
    cfg = {
        "admin": {"secret_key": secrets.token_hex(32), "unified_owner_auth": True},
        "character": {"default": "fixture_a"}, "user": {"display_name": "Initial"},
        "scheduler": {"owner_id": "10001"}, "tool_loop": {"enabled": False},
        "tools": {"get_time": {"enabled": False}, "weather": {"enabled": True}},
        "fs_access": {"enabled": False, "backend_read": False},
        "tool_exposure": {"path_c": {"categories": ["info"], "exclude_tools": ["get_time"]}},
        "model_presets": {
            "active_routing": "default", "default_preset": "primary",
            "presets": {name: {"provider_kind": "deepseek", "api_protocol": "chat_completions",
                               "base_url": "https://provider.invalid/v1", "api_key": secrets.token_hex(20),
                               "model": "fixture-" + name, "tool_call_mode": "function_calling"}
                        for name in ("primary", "helper-a", "helper-b")},
            "routing_profiles": {"default": {"chat": "primary", **{
                k: ("helper-b" if i % 2 else "helper-a") for i, k in enumerate(AUX)
            }}},
        },
    }
    file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return file, cfg["admin"]["secret_key"]


_CONNECT = socket.socket.connect


def offline(*args, **kwargs):
    if len(args) == 2 and isinstance(args[1], tuple) and args[1][0] in ("127.0.0.1", "::1") and sys._getframe(1).f_code.co_name == "_fallback_socketpair":
        return _CONNECT(*args, **kwargs)
    raise ConnectionRefusedError("offline fixture")


class Mount:
    def __init__(self, directory, allowed):
        self.file, self.key = seed(directory)
        os.environ["PRESENCEKIT_CONFIG_PATH"] = str(self.file)
        os.environ["PRESENCEKIT_VAULT_KEY"] = secrets.token_hex(32)
        from core.sandbox import init_paths
        self.paths = init_paths(mode="test", project_root=directory, test_session_id="auditp0")
        for name in ("fixture_a", "fixture_b"):
            card = self.paths.character_card_write_path(name)
            card.parent.mkdir(parents=True, exist_ok=True)
            card.write_text(json.dumps({"name": name, "description": "fixture",
                                        "data": {"name": name, "description": "fixture"}}), encoding="utf-8")
        from admin.admin_server import app
        from core.config_loader import get_config_path
        assert get_config_path().resolve() == self.file.resolve()
        self.api = TestClient(app, raise_server_exceptions=False)
        self.allowed = allowed
        self.writes = []
        self.errors = []
        self.delayed = []
        self.hold_reveal = False

    def disk(self):
        return yaml.safe_load(self.file.read_text(encoding="utf-8"))

    def serve(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            return route.abort()
        if req.method != "GET" and not self.allowed(req.method, path):
            return route.fulfill(status=405, json={})
        response = self.api.request(req.method, req.url[len(ORIGIN):], content=req.post_data_buffer,
                                    headers={k: v for k, v in req.headers.items()
                                             if k in {"authorization", "content-type", "if-match"}})
        if req.method != "GET":
            body = req.post_data_json or {}
            self.writes.append((req.method, path, response.status_code, sorted(body), body.get("enable_all_internal_tools")))
        kwargs = {"status": response.status_code, "body": response.content,
                  "content_type": response.headers.get("content-type", "application/json")}
        if "x-presence-config-status" in response.headers:
            kwargs["headers"] = {"x-presence-config-status": response.headers["x-presence-config-status"]}
        if "etag" in response.headers:
            kwargs.setdefault("headers", {})["etag"] = response.headers["etag"]
        if self.hold_reveal and path.endswith("/reveal"):
            self.delayed.append((route, kwargs))
            return
        route.fulfill(**kwargs)

    def page(self):
        page = self.browser.new_page(service_workers="block", viewport={"width": 1440, "height": 920})
        page.route("**/*", self.serve)
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: self.errors.append(e.name))
        page.on("dialog", lambda dialog: dialog.dismiss())
        return page

    def login(self, page, *, token=None, onboarding=False):
        page.goto(ORIGIN + ("/onboarding" if onboarding else "/"))
        page.locator("#ob-secret-input" if onboarding else "#key-input").fill(token or self.key)
        page.locator("#ob-login-btn" if onboarding else "[data-action=doLogin]").click()
        page.wait_for_function("""onboarding => {
          const visible = id => !!document.getElementById(id)?.getClientRects().length;
          if (onboarding) return visible('ob-form') || !!document.getElementById('ob-auth-status').textContent;
          return !visible('auth-overlay') || !!document.getElementById('auth-err').textContent;
        }""", arg=onboarding)
        return page.locator("#ob-form").is_visible() if onboarding else (
            page.locator("#auth-overlay").is_hidden() and page.locator("#app").is_visible()
        )


@contextmanager
def mounted(allowed):
    """Script-only context. Import admin/core modules after seeding all paths."""
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
        work = Path(tmp)
        try:
            os.chdir(work)
            for key in list(os.environ):
                if key.startswith(("PRESENCEKIT_", "YEXUAN_", "OPENAI_")) or key.endswith(("_TOKEN", "_SECRET", "_KEY", "_PROXY")):
                    os.environ.pop(key)
            for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
                os.environ[name] = str(work)
            logging.disable(logging.CRITICAL)
            with patch("socket.socket.connect", offline), patch("socket.create_connection", offline):
                m = Mount(work, allowed)
                with sync_playwright() as pw, patch("core.llm_client.reload_client", AsyncMock()):
                    m.browser = pw.chromium.launch(args=["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"])
                    try:
                        yield m
                    finally:
                        m.browser.close()
                        m.api.close()
        finally:
            os.chdir(cwd)
