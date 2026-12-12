"""G3 card 16: offline FastAPI / login, real shell navigation, no model or delivery."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect

from tests.admin_g2_vision_browser import search
from tests.admin_p0_mount import mounted

WIDTH = int(os.getenv("ADMIN_G3_WIDTH", "1440"))


def section(page, key):
    return page.locator(f'[data-layout-key="{key}"]:visible').first


def layout(page, key, checks, label):
    node = section(page, key)
    result = node.evaluate("""box => {
      const size = el => [el.id || el.className, el.clientWidth, el.scrollWidth];
      const all = [...box.querySelectorAll('*')];
      const outside = [], tables = [];
      for (let el = box; el && el !== document.body; el = el.parentElement)
        outside.push(size(el));
      for (const el of all) {
        if (!el.clientWidth || el.closest('.tbl-wrap')) continue;
        if (el.scrollWidth > el.clientWidth + 1 && !el.matches('select,input,code')) outside.push(size(el));
      }
      for (const table of box.querySelectorAll('.tbl-wrap'))
        tables.push([...size(table),getComputedStyle(table).overflowX,table.tabIndex]);
      const actions = [document.getElementById('nav-back'), ...box.querySelectorAll('button,input,select')]
        .filter(el => el?.offsetWidth && !el.closest('.tbl-wrap'))
        .filter(el => el.getBoundingClientRect().x < -1 || el.getBoundingClientRect().right > innerWidth+1)
        .map(el => el.id || el.dataset.action);
      return {outside,tables,actions,theme:document.documentElement.dataset.adminTheme};
    }""")
    print(label, result, flush=True)
    checks[label + "_theme"] = result["theme"] == ("day" if label.endswith("0") else "night")
    checks[label + "_outer"] = all(w <= c + 1 for _, c, w in result["outside"])
    checks[label + "_controls"] = not result["actions"]
    checks[label + "_scroll"] = all(
        mode in ("auto", "scroll") and tab >= 0
        for _, c, w, mode, tab in result["tables"] if w > c + 1
    )


def root(m):
    page = m.page()
    page.set_viewport_size({"width": WIDTH, "height": 900})
    failures = []
    page.on("response", lambda r: failures.append((urlsplit(r.url).path, r.status)) if r.status >= 400 else None)
    assert m.login(page)
    return page, failures


def run(m):
    page, failures = root(m)
    checks = {}
    search(page, "系统运维", "system-status", "运行状态")
    base = section(page, "status-base")
    expect(base.locator("#s-runtime-state")).not_to_have_text("…")
    expect(base.locator("#s-relay-result")).not_to_have_text("-")
    for i in range(2):
        layout(page, "status-base", checks, f"base{i}")
        page.locator("#admin-theme-toggle").click()
    checks["two_paths"] = all(text in base.inner_text() for text in ("为什么角色没发", "为什么手机没收到"))
    print("initial status", failures, flush=True)
    search(page, "系统运维", "system-status", "主动活动记录")
    observe = section(page, "observe-autonomy")
    expect(observe.locator("#autonomy-overview .loading")).to_have_count(0)
    expect(observe.locator("#autonomy-delivery-receipts")).not_to_have_text("加载中…")
    for i in range(2):
        layout(page, "observe-autonomy", checks, f"records{i}")
        page.locator("#admin-theme-toggle").click()
    print("observe", failures, m.errors, flush=True)
    checks["loaded"] = observe.locator("#autonomy-overview .empty").count() == 0
    checks["readonly"] = not m.writes
    checks["no_js_errors"] = not m.errors
    print("checks", WIDTH, len(checks), [name for name, ok in checks.items() if not ok], flush=True)
    assert all(checks.values())


if __name__ == "__main__":
    with mounted(lambda method, path: False) as fixture:
        run(fixture)
