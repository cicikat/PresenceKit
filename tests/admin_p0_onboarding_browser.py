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


def cancel_bulk(m):
    page = m.page()
    assert m.login(page)
    page.locator('a[data-page="module-workbench"]').click()
    button = page.locator("#workbench-enable-internal-tools")
    button.wait_for()
    before = protected(m.disk())
    writes = len(m.writes)
    button.click()
    page.wait_for_timeout(350)
    # Native confirms are dismissed by the harness. If a preview opens,
    # close it through its cancel button. Never approve grants in this test.
    cancel = page.get_by_role("button", name="取消", exact=True)
    if cancel.count() and cancel.first.is_visible():
        cancel.first.click()
    page.wait_for_timeout(150)
    delta = len(m.writes) - writes
    changed = before != protected(m.disk())
    print(json.dumps({"without_confirmation": {"write_count": delta, "changed": changed}}), flush=True)
    page.close()
    return {"cancel_no_write": delta == 0, "cancel_preserves": not changed}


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
    for state, token in (("expired", expired), ("disabled", disabled)):
        rejected = m.api.get("/settings/onboarding", headers={"Authorization": "Bearer " + token})
        checks[f"{state}_api"] = rejected.status_code == 401 and "chat_model" not in rejected.text
        for onboarding in (False, True):
            page = m.page()
            checks[f"{state}_{'form' if onboarding else 'panel'}"] = not m.login(page, token=token, onboarding=onboarding)
            page.close()
    return checks


if __name__ == "__main__":
    with mounted(lambda method, path: (method, path) in {
        ("PUT", "/settings/onboarding"), ("POST", "/settings/tools/enable-all-internal"),
    }) as m:
        from core.config_loader import reload_config
        original = m.file.read_bytes()
        checks = questionnaire(m)
        m.file.write_bytes(original)
        reload_config()
        checks.update(cancel_bulk(m))
        m.file.write_bytes(original)
        reload_config()
        checks.update(identities(m))
        failures = [k for k, ok in checks.items() if not ok]
        print(json.dumps({"checks": len(checks), "failed": failures, "js_errors": m.errors}))
        assert not failures and not m.errors
