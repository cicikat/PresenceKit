"""Card 03: real login, settings navigation, form, reveal and role exit boundaries."""
import json
import secrets
from unittest.mock import patch

from tests.admin_p0_mount import mounted


def allowed(method, path):
    if method in {"PATCH", "DELETE"}:
        return path.startswith("/vault/credentials/")
    if method == "POST" and path.startswith("/vault/requests/"):
        return path.endswith("/cancel")
    return method == "POST" and (path == "/vault/credentials" or (
        path.startswith("/vault/credentials/") and path.endswith("/reveal")))


def open_vault(page, *, search=False):
    if search:
        page.locator("#admin-search-btn").click()
        page.locator("#admin-command-input").fill("保险箱")
        page.locator("#admin-command-results button").filter(has_text="保险箱").first.click()
    else:
        page.locator('a[data-page="module-security"]').click()
        page.locator('#page-module-security .quietlink[data-action-args*=vault]').first.click()
        page.locator(".ia-drawer-row").filter(has_text="已保存凭据").click()
    page.locator("#page-vault.active").wait_for()


def check(m):
    from core import credential_vault as vault
    checks = {}
    page = m.page()
    assert m.login(page)
    open_vault(page)
    page.locator('[data-action="vaultNewCredential"]').click()
    page.locator("#vault-f-label").fill("Fixture")
    page.locator("#vault-f-secret").fill(secrets.token_hex(24))
    page.locator('[data-action="vaultSaveCredential"]').click()
    reveal = page.locator('[data-action="vaultRevealCredential"]').first
    reveal.wait_for()
    assert len(vault.list_credentials()) == 1

    def is_clear():
        return page.evaluate("""() => {
          const box = document.getElementById('vault-reveal-box');
          return (!box || box.hidden) && !document.getElementById('vault-reveal-text')?.textContent
            && !document.getElementById('vault-f-secret')?.value;
        }""")

    def show():
        reveal.click()
        page.locator("#vault-reveal-box").wait_for()
        assert page.locator("#vault-reveal-text").evaluate("el => Boolean(el.textContent)")

    def hide_if_needed():
        if not is_clear():
            page.locator('[data-action="vaultHideReveal"]').click()

    show()
    with page.expect_response(lambda r: r.url.endswith("/vault/credentials")):
        page.locator('[data-action="loadVaultPage"]').click()
    page.wait_for_timeout(150)
    checks["refresh"] = is_clear()
    hide_if_needed()
    show()
    page.locator('a[data-page="overview"]').click()
    page.locator("#page-overview.active").wait_for()
    checks["navigate_away"] = is_clear()
    open_vault(page, search=True)
    checks["reenter"] = is_clear()
    hide_if_needed()
    show()
    page.reload()
    page.locator("#auth-overlay").wait_for(state="hidden")
    open_vault(page, search=True)
    reveal.wait_for()
    checks["document_reload"] = is_clear()
    page.clock.install()
    show()
    page.clock.fast_forward(5 * 60 * 1000)
    checks["reveal_timeout_5min"] = is_clear()
    hide_if_needed()
    m.hold_reveal = True
    with page.expect_request(lambda r: r.url.endswith("/reveal")):
        reveal.click()
    page.locator('[data-action="logout"]').click()
    page.locator("#auth-overlay").wait_for()
    assert len(m.delayed) == 1
    route, kwargs = m.delayed.pop()
    route.fulfill(**kwargs)
    m.hold_reveal = False
    page.wait_for_timeout(250)
    checks["late_after_logout"] = is_clear()
    page.locator("#key-input").fill(m.key)
    page.locator("[data-action=doLogin]").click()
    page.locator("#auth-overlay").wait_for(state="hidden")
    open_vault(page)
    checks["fresh_login"] = is_clear()
    hide_if_needed()
    show()
    page.locator('[data-action="logout"]').click()
    page.locator("#auth-overlay").wait_for()
    checks["explicit_logout"] = is_clear()
    print(json.dumps(checks), flush=True)
    page.close()

    # Request expires while the owner is filling the original form.
    with patch.object(vault, "REQUEST_TTL_S", 60):
        req = vault.create_request(label="Expiring fixture")
    page = m.page()
    assert m.login(page)
    open_vault(page)
    page.locator('[data-action="vaultFillFromRequest"]').click()
    page.locator("#vault-f-secret").fill(secrets.token_hex(24))
    before = len(vault.list_credentials())
    with patch.object(vault, "time") as clock:
        clock.time.return_value = req["expires_at"] + 1
        with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/vault/credentials")) as reply:
            page.locator('[data-action="vaultSaveCredential"]').click()
        status = reply.value.status
    assert 400 <= status < 500
    delta = len(vault.list_credentials()) - before
    checks["expired_no_add"] = delta == 0
    page.locator("#vault-form-status:not(:empty)").wait_for()
    checks["failed_draft"] = is_clear() and page.locator("#vault-f-label").input_value() == "Expiring fixture"
    print(json.dumps({"expiry_status": status, "added": delta, "submitted_fields": m.writes[-1][3]}))
    page.close()
    return checks


