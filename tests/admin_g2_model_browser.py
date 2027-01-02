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
        warning = page.locator("#mr-active-character-routing-warning")
        expect(warning).to_be_visible()
        checks["override_visible"] = all(value in warning.inner_text() for value in ("custom", "helper-b"))
        checks["global_sandbox"] = (
            page.locator("#mr-sandbox-primary").input_value() == "helper-a"
            and page.locator("#mr-sandbox-fallback").input_value() == "helper-b"
        )
        for key, action in (("active-routing", "switchActiveRouting"), ("default-preset", "saveDefaultPreset")):
            select = page.locator(f"#mr-{key}-select").bounding_box()
            button = page.locator(f'[data-action="{action}"]').bounding_box()
            checks[key] = max(button["x"] - select["x"] - select["width"],
                              button["y"] - select["y"] - select["height"]) >= 8
        preview = page.locator("#mr-thinking-card [data-voice-preview]")
        expect(preview).to_have_count(1)
        checks["preview_aligned"] = abs(preview.bounding_box()["x"] -
                                        page.locator("#mr-thinking-fields").bounding_box()["x"]) < 1
        diagnostics = page.locator("#mr-profiles-body tr").filter(has=edit).locator("details")
        diagnostics.locator("summary").click()
        relation = diagnostics.locator("li").filter(has_text="invariants_relation")
        checks["relation_default"] = "primary" in relation.inner_text()
        worker = diagnostics.locator("li").filter(has_text="sandbox_worker")
        checks["sandbox_preview"] = all(
            name in worker.inner_text() for name in ("default", "helper-a", "helper-b")
        )
        edit.click()
        sandbox = page.locator("#mr-profile-cat-sandbox_worker")
        expect(sandbox).to_be_visible()
        primary = sandbox.locator("select").first.bounding_box()
        backup = sandbox.locator("select").last.bounding_box()
        if backup["x"] > primary["x"] + primary["width"]:
            checks["aligned_pair"] = abs(primary["y"] - backup["y"]) < 1
        else:
            checks["stacked_pair"] = backup["y"] >= primary["y"] + primary["height"] + 8
        monologue = page.locator("#mr-profile-cat-monologue")
        expect(monologue.locator(".mr-purpose")).to_have_text("前置独白")
        expect(monologue.locator("select").first).to_have_value("")
        expect(monologue.locator("select").first.locator("option:checked")).to_have_text("继承")
        expect(page.locator("#mr-profile-categories :is(details,summary,small,code)")).to_have_count(0)
        expect(page.locator("#mr-profile-categories .mr-purpose")).to_have_count(
            page.locator("#mr-profile-categories .pk-profile-cat-grid").count()
        )
        page.locator("#mr-profile-cat-select-summary").select_option("helper-a")
        with page.expect_response(lambda r: r.url.endswith(endpoint) and r.request.method == "PUT") as sent:
            page.locator('[data-action="submitProfileModal"]').click()
        checks["committed"] = sent.value.status == 200
        page.locator("#mr-profile-modal").wait_for(state="hidden")
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        open_routes(page)
        diagnostics.locator("summary").click()
        checks["relation_summary"] = "helper-a" in relation.inner_text()
        edit.click()
        expect(page.locator("#mr-profile-cat-select-summary")).to_have_value("helper-a")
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
