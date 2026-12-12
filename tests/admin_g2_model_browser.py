"""G2-09: current effective model in the real admin routing drawer."""
import json
import os

import yaml
from playwright.sync_api import expect

from tests.admin_p0_mount import mounted


def seed(m):
    from core import config_loader

    cfg = m.disk()
    mp = cfg["model_presets"]
    mp["routing_profiles"] = {
        "default": {"chat": "primary", "sandbox_worker": "helper-a"},
        "custom": {"chat": "helper-b", "sandbox_worker": "helper-b"},
    }
    mp["fallback_routes"] = {
        "default": {"sandbox_worker": "helper-b"},
        "custom": {"sandbox_worker": "primary"},
    }
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    card = m.paths.character_card_write_path("fixture_a")
    data = json.loads(card.read_bytes())
    data["presence_ext"] = {"model_routing": "custom"}
    card.write_text(json.dumps(data), encoding="utf-8")
    config_loader.reload_config()


def open_routes(page):
    page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill("模型与服务")
    page.locator("#admin-command-results button").filter(has_text="模型与服务").first.click()
    page.locator('[data-action="openAreaDrawer"][data-action-args*="services-text"]:visible').first.click()
    page.locator(".ia-drawer-row:visible").filter(has_text="Routing Profiles").first.click()


def main():
    endpoint = "/model-presets/routing-profiles/custom"
    with mounted(lambda method, path: (method, path) == ("PUT", endpoint)) as m:
        from core.model_registry import resolve_category_info, resolve_routing_info

        seed(m)
        page = m.page()
        width = int(os.environ.get("ADMIN_G2_WIDTH", "1440"))
        page.set_viewport_size({"width": width, "height": 900})
        assert m.login(page)
        open_routes(page)
        edit = page.locator('[data-profile-name="custom"][data-action="openProfileModal"]')
        expect(edit).to_be_visible()
        checks = {}
        checks["character_route"] = resolve_routing_info("fixture_a")["effective_profile"] == "custom"
        checks["global_sandbox"] = (
            page.locator("#mr-sandbox-primary").input_value() == "helper-a"
            and page.locator("#mr-sandbox-fallback").input_value() == "helper-b"
        )
        edit.click()
        sandbox = page.locator("#mr-profile-cat-sandbox_worker")
        relation = page.locator("#mr-profile-cat-invariants_relation")
        expect(sandbox).to_be_visible()
        checks["sandbox_preview"] = all(
            name in sandbox.locator("label:first-child small").inner_text() for name in ("default", "helper-a", "helper-b")
        )
        checks["relation_default"] = "primary" in relation.locator("label:first-child small").inner_text()
        page.locator("#mr-profile-cat-select-summary").select_option("helper-a")
        with page.expect_response(lambda r: r.url.endswith(endpoint) and r.request.method == "PUT") as sent:
            page.locator('[data-action="submitProfileModal"]').click()
        checks["committed"] = sent.value.status == 200
        page.locator("#mr-profile-modal").wait_for(state="hidden")
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        open_routes(page)
        edit.click()
        checks["relation_summary"] = "helper-a" in relation.locator("label:first-child small").inner_text()
        actual = resolve_category_info("invariants_relation", char_id="fixture_a")
        checks["summary_consumer"] = actual["effective_preset"] == "helper-a"
        cfg = m.disk()["model_presets"]
        checks["preserve_other_routes"] = (
            cfg["routing_profiles"]["custom"]["sandbox_worker"] == "helper-b"
            and cfg["fallback_routes"]["custom"]["sandbox_worker"] == "primary"
            and cfg["routing_profiles"]["default"]["sandbox_worker"] == "helper-a"
            and cfg["fallback_routes"]["default"]["sandbox_worker"] == "helper-b"
        )
        print(json.dumps(checks), flush=True)
        assert not m.errors
        assert all(checks.values()), [key for key, ok in checks.items() if not ok]


if __name__ == "__main__":
    main()
