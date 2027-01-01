"""Brief 116 §1：后端写接口 与 管理面板 UI 引用的一致性扫描。

`test_admin_mcp_ui.py` 手工列一串字符串断言只覆盖了 MCP 一个模块，但同类
"后端概念存在，UI 没对上" 的问题在那轮实际炸出过两次（`vision-save-msg`
引用不存在的 DOM 元素、`vision.enabled`/`visual_perception.enabled` 两个
开关撞脸）。这个测试把该模式推广成通用扫描：`admin/admin_server.py` 里每个
`include_router` 的前缀 + `admin/routers/*.py` 里每个
`@router.post`/`@router.patch`/`@router.put` 的路径，拼成完整路由后必须能在
`admin/static/index.html` 里找到引用（字符串字面量或 `` `${var}` `` 模板字面量），
否则要么把 UI 接上，要么显式加进 `NO_ADMIN_UI_WHITELIST` 并写清楚理由——逼着
"新增写接口忘记接 UI" 在 CI 就炸，而不是等用户点开面板发现少个开关。

白名单只应收录"设计上就不该有管理面板 UI"的接口：桌宠客户端
（Emerald-client）/ 手机端（Emerald-mobile）直连的持久化通道、活动类小游戏、
纯内部/测试用接口等。管理面板本该覆盖但目前没做的功能缺口，请补 UI 而不是
加白名单掩盖。
"""
import inspect
import re
from pathlib import Path

import pytest

from admin_static_assets import STATIC

ROOT = Path(__file__).resolve().parent.parent

