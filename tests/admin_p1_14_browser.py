"""Offline real Chromium shell through the complete mounted ASGI admin."""
import json
import sys
import os
from contextlib import nullcontext

from playwright.sync_api import BrowserType
from unittest.mock import patch

from tests.admin_p0_mount import mounted

READ = "/system/deployment-readiness"
PATCH = "/settings/memory-consolidation"


def search(page, target):
    if page.locator("#admin-search-btn").is_visible():
        page.locator("#admin-search-btn").click()
    else:
        page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill(target)
    page.locator("#admin-command-results button").first.click()


def dimensions(page, name):
    pair = page.locator(name).evaluate("el => [el.clientWidth, el.scrollWidth]")
    assert pair[0] and pair[1] <= pair[0] + 1, (name, pair)
    return pair[0]


def run(m, width, theme):
    from core.memory import consolidation_worker
    page = m.page()
    page.set_viewport_size({"width": width, "height": 900})
    page.set_default_timeout(18000)
    page.add_init_script("localStorage.setItem('presencekit_admin_theme', " + json.dumps(theme) + ")")
    assert m.login(page)
    assert page.locator("html").get_attribute("data-admin-theme") == theme
    before = m.file.read_bytes()
    search(page, "owner-turn-api")
    tab = page.locator('[data-action="ownerTurnSelectTab"][data-action-args*=deployment]')
    with page.expect_response(lambda r: r.url.endswith(READ)) as status:
        tab.click()
    assert status.value.status == 200
    diagnostic = page.locator("#owner-turn-readiness")
    diagnostic.get_by_text("当前角色 · 周信", exact=True).wait_for()
    text = diagnostic.inner_text()
    assert "sandbox.endpoint" in text and "设备授权" in text and "test-no-echo" not in text
    deploy = dimensions(page, "#owner-turn-readiness")
    print(width, "deployment", deploy, flush=True)
    if width == 1440:
        refresh = page.locator('[data-action="loadOwnerTurnDeployment"]')
        page.route("**" + READ, lambda route: route.fulfill(status=403, content_type="text/html", body="<html>test-no-echo</html>"), times=1)
        refresh.click()
        diagnostic.get_by_text("未收到接口数据 · 检查网关或路径").wait_for()
        assert "test-no-echo" not in diagnostic.inner_text()
        page.route("**" + READ, lambda route: route.fulfill(status=403, json={"detail":"test-no-echo"}), times=1)
        refresh.click()
        diagnostic.get_by_text("接口拒绝访问 · 检查登录权限").wait_for()
        held = []
        page.route("**" + READ, lambda route: held.append(route), times=1)
        with page.expect_request("**" + READ):
            refresh.click()
        with page.expect_response(lambda r:r.url.endswith(READ)):
            refresh.click()
        diagnostic.get_by_text("当前角色 · 周信", exact=True).wait_for()
        held[0].fulfill(status=403, json={})
        page.wait_for_timeout(80)
        assert "当前角色 · 周信" in diagnostic.inner_text()
    search(page, "vault")
    page.locator("#vault-permission").get_by_text("已关闭").wait_for()
    assert page.locator("#vault-key-service").inner_text() == "未知"
    assert m.file.read_bytes() == before
    print(width, "vault", flush=True)
    search(page, "module-persona")
    page.locator('#page-module-persona [data-action="openAreaDrawer"][data-action-args*=persona-data]').first.click()
    page.locator(".ia-drawer-row").filter(has_text="角色记忆档案").click()
    details = page.locator("#memory-consolidation-advanced")
    summary = details.locator("summary")
    summary.focus()
    page.keyboard.press("Enter")
    page.locator("#memory-consolidation-input-chars[data-saved]").wait_for()
    memory = dimensions(page, "#memory-consolidation-advanced")
    save = page.locator('[data-action="saveMemoryConsolidationSettings"]')
    timeout = page.locator("#memory-consolidation-timeout")
    timeout.fill("601")
    n = len(m.writes)
    save.click()
    assert len(m.writes) == n and timeout.evaluate("e => e===document.activeElement")
    timeout.fill("32")
    refresh = page.locator('[data-action="loadMemoryConsolidationStatus"]')
    if width == 1440:
        page.locator("#memory-consolidation-uid").fill("10001")
        for char in ("fixture_b", "fixture_a"):
            page.locator("#memory-consolidation-char").select_option(char)
            with page.expect_response(lambda r: "/observability/memory-consolidation" in r.url
                                      and ("char_id=" + char) in r.url) as read:
                refresh.click()
            assert read.value.status == 200
            assert read.value.json()["scope"]["char_id"] == char
            assert timeout.input_value() == "32"
    else:
        with page.expect_response(lambda r: "/observability/memory-consolidation" in r.url):
            refresh.click()
    assert timeout.input_value() == "32"
    edits = {"input-chars":"3000", "scope-calls":"3", "scope-tokens":"794", "retry":"371"}
    for key, value in edits.items():
        page.locator("#memory-consolidation-" + key).fill(value)
    if width == 1440:
        page.route("**" + PATCH, lambda route: route.fulfill(status=503, json={"detail": "temporary"}), times=1)
        with page.expect_response(lambda r: r.request.method == "PATCH"):
            save.click()
        assert m.file.read_bytes() == before and timeout.input_value() == "32"
    save.scroll_into_view_if_needed()
    with page.expect_response(lambda r: r.request.method == "PATCH") as response:
        save.click()
    assert response.value.status == 200
    assert len(m.writes) == n + 1
    assert set(m.writes[-1][3]) == {"max_input_chars","per_scope_daily_calls","per_scope_daily_tokens","call_timeout_seconds","retry_backoff_seconds"}
    worker = consolidation_worker.config()
    assert worker["daily_call_budget"] == 29 and worker["call_timeout_seconds"] == 32
    assert m.disk()["memory_consolidation"]["per_scope_daily_calls"] == 3
    assert details.evaluate("el => el.open")
    page.reload()
    page.locator("#app").wait_for()
    search(page, "module-persona")
    page.locator('#page-module-persona [data-action="openAreaDrawer"][data-action-args*=persona-data]').first.click()
    page.locator(".ia-drawer-row").filter(has_text="角色记忆档案").click()
    if not details.evaluate("el=>el.open"):
        summary.click()
    page.locator("#memory-consolidation-timeout[data-saved]").wait_for()
    assert timeout.input_value() == "32"
    for key, value in edits.items():
        assert page.locator("#memory-consolidation-" + key).input_value() == value
    print(width, theme, "admin readiness and memory", deploy, memory, m.writes[-1], flush=True)
    page.close()


