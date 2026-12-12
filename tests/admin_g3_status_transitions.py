"""Race/permission checks for status. Same real shell, temporary roles and API, synthetic receipts."""
from playwright.sync_api import expect

from tests.admin_g3_status_browser import WIDTH, root, search
from tests.admin_p0_mount import ORIGIN, mounted


def item(page, term):
    page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill(term)
    page.locator("#admin-command-results button").filter(has_text=term).first.click()


def choose(page):
    item(page, "角色与人格")
    page.locator("#page-module-persona .heroidentity button").click()
    page.locator("#admin-drawer .ia-drawer-row").filter(has_text="当前角色").first.click()
    picker = page.locator("#char-select")
    expect(picker).to_be_visible()
    picker.select_option("fixture_b")
    with page.expect_response(lambda r: r.url.endswith("/characters/active") and r.request.method == "PUT") as sent:
        page.locator("[data-action=setActiveCharacter]").click()
    assert sent.value.status == 200
    expect(page.locator("#page-module-persona [data-active-name]")).to_have_attribute("data-active-id", "fixture_b")


def allowed(method, path):
    return method == "PUT" and path == "/characters/active"


def run(m):
    page, failures = root(m)
    checks, held = {}, []
    relay = "/settings/relay/diagnostics"
    refresh = page.locator("[data-action=loadStatus]")
    base = page.locator('[data-layout-key="status-base"]')
    mobile = page.locator("#status-relay-card")
    scheduler = page.locator("#status-scheduler-card")
    pending = [False]

    def notification(route):
        d = {"source": "legacy", "relay": "configured", "fcm": "enabled", "registration": "registered",
             "recent": {"queue": "queued", "channel": "relay", "service": "accepted",
                        "age": "hour", "fetch": "device", "ack": "acked"}}
        if pending[0]:
            held.append((route, {**d, "relay": "expired", "registration": "inactive"}))
            pending[0] = False
        else:
            route.fulfill(json=d)

    def freeze():
        before = len(held)
        pending[0] = True
        with page.expect_request(lambda r: r.url.endswith(relay)):
            refresh.press("Enter")
        page.wait_for_timeout(80)
        assert len(held) == before + 1

    def finish():
        route, data = held.pop()
        route.fulfill(json=data)
        page.wait_for_timeout(170)

    page.route(ORIGIN + relay, notification)
    search(page, "系统运维", "system-status", "运行状态")
    expect(mobile).to_contain_text("ACK")
    expect(scheduler.locator("#s-scheduler-status")).not_to_have_text("-")
    checks["scope"] = "全部角色" in mobile.inner_text() and "当前角色" in mobile.inner_text()
    checks["actual_receipt"] = all(term in mobile.inner_text() for term in
                                   ("服务已接受", "设备已回源取件", "已收到队列确认", "系统展示", "未知"))
    checks["role"] = "fixture_a" in scheduler.inner_text()
    freeze()
    with page.expect_response(lambda r: r.url.endswith(relay)):
        refresh.press("Enter")
    finish()
    checks["same_role_stale"] = "已过期" not in mobile.inner_text() and "登记有效" in mobile.inner_text()
    page.route(ORIGIN + relay, lambda r: r.fulfill(status=503, json={"detail": "fake-provider-detail"}), times=1)
    with page.expect_response(lambda r: r.url.endswith(relay)):
        refresh.press("Enter")
    page.wait_for_timeout(150)
    checks["safe_failure"] = "未知" in mobile.inner_text() and "登记有效" not in mobile.inner_text() and (
        "fake-provider-detail" not in base.inner_text())
    effective = ORIGIN + "/admin/autonomy/effective-state"

    def simulate(reason, observed):
        data = {"char_id": "fixture_a", "proactive": {"evaluation_reason": ""},
                "daily_evaluation_budget": {"used": 0, "effective_value": 0},
                "talk": {"effective_value": False, "reason": reason,
                         "delivery_observed": observed, "delivery_channel_count": 0}}
        page.route(effective, lambda r: r.fulfill(json=data), times=1)
        with page.expect_response(lambda r: r.url == effective):
            refresh.press("Enter")
        page.wait_for_timeout(110)

    simulate("talk_disabled", True)
    checks["target_role_switch"] = (
        "主动发言已关闭" in scheduler.inner_text() and
        scheduler.locator("#status-speech-action").get_attribute("data-status-target") == "role-talk")
    checks["keep_zero"] = "0/0" in scheduler.inner_text()
    simulate("no_delivery_channel", False)
    checks["unobserved"] = "未知" in scheduler.inner_text() and "无可用通道" not in scheduler.inner_text()
    simulate("no_delivery_channel", True)
    checks["observed_zero"] = "无可用通道" in scheduler.inner_text()
    simulate("daily_budget_exceeded", True)
    checks["target_budget"] = (
        "发言额度已用完" in scheduler.inner_text() and
        scheduler.locator("#status-speech-action").get_attribute("data-status-target") == "proactive")
    print("effective", checks, flush=True)
    freeze()
    choose(page)
    checks["switch_cleared"] = "fixture_a" not in scheduler.text_content()
    search(page, "系统运维", "system-status", "运行状态")
    expect(mobile).to_contain_text("登记有效")
    finish()
    checks["new_role"] = "fixture_b" in scheduler.inner_text() and "fixture_a" not in scheduler.inner_text()
    checks["switch_stale"] = "已过期" not in mobile.inner_text()
    freeze()
    if not page.locator("[data-action=logout]").is_visible() or WIDTH < 900:
        page.locator("[data-action=toggleSidebar]").click()
    page.locator("[data-action=logout]").click()
    expect(page.locator("#auth-overlay")).to_be_visible()
    finish()
    checks["logout_stale"] = "已过期" not in mobile.text_content() and "fixture_b" not in scheduler.text_content()
    checks["only_switch"] = [row[:4] for row in m.writes] == [("PUT", "/characters/active", 200, ["id"])]
    checks["role_save"] = m.disk()["character"]["default"] == "fixture_b"
    checks["no_errors"] = not m.errors
    print("results", WIDTH, checks, m.errors, failures, flush=True)
    assert all(checks.values())


if __name__ == "__main__":
    with mounted(allowed) as fixture:
        run(fixture)
