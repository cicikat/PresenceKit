"""Run explicitly with pytest. Browser navigates /; no outside servers or real accounts."""
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.test_admin_p0_04_editor import A, B, DREAM, FLAG, FLAGS, REFUSALS, _dreams, editor

pw = pytest.importorskip("playwright.sync_api")
EDGE = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
ROOT = "http://127.0.0.1:8790"


@pytest.fixture
def panel(editor, request):
    client = editor.client
    key = client.headers.pop("Authorization").removeprefix("Bearer ")
    with pw.sync_playwright() as playwright:
        options = {"executable_path": str(EDGE)} if EDGE.is_file() else {}
        browser = playwright.chromium.launch(headless=True, **options)
        page = browser.new_page(locale="zh-CN", viewport={"width": request.param, "height": 900})
        page.set_default_timeout(9000)

        def serve(route):
            req = route.request
            if not req.url.startswith(ROOT + "/"):
                return route.abort()
            path = urlsplit(req.url).path
            if path not in {
                "/", "/auth/whoami", FLAGS, DREAM, "/dream/state", "/sticker-config",
                "/characters", "/characters/active-info",
            } and not path.startswith("/static/"):
                # Keep overview, unrelated subsystems and background operations inert.
                return route.fulfill(json={})
            headers = {k: v for k, v in req.headers.items() if k in {
                "authorization", "content-type", "if-match", "if-none-match",
            }}
            response = client.request(req.method, req.url[len(ROOT):], headers=headers,
                                      content=req.post_data_buffer)
            route.fulfill(status=response.status_code, body=response.content,
                          headers={k: v for k, v in response.headers.items()
                                   if k in {"content-type", "etag", "cache-control"}})

        page.route("**/*", serve)
        try:
            page.goto(ROOT + "/")
            page.locator("#key-input").fill(key)
            page.locator('[data-action="doLogin"]').click()
            page.locator("#app").wait_for()
            yield page
        finally:
            browser.close()


def _search(page, target):
    if page.locator("#admin-search-btn").is_visible():
        page.locator("#admin-search-btn").click()
    else:
        page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill(target)
    page.locator("#admin-command-results button").first.click()


@pytest.mark.parametrize("panel", [1440, 480, 360], indirect=True)
def test_global_sticker_control_read_only_in_character_view(panel, editor):
    _search(panel, "feature-center")
    panel.locator("#feature-flag-context").select_option(A)
    panel.locator(f'[data-center-name="{FLAG}"][data-center-char="{A}"]').first.wait_for(state="attached")
    sticker = panel.locator('#feature-center-list [data-center-source="sticker"]')
    assert editor.read()["sticker"]["enabled"] is False
    if sticker.is_enabled():
        with panel.expect_response(lambda response: urlsplit(response.url).path == "/sticker-config"
                                   and response.request.method == "PUT"):
            sticker.click()
    assert editor.read()["sticker"]["enabled"] is False
    assert sticker.is_disabled()


@pytest.mark.parametrize("panel", [1440, 480, 360], indirect=True)
def test_dream_form_stays_on_original_role(panel, editor):
    _search(panel, "dream-settings")
    panel.locator("#dream-authoring-mode-select").select_option("scenario")
    pw.expect(panel.locator("#dream-scenario-injection-status")).to_contain_text("strict_stage")
    editor.activate(B)
    with panel.expect_response(lambda response: urlsplit(response.url).path == DREAM
                               and response.request.method == "PATCH") as pending:
        panel.locator("#dream-full-script-toggle").click()
    assert pending.value.status in REFUSALS | {200}
    assert _dreams() == (("full_script" if pending.value.status == 200 else "strict_stage"), "strict_stage")


@pytest.mark.parametrize("panel", [1440], indirect=True)
def test_late_a_and_failed_a_do_not_repaint_b(panel):
    _search(panel, "feature-center")
    picker = panel.locator("#feature-flag-context")
    held = []
    a_url = f"{ROOT}{FLAGS}?char_id={A}"
    panel.route(a_url, lambda route: held.append(route), times=1)
    with panel.expect_request(a_url):
        picker.select_option(A)
    picker.select_option(B)
    anchor = panel.locator(f'[data-center-name="{FLAG}"]').first
    pw.expect(anchor).to_have_attribute("data-center-char", B)
    assert len(held) == 1
    with panel.expect_response(a_url):
        held[0].fallback()
    panel.wait_for_load_state("networkidle")
    pw.expect(anchor).to_have_attribute("data-center-char", B)
    pw.expect(picker).to_have_value(B)

    panel.route(a_url, lambda route: route.fulfill(status=503, json={"detail": "fixture"}), times=1)
    with panel.expect_response(a_url):
        picker.select_option(A)
    pw.expect(picker).to_have_value(B)
    pw.expect(anchor).to_have_attribute("data-center-char", B)