if __name__ == "__main__":
    edge = os.path.join(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"),
                        "Microsoft", "Edge", "Application", "msedge.exe")
    # Playwright still provisions its own disposable user-data-dir. Edge also
    # needs the system profile paths to distinguish it from the default one.
    system_paths = {k: os.environ[k] for k in ("LOCALAPPDATA", "APPDATA", "USERPROFILE") if k in os.environ}
    launch = BrowserType.launch

    def launch_edge(self, **options):
        return launch(self, executable_path=edge, env={**os.environ, **system_paths}, **options)

    channel = (patch.object(BrowserType, "launch", launch_edge)
               if "--edge" in sys.argv else nullcontext())
    with channel, mounted(lambda method, path: method == "PATCH" and path == PATCH) as m:
        from admin.config_control import read_config_file, write_config_file
        from core.config_loader import reload_config
        from core.backup_state import ServiceState
        cfg = read_config_file(m.file)
        cfg.update({"credential_vault":{"enabled":False}, "memory_consolidation":{"daily_call_budget":29},
                    "sandbox":{"enabled":True,"provider":"remote_http","api_key_env":"test-no-echo"}})
        write_config_file(m.file, cfg)
        baseline = m.file.read_bytes()
        with patch("core.backup_state.service_state", return_value=ServiceState.UNKNOWN):
            for width, theme in ((1440,"day"), (480,"night"), (360,"day")):
                m.file.write_bytes(baseline)
                reload_config()
                run(m, width, theme)
        page = m.page()
        assert m.login(page, onboarding=True)
        assert page.locator('input[name="ob-tools"][value="no"]').is_checked()
        page.close()
        assert not m.errors, m.errors
        print("No JS errors")
