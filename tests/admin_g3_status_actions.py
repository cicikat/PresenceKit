"""Status action paths. Uses card 15 when integrated; requires no network or device."""
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import expect

from tests.admin_g3_status_browser import WIDTH, root, search, section
from tests.admin_p0_mount import ORIGIN, mounted


def seed(m):
    from core.config_loader import reload_config
    cfg = m.disk()
    cfg["tts"] = {"enabled": False, "role_routes": {"fixture_a": "only"},
                  "presets": {"only": {"enabled": True}}}
    cfg["scheduler"]["max_daily_proactive"] = 11
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf8")
    reload_config()


def onscreen(el):
    return el.evaluate("""e => {
      const r=e.getBoundingClientRect();
      return r.left >= -1 && r.right<=innerWidth + 1 && document.querySelector('main').scrollLeft===0;
    }""")


def run(m):
    from core.config_loader import get_config
    from admin.token_registry import create_token

    seed(m)
    checks = {}
    guest = m.page()
    restricted = create_token("fixture-read", scopes=["memory.read"])
    guest_reads = []
    guest.on("request", lambda r: guest_reads.append(urlsplit(r.url).path))
    checks["no_admin"] = not m.login(guest, token=restricted) and guest.locator("#auth-overlay").is_visible()
    checks["no_guest_status"] = not guest.locator("#page-status > *, [data-status-target]").count() and not (
        set(guest_reads) & {"/status", "/admin/autonomy/effective-state", "/settings/relay/diagnostics"})
    checks["scope_confirmed"] = "没有管理权限" in guest.locator("#auth-err").inner_text()
    print("guest", checks, "shell_display", guest.locator("#app").evaluate("e=>getComputedStyle(e).display"), flush=True)
    guest.close()
    page, failures = root(m)
    integrated = page.evaluate("typeof window.openAdminTarget==='function'")
    print("integrated", integrated, "width", WIDTH, flush=True)
    base = section(page, "status-base")
    paths = []

    def enter():
        search(page, "系统运维", "system-status", "运行状态")
        expect(base.locator("#s-tts-enabled")).to_contain_text("角色已开，全局合成已关闭")
        expect(base.locator("#s-scheduler-status")).to_contain_text("fixture_a")

    def go(target, selector):
        trigger = base.locator(f'[data-status-target="{target}"]')
        expect(trigger).to_be_visible()
        checks[target + "_action"] = onscreen(trigger)
        trigger.focus()
        page.keyboard.press("Enter")
        node = page.locator(selector)
        expect(node).to_be_visible()
        if integrated:
            page.wait_for_function("""selector => {
              const e=document.querySelector(selector);
              return document.activeElement===e || document.activeElement!==document.body &&
                document.activeElement.contains(e);
            }""", arg=selector)
            if target == "autonomy-records":
                expect(page.locator("#autonomy-overview .loading")).to_have_count(0)
                checks["receipt_y"] = node.evaluate("""el => {
                  const y = el.getBoundingClientRect().top;
                  return y >= 0 && y < innerHeight && document.activeElement === el;
                }""")
        checks[target + "_target"] = onscreen(node)
        print("arrived", target, checks[target + "_target"], flush=True)
        return node

    def back():
        button = page.locator("#nav-back")
        assert onscreen(button)
        button.press("Enter")
        expect(base).to_be_visible()
        expect(base.locator("#s-tts-enabled")).to_contain_text("角色已开，全局合成已关闭")

    page.on("request", lambda r: paths.append(urlsplit(r.url).path))
    enter()
    before = m.file.read_bytes()
    checks["no_hidden_load"] = not set(paths).intersection({
        "/system/deployment-readiness", "/admin/autonomy/runs", "/observability/autonomy-deliveries",
    })
    checks["single_read"] = paths.count("/settings/relay/diagnostics") == 1
    expect(base.locator("#s-relay-result")).to_contain_text("入队")
    checks["no_false_delivery"] = "没有可核对的入队记录" in base.locator("#s-relay-result").inner_text()
    if integrated:
        page.route(ORIGIN + "/auth/whoami",
                   lambda r: r.fulfill(json={"capabilities": {"panel_admin": False}}), times=1)
        with page.expect_response(lambda r: r.url.endswith("/auth/whoami")):
            base.locator("[data-status-target=relay]").press("Enter")
        expect(page.locator("#toast")).to_contain_text("权限")
        checks["rejected_no_fallback"] = base.is_visible() and not page.locator("#mr-state").count()

    go("relay", "#mr-state")
    expect(page.locator("#mobile-wake-summary")).to_contain_text("系统展示")
    back()
    discover = "/model-presets/discover"
    discoveries = []

    def list_models(route):
        discoveries.append(route.request.method)
        route.fulfill(json={"models": ["fixture-vision"]})

    page.route(ORIGIN + discover, list_models)
    go("voice-global", "#tts-enabled")
    page.wait_for_load_state("networkidle")
    checks["speech_only"] = not discoveries and discover not in paths
    print("speech-discovery", len(discoveries), flush=True)
    back()
    go("deployment", "#owner-turn-readiness")
    expect(page.locator("#owner-turn-readiness")).to_contain_text("周信")
    back()
    go("autonomy-records", "#autonomy-delivery-receipts")
    records = section(page, "observe-autonomy")
    expect(records.locator("#autonomy-tools table")).to_be_attached()
    table = records.locator("#autonomy-tools")
    table.focus()
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('#autonomy-tools').scrollLeft > 0")
    again = records.locator("[data-action=loadObserveAutonomy]")
    with page.expect_response(lambda r: r.url.endswith("/admin/autonomy/tools")):
        again.press("Enter")
    checks["records_keyboard"] = again.evaluate("e=>e===document.activeElement") and onscreen(again)
    enter()
    limit = go("proactive", "#sc-daily-proactive")
    save = page.locator("[data-action=saveSchedulerConfig]")
    checks["save_on_screen"] = onscreen(save)
    checks["readonly"] = not m.writes and before == m.file.read_bytes()
    if integrated:
        expect(limit).to_have_value("11")
        limit.fill("9")
        with page.expect_response(lambda r: r.url.endswith("/scheduler/config") and r.request.method == "PUT") as sent:
            save.press("Enter")
        checks["save"] = sent.value.status == 200 and len(m.writes) == 1 and m.writes[0][3] == ["max_daily_proactive"]
        checks["persisted"] = m.disk()["scheduler"]["max_daily_proactive"] == 9
        checks["live"] = get_config()["scheduler"]["max_daily_proactive"] == 9
        back()
        view = {"char_id": "fixture_a", "proactive": {"evaluation_reason": ""},
                "talk": {"effective_value": False, "reason": "talk_disabled"}}
        page.route(ORIGIN + "/admin/autonomy/effective-state", lambda r: r.fulfill(json=view), times=1)
        base.locator("[data-action=loadStatus]").press("Enter")
        expect(base.locator("#s-scheduler-status")).to_contain_text("主动发言已关闭")
        go("role-talk", "#autonomy-talk")
        checks["no_implicit_toggle"] = len(m.writes) == 1
        back()
    search(page, "系统运维", "system-status", "角色当前可用的能力")
    who = page.locator("#obs-charperm-char")
    expect(who).to_be_visible()
    who.select_option("fixture_b")
    button = page.locator("[data-action=loadCharPermissions]")
    checks["filters"] = onscreen(who) and onscreen(button) and onscreen(page.locator("#obs-charperm-uid"))
    button.press("Enter")
    checks["keeps_filter"] = who.input_value() == "fixture_b"
    discoveries.clear()
    with page.expect_response(lambda r: r.url.endswith(discover)):
        search(page, "模型与服务", "services-vision", "图像用途")
    checks["auto_vision"] = discoveries == ["POST"]
    page.locator("[data-action=openCreateImagePreset]").click()
    page.locator("#vision-base-url").fill("https://fixture.invalid/vision")
    discoveries.clear()
    with page.expect_response(lambda r: r.url.endswith(discover)):
        page.locator("[data-action=discoverVisionModels]").click()
    checks["manual_vision"] = discoveries == ["POST"] and page.locator("#vision-model-options option").count() > 0
    checks["no_js_errors"] = not m.errors
    print("results", WIDTH, len(checks), [k for k, v in checks.items() if not v], failures, m.errors, flush=True)
    assert all(checks.values())


if __name__ == "__main__":
    with mounted(lambda method, path: (method, path) == ("PUT", "/scheduler/config")) as fixture, patch(
        "core.backup_state.service_state", return_value=SimpleNamespace(value="unknown")
    ):
        run(fixture)