# (METHOD, 完整路径) -> 白名单理由（一行，说明为什么管理面板不需要接这个接口）。
# 新增写接口默认要求要么出现在 index.html 里，要么显式加进这里。
NO_ADMIN_UI_WHITELIST: dict[tuple[str, str], str] = {
    ("POST", "/relations/blacklist"): "Legacy compatibility API; blacklist controls were retired from admin UI.",
    ("POST", "/spaces"): "Character-owned Studio Space tool/client API; admin is read-only.",
    ("PATCH", "/spaces/{space_id}"): "Character-owned Studio Space tool/client API; admin is read-only.",
    ("POST", "/spaces/{space_id}/items"): "Character-owned Studio Space tool/client API; admin is read-only.",
    ("PATCH", "/spaces/{space_id}/items/{item_id}"): "Character-owned Studio Space tool/client API; admin is read-only.",
    ("POST", "/conversation/requests/{request_id}/stop"): "Desktop/mobile chat stop; scoped conversation UI, not Admin simulation",
    ("POST", "/conversation/executions/{execution_id}/stop"): "Desktop/mobile stop for an existing execution; scoped conversation UI",
    ("POST", "/conversation/turns/{turn_id}/delete"): "Desktop context menu/mobile long press; exact conversation ownership",
    ("POST", "/conversation/deletions/{deletion_id}/restore"): "Desktop-only recovery UI with chat.recovery capability; no Admin conversation mutation",
    ("POST", "/conversation/deletions/{deletion_id}/repair"): "Desktop recovery UI retries archived deletion; dedicated scoped operator surface",

    ("POST", "/v1/development/turns"): "Isolated development runner API; admin must not simulate production owner conversation",
    ("POST", "/v1/ime/drafts"): "Desktop IME draft ingestion; admin observes drafts without simulating typing",
    ("POST", "/life-records/sync"): "Mobile life-record synchronization; admin manages policy and retry only",
    ("POST", "/phone_control/debug/start"): "Mobile device automation diagnostic session entry",
    ("POST", "/computer-use/agent-session/control"): "Desktop agent session controls; device client owns execution",
    ("POST", "/computer-use/poll"): "Desktop device action lease polling",
    ("POST", "/device-file-agent/poll"): "Desktop device file command lease polling",
    ("POST", "/device-file-agent/result"): "Desktop durable file receipt submission",
    ("POST", "/v1/chat/tasks/ack"): "Only the receiving client can acknowledge a delivered chat task",
    ("POST", "/sensor/phone-usage"): "Mobile session only, uploads device usage summaries",
    ("PATCH", "/sensor/phone-usage"): "Mobile session only, changes consent for the bound phone",
    ("POST", "/activity/minecraft/chat"): "Game chat belongs to the Minecraft client.",
    ("POST", "/activity/minecraft/command"): "Game actions are chosen in-world. Admin manages grants only.",
    ("PUT", "/settings/minecraft/routing"): "Legacy route-only save. Admin saves routing with PUT /settings/minecraft",
    ("POST", "/sensor/ambient"): "Device-only opt-in ambient summary ingestion",
    ("PATCH", "/sensor/ambient/policy"): "Mobile session-scoped policy adapter; admin manages the same policy through /admin/autonomy/config",
    ("POST", "/computer-use/result"): "Desktop device action result submission",
    ("POST", "/computer-use/vision/locate"): "Desktop execution-time visual target localization",
    ("POST", "/perception/screen/poll"): "Desktop screenshot request polling; admin does not capture device screens",
    ("POST", "/perception/screen/result"): "Desktop screenshot result submission",
    ("POST", "/integrations/companion/events"): "External companion bridge event ingestion",
    ("POST", "/scheduler/trigger/{name}"): "显式排队调度测试的诊断 API；生产管理面不模拟用户或设备事件",
    ("POST", "/watch/event"): "Apple Watch 事件上报入口，由设备自动化调用；管理面提供只读观察",
    ("POST", "/video-call/invite/respond"): "桌面视频来电接受或拒绝，由桌面实际接听界面调用",
    ("POST", "/video-call/invite/hangup"): "桌面已接通视频通话挂断回执",
    ("POST", "/video-call/close"): "桌面视频电话生命周期关闭",
    ("POST", "/video-call/camera/poll"): "桌面摄像头请求领取协议，不在管理面采集设备画面",
    ("POST", "/video-call/camera/result"): "桌面摄像头按需采集结果回传协议",
    ("POST", "/video-call/observe"): "桌面视频电话主动帧上报；管理面不创建摄像头载荷",
    ("POST", "/dream/rpg/turn"): "RPG runtime client route",
    ("POST", "/dream/rpg/corrections"): "RPG runtime correction route",
    # ── 桌宠客户端（Emerald-client）专属通道 ────────────────────────────
    ("POST", "/desktop/chat"): "桌宠对话入口，由 Emerald-client 直连，非管理面板功能",
    ("POST", "/mobile/chat"): "手机普通对话入口，由 PresenceKit-mobile 直连，非管理面板功能",
    ("POST", "/v1/chat/delivery-receipts"): "桌面、手机接收正式回复后回执；管理面板不得代替客户端确认收件",
    ("POST", "/v1/sessions"): "桌面/手机固定会话绑定入口，由客户端在 capability discovery 后直连",
    ("POST", "/desktop/activate"): "桌宠上线激活 desktop 通道，由 Emerald-client 直连",
    ("POST", "/desktop/wake"): "桌宠重开回放或 autonomy signal 入队，由 Emerald-client 直连",
    ("POST", "/upload/ingest"): "三端统一文件上传入口，管理面板不做上传 UI",
    ("POST", "/hardware/connect"): "硬件配对，Emerald-client shared/api/hardware.ts 消费",
    ("POST", "/hardware/jobs/{job_id}/stop"): "硬件安全停止接口，供具备 hardware scope 的客户端或运维调用",
    ("POST", "/hardware/jobs/{job_id}/cancel"): "硬件任务取消兼容别名，供具备 hardware scope 的客户端调用",
    ("POST", "/transcribe"): "语音转写，Emerald-client shared/voice/useVoiceInput.ts 消费",
    ("POST", "/coplay/arm"): "陪玩模式开关，Emerald-client CoplaySettingsPage 消费",
    ("POST", "/coplay/disarm"): "陪玩模式开关，Emerald-client CoplaySettingsPage 消费",
    ("POST", "/coplay/device/poll"): "Windows 客户端领取陪玩采集租约，管理面只读状态，不构造设备证据",
    ("POST", "/coplay/device/result"): "Windows 客户端提交真实游戏状态/截图，管理面不伪造采集报告",
    ("PUT", "/period"): "经期输入由 Emerald-client 健康设置页消费，管理面板不重复收集用户健康数据",

    # 外部 bridge / provider adapter 入口：由受限 integration token 的自动化进程调用；
    # 管理页只提供会走同一 Garden 提交逻辑的 manual_test，不暴露任意外部载荷编辑器。
    ("POST", "/integrations/forum/events"): "外部 forum provider adapter 入口，不在管理面板构造任意外部事件",
    ("POST", "/integrations/garden/wake"): "独立 Garden bridge injector 入口，管理页仅提供受保护的 manual_test",
    ("POST", "/integrations/garden/test-wake"): "仅供管理员受保护的 Garden 手动测试入口；Integrations 页面冻结为兼容深链，不提供生产操作 UI",

    # ── 梦境正式对话流程（区别于管理面板做的"世界/剧本编辑"与"梦境状态观测"）
    ("POST", "/dream/world-casts"): "桌面端在本地审阅选角后另存版本",
    ("POST", "/dream/recall-access"): "逐场确认仅由桌面单人梦境回放页发起",
    ("POST", "/dream/enter"): "梦境对话流程由桌宠客户端驱动，管理面板只做世界/剧本编辑与状态观测",
    ("PATCH", "/dream/session"): "仅在桌面单人梦境 SessionChoices 中调整当前场次，管理页只编辑长期偏好",
    ("POST", "/dream/chat"): "同上，梦境对话由 Emerald-client 驱动",
    ("POST", "/dream/exit"): "同上，梦境硬退出由 Emerald-client 驱动",
    ("POST", "/dream/wake"): "同上，梦境软挽留闸门由 Emerald-client 驱动",
    ("POST", "/dream/resume"): "同上，挽留后留下由 Emerald-client 驱动",
    ("PATCH", "/dream/settings"): "persona 级设置，供桌面客户端使用（docs/feature-control-surface.md §1）",

    # ── 客户端播放与会话接口：后端配置已迁往管理面板，
    #    管理面板不重复做界面 ──────────────────────────────────────────
    ("PUT", "/settings/model-routing"): "桌面端切换已有模型路由，persona 级设置（docs/feature-control-surface.md §1）",
    ("POST", "/settings/tts-desktop"): "桌面语音播放开关，persona 级设置（docs/feature-control-surface.md §1）",
    ("POST", "/settings/tts-auto-play"): "分场景自动播放设置，persona 级设置（docs/feature-control-surface.md §1）",
    ("POST", "/tts/synthesize"): "按需合成语音，桌面端 {text,emotion}->{audio_b64,mime} 契约，非管理面板功能",

    # ── 手机端（Emerald-mobile）专属通道 ────────────────────────────────
    ("POST", "/mobile/activate"): "手机端上线激活，Emerald-mobile backend_client.dart 消费",
    ("POST", "/mobile/deactivate"): "手机端下线停用，Emerald-mobile backend_client.dart 消费",
    ("POST", "/mobile/ack"): "手机端消息确认，Emerald-mobile backend_client.dart 消费",
    ("POST", "/mobile/realtime/metric"): "手机实时连接指标上报，由移动客户端消费；管理面不伪造客户端测量",
    ("PUT", "/mobile/push/devices/self"): "Android 系统推送安装注册，需同凭据 Reality 会话",
    ("POST", "/mobile/push"): "向手机端推送消息，Emerald-mobile backend_client.dart 消费",
    ("POST", "/sensor/push"): "手机传感器数据上报，Emerald-mobile 消费",
    ("POST", "/sensor/realtime"): "桌面端实时传感器快照，Emerald-client sensor 消费",
    ("POST", "/phone_control/step"): "手机自动化设备侧逐步协议，Emerald-mobile 每步上报并获取下一动作",
    ("PATCH", "/settings/prompt-assets"): "Prompt 资产部分更新，已确认由 Emerald-mobile PATCH 调用",

    # ── 群聊/群梦：面向 Emerald-mobile，管理面板未做对应界面 ────────────────
    ("POST", "/group/create"): "建群，Emerald-mobile backend_client.dart 消费",
    ("POST", "/group/{group_id}/send"): "触发 arbiter 一轮，Emerald-mobile backend_client.dart 消费",
    ("PATCH", "/group/{group_id}/roster"): "改群成员，Emerald-mobile backend_client.dart 消费",
    ("PATCH", "/group/{group_id}/settings"): "改群设置，Emerald-mobile backend_client.dart 消费",
    ("POST", "/group/{group_id}/dream/enter"): "群聊入梦，Emerald-mobile backend_client.dart 消费",
    ("POST", "/group/{group_id}/dream/send"): "群聊梦境发言，Emerald-mobile backend_client.dart 消费",
    ("POST", "/group/{group_id}/dream/exit"): "群聊梦境硬退出，Emerald-mobile backend_client.dart 消费",
    ("PATCH", "/group/{group_id}/dream/settings"): "改群聊梦境设置，Emerald-mobile 消费（暂无对应 UI）",

    # ── 旧版兼容：管理面板已改用 /dream/presets/{preset} 的独立预设编辑 ────────
    ("PUT", "/dream/worlds/{world}/preset"): "旧版世界同名预设兼容路由；当前管理面板使用独立 /dream/presets 编辑接口",

    # ── 活动类小游戏/阅读：桌宠客户端自带活动窗口 UI，非管理面板 ────────────
    ("POST", "/activity/chess/start"): "国际象棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/chess/move"): "国际象棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/chess/close"): "国际象棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/chess/ai_move"): "国际象棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/chess/chat"): "国际象棋活动内对话，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/chess/comment"): "国际象棋活动主动评论，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/start"): "五子棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/move"): "五子棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/close"): "五子棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/ai_move"): "五子棋活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/chat"): "五子棋活动内对话，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/gomoku/comment"): "五子棋活动主动评论，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/start"): "阅读活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/turn_page"): "阅读活动翻页，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/close"): "阅读活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/library/add"): "阅读书库管理，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/start_from_library"): "阅读活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/library/delete"): "阅读书库管理，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/library/rename"): "阅读书库管理，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/library/categorize"): "阅读书库管理，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/reading/chat"): "阅读活动内对话，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/dream_seed/start"): "梦境预构活动，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/dream_seed/chat"): "梦境预构活动内对话，UI 在 Emerald-client 桌宠活动窗口",
    ("POST", "/activity/dream_seed/close"): "梦境预构活动，UI 在 Emerald-client 桌宠活动窗口",

    # ── 暂无已知调用方的细粒度写接口（管理面板走批量 PUT /profile 覆盖达到同等效果）
    ("PUT", "/memory/{user_id}/profile/important-facts/{index}"): (
        "细粒度覆盖单条 important_fact 的 API；管理面板经 PUT /users/{uid}/profile "
        "批量覆盖整个数组达成同等效果，暂无客户端单独调用此接口；如确认无用可另开工单清理"
    ),
    ("PUT", "/memory/{user_id}/identity/{key}"): (
        "细粒度覆盖单个 user_identity 维度的 API，暂无客户端单独调用；如确认无用可另开工单清理"
    ),
    ("PUT", "/stt-presets/presets/{name}"): (
        "语音识别命名连接由语音页 tts-config.html + character.js 保存；扫描源是拆分后的管理面静态包，"
        "不要求路径字面量出现在 index.html 壳里"
    ),
}


