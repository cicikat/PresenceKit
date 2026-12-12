"""P0-07 synthetic interactions. Run as python -m tests.admin_p0_mcp_routing_browser."""
import json
import os
import re
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import expect

from tests.admin_p0_mount import mounted

MCP = "/settings/mcp/sample"
PROFILES = "/model-presets/routing-profiles/"


def allowed(method, path):
    if path in {"/model-presets/presets/primary/rename", "/model-presets/presets/alternate"}:
        return method in {"POST", "PUT"}
    return ((method, path) in {("PATCH", MCP), ("POST", MCP + "/reconnect")} or
            (method in {"PUT", "POST", "PATCH"} and path.startswith(PROFILES)))


def seed(m):
    from core.config_loader import reload_config

    cfg = m.disk()
    cfg["mcp_servers"] = {"enabled": True, "require_local_policy": True, "servers": [{
        "enabled": True, "name": "sample", "transport": "http", "url": "https://fixture.invalid/mcp",
        "allow_tools": ["lookup"], "tool_policy": {"lookup": {"effect": "read", "require_confirm": True}},
        "active_tool_preset": "first",
        "tool_presets": [{"name": "first", "tools": ["lookup"]}, {"name": "second", "tools": ["lookup", "notes"]}],
    }]}
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    reload_config()


def runtime(_):
    return {"connected": True, "tools": [{"name": k, "description": "fixture", "suggestion": {"effect": "read"}}
                                          for k in ("lookup", "notes")]}


def report(label, data):
    print(json.dumps({label: data}, ensure_ascii=False), flush=True)



def detail(page):
    toggle = page.locator("#mcp-server-toggle-sample")
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
    fold = page.locator("#mcp-presets-sample")
    if not fold.evaluate("node=>node.open"):
        fold.locator("summary").click()


def exercise_mcp(m, page, checks, reload_server):
    page.evaluate("async()=>await goto('mcp')")
    button = page.locator("#mcp-server-reconnect-sample")
    toast = page.locator("#toast")
    with page.expect_response(lambda r: r.url.endswith(MCP + "/reconnect")) as reply:
        button.click()
    assert reply.value.json()["reload_status"] == "connection_failed"
    expect(toast).to_have_class("show err")
    checks["reconnect_failed_not_success"] = "连接" in toast.inner_text()
    detail(page)
    delete = page.locator('[data-action="deleteMcpToolPreset"][data-action-args*="second"]')
    before = m.file.read_bytes()
    start = len(m.writes)
    delete.click()
    page.locator('[data-action="selectMcpToolPreset"][data-action-args*="second"]').click()
    page.wait_for_timeout(200)
    checks["cancel_no_change"] = m.file.read_bytes() == before and len(m.writes) == start

    # No real service: a browser confirm is approved only for the synthetic, inactive "second" preset.
    other = m.browser.new_page(service_workers="block", viewport=page.viewport_size)
    other.set_default_timeout(12000)
    other.route("**/*", m.serve)
    other.on("pageerror", lambda e: m.errors.append(e.name))
    desired = "second"
    dialogs = []

    def confirm_target(dialog):
        if dialog.type == "confirm" and "sample" in dialog.message and desired in dialog.message:
            dialogs.append(dialog.message)
            dialog.accept()
        else:
            dialog.dismiss()

    other.on("dialog", confirm_target)
    assert m.login(other)
    other.evaluate("async()=>await goto('mcp')")
    detail(other)
    reload_server.return_value = True
    with other.expect_response(lambda r: r.url.endswith(MCP) and r.request.method == "PATCH") as reply:
        other.locator('[data-action="deleteMcpToolPreset"][data-action-args*="second"]').click()
    assert reply.value.status == 200
    server = m.disk()["mcp_servers"]["servers"][0]
    assert [item["name"] for item in server["tool_presets"]] == ["first"]
    checks["inactive_delete_keeps_active"] = server.get("active_tool_preset") == "first"
    checks["inactive_delete_keeps_policy"] = server["tool_policy"]["lookup"]["require_confirm"]
    report("inactive_delete_fields", m.writes[-1][3])
    seed(m)
    page = other
    toast = page.locator("#toast")
    for result, expected, desired in ((False, "connection_failed", "second"),
                                      (None, "restart_required", "first"),
                                      (True, "reloaded", "second")):
        reload_server.return_value = result
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        page.evaluate("async()=>await goto('mcp')")
        detail(page)
        with page.expect_response(lambda r: r.url.endswith(MCP) and r.request.method == "PATCH") as reply:
            page.locator(f'[data-action="selectMcpToolPreset"][data-action-args*="{desired}"]').click()
        assert reply.value.json()["reload_status"] == expected
        expect(toast).to_have_class(re.compile("^show "))
        message = toast.inner_text()
        server = m.disk()["mcp_servers"]["servers"][0]
        checks[expected + "_persisted"] = (
            server.get("active_tool_preset") == desired and server["tool_policy"]["lookup"]["require_confirm"]
        )
        ok = "ok" in toast.get_attribute("class").split()
        checks["select_" + expected] = ok if result is True else not ok and (
            ("连接" in message or "连上" in message) if result is False else "重启" in message
        )
        report(expected, {"toast_type": toast.get_attribute("class"), "reported": checks["select_" + expected]})
    checks["preview_target"] = len(dialogs) == 4 and "notes" in dialogs[1]
    reload_server.return_value = False
    detail(page)
    page.locator('[data-action="editMcpToolPreset"][data-action-args*="second"]').click()
    page.locator('#mcp-preset-tools [value="lookup"]').uncheck()
    submit = page.locator('#mcp-preset-form button[type="submit"]')
    expect(submit).to_contain_text("仅保存")
    with page.expect_response(lambda r: r.url.endswith(MCP) and r.request.method == "PATCH") as reply:
        submit.click()
    assert reply.value.status == 200
    expect(toast).to_have_class("show err")
    expect(toast).to_contain_text("连接")
    updated = m.disk()["mcp_servers"]["servers"][0]
    checks["definition_only"] = (
        set(updated["allow_tools"]) == {"lookup", "notes"} and not updated.get("active_tool_preset")
        and updated["tool_presets"][1]["tools"] == ["notes"]
        and updated["tool_policy"]["lookup"]["require_confirm"]
    )
    other.close()
    report("mcp", checks)


