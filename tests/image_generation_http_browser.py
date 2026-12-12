"""PK25: production UI → mounted FastAPI + isolated YAML → synthetic provider HTTP.

Run separately: python -m tests.image_generation_http_browser
"""
import base64
import io
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from PIL import Image
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8790"
KEY = "synthetic-provider-for-pk25"
IMAGES = "/v1/images/generations"
CHAT = "/v1/chat/completions"


class Provider:
    def __init__(self):
        self.calls = []
        self.mode = "normal"
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(buf, "PNG")
        self.image = base64.b64encode(buf.getvalue()).decode()

    def client(self, *_args, **_kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.reply), trust_env=False)

    def reply(self, request):
        assert request.url.host == "fixture.invalid" and request.headers["Authorization"] == "Bearer " + KEY
        self.calls.append(request.url.path)
        if request.url.path == "/v1/models":
            return httpx.Response(503)
        assert request.method == "POST"
        payload = json.loads(request.content)
        if self.mode == "gemini":
            assert payload["model"] == "gemini-3.1-flash-lite-image"
            assert "image" in payload["modalities"]
        else:
            assert payload["model"] == "unlisted-image-model"
        if self.mode == "auth":
            return httpx.Response(401, json={"error": {"message": f"invalid api key {KEY} reflected-detail"}})
        if self.mode == "unknown":
            raise httpx.ReadTimeout("response lost after submission", request=request)
        if request.url.path == IMAGES:
            return httpx.Response(400, json={"error": {"message": "not supported model for image generation"}})
        assert request.url.path == CHAT
        content = f"![example](data:image/png;base64,{self.image})"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def exercise(page, api, provider, active, width):
    page.set_default_timeout(8500)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    probes = []

    def serve(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            return route.abort()
        if not path.startswith(("/static/", "/image-gen-presets")):
            return route.fulfill(json={})  # unrelated dashboards
        response = api.request(req.method, path, content=req.post_data_buffer,
                               headers={k: v for k, v in req.headers.items() if k in {"authorization", "content-type"}})
        if path.startswith("/image-gen-presets"):
            assert response.status_code == 200, (path, response.status_code)
            assert KEY not in response.text and "reflected-detail" not in response.text
            if path.endswith("/test"):
                probes.append(response.json())
        route.fulfill(status=response.status_code, content_type=response.headers["content-type"], body=response.content)

    page.route("**/*", serve)
    page.goto(ORIGIN + "/static/index.html")
    page.evaluate("""async () => {
        TOKEN = 'pk25-admin-fixture';
        document.getElementById('auth-overlay').style.display='none';
        document.getElementById('app').style.display='flex';
        await goto('module-services');
    }""")
    page.locator('[data-action-args*="services-generation"]').click()
    page.locator(".ia-drawer-row").filter(has_text="Presets · 生图连接").click()
    name = f"fixture{width}"
    page.locator('[data-action="editImageGeneration"]').click()
    protocol = page.locator("#ig-provider_kind")
    expect(protocol).to_have_value("auto")
    page.locator("#ig-name").fill(name)
    page.locator("#ig-base_url").fill("https://fixture.invalid/v1")
    page.locator("#ig-api_key").fill(KEY)
    page.locator("#ig-discover-button").click()
    expect(page.locator("#ig-model-status")).to_contain_text("可手填模型")
    assert provider.calls == ["/v1/models"]
    page.locator("#ig-model").fill("unlisted-image-model")
    page.locator("#ig-save").click()
    test = page.locator(f'[data-ig-test][data-preset-name="{name}"]')
    cache = page.locator(f"#ig-cache-{name}")
    status = page.locator(f"#ig-test-{name}")
    expect(test).to_be_enabled()
    assert KEY not in page.locator("#ig-list").inner_text()

    def probe(mode, expected, label):
        provider.mode = mode
        before = len(probes)
        provider.calls.clear()
        test.click()
        expect(status).to_contain_text(label)
        expect(test).to_be_enabled()
        assert len(probes) == before + 1 and provider.calls == expected, (provider.calls, probes[-1])
        return probes[-1]

    outcome = probe("normal", [IMAGES, CHAT], "Chat · 已切换协议")
    assert outcome["ok"] and outcome["fallback"] and not outcome["cache_hit"] and outcome["bytes"] > 0
    cache.get_by_text("协议缓存 · 1").click()
    expect(cache).to_contain_text("unlisted-image-model · 生成 · Chat")
    assert probe("normal", [CHAT], "命中缓存")["cache_hit"]

    def switch(role, count):
        active.write_text(json.dumps({"active_character": role}), encoding="utf-8")
        page.locator('#image-generation-routing [data-action="loadImageGeneration"]').click()
        expect(cache.locator("summary")).to_have_text(f"协议缓存 · {count}")

    switch("fixtureB", 0)
    assert probe("normal", [IMAGES, CHAT], "已切换协议")["fallback"]
    cache.locator("summary").click()
    cache.locator("button").click()
    expect(status).to_have_text("已清除 1 条缓存")
    expect(cache.locator("summary")).to_have_text("协议缓存 · 0")
    assert probe("auth", [IMAGES], "鉴权失败")["error_category"] == "authentication"
    expect(status).to_contain_text("HTTP 401")
    expect(status).to_contain_text("Images")
    assert probe("unknown", [IMAGES], "生成结果未知")["error_category"] == "timeout"
    assert probe("normal", [IMAGES, CHAT], "已切换协议")["fallback"]
    cache.locator("summary").click()
    cache.locator("button").click()
    expect(cache.locator("summary")).to_have_text("协议缓存 · 0")
    switch("fixtureA", 1)
    assert probe("normal", [CHAT], "命中缓存")["cache_hit"]
    edit = page.locator(f'button[data-preset-name="{name}"]').filter(has_text="编辑")
    edit.click()
    expect(page.locator("#ig-api_key")).to_have_value("")
    protocol.select_option("openai_compatible")
    page.locator("#ig-save").click()
    expect(page.locator("#ig-editor")).not_to_be_visible()
    row = page.locator("#ig-list tr").filter(has=test)
    expect(row.locator(".badge-accent")).to_have_text("Images")
    outcome = probe("normal", [IMAGES], "模型不支持这个生图入口")
    assert not outcome["cache_hit"] and not outcome["fallback"] and outcome["protocol"] == "images"
    edit.click()
    protocol.select_option("auto")
    page.locator("#ig-model").fill("gemini-3.1-flash-lite-image")
    page.locator("#ig-save").click()
    expect(page.locator("#ig-editor")).not_to_be_visible()
    expect(row.locator(".badge-accent")).to_have_text("自动")
    outcome = probe("gemini", [CHAT], "连接测试成功 · Chat · gemini-3.1-flash-lite-image")
    assert outcome["ok"] and not outcome["cache_hit"] and not outcome["fallback"]
    assert not errors, errors
    print(json.dumps({"width": width, "probes": len(probes), "errors": errors, "scope": "A-B-A", "result": "passed"}))


def main(directory):
    cfg = directory / "config.yaml"
    cfg.write_text("character: {default: fixtureA}\nimage_gen: {enabled: false, presets: {}}\n", encoding="utf-8")
    os.environ["PRESENCEKIT_CONFIG_PATH"] = str(cfg)
    os.chdir(directory)
    from core.sandbox import init_paths
    active = init_paths(mode="test", project_root=directory, test_session_id="pk25ui").active_prompt_assets()
    from admin.routers import image_generation_controls, settings_llm_image_gen
    app = FastAPI()
    app.mount("/static", StaticFiles(directory=ROOT / "admin/static"))
    app.include_router(image_generation_controls.router)
    app.include_router(settings_llm_image_gen.router)
    with sync_playwright() as pw, TestClient(app) as api, patch(
        "admin.auth.get_admin_secret", return_value="pk25-admin-fixture"
    ):
        browser = pw.chromium.launch()
        try:
            for width in (1440, 390):
                page = browser.new_page(viewport={"width": width, "height": 900})
                provider = Provider()
                with patch("core.model_registry._make_http_client", provider.client), patch(
                    "core.tools.image_gen.make_model_http_client", provider.client
                ):
                    exercise(page, api, provider, active, width)
                page.close()
        finally:
            browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path.cwd()
        try:
            main(Path(tmp))
        finally:
            os.chdir(cwd)
