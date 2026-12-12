<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 365–526 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## MCP（Model Context Protocol）外部工具客户端（Brief 29 · 4）

文件：`core/mcp_client.py`。策略层只消费 `core/mcp_contract.py` 的纯 selector 校验、审计上下文及连接/已注册工具名投影；不得读取 MCP client/session 内部实现。运行状态 reader 由 `main.py` 组合根绑定，未绑定或读取失败按离线处理；管理与传输适配仍可使用客户端公开管理接口。

MCP 是 **Tool subsystem 的外部工具传输协议**，不是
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

第三方工具可选分类是客户端扩展，不是 MCP 官方分类标准。server 不提供 `_meta`、提供 PresenceKit
不认识的 namespace，或 metadata 损坏时，工具仍按普通 `category="mcp"` 发现、授权和调用。
新建独立 MCP Server 时，先复制并填写
[`docs/modules/tools/mcp-server-authoring-template.md`](../../archive/tools/mcp-server-authoring-template.md)，固定工具 schema、错误、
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
  提示动作可能已送达且禁止自动重放。结果取 content 里的文本项拼接、超过 4000 字后明确标记截断，普通聊天、主动评估和跨轮摘要保留这段有界结果，作为本轮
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
- **风险**：MCP server 是外部进程，描述/结果都是不可信输入，见 `docs/archive/system/known-issues.md`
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

