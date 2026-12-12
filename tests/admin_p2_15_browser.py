"""G3-15. Real shell click-through via isolated TestClient, no live data."""
import json
import sys
import os
from contextlib import nullcontext

from playwright.sync_api import BrowserType
from unittest.mock import patch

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
    return page.locator("#admin-command-results button:not([data-favorite])")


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


TARGETS = ["relay", "relay", "proactive", "proactive", "tool-loop", "tool-loop", "fcm",
           "routing", "activity-window", "loop-timeout", "unified-login"]
MORE = [("角色主动发言", "role-talk"), ("语音总开关", "voice-global"), ("投递记录", "autonomy-records"),
        ("服务诊断", "deployment"), ("超时", "autonomy-timeout"), ("超时", "memory-timeout"), ("安静时段", "call-silence")]


def run(m, width, theme):
    page = m.page()
    page.set_viewport_size({"width": width, "height": 900})
    page.set_default_timeout(12000)
    page.add_init_script("localStorage.setItem('presencekit_admin_theme', " + json.dumps(theme) + ")")
    assert m.login(page)
    assert page.locator("html").get_attribute("data-admin-theme") == theme
    before = m.file.read_bytes()
    failed = []
    for i, (term, target) in enumerate(list(zip(DIRECT, TARGETS)) + MORE):
        print("step",width,i,target,flush=True)
        held = []
        pause = "**/settings/tool-loop" if i == 4 else "**/admin/autonomy/status" if target == "autonomy-records" else None
        if pause:
            page.route(pause, lambda route: held.append(route), times=1)
        links = search(page, term)
        assert page.locator("#admin-command-results").evaluate("e=>e.clientWidth+1>=e.scrollWidth")
        if i < len(DIRECT):
            assert links.first.get_attribute("data-target-id") == target, (term, links.all_text_contents())
        link = page.locator('#admin-command-results [data-target-id="'+target+'"]')
        assert link.is_visible(), (term, target, links.all_text_contents())
        if i == 0:
            page.keyboard.press("Enter")
        else:
            link.click()
        if pause:
            for _ in range(120):
                page.wait_for_timeout(50)
                if held:
                    break
            assert held
            page.wait_for_timeout(400)
            held[0].fallback()
        try:
            page.wait_for_function("""id => {const s = AdminIA.data.quickTargets[id][2];
                const e = document.querySelector('.page.active '+s);
                return e && (document.activeElement === e || document.activeElement.contains(e) && document.activeElement !== document.body);
            }""",arg=target,timeout=2500)
            if target == "proactive":
                page.wait_for_function("()=>document.getElementById('sc-speech-state')?.textContent.includes('今日全局')")
            if target == "tool-loop":
                assert page.locator("#tool-loop-advanced").evaluate("el=>el.open")
            if target == "autonomy-records":
                page.locator("#autonomy-overview .loading").wait_for(state="detached")
                assert page.locator("#status-delivery-label").evaluate("""el=>{
                    const b = el.getBoundingClientRect();
                    return b.top>=0 && b.bottom<innerHeight && document.querySelector('main').scrollLeft===0;
                }""")
            page.wait_for_timeout(180)
            assert page.evaluate("""id=>{const e=document.querySelector('.page.active '+AdminIA.data.quickTargets[id][2]);
                if(!e || document.activeElement===document.body || !document.activeElement.contains(e)) return false;
                const b=e.getBoundingClientRect();
                return b.top<innerHeight && b.bottom>0;
            }""",target)
        except Exception:
            failed.append(target)
            print("MISS", target,page.evaluate("""id=>{const e=document.querySelector('.page.active '+AdminIA.data.quickTargets[id][2]);
               return [document.querySelector('.page.active')?.id,e?.id,e?.getBoundingClientRect()?.top,e?.getAttribute('type'),e?.getAttribute('disabled'),document.activeElement?.id,document.activeElement?.className]}""",target),m.errors,flush=True)
    assert not failed, failed
    assert before == m.file.read_bytes()
    search(page, "工具循环").first.click()
    page.wait_for_function("()=>document.activeElement?.dataset?.field==='max_steps'")
    form = page.locator("#conversation-form-3")
    field = form.locator('[data-field="retry_max_steps"]')
    value = "1" if field.input_value() == "2" else "2"
    field.fill(value)
    save = form.locator('[data-action="saveConversationSection"]')
    save.evaluate("el=>el.scrollIntoView({block:'center'})")
    position = page.locator("main").evaluate("el=>el.scrollTop")
    writes = len(m.writes)
    with page.expect_response(lambda r:r.request.method == "POST" and r.url.endswith("/settings/tool-loop")) as result:
        save.click()
    page.wait_for_function("()=>document.querySelector('#conversation-form-3 [data-save-status]').textContent")
    assert result.value.status == 200
    assert len(m.writes) == writes+1 and m.writes[-1][3] == ["retry_max_steps"], m.writes
    assert m.disk()["tool_loop"]["retry_max_steps"] == int(value)
    assert page.locator("#tool-loop-advanced").evaluate("el=>el.open")
    after = page.locator("main").evaluate("el=>el.scrollTop")
    assert position > 0 and abs(position-after) < 45, (position, after)
    print("save",position,after,flush=True)
    print(width,theme,"all focused",flush=True)
    page.close()


