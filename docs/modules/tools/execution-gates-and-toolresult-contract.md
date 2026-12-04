<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 942–1121 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## execute_structured() origin 闸门

生产路径只走 `tool_dispatcher.execute_structured()`，返回 `ToolExecutionOutcome`
（`status` / `result` / `confirmation_request` / `missing_parameters`）。
失败另带 `failure_code`、有界脱敏 `failure_reason`、最多三个 `suggestions`；未知名称的建议只来自当前允许的工具集合。
未知工具、禁用工具、参数错误及内部异常使用明确失败原因；内部异常只给类型与安全摘要，不返回异常原文或堆栈。
Path C 未提供的工具不会执行：可见但未加载时提示对应分类入口，等下一轮取得定义后再调用。
这些拒绝、Autonomy 误调用及等待超时也写入既有 tool_audit，可由只读观测接口和 `read_self_action_history` 查询。
Autonomy 对名称错误或未提供工具返回 tool 回执，在原 max_steps 内允许自纠；执行前发现权限被撤销仍立即终止。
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