def exercise_routing(m, page, checks):
    page.evaluate("async()=>await goto('model-routing',{section:'model-text'})")
    edit = page.locator('[data-profile-name="default"][data-action="openProfileModal"]')
    edit.click()
    assert page.locator("#mr-profile-name").input_value() == "default"
    page.locator("#mr-profile-name").fill("later")
    page.locator("#mr-profile-fallback-chat").select_option("primary")
    assert page.locator("#mr-profile-cat-select-chat").input_value() == "primary"
    old = m.file.read_bytes()
    start = len(m.writes)
    page.locator('[data-action="submitProfileModal"]').click()
    page.wait_for_function("()=>!!document.querySelector('#mr-profile-err').textContent.trim()")
    writes = m.writes[start:]
    report("routing", [(verb, path, status) for verb, path, status, *_ in writes])
    checks["invalid_edit_no_commit"] = old == m.file.read_bytes()
    checks["invalid_edit_no_success_receipt"] = not any(200 <= write[2] < 300 for write in writes)

    from core.config_loader import reload_config
    m.file.write_bytes(old)
    reload_config()
    page.reload()
    page.locator("#auth-overlay").wait_for(state="hidden")
    page.evaluate("async()=>await goto('model-routing',{section:'model-text'})")
    edit.click()
    page.locator("#mr-profile-name").fill("renamed")
    page.locator("#mr-profile-cat-select-chat").select_option("helper-a")
    page.locator("#mr-profile-fallback-chat").select_option("primary")
    start = len(m.writes)
    page.locator('[data-action="submitProfileModal"]').click()
    page.locator("#mr-profile-modal").wait_for(state="hidden")
    saved = m.disk()["model_presets"]
    checks["valid_edit_committed"] = (
        saved["active_routing"] == "renamed" and "default" not in saved["routing_profiles"]
        and saved["routing_profiles"]["renamed"]["chat"] == "helper-a"
        and saved["fallback_routes"]["renamed"]["chat"] == "primary"
    )
    changes = m.writes[start:]
    report("valid_edit", [(verb, path, status) for verb, path, status, *_ in changes])
    checks["valid_edit_one_commit"] = len(changes) == 1 and 200 <= changes[0][2] < 300


