"""Exercise the service drawers and verify that editing a preset cannot switch live models."""
import yaml
from playwright.sync_api import expect

from tests.admin_p0_mount import ORIGIN, mounted


def open_section(page, area, label):
    page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill("模型与服务")
    page.locator("#admin-command-results button").filter(has_text="模型与服务").first.click()
    page.locator(f'[data-action="openAreaDrawer"][data-action-args*="services-{area}"]:visible').first.click()
    page.locator(".ia-drawer-row:visible").filter(has_text=label).first.click()


def main():
    asset = "/character/fixture_a/asset-bindings"
    with mounted(lambda method, path: (method, path) in {
        ("PUT", "/settings/embedding"), ("PATCH", asset),
        ("PUT", "/stt-presets/presets/sample"), ("PUT", "/image-presets/presets/sample"),
    }) as m:
        from core.config_loader import reload_config
        from core.output.voice_adapter import resolve_tts_config

        cfg = m.disk()
        cfg["tts"] = {"enabled": True, "presets": {"quiet": {"enabled": False}}}
        cfg["embedding"] = {
            "provider_kind": "openai_compat", "base_url": "https://one.invalid",
            "model": "original", "dim": 128, "api_key": "fixture-original-secret",
        }
        m.file.write_text(yaml.safe_dump(cfg), encoding="utf8")
        reload_config()
        page = m.page()
        page.goto(ORIGIN)
        page.reload()
        assert m.login(page)
        open_section(page, "text", "Presets")
        text = page.locator('[data-layout-key="model-text"]')
        expect(text.locator("#mr-presets-body")).to_be_visible()
        expect(text.locator('[data-action="jumpToMonologueCategory"]')).to_be_visible()
        for phrase in ("子代理靠原生", "最近一次独白", "路由说明", "一个 preset 就是"):
            expect(text).not_to_contain_text(phrase)
        # Shared translations must stay intact on the services landing page.
        landing = page.locator('#page-module-services [data-i18n="routing.image_presets_hint"]')
        expect(landing).to_contain_text("命名图像连接")
        open_section(page, "vision", "Routing")
        vision = page.locator('[data-layout-key="model-vision"]')
        expect(vision.locator("#chat-native")).to_be_visible()
        expect(vision.locator("#chat-native").locator("..")).to_have_text("优先让聊天模型直接看图")
        expect(vision.locator("#chat-index").locator("..")).to_have_text("回复后用独立连接生成检索描述")
        expect(vision.locator("#image-fallback-chat_upload").locator("..")).not_to_contain_text("主连接不可达")
        for phrase in ("命名图像连接", "每行自选", "两者均使用 OpenAI Chat Completions"):
            expect(vision).not_to_contain_text(phrase)
        expect(vision.locator('#vision-api-protocol option[value="chat_completions"]')).to_have_text("OpenAI Chat Completions")
        expect(landing).to_contain_text("命名图像连接")
        # A discarded OCR draft must not appear in the next vision connection.
        create = vision.locator('[data-action="openCreateImagePreset"]')
        dialog = page.locator("#vision-image-editor")
        expect(dialog).to_be_hidden()
        create.click()
        page.locator("#image-preset-kind").select_option("ocr")
        page.locator("#ocr-model").fill("discard")
        page.locator("#ocr-api-key").fill("fixture-discard")
        page.keyboard.press("Escape")
        expect(create).to_be_focused()
        expect(page.locator("#ocr-api-key")).to_have_value("")
        assert not m.writes
        create.click()
        expect(page.locator("#ocr-model")).to_have_value("")
        page.locator("#image-preset-name").fill("sample")
        page.locator("#vision-model-select").fill("fixture-vision")
        page.locator("#vision-base-url").fill("https://vision.invalid/v1")
        page.locator("#vision-api-key").fill("fixture-vision-key")
        dialog.locator('[data-action="saveImagePreset"]').click()
        expect(dialog).to_be_hidden()
        page.locator("#vision-connections-body tr").filter(has_text="sample").locator('[data-action=editImagePreset]').click()
        expect(page.locator("#vision-model-select")).to_have_value("fixture-vision")
        expect(page.locator("#vision-api-key")).to_have_value("")
        dialog.locator('[data-action=cancelModelEditor]').click()
        open_section(page, "generation", "Presets")
        page.locator('[data-action=editImageGeneration]').first.click()
        expect(page.locator("#ig-name")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("#ig-editor")).to_be_hidden()
        open_section(page, "stt", "Routing")
        expect(page.locator("#stt-route")).to_be_visible()
        expect(page.locator("#stt-fallback")).to_be_visible()
        # Saving a connection must not assign the speech route.
        route = page.locator("#stt-route").input_value()
        page.locator('[data-action=newSttConnection]').click()
        for key, value in (("name", "sample"), ("url", "https://speech.invalid/v1"),
                           ("model", "fixture-speech"), ("key", "fixture-speech-key")):
            page.locator("#stt-" + key).fill(value)
        page.locator('[data-action=saveSttConnection]').click()
        expect(page.locator("#stt-editor")).to_be_hidden()
        expect(page.locator("#stt-saved")).to_have_value("sample")
        expect(page.locator("#stt-route")).to_have_value(route)
        page.locator('[data-action=editSttConnection]').click()
        expect(page.locator("#stt-model")).to_have_value("fixture-speech")
        expect(page.locator("#stt-key")).to_have_value("")
        page.keyboard.press("Escape")
        open_section(page, "embedding", "Presets")
        expect(page.locator("#setup-embed-model")).to_have_value("original")
        page.locator('[data-action="newEmbeddingPreset"]').click()
        page.locator("#embed-name").fill("second")
        page.locator("#setup-embed-base-url").fill("https://two.invalid")
        page.locator("#setup-embed-model").fill("replacement")
        page.locator("#setup-embed-dim").fill("256")

        def save():
            with page.expect_response(lambda r: r.url.endswith("/settings/embedding")
                                      and r.request.method == "PUT") as response:
                page.locator('[data-action="saveSetupEmbedding"]').click()
            return response.value

        assert save().status == 422  # Never reuse the original key for a new host.
        expect(page.locator("#embed-editor")).to_be_visible()
        expect(page.locator("#embed-name")).to_have_value("second")
        page.locator("#setup-embed-api-key").fill("fixture-second-secret")
        response = save()
        assert response.ok and "fixture-second-secret" not in response.text()
        expect(page.locator("#embed-saved")).to_have_value("second")
        expect(page.locator("#embed-editor")).to_be_hidden()
        page.locator('[data-action=editEmbeddingPreset]').click()
        expect(page.locator("#setup-embed-model")).to_have_value("replacement")
        page.locator("#setup-embed-model").fill("discard")
        page.keyboard.press("Escape")
        expect(page.locator("#setup-embed-model")).to_have_value("replacement")
        assert m.disk()["embedding"]["model"] == "original"
        for name, model in [("second", "replacement"), ("default", "original")]:
            page.locator("#embed-route").select_option(name)
            with page.expect_response(lambda r: r.url.endswith("/settings/embedding")
                                      and r.request.method == "PUT") as activated:
                page.locator('[data-action="activateEmbeddingPreset"]').click()
            assert activated.value.ok
            expect(page.locator("#embed-saved")).to_have_value(name)
            expect(page.locator("#setup-embed-model")).to_have_value(model)
            assert m.disk()["embedding"]["model"] == model
        open_section(page, "tts", "Routing")
        page.locator("#tts-char-select").select_option("fixture_a")
        page.locator("#tts-card-preset").select_option("quiet")
        page.locator('[data-action="saveVoiceBinding"]').click()
        expect(page.locator("#tts-character-binding")).to_contain_text("quiet")
        assert not resolve_tts_config("fixture_a")["enabled"]
        for label, target in [("星露谷物语", "#sv-art-files"), ("陪玩游戏识别", "#setup-coplay-games-list"),
                              ("Minecraft 共玩", "#mc-reaction_enabled")]:
            page.evaluate("goto('module-workbench')")
            page.locator('#page-module-workbench [data-action-args*=game-hub]').click()
            rows = page.locator('.ia-drawer-row:visible')
            expect(rows).to_have_text(["Minecraft 共玩", "星露谷物语", "陪玩游戏识别"])
            rows.filter(has_text=label).click()
            expect(page.locator(target)).to_be_visible()
        game = page.locator('[data-layout-key="minecraft"]')
        expect(game.locator("#mc-reaction_enabled")).to_be_visible()
        expect(game.locator("#mc-reaction_enabled").locator("..")).to_have_text("开启模型快速判断")
        expect(game).not_to_contain_text("快速判断根据游戏聊天")
        expect(game).not_to_contain_text("共用 minecraft_reaction 路由")
        page.route("**/activity/minecraft/start",
                   lambda route: route.fulfill(status=409, json={"detail": "invalid_fields"}))
        game.locator('[data-action="minecraftSession"][data-action-args*=start]').click()
        expect(game.locator("#minecraft-status")).to_contain_text("重建 Minecraft 桥接容器")
        assert not m.errors, m.errors


if __name__ == "__main__":
    main()
