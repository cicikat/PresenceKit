"""G3-15. Real shell click-through via isolated TestClient, no live data."""
from tests.admin_p0_mount import mounted

DIRECT = ["中继", "后台唤醒", "每日发言", "主动消息", "工具循环", "多步工具调用",
          "FCM", "模型路由", "安静时段", "超时", "统一登录"]
OLD = ["保险箱", "通知", "手机", "工具", "梦境"]


def search(page, term):
    if page.locator("#admin-command-modal").is_hidden():
        if page.locator("#admin-search-btn").is_visible():
            page.locator("#admin-search-btn").click()
        else:
            page.keyboard.press("Control+k")
    page.locator("#admin-command-input").fill(term)
    return page.locator("#admin-command-results button")


def baseline(m):
    page = m.page()
    assert m.login(page)
    search(page, "中继")
    page.wait_for_function("() => performance.getEntriesByType('resource').filter(r=>r.name.includes('/static/pages/')).length >= 35")
    page.wait_for_timeout(150)
    counts = {term: search(page, term).count() for term in DIRECT + OLD}
    print(counts, m.errors, flush=True)
    assert all(counts.values()) and not m.errors
    page.close()


if __name__ == "__main__":
    with mounted(lambda method,path: False) as m:
        baseline(m)
