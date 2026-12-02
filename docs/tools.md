工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 MCP 默认不要求本地分类白名单（用户可主动收窄），工具无需风险说明或确认。手机自动化与设备动作已去除起手/敏感页面确认；设备系统权限、连接、取消和执行预算保持有效。

# 工单 288 权限更新

角色工具默认全开，不再设 safe/danger 模式，不要求执行风险说明或二次确认。用户可在管理面手动调整工具及角色权限；首次配置与连接检查提供提示。`/system/meta-mode` 已删除，消费端不得再依赖该接口。鉴权、来源、参数、角色范围和实际依赖检查仍适用。

# docs/tools.md — 工具系统

T8-F：通知默认标题及退出状态工具的名称从可信 `Invocation.char_id` 取得，模型参数
不能选择主体。`frame_tool_result` 由本轮 prompt_builder 传入角色快照名称，不反查活跃
角色。媒体工具贯穿 uid/char_id，图片缓存签名包含 scope；细节与验证见
[T8-F/G 收口](refactors/migration-cutover-t8-f-g.md)。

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

收藏工具 `save_quote/search_quotes/read_quote/write_quote_note` 属于 memory 类，复用精确消息锚点，保存双方原话并独立更新笔记。说明及观测权限见 [quote-notebook.md](quote-notebook.md)。