def exercise_preset(m, page, checks):
    from core.config_loader import reload_config

    before = m.file.read_bytes()
    for valid in (False, True):
        m.file.write_bytes(before)
        reload_config()
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        page.evaluate("async()=>await goto('model-routing',{section:'model-text'})")
        page.locator('[data-preset-name="primary"][data-action="openPresetModal"]').click()
        page.locator("#mr-preset-name").fill("alternate")
        page.locator("#mr-preset-model").fill("next-model")
        if not valid:
            page.locator("#mr-preset-api-protocol").select_option("responses")
            if not page.locator("#mr-preset-advanced").evaluate("e=>e.open"):
                page.locator("#mr-preset-advanced > summary").click()
            page.locator("#mr-preset-force-stream").check()
        start = len(m.writes)
        page.locator('[data-action="submitPresetModal"]').click()
        if valid:
            page.locator("#mr-preset-modal").wait_for(state="hidden")
        else:
            page.wait_for_function("()=>!!document.querySelector('#mr-preset-err').textContent.trim()")
        writes = m.writes[start:]
        report("preset_" + str(valid), [(verb, path, status) for verb, path, status, *_ in writes])
        if valid:
            model = m.disk()["model_presets"]
            checks["preset_valid"] = (
                model["default_preset"] == "alternate" and "primary" not in model["presets"]
                and model["presets"]["alternate"]["model"] == "next-model"
                and model["fallback_routes"]["renamed"]["chat"] == "alternate"
            )
            checks["preset_one_commit"] = len(writes) == 1 and writes[0][2] == 200
        else:
            checks["preset_invalid_no_mutation"] = before == m.file.read_bytes()
            checks["preset_invalid_no_success"] = not any(200 <= row[2] < 300 for row in writes)


def exercise_delete_preview(m, page, checks):
    from core import asset_registry, config_loader

    cfg = m.disk()
    cfg["model_presets"]["routing_profiles"]["spare"] = {"chat": "helper-b"}
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    card = m.paths.character_card_write_path("fixture_a")
    data = json.loads(card.read_bytes())
    data["presence_ext"] = {"model_routing": "renamed"}
    card.write_text(json.dumps(data), encoding="utf-8")
    config_loader.reload_config()
    asset_registry.reload_registry()
    page.reload()
    page.locator("#auth-overlay").wait_for(state="hidden")
    page.evaluate("async()=>await goto('model-routing',{section:'model-text'})")
    before = (m.file.read_bytes(), card.read_bytes())
    writes = []
    start = len(m.writes)

    def on_request(request):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            writes.append((request.method, urlsplit(request.url).path))

    page.on("request", on_request)
    page.locator('[data-profile-name="renamed"][data-action="confirmDeleteProfile"]').click()
    body = page.locator("#at-confirm-body")
    expect(body).to_be_visible()
    checks["delete_preview"] = all(key in body.inner_text() for key in ("spare", "fixture_a"))
    page.locator('#at-confirm-modal [data-action="closeAtConfirmModal"]').click()
    page.locator("#at-confirm-modal").wait_for(state="hidden")
    unchanged = before == (m.file.read_bytes(), card.read_bytes())
    report("delete_cancel", {"requests": writes, "unchanged": unchanged})
    checks["delete_cancel_readonly"] = (
        unchanged and len(m.writes) == start
        and all(request == ("POST", "/model-presets/discover") for request in writes)
    )


def main():
    with mounted(allowed) as m, patch("core.mcp_client.server_runtime", runtime), \
            patch("core.mcp_client.reload_server_from_config", AsyncMock(return_value=False)) as reload_server:
        seed(m)
        page = m.page()
        width = int(os.getenv("ADMIN_07_WIDTH", "1440"))
        page.set_viewport_size({"width": width, "height": 900})
        assert m.login(page)
        checks = {}
        exercise_mcp(m, page, checks, reload_server)
        exercise_routing(m, page, checks)
        exercise_preset(m, page, checks)
        exercise_delete_preview(m, page, checks)
        report("checks", checks)
        assert not m.errors
        assert all(checks.values()), [key for key, ok in checks.items() if not ok]


if __name__ == "__main__":
    main()
