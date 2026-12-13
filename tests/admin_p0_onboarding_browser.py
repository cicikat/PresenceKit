"""Card 02. Run as python -m tests.admin_p0_onboarding_browser."""
import json
from tests.admin_p0_mount import AUX, mounted


def protected(cfg):
    profile = cfg["model_presets"]["routing_profiles"]["default"]
    return {k: cfg.get(k) for k in ("tools", "tool_loop", "fs_access", "tool_exposure", "studio_spaces",
                                       "self_management", "autonomy")} | {"routing": {k: profile[k] for k in AUX}}


def questionnaire(m):
    from core.config_loader import get_config
    from core.tool_exposure import resolve
    from core.tool_runtime.policy import tool_enabled_for_character

    page = m.page()
    assert m.login(page, onboarding=True)
    before = protected(m.disk())
    denied = resolve("path_c")
    assert not tool_enabled_for_character("get_time", "fixture_a")
    keep = page.locator('input[name="ob-tools"][value="no"]')
    checks = {"initial_keep": keep.is_checked()}
    keep.check()
    for n in (1, 2):
        page.locator("#ob-display-name").fill(f"Fixture {n}")
        with page.expect_response(lambda r: r.url.endswith("/settings/onboarding") and r.request.method == "PUT") as reply:
            page.locator("#ob-submit-btn").click()
        page.locator("#ob-submit-btn:enabled").wait_for()
        code = reply.value.status
        assert code == 200, code
        assert m.disk()["user"]["display_name"] == f"Fixture {n}"
        after = protected(m.disk())
        changed = [key for key in before if after[key] != before[key]]
        _, _, _, fields, bulk = m.writes[-1]
        drift = sum(after["routing"][k] != before["routing"][k] for k in AUX)
        checks.update({f"{n}_keep": keep.is_checked(), f"{n}_unchanged": not changed,
                       f"{n}_no_bulk": not bulk, f"{n}_only_dirty": fields == ["user_display_name"],
                       f"{n}_consumer": resolve("path_c") == denied and not tool_enabled_for_character("get_time", "fixture_a"),
                       f"{n}_runtime": protected(get_config()) == before})
        print(json.dumps({"step": n, "status": code, "fields": fields, "bulk": bulk,
                          "changed": changed, "binding_drift": drift, "tool_loop": after["tool_loop"]["enabled"],
                          "fs_read": after["fs_access"]["backend_read"], "keep": keep.is_checked()}), flush=True)
        page.reload()
        page.locator("#ob-form").wait_for()
        checks[f"{n}_reload_keep"] = keep.is_checked()
        assert page.locator("#ob-display-name").input_value() == f"Fixture {n}"
    page.close()
    return checks


def failed_reload(m):
    from unittest.mock import patch

    page = m.page()
    assert m.login(page, onboarding=True)
    page.locator("#ob-display-name").fill("Saved but not applied")
    with patch("core.config_loader.reload_config", side_effect=RuntimeError("offline fixture")):
        with page.expect_response(lambda r: r.request.method == "PUT") as reply:
            page.locator("#ob-submit-btn").click()
        assert reply.value.status == 503
        page.locator("#ob-submit-status.ob-status-err").wait_for()
        assert "已写入" in page.locator("#ob-submit-status").inner_text()
    assert m.disk()["user"]["display_name"] == "Saved but not applied"
    assert page.locator("#ob-result-list").is_hidden()
    page.close()
    return {"saved_not_applied": True}


def cancel_bulk(m):
    page = m.page()
    assert m.login(page)
    page.locator('a[data-page="module-workbench"]').click()
    button = page.locator("#workbench-enable-internal-tools")
    button.wait_for()
    before = protected(m.disk())
    writes = len(m.writes)
    button.click()
    dialog = page.locator("dialog.pk-permission-preview")
    dialog.wait_for()
    assert "get_time" in dialog.text_content() and "仅此角色" in dialog.text_content()
    assert not dialog.get_by_role("checkbox").count()
    assert "fixture_a" in dialog.text_content()
    dialog.get_by_role("button", name="取消", exact=True).click()
    dialog.wait_for(state="detached")
    delta = sum(not row[1].endswith("/preview") for row in m.writes[writes:])
    changed = before != protected(m.disk())
    print(json.dumps({"without_confirmation": {"write_count": delta, "changed": changed}}), flush=True)
    page.close()
    return {"cancel_no_write": delta == 0, "cancel_preserves": not changed}