def check_identity(m):
    from admin.token_registry import create_token
    from admin.config_control import read_config_file, write_config_file
    from core.config_loader import reload_config
    page = m.page()
    owner = create_token("fixture-owner", scopes=["profile:owner-input"])
    assert m.login(page,token=owner)
    trigger = page.locator("#admin-search-btn")
    trigger.focus()
    page.keyboard.press("Control+k")
    page.keyboard.press("Shift+Tab")
    assert page.evaluate("()=>document.activeElement.closest('#admin-command-modal')!==null")
    page.keyboard.press("Tab")
    assert page.evaluate("()=>document.activeElement.id==='admin-command-input'")
    page.keyboard.press("Escape")
    assert page.evaluate("()=>document.activeElement.id==='admin-search-btn'")
    search(page,"中继")
    star = page.locator('[data-favorite="relay"]')
    star.click()
    page.wait_for_function("()=>document.querySelector('[data-favorite=relay]')?.getAttribute('aria-pressed')==='true'")
    saved = "JSON.parse(localStorage.getItem('admin.favorites.v1'))"
    assert page.evaluate(saved)==["relay"]
    page.reload()
    page.locator("#auth-overlay").wait_for(state="hidden")
    search(page,"")
    pinned = page.locator('button[data-target-id="relay"]')
    pinned.wait_for()
    assert search(page,"").first.get_attribute('data-target-id') == "relay"
    here = page.locator(".page.active").get_attribute("id")
    assert here != "page-client-settings"
    cfg=read_config_file(m.file)
    cfg["admin"]["unified_owner_auth"]=False
    write_config_file(m.file,cfg)
    reload_config()
    with page.expect_response(lambda r:r.url.endswith("/auth/whoami")) as check:
        pinned.click()
    assert check.value.status in (401,403) or not check.value.json()["capabilities"]["panel_admin"]
    page.wait_for_timeout(150)
    assert page.locator(".page.active").get_attribute("id")==here
    with page.expect_response(lambda r:r.url.endswith("/auth/whoami")):
        search(page,"")
    assert pinned.count()==0
    page.keyboard.press("Escape")
    cfg["admin"]["unified_owner_auth"]=True
    write_config_file(m.file,cfg)
    reload_config()
    search(page,"")
    pinned.wait_for()
    star.click()
    page.wait_for_function("()=>JSON.parse(localStorage.getItem('admin.favorites.v1')).length===0")
    page.keyboard.press("Escape")
    page.route("**/auth/whoami",lambda r:r.fulfill(status=503,json={}),times=1)
    with page.expect_response(lambda r:r.url.endswith("/auth/whoami")) as outage:
        search(page,"中继").first.click()
    assert outage.value.status==503
    page.wait_for_timeout(150)
    assert page.locator(".page.active").get_attribute("id")==here
    page.close()
    assert not m.errors, m.errors
    print("identity persistence, revoke, restore, failure, keyboard OK",flush=True)


if __name__ == "__main__":
    edge = os.path.join(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"),
                        "Microsoft", "Edge", "Application", "msedge.exe")
    # Playwright still provisions its own disposable user-data-dir. Edge also
    # needs the system profile paths to distinguish it from the default one.
    system_paths = {k: os.environ[k] for k in ("LOCALAPPDATA", "APPDATA", "USERPROFILE") if k in os.environ}
    launch = BrowserType.launch

    def launch_edge(self, **options):
        return launch(self, executable_path=edge, env={**os.environ, **system_paths}, **options)

    channel = (patch.object(BrowserType, "launch", launch_edge)
               if "--edge" in sys.argv else nullcontext())
    with channel, mounted(lambda method, path: method == "POST" and path == "/settings/tool-loop") as m:
        from core.config_loader import reload_config
        from core.backup_state import ServiceState
        original = m.file.read_bytes()
        with patch("core.backup_state.service_state", return_value=ServiceState.UNKNOWN):
            if "--identity-only" in sys.argv:
                check_identity(m)
                sys.exit(0)
            baseline(m)
            for width, theme in ((480,"night"), (360,"day"), (1440,"day")):
                m.file.write_bytes(original)
                reload_config()
                run(m, width, theme)
        page = m.page()
        assert m.login(page, onboarding=True)
        assert page.locator('input[name="ob-tools"][value="no"]').is_checked()
        page.close()
        assert not m.errors, m.errors
        print("No JS errors")
