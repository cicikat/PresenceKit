"""Turn-local schema discovery, after all existing exposure filters.

These protocol controls deliberately are not dispatcher business tools: they
cannot execute actions, grant permissions, or produce completion evidence.
"""
from __future__ import annotations

from core.prompt_language import text as _pt

from copy import deepcopy


CATEGORIES = {
    "browser": "网页浏览与浏览器操作",
    "desktop": "电脑桌面与应用操作",
    "artifacts": "交给用户看/下载的文件：新建、查找、读取、续写和修改以前交付的文件（不是你自己的笔记）",
    "fs": "文件与工作区操作",
    "gmail": "你自己的 Gmail 邮箱：查看收件箱、搜索、读信、发信和同线程回复",
    "info": "外部信息与资料：时间、天气、网页搜索、小红书、用户文档、持久分段概要与文档笔记的读取/补充/修改、屏幕与摄像头",
    "life": "一起生活的小事：花园、喝一杯、听歌、玩具文件",
    "mcp": "已授权的外部 MCP 服务",
    "memory": "回想你们之间过去发生的事：日记、情景记忆、事件、用户资料",
    "phone_control": "手机控制",
    "qzone": "QQ 空间：查看好友动态/说说/评论，发布、评论与点赞",
    "schedule": "到点提醒与日程：答应了以后某个时间要做/要提醒的事",
    "self": "你自己的空间：想长期记住、整理、积累的东西（笔记、资料表、自制工具、给自己定的习惯 AGENT.md）",
    "self_management": "已授予角色的自身能力管理",
    "system": "系统与设备管理",
    "media": "生成图片：按提示词画图",
}
# Presentation groups partition already-authorized schemas; config and execution
# continue to use the registry category.
DISCOVERY_GROUPS = {
    **CATEGORIES,
    "image_inspection": "用视觉模型实际查看已有图片、截图或图片产物；可按 SHA-256 图片指纹或产物 ID 检查画面和排版",
    "device_files": "本机授权目录与文件：查找、读取、编辑和跟进桌面文件任务",
    "web_preview": "本机网页预览：打开、操作、截图和检查授权工作区内的页面",
    "cloud_tasks": "云沙盒后台任务：派单、查询、回复提问或停止",
    "credential_vault": "密码保险箱：查已保存凭据的元数据或请求用户填写",
    "character_plans": "角色自己的长期目标和定时自唤醒：创建、调整或取消",
}
LOAD_GUIDANCE = {
    "character_plans": "询问已设目标或唤醒时先读取相应账本；只有查询返回空列表才能说没有记录。",
    "device_files": "在已授权工作区内操作。简单读查用单项操作；按游标续读，截断结果只代表一页。复合任务使用明确的操作意图；启动后沿用同一任务 ID 核对进度、纠正或取消。已受理只表示提交，只有保存核验回执才能声称改动已保存。",
    "web_preview": "用已授权工作区打开本地网页，后续沿用同一会话和新快照引用。截图后需要视觉检查时使用真实截图哈希。",
}

# Mention a concrete action only if that business tool survived the exposure filters.
LOAD_ACTION_HINTS = {
    "manage_goal": "查询目标清单时，先调用 manage_goal(action=list) 再答。不要用示例、假设或加载回执代替真实查询。",
    "device_file_read": "读取指定文件的正文用 device_file_read；仅检查元数据不能回答正文。",
}

# One line per category: when to reach for it. Only categories that are actually
# exposed this turn are rendered (see routing_hint()).
ROUTES = {
    "character_plans": "自己的长期目标和自唤醒",
    "device_files": "读写授权工作区文件",
    "cloud_tasks": "查询或操作云沙盒任务",
    "web_preview": "本地网页预览和截图",
    "image_inspection": "用视觉模型检查已有图片",
    "credential_vault": "查询凭据元数据",

    "self": "想长期记住或整理自己的东西",
    "memory": "想起以前的事",
    "schedule": "答应了到点提醒",
    "info": "查此刻的信息",
    "qzone": "查看或发布 QQ 空间说说、评论和点赞",
    "life": "花园、喝一杯、听歌这类一起生活的小事",
    "artifacts": "给用户做文件，或查找、续写、修改你以前交付的文件",
    "desktop": "电脑上的操作",
    "browser": "打开网页或操作浏览器",
    "fs": "查找或操作工作区文件",
    "gmail": "查看、搜索或阅读自己的邮件，发送新邮件或回复原会话",
    "phone_control": "操作已连接手机",
    "mcp": "按需使用当前获准的外部服务",
    "self_management": "需要调整已授权由你管理的功能",
    "system": "查询或操作系统设备",
    "media": "想画一张图、生成图片",
}
PREFIX = "load_tools_"