def explicit_review(m):
    from core.autonomy import store
    from core.tool_runtime.policy import tool_enabled_for_character
    page = m.page()
    page.set_viewport_size({"width": 360, "height": 800})
    assert m.login(page, onboarding=True)
    assert all(key in page.locator("#ob-route-summary").inner_text() for key in ("helper-a", "helper-b"))
    page.locator('input[name="ob-multi-routing"][value="no"]').check()
    page.locator('input[name="ob-tools"][value="yes"]').check()
    before = m.file.read_bytes()
    role = store.load("10001", "fixture_a")["config"]
    submit = page.locator("#ob-submit-btn")
    dialog = page.locator("dialog.pk-permission-preview")
    submit.click()
    dialog.wait_for()
    content = dialog.text_content()
    assert all(task + ":" in content for task in AUX)
    assert "helper-a → primary" in content and "helper-b → primary" in content
    assert "get_time" in content and "fixture_a" in content
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    option = dialog.get_by_role("checkbox")
    assert not option.is_checked()
    page.keyboard.press("Escape")
    dialog.wait_for(state="detached")
    assert m.file.read_bytes() == before
    page.locator("#ob-display-name").fill("Kept draft")
    submit.click()
    dialog.wait_for()
    from admin.config_control import read_config_file, write_config_file
    external = read_config_file(m.file)
    external["user"]["display_name"] = "Other editor"
    write_config_file(m.file, external)
    updated = m.file.read_bytes()
    with page.expect_response(lambda r: r.request.method == "PUT") as conflict:
        dialog.locator(".btn-primary").click()
    assert conflict.value.status == 409
    page.locator("#ob-submit-status.ob-status-err").wait_for()
    assert page.locator("#ob-display-name").input_value() == "Kept draft"
    assert m.file.read_bytes() == updated
    assert store.load("10001", "fixture_a")["config"] == role
    submit.click()
    dialog.wait_for()
    with page.expect_response(lambda r: r.request.method == "PUT") as result:
        dialog.locator(".btn-primary").click()
    assert result.value.status == 200, result.value.status
    page.locator("#ob-submit-status.ob-status-ok").wait_for()
    assert page.locator('input[name="ob-tools"][value="no"]').is_checked()
    assert page.locator('input[name="ob-multi-routing"][value="keep"]').is_checked()
    assert store.load("10001", "fixture_a")["config"] == role
    assert set(protected(m.disk())["routing"].values()) == {"primary"}
    assert tool_enabled_for_character("get_time", "fixture_a")
    page.close()

    page = m.page()
    assert m.login(page)
    page.locator('a[data-page="module-workbench"]').click()
    page.locator("#workbench-enable-internal-tools").click()
    dialog = page.locator("dialog.pk-permission-preview")
    dialog.wait_for()
    assert "仅此角色" in dialog.text_content() and "fixture_a" in dialog.text_content()
    assert not dialog.get_by_role("checkbox").count()
    unchanged = m.file.read_bytes()
    with page.expect_response(lambda r: r.url.endswith("/enable-all-internal")) as reply:
        dialog.locator(".btn-primary").click()
    assert reply.value.status == 200, reply.value.status
    assert m.file.read_bytes() == unchanged
    after = store.load("10001", "fixture_a")["config"]
    assert set(after["tools"]) - set(role.get("tools", {})) == set(reply.value.json()["autonomy_changed"])
    assert len(reply.value.json()["autonomy_changed"]) > 0
    assert store.load("10001", "fixture_b")["config"] == role
    assert after["enabled"] == role["enabled"]
    page.close()
    return {"narrow_review_cancel": True, "stale_preserves_draft": True, "confirm_global_only": True,
            "confirm_routes": True, "confirm_explicit_role_only": True}


def scoped_workbench(m):
    from core.autonomy import store
    page = m.page()
    assert m.login(page)
    page.set_default_timeout(30000)
    home = page.locator('a[data-page="module-workbench"]')
    button = page.locator("#workbench-enable-internal-tools")
    picker = page.locator("#feature-flag-context")
    dialog = page.locator("dialog.pk-permission-preview")
    current = m.file.read_bytes()
    active = store.load("10001", "fixture_a")["config"]
    inactive = store.load("10001", "fixture_b")["config"]
    home.click()
    for value in ("fixture_b", ""):
        page.locator("#page-module-workbench button[data-action-args*='workbench-features']").click()
        page.locator(".ia-drawer-row").first.click()
        picker.wait_for()
        with page.expect_response(lambda r: "/settings/feature-flags" in r.url and r.request.method == "GET"):
            picker.select_option(value)
        page.wait_for_function("v => !document.querySelector('#feature-center-list [inert]') && document.querySelector('#feature-flag-context').value===v", arg=value)
        home.click()
        button.click()
        dialog.wait_for()
        assert not dialog.get_by_role("checkbox").count()
        if value:
            assert "仅此角色" in dialog.text_content() and "fixture_b" in dialog.text_content()
            assert "全局 · 所有角色" not in dialog.text_content()
        else:
            assert "全局 · 所有角色" in dialog.text_content() and "仅此角色" not in dialog.text_content()
        with page.expect_response(lambda r:r.url.endswith("/enable-all-internal")) as saved:
            dialog.locator(".btn-primary").click()
        assert saved.value.status == 200
        result = saved.value.json()
        assert store.load("10001", "fixture_a")["config"] == active
        if value:
            assert result["target"] == {"mode": "character", "char_id": "fixture_b"}
            assert result["autonomy_changed"]
            assert m.file.read_bytes() == current
            assert store.load("10001", "fixture_b")["config"] != inactive
            inactive = store.load("10001", "fixture_b")["config"]
        else:
            assert result["target"] == {"mode": "global"} and not result["autonomy_changed"]
            assert store.load("10001", "fixture_b")["config"] == inactive
    page.close()
    return {"explicit_editor_role": True, "explicit_global_workbench": True}


