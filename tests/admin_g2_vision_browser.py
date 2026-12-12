"""Run under the real admin shell: python -B -m tests.admin_g2_vision_browser."""
import json
import os

import yaml
from playwright.sync_api import expect

from tests.admin_p0_mount import mounted

IMAGE = "/image-presets/routes"
PARAMS = "/llm-params"


def search(page, term, area, detail):
    page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill(term)
    page.locator("#admin-command-results button").filter(has_text=term).first.click()
    page.locator(f'[data-action="openAreaDrawer"][data-action-args*="{area}"]:visible').first.click()
    page.locator(".ia-drawer-row:visible").filter(has_text=detail).first.click()


def seed(m):
    from core import config_loader

    cfg = m.disk()
    cfg["image_presets"] = {
        "presets": {name: {"kind": "ocr" if name == "text" else "vision", "enabled": True,
                           "model": name, "provider": "openai", "api_protocol": "chat_completions",
                           "base_url": "https://fixture.invalid/v1"} for name in ("screen-a", "fast", "text")},
        "routes": {"screen": "screen-a", "chat_upload": "fast"},
    }
    cfg["model_presets"]["presets"]["primary"]["params"] = {
        "temperature": 0.0, "top_p": 0.0, "max_tokens": 113,
    }
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()


def image_workflow(m, page, checks):
    from core import image_presets, vision_inspect

    search(page, "模型与服务", "services-vision", "图像用途")
    select = page.locator("#image-route-artifact_vision")
    expect(select).to_be_visible()
    choices = select.locator("option").evaluate_all("nodes=>nodes.map(o=>o.value)")
    checks["vision_menu"] = "" in choices and "text" not in choices
    checks["inherited"] = select.input_value() == ""
    for value, expected in (("fast", "fast"), ("", "screen-a")):
        if value not in choices:
            checks["restore"] = False
            continue
        select.select_option(value)
        with page.expect_response(lambda r: r.url.endswith(IMAGE) and r.request.method == "PUT") as sent:
            page.locator('[data-action="saveImageRoutes"]').click()
        key = "explicit" if value else "restore"
        row = m.writes[-1]
        print(key, row[:4], flush=True)
        checks[key + "_request"] = sent.value.status == 200 and row[3] == ["artifact_vision"]
        checks[key + "_disk"] = m.disk()["image_presets"]["routes"].get("artifact_vision") == (value or None)
        checks[key + "_consumer"] = (
            image_presets.resolve_purpose("artifact_vision")["name"] == expected
            and vision_inspect.vision_route_ready()
        )
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        search(page, "模型与服务", "services-vision", "图像用途")
        expect(select).to_be_visible()
        checks[key + "_refresh"] = select.input_value() == value


def sampling_workflow(m, page, checks):
    with page.expect_response(lambda r: r.url.endswith(PARAMS) and r.request.method == "GET"):
        search(page, "Agent 工作台", "workbench-behavior", "聊天方式与思考")
    target = page.locator("#llm-max-tokens")
    expect(target).to_be_visible()
    checks["zeros_visible"] = all(page.locator("#llm-" + key).input_value() == "0"
                                  for key in ("temperature", "top-p"))
    checks["exact_token_limit"] = target.input_value() == "113" and target.get_attribute("min") == "100"
    checks["named_target"] = "primary" in target.locator("xpath=ancestor::div[contains(@class,'cardbody')][1]").inner_text()
    target.press("End")
    with page.expect_response(lambda r: r.url.endswith(PARAMS) and r.request.method == "PUT") as sent:
        page.locator('[data-action="saveLlmParams"]').click()
    row = m.writes[-1]
    print("sampling", row[:4], flush=True)
    checks["sampling_patch"] = sent.value.status == 200 and (
        set(row[3]) - {"target_profile", "target_preset"} == {"max_tokens"}
    )
    params = m.disk()["model_presets"]["presets"]["primary"]["params"]
    checks["untouched"] = params == {"temperature": 0, "top_p": 0, "max_tokens": 4000}
    save = page.locator('[data-action="saveLlmParams"]')
    temperature = page.locator("#llm-temperature")
    for key, value in (("End", 2), ("Home", 0)):
        expect(save).to_be_enabled()
        temperature.press(key)
        with page.expect_response(lambda r: r.url.endswith(PARAMS) and r.request.method == "PUT") as sent:
            save.click()
        checks["temperature_" + key] = (
            sent.value.status == 200 and sent.value.json()["params"] == {"temperature": value}
            and m.disk()["model_presets"]["presets"]["primary"]["params"]["temperature"] == value
        )

    from core import config_loader

    expect(save).to_be_enabled()
    cfg = m.disk()
    cfg["model_presets"]["routing_profiles"]["default"]["chat"] = "helper-a"
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    config_loader.reload_config()
    before = m.file.read_bytes()
    target.press("Home")
    with page.expect_response(lambda r: r.url.endswith(PARAMS) and r.request.method == "PUT") as stale:
        save.click()
    expect(page.locator("#toast")).to_have_class("show err")
    checks["stale_draft"] = (
        stale.value.status == 409 and m.file.read_bytes() == before and target.input_value() == "100"
    )


def main():
    with mounted(lambda method, path: method == "PUT" and path in {IMAGE, PARAMS}) as m:
        seed(m)
        page = m.page()
        width = int(os.getenv("ADMIN_G2_WIDTH", "1440"))
        page.set_viewport_size({"width": width, "height": 900})
        assert m.login(page)
        checks = {}
        image_workflow(m, page, checks)
        sampling_workflow(m, page, checks)
        print(json.dumps(checks), flush=True)
        assert not m.errors
        assert all(checks.values()), [key for key, ok in checks.items() if not ok]


if __name__ == "__main__":
    main()