def _iter_routes():
    """Use the application's registered routes, including multiline decorators."""
    from admin.admin_server import app
    from fastapi.routing import APIRoute

    for route in app.routes:
        if isinstance(route, APIRoute):
            endpoint = inspect.unwrap(route.endpoint)
            module = endpoint.__module__
            lineno = inspect.getsourcelines(endpoint)[1]
            for method in sorted(route.methods & {"POST", "PATCH", "PUT"}):
                yield method, route.path, module, lineno


def _loaded_ui_source():
    """Only shell-loaded scripts and declared lazy fragments count as references.

    This is an inventory guard; execution is checked by the browser job and the
    OAuth API tests, never inferred from a URL occurrence.
    """
    from html.parser import HTMLParser

    class Assets(HTMLParser):
        def __init__(self):
            super().__init__()
            self.paths = set()

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "script" and attrs.get("src", "").startswith("/static/"):
                self.paths.add(attrs["src"].split("?", 1)[0].removeprefix("/static/"))
            if attrs.get("data-page-fragment"):
                self.paths.add(f"pages/{attrs['data-page-fragment']}.html")

    shells = [(STATIC / name).read_text(encoding="utf-8") for name in ("index.html", "onboarding.html")]
    assets = Assets()
    for shell in shells:
        assets.feed(shell)
    assert assets.paths
    source = "\n".join([*shells, *((STATIC / path).read_text(encoding="utf-8") for path in sorted(assets.paths))])
    # Normalize encoded path concatenations as well as template literals.
    return re.sub(r'''['"]\s*\+\s*encodeURIComponent\([^;\n]+?\)(?:\s*\+\s*['"])?''', "PARAM", source)


