"""Run explicitly with pytest. Browser navigates /; no outside servers or real accounts."""
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.test_admin_p0_04_editor import A, B, DREAM, FLAG, FLAGS, OWNER, _dreams, _flags, editor

pw = pytest.importorskip("playwright.sync_api")
EDGE = Path(os.getenv("ADMIN_BROWSER_EXECUTABLE", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"))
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
                "/", "/auth/whoami", "/observability/decisions", FLAGS, DREAM, "/dream/state", "/sticker-config",
                "/characters", "/characters/active-info", "/admin/control-center/effective-state",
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
    assert panel.locator('#feature-center-list [data-center-source]:not([data-center-source="flag"]):enabled').count() == 0
    assert panel.locator('#center-tools-global [data-action="savePathExposure"]').is_disabled()
    panel.locator('#feature-center-list [data-action="editCenterGlobal"]').click()
    pw.expect(sticker).to_be_enabled()
    assert panel.locator('#center-tools-global [data-action="savePathExposure"]').is_enabled()
    assert panel.locator("#feature-flag-context").input_value() == ""
    assert editor.read()["sticker"]["enabled"] is False


@pytest.mark.parametrize("panel", [1440, 480, 360], indirect=True)
def test_dream_form_stays_on_original_role(panel, editor):
    _search(panel, "dream-settings")
    panel.locator("#dream-authoring-mode-select").select_option("scenario")
    pw.expect(panel.locator("#dream-scenario-injection-status")).to_contain_text("strict_stage")
    editor.activate(B)
    with panel.expect_response(lambda response: urlsplit(response.url).path == DREAM
                               and response.request.method == "PATCH") as pending:
        panel.locator("#dream-full-script-toggle").click()
    assert pending.value.status == 200
    assert pending.value.request.headers.get("if-match")
    assert pending.value.request.post_data_json["char_id"] == A
    assert _dreams() == ("full_script", "strict_stage")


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


@pytest.mark.parametrize("panel", [480], indirect=True)
def test_dream_conflict_preserves_visible_draft(panel, editor):
    from core.dream import dream_settings
    _search(panel, "dream-settings")
    panel.locator("#dream-authoring-mode-select").select_option("scenario")
    status = panel.locator("#dream-scenario-injection-status")
    pw.expect(status).to_contain_text("strict_stage")
    data = dream_settings.load(OWNER, char_id=A)
    data["enable_dream_lorebook"] = not data["enable_dream_lorebook"]
    dream_settings.save(OWNER, data, char_id=A)
    control = panel.locator("#dream-full-script-toggle")
    with panel.expect_response(lambda response: urlsplit(response.url).path == DREAM
                               and response.request.method == "PATCH") as pending:
        control.click()
    assert pending.value.status == 412
    pw.expect(status).to_contain_text("草稿")
    assert control.is_checked()
    assert _dreams() == ("strict_stage", "strict_stage")


@pytest.mark.parametrize("panel", [360], indirect=True)
def test_feature_projection_and_conditional_save_follow_editor(panel, editor):
    _search(panel, "feature-center")
    picker = panel.locator("#feature-flag-context")
    state = f"{ROOT}/admin/control-center/effective-state?char_id={B}"
    with panel.expect_response(state) as projection:
        picker.select_option(B)
    assert projection.value.status == 200
    assert projection.value.json()["char_id"] == B
    flag = panel.locator(f'[data-center-name="{FLAG}"][data-center-char="{B}"]').first
    pw.expect(flag).to_be_checked()
    for expected in [False, True]:
        with panel.expect_response(lambda response: urlsplit(response.url).path == FLAGS
                                   and response.request.method == "PUT") as pending:
            flag.click()
        assert pending.value.status == 200
        assert pending.value.request.headers.get("if-match")
        assert pending.value.request.post_data_json["char_id"] == B
        pw.expect(flag).not_to_have_attribute("aria-busy", "true")
        assert _flags(editor) == (True, expected, True)


@pytest.mark.parametrize("panel", [1440], indirect=True)
def test_late_projection_does_not_replace_more_recent_role(panel):
    _search(panel, "feature-center")
    table = panel.locator("#center-effective-state")
    picker = panel.locator("#feature-flag-context")
    state = f"{ROOT}/admin/control-center/effective-state?char_id="
    held = []
    panel.route(state + A, lambda route: held.append(route), times=1)
    with panel.expect_request(state + A):
        picker.select_option(A)
    picker.select_option(B)
    pw.expect(table).to_have_attribute("data-rendered-role", B)
    with panel.expect_response(state + A):
        held[0].fallback()
    panel.wait_for_load_state("networkidle")
    pw.expect(table).to_have_attribute("data-rendered-role", B)
    pw.expect(picker).to_have_value(B)


@pytest.mark.parametrize("panel", [360, 1440], indirect=True)
def test_voice_preference_switch(panel, editor):
    _search(panel, "feature-center")
    root = panel.locator("#feature-center-list")
    switch = root.locator('[data-center-name="voice_preference"]')
    pw.expect(switch).not_to_be_checked()
    for value in (True, False):
        with panel.expect_response(lambda r: r.url.endswith(FLAGS) and r.request.method == "PUT") as saved:
            switch.click()
        assert saved.value.status == 200
        assert saved.value.request.post_data_json["flags"] == {"voice_preference": value}
        assert editor.read()["chat_voice"]["preference"] is value
        pw.expect(switch).to_be_checked(checked=value)
