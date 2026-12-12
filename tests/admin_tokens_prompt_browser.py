"""Catch missing fragment nodes, broken refresh and stale prompt budget exports on a clean admin boot."""

import threading, tempfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    ThreadingHTTPServer.request_queue_size = 256
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(Handler, directory=str(Path(__file__).resolve().parents[1] / "admin")),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
        browser = p.chromium.launch(
            downloads_path=temp, args=["--disk-cache-dir=" + temp + "/browser-cache"]
        )
        page = browser.new_page()
        page.set_default_timeout(5500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("requestfailed", lambda r: errors.append(r.url))
        hits = []

        def route(r):
            path = urlparse(r.request.url).path
            if path.startswith("/static/"):
                return r.continue_()
            hits.append(path)
            obj = {
                "/auth/whoami": {"label": "fixture", "scopes": ["admin"]},
                "/auth/tokens": {
                    "tokens": [
                        {
                            "label": "fixture",
                            "scopes": ["admin"],
                            "hash_prefix": "preview",
                        }
                    ]
                },
                "/auth/profiles": {"profiles": {"admin": ["admin"]}},
                "/observe/prompt-layers": {"uids": ["fixture"]},
                "/observe/prompt-layers/fixture": {
                    "n": 0,
                    "total_snapshots": 1,
                    "snapshot": {
                        "uid": "fixture",
                        "layers": [],
                        "budget_tokens": {
                            "soft": 45000,
                            "hard": 50000,
                            "target": 48000,
                        },
                        "estimated_tokens": 23000,
                        "char_estimate": 39100,
                        "token_estimate": 39100,
                        "origin": {"origin": "user"},
                    },
                },
            }.get(path, {})
            r.fulfill(json=obj)

        page.route("**/*", route)
        page.add_init_script("localStorage.setItem('qq_admin_key','fixture')")
        page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.clearBrowserCache")
        page.wait_for_load_state("networkidle")
        page.reload()
        page.locator("#auth-overlay").wait_for(state="hidden")
        try:
            page.evaluate("async()=>await goto('auth-tokens')")
            page.locator("#at-table-body table").wait_for()
            assert "fixture" in page.locator("#at-table-body").inner_text()
            page.locator('[data-action="loadAuthTokens"]').click()
            page.locator("#at-table-body table").wait_for()
            assert hits.count("/auth/tokens") >= 2
            page.locator("#page-auth-tokens summary").first.click()
            assert "fixture" in page.locator("#at-capability-summary").inner_text()
            page.locator('[data-action="openCreateTokenModal"]').click()
            page.locator("#at-create-label").wait_for()
            assert page.locator("#at-create-profile").input_value() == "admin"
            page.keyboard.press("Escape")
            print("tokens OK")
            page.evaluate("async()=>await goto('observe-prompt')")
            page.locator("#obs-prompt-uid").fill("fixture")
            page.locator('[data-action="loadObservePrompt"]').click()
            page.locator("#obs-prompt-summary strong").first.wait_for()
            summary = page.locator("#obs-prompt-summary").inner_text()
            assert all(value in summary for value in ("23,000", "50,000", "48,000"))
            with page.expect_download() as d:
                page.locator('[data-action="exportSnapshotMd"]').first.click()
            assert "50000" in d.value.path().read_text(
                encoding="utf-8"
            ) and "48000" in d.value.path().read_text(encoding="utf-8")
            print("prompt + export OK")
            assert not errors, errors
        finally:
            browser.close()
    server.shutdown()


if __name__ == "__main__":
    main()