def _path_pattern(full_path: str) -> re.Pattern:
    """把 `{param}` 段替换成通配符——UI 里路径参数通常写成模板字面量 `${var}`。"""
    segments = full_path.split("/")
    parts = [
        r"[^/'\"`]+" if seg.startswith("{") and seg.endswith("}") else re.escape(seg)
        for seg in segments
    ]
    return re.compile("/".join(parts))


@pytest.mark.parametrize("path", (
    "/image-gen-presets/presets/{name}/test",
    "/model-presets/routing-profiles/{name}/rename",
    "/settings/tools/enable-all-internal/preview",
    "/settings/onboarding/preview",
    "/memory-consolidation/life-events/rollback",
    "/memory/rumination-cues/{cue_id}/consume",
    "/memory-consolidation/rumination/trigger",
    "/memory-consolidation/rumination/rollback",
))
def test_recent_panel_posts_are_discoverable(path):
    assert ("POST", path) not in NO_ADMIN_UI_WHITELIST
    assert _path_pattern(path).search(_loaded_ui_source()), path


def test_no_admin_ui_whitelist_entries_are_stale():
    """白名单里的每一条都必须对应一个真实存在的路由，否则说明接口已改名/删除，白名单该跟着清理。"""
    real_routes = {(method, full_path) for method, full_path, _, _ in _iter_routes()}
    stale = sorted(set(NO_ADMIN_UI_WHITELIST) - real_routes)
    assert not stale, (
        "NO_ADMIN_UI_WHITELIST 里有找不到对应真实路由的过期条目（接口可能已改名/删除），"
        f"请清理：{stale}"
    )


def test_write_routes_are_referenced_in_admin_ui_or_whitelisted():
    """admin/routers/*.py 里的每个写接口，要么被 index.html 引用，要么在白名单里写明理由。"""
    index_source = _loaded_ui_source()
    unexplained = []
    for method, full_path, module, lineno in _iter_routes():
        key = (method, full_path)
        if key in NO_ADMIN_UI_WHITELIST:
            continue
        if _path_pattern(full_path).search(index_source):
            continue
        unexplained.append(f"{method} {full_path}  ({module}.py:{lineno})")

    assert not unexplained, (
        "以下写接口在 admin/static/index.html 里找不到引用，也没有加入白名单："
        "\n  " + "\n  ".join(unexplained) +
        "\n\n要么把 UI 接上，要么在 NO_ADMIN_UI_WHITELIST 里显式加一条并写明理由。"
    )