class ToolDiscovery:
    def __init__(self, schemas: list[dict], registry: dict, notes: dict[str, str] | None = None,
                 *, direct: frozenset[str] = frozenset()):
        # notes: optional per-category suffix for the entry description (e.g. the
        # character's own recipe names). Presentation only; never grants anything.
        self.notes = dict(notes or {})
        self.direct: list[dict] = []
        self.groups: dict[str, list[dict]] = {}
        for schema in schemas:
            name = (schema.get("function") or schema).get("name", "")
            if name in direct:
                self.direct.append(deepcopy(schema))
                continue
            spec = registry.get(name, {})
            category = spec.get("category")
            if category in CATEGORIES and not name.startswith(PREFIX):
                group = category if category == "mcp" else spec.get("discovery_group", category)
                self.groups.setdefault(group if group in DISCOVERY_GROUPS else category, []).append(deepcopy(schema))
        self.loaded: set[str] = set()

    def _contents(self, category: str) -> str:
        """List the tool names behind one entry so folding hides definitions, not existence.

        Without this the model only sees a category label and cannot tell that,
        say, a heart-rate reader lives behind ``memory`` — which made several
        exposed tools effectively unreachable.
        """
        entries = []
        for schema in self.groups[category]:
            function = schema.get("function") or schema
            name = function.get("name")
            if not name:
                continue
            limit = 54 if category == "memory" else 80
            description = " ".join(str(function.get("description") or "").split())[:limit]
            entries.append(f"{name}：{description}" if description and category != "mcp" else name)
        listed = "；".join(entries)
        text = (_pt('含：') + f'{listed}' + '。') if listed else ""
        if category == "self":
            text += _pt('需要积累MCP用法时，可以在自己的空间维护笔记或能力表，记录真实用途、调用结果与限制；使用前重新核对当前连接和授权，旧笔记不证明能力仍可用。')
        note = self.notes.get(category)
        return f"{text}{note}" if note else text

    def routing_hint(self) -> str:
        """Direction table: which entry fits which kind of intent (exposed ones only)."""
        parts = [f"{_pt(ROUTES[c])} → {c}" for c in ROUTES if c in self.groups and c not in self.loaded]
        return "；".join(parts) + "。" if parts else ""

    def guidance(self) -> str:
        hint = self.routing_hint()
        return (_pt('已有定义的工具直接调用。load_tools_ 开头的入口只加载定义，参数必须是空对象 {}。下一轮才给具体工具传业务参数。')
                + (_pt('找工具的方向：') + hint if hint else "")
                + _pt('例如 {"name":"load_tools_分类名","arguments":{}}。所有加载入口均无参数，禁止提前传 action、文件名或 ID。'))

    def schemas(self) -> list[dict]:
        result = list(self.direct)
        for category, description in DISCOVERY_GROUPS.items():
            if category not in self.groups:
                continue
            if category in self.loaded:
                result.extend(self.groups[category])
            else:
                description = _pt(description)
                result.append({"type": "function", "function": {
                    "name": PREFIX + category,
                    "description": ((_pt('加载') + f'{description}' + _pt('的工具定义。') + f'{self._contents(category)}' + _pt('仅加载，参数固定为 {}。'))),
                    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                }})
        return deepcopy(result)

    def load(self, name: str, arguments: object) -> tuple[str, bool]:
        category = name.removeprefix(PREFIX)
        if not name.startswith(PREFIX) or category not in self.groups or arguments != {}:
            return _pt('工具分类加载失败：入口不可用或参数非法。未执行任何业务操作。'), False
        if category in self.loaded:
            return _pt('该分类已加载。请使用当前提供的具体工具。未执行任何业务操作。'), False
        self.loaded.add(category)
        receipt = (_pt('已加载 ') + f'{category}' + _pt(' 的工具定义，下一轮可调用具体工具。未执行任何业务操作。'))
        if category == "artifacts":
            receipt += _pt('既有交付文件先定位、读取，再修改并核对同一份文件。')
        elif category == "info":
            receipt += _pt('上传资料用文档工具；用户发过的长消息用长消息工具。')
        if category in LOAD_GUIDANCE:
            receipt += _pt(LOAD_GUIDANCE[category])
        for schema in self.groups[category]:
            hint = LOAD_ACTION_HINTS.get((schema.get("function") or schema).get("name"))
            if hint:
                receipt += _pt(hint)
        return receipt, True
