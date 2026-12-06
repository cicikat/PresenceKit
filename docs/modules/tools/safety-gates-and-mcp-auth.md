<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 1–151 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 MCP 默认不要求本地分类白名单（用户可主动收窄），工具无需风险说明或确认。手机自动化与设备动作已去除起手/敏感页面确认；设备系统权限、连接、取消和执行预算保持有效。

# 工单 288 权限更新

角色工具默认全开，不再设 safe/danger 模式，不要求执行风险说明或二次确认。用户可在管理面手动调整工具及角色权限；首次配置与连接检查提供提示。`/system/meta-mode` 已删除，消费端不得再依赖该接口。鉴权、来源、参数、角色范围和实际依赖检查仍适用。

# docs/tools.md — 工具系统

T8-F：通知默认标题及退出状态工具的名称从可信 `Invocation.char_id` 取得，模型参数
不能选择主体。`frame_tool_result` 由本轮 prompt_builder 传入角色快照名称，不反查活跃
角色。媒体工具贯穿 uid/char_id，图片缓存签名包含 scope；细节与验证见
[T8-F/G 收口](docs/archive/companion/migration-cutover-t8-f-g.md)。

T6.1：JSON 卡必须是对象，存在的顶层 `presence_ext` 也必须是对象；上传、保存、
模板新建和绑定写入复用 loader 的同一校验。旧工具字段与非法分路策略在落盘前返回
422。一般角色加载失败时返回空工具面，不继承全局工具或开放 self-management 网关；
普通文本回复和失败诊断保留。独立管理面配置写入在三方合并后再次验证 T6 schema。

329：`read_life_records` 的 `cursor` 续索引、`record_id/offset` 读详情及正文续页；
结果区分索引、empty、detail、denied、not_found，不把空筛选当作全部资料不存在。
购物数量/份量可直接支撑生活问题分析，不要求先创建 self_db。聊天和自主链共用轮内
成功结果复用规则：工具名+参数+uid/角色/origin+授权/数据版本，失败或不确定结果不缓存。
来源与实际模型验收见 [329 交付](refactors/329-memory-temporality-and-read-reliability.md)。

AR-02（327）：`core/tool_dispatcher.py` 保留向外稳定入口，内部不反查 Facade；
`core/tool_runtime/state.py` 唯一持有注册表，`registry.py` 组合域注册及显式覆盖。
`core/tool_runtime/` 分担暴露、准入、参数校验、执行与结果。
`core/tools/*_definitions.py` 将同域 schema、既有实现适配与 `invoke` 元数据放在一起；
已有工具模块继续用原 `register_tools()`，不复制实现。新增工具可随注册提供
`invoke(Invocation)`，始终先经过 `execute_structured()` 的统一闸门。
可信主体与模型参数分离；原权限、结果及审计语义不变。迁移证据见
[AR-02](refactors/ar02-dependency-cleanup.md)。测试隔离使用
`registry.temporary_registry()`；旧内置签名继承须显式指定
`inherit_builtin_adapters=True`，只在注册覆盖时解析，执行时不扫描定义域。
禁止替换 dispatcher 的整个注册表属性。MCP 与公开 alias 始终引用同一字典。