`read_message_context(message_id, direction, count)` 精确展开引用上/下最多10条保留现实消息，带作者和完整时间；缺失、遗忘、跨作用域锚点不可用，不做同文匹配。详见 [backend-integration.md](backend-integration.md#引用回复reply_to)。

`read_food_preferences(query, limit)` 属于 memory 类，按权威 uid/char 读取实际饮食评价与已记录餐次。描述说明推荐前、遇到拒绝或评价改变时查询。写入走发送后独立证据抽取；见 [food-memory.md](food-memory.md)。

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
只在输出端兜底；`docs/model-presets.md` 因此无需变更。observe：未用真实 xml_fallback preset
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

## 工具触发路径

### 媒介 MCP 熟练度门控（Brief 61）

`mcp_proficiency` 按 MCP server 配置成长域与等级 tiers。连接层仍注册全量工具；
tool-loop schema 暴露层根据角色级 `interest_state` 的同域最高 level 过滤，`execute_structured()`
再做一次防御性校验。未列入配置的 server 以及 tiers 从未列出的工具视为器官类，行为不变。
未解锁调用只返回中性失败文本，不记录动作痕迹，也不暴露等级或配置细节。

当前真正接入主流程的触发路径有两类：

### 静态 action ownership（Brief 132）

后端发出的 action 由 `core.tool_dispatcher.resolve_action_target()` 按静态表路由：
桌宠 v0.1 allowlist 中的既有动作只发给 `desktop_ws`，`show_heart` 只发给
`device_ws`。未登记 action fail-closed，不会广播给任意连接。设备动作只接受设备
ack，离线、NACK 或超时均为明确失败，且没有桌宠文件队列 fallback；桌宠动作保留既有
WS 后 `agent_actions.json` fallback。此处不是 capability negotiation，v0.1 不新增
hello 字段或协商流程。

```
路径A：统一 pre-pipeline 路由
  QQ 私聊 / /desktop/chat / mobile 前台
    → trusted_user_text（media merge 前捕获）
    → core.pretool_router.route_pretool(...)
    → 注册表 keywords 仅记录 candidate_tool_names 供观测，不证明真人来源、明确意图或 must-call；工具仍由正常探针 / Path C 自主选择
    → 再检查显式快速路径白名单（当前仅 get_time；与 keywords 无关）
    → 未命中且 Path C 未激活时，走 get_probe_prompt + Path A 的 function schema
    → 探针 user message 只含 trusted_user_text 与短期引用块，不含 media span 或主生成 prompt
    → QQ / desktop / mobile 共用同一 Path A 暴露面；不再由通道决定 category
    → 严格解析 native function call 或完整封闭的 <tool_call> 编码，再 execute_structured(origin="user_live")
    → 结果只以 bounded tool_result 写入 prompt 层10，带生成时间与 validity（current_turn / execution_failed / outcome_unknown）；raw probe 文本绝不进入主 prompt

  WAITING_CONFIRM / WAITING_INPUT 也由同一入口消费，分别返回结构化 confirmation_request
  或 missing_parameter_request；/chat 管理面板冻结入口仍不走工具探针。
```

明确意图会进入 `11_tool_grounding` 事实闸。若工具未暴露、探针未选中或执行失败，
主模型只能如实说明未完成/结果不明；不能把口头承诺、历史 `action_trace` 或失败兜底文案
说成已经查到、控制或完成。输出端还会对完成式断言做一次 fail-closed 校验。

**memory 类工具默认不走探针，路径C（tool loop）激活时才对主 LLM 可见。** 管理员可在
`tool_exposure.path_a` 显式加入该类；这会同时影响 QQ、desktop 和 mobile，不能只为一个端开启。
`read_diary`/`backfill_diary`/`read_watch`/`search_diary`/`get_profile`/`get_episodic` 已注册且 `execute_structured()` 能执行。
`read_hds_heart_rate` 是独立的只读 memory 工具，按 owner uid 读取 HDS 最新样本、新鲜度、近 3 分钟统计与上次自动化评估/候选；查询不会重新运行推断或消耗候选冷却。只有实际启用 memory 工具暴露面时，角色才能自主调用，且受 `hds_local.character_read_enabled` 二次门控（详见 `docs/scheduler.md`）。
`backfill_diary` 是 info 写工具，沿用工具开关、角色授权和冻结会话 `uid+char_id`，仅 owner 私聊的 `user_live` / `assistant_loop` / `assistant_loop_relay` 可执行。
路径A不把 memory 类喂给探针。Fable R5 已修复与 Author's Note 工具承诺的落差：
层11 Author's Note 现在是条件分支，有 `tool_result` 时提示已提供，无时明确禁止编造，
不再承诺主 LLM 可以调用工具。见 `docs/known-issues.md` F11。

```
路径C：tool loop 多步工具执行器（Brief 28，function_calling 模型专用）
  激活条件（三者同时成立，tool_dispatcher.tool_loop_active(uid)）：
    - 有效 tool_loop 开关 = true：角色卡 presence_ext.tool_loop="on" 强制开启，
      "off" 强制关闭，字段缺失/非法时回落 config.yaml tool_loop.enabled（默认 false）
    - uid 是 owner 的真实私聊轮（QQ 私聊 main.py / /desktop/chat，群聊在到达判断前已提前 return）
    - chat preset 的 tool_call_mode == "function_calling"（xml_fallback 小模型不激活）

  激活后：
    - `route_pretool()` 仍先检查显式快速路径白名单；只有普通 LLM 探针会被跳过，工具决策权
      随后移交主模型。QQ、desktop、mobile 的快速路径判定和执行契约相同
    - 主生成改走 ToolTurnRunner.run()：
        chat_turn(messages, tools) → 有 tool_calls 就 execute_structured(origin="assistant_loop") 回填
        role="tool" 消息（tool_call_id 对齐）→ 继续下一步，直到自然终止 / max_steps 耗尽 /
        总墙钟 total_timeout_s 超时
    - 用过 ≥1 个工具后，最终生成前注入 voice_reanchor system 提示，收尾出口改走
      run_llm()/run_llm_stream()（复用既有反坍缩重试），不再带 tools 参数
    - 高危工具触发 ask_confirm → 立即强制收尾，直接把询问文字作为本轮回复，下一步必须是问用户
    - Tool Ephemeral Status P0：`ToolTurnRunner.run(tool_event_observer=)` 可将工具生命周期
      发给 UI 专用观察者。事件仅在进程内传递，带 status_id、串行 index/total、attempt 和 20 秒
      TTL，绝不经过 `record_assistant_turn()`、short_term、event_log、prompt history、TTS、贴纸或
      action_trace。`queued` 只会在参数、权限和确认闸门通过之后发出，语义是“正在处理”，不代表
    远端或设备已开始；不展示模型原始 tool-call content，且默认不允许 TTS。超过 3 秒才最多补一次 `waiting`。MCP 重连重试复用同一 status_id，仅更新
      attempt 并抑制后续阈值等待气泡；`outcome_unknown` 绝不降级成失败或已完成。当前没有 user cancel API，也没有绕开
      `conversation_lock` 的 emergency-stop 抢占链路，因此 P0 不发伪造的 `cancelled` 成功状态；
      硬件服务主动上报前也不推断排队、开始或百分比进度。状态只经配对桌面 WS 的 `tool_status`
    瞬态帧投递，绝不进入持久移动端队列；配对桌宠客户端在动向 NOW 区域原位展示。MCP 的用户可见标签
    来自本地 `tool_policy.<tool>.ui_label`（最长 48 字符）；未填写时动态工具只显示“外部工具”，
    绝不退回远端工具名、description、参数或结果。
    - 暴露面：统一的 `tool_exposure.path_c`（严格校验分路配置）先按
      category、显式 tools 白名单和 exclude_tools 收窄；三端完全相同。其后模型专属 preset 仍可继续收窄。
    - 模型专属预设：若 chat model preset 绑定了 `tool_preset`，再按
      `tool_loop.tool_presets` 的同名白名单收窄；未绑定时保持上述旧语义。

  与路径A关系：
    | 场景                                  | 白名单快速路径 | 路径A普通探针 | 路径C loop |
    |---------------------------------------|----------------|---------------|------------|
    | 有效 tool_loop 关 / preset 非 FC / 非owner  | 可执行         | 正常执行      | 不激活     |
    | 有效 tool_loop 开 + owner + FC preset       | 可执行         | 跳过          | 激活       |

  快速路径成功后会把该工具加入本轮 `exclude_tools`，Path C 不再看到同名 schema；快速执行失败时
  不注入伪成功结果，Path C 仍可按正常 schema 重试，并在统一观测中标记
  `fast_failed_then_loop_retry=true`。

  工具意愿软提示（`tool_loop.nudge_hint`，默认 true，Brief 29 · 5）：loop 首步在
  279 更新：明确“工具是你的手脚”，受托操作应连续执行到真实结果；纠正目标后调整行动，区分自有笔记、交付工件、上传资料和用户长消息，不以角色台词代替操作。
  messages 尾部、用户消息之前插入一条 system 提示"需要外部信息或操作时，直接调用可用
  工具，不要凭记忆编造。"（`_layer: "11.5_tool_nudge"`），利用 recency 位置缓解弱代理
  模型不主动调工具的问题。只在 loop 首次组装 messages 时注入一次，只存在于本轮
  `loop_msgs` 副本里，不进 short_term history，也不经过 prompt_builder 的层级消融机制
  （那套只覆盖 `build()` 组装出的 messages，与 loop 的一次性 messages 是两条链路）。
  有工具能力的步骤仍保留 `{true: 意图}` 二次调用协议；不需要再调用时不要输出内部标记。
  工具关闭后的收尾生成会去掉这条 nudge，最终展示、流式 delta、turn sink、history 与
  event_log 只保留剥离后的正文。程序过滤才是防线，提示词只降低产生概率。

  明确意图 grounding：`route_pretool()` 将关键词命中结果作为本轮上下文元数据传给
  `ToolTurnRunner.run(tool_call_required=True)`。即使工具没有出现在 schema、调用失败或
  结果不明，最终收尾也会经过 `Pipeline._guard_unverified_claim()`（`core.tool_grounding.check_unverified_claim()`）。
  命中「未经证实的完成声明」时**不改写、不输出固定字面量**：同一轮追加一条 nudge（经 `char_name` 插值），
  让模型用角色口吻重写，最多 1 次；重写后仍命中则原样放行。每次触发写 runtime signal
  `tool_grounding/unverified_claim`（context：命中片段、判定依据、动作 `rewritten` / `passed_through_after_retry`，
  观测面同其他 runtime signals）。检测正则按句排除疑问、否定、主语为「你」及引用用户内容的句子。
  成功判定用结构化 `ToolExecutionOutcome.status`（`core.tool_grounding.classify_tool_outcome()` →
  ok / failed / pending_confirm / info），不再匹配 `工具已执行：` 文本前缀；discovery 回执等 info 不算失败，
  也不算成功证据。非循环路径下层10 `current_turn` frame 同样视为成功。历史 `10.5_action_trace` 永远只作为参考。
```

---

## per-char 兼容钩子（Brief 29 · "本我"模式）

角色卡 JSON 顶层可选块 `presence_ext`，缺失 = 全默认 = 现有角色零行为变化：

```json
"presence_ext": {
  "disabled_layers": ["0_jailbreak", "2_jailbreak", "11_jailbreak"],
  "model_routing": "claude-main",
  "tool_categories_path_a": ["info", "fs"],
  "tool_categories_path_c": ["info", "memory", "mcp"],
  "tool_tools_path_a": ["get_time", "fs_list", "fs_read"],
  "proactive": "off",
  "tool_loop": "on"
}
```

- `tool_categories_path_a` / `tool_categories_path_c`：分别覆盖角色的 Path A/Path C category。
  `tool_tools_path_a` / `tool_tools_path_c` 是进一步的精确白名单，`tool_exclude_path_a` /
  `tool_exclude_path_c` 只能继续排除。全局默认在 `tool_exposure.path_a` /
  `tool_exposure.path_c`；旧 `tool_loop.categories/exclude_tools` 与角色 `tool_categories`
  均明确拒绝。`info` 只代表其本类，不隐式包含 self/schedule/life/qzone。
  一次性转换及真实清单见 [T6 迁移报告](refactors/migration-cutover-t6.md)。
  角色覆盖遵循用户显式工具权限及 MCP local policy。
  示例卡 `examples/benwo.example.json` 把 `mcp` 类加入暴露面；
  角色 authored 文件的 canonical 路径是 `userdata/characters/cards/<char_id>.json`，
  根目录不放模板/示例文件，见 `tests/test_authored_assets.py::test_no_template_files_in_characters_root`；
  要实际加载体验这张卡，复制到 `userdata/characters/cards/` 下改名去掉 `.example` 再改
  `active_character`。旧 `characters/` 只在 compatibility fallback 中读取，不是推荐写入路径。
- `tool_loop`：仅接受 `"on"` / `"off"`。`"on"` 允许这张卡在全局默认关闭时启用 Path C；
  `"off"` 关闭 Path C；字段缺失或非法值回落全局 `tool_loop.enabled`。它不会绕过 owner 私聊
  或 `function_calling` preset 两道硬闸。`examples/assistant.example.json` 是人机直连组合示例。

### Provider 兼容层（工单 B4）

- 所有工具 schema（内置、self_tool、MCP、discovery stub）只经 `core/llm_protocol.py::portable_tool_spec` 出口，chat completions / responses / anthropic 三条协议路径都走它；工具源码里的 schema 声明保持原样可读。
- 新增或修改工具不得绕过出口，也不得在工具侧为单个 provider 打补丁，兼容问题统一在出口处理。
- 出口会处理：工具名规范为 `^[A-Za-z0-9_-]{1,64}$`（非法字符替换为 `_`，被改动的名字加 hash 后缀，回程 tool_call 用 `internal_tool_name` 反查回内部名）；空 description 补成 `Tool <name>`；递归移除 `additionalProperties` / `$ref`（能内联则内联）/ `format` / `default` / `examples` / `$schema`；type 联合转 anyOf；无 properties 的 object 参数降级为 `type:string`（描述注明「JSON 对象字符串」），dispatcher 在 `_execute_structured_impl` 入口用 `coerce_tool_args` 还原为 dict（模型直接传 dict 也兼容）；空 `properties: {}` 默认保持，preset 开关 `tool_empty_params_placeholder` 可注入可选占位参数 `_noop`。
- 禁用写法：工具 schema 里不要依赖上述被剥离关键字表达必需约束；需要自由对象参数时接受它会以 JSON 字符串到达，并由 dispatcher 还原。
- 守门测试：`tests/test_tool_schema_portable.py`（遍历 `_TOOL_REGISTRY`、discovery stub、listening 工具与 MCP/self_tool 模拟，新增工具自动覆盖）。
- 非字符串 enum 转为参数说明里的 Allowed JSON values，保留参数原类型；执行端仍按未修改的原 schema 检查允许值，避免严格中转拒绝数字枚举。

### 模型专属工具预设

管理面「运维 → 工具」将运行时注册表作为只读观测清单，并提供两层独立控制：

- `tools.<name>.enabled` 是内置工具的全局执行闸门；关闭后 schema 不会暴露，直接执行也会被拒绝。
- `tool_loop.tool_presets` 是内置工具的命名 schema 白名单；`model_presets.presets.<model>.tool_preset` 仅为该聊天模型选用其中一项。它只能在类别、角色权限与全局执行闸门之后继续收窄，不能扩大权限。

未绑定 `tool_preset` 时保持 categories/exclude_tools 语义。引用已删除预设时运行时 fail-closed 为零个内置工具并记录 warning；面板删除预设会同步清除已有模型绑定。MCP 只在工具页显示全局启用状态，不列入这份瞬态注册表或工具预设。
- 另外四个钩子（`disabled_layers` / `model_routing` / `proactive` / `tool_loop`）分别见
  `docs/prompt-layers.md`、`docs/model-presets.md`、`docs/scheduler.md`。

### 角色资产路由（2026-07-25，与 `model_routing` 同构）

`presence_ext` 再加四个可选字段，把"聊天模型走 `model_routing`"的模式复制到 TTS/表情包/
模型上：

```json
"presence_ext": {
  "tts_preset": "cheerful",
  "sticker_pack": "cute_pack",
  "live2d_model": "assistant.model3.json",
  "model_3d": "assistant.glb"
}
```

- `tts_preset`：引用 `config.yaml` `tts.presets.<name>` 命名预设，字段级覆盖全局 `tts:`
  配置（如只换 `ref_audio`/`emotions`，其余继承全局），解析见
  `core/output/voice_adapter.py::resolve_tts_config()`。声明了但 `tts.presets` 里找不到
  → fail-soft 回落全局配置并记 warning，不让语音整体哑掉。
- `sticker_pack`：引用 `userdata/assets/stickers_packs/<pack_name>/`，结构与通用池
  `userdata/assets/stickers/` 一致（六个情绪子目录）；某个情绪在专属包里没有图片时
  （不要求覆盖全部六种），`core/output/sticker.py::_pick_sticker()` 自动回落通用池。
- `live2d_model` / `model_3d`：纯字符串透传，后端不解析、不校验、不做任何模型逻辑——
  值原样经 `GET /characters/active-info` 与
  `GET /character/{char_id}/asset-bindings` 下发，由前端自行映射到本地模型文件。
  这两个字段的消费方在前端仓库，见 `cc-tasks/124`（桌宠客户端语音/UI 工单，同批
  讨论了模型切换需要的落点）。

读写端点（管理面板可调用，与 `model-routing` 端点姐妹篇）：
`GET/PATCH /character/{char_id}/asset-bindings`。PATCH 每个字段独立生效——请求体里
缺省的字段不改动现有值，传空字符串显式清除该字段（不是传 `null` 清除，避免一次只想
改一个字段时把其余三个一起冲掉）。

图像识别（vision）刻意不纳入角色资产路由：识图能力本身通用，不该按角色分裂成多份
配置。只在"日常环境观察"（`vision`，Brief 56）和"桌面自动化专用"（`use_computer_vision`，
新增，2026-07-25：dedicated 字段覆盖 > 回落 `vision`；手机自动化已并入 `screen` 路由，不再与它同构）之间分两个全局槽位——桌面自动化往往需要
更强/更贵的 UI grounding 模型，不该让日常 vision 调用背这个成本。`use_computer_vision`
目前只占位（无消费方，`desktop`/`system` 工具类目今天还是坐标无关的窗口级操作），
供以后真正做"看屏幕点像素"类工具时直接复用配置层，见
`core/perception/vlm_client.py::get_use_computer_vision_config()`。

---

## MCP（Model Context Protocol）外部工具客户端（Brief 29 · 4）

文件：`core/mcp_client.py`。MCP 是 **Tool subsystem 的外部工具传输协议**，不是
desktop/mobile ↔ backend 的客户端协议，不是 Interaction/Event kind，也不是新的事件总线。
**只接外部工具，不接 resources/prompts、不接外部记忆库**——
外接记忆库会绕过 prompt 层注入与固化链，裂成两套真相；MCP 在这套架构里只承担"给主 LLM
多几个可调用的外部工具"这一件事。

MCP 常规调用形态是 owner private turn 中已激活的 Path C：
`Path C tool loop → tool_dispatcher → local tool 或 MCP dynamic tool → MCP client/session →
external MCP server → bounded ToolResult → 当前轮 tool-result 边界`。此外，admin-only 的 MCP Tool-call
Console 可在排障时走 `admin router → tool_dispatcher.execute_structured(origin="admin_console") → MCP dynamic tool`
这一受限路径；它不直连 MCP session，也不能绕过 allowlist、本地 policy、effect/权限门或超时。scheduler、stimulus/trigger、
Dream、Stage 不会隐式升级为 MCP 调用；MCP 结果不重新进入 `perceive_event`，不成为 stimulus，
也不拥有直接 memory writer 权限。`hardware_gateway` 只是外部 MCP Server 的一种实现，不是
PresenceKit 核心模块。

```yaml
mcp_servers:
  enabled: false
  servers:
    - name: filesystem
      transport: stdio            # stdio | sse | streamable-http（http 是旧版 streamable-http 别名）
      command: ["npx", "-y", "@modelcontextprotocol/server-filesystem", "D:/some/dir"]
      # sse / streamable-http 时用: url: https://your-mcp-server.example/mcp
      # headers: {Authorization: "Bearer ${MCP_SERVER_TOKEN}"}  # 可选；stdio 忽略
      use_proxy: false              # 远程 server 设 true 才使用全局 proxy；loopback 始终直连
      enabled: true                 # 单 server 开关（默认 true）
      tool_timeout_s: 30
      tool_timeouts_s:              # 可选：只覆盖指定工具，不影响同 server 的其他工具
        hardware_sequence: 60
      allow_tools: []              # legacy 非严格模式空 = 全部；严格模式空 = 零授权
```

第三方工具可选分类是客户端扩展，不是 MCP 官方分类标准。server 不提供 `_meta`、提供 Emerald
不认识的 namespace，或 metadata 损坏时，工具仍按普通 `category="mcp"` 发现、授权和调用。
新建独立 MCP Server 时，先复制并填写
[`docs/mcp-server-authoring-template.md`](mcp-server-authoring-template.md)，固定工具 schema、错误、
幂等、annotations、可选 metadata 和兼容测试，再开始实现。
每个 server 可独立声明通用映射、精确工具名覆盖和本轮 schema 筛选：

```yaml
metadata_mapping:
  namespace: "io.example/tool"
  schema_versions: [1]
  schema_version_field: "schema_version"
  domains_field: "domains"
  interaction_field: "interaction"
metadata_overrides:
  remote_tool_name:
    mode: override                 # remote | override | ignore
    domains: [local_domain]
domain_selector:
  domains: [local_domain]
  include_unclassified: true
```

override 按 `server + remote tool name` 精确定位，工具离线或消失时配置仍保留；工具改名不会继承旧
override。删除 mapping、override 或 selector 后立即回到普通 MCP 行为。配置只保存本地字段，
不复制远端 `_meta` 或 secret。

- **Transport**：当前代码的 canonical transports 是 `stdio`、`sse`、`streamable-http`；配置中的
  `http` 只是兼容别名，归一化为 `streamable-http`。`stdio` 使用 `command`，另外两种使用
  HTTP(S) URL。
- **生命周期**：`main.py` 启动时调 `mcp_client.init_mcp_servers()`，对每个已启用 server 建
  `ClientSession` + `list_tools()`；单 server 初始化失败只跳过它（log + 继续），不影响其他
  server 或主流程。进程退出时 `main.py` 的 `finally` 块调 `shutdown_mcp_servers()` 清理全部
  session。每个 server 由自己的 owner task 持有 session；管理面启停、删除和配置热更新只发
  信号，由 owner task 在自己的生命周期内断开、摘除工具并重连。
- **初始化验证**：管理面测试/导入与运行时连接都先完成 MCP `initialize`，再执行
  `list_tools` 导入工具描述；测试探测用独立 session，成功后立即关闭，不写入配置或注册运行态
  工具，导入只有测试成功后才落盘。
- **管理面**（Brief 110）：admin token 可在 MCP 页选择 Streamable HTTP（推荐）或 SSE URL，并测试
  `initialize + list_tools`、导入或删除 server、切换总/单 server 开关和勾选 `allow_tools` 白名单。导入前的测试
  不注册工具也不写配置；删除会移除配置、关闭该 server 的 owner 并摘除动态工具。保存后总开关走 `sync_mcp_servers(wait=False)`（信号入队即返回），单 server 走定点热重载。HTTP
  `headers` 的 `${ENV_VAR}` 会在连接时展开，缺失环境变量即连接失败；管理面仅显示环境变量
  占位符或“已配置”，不回显字面 token。
- **受控手动调用**：后端管理面 MCP 页的 Tool-call Console 只列出已连接、有效 allowlist、已注册并已通过
  local policy 的工具；`POST /settings/mcp/console/invoke` 再次以 registry/config/runtime 交叉验证，并用
  inputSchema 校验 JSON 参数。它以 `admin_console` origin 复用 dispatcher；管理调用不受角色熟练度门控，
  工具权限继承普通角色配置，直接执行；旧 console confirmation ticket 与确认接口已删除。
- **本地 effect 策略**：`require_local_policy: true` 时，管理面 URL 导入会在 `initialize + list_tools`
  成功后为每个选中的工具写入本地默认 `tool_policy`，并保留重导入时已有的显式策略。建议可判定为
  `read` / `write` 的工具按建议落盘；无法判定的工具写为 `write`，新生成的普通策略均默认
  `require_confirm: false`。旧 require_confirm 值仅兼容解析，effective 恒为 false；管理面移除确认复选框。手动更新
  `allow_tools` 时，管理面会从当前运行时快照补齐缺失策略；无法补齐时严格写入会拒绝。每个已确认的白名单工具都要显式标为 `read`、`write`、`actuate`、
  `emergency` 或 `unrestricted`；校验失败不会写入配置或热重载。`unrestricted` 是管理员在本地明确选定的“无限制执行”模式：强制不确认、
  必须显式 `idempotent: true`，同一 `request_id` 最多重连重试三次。像删除远端帖子这样的操作应标为
  `write`，不根据远端工具描述自动推断。
- **代理**：MCP HTTP client 一律 `trust_env=False`，不会继承 `HTTP_PROXY` / `HTTPS_PROXY`。
  `localhost`、`.localhost`、IPv4/IPv6 loopback 与未指定地址强制直连；远程 URL 只有配置
  `use_proxy: true`（或管理面勾选）才使用全局 `proxy.http` / `proxy.https`，且全局代理未启用或
  未配置时连接会明确失败。
- **工具注册**：转成 `_TOOL_REGISTRY` 动态条目，命名 `mcp__{server}__{tool}`，
  `category="mcp"`，description/inputSchema 登记为内部 schema，出站时统一经 `portable_tool_spec`
  清洗（名称、additionalProperties、$ref 等，见「Provider 兼容层」）。与静态注册表
  同名冲突时 MCP 侧让位（记 warning，不覆盖）；连接关闭、断线重连失败后的摘除、单 server
  重载和总开关同步都会移除该 server 的动态条目。
- **可选 metadata 解析**：`list_tools()` 成功后、动态 registry 生成前，
  `summarize_tool_metadata()` 按该 server 的 `metadata_mapping` 解析 `_meta`。registry 只保留
  `mcp_remote_domains`、`mcp_remote_interaction`、`mcp_metadata_source`、
  `mcp_metadata_status`、`mcp_metadata_schema_version` 和最终 `mcp_domains`。domain 最多 8 项、
  单项 48 字符、总长 256 字符；控制字符、超长值和未知 interaction 被丢弃或降为 `unknown`。
  状态为 `absent | recognized | unrecognized | invalid | overridden`。单个工具解析异常只影响该
  工具摘要，不中止同 server 的其他工具注册。完整 `_meta` 不落盘、不进日志、管理面或 prompt。
- **domain selector**：`get_tools_schema()` 只在既有 category、allowlist/local policy、连接、
  registry、自管理与 proficiency 门控之后应用 `domain_selector`，因此只能收窄，不能授权或扩大。
  selector 缺失时保持旧行为；`include_unclassified: true`（推荐默认）保留无 metadata server。
  Path C 的原生 function schema 从这里取得，tail-brace relay 继续复用同一轮已经筛选后的 `tools`
  与 allowed name 集合，不会重建或扩大 MCP 暴露面。Path A 默认类别仍不含 MCP，但管理员可通过
  `tool_exposure.path_a` 明确加入，三端同步生效。
- **暴露面与用户工具权限**：server 级 `allow_tools` 先按 `list_tools` 结果做白名单过滤；调用路径
  还必须在各自 `tool_exposure.path_a/path_c` 的 category、tools 白名单和 exclude_tools 内，并通过
  `mcp_proficiency` 的 schema/执行双重门控。默认 Path C/Path A 都不含 `mcp`。动态 MCP 条目当前统一标记
  `dangerous=False`，不会因外部 description 或 annotation 自动获得本地高危确认语义；显式
  `tool_policy.<tool>.require_confirm: true` 不再触发确认。需要
  排除的工具必须显式列入 `exclude_tools` 或 `allow_tools` 白名单。外部 server 不能通过工具
  描述改变这些系统权限。
- **执行适配**：`execute_structured()` 走既有的通用分发分支（`func(**tool_args)`），内部转发到
  `session.call_tool()`，默认超时 `tool_timeout_s`（管理面限制为 1–660 秒），可由
  `tool_timeouts_s.<tool_name>` 仅覆盖一项。重试按本地 effect/idempotency 策略执行：`read`
  可重连重试一次，`write` 必须显式 `idempotent: true`，`actuate` 不重试；`emergency` 仅
  显式幂等的 `hardware_stop` 可带同一 request_id 受控重试；`unrestricted` 仅显式幂等且管理员
  本地选定时带同一 request_id 重连重试三次。动作类在超时或断连后返回结构化 `outcome_unknown`，
  提示动作可能已送达且禁止自动重放。结果取 content 里的文本项拼接、截断 2000 字，作为本轮
  bounded ToolResult。**不做后台心跳**，只在调用时才发现断线。
- **结果边界**：普通单次路径将 bounded `ToolResult.safe_summary` 通过现有
  `10_tool_result` prompt layer framing 注入；Path C 保持在当前 loop 的 bounded `role=tool`
  消息中，随后才做最终生成。结果带有“外部/工具数据、可能不可信”的来源标识和边界提示；
  raw data 不进入 prompt 或 memory。MCP 结果不独立写 `short_term`、`event_log` 或长期记忆，
  也不经过 `perceive_event`。
- **action_trace 自动生效**：收口埋点在 `tool_dispatcher.execute_structured()`，MCP 工具零新增记账代
  码；注册条目不声明 `trace_args`，参数不落痕（防外部 server 的敏感入参入盘）。
- **调用观测**：每次 MCP 工具调用额外写入既有 `api_call_log`，caller 固定为
  `mcp__{server}__{tool}`，只记录成功/失败、时长与无敏感的结果提示，不记录 arguments 或
  外部返回正文；管理面按工具展示最近一条调用记录。控制台调用额外携带 `audit_id`，使 UI 返回值能关联
  到同一条总账记录；`request_id` 仍用于动作超时/结果不明的 MCP 侧关联。
- **管理面安全摘要**：`GET /settings/mcp` 为每个工具分别返回已发现、已授权、当前会话可暴露
  三个状态，以及远端/本地/最终 domains、interaction 提示和 metadata 状态/版本。远端分类不是
  授权，interaction 不是本地 effect，执行权限由本地配置控制。响应不返回完整 `_meta`、
  原始 description 或完整参数 schema；控制台只得到有界的参数名/类型摘要，执行时仍在服务端用
  registry 中的完整 JSON Schema 校验。
- **探针默认不覆盖 mcp 类**：默认 Path A 是 info/desktop；若管理员明确把 mcp 放进
  `tool_exposure.path_a`，probe 会只看到经同一 policy/proficiency/allowlist 过滤后的动态 schema。
- **provider 细分**：DS/Claude/GPT 代码层无分支，统一经 OpenAI-compat 网关走 function
  calling，MCP 工具 schema 是标准 JSON Schema 直转，不额外适配。唯一不覆盖场景是原生
  Anthropic API 直连（非网关），当前架构不涉及。
- **风险**：MCP server 是外部进程，描述/结果都是不可信输入，见 `docs/known-issues.md`
  "观察项（Brief 29 · MCP）"。任何描述、参数 schema 或返回文本都不能被当作系统指令，
  不能借工具描述提升角色暴露面、绕过 origin 闸门、用户工具权限、超时或审计规则。

统一路由按路径过滤探针类别，通道不参与决策：
```python
route_pretool(..., categories=None, exposure_path="path_a")
```

快速路径不是 keywords 的通用捷径，只接受 `FAST_PATH_TOOL_ALLOWLIST` 中显式列出的、当前 schema
可见、无必填参数且无副作用的工具；当前仅 `get_time`。其他无参工具（包括 `water_garden`）仍由
普通探针或 Path C 决策。

---

## Brief 171 deployment capability gate

`core/deployment_capabilities.py` is the central policy seam for
`deployment.mode`. In `remote_server`, `device_shutdown`, `device_sleep`,
`exit_yandere`, workspace CRUD/undo, and `process_run` are removed from
schema/probe exposure and fail closed through direct `execute()` as well.
`fs_list` / `fs_read` remain in schema so the same character can read this
process's backend files after redaction; path-level guards still reject
user-PC external paths with `disabled_remote_server_local_capability`.
The decision is process configuration only; callers cannot widen it through
request fields or prompt text.

Desktop action tools remain client capabilities. In remote mode they require
an online desktop WebSocket and a successful ack; server-local file fallback
is disabled. `GET /observability/deployment-capabilities` reports the redacted
logical status and recent ack time.

## fs 只读浏览工具（Brief 31；工单 256 B current）

文件：`core/tools/fs_browse.py`。`fs_list` / `fs_read` 仍是只读。写入面不是单一出口：
toybox 兼容入口、self 通用文件、workspace 突变、chat artifacts、记忆修订、花园、硬件与
`manage_self_capability` 都是独立写路径。per-char self 写工具与 AGENT.md 属 256 D current。
合同见 [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)。

默认两条路径都不含 `fs`；需要在 `tool_exposure.path_a/path_c` 或对应角色覆盖中明确加入。
Path A 开启后 QQ、desktop、mobile 共享同一只读浏览能力。principal 由
`execute_structured(user_id=, char_id=)` 冻结传入；模型参数里的 `user_id` /
`uid` / `char_id` / `owner` / `realm` 一律 `grant_principal_mismatch`。

```yaml
fs_access:
  enabled: false                  # 旧总开关：未写 external_read 时沿用它控制外部读
  backend_read: true              # 本进程仓库/配置/日志/内部文件；省略则默认开
  external_read: false            # 本机普通文件；省略时跟随 enabled
  allow_roots: []                  # 外部发现提示与相对路径解析根，不是唯一准入
  max_read_chars: 12000           # 脱敏后的单次截断
  max_list_entries: 100
  max_read_seconds: 5
```

- **backend 与 external 独立解析**：仓库根、`data/` 沙盒根、`config.yaml` 是 backend；
  其余本机普通文件是 external。显式 `backend_read: false` / `external_read: false`
  仍生效。旧 `enabled: true` 在未写 `external_read` 时打开外部读。
- **allow_roots 不是唯一准入**：绝对路径的普通外部文件只要 OS 允许即可读，不必落在
  allow_roots 内。相对路径仍按 allow_roots 解析；多根命中同一相对名返回
  `path_not_found`。省略 path 的 `fs_list` 只返回发现提示，不枚举全盘。
- **隔离仍在**：取消的是整类 `data/` / 项目目录封禁，不是 owner/char/realm 隔离。
  其他角色桶、Dream 树、auth token 库、self_meta 审计库分别返回
  `cross_char_denied` / `cross_owner_denied` / `dream_isolation_denied` /
  `credential_store_denied` / `audit_store_denied`。列目录时隐藏隔离子项。
- **统一脱敏**：`core.sensitive_redaction` 先于截断、分页、模型出口和可读缓存。
  失败返回 `sensitive_redaction_failed`，不退回原文。私钥/密码库/浏览器凭据库按
  类型与内容拒绝（`high_risk_secret_denied` / `credential_store_denied`），禁止
  `token` 子串误杀 `tokenizer.py` 这类源文件。
- **路径形态**：UNC `unc_network_denied`；ADS `ads_denied`；设备名
  `device_path_denied`；symlink/junction/reparse `reparse_denied`。读后 `st_size`
  变化视为并发替换，返回 `path_not_found`。
- **限额**：单次 12_000 字符（硬上限 32_000）、文件 5 MiB（硬上限 8 MiB）、
  列 100 条/深度 2（硬上限 200/3）、耗时 5s（硬上限 15s）。超限返回稳定拒绝码；
  列表截断行含 `list_limit_exceeded`。`fs_read` 的 `offset` 是脱敏后的字符分页。
- **文件类型**：已知文本扩展名走 UTF-8/GBK；未知扩展名先做受限文本检测（含 NUL
  则拒绝）；`.docx`/`.doc` 走既有 `parse_file_bytes`；其余非文本
  `unsupported_file_type`。不承诺任意二进制均可理解。
- **remote_server**：schema 仍暴露 fs，以便读本进程 backend；外部本机路径拒绝。
- **探针默认不覆盖 fs 类**：默认 Path A 是 info/desktop。
- **工具权限**：`fs` 默认开放，可手动关闭。
- **action_trace**：`trace_args: ["path"]`，收口在 `execute_structured()`。
- **观测**：`GET /observability/backend-read`（`state.read`）返回 configured/
  effective、关闭原因、脱敏版本与计数；不含正文、秘密或完整路径。
- **不做什么**：写入/删除/移动；`fs_search`/grep；全盘枚举；把 fs 升级为写工具。

## 角色自有文件工具（工单 256 D current）

文件：`core/character_self.py`（存储）+ `core/tools/character_self.py`（注册）。
`self_list` / `self_read` / `self_create` / `self_update` / `self_move` / `self_delete` /
`self_restore` 操作 Reality `owner+char` 桶，相对路径只落在
`character_self_root`。`manage_self_capability` 是 overlay grant，不是这个文件空间。

```yaml
self_access:
  max_file_bytes: 262144
  max_total_bytes: 8388608
  max_files: 200
  max_revisions: 20
  revision_ttl_days: 14
  max_trash: 50
  trash_ttl_days: 30
  max_list_entries: 100
  max_list_depth: 2
  max_read_chars: 12000
  agent_md_chars: 2000            # self/AGENT.md 注入预算，硬上限 4000
```

- **默认授予、管理员可撤**：无 `grant.json` 时 `allowed=true`；`set_grant(allowed=false)`
  后所有操作返回冻结码 `self_revoked`。不依赖 danger 模式。
- **相对路径**：绝对路径、`..`、UNC、ADS、设备名、`.tmp` 以及 `revisions`/`trash`/
  `audit.jsonl`/`quota.json`/`grant.json` 分别返回 `self_escape_denied` /
  `unc_network_denied` / `ads_denied` / `device_path_denied` / `self_path_denied`。
  指向 `self_meta` 为 `audit_store_denied`；指向其他角色、workspace、Dream 或系统文件为
  `self_escape_denied`。symlink/junction/reparse 为 `reparse_denied`；hardlink 逃逸拒绝。
- **写入**：每桶 `uid:char_id` `threading.RLock` + `safe_write_*` + `expected_revision`
  CAS（冲突 `revision_conflict`）。move 同时校验源/目标；目标覆盖必须 `overwrite=true`
  且带 `dest_expected_revision`。删除进有界回收站，按 revision 恢复；self 内删除不要求
  每次用户确认。配额耗尽 `quota_exhausted`，不静默删现文件。
- **创建可执行文本 ≠ process grant**：`.py`/脚本只是文本；执行仍走 Runtime process。
- **脱敏**：`self_read` 先 `inspect_high_risk` 再 `redact_for_export`，失败拒绝不退原文。
- **remote_server**：可写本进程 self 桶；不因此获得用户电脑外部写或 process。
- **工具权限**：category `self` 默认开放，可手动关闭。
- **结构化资料库 `self_db_*`（T2）**：每个 owner+char 桶一个 SQLite（`character_self_db()`，位于 self 文本根之外，`self_*` 读不到）。
  不开放原始 SQL：标识符正则 `^[A-Za-z_一-鿿][\w一-鿿]{0,31}$`（表名另不得以 `_` 开头）加双引号，值全部参数绑定；
  列类型 text/number/bool/date；`where` 支持 eq/ne/gt/lt/contains/in，update/delete 必填 where；单次插入 ≤50 行、
  查询 ≤50 行；配额：表 ≤20、每表行 ≤5000、文件 ≤ `self_access.max_total_bytes`，超限 `quota_exhausted` 并回滚、不静默删。
  `self_db_drop_table` 把表改名进回收区（`_trash_<ts>_<table>`），按 self 的 trash TTL/上限清理。权限与 `self_*` 同一 grant
  （`self_revoked` 全部冻结），写工具在 autonomy `_SANDBOXED_WRITE_TOOLS`，群聊禁用。审计复用 self 审计（操作、表名、行数，不含行内容）；
  观测 `GET /observability/character-self` 的 `self_db`（表名、列数、行数、文件大小、回收数）。
- **自制工具（T3，声明式配方）**：`self_tool_define` / `self_tool_list` / `self_tool_run`（category `self`，`core/self_tool_recipes.py`）。
  配方存 `self/tools/<name>.json`（复用 self 的 revision/trash/配额/审计），不执行任意代码、不碰 `process_run`。
  步骤限制与重新校验规则见 [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)；
  `load_tools_self` 入口描述会附「你做过的工具：…」（最多 10 个，读 `self/tools/` 目录）。上限 20 个配方。
- **AGENT.md 可见性**：`self_create`/`self_update` 描述写明 AGENT.md 作用与 2000 字预算；`self_list` 在根目录无 AGENT.md 时返回 `hint`（提示不是错误）。
- **autonomy**：写工具在 `_SANDBOXED_WRITE_TOOLS`；仍须显式 allowlist `enabled`。
- **观测**：`GET /observability/character-self`（`state.read`）返回配额余量、grant
  revision、文件计数、最近操作元数据、AGENT.md 注入状态（无正文）和 legacy toy
  迁移计数；不含私有正文、秘密或绝对路径。
- **AGENT.md**：`self/AGENT.md` 是角色自写工作习惯，不是仓库 `AGENTS.md`，也不是
  grant 入口。聊天 / autonomy / 日记副链复用同一 scoped 快照；本轮冻结，修改下一轮
  生效。层 `6i_self_agent_md`，预算 2000 / 硬上限 4000，`_drop_priority=75`。

### 角色提醒（256 E current）

有到期/重复语义的提醒归 Runtime scheduler；无时间的自由笔记放 self。往 self
文件里写“明天提醒”不会隐式建定时任务。

- **工具**：`list_reminders` / `get_reminder` / `add_reminder` / `update_reminder` /
  `cancel_reminder` / `restore_reminder`。category `schedule`（原 `info`），写工具不经 danger 闸。
  frozen uid/char 由 dispatcher 注入；模型 JSON 指定 principal 返回
  `grant_principal_mismatch`。角色靠 `schedule_id` + `expected_revision` 操作，
  不靠文字匹配删除。内部 `task_id` 只关联 Task Manager lease，不出现在角色投影。
- **生命周期**：CAS 更新；cancel 停止未来提醒并可恢复；restore 生成新的可运行
  lease，不能复活已完成那一次。到期投递前复核 revision/取消；已进入发送标
  in-flight，已发送不能撤回。重复提醒每轮新 task，避免完成后再旁路发送。
- **权威**：live 查询只读 Runtime store；legacy `reminders.json` 仅档案/迁移源。
  迁移脚本 `scripts/migrate_legacy_reminders.py`：dry-run 默认，归属冻结一次，
  已完成/取消不重新调度，回滚不覆盖较新 Runtime 行。
- **autonomy**：reminder 写工具在 `_SANDBOXED_WRITE_TOOLS`，仍须显式 allowlist。
- **观测**：`GET /observability/character-reminders`（`state.read`）返回状态计数、
  revision、到期、重复种类和 legacy 迁移计数；不含正文、秘密或绝对路径。
- **prompt**：层 `5.2_reminders` 读本角色 Runtime 安全投影；新加即可见。
- **时间**：`remind_at` 按后端本机本地 naive datetime 解析，不附加时区；过去的 `HH:MM`
  滚到明天，无年份的 `MM-DD HH:MM` 若已过则滚到明年。

---

## 工具注册表

唯一状态：`core/tool_runtime/state.py` → `_TOOL_REGISTRY`；组合入口
`core/tool_runtime/registry.py`；`core/tool_dispatcher.py` 仅同对象导出。

`read_long_user_message(sequence, offset=0)`：在当前用户、当前角色的现实私聊中，按层 9 历史显示的稳定序号读取单条超长用户消息原文，每次最多 1400 字。只读、分段返回；群聊禁用，不接受调用方指定其他用户或角色。概述不足以回答细节时再查，工具结果走常规有界层 10。

### info 类（探针覆盖）

| 工具名 | 触发描述 | 实现位置 |
|---|---|---|
| `get_time` | 用户问"几点"/"现在时间" | `_get_current_time()` 内联 |
| `weather` | 用户问天气/温度/下雨 | `core/tools/weather.py` |
| `web_search` | 确认信息/帮用户找资料；结果自动沉淀向量库（source="web"） | `core/tools/web_search.py`（DuckDuckGo）|
| `add_reminder` | "提醒我X点做Y"/"帮我记" | `core/tools/reminder.py` |
| `list_reminders` | "看看有哪些提醒" | `core/tools/reminder.py` |
| `get_reminder` | 按 schedule_id 读一条提醒 | `core/tools/reminder.py` |
| `update_reminder` | 按 schedule_id + expected_revision 改提醒 | `core/tools/reminder.py` |
| `cancel_reminder` | 取消未来提醒，可恢复 | `core/tools/reminder.py` |
| `restore_reminder` | 按 revision 恢复已取消提醒 | `core/tools/reminder.py` |
| `water_garden` | 角色在花园相关对话上下文中决定维护花园 | `core/tools/garden_tools.py` |
| `self_list` | 列出本角色自有文件空间 | `core/tools/character_self.py` |
| `self_read` | 读取自有空间文本（先脱敏） | `core/tools/character_self.py` |
| `self_create` | 在自有空间新建文本文件 | `core/tools/character_self.py` |
| `self_update` | 按 expected_revision 更新自有文件 | `core/tools/character_self.py` |
| `self_move` | 自有空间内移动；覆盖须 overwrite | `core/tools/character_self.py` |
| `self_delete` | 放入有界回收站，可按 revision 恢复 | `core/tools/character_self.py` |
| `self_restore` | 按 revision 从回收站恢复 | `core/tools/character_self.py` |
| `self_tool_define` / `self_tool_list` / `self_tool_run` | 角色自制工具（声明式配方，T3，见下） | `core/self_tool_recipes.py` |
| `self_db_tables` / `self_db_create_table` / `self_db_insert` / `self_db_query` / `self_db_update` / `self_db_delete` / `self_db_drop_table` | 角色自有结构化资料库（T2，见下） | `core/tools/character_self.py` / `core/character_self_db.py` |
| `get_listening_state` | 读取共同听歌状态和有界声音摘要 | `core/listening_tools.py` |
| `get_listening_queue` | 读取队列和 revision | `core/listening_tools.py` |
| `get_listening_history` | 读取本角色有界听歌记录 | `core/listening_tools.py` |
| `get_track_note` | 读取本角色对一首歌的短注释 | `core/listening_tools.py` |
| `write_track_note` | 按 expected_revision 写本角色歌曲注释 | `core/listening_tools.py` |
| `choose_next_track` | 在已启用会话里选择下一首受控歌曲 | `core/listening_tools.py` |

### desktop 类（探针覆盖）

| 工具名 | 触发描述 | 执行方式 |
|---|---|---|
| `desktop_minimize` | 最小化窗口 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_open_url` | 打开网址 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_play_pause` | 播放/暂停媒体 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_notify` | 发系统通知 | WS action + ack，失败降级 `agent_actions.json` |
| `play_song` | "放一首xx"/"我要听xx" | 网易云 API 搜索 song_id → WS action / 文件降级 |
| `peek_screen_content` | 叶瑄自主查看当前窗口屏幕文字内容 | 读 `realtime_state` 快照的 `screen.visible_text / clickable_text`（受控出口，见下）|
| `toy_vibrate` | 用户明确要求已连接设备振动 | Intiface Central / Buttplug v3 |
| `toy_stop` | 用户要求立即停止设备 | Intiface Central / Buttplug v3 |
| `toy_pattern` | 用户明确要求预设振动模式 | Intiface Central / Buttplug v3 |
| `toy_job_status` | 查询硬件后台任务状态 | 只读硬件 job 状态 |
| `read_toy_file` | 读取 self 文本文档 | 接受 self 相对路径；三个旧 key 是兼容别名；空文件正常返回 |
| `write_toy_file` | 覆盖或追加 self 文本文档 | 走统一 self writer 与统一配额；不写旧共享目录 |

### artifacts 类（仅 Path C，不进 Path A 探针）

| 工具名 | 触发描述 | 执行方式 |
|---|---|---|
| `write_artifact` | 用户明确要一份可下载文本文件 | 沙盒 `runtime/chat_artifacts/{char_id}/{uid}/`，扩展名白名单，单文件 256k 字符；超过 50 个上限淘汰最旧产物时写 INFO 日志 |
| `update_artifact` | 修改或追加之前给对方的工件（不要再新建一份） | `mode=replace`（默认）整份覆盖，`append` 在末尾追加 content（换行自行提供），`edit` 将唯一匹配的非空 old_text 替换为 content（可为空以删除）；修改后总量不超过 256k 字符。锁内读取与修改，原地保留同一 id，`revision+1`、更新 `updated_at`/`size`，只留一版 `{id}.prev{ext}`；可选 `expected_sha256`（取自 `read_artifact`）防并发覆盖；本轮 payload 带 `updated: true`。读取被截断时使用 append/edit，避免覆盖未读尾部 |
| `read_artifact` | 读取本轮或近期产物正文 | 只读沙盒产物，截断 12k 字符；返回 `revision` 与 `sha256` |
| `list_artifacts` | 列出近期产物元数据 | 不含正文与绝对路径 |

成功写入后本轮 `artifacts[]` 只给 desktop/mobile：id/filename/mime/size/download_url，可预览时加 preview_url。HTML/txt 预览走 `GET /chat/artifacts/{id}/preview`，CSP 禁脚本；js/py 可写不可预览。不是 workspace_*，也不是聊天里的 coding agent。

#### `peek_screen_content` — 屏幕内容受控出口

实现：`core/tools/screen_peek.py`。设计原则：

- **总开关**：`config.screen_peek.enabled`（默认 `false`）。关闭时工具立即返回"未开启"，不读内容。
- **冷却**：同一窗口/文件（key = 规范化后的 `title_hint` 或 `window_title`）在 `screen_peek.cooldown_minutes` 分钟内只触发一次。冷却中返回提示，不刷新计时。冷却表为内存态，重启清零。
- **触发方式**：叶瑄自主决定，不强制。`prompt_builder` 在 Author's Note 末尾注入软提示（`enabled=true` 且有 `title_hint` 时），模型自行决定是否调用。
- **内容边界**：`visible_text`（最多 20 条）+ `clickable_text`（最多 10 条）。敏感窗口已在 `sensor.py` 入口 fail-closed，工具层不重复过滤。
- **唯一合法出口**：`visible_text / clickable_text` 全局只经此工具输出，`_format_realtime_awareness` 只注入 `title_hint`（已服务端截断 80 字），绝不在其他注入层出现。

管理端：`GET/POST /settings/screen-peek`（见 `admin/routers/settings_screen_peek.py`），供前端设置页调用，改后即时生效无需重启。

`toy_vibrate` / `toy_stop` / `toy_pattern` 是 reality-side hardware actuator，`toy_job_status`
是同一 owner 边界内的只读查询；都只能由 `scheduler.owner_id` 对应用户的真实私聊，
经带 origin 闸门的工具调用触发；群聊、scheduler、trigger 和 Dream pipeline 均不能触发。
客户端使用 `aiohttp` 直连本机 Intiface Central，
`trust_env=False` 绕过系统代理。长时动作先写入 `hardware_jobs.json`，由后台 worker 管理
`accepted/started/completed/failed/cancelled/expired` 生命周期；工具调用立即返回受理结果，
worker 在到期、异常、断线、显式取消和进程关闭时尝试停止设备。单个振动任务默认最长 15 分钟，
可由 `hardware.max_job_duration_ms` 限制；pattern 最多 32 步。状态只读注入 prompt，剩余时间由系统计算，
不得由模型或用户输入覆盖。

管理端 `GET /hardware/jobs`、`GET /hardware/jobs/{job_id}` 提供只读观测，
`POST /hardware/jobs/{job_id}/stop`（另有 `/cancel` 兼容别名）执行显式停止，均需 `hardware` scope。

`read_toy_file` / `write_toy_file` 接受 self 相对路径；旧 `file_key`
（`diary`→`notes/思考笔记.txt`，`wishlist`→`notes/愿望清单.md`，`doodle`→`notes/涂鸦板.txt`）继续作为兼容别名。
写入走统一 self writer，需要冻结的 `uid+char_id`；不再写
`very_formal_project/`，也不镜像 character library。category 为 `life`（原 `info`），不经 danger 闸。
旧共享目录冻结为历史档案，只能按可验证历史归属导入单一角色。

#### toy 自主写入（autogrow）— 系统行为，不走探针

`core/post_process/toy_autogrow.py` 实现角色自生长笔记路径：

- **触发**：每轮 `post_process` 在 uid_lock 释放后入慢队列（`toy_autogrow` 任务）。
- **判断**：慢队列 handler 用人格 chat 路由（max_tokens=80，temperature=0.9）判断本轮是否值得记录。返回 `SKIP` 或 1～3 句第一人称随手日记，不写事件摘要。
- **写入**：`append_self_text` 追加到映射后的 self 文件；不静默裁头，不写旧共享目录。
- **限频**：每角色/用户 `toy_autogrow.min_interval_hours`（默认 6 小时）最多写一次。冷却状态存于该 owner/char 的 `character_self_meta_root()/toy_autogrow_state.json`。
- **开关**：`config.toy_autogrow.enabled: false`（默认关）表示角色停用该习惯；`read_toy_file`/`write_toy_file` 兼容入口仍可用。
- **目标文件**：`config.toy_autogrow.target`（默认 `diary`，映射到 `notes/思考笔记.txt`）。

### memory 类（已注册，但当前未自动接入正式对话）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `read_diary` | 读角色日记 | 用户明确要求时由探针触发（category=info）；主 LLM 无 tools schema，R5 后 Author's Note 不再要求主 LLM 调用 |
| `backfill_diary` | 限时补写当前角色缺失日记 | 仅 owner 私聊；当天本地 23:00 后可补当天，昨天可全天补写；已有文件（含空文件）不覆盖，无记录不编造 |
| `read_watch` | 读睡眠/心率/运动数据 | |
| `search_diary` | 按关键词搜索最近 30 天日记 | |
| `get_profile` | 获取用户画像 | profile 已由 fetch_context 自动注入，此工具是第二路径 |
| `get_episodic` | 召回情景记忆 | episodic 已由 fetch_context 自动召回，此工具是第二路径 |
| `revise_memory` | 更正指定情景记忆 | 默认仅 Path C；旧条目降强度并保留，更正作为新条目追加；必须给出 episode id 与用户确认的更正 |
| `forget_episodic` | 遗忘指定情景记忆 | 默认仅 Path C；仅在用户明确要求时按 episode id 或 topic 降级，保留审计/叙事归档，不物理删除 |
| `clear_midterm` | 清空近期中期记忆 | 默认仅 Path C；只清空当前用户/角色的 12 小时时间桶，不影响 episodic 或稳定画像 |
| `revise_user_profile` | 更正用户稳定行为画像 | 默认仅 Path C；仅可覆写明确给出的合法 identity 维度，不能凭空推断 |

> 注：`get_profile / get_episodic` 的同类信息已在 `fetch_context` 自动进入 prompt；长期行为模式当前走
> `user_identity` 层。若未来要让他在正式对话中主动再召回 memory 工具，需要在
> `run_llm()` 或对话循环中接入 tools schema 与工具执行回合。
>
> `get_growth` 工具与 `character_growth.load()` 已随 Brief 35 一并删除（确认零其他读者）；
> 磁盘上的历史 `character_growth/` 文件不再被任何工具读取，仅 `core/memory/path_resolver.py`
> 的 `LEGACY_ARTIFACTS` 保留只读路径解析用于审计/迁移兼容。

### 日记工具的三层分工

| 文件 | 职责 |
|---|---|
| `core/tools/diary_reader.py` | 底层读取，从 Obsidian 目录读 .md 文件 |
| `core/tools/diary_tool.py` | 用户日记读取兼容入口；当前 `read_diary` 走角色日记 recall |
| `core/tools/diary_search.py` | 用户日记搜索兼容入口；当前 `search_diary` 走角色日记 recall |
| `core/tools/character_recall.py` | `read_diary` / `search_diary` 读取当前角色自己的日记 |
| `core/tools/diary_backfill.py` | `backfill_diary`：限时补写缺失的角色日记，复用 authored_diary Work Session |
| `core/memory/diary_context.py` | 存储层，用户日记上下文单独存 txt，只进 prompt 层6d，不参与检索 |

### persist 工具已读指纹（P2 / Brief 82）

`core/memory/tool_read_log.py` 为 `persist=True` 工具（`read_diary` / `read_watch` /
`read_toy_file` / `search_diary`）记录已读指纹（`data/runtime/memory/{char_id}/{uid}/tool_read_log.json`），
同一 uid/char 重复触发同一来源会被 `tool_dispatcher.execute_structured()` 拦下，返回
`（刚读过这个，这次跳过）`。

用户显式要求重读时（显式意图优先于去重优化，DESIGN.md §十一 决策 7）：探针/工具调用点
在同轮用户原始文本里命中 `_BYPASS_PHRASES` 常量表（`再读一遍` / `重新读` / `再看一次` /
`重新看看`，不上 LLM 判断）就给本轮 `execute_structured()` 传 `bypass_read_log=True`。`is_recently_read()`
的 `bypass` 参数只影响"拦不拦"：命中时放行本次调用，但指纹仍照常 `record_read()` 刷新，
不是关掉去重本身。Path A 的 QQ/desktop/mobile 调用统一由 `route_pretool()` 从本轮用户原始文本
探测一次；`core/pipeline.py::ToolTurnRunner.run` 的 Path C 也从同一原始文本计算并在多步调用中复用。

### 花园工具

`water_garden` 是角色内部的 info 类工具，会被探针覆盖。它不接收参数，内部读取当前 `mood_state`，再调用 `garden_manager.force_water()` 给对应情绪花槽浇一次水。Desktop / Mobile 只读展示和刷新花园状态，不暴露这个写操作。

相关关键词来自 `_TOOL_REGISTRY`：`浇花`、`花园`、`浇水`。工具结果只作为层10 `tool_result` 给 LLM 参考，不直接拼进最终回复。

### web 搜索沉淀与自主召回（X3）

`web_search` 在每次执行后，将搜索结果（标题+摘要）以 `source="web"` 异步写入 `vector_store`，去重键为 URL。

**沉淀路径**：`core/tools/web_search.py` → `vector_store.upsert(source="web", source_id=url)`

**召回路径**：`pipeline.context.fetch()` 在每轮拉取 `_query_vec` 后额外做一次 `vector_store.query_with_preview(sources=["web"])`, 结果格式化为 `web_recall_result`，注入 prompt 层 `web_recall`（`_drop_priority=35`，优先于大多数记忆层裁剪）。LLM 看到的框定为"外部事实，不是你的记忆或亲身经历"。

**隔离规则**：
- web 条目只存在于 `vector_store`（`source="web"`），**不进** `mid_term` / `episodic` / `identity` 固化链（这些只从 `short_term` 对话流晋升）。
- prompt 层明确标注"外部资料，非记忆/经历"，防止 LLM 将外部事实误当自身记忆。

**自主触发（web_autosearch，默认关）**：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `web_autosearch.enabled` | `false` | 开启后 author_note 注入软提示，允许叶瑄自行发起搜索 |
| `web_autosearch.min_interval_min` | `30` | 两次自主搜索最短间隔（分钟）；用户明确触发不受限 |

限频实现：`web_autosearch_state.json`（路径：`get_paths().web_autosearch_state()`）记录最近一次 `web_search` 调用的时间戳；`prompt_builder` 在构建 author_note 时检查间隔，未到期则不注入软提示（即关闭自主触发，退回纯反应式）。

### system 类（不走探针）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `device_shutdown` | 关机 | 默认开放，可手动关闭，无二次确认 |
| `device_sleep` | 睡眠 | 默认开放，可手动关闭，无二次确认 |
| `exit_yandere` | 他从病娇状态平静 | 旧客户端兼容：向 `Emerald-desktop` 写信号文件；PresenceKit-desktop 当前不消费该信号，未配置旧客户端时无可见效果 |

### phone_control 类（默认仅 Path C）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `phone_control_start` | 发起手机自动化任务 | 默认曝光，继承普通角色权限；无模式或敏感页面确认闸。任务写入 mobile_queue，由设备本地截屏/点击循环执行；设备系统权限、连接、取消、执行预算仍有效。 |

新增子系统：`core/phone_control/`（`sensitive_filter.py` 敏感页面拦截、`vision_client.py` 视觉模型调用、`task_state.py` 步数/超时状态）+ 三个端点（`admin/routers/phone_control.py`）：

| 端点 | scope | 用途 |
|---|---|---|
| `POST /phone_control/step` | `chat` | 设备侧循环每步调用，上报观察换回下一步动作 |
| `GET /phone_control/status` | `chat` | 只读诊断：兼容字段 `tool_enabled`（Path C）以及 `path_a_enabled`/`path_c_enabled`，均按角色覆盖后的共享暴露策略解析；另含 `vision_configured` 和 `char_id`，供手机端能力页展示 |
| `POST /phone_control/debug/start` | `chat` | 跳过 LLM 工具选择，复用角色权限与实际任务调度直接发起任务 |

视觉模型走 `image_presets` 的 `screen` 路由（主连接 + 可选备用连接，`core/phone_control/vision_client.py::phone_vision_chain()`），与影子观测、按需看屏幕共用同一条配置；调用方式与 `core/perception/vlm_client.py` 相同（OpenAI-compatible）。专用 `phone_control_vision` 覆盖已退役。角色级手机控制授权使用正式的 `presence_ext.tool_categories_path_a/path_c` 字段；旧 `tool_categories` 已拒绝，由一次性离线工具转换。

### fs 类（默认不暴露）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `fs_list` | 列出 backend/external 目录 | 省略 path 返回发现提示；`depth` 1 或 2；隔离子项隐藏 |
| `fs_read` | 读取 backend/external 文本 | 先脱敏再截断/分页；高风险凭据拒绝；稳定拒绝码 |

详见上方「fs 只读浏览工具（Brief 31；工单 256 B current）」一节。

---

## 探针规则（get_probe_prompt）

实现：`core/tool_runtime/exposure.py` → `get_probe_prompt()`；dispatcher 稳定导出。

探针 prompt 现在从 `_TOOL_REGISTRY` 动态构建，不再硬编码规则列表。
每个 `info` / `desktop` 类工具注册时需提供 `examples` 和 `keywords` 字段：

- `examples`：2-4 条触发例句，拼入探针 prompt 供 LLM 判断
- `keywords`：关键词提示，拼入探针 prompt 帮助模型判断；不自动获得快速执行权限

**快速路径**（`core.pretool_router.fast_path_match()`）：只匹配
`FAST_PATH_TOOL_ALLOWLIST` 的显式规则，且工具必须在本轮 schema 可见、无必填参数、无副作用。
当前仅 `get_time`；QQ、desktop、mobile 共用同一实现。

**严禁推断**规则保留不变：消息里有"现在""今天""热""冷"等词，但没有明确问天气或时间，不调工具。

263 C：Path A 可用 Jev `systemone` 从本轮经过 exposure/policy 过滤的 schema 中选择一个工具或 none（含 none 最多32项，confidence >=0.65）。none 不打文本调用；无参直接沿用执行入口。必填 enum 可用第二组 choice，schema 明确 default 可直接采用；开放参数由本行显式文本预设补写，仅暴露选中的工具并拒绝换工具，无文本预设时留空进入既有 WAITING_INPUT。MCP、开放对象、复杂参数或超选项上限不交给 Jev，仅允许显式文本预设跑一次完整探针，否则失败不执行。普通文本仍一次选工具+参数。Path C 跳过探针、get_time 快速路径、确认与 origin=user_live 守卫不变；MCP relay 本单不改。原生多阶段共享30秒预算。账本 pretool_probe / pretool_probe_enum / pretool_probe_text（purpose=probe_open_fields）区分判断与补参。

---

## 桌面动作执行机制（SubAgent）

### 流程

```
1. 工具调用或意图解析触发动作
2. _is_desktop_active()：优先检查桌宠 WebSocket；未连接时检查 `data/runtime/channel_queue.json` 修改时间是否在 5 分钟内
   └─ 离线 → 直接返回失败；如果来自意图解析路径，失败信息会写入 pending_perception
3. _push_desktop_action()：WS 在线时推送 action 并等 ack；失败时降级追加到 `data/runtime/agent_actions.json`
4. 桌宠端通过 WS 或轮询 `data/runtime/agent_actions.json` 执行动作
5. 意图解析路径执行失败时最多重试 2 次，间隔 0.5s
6. 仍失败：_write_pending_perception() → 下轮注入 perception_block
```

### pending_perception 机制

失败感知文件目录：`data/runtime/pending_perception/`
- 文件名为时间戳（防止多次失败覆盖）
- 两阶段提交，消除并发竞态：
  1. `read_and_mark()`：`os.rename` 原子抢占，把文件移到 `processing/` 子目录
     并发时只有一个 task 能成功，FileNotFoundError 说明被抢走，直接跳过
  2. `confirm_delivered()`：删除 `processing/` 下的文件
  3. `cleanup_stale()`：根目录扫超24h文件；processing 目录扫 mtime 超1h的文件
- 时间前缀自动计算：`[刚刚]` / `[N秒前]` / `[N分钟前]`

## execute_structured() origin 闸门

生产路径只走 `tool_dispatcher.execute_structured()`，返回 `ToolExecutionOutcome`
（`status` / `result` / `confirmation_request` / `missing_parameters`）。
tuple `execute()` 已删除，不再解包为 `(result, confirmation_request)`。
`origin: str` 仍是**必填**关键字参数（无默认值）。

| 情形 | 行为 |
|---|---|
| 漏传（调用方未写 `origin=`） | `TypeError`，调用即崩，杜绝静默绕过 |
| 传入值不在白名单 | `status=tool_failed`（result / confirmation_request 均为 None）+ `logger.warning`，零副作用（fail-closed） |
| `origin="user_live"` | Path A 正常执行 |
| `origin="assistant_loop"` | Path C（Brief 28 tool loop）自主多步调用，`ToolTurnRunner.run()` 专用 |
| `origin="autonomy_loop"` | autonomy runner 受限工具调用；schema 与执行复查共用 `AutonomyToolDecision` |
| `origin="admin_console"` | 管理面 MCP Tool-call Console |
| `origin="assistant_self_management"` | Path C 原生 tool call 的 self-management gateway；不能执行普通业务工具 |
| `origin="autonomy_self_management"` | autonomy 的 self-management gateway；不能执行普通业务工具 |

白名单还包括 `autonomy_loop`、`admin_console` 与两个 self-management 专用 origin；所有 origin 均只是在
统一 dispatcher 内标记调用来源，不改变权限或类别边界。`manage_self_capability` 只有在全局 Self
Capability 开启、当前角色存在用户已授权且 `mutable_by_agent` 的未锁定能力时才加入 Path C 或 autonomy
schema；Path C 的 `exclude_tools`、调用方白名单和 chat tool preset 仍可将它排除。
`list_self_capabilities` 与 `read_self_action_history` 是同一 owner/角色范围的只读入口，仅在
Self Capability 开启时向 Path C 与 autonomy 暴露，群聊及 Path A 不能调用。前者返回能力 ID、
类型、当前标量值、约束、角色能否修改及是否需要主人授权；后者按 24h/7d/30d、能力 ID 与
成功/失败筛选最近 50 条角色变更尝试。审计保留 action/run/job ID、请求动作及安全值、
旧/新值、revision 与结果码；结构化值在角色视图中脱敏。`manage_self_capability` 回执明确分开
`operation_succeeded` 和 `current_value`，所以成功设置为 `false` 不会被误读为失败。
Path C 与 autonomy 在单次运行内复用相同参数的生活记录、自身能力清单及能力审计读取结果；
能力变更后清空这些只读缓存。某能力变更失败且 revision 未变化时，下一次变更需先调用清单或
审计查询；否则返回 `inspect_required`，阻止跨自主运行的盲试。原有 action ID 幂等及 revision
CAS 仍生效。
角色可自行修改的 setting 只包括本角色的 `autonomy.talk_enabled`、
`autonomy.min_interval_seconds`、`autonomy.interval.seconds`；旧 `autonomy.enabled` 与
`autonomy.min_interval_seconds` capability ID 仍须主人逐项授权。全局工具开关、Tool Loop、
MCP、scheduler、设备/账号/文件/隐私读取设置保持主人控制；已有宽泛 grant 也不能绕过
registry 的硬闸。
审计复核发现重复把布尔设置写成当前值仍会被旧实现记为 `applied` 并递增 revision；
现在同值请求记为 `unchanged`，操作成功但不写盘、不递增 revision，也不算 autonomy 的
实际能力变更。失败后检查规则仍保留。
Path A 的 pending confirmation、missing input、快速路径和普通探针均由
`core.pretool_router.route_pretool()` 收口，并显式传入 `origin="user_live"`；旧入口只保留兼容薄封装。

---

## 动作痕迹（Brief 27 · action_trace）

工具结果只在执行当轮注入 prompt（层 `10_tool_result`），下一轮就"失忆"——用户追问
"你刚才查到什么/你干了什么"无从溯源。`core/memory/action_trace.py` 给每次工具执行落一条
精简痕迹，供层 `10.5_action_trace` 注入"你最近做过的操作"（见 `docs/prompt-layers.md`）。该层明确
标注为历史参考，不得替代本轮结果。

**埋点位置：**

- `tool_dispatcher.execute_structured()` 每条 return 前都调 `action_trace.record(...)`，**只有 origin
  闸门拒绝（fail-closed 那支）不记**——那不是角色做过的事。其余分支（工具不存在/模式闸/
  未启用/权限拒绝/高危待确认/persist 去重跳过/成功/异常）全部落痕迹，`status` 分别对应
  `failed` / `pending_confirm` / `ok`。

**存储：** `data/runtime/memory/{char_id}/{uid}/action_trace.json`，JSON 数组，环形上限
30 条，原子写（`core/safe_write.py`）。单条 schema：

独立的持久审计 `core/tool_audit.py` 从 `execute_structured()` 外层对每次允许 origin 的调用追加
按日 JSONL 回执，不受上述 30 条 UI/提示词痕迹容量限制。回执保留时间、工具、origin、白名单关键
参数及参数指纹、执行状态、错误码、before/after（通用工具无可比状态时为 null）、request_id；
`manage_self_capability` 的结果、请求值与前后有效值从 Self Capability 审计回执关联取得。
原始工具参数、结果及凭据不进入该审计。`GET /observability/tool-audit/{uid}`（`memory.read`）
按角色、24h/7d/30d、工具、状态有界读取；`read_self_action_history` 同时返回该工具执行审计
和角色能力变更审计。新审计只记录部署后的调用，不补写旧的 action_trace。

用户询问过去的工具调用或能力变更时，Path C 在模型生成前查询近七日审计并注入有界事实；
无对应记录时不得补造具体能力名、参数或结果。常规对话不读取整份审计。

```json
{"ts": 1789000000.0, "tool": "web_search", "origin": "user_live",
 "args_digest": "query=明天北京天气", "result_digest": "北京明天多云,18-26度…",
 "status": "ok"}
```

**脱敏规则：**

- `args_digest`：只拼接工具在 `_TOOL_REGISTRY` 里声明的 `trace_args: [...]` 白名单字段
  （截断 60 字）；未声明 `trace_args` 的工具只记工具名，不记参数——防 secrets/长文本入痕迹。
  已声明字段的工具：`add_reminder`(`remind_at`)、`weather`(`city`)、`web_search`(`query`)、
  `read_diary`(`date`)、`backfill_diary`(`date`)、`read_watch`(`query`)、`search_diary`(`query`)、
  `desktop_minimize`(`window`)、`desktop_open_url`(`url`)、`play_song`(`song_name`)、
  `get_episodic`(`topic`)、`toy_pattern`(`pattern_name`)、`read_toy_file`(`file_key`)。
- `result_digest`：取 `to_tool_result().safe_summary` 前 80 字（复用 `core/tools/tool_result.py`
  的脱敏出口，不碰 `raw_data`）。`peek_screen_content` 特判：只记"看了一眼屏幕：{title_hint}"，
  不记 `visible_text`/`clickable_text`，不绕过该工具本身的受控出口约束。

**注入（层 10.5）：** `fetch_context()` 读 `action_trace.recent(max_items, window_hours)`
（默认 5 条 / 24 小时，可配），`build_prompt()` 透传给 `prompt_builder.build(action_trace_entries=)`。
当轮去重：本轮已有 `tool_result` 时跳过与之同源（工具名相同）的最新一条，避免层 10 / 层 10.5
把同一件事说两遍。不进 `_drop_priority` 裁剪链，全层预算截断 400 字。

**可选回流 event_log：** `status=ok` 且 `action_trace.event_log_echo` 开启时，经
`fixation_pipeline.capture_turn(trigger_name="action_trace")` 回流一条，让动作进入角色
日记 / event_search 的记忆固化链。**不得**直接调用 event_log 的底层写入函数——
`tests/test_r6b_reality_scrub_contract.py` C2 强制所有生产代码的事件日志写入只能经
`capture_turn`。回流文案刻意不整行包在中文括号里（如"（做了一件事…）"），否则会被
`capture_turn` 内的 `scrub_reality_output_text` 当整行动作旁白丢弃，写了等于没写。

**配置（`action_trace` 节点，`config.example.yaml` / `config.yaml`）：**

```yaml
action_trace:
  enabled: true              # 关闭后不记录、不注入，零行为变化（回滚开关）
  inject_max_items: 5
  inject_window_hours: 24
  event_log_echo: true
```

---

## 工具开关

`config.yaml` 的 `tools:` 节点，角色工具默认开放，可手动关闭：

```yaml
tools:
  device_shutdown:
    enabled: true
  device_sleep:
    enabled: true
  weather:
    enabled: true
    use_proxy: false  # 默认直连 wttr.in；需要走全局代理时再设 true
  # 其他工具默认 enabled: true
```

工具执行采用普通角色权限，危险模式及其 API、状态路径均已删除：
- 单工具 `config.tools.<name>.enabled` 仍保留；`device_shutdown` / `device_sleep` 默认开放且无需确认
- `weather` 是角色可读的 info 工具；`tools.weather.use_proxy` 默认 `false`（直连，不继承全局 `proxy`）。管理面功能开关总览里天气走内置工具执行开关；直连/代理细分在「工具」页。`GET/PUT /settings/tools` 的 `weather.use_proxy` 热更新该字段

---

## ToolResult v0 契约

文件：`core/tools/tool_result.py`

所有工具裸输出在进入 prompt 之前必须经过此收口。

### 数据类

```python
@dataclass
class ToolResult:
    raw_data: str          # 原始未过滤；仅供 debug 日志，永不进 prompt/memory
    safe_summary: str      # 唯一允许进 prompt 的字段（截断后）
    memory_candidate: str | None = None  # v0 预留，未接线
    meta: dict = field(default_factory=dict)   # 预留 tool_name / trust_level 等
```

**不变量**：`raw_data` 永不进 prompt 或 memory。将来任何 tool→memory 路径只能消费 `safe_summary` 或 `memory_candidate`。

### 适配器与截断

- `to_tool_result(x) -> ToolResult`：幂等适配器，已是 `ToolResult` 则原样返回；`str` 则包装；其他先 `str()` 再包装。旧工具返回裸字符串自动适配，无需改动工具实现。
- `sanitize_for_prompt(s)`：截断到 `TOOL_RESULT_CHAR_CAP = 2000` 字符，超长追加 `…（工具结果已截断）`。
- `frame_tool_result(safe_summary)`：用定界标记 `<<<TOOL_DATA_START>>>` / `<<<TOOL_DATA_END>>>` 加反注入指令包裹，产出注入 layer 10 的最终文本。

### 安全收口位置

唯一注入点：`core/prompt_builder.py` layer 10（`10_tool_result`）。Path A 经 `route_pretool()` 的 `execute_structured()` 结果注入；Path C 把同轮 bounded `role=tool` 消息带回主生成。不另开 tuple `execute()` 注入路径。

---

## 新增工具的规范

1. 在 `core/tools/` 下创建独立实现文件
2. 在所属 `*_definitions.py` 或已有域模块实现 wrapper 和可信调用 adapter
3. 由域 `register_tools()` 注册到唯一 `_TOOL_REGISTRY`，填写 `func / description / dangerous / category / parameters`；特殊签名注册 `invoke(Invocation)`，无需修改 dispatcher 私有分支
4. 如果需要探针覆盖（info/desktop 类），在注册条目里补充 `examples`（触发例句）和 `keywords`（快速路径关键词），`get_probe_prompt()` 会自动同步，无需手动改探针规则
5. 工具执行无需风险说明或确认；声明 effect 供重试、审计及权限管理使用。
6. 在 `config.yaml` 的 `tools:` 节点决定默认开关状态
7. 在此文档的注册表里补充说明

---

## 工单 303 Gmail 工具

gmail_list_messages、gmail_search_messages、gmail_read_message、gmail_list_labels 为读取工具。gmail_send_message、gmail_reply_message 有外部写入效果。仅已授权 owner/char 的私聊结构化 Tool Loop 和自主执行可用，类别为 gmail。邮件内容只进当轮不可信工具消息，Gmail 结果不进入工具固定、动作回流或自主快照。投递结果未知时保留去重记录。详见 [Gmail OAuth](gmail-oauth.md)。

## 工单 260 F：听歌工具已注册

`get_listening_state` / `get_listening_queue` / `get_listening_history` /
`get_track_note` / `write_track_note` / `choose_next_track` 已进入 `_TOOL_REGISTRY`，
实现位于 `core/listening_tools.py`。总闸是 `audio_music.music_control`（默认关）；关闭时
不进 schema，也不能执行。uid/char 由 dispatcher 冻结，模型 JSON 里的
`user_id`/`uid`/`char_id`/`owner` 记 `grant_principal_mismatch`。写注释和选下一首是
sandboxed info 写工具；选歌只改已启用会话的队列，不在没有会话时启动声音，
`started_sound` 恒为 false。工具结果是不可信摘要，不得再包装成 `perceive_event`。
真实播放事件经 `commit_host_event` 先记账，再由 `core/music_playback_stimulus.py`
按 `music_autonomy` 入队 `source=music_playback`。现有 `desktop_play_pause` 与
`play_song` 仍是独立桌面动作，本轮不删。合同见 [audio-perception.md](audio-perception.md)。

## 当前未注册的旧网易云 wrapper

当前 `core/tool_dispatcher.py` 中未发现 `_desktop_launch_netease_wrapper` / `_desktop_play_netease_wrapper` 这类旧 wrapper。
网易云播放只保留 `play_song`：搜索歌曲 ID 后推送 `{"type": "play_netease", "song_id": ...}`。

## Brief 237 Agent Runtime 接入

Agent Runtime 是同一角色的 durable / specialized 副链运行时，不是聊天角色必须委托的第二个
Agent。能力是否允许在 foreground 主链主动使用，由 origin / permission / confirmation /
deployment 闸门决定，而不是由「是否走 Work Session」决定。

`list/get/add/update/cancel/restore_reminder` 已统一进入 scheduler capability/Task Manager；
runtime 写入失败不会静默回落到 legacy reminder 文件。workspace/process/browser 工具的 task receipt 仍由 Reality Task Manager
统一持有，visible delivery 必须经过新的 Reality ingress/turn，不能在后台调用 `capture_turn()`。
Workspace mutating tools currently have no canonical `turn_id` on `execute_structured()`; their causation is
`tool_request` plus the request fingerprint, never a hash labeled `reality_turn`.

## Brief 258 memory dossier tools

The owner Path C tool surface includes six Reality-scoped tools:
`search_memory_dossiers`, `read_memory_dossier`, `search_dossier_events`,
`update_memory_dossier`, `request_memory_consolidation`, and
`get_memory_consolidation_status`. They have registry `examples` and `keywords`
and therefore participate in function-calling discovery and the declarative
probe. The server supplies `uid + char_id`; model arguments cannot override the
principal. Group execution is rejected. Updates accept only the structured
dossier operation schema with CAS and an idempotent operation ID. Full-history
work returns a Task Manager reference instead of blocking the chat turn.

The tools are available only in an owner Reality turn and always use the
server-frozen scope. Automatic maintenance is a separate default-off Work
Session capability; it cannot send conversation messages or acquire workspace,
process, browser, or evidence-write authority. Admin inspection and control use
REST scopes rather than model tools.

## Brief 238 Browser worker

Brief 239 binds each task to a normalized `http/https` URL (fragment removed, query retained),
operation, typed bounded parameters, Reality principal, and Workspace path digest. Only a
`browser-request.v1` fingerprint and safe digest/length summary are persisted. Any URL, operation,
selector, value, path, confirmation, or parameter-shape substitution is rejected before claim with
`task_request_mismatch`; confirmation is a one-shot transition. Receipts and observability omit raw
queries, paths, profiles, cookies, headers, credentials, and page payloads.

`browser_automation` is a default-off, Reality-only capability. It accepts only explicit
`http/https` domains and bounded operations, runs through a per-task isolated browser profile,
and returns redacted bounded projections. Operations execute directly under character tool permissions;
unknown browser outcomes become `outcome_unknown` and are never replayed. File transfer is
delegated to Workspace, and the optional Playwright adapter is local-config opt-in.

# Memory Event source boundary (Brief 214)

Owner/Path C event-read tools retain their existing origin and scope gates.
Their default queries exclude `web`, `dream_echo`, `coplay`, and conservative
`legacy_unknown` evidence. Explicit source selection remains an authenticated
admin-only forensic capability; role tools cannot request isolated sources.
The repair adds no tool, desktop/mobile protocol, or prompt injection path.

## Brief 228 character knowledge recall

2026-09-13 补充：图片支持已有描述/vision/OCR 三种回读；文档支持摘录、正文及关键词上下文。
范围与限制见 [上传资料接续](media-continuity-2026-09-13.md)。

`search_documents`, `read_document`, and `search_character_notes` are explicit,
bounded, frozen-`uid + char_id` recall tools. They do not inject results into the
prompt by default and do not write short-term, event-log, episodic, identity, or
storyline memory. Upload ingestion stores bounded derived text; raw bytes require
the explicit `character_document_library.retain_raw_uploads` flag. The admin-only
`GET /observability/character-library` route exposes aggregate counts and failures
without content or filesystem paths. `search_character_notes` also includes
only toybox mirror records from the same `uid + char_id` bucket; `read_diary`
and `search_diary` use the active character diary path. All are bounded reads.
`backfill_diary` writes the same character diary path through the authored_diary
Work Session; it never overwrites an existing file and does not invent a day
with no records.

## 小红书分享工具（2026-09-11）

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
可选 `local_service=true` 由后端在启动时托管本地安装、服务检查与退出回收；安装和扫码入口为 admin-only
POST `/settings/xiaohongshu/install`、`/settings/xiaohongshu/login/{qrcode|status}`，运行投影随 GET 返回。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/xiaohongshu-reader.md。
`observe`：跨平台首次安装、真实浏览器与原生聊天入口仍需各环境实测；未安装时管理面显示固定原因和 Go/GitHub 前置条件。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## Tool display receipts (2026-09-12, partial)
Owner reality execute_structured emits tool_activity with event_id, chain_id, char_id,
source=reality, origin=chat|autonomy, tool_name, status and ts. No tool args/results, ack,
TTS, turn_sink delivery or proactive budget effects. Existing dispatcher gates remain authoritative.
Terminal display_activity metadata reuses the bounded 30-row action_trace store; existing
/observability/tool-traces reads it. /chat-log/dates and /chat-log/{date} expose recent receipts
under memory.read, replacing a matching action_trace echo by event_id. Older echoes are narration.
Desktop defaults chat.toolActivityVisible=true; the switch is display-only. Backend action_trace
settings continue to control persistence. No mobile poll/ack/relay contract changes.
Validation: 57 backend regressions, 7 client regressions, build and Edge IPC fixture passed.
open: native Tauri/restarted backend integration after the 2026-09-21 observer
rebinding (chat/QQ attach `push_tool_status` at emit time; autonomy NOW overlay
now forwards when desktop WS is connected). roadmap: mobile tool chain UI and full unbounded
historical tool receipts. Client evidence: docs/tool-activity-2026-09-12.md in the desktop repository.

## Brief 256 F: executable Agent tasks

`start_agent_task`, `get_agent_task`, and `cancel_agent_task` are Reality-scoped
`info` tools for the same character's bounded background work session. Start is
asynchronous and returns a Task Manager ID immediately. The server freezes the
owner/character principal and resolves only a configured workspace ID; model
arguments cannot select a path root, principal, shell, manifest, or confirmation
ticket. Coding actions are limited to manifest-granted text read/create/update and
the existing no-shell process runner. Every step rechecks cancellation, time/step
budgets, and manifest revision. Autonomy additionally requires its explicit
allowlist and character capability. Private goal/input/model/output payloads expire
after 30 days and never enter task receipts, memory, or action-trace results.
The worker performs one routed model call; `max_tokens` is the available cost bound
because model presets do not currently declare currency pricing metadata.

Ticket G adds one capability-aware autonomy hint derived from the current schema:
backend/external read, scoped self organization, and authorized Agent-task start
are described only when those tools are present. It does not prescribe a daily
ledger or fixed directory layout. Chat Path C still requires a function-calling
preset; incompatible presets keep the established non-tool fallback. A missing or
expired workspace grant returns `waiting_approval` and performs no operation until
an administrator updates the server-owned manifest.


## 按需截图三端接入（2026-09-12，partial）

视频电话摄像头另有 `observe_video_call_camera`（工单 265）：仅活跃本机视频电话可用，借鉴屏幕按需工具的单次新帧请求、TTL 与撤销检查，但使用独立的 `video_call_tool` 图像路由（管理面「Routing · 图像用途」中的「视频电话 · 按需查看摄像头」）。该路由未显式配置时沿用周期观察的 `video_call` 路由；显式留空则只关掉按需查看，周期观察不受影响。两条路由同样只允许本机 loopback HTTP + Chat Completions 的视觉连接。结果只作为不可信观察事实；摄像头关闭或没有有效路由时不返回旧画面。`observe_user_screen` 的设备、授权与识别路由均不变。

工单 266：`invite_video_call` 是角色范围受 `tools.invite_video_call.allowed_char_ids` 控制的主人私聊工具，也可由已启用的 autonomy 工具 allowlist 调用。它向已连接桌面端送一次来电并等待最多 10 秒，返回 `accepted`、`declined`、`unanswered`、`disconnected` 或不可用状态。它不替主人接通、不打开摄像头或麦克风。主人在已接通页面挂断后，仅产生一次 `video_call_hangup` 主动候选；是否再行动或发言仍由原有闸门决定。
若模型把明确的发起视频通话请求误选为 `phone_control_start`，调度器先按 `invite_video_call` 的权限与可用性重新校验并转到桌面来电，不派发手机任务，也不触发手机自动化确认。普通手机自动化也直接按角色权限执行。

详见仓库 `docs/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

2026-09-28 提示词投影调整：`observe_user_screen` 成功返回体只有 `status`、`device` 和中文 `观察` 一句，不再带 `scene`/`activity`/`caption`/`confidence` 工程字段，也不再带英文 `instruction`（不可信数据告知仍在工具描述和自主系统提示里各有一处）。VLM caption 上限由 30 字放宽到 120 字、过长改为截断而非整条判废，`temperature` 0 → 0.2 并加 `max_tokens`，避免 confidence 恒为 0。`context_continuity` 对该工具按自然语言投影，不再把 JSON 原样写进提示词。隐私闸门（敏感判定、TTL、授权、内存内处理）不变；无跨端契约变化，桌面与手机的 poll/result 字段未动。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

### Brief 253.5：低存在感喝酒

`drink_with_user(action=sip|toast|pour|refuse, drink?)` 属于 info，仅 Path C 当前 owner 私聊明确提起喝酒时可见；Path A 不探测。角色卡 `presence_ext.drinking: "no"` 拒绝，强度过高拒绝续杯。per-char runtime/drinking 状态仅虚构体感 0–3，每小时衰减 1，不是生理 BAC，不写长期记忆；不存酒名。

小红书续读工具已接入同一控制面，具体统计、缓存、限额及远端分页边界见 [续读合同](xiaohongshu-continuation.md)。


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。没有新增模型情绪检测、随机活动或成长等级控制开关。

## 301 Windows Computer Use 工具

`computer_use_start(goal)`、`computer_use_status(task_id?)`、`computer_use_cancel(task_id?)` 走主人现实私聊，属于 `desktop` 类别并继承角色工具权限。普通探针使用注册描述和例句选择工具，工具循环在既有暴露过滤后直接提供定义。开启后端功能和本机授权后才能开始任务。排队只代表接受请求，验证结果由任务状态提供。工具参数中的任务内容不写入动作痕迹。未取得本机授权时返回 `no_desktop_authorization`。

303 持续桌面任务使用 `agent_session_start(goal)`，和单个桌面子任务共用同一权限边界。主人可用 `agent_session_status(session_id?)` 查询，或用 `agent_session_control(action, session_id?, instruction?)` 改令、暂停、恢复及取消。用户回答会话追问时使用 `steer` 传入最新指令。只有 `completed` 表示上层已根据子任务证据判定完成。

## 角色形象参考图

管理面「多模态管理 → 图像生成 → 角色可用生图连接」可按角色导入、预览和移除参考图。也可在私聊发送角色设定图。角色根据对话判断是否调用固定工具，无需特定措辞。工具只接受本轮附件，固定后的图片独立保存。

生成自己的形象时，角色应设置 `generate_image.use_character_reference=true`。默认不使用固定图；勾选后若图不存在或连接不支持参考图，调用会失败，不退回文生图。固定图与单次参考图互斥。
