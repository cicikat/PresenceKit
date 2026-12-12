"""Chromium smoke for actual Gmail controls + admin routes; Google is synthetic."""

import asyncio
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from admin.routers import settings_gmail
from core.mail import gmail, gmail_poll


def main(tmp_path):
    root = Path(__file__).resolve().parents[1]
    page_markup = (root / "admin/static/pages/character-behavior.html").read_text(encoding="utf-8")
    start = page_markup.index('<div class="card" id="mail-gmail-card">')
    end = page_markup.index('<section class="card behavior-section" data-layout-key="diary-config">', start)
    scripts = {f"/{name}": (root / "admin/static/js" / name).read_text(encoding="utf-8")
               for name in ("setup.js", "settings-gmail.js")}
    app = FastAPI()
    app.include_router(settings_gmail.router)
    current = ["owner", "character"]
    holder = {"profile": "new@example.test", "fail_disconnect": False}

    gmail.state_path = lambda: tmp_path / "mailbox.json"
    gmail.owner = lambda: "owner"
    gmail.LOCK = asyncio.Lock()
    gmail_poll.scheduler_enabled = lambda: True
    settings_gmail._principal = lambda: tuple(current)
    os.environ.update(YEXUAN_ADMIN_SECRET="test-admin", GOOGLE_OAUTH_CLIENT_ID="test-client",
                      GOOGLE_OAUTH_CLIENT_SECRET="test-secret",
                      GOOGLE_OAUTH_REDIRECT_URI="https://mail.test" + gmail.CALLBACK)

    async def request(method, url, **kwargs):
        if url == gmail.TOKEN:
            return {"access_token": "issued", "refresh_token": "new-fixture",
                    "scope": f"{gmail.READ} {gmail.SEND}", "expires_in": 3600}
        if url.endswith("/profile"):
            return {"emailAddress": holder["profile"]}
        if url == gmail.REVOKE:
            return {}
        raise AssertionError(url)

    gmail.request = request
    real_save = gmail.save

    def save(record):
        if holder["fail_disconnect"] and not record.get("refresh"):
            raise gmail.GmailError("storage_error")
        real_save(record)

    gmail.save = save
    gmail.save({"uid": "owner", "char_id": "character", "email": "old@example.test",
                "refresh": "old-fixture", "scopes": [gmail.READ, gmail.SEND]})
    body = '<meta charset=utf-8><input id="key-input" hidden>' + page_markup[start:end] + """
      <script>
      const TOKEN = "";
      window.notes = []; window.popup = {closed: false, location: {replace(url) {window.oauthURL = url;}}, close() {this.closed = true;}};
      window.confirm = () => true; window.open = () => {window.popup.closed = false; return window.popup;};
      function t(key, fallback) {return fallback || key;}
      function toast(message, kind) {window.notes.push([kind, message]);}
      async function api(method, path, body) {
        const r = await fetch(path, {method, body: body === undefined ? undefined : JSON.stringify(body),
          headers: {'Content-Type': 'application/json'}});
        if (!r.ok) throw new Error('HTTP ' + r.status + ': ' + await r.text());
        return r.json();
      }
      </script><script src="/setup.js"></script><script src="/settings-gmail.js"></script>
      <script>
        document.addEventListener('click', e => {
          const action = e.target.closest('[data-action]');
          if (action) window[action.dataset.action]();
        });
        loadSetupGmail();
      </script>
    """
    with TestClient(app, base_url="https://mail.test", follow_redirects=False,
                    headers={"Authorization": "Bearer test-admin"}) as client, sync_playwright() as p:
        exe = os.environ.get("GMAIL_TEST_BROWSER_EXECUTABLE")
        browser = p.chromium.launch(executable_path=exe, headless=True)
        page = browser.new_page()
        page_errors = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        stale = []

        def route(r):
            url = urlsplit(r.request.url)
            if url.netloc != "mail.test":
                return r.abort()
            if url.path == "/":
                return r.fulfill(content_type="text/html; charset=utf-8", body=body)
            if url.path in scripts:
                return r.fulfill(content_type="text/javascript; charset=utf-8", body=scripts[url.path])
            response = client.request(r.request.method, url.path + ("?" + url.query if url.query else ""),
                                      content=r.request.post_data or "", headers={"Content-Type": "application/json"})
            if url.path == "/settings/gmail" and len(stale) == 1:
                stale.append((r, response))
                return
            r.fulfill(status=response.status_code, content_type="application/json", body=response.content)

        page.route("**/*", route)
        page.goto("https://mail.test/")
        field = lambda name: page.locator("#setup-gmail-" + name)
        expect(field("current-email")).to_have_text("old@example.test")
        assert not page.locator("#mail-oauth-card").evaluate("(el) => el.open")
        assert not page.locator("#setup-mail-enabled").is_visible()
        assert page.locator("#setup-mail-enabled").count() == 1

        field("email").fill("new@example.test")
        expect(field("connect")).to_have_text("更换 Gmail")
        field("refresh").click()
        expect(field("email")).to_have_value("new@example.test")
        field("consent").check()
        field("connect").click()
        page.wait_for_function("window.oauthURL")
        expect(field("current-email")).to_have_text("old@example.test")
        consent = client.get(page.evaluate("window.oauthURL"))
        query = parse_qs(urlsplit(consent.headers["location"]).query)
        assert not any("fixture" in str(value) for value in query.values())
        callback = client.get(gmail.CALLBACK, params={"state": query["state"][0], "code": "simulated"})
        assert callback.status_code == 200
        page.evaluate("window.popup.closed = true")
        expect(field("current-email")).to_have_text("new@example.test")
        expect(field("email")).to_have_value("new@example.test")
        assert not field("consent").is_checked()

        holder["fail_disconnect"] = True
        field("disconnect").click()
        page.wait_for_function("window.notes.some(x=>x[0]==='err')")
        expect(field("current-email")).to_have_text("new@example.test")
        holder["fail_disconnect"] = False
        stale.append("hold next GET")
        page.evaluate("void loadSetupGmail()")
        page.wait_for_timeout(150)
        assert len(stale) == 2
        field("disconnect").click()
        expect(field("current")).to_be_hidden()
        expect(field("email")).to_have_value("")
        delayed, response = stale.pop()
        stale.clear()
        delayed.fulfill(status=response.status_code, content_type="application/json", body=response.content)
        field("refresh").click()
        expect(field("email")).to_have_value("")
        expect(field("connect")).to_have_text("连接 Gmail")
        expect(field("disconnect")).to_be_hidden()
        assert not page_errors, page_errors
        browser.close()


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        main(Path(directory))
    print("Gmail settings Chromium smoke passed")