314：artifacts 类新增持久桌面预览 `browser_session_start/action/status/cancel`、`browser_snapshot/screenshot/console/visual_review`，沿用 owner 私聊 Path C 与设备工作区权限。开始/交互/取消按 write 分类，证据读取按 read 分类；仅授权的隔离本地页面可交互。截图与视觉评审是独立动作，页面文字与视觉观察不得提升为授权或文件保存证据。旧 `browser_automation` 和 remote_server 本机执行限制保留。合同及支持边界见 [设备文件合同](device-file-agent-contract.md#isolated-desktop-browser-preview-314)。

272 B：QQ 空间发布、评论、点赞及有界只读查询走独立 `qzone` 分类、owner/角色/账号闸门与标准 portable schema；详见 [qzone-integration.md](qzone-integration.md)。

`pin_tool_result/unpin_tool_result/list_tool_result_pins` 标记真实结果供后续1..10轮临时复用，最多3项，保留历史时刻及权限约束；见 [tool-result-pins.md](tool-result-pins.md)。

原独立收藏工具 `save_quote/search_quotes/read_quote/write_quote_note` 已于 P1-E 退役，由通用创作空间工具 `space_add_item`（`quote_collection` 模板，受 Event Store 来源校验）承接；历史设计见归档 [quote-notebook.md](../../archive/companion/quote-notebook.md)。

`read_message_context(message_id, direction, count)` 精确展开引用上/下最多10条保留现实消息，带作者和完整时间；缺失、遗忘、跨作用域锚点不可用，不做同文匹配。详见 [backend-integration.md](backend-integration.md#引用回复reply_to)。

原独立饮食工具 `read_food_preferences` 已于 P1-E 退役，饮食约束与口味偏好统一经由 Unified Facts 与通用 `character_self_db` 承接；历史设计见归档 [food-memory.md](../../archive/companion/food-memory.md)。

280：上传 TXT/MD/DOCX 保存完整解析正文；`read_document` 提供最多6000字符的连续分页、带位置目录、continue进度接续和分块全文概要。上传引用可直接回读，详情见 [document-reading.md](document-reading.md)。

281：info 类新增 `read_document_notes` / `write_document_note`，owner 私聊可检索持久分段概要与角色注释，并新建、追加或替换角色笔记。自动概要只读、修改版本校验、原文位置回读及容量限制见同一文档；不写用户长期记忆。

聊天 Path C 现使用[分类按需加载](tool-discovery.md)：授权和预设过滤后，首轮只给
`load_tools_<category>` 入口；加载后下一轮才提供该类完整 schema。发现不执行业务、
不产生成功证据；native 与 relay 共用轮内暴露面、预算及原执行闸门。

Brief 249：删除未被生产链调用的旧工具名单生成器；Path A 仍使用 probe builder，Path C 仍使用经过 exposure 过滤的 schema。Author's Note 的工具事实规则现在适用于每一步实际返回，不再用初始“无工具结果”否定后续调用。nudge 开关只控制软提示，不改变成功/失败证据要求。

## 工具 meta 文本泄漏闸门（工单组「语音链路 · 工具文本泄漏 · 视频帧差分」工单 C）

工单 305 增加模型工具控制文本闸门。普通正文识别 sentinel、XML 工具标签与模型内部特殊标记。流式出口暂存跨块前缀，控制文本不会进入 delta。工具决策保留结构化调用，仍须通过当前暴露范围、参数 schema 和执行权限。工具后的收尾失败按整轮失败处理；若收尾正常返回空正文，但同轮工具链已有完整自然回答，则复用该回答并重新经过完成声明与工具元数据守卫，不重放工具。两份正文均为空时仍明确失败。工具返回 `outcome_unknown` 时停止本轮工具链，并告知结果待核实。

症状：聊天里出现「加载…的工具定义。含：…只发现工具，不执行任何业务操作；下一轮才能调用具体工具。」
这类文本。它不是系统把工具结果当回复发出（`role: tool` 消息只参与下一轮推理，不会成为 outcome），
而是模型复述了 system 里看到的工具目录：分类折叠发现的 `load_tools_<category>` schema `description`
（`core/tool_discovery.py`），或 xml_fallback 把 schema 描述按文本拼进 system 的 `_build_xml_tool_desc()`。

检测函数 `core/tool_grounding.py::detect_tool_meta_leak(text, tool_names)`，命中任一即判泄漏：
`tool_discovery` 的固定短语（「只发现工具，不执行任何业务操作」「下一轮才能调用具体工具」
「的工具定义。」「该分类已加载。请使用当前提供的具体工具」）、`load_tools_` 前缀、同一文本里
列出 ≥3 个已暴露工具名。刻意用短语组合而非「工具」「不执行」这类单词，普通对话提到工具不会误杀。

三个接入点（都在「已决定发送」之前，不在 `_sanitize_assistant_message` / `turn_sink`，那里只管
history 落盘，拦不住已发出的回复）：

| 路径 | 位置 | 命中后 |
|---|---|---|
| 聊天 Path C 自然结束且未调用过工具 | `Pipeline._guard_tool_meta_leak()`（`ToolTurnRunner.run` 在 `_guard_unverified_claim` 之后） | 追加 system 指令静默重试一次；重试仍泄漏则返回固定兜底话术，不发泄漏文本；重试异常 fail-open 保持原回复 |
| autonomy 的 `talk_owner.text` | `core/autonomy/talk_gate.py::send()` | 拒绝本次发言，返回 `tool_meta_leak`（run 落成 `talk_canceled`），不进 turn_sink；无生成上下文可重试 |
| xml_fallback 解析失败兜底 | `llm_client.chat_turn()` 的 xml_fallback 分支 | 丢弃泄漏文本（`ChatTurn.content=""`、无工具调用），不再原样当 content 返回 |

观测：每次命中记 `runtime_signal_observability`（`category=tool_loop_discovery`，
`code=tool_meta_leak`；重试仍泄漏另记 `tool_meta_leak_retry_failed`），经既有
`GET /observability/runtime-signals`（`state.read`）读取，不含正文。

2026-10-07 B2：Path C 用过工具后的强制收尾和流式出口已补入发送前检查；流式收尾先收齐，
因此该路径首字显示延后。新增独立“加载辅助工具中，请稍后”播报检测；用户引用此句不会按播报匹配。
重试异常时已确认泄漏的原回复也不发送，返回失败提示，取代上表旧 fail-open 行为。
`tool_discovery.py` 的折叠描述文案不变，权限和执行合同不变。
xml_fallback 的工具暴露策略（`_build_xml_tool_desc()` 仍把 schema 描述拼进 system）本单未改，
只在输出端兜底；`docs/modules/agent-runtime/model-presets.md` 因此无需变更。observe：未用真实 xml_fallback preset
做端到端复现与回归，单测只覆盖检测函数与三个接入点。

---

## MCP optional authentication (Brief 195)

The MCP import form starts with an empty header map. A bearer header is added
only by an explicit operator action, for example `Authorization: Bearer
${MCP_TOKEN}`. Empty headers are passed through as `{}` so unauthenticated MCP
servers can connect; an explicitly configured missing environment variable
continues to fail closed in the backend resolver. Header values are never
returned by the settings read projection or written to the UI URL.

## Memory Event read tools (Brief 201)

Path C owner-private function calling may expose the three read-only tools
`search_events`, `expand_event_window`, and `get_related_events` when the
effective tool-loop exposure includes category `memory`. They always receive
the frozen `uid + char_id` dispatcher scope and can read only the `reality`
event ledger; Path A, Dream, Stage, group, scheduler, and write paths do not
expose them.

`search_events` is the bounded seed lookup. `expand_event_window` reads a
deterministic temporal window, while `get_related_events` follows only
deterministic stored edges at depth 1. Each result includes `event_id`, time,
actor, topics/kind, source, turn ID, bounded evidence text, and relation
metadata where applicable. Per call limits are 20 events, 12,000 output
characters, 1,200 evidence characters per event, and one relation hop.

Tool results are untrusted data and are framed through the normal tool-result
boundary. Query failures, missing events, invalid scopes, and limit violations
return a structured `outcome_unknown` payload; they never claim success. Calls
are recorded in the existing action trace with bounded arguments and status,
but raw evidence is not written to `short_term`, `event_log`, or action trace.

## Intiface / 硬件工具冻结（Brief 151）

`toy_vibrate`、`toy_stop`、`toy_pattern` 与 `toy_job_status` 的实现和注册表条目保留，
但 `hardware.intiface_opt_in` 默认为 `false`。冻结时它们不会进入普通聊天 schema、
Tool Loop、autonomy 或 Self Capability，也不能通过直接 dispatch 执行；配置中的单工具
开关不能绕过这个总闸。显式 opt-in 后仍保留 owner 私聊、角色授权和现有硬件安全门。

## MCP 批量授权与严格白名单（Brief 135）

管理面 `PATCH /settings/mcp/{name}` 支持一次性的 `bulk_authorize` 动作，值只能是
`default` 或 `unrestricted`。后端只使用当前已连接 server 的 `list_tools()` 快照构造
`allow_tools`，不会信任前端提交的工具名；一次请求只写一次配置并触发一次 server 热重载，
响应包含 `processed_count`、最终 `allow_tools`、`tool_policy` 和 `reload_status`。

`default` 只补齐缺失的本地 policy，保留已有显式策略；可靠只读工具使用 `read`，其他工具
使用 `write`，新生成的普通策略统一写入 `require_confirm: false`。旧 require_confirm 标记不再改变执行；管理员可以逐工具
调整权限。导入、普通保存和批量默认授权
共用同一套生成规则。
`unrestricted` 是管理员明确选择的无限制执行模式，会为当前发现的全部工具写入
`effect: unrestricted`、`idempotent: true`、`require_confirm: false`，由管理面保存权限配置。

开启 `mcp_servers.require_local_policy` 后，`allow_tools: []` 表示零授权，不再表示全部允许。
普通保存会先补齐当前运行时快照中的缺失 policy；若仍有 allowlisted 工具没有有效本地 policy，
请求会在写盘前失败。非严格 legacy 模式保留空白 allowlist 的兼容行为。

