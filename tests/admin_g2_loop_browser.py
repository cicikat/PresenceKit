"""Full synthetic panel: actual navigation, form, writes and consumer reads."""
import json
from unittest.mock import patch

import yaml

from tests import admin_p0_mount as fixture


PATH = "/settings/tool-loop"
ORIGINAL = fixture.seed


def seed(directory):
    file, key = ORIGINAL(directory)
    cfg = yaml.safe_load(file.read_text(encoding="utf-8"))
    cfg["tool_loop"] = {
        "enabled": True,
        "nudge_hint": "legacy synthetic",
        "prompt_orchestration": {"enabled": True, "character_ids": ["fixture_a"]},
    }
    file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return file, key


def open_card(m, page):
    assert m.login(page)
    if page.viewport_size["width"] < 800:
        page.locator("#admin-theme-toggle").click()
        page.locator('[data-action="toggleSidebar"]').click()
    page.locator('a[data-page="module-workbench"]').click()
    page.locator('#page-module-workbench [data-action-args*=character-behavior]').first.click()
    page.locator(".ia-drawer-row").filter(has_text="聊天方式与思考").first.click()
    card = page.locator("#conversation-form-3")
    card.wait_for()
    return card


def check(m, width):
    from core import config_loader
    from core.owner_chat.tool_loop_steps import LoopBudget, effective_reserve
    from tests.test_admin_g2_loop import prompts

    page = m.page()
    page.set_viewport_size({"width": width, "height": 840})
    page.set_default_timeout(18000)
    card = open_card(m, page)
    field = lambda key: card.locator(f'[data-field="{key}"]')
    save = card.locator('[data-action="saveConversationSection"]')
    status = card.locator("[data-save-status]")
    checks = {}
    requests = []
    page.on("request", lambda r: requests.append(r.method) if r.url.endswith(PATH) else None)
    checks["built_in"] = not card.locator('[data-field="nudge_hint"]').count() and field("nudge_enabled").is_checked()
    card.locator("summary").first.press("Enter")
    checks["preview"] = card.locator("details p").first.inner_text() == prompts({})[0]
    card.locator("summary").first.press("Enter")
    advanced = card.locator("#tool-loop-advanced")
    advanced.locator("summary").press("Enter")
    checks["layout"] = page.evaluate("""() => [document.documentElement, document.querySelector('main'),
        document.querySelector('#conversation-form-3'), document.querySelector('#tool-loop-advanced')]
        .every(n => n.scrollWidth <= n.clientWidth + 1)""")
    checks["entry"] = "提示编排" in card.locator("[data-loop-entry]").inner_text() and not field("stable_owner_prompt_prefix").is_checked()
    checks["theme"] = page.evaluate("document.body.dataset.adminTheme") == ("day" if width == 1440 else "night")
    print(json.dumps({"width": width, "first": checks, "choices": card.locator("[data-loop-category]").count()}), flush=True)

    def submit():
        with page.expect_response(lambda r: r.url.endswith(PATH) and r.request.method == "POST") as resp:
            save.press("Enter")
        page.wait_for_function("""() => !document.querySelector('#conversation-form-3 [data-action="saveConversationSection"]').disabled""")
        return resp.value.status

    save.click()
    checks["untouched"] = not requests and m.disk()["tool_loop"]["nudge_hint"] == "legacy synthetic"
    field("max_steps").fill("3")
    field("total_timeout_s").fill("20")
    field("retry_max_steps").fill("0")
    field("write_inherits").uncheck()
    field("write_max_steps").fill("1")
    save.scroll_into_view_if_needed()
    position = page.evaluate("document.querySelector('main').scrollTop")
    assert submit() == 200
    posted = ["max_steps", "retry_max_steps", "total_timeout_s", "write_max_steps"]
    checks["changed_only"] = m.writes[-1][3] == posted and requests == ["POST"]
    saved = m.disk()["tool_loop"]
    cfg = config_loader.get_config()["tool_loop"]
    budget = LoopBudget.from_config(cfg, cfg["max_steps"])
    checks["consumer"] = (budget.max_business_steps == 3 and budget.read_max_steps == 3
                          and budget.write_max_steps == 1 and budget.retry_max_steps == 0
                          and effective_reserve(cfg["total_timeout_s"], cfg) == 4
                          and "read_max_steps" not in saved and saved["nudge_hint"] == "legacy synthetic")
    checks["status"] = "收尾 4" in card.locator("[data-loop-budget]").inner_text() and bool(status.inner_text())
    checks["stable"] = (advanced.evaluate("el => el.open")
                        and abs(page.evaluate("document.querySelector('main').scrollTop") - position) < 4)
    checks["focus"] = save.evaluate("el => el === document.activeElement")
    field("retry_max_steps").fill("5")
    save.press("Enter")
    checks["invalid"] = requests == ["POST"] and m.disk()["tool_loop"]["retry_max_steps"] == 0
    field("retry_max_steps").fill("0")
    field("nudge_enabled").uncheck()
    field("write_inherits").check()
    field("slim_executor_enabled").check()
    field("limit_categories").check()
    save.press("Enter")
    checks["no_accidental_broadening"] = requests == ["POST"]
    category = card.locator('[data-loop-category][value="memory"]')
    category.check()
    page.route("**/settings/tool-loop", lambda route: route.fulfill(status=503, json={}), times=1)
    assert submit() == 503
    checks["failure_draft"] = (not field("nudge_enabled").is_checked() and category.is_checked()
                              and "失败" in status.inner_text() and bool(prompts(m.disk()["tool_loop"])))
    assert submit() == 200
    cfg = config_loader.get_config()["tool_loop"]
    checks["saved"] = (not prompts(cfg) and "write_max_steps" not in cfg
                       and cfg["slim_executor"] == {"enabled": True, "categories": ["memory"]}
                       and cfg["prompt_orchestration"]["enabled"])
    checks["no_default_route"] = "不派单" in card.locator("[data-loop-route]").inner_text()
    checks["no_side_requests"] = requests == ["POST"] * 3
    print(json.dumps({"saved": checks, "fields": m.writes[-1][3]}), flush=True)

    page.reload()
    page.locator("#auth-overlay").wait_for(state="hidden")
    if width < 800:
        page.locator('[data-action="toggleSidebar"]').click()
    page.locator('a[data-page="module-workbench"]').click()
    page.locator('#page-module-workbench [data-action-args*=character-behavior]').first.click()
    page.locator(".ia-drawer-row").filter(has_text="聊天方式与思考").first.click()
    card.wait_for()
    checks["reloaded"] = not field("nudge_enabled").is_checked() and field("write_inherits").is_checked()
    delayed = []
    page.route("**/settings/tool-loop", lambda route: delayed.append(route), times=1)
    field("max_steps").fill("4")
    with page.expect_request(lambda r: r.url.endswith(PATH) and r.method == "POST"):
        save.press("Enter")
    field("max_steps").fill("5")
    assert save.is_disabled() and len(delayed) == 1
    fixture.Mount.serve(m, delayed.pop())
    page.wait_for_function("""() => !document.querySelector('#conversation-form-3 [data-action="saveConversationSection"]').disabled""")
    checks["slow"] = (m.disk()["tool_loop"]["max_steps"] == 4 and field("max_steps").input_value() == "5"
                      and "尚未保存" in status.inner_text())
    assert submit() == 200
    checks["draft_committed"] = m.disk()["tool_loop"]["max_steps"] == 5
    advanced.locator("summary").press("Enter")
    card.locator('[data-action="goto"][data-action-args*=model-routing]').click()
    page.locator("#page-model-routing.active").wait_for()
    edit = page.locator('#mr-profiles-body [data-action="openProfileModal"]').first
    edit.click()
    page.locator("#mr-profile-cat-select-tool_executor").wait_for()
    checks["routing"] = True
    page.close()
    print(json.dumps({"width": width, "checks": len(checks), "failed": [k for k,v in checks.items() if not v],
                      "js_errors": m.errors}), flush=True)
    assert all(checks.values()) and not m.errors


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        import subprocess
        for width in (1440, 480, 360):
            subprocess.run([sys.executable, "-B", "-m", "tests.admin_g2_loop_browser", str(width)], check=True)
    else:
        with patch.object(fixture, "seed", seed), fixture.mounted(lambda method, path: method == "POST" and path == PATH) as m:
            check(m, int(sys.argv[1]))
