"""Real Chromium/production admin assets; synthetic API data, no production writes."""
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(width=1440):
    root = Path(__file__).resolve().parents[1]
    output = root / f".tmp/image-generation-294/{width}"
    output.mkdir(parents=True, exist_ok=True)
    handler = partial(SimpleHTTPRequestHandler, directory=str(root / "admin"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    catalog = {"enabled": False, "default_preset": "", "presets": {}}
    binding = {"image_gen": None}
    writes = []
    reference = {"configured": False}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def route(request):
            from urllib.parse import urlsplit
            url = urlsplit(request.request.url).path
            if urlsplit(request.request.url).netloc != f"127.0.0.1:{server.server_port}":
                return request.abort()
            if url.startswith("/static/"):
                return request.continue_()
            method = request.request.method
            if url == "/image-gen-presets/character-reference/fixture":
                if method == "PUT":
                    assert b"image/png" in request.request.post_data_buffer
                    reference["configured"] = True
                if method == "DELETE":
                    reference["configured"] = False
                return request.fulfill(json=reference)
            if url == "/image-gen-presets/character-reference/fixture/preview":
                import base64
                return request.fulfill(content_type="image/png", body=base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aF2QAAAAASUVORK5CYII="
                ))
            body = request.request.post_data_json if request.request.post_data else {}
            result = {}
            if method != "GET":
                writes.append((method, url, body))
            if url == "/image-gen-presets":
                result = catalog
            elif url == "/characters":
                result = {"characters": [{"id": "fixture", "label": "Fixture"}], "active_id": "fixture"}
            elif url == "/character/fixture/asset-bindings":
                if method == "PATCH":
                    binding.update(body)
                result = binding
            elif url == "/image-gen-presets/discover":
                if body.get("provider_kind") == "auto":
                    return request.fulfill(status=503, json={"detail": "private-discovery-detail"})
                result = {"status": "ok", "models": ["fixture-image-model", "other-model"]}
            elif url == "/image-gen-presets/presets/auto_fixture/capabilities" and method == "DELETE":
                preset = catalog["presets"]["auto_fixture"]
                result = {"ok": True, "cleared": len(preset["capabilities"])}
                preset["capabilities"] = []
            elif url == "/image-gen-presets/presets/auto_fixture/test":
                preset = catalog["presets"]["auto_fixture"]
                attempt = sum(1 for op, path, _ in writes if op == "POST" and path == url)
                if attempt == 3:
                    return request.fulfill(json={"ok": False, "protocol": "images", "error_category": "authentication",
                                                 "message": "鉴权失败 · <b>401</b>"})
                if attempt == 4:
                    return request.fulfill(status=500, json={"detail": "private-error-detail"})
                model = preset["test_model"]
                hit = bool(preset.get("capabilities"))
                preset["capabilities"] = [{"model": model, "protocol": "chat", "expires_in_s": 120, "mode": "generation"},
                                          {"model": model, "protocol": "images", "expires_in_s": 80, "mode": "edit"}]
                result = {"ok": True, "protocol": "chat", "cache_hit": hit, "fallback": not hit,
                          "duration_ms": 31, "tested_model": model, "same_model": False}
            elif url.endswith("/test"):
                result = {"ok": True, "duration_ms": 12, "bytes": 100, "tested_model":"cheap-fixture", "same_model":False}
            elif url == "/image-gen-presets/prompt-constraints":
                catalog["prompt_constraints"] = body
                result = body
            elif url == "/image-gen-presets/default-preset":
                catalog.update(body)
            elif url == "/image-gen-presets/enabled":
                catalog.update(body)
            elif url.startswith("/image-gen-presets/presets/"):
                name = url.rsplit("/", 1)[-1]
                if method == "DELETE":
                    if catalog["default_preset"] == name:
                        return request.fulfill(status=409, json={"detail": "请先更换默认生图连接"})
                    del catalog["presets"][name]
                else:
                    catalog["presets"][name] = {**body, "has_api_key": bool(body.get("api_key")), "ready": True}
                    catalog["presets"][name].pop("api_key", None)
            return request.fulfill(status=200, content_type="application/json", body=json.dumps(result))

        page.route("**/*", route)
        page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.clearBrowserCache")
        cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
        page.reload()
        page.evaluate("""async () => {
          document.getElementById('auth-overlay').style.display='none';
          document.getElementById('app').style.display='flex';
          await loadPageFragment('model-routing');
          document.querySelectorAll('.page').forEach(el=>el.classList.remove('active'));
          document.getElementById('page-model-routing').classList.add('active');
          await loadImageGeneration();
        }""")
        assert page.locator('[data-layout-key="model-generation"] #image-generation-card').count() == 1
        assert page.locator('[data-layout-key="model-generation"] > div > [data-image-generation-card]').count() == 4
        page.evaluate("""() => {
          const sec = document.querySelector('[data-layout-key="model-generation"]');
          if (sec && sec.dataset.pkCollapsed === 'true') sec.querySelector(':scope > .cardhead > .pk-collapse')?.click();
          sec?.querySelectorAll('details').forEach(d => d.open = true);
        }""")
        page.get_by_text("尚未固定参考图", exact=True).wait_for()
        page.locator("#ig-reference-file").set_input_files({
            "name": "portrait.png", "mimeType": "image/png", "buffer": b"fixture",
        })
        page.get_by_role("button", name="导入 / 替换参考图").click()
        page.get_by_text("已固定参考图", exact=True).wait_for()
        page.locator("#ig-reference-preview").wait_for(state="visible")
        page.wait_for_function("document.querySelector('#ig-reference-preview').naturalWidth > 0")
        page.get_by_role("button", name="移除参考图").click()
        page.get_by_text("尚未固定参考图", exact=True).wait_for()
        page.locator("#ig-reference-preview").wait_for(state="hidden")
        page.locator('[data-action="editImageGeneration"]').click()
        editor = page.get_by_role("dialog", name="新建 Preset")
        assert editor.is_visible()
        protocol = page.locator("#ig-provider_kind")
        assert protocol.input_value() == "auto"
        for value in ["openai_compatible", "chat", "gemini", "async", "venice"]:
            protocol.select_option(value)
            assert protocol.input_value() == value
        assert not page.locator("#ig-search-field").is_visible()
        page.locator("#ig-provider_kind").select_option("runware")
        assert page.locator("#ig-search-field").is_visible()
        assert page.locator("#ig-name").is_enabled()
        page.locator("#ig-name").fill("fixture")
        page.locator("#ig-base_url").fill("https://fixture.invalid/v1")
        page.locator("#ig-api_key").fill("fixture-key")
        page.locator('[data-action="discoverImageGeneration"]').click()
        page.wait_for_function("document.querySelectorAll('#ig-models option').length === 2")
        assert page.locator("#ig-model-results").is_visible()
        page.locator("#ig-model-results").select_option("fixture-image-model")
        page.locator("#ig-model").fill("fixture-image-model")
        page.locator("#ig-description").fill("Illustrations")
        page.locator('[data-action="saveImageGeneration"]').click()
        page.wait_for_selector("#ig-list tr")
        assert not editor.is_visible()
        assert "fixture-key" not in page.locator("#ig-list").inner_text()
        page.locator("#ig-enabled").check()
        page.locator("#ig-default").select_option("fixture")
        page.locator('[data-action="saveImageGenerationRouting"]').click()
        page.wait_for_function("document.getElementById('ig-routing-status').textContent.includes('已保存')")
        page.locator("#ig-list").get_by_text("全局默认", exact=True).wait_for()
        page.locator("#ig-inherit").uncheck()
        page.locator('#ig-allowlist input[value="fixture"]').check()
        page.locator('[data-action="saveImageGenerationCharacter"]').click()
        page.locator("#ig-constraint").select_option("__custom__")
        page.locator("#ig-constraint-text").fill("semi-realistic painterly illustration, expressive brushwork")
        page.locator("#ig-constraint-name").fill("Painterly")
        page.locator('[data-action="saveImageConstraints"]').click()
        page.wait_for_function("document.getElementById('ig-constraint').value === 'Painterly'")
        assert catalog["prompt_constraints"]["selected"] == "Painterly"
        page.locator("#ig-list [data-ig-test]").click()
        page.get_by_text("连接测试成功 · cheap-fixture · 12 ms（仅验证测试模型）", exact=True).wait_for()
        page.locator("#image-generation-card").screenshot(path=str(output / "admin.png"))
        page.locator("#ig-list").get_by_role("button", name="编辑").click()
        assert page.get_by_role("dialog", name="编辑 Preset · fixture").is_visible()
        assert protocol.input_value() == "runware"
        assert not page.locator("#ig-name").is_enabled()
        assert page.locator("#ig-api_key").input_value() == ""
        assert not page.locator("#ig-model-results").is_visible()
        page.get_by_role("dialog", name="编辑 Preset · fixture").screenshot(path=str(output / "editor.png"))
        page.locator("#ig-api_key").fill("unsaved-key")
        page.locator("#ig-cancel").click()
        assert page.locator("#ig-api_key").input_value() == ""
        assert not page.locator("#ig-editor").is_visible()
        assert catalog["enabled"] and catalog["default_preset"] == "fixture"
        assert binding["image_gen"] == ["fixture"]
        page.locator("#ig-default").select_option("")
        page.locator('[data-action="saveImageGenerationRouting"]').click()
        page.locator("#ig-list").get_by_text("全局默认", exact=True).wait_for(state="hidden")
        page.locator("#ig-list").get_by_role("button", name="删除").click()
        assert page.locator("#at-confirm-modal").is_visible()
        page.locator("#at-confirm-btn").click()
        page.locator("#ig-list").get_by_text("暂无生图连接").wait_for()
        catalog["presets"]["legacy"] = {
            "provider_kind": "openai_compatible", "model": "historical", "ready": True, "has_api_key": True,
            "capabilities": [{"model": "historical", "protocol": "images", "expires_in_s": 340, "mode": "generation"}],
        }
        page.locator('#image-generation-routing [data-action="loadImageGeneration"]').click()
        page.locator("#ig-list").get_by_role("button", name="编辑").click()
        assert protocol.input_value() == "openai_compatible"
        page.locator("#ig-cancel").click()
        page.locator('[data-action="editImageGeneration"]').click()
        assert protocol.input_value() == "auto"
        page.locator("#ig-name").fill("auto_fixture")
        page.locator("#ig-base_url").fill("https://fixture.invalid/v1")
        page.locator("#ig-api_key").fill("fictional")
        page.locator("#ig-model").fill("unlisted/arbitrary-model")
        page.locator("#ig-discover-button").click()
        page.get_by_text("目录不可用，可手填模型", exact=True).wait_for()
        assert page.locator("#ig-model").input_value() == "unlisted/arbitrary-model"
        page.locator("#ig-model").fill("unlisted/another-model")
        page.locator("#ig-advanced summary").click()
        page.locator("#ig-test_model").fill("gemini-3.1-flash-lite-image")
        page.locator("#ig-test_extra").fill('{"n":1}')
        page.locator("#ig-save").click()
        test = page.locator('[data-ig-test][data-preset-name="auto_fixture"]')
        test.wait_for()
        saved = catalog["presets"]["auto_fixture"]
        assert saved["provider_kind"] == "auto" and saved["model"] == "unlisted/another-model"
        assert saved["test_extra_params"] == {"n": 1} and saved["test_model"] == "gemini-3.1-flash-lite-image"
        page.locator("#ig-constraint-text").fill("unsaved draft")
        test.click()
        page.get_by_text("连接测试成功 · Chat · 已切换协议 · gemini-3.1-flash-lite-image · 31 ms（仅验证测试模型）",
                         exact=True).wait_for()
        cache = page.locator("#ig-cache-auto_fixture")
        cache.get_by_text("协议缓存 · 2").click()
        cache.get_by_text("gemini-3.1-flash-lite-image · 生成 · Chat · 剩余 2 分钟").wait_for()
        cache.get_by_text("gemini-3.1-flash-lite-image · 编辑 · Images · 剩余 2 分钟").wait_for()
        test.click()
        page.locator("#ig-test-auto_fixture").get_by_text("命中缓存").wait_for()
        assert page.locator("#ig-list .tbl-wrap").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        page.locator("#image-generation-card").screenshot(path=str(output / "cache.png"))
        cache.get_by_role("button", name="清除此连接缓存").click()
        cache.get_by_text("协议缓存 · 0").wait_for()
        page.get_by_text("已清除 2 条缓存", exact=True).wait_for()
        assert page.locator("#ig-constraint-text").input_value() == "unsaved draft"
        assert len(catalog["presets"]["legacy"]["capabilities"]) == 1
        assert [(m, u) for m, u, _ in writes if m == "DELETE" and u.endswith("/capabilities")] == [
            ("DELETE", "/image-gen-presets/presets/auto_fixture/capabilities")]
        test.click()
        page.get_by_text("鉴权失败 · <b>401</b> · Images", exact=True).wait_for()
        assert not page.locator("#ig-test-auto_fixture b").count()
        test.click()
        page.get_by_text("请求未确认，请勿重复测试").wait_for()
        assert "private-" not in page.locator("#ig-list").inner_text()
        page.reload()
        page.evaluate("""async () => {
          document.getElementById('auth-overlay').style.display='none';
          document.getElementById('app').style.display='flex';
          await goto('module-services');
        }""")
        page.locator('[data-action-args*="services-generation"]').click()
        page.locator(".ia-drawer-row").filter(has_text="Presets · 生图连接").click()
        page.locator('[data-action="editImageGeneration"]').click()
        assert protocol.input_value() == "auto"
        assert page.locator("#ig-editor .modal").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        page.locator("#ig-cancel").click()
        page.locator('button[data-preset-name="auto_fixture"]').filter(has_text="编辑").click()
        assert page.locator("#ig-model").input_value() == "unlisted/another-model"
        assert page.locator("#ig-test_model").input_value() == "gemini-3.1-flash-lite-image"
        assert not errors, errors
        print(json.dumps({"browser": "passed", "width": width, "writes": len(writes), "page_errors": errors}))
        browser.close()
    server.shutdown()


if __name__ == "__main__":
    for size in (1440, 390):
        main(size)
