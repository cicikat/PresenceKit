"""Explicit Edge integration via the real shell, login and existing status → mobile route."""
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from tests.test_admin_g2_13_delivery import HEADERS, LEGACY, PATH, backend, diag, legacy, panel, trace  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")


@pytest.mark.browser
def test_status_and_mobile_settings(legacy):
    from admin.admin_server import app
    from core.config_loader import get_config
    import os

    origin = HEADERS["Origin"]
    outside, forbidden, writes = [], [], []
    with TestClient(app, base_url=origin) as client, pw.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("PK_BROWSER") or None)

        def serve(route):
            req = route.request
            path = urlsplit(req.url).path
            if not req.url.startswith(origin + "/"):
                outside.append(True)
                return route.abort()
            if path.startswith(("/mobile/", "/observability/mobile-")):
                forbidden.append(True)
                return route.abort()
            if path == "/settings/clients":
                return route.fulfill(json={"clients": dict.fromkeys(("mobile", "qq", "desktop", "wechat"),
                                                                    {"effective_state": "off"})})
            if path not in {"/", "/auth/whoami", PATH, LEGACY, LEGACY + "/mobile"} and not path.startswith("/static/"):
                return route.fulfill(json={"flags": {}, "enabled": False})
            if req.method != "GET":
                writes.append((req.method, path))
            response = client.request(req.method, path, headers=req.headers, content=req.post_data_buffer)
            return route.fulfill(status=response.status_code, body=response.content,
                                 content_type=response.headers.get("content-type", "application/json"))

        try:
            for width in (1440, 480, 360):
                msg = "private-test-" + str(width)
                trace.mark(msg, "queued")
                trace.mark(msg, "publish_finished", outcome="http_error")
                page = browser.new_page(locale="zh-CN", viewport={"width": width, "height": 920})
                page.set_default_timeout(12000)
                page.route("**/*", serve)
                page.goto(origin + "/")
                page.locator("#key-input").fill(HEADERS["Authorization"].split()[1])
                page.locator('[data-action="doLogin"]').click()
                page.locator("#app").wait_for()
                page.keyboard.press("Control+k")
                page.locator("#admin-command-input").fill("status")
                page.locator("#admin-command-results button").first.click()
                card = page.locator("#status-relay-card")
                pw.expect(card).to_contain_text("FCM", timeout=10000)
                card.locator('[data-action="gotoSection"]').click()
                summary = page.locator("#mobile-wake-summary")
                pw.expect(summary).to_contain_text("失败")
                pw.expect(summary).to_contain_text("当前无实时连接")
                assert summary.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                assert "private-" not in summary.text_content()
                trace.mark(msg, "poll_finished")
                trace.mark(msg, "acked")
                page.locator('[data-mr="refresh"]').click()
                pw.expect(summary).to_contain_text("已收到队列确认")
                assert "系统展示未知" in summary.text_content()
                page.locator("#mr-legacy summary").click()
                base = page.locator("#relay-base-url")
                topic = page.locator("#relay-topic")
                token = page.locator("#relay-token")
                save = page.locator('[data-action="saveRelaySettings"]')
                old = get_config().get("relay_base_url", "")
                pw.expect(base).to_have_value(old)
                count = len(writes)
                base.fill("https://discard.invalid")
                token.fill("temporary-only")
                page.locator('[data-action="cancelRelaySettings"]').click()
                pw.expect(base).to_have_value(old)
                pw.expect(token).to_have_value("")
                assert len(writes) == count

                if not get_config().get("relay_token"):
                    base.fill("https://legacy.invalid")
                    topic.fill("topic")
                    token.fill("private-wholly-synthetic")
                    with page.expect_response(origin + LEGACY):
                        save.click()
                    pw.expect(save).to_be_enabled()
                before = legacy.file.read_bytes()
                base.fill("https://new.invalid")
                page.once("dialog", lambda dialog: dialog.dismiss())
                save.click()
                assert before == legacy.file.read_bytes()
                page.once("dialog", lambda dialog: dialog.accept())
                with page.expect_response(origin + LEGACY):
                    save.click()
                pw.expect(save).to_be_enabled()
                assert get_config()["relay_base_url"] == "https://new.invalid"
                assert get_config()["relay_token"] == ""
                clear = page.locator('[data-action="clearRelaySettings"]')
                page.once("dialog", lambda dialog: dialog.dismiss())
                clear.click()
                assert get_config()["relay_base_url"] == "https://new.invalid"
                page.once("dialog", lambda dialog: dialog.accept())
                with page.expect_response(origin + LEGACY):
                    clear.click()
                pw.expect(base).to_have_value("")
                pw.expect(topic).to_have_value("")
                assert not any(get_config().get(key) for key in ("relay_token", "relay_base_url", "relay_topic"))
                page.close()
            assert writes == [("PUT", LEGACY)] * 8
            assert not outside and not forbidden
        finally:
            browser.close()
