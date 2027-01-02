"""python -B -m tests.admin_g2_voice_browser; local mounted app, no audio."""
from urllib.parse import urlsplit

import yaml

from tests.admin_p0_mount import mounted

A, B = "fixture_a", "fixture_b"
ASSET = f"/character/{A}/asset-bindings"


def search(page, target):
    if page.locator("#admin-search-btn").is_visible():
        page.locator("#admin-search-btn").click()
    else:
        page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill("model-routing" if target == "角色绑定与形象" else "tts-emotion-enabled")
    page.locator("#admin-command-results button").first.click()
    page.locator("#page-model-routing").wait_for()
    section = "model-role" if target == "角色绑定与形象" else "model-tts"
    if not page.locator(f'[data-layout-key="{section}"]').is_visible():
        page.evaluate("section => goto('model-routing',{section})", section)


def exercise(m, width, theme):
    from core.config_loader import reload_config
    from core.output.voice_adapter import get_provider_config, resolve_tts_config
    cfg = m.disk()
    cfg["tts"] = {
        "api_url": "https://node.invalid", "ref_audio": "fixture.wav", "enabled": True,
        "desktop_enabled": True, "auto_play": {"chat": True, "desktop_pet": False},
        "presets": {"quiet": {"enabled": False, "ref_audio": "quiet.wav"}},
    }
    m.file.write_text(yaml.safe_dump(cfg), encoding="utf8")
    reload_config()
    page = m.page()
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f'localStorage.setItem("presencekit_admin_theme","{theme}")')
    assert m.login(page)
    search(page, "角色声音")
    select = page.locator("#tts-char-select")
    select.wait_for()
    print("loaded page", width, theme, flush=True)
    save = page.locator("[data-action=saveTtsConfig]")
    status = page.locator("#tts-provider-status")
    preview = page.locator("[data-action=testTtsConfig]")
    bar = page.locator("#tts-desktop-enabled")
    url = page.locator("#tts-api-url")

    def loaded(id):
        page.wait_for_function("""id => document.querySelector('#tts-char-select').value === id &&
            !document.querySelector('[data-action=saveTtsConfig]').disabled &&
            !!document.querySelector('#tts-playback').textContent""", arg=id)

    def save_changes():
        save.scroll_into_view_if_needed()
        top = save.bounding_box()["y"]
        with page.expect_response(lambda res: res.request.method == "PUT" and urlsplit(res.url).path == "/tts-config"):
            save.click()
        page.wait_for_function("() => document.querySelector('#tts-save-status').textContent.includes('已保存')")
        assert abs(top - save.bounding_box()["y"]) < 140

    loaded(A)
    assert bar.is_hidden() and preview.is_enabled()
    assert page.evaluate("document.documentElement.dataset.adminTheme") == theme
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    select.select_option("")
    loaded("")
    assert bar.is_visible() and bar.is_checked()
    page.locator("#tts-enabled").focus()
    page.keyboard.press("Space")
    save_changes()
    assert preview.is_disabled() and "全局" in status.text_content()
    select.select_option(A)
    loaded(A)
    page.locator("#tts-enabled").check()
    save_changes()
    assert m.writes[-1][3] == ["char_id", "enabled"]
    assert preview.is_disabled() and "全局" in status.text_content()
    assert not resolve_tts_config(A)["enabled"]
    page.locator("#tts-go-global").click()
    loaded("")
    page.locator("#tts-enabled").check()
    save_changes()
    select.select_option(B)
    loaded(B)
    assert preview.is_enabled()
    pending = []

    def hold(route):
        pending.append(route)

    page.route("**/tts-config?char_id=fixture_a", hold, times=1)
    select.select_option(A)
    page.wait_for_function("document.querySelector('[data-action=saveTtsConfig]').disabled")
    select.select_option(B)
    loaded(B)
    assert pending
    m.serve(pending.pop())
    assert select.input_value() == B
    page.route("**/tts-config?char_id=fixture_a",
               lambda r: r.fulfill(status=503, json={"detail": "scope read failed"}), times=1)
    select.select_option(A)
    page.wait_for_function("document.querySelector('#tts-character-binding').textContent.includes('503')")
    assert save.is_disabled() and preview.is_disabled() and url.input_value() == ""
    select.select_option(B)
    loaded(B)
    assert url.is_hidden()
    page.locator("#tts-advanced-panel").click()
    assert page.locator("#tts-provider-api-key").evaluate("e=>e===document.activeElement")
    url.fill("https://discard.invalid")
    page.keyboard.press("Escape")
    assert url.is_hidden() and url.input_value() == "https://node.invalid"
    page.locator('[data-action=editVoicePreset]').first.click()
    page.route("**/tts-config", lambda r: r.fulfill(status=503, json={"detail": "fixture rejection"}), times=1)
    url.fill("https://rejected.invalid")
    page.locator("[data-action=saveVoiceEditor]").click()
    page.wait_for_function("document.querySelector('#tts-save-status').textContent.includes('失败')")
    assert url.input_value() == "https://rejected.invalid" and save.is_enabled()
    assert get_provider_config(resolve_tts_config(B))[1]["api_url"] == "https://node.invalid"
    assert url.is_visible()
    page.locator("#tts-editor [data-action=cancelModelEditor]").click()
    assert url.input_value() == "https://node.invalid"

    search(page, "角色绑定与形象")
    chooser = page.locator("#binding-character")
    chooser.select_option(A)
    card = page.locator('[data-binding-asset="tts_preset"]')
    page.locator('[aria-controls=binding-assets-editor]').click()
    card.fill("quiet")
    page.wait_for_function("document.querySelector('#voice-card-preview')?.textContent.includes('quiet')")
    page.locator('[data-action=saveRoleAssets]').click()
    page.wait_for_function("!document.querySelector('#binding-character').disabled")
    assert m.writes[-1][1:4] == (ASSET, 200, ["tts_preset"])
    search(page, "角色声音")
    loaded(A)
    assert page.locator("#tts-inherit").is_visible() and preview.is_enabled()
    assert "quiet" in page.locator("#tts-inherit-preview").text_content()
    page.locator("#tts-inherit").click()
    page.wait_for_function("document.querySelector('#tts-inherit').hidden")
    assert not resolve_tts_config(A)["enabled"] and resolve_tts_config(B)["enabled"]
    assert preview.is_disabled() and "角色" in status.text_content()
    search(page, "角色绑定与形象")
    page.locator('[aria-controls=binding-assets-editor]').click()
    assert card.input_value() == "quiet"
    card.fill("")
    page.wait_for_function("document.querySelector('#voice-card-preview')?.textContent.includes('全局默认')")
    page.locator('[data-action=saveRoleAssets]').click()
    page.wait_for_function("!document.querySelector('#binding-character').disabled")
    assert resolve_tts_config(A)["enabled"] and m.writes[-1][3] == ["tts_preset"]
    page.reload()
    page.locator("#app").wait_for()
    search(page, "角色声音")
    loaded(A)
    assert preview.is_enabled() and "全局" in page.locator("#tts-character-binding").text_content()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not m.errors, m.errors
    print("PASS", width, theme, "mounted FastAPI, selective writes, switch, rollback, rebind, inherit, clear")
    page.close()


if __name__ == "__main__":
    with mounted(lambda method, path: (method, path) in {("PUT", "/tts-config"), ("PATCH", ASSET)}) as mount:
        try:
            for w, mode in ((1440, "day"), (480, "night"), (360, "day"), (360, "night")):
                exercise(mount, w, mode)
        except BaseException:
            print("page errors", mount.errors, "writes", mount.writes[-3:])
            raise