def identities(m):
    from admin.token_registry import create_token, set_disabled
    from admin.config_control import read_config_file, write_config_file
    from core.config_loader import reload_config
    owner = create_token("fixture-owner", scopes=["profile:owner-input"], expires_at="2099-01-01T00:00:00Z")
    read = create_token("fixture-read", scopes=["memory.read"])
    checks = {}
    for unified, token, expected in [(True, owner, True), (False, owner, False), (True, read, False)]:
        cfg = read_config_file(m.file)
        cfg["admin"]["unified_owner_auth"] = unified
        write_config_file(m.file, cfg)
        reload_config()
        response = m.api.get("/settings/onboarding", headers={"Authorization": "Bearer " + token})
        assert response.status_code == (200 if expected else 403), response.status_code
        if not expected:
            assert "chat_model" not in response.text
        for onboarding in (False, True):
            page = m.page()
            visible = m.login(page, token=token, onboarding=onboarding)
            key = f"{'owner' if token == owner else 'read'}_{'unified' if unified else 'strict'}_{'form' if onboarding else 'panel'}"
            checks[key] = visible == expected
            print(json.dumps({"identity": key, "api": response.status_code, "ui_allowed": visible}), flush=True)
            page.close()
    admin = {"Authorization": "Bearer " + m.key}
    malformed = m.api.post("/auth/tokens", headers=admin, json={
        "label": "invalid-expiry", "profile": "panel", "expires_at": "invalid-date"
    })
    checks["reject_invalid_date"] = malformed.status_code == 422
    checks["invalid_date_not_saved"] = all(
        rec["label"] != "invalid-expiry" for rec in m.api.get("/auth/tokens", headers=admin).json()["tokens"])
    print(json.dumps({"invalid_date_status": malformed.status_code}), flush=True)
    expired = create_token("expired", scopes=["profile:panel"], expires_at="2000-01-01T00:00:00+00:00")
    disabled = create_token("disabled", scopes=["profile:panel"])
    set_disabled("disabled", True)
    from admin import token_registry
    import secrets
    broken = secrets.token_hex(32)
    records = token_registry._read_raw()
    records.append({"label": "wrong-date", "hash": token_registry.hash_token(broken),
                    "scopes": ["profile:panel"], "expires_at": "wrong-date"})
    token_registry._write_raw(records)
    for state, token in (("expired", expired), ("disabled", disabled), ("wrong-date", broken)):
        from admin.auth import reset_rate_limit_state_for_test
        reset_rate_limit_state_for_test()
        rejected = m.api.get("/settings/onboarding", headers={"Authorization": "Bearer " + token})
        checks[f"{state}_api"] = rejected.status_code == 401 and "chat_model" not in rejected.text
        for onboarding in (False, True):
            page = m.page()
            checks[f"{state}_{'form' if onboarding else 'panel'}"] = not m.login(page, token=token, onboarding=onboarding)
            page.close()
    checks.update(token_page(m))
    return checks


def token_page(m):
    checks = {}
    page = m.page()
    assert m.login(page)
    page.locator("#admin-search-btn").click()
    page.locator("#admin-command-input").fill("登录密钥")
    page.locator("#admin-command-results button").filter(has_text="登录密钥").first.click()
    body = page.locator("#at-table-body")
    body.get_by_text("fixture-owner", exact=True).wait_for()
    for label, state in (("fixture-owner", "统一登录"), ("fixture-read", "无管理权限"),
                         ("expired", "已过期"), ("disabled", "已停用"), ("wrong-date", "到期时间无效")):
        row = body.locator("tr").filter(has_text=label).first
        checks["status_" + label] = state in row.inner_text()
    checks["valid_until"] = "2099-01-01" in body.inner_text()
    page.locator("#page-auth-tokens details summary").first.click()
    checks["bootstrap"] = "部署密钥" in page.locator("#at-capability-summary").inner_text()
    page.close()
    return checks


if __name__ == "__main__":
    with mounted(lambda method, path: (method, path) in {
        ("POST", "/settings/onboarding/preview"), ("POST", "/settings/tools/enable-all-internal/preview"),
        ("PUT", "/settings/onboarding"), ("POST", "/settings/tools/enable-all-internal"),
    }) as m:
        from core.config_loader import reload_config
        original = m.file.read_bytes()
        checks = questionnaire(m)
        m.file.write_bytes(original)
        reload_config()
        checks.update(failed_reload(m))
        m.file.write_bytes(original)
        reload_config()
        checks.update(cancel_bulk(m))
        m.file.write_bytes(original)
        reload_config()
        checks.update(identities(m))
        checks.update(explicit_review(m))
        checks.update(scoped_workbench(m))
        failures = [k for k, ok in checks.items() if not ok]
        print(json.dumps({"checks": len(checks), "failed": failures, "js_errors": m.errors}))
        assert not failures and not m.errors