def responsive(m, width):
    from core import credential_vault as vault

    checks = {}
    page = m.page()
    page.set_viewport_size({"width": width, "height": 820})
    assert m.login(page)
    if width != 1440:
        page.locator("#admin-theme-toggle").click()
    page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill("保险箱")
    page.keyboard.press("Enter")
    page.locator("#page-vault.active").wait_for()
    action = lambda name: page.locator('[data-action="vault' + name + '"]').first
    reveal = action("RevealCredential")
    reveal.wait_for()
    checks["theme"] = page.evaluate("document.body.dataset.adminTheme") == ("day" if width == 1440 else "night")
    checks["layout"] = page.evaluate("""() => [document.documentElement, document.querySelector('main'),
        document.querySelector('#page-vault')].every(n => n.scrollWidth <= n.clientWidth + 1)""")
    reveal.press("Enter")
    page.locator("#vault-reveal-box").wait_for()
    checks["hide_focus"] = action("HideReveal").evaluate("el => el === document.activeElement")
    page.keyboard.press("Enter")
    checks["hide_return"] = reveal.evaluate("el => el === document.activeElement")
    checks["cleared"] = page.locator("#vault-reveal-text").evaluate("el => !el.textContent")
    action("EditCredential").press("Enter")
    checks["edit_focus"] = page.locator("#vault-f-label").evaluate("el => el === document.activeElement")
    page.locator("#vault-f-secret").fill(secrets.token_hex(16))
    action("CancelEdit").press("Enter")
    checks["cancel_clear"] = page.locator("#vault-f-secret").evaluate("el => !el.value")
    checks["cancel_return"] = action("EditCredential").evaluate("el => el === document.activeElement")
    page.clock.install()
    action("EditCredential").click()
    page.locator("#vault-f-secret").fill(secrets.token_hex(16))
    page.clock.fast_forward(301000)
    checks["draft_timeout"] = page.locator("#vault-f-secret").evaluate("el => !el.value")
    page.locator("#vault-f-notes").fill("Fixture note " + str(width))
    with page.expect_response(lambda r: r.url.endswith("/vault/credentials") and r.request.method == "GET"):
        action("SaveCredential").press("Enter")
    reveal.wait_for()
    checks["changed_only"] = m.writes[-1][0] == "PATCH" and m.writes[-1][3] == ["notes"]
    checks["reread"] = vault.list_credentials()[0]["notes"] == "Fixture note " + str(width)
    page.close()
    print(json.dumps({"width": width, "checks": len(checks), "failed": [k for k, v in checks.items() if not v]}), flush=True)
    return checks


def requests_and_consumer(m):
    from core import credential_vault as vault

    checks = {}
    cancel = vault.create_request(label="Discard fixture")
    request = vault.create_request(label="Keep fixture", kind="token", url="https://fixture.invalid/")
    page = m.page()
    assert m.login(page)
    open_vault(page)
    pending = page.locator('[data-action="vaultFillFromRequest"]')
    before = len(vault.list_credentials())
    pending.first.wait_for()
    page.locator('[data-action="vaultCancelRequest"]').first.click()
    page.wait_for_function("""() => document.querySelectorAll('[data-action="vaultFillFromRequest"]').length === 1""")
    checks["cancelled"] = (vault.get_request(cancel["credential_request_id"])["status"] == "cancelled"
                            and len(vault.list_credentials()) == before)
    pending.first.click()
    checks["pinned"] = all(page.locator("#vault-f-" + key).is_disabled() for key in ("label", "url", "kind"))
    page.locator("#vault-f-secret").fill(secrets.token_hex(24))
    save = page.locator('[data-action="vaultSaveCredential"]')
    save.scroll_into_view_if_needed()
    box = save.bounding_box()
    write_count = len(m.writes)
    with page.expect_response(lambda r: r.url.endswith("/vault/credentials") and r.request.method == "GET"):
        page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.locator("#vault-table-body tr").filter(has_text="Keep fixture").wait_for()
    state = vault.get_request(request["credential_request_id"])
    checks["one_binding"] = (len(vault.list_credentials()) == before + 1 and state["status"] == "submitted"
                             and len(m.writes) == write_count + 1)
    checks["no_pending"] = not vault.list_pending_requests() and page.locator("#vault-pending-banner").is_hidden()
    credential = state["submitted_credential_id"]
    checks["consumer"] = bool(vault.build_injection([credential])["env"])
    for idx in range(16):
        vault.create_credential(label=f"Row {idx}", secret_value=secrets.token_hex(16))
    page.locator('[data-action="loadVaultPage"]').click()
    row = page.locator("#vault-table-body tr").filter(has_text="Row 15")
    toggle = row.locator('[data-action="vaultToggleEnabled"]')
    toggle.scroll_into_view_if_needed()
    top = page.evaluate("document.querySelector('main').scrollTop")
    toggle.press("Enter")
    row.get_by_text("已停用").wait_for()
    checks["stable_scroll"] = top > 0 and abs(page.evaluate("document.querySelector('main').scrollTop") - top) <= 2
    checks["stable_focus"] = toggle.evaluate("el => el === document.activeElement")
    checks["toggle_only"] = m.writes[-1][3] == ["enabled"] and not vault.list_credentials()[-1]["enabled"]
    page.close()
    return checks


if __name__ == "__main__":
    with mounted(allowed) as m:
        results = check(m)
        for width in (1440, 480, 360):
            results.update({f"{width}.{k}": v for k, v in responsive(m, width).items()})
        results.update(requests_and_consumer(m))
        failed = [name for name, passed in results.items() if not passed]
        print(json.dumps({"checks": len(results), "failed": failed, "js_errors": m.errors}))
        assert not failed and not m.errors
