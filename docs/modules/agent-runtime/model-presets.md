# docs/modules/agent-runtime/model-presets.md — 多模型 Preset 系统

T6：全局工具分类与排除项只从 `tool_exposure.path_a/path_c` 解析；旧 tool_loop 分类字段拒绝。
角色采用分路字段，info 不隐式展开。动态模型 tool_preset 的收窄、MCP 与执行撤权保持原合同。
见 [配置迁移及验证](docs/archive/tools/migration-cutover-t6.md)。

第一轮可靠性修复：工具回合冻结首次解析的 category/char/显式 preset 主备上下文。
备用接管后在同一 turn 驻留；热重载只影响新回合，已租用连接池在最后一个回合结束后关闭。
工具回执不重跑，协议不兼容的历史仍按现有守卫拒绝。

OpenAI 兼容网关返回 HTTP 403 且结构化错误码为 `local:insufficient_quota` 时，
调用台账记录 `upstream_quota_exhausted`。当前调用可按已配置的主备路由换一次备用，
仍受总时间预算、流式已输出及协议兼容守卫约束。连续额度拒绝纳入既有熔断，
冷却后探测主连接仍按同一规则处理。普通 401/403 认证或权限拒绝维持现有策略。

275：`minecraft_reaction` 是同角色的快速动作判断路由，可分配小模型 JSON 或 Jev 原生 systemone 预设（263 A）；原生 choice 的 confidence 低于 0.65 回到本地规则；未分配沿用 sensor_judge → intent → chat。每次3秒总预算、零SDK重试，主模型仍负责角色表达；不是第二人格。模型路由页和 Minecraft 共玩页编辑同一生效 routing profile，后者显式显示角色覆盖及来源。修改模型配置撤销旧共玩授权，不让迟到判断继续动作。见 [Minecraft Activity](minecraft-activity.md)。

原 `food_extract` 饮食证据抽取路由已于 P1-E 退役，饮食与事实抽取统一走通用事实与摘要通道；历史设计见归档 [food-memory.md](../../archive/companion/food-memory.md)。

## 模型出站连接模式（2026-09-28）

文本 preset 与视觉客户端共用 `proxy.model_connection_mode`。默认 `follow_global`，与旧
`proxy.enabled` 行为一致。`auto` 在每次请求解析 `base_url` 主机：Fake-IP
（`198.18.0.0/15`）或 DNS 失败走已配置 `proxy.http`，其余直连，DNS 变化无需重启。
`direct` 始终忽略代理；`proxy` 始终使用 `proxy.http`。地址仍由本机 `config.yaml` 和管理面
维护，代码不写死运行地址。保存 `/proxy` 后热重载模型与视觉客户端。手机聊天继续复用后端
模型连接。

SMTP 出站不受此设置影响：邮件走独立 `mail.connection_mode`（`auto|direct|proxy`，
面板「邮件配置 → SMTP 连接方式」，逐次发送时读取）。梦境信封发信即走这条链，
因此「文字模型继续走代理、发信直连」只需把 `mail.connection_mode` 设为 `direct`，
无需改动模型连接模式。代理节点常封 SMTP 端口，发信失败日志会点明这一点。

loopback（127.0.0.1 / localhost / ::1）vision 连接另有强制直连，见下文 `image_presets` 条目。

## 中转站工具 schema 兼容（工单 B4）

### 可选流尾包兼容与协议恢复（2026-11-15）

Chat Completions preset 新增 `stream_compatibility: strict|openlux`（默认 `strict`）和
`protocol_recovery: "off"|fallback|nonstream_then_fallback`（默认 `"off"`，YAML 需加引号）。
管理面「模型路由 → 编辑 Preset」可热更新，GET 返回默认值及保存值；非 Chat Completions
协议拒绝非默认策略。关闭两项即恢复原有严格解析与协议错误不切换的行为。

`openlux` 用于已观察到的完整工具结束后 assistant 空 role 尾包、空 `stop` 尾包，以及同一
事件 ID、相同 choice 的重复终止事件。保留最初的 `finish_reason=tool_calls` 和完整工具参数；
同一事件 ID 的完整工具快照重发也可去重：逐项核对工具索引、ID、名称、参数原字符串及
签名元数据与已累积调用完全一致；允许省略空字段或重发完整快照，不拼接重复参数、
不执行第二次动作。不同事件、变更参数/签名或未知非空字段仍拒绝。
还兼容实际捕获的逐工具封包：同一事件内，每个包只有一个完整function调用、独立ID，
索引均为0且各自带tool_calls结束标记；按包顺序收集独立调用，并要求同事件的空stop
总结束包后才释放整组。必须完整JSON对象参数，不允许修改已有调用；缺总结束包、
结束后再来新调用、附带正文/推理/未知字段均拒绝，不执行前面已缓冲的动作。
新正文、已完成调用的参数变更、推理、拒绝、冲突结束原因、多 choice、重复工具 ID 和截断仍报错。
必须收齐并校验整个响应，才交给现有工具权限与参数检查执行。

恢复仅用于缓冲 `create` 调用的 `protocol_incompatible`：`fallback` 最多使用一次已配置备用；
`nonstream_then_fallback` 对强制流式 preset 先尝试一次同模型非流式，失败后最多使用一次备用。
共用既有总时间预算，不改变原 preset 的流式配置；连续协议失败纳入熔断。
工具结果出现后，`protocol_incompatible` 仍禁止自动恢复；已完成工具回执作为只读历史时，
当前推理请求的 503、连接失败、超时等 allowlist 错误可在既有预算内切换备用，不重放历史工具。
备用成功接管后，同一工具 turn 的后续步骤与无工具收尾保持该路由；下个独立 turn 重新解析配置。
配置热重载、显式 preset 和角色路由优先级不变；取消或结束清理临时状态，不写回配置。
实时文本 `execute_stream` 沿用既有“发送正文后不切换”规则，本设置不增加其中的重试。
主请求失败、`route_role=recovery` 非流式尝试与备用结果保留在既有 API 调用账本，
通过 `/observability/api-calls`（`state.read`）查询；最终失败沿用聊天 HTTP 错误与通道失败回执。

同配置合成请求实测捕获了“完整工具调用 → assistant 空 role → 空 stop → usage → DONE”，
非流式对照亦返回完整工具调用。历史两次失败没有原始 SSE，不能据此宣称重放历史报文。
本地 Chromium 已硬刷新并经实际 API 完成默认值、保存、重开、关闭及密钥保留验收；
真实 pipeline、parser 和 dispatcher 的沙盒回归核对文档内容及单次版本回执，并验证写入后错误不重放。
本次控制面仅涉及后端管理页，桌面和手机消费既有聊天结果，无跨端协议或设置变动。

292：`force_stream`缓冲工具轮兼容已完成后的空delta用量块与同值重复结束标记；它们不能携带正文、工具参数、推理、拒绝或未知非空字段。冲突结束原因、未完成流、无效参数仍拒绝，不执行部分工具。兼容逻辑统一在`llm_protocol`，不按provider或模型名分支，无新设置。

非字符串 `enum` 在统一协议出口移入参数说明，保留 integer/number/boolean 等原类型；本地按原 schema 严格校验允许值。避免严格 Gemini 中转把数字枚举解析为字符串时拒绝整次请求。三协议及嵌套结构共用此转换，无新增运营设置。

三条协议路径（chat_completions / responses / anthropic_messages）的工具定义统一经 `core/llm_protocol.py::portable_tool_spec` 清洗，规则见 `docs/tools.md`「Provider 兼容层」。严格中转站对空 `properties: {}` 报错时，可在 preset 上设 `tool_empty_params_placeholder: true`，给无参工具注入可选占位参数 `_noop`（执行前自动丢弃）；默认关闭。

## Chat Completions 工具续轮白名单（2026-09-15）

Chat Completions 出口重建消息与工具，不再把 SDK `model_dump()` 或内部键送进中转。
assistant/tool 历史只保留 `role` / `content` / `tool_calls` / `tool_call_id`（及可选工具名）；
`tool_calls` 只有 `id` + `type=function` + `function.{name,arguments}`，`arguments` 为 JSON 字符串；
`content is None` 的纯工具轮改成空字符串。工具 schema 重建为 OpenAI function 形状，参数仍把
`type` 数组转成等价 `anyOf`；若 object 上的 `anyOf`/`oneOf` 分支只声明 `required`，出口会剥掉
该组合（部分 Gemini 中转会因此 400），本地执行仍按原 registry/MCP schema 校验。
Responses / Anthropic 入口不变，不按模型名猜协议。
失败时 API 账本记 `error_category`（400 为 `upstream_request_rejected`），`output_hint` 只留异常类名，
不写请求体。无新配置或客户端字段。

## Chat Completions 工具类型联合（2026-09-13）

协议出口将工具参数 schema 的 `type: [A, B]` 递归转成等价 `anyOf`，兼容拒绝 type 数组的
中转；保留 required、各分支约束和 null，不改注册表/MCP 原对象及本地执行校验。
Responses 与 Anthropic 原生出口保持原格式。无新配置或路由判定，不按模型名猜协议。

## 工具探针超时（2026-09-13）

`probe` 请求超时由 10 秒调整为 15 秒，适用于前置探针和 tool loop 的 probe 用途补救调用；
chat/intent 等用途预算与 SDK 重试策略不变。此值是请求超时，不是含重试的总墙钟上限。
连接测试耗时不代表携带完整工具 schema 的探针耗时。Python 代码更新需重启后端生效。
主模型配置为 `function_calling`、有效 tool loop 开启且为 owner 私聊时，前置 LLM 探针
已自动跳过；`xml_fallback` 不满足该条件，不能仅删除 probe 路由来关闭探针（会回退 chat）。

## 图像连接管理 UI（2026-09-12）

图像连接探针输出预算为 1024 token，给推理模型留出生成正文的空间；
Chat Completions length、Responses incomplete、Anthropic max_tokens 返回
`output_truncated`，真正的空正文仍返回 `empty_response`。保留原超时、零 SDK
重试、合成图片、admin scope 与既有 API 账本；不改变正式识别或思考配置。

图像连接列表与用途分配使用文本 Presets/路由的列表编辑结构；通用视觉、OCR、手机覆盖
仍读写既有配置。连接保存与聊天 mode 切换分离。admin 图像测试使用合成图片和已保存连接，
不回显响应正文、不修改配置、不计入角色统计。详见 [admin-settings-visual-review.md](admin-settings-visual-review.md)。

## Preset HTTP client identification (2026-09-12)

Registry-built OpenAI SDK clients send `User-Agent: PresenceKit/1.0` for both
Chat Completions and Responses, including isolated admin probes, legacy presets,
streaming and tool calls. Native Anthropic, independent vision and model discovery
transports are outside this change. Authentication, protocol selection, proxy,
timeouts and retries retain their existing behavior. No new setting or storage is added.

82 targeted preset/CRUD/diagnostic/protocol tests passed, including real SDK requests
through MockTransport that verify the wire User-Agent, authorization and endpoint.
An isolated live Responses probe with the configured relay and unchanged credentials
stopped returning immediate 403 but timed out at 30 seconds. This supports a client-header
compatibility issue, not proof of a specific WAF rule or successful model generation.
Restart the running backend to load the code; config reload alone does not load Python edits.

Control-surface review: admin retains the existing preset test and diagnostics; desktop
continues selecting routing profiles, and mobile continues using backend chat. No client
setting, REST/WS/IPC field, scope, queue, ack or TTL changes are required. Real chat and
device delivery remain observe until the upstream responds successfully.

## IME 判定路由

`ime_judge` 独立用途可在模型路由页选择；回退 sensor_judge → intent → chat，使用 sensor_judge 的轻量请求策略。详见 ime-ingest.md。


角色心声通用提示与四家原生思考接口边界核对见 [thinking-voice.md](thinking-voice.md)。
这次增加 prompt 文风引导，没有修改 provider 参数、路由或将思考前缀作为通用 API 能力。

## 概述

### API 返回思考的独立存档（2026-09-09）

模型协议出口默认保存实际返回的思考，不依赖 `thinking.enabled`，也不额外请求思考。
存储为 sandbox 隔离的 `runtime/observability/llm_reasoning.sqlite3`；没有自动过期或截断，
没有思考的调用不生成记录。此处只保存 API 已返回的文本，不获取未公开的内部过程。
Chat Completions 的 `reasoning_content`/字符串 `reasoning`、Anthropic 明文 `thinking`、
Responses 返回的 reasoning summary/content，以及正文 `<think>`/`<thinking>` 标签内容
均可保存；加密内容、签名、请求 prompt、API key 与整个 raw response 不保存。

非流式请求在归一化前采集，流式按 delta 采集，正常结束或中断时落盘；中断记录 status 为
`interrupted`，成功处理为 `completed`（不表示模型未触及 token 上限）。思考标签在可见正文
中仍被清理，包括拆分标签和未闭合标签，不进入记忆、工具 continuation 或消息广播。
每次 API 尝试有独立 `call_id`，多步工具循环与重试各存一条；尚不关联聊天 `turn_id`。
SQLite 写入使用工作线程与 250ms 锁等待，失败只记录错误类型，不让聊天失败。

读取为 admin-only，端点由 `admin/routers/observability.py` 提供：

- `GET /observability/llm-reasoning?limit=50&before=<seq>&model=<model>`：分页元数据，
  返回 `enabled: true`、`retention: indefinite`、`entries` 与 `next_before`，不含思考正文。
- `GET /observability/llm-reasoning/{call_id}`：读取该次调用的 `parts[{source,text}]`。
  缺失返回 404，数据库不可读返回 503；列表读取不会创建数据库。

当前没有管理面板查看页或客户端展开 UI，标准 desktop/mobile token 不具备此 admin 权限。
未来按聊天回合展示需先补关联键与适当的受限读取契约，不应给客户端增加 admin token。

### Uploaded image routing and OCR

The admin Model Routing page owns named image connections at
`GET /image-presets`, `PUT/DELETE /image-presets/presets/{name}` and
`PUT /image-presets/routes` (admin scope). `image_presets.presets` holds
`kind: vision|ocr` connections; `image_presets.routes` maps `chat_upload`,
`life_diet`, `life_cart`, `life_bill`, `screen` and the camera purposes to those
names; `image_presets.fallbacks.screen` names an optional second connection
(`PUT /image-presets/routes` accepts `screen` and `fallbacks: {screen: name}`; an empty
`screen` keeps the route off, an empty fallback clears it; the screen route and its
fallback must be `vision` connections and may not be the same). The admin routes table
groups rows as Camera / Screen / Other; `phone_automation` has no row any more.
`POST /perception/visual` splits by `source`: `screen` uses the screen chain, `camera`
only the loopback camera route, never a fallback.
Every screenshot chain (on-demand screen tool, shadow observation, phone
automation) shares the `screen` route and walks primary → fallback, falling back
only on transport failures. When the named block is absent, connections and
routes are synthesized from `vision:`, `image_recognition:` and the legacy
`phone_control_vision:` (read only for that one-time bootstrap; the override
endpoint and card are retired) so runtime stays unchanged. Legacy `GET/PUT /image-recognition` and `GET/PUT /vision-params`
remain for the original slots and still seed synthesis. OCR is independent of
screen/`use_computer_vision`; screen automation never inherits OCR.
Each image connection also carries an explicit privacy attribution
`image_presets.presets.{name}.is_local` (bool, default `false`, fail-closed: any
non-`true` value reads as cloud; historical connections are never auto-promoted).
It is a hand-ticked declaration that the connection runs on the user's own machine or
LAN, and is distinct from the text preset's `provider_kind: local` (a parameter
compatibility profile). Loopback URL inference is only an admin-UI hint (new connections
default the box from the address; a mismatch shows a non-blocking warning). Read it
via `GET /image-presets`: `presets.{name}.is_local`, or `purposes[].is_local` (incl. `screen`) and `purposes[].fallback_is_local` for the fallback connection (false when none), for the
connection a purpose resolves to; in code use `catalog()["presets"][name]["is_local"]`
or `resolve_purpose(purpose)["config"]["is_local"]` (fallback connections must be
resolved and judged separately). No runtime consumer yet (work order C is the first).
The UI follows the model connection fields: provider, explicit protocol, model, address,
and write-only key. Provider selection does not lock or overwrite an edited address.

`glm_layout_parsing` posts `{model, file}` directly to the exact `endpoint_url`, then
reads `md_results`; `chat_completions` uses the independent OCR `base_url` plus
`/chat/completions` and parses message content. Model names never infer protocols.
Requests use the shared proxy, a 60-second timeout, no automatic retries or redirects,
and the existing API call ledger (`caller=image_ocr`). No provider body or image data
is written to the ledger. Multiple images retain their input order and individual results.
GIF input uses its first frame as PNG. PDF upload support is not introduced here.

The image cache keeps the original file hash and adds a recognition signature for mode,
protocol, provider, model, and address. Old unsigned entries are reprocessed on upload;
changing a key alone does not invalidate results. Explicit rereading bypasses cached text
and uses the current upload route. OCR-only mode extracts text, not general scene meaning.
Empty OCR text is marked explicitly; transport/schema failures are not cached.

`GET /image-recognition` provides configured/effective state and the resolved OCR request
address, without the key. Ready configuration is not evidence of a successful remote call.
`GET/PUT /vision-params` also suppress key echo and preserve the key on blank input.

RPG Dream uses the independent `rpg_kp` call category for neutral structured adjudication. It falls back to the active profile's chat preset when absent, with a bounded 30-second timeout and no SDK retry.

把"只能跑一个 DeepSeek"重构成"按任务分流的多模型 preset 系统"：
- 主对话可以走 Claude / DS / 本地；轻量调用（probe / summary / detect_emotion）可以指向便宜模型。
- 每个 preset 自带**生成参数默认适配**（provider 白名单过滤）和 **prompt 结构适配**（narrative / xml）。
- **`model_presets` 是唯一路由真值**：扁平 `llm:` 合成已退出。缺少 `model_presets`
  块时 `_get_preset_config()` / `get_model_client()` fail-loud，管理面读写也 400。
  现网 `config.yaml` 若仍残留 `llm:` 块，它不再参与路由；请按 `config.example.yaml`
  配置 `model_presets`。

---

## 关键文件

| 文件 | 职责 |
|---|---|
| `core/model_registry.py` | ModelClient 构建 + 缓存、路由解析、参数合并+白名单；缺 `model_presets` fail-loud |
| `core/llm_protocol.py` | Chat Completions / Responses / Anthropic Messages 请求转换、调用与统一结果归一化 |
| `core/prompt_style.py` | prompt_style 转换钩子（narrative / xml） |
| `core/llm_client.py` | 唯一 LLM 出口，调用 model_registry 路由，在 sanitize 前应用 prompt_style；可选记录高敏感调试快照 |
| `admin/routers/settings_llm.py` | HTTP 接口：`/model-presets`、`/model-presets/active-routing`、`/llm-params` |

---

## 配置 schema

新增顶层 `model_presets` 块。旧扁平 `llm:` 合成已退出；`vision:` 块仍独立。

### 请求快照调试（默认关闭）

`llm_debug_requests` 不参与路由选择；它只在短时排查模型请求或工具 schema 时记录实际发送的
messages、tools 和生成参数。配置通过 MCP 管理页或 admin-only `GET/PUT /llm-debug-requests` 修改：

```yaml
llm_debug_requests:
  enabled: false
  keep_days: 1  # 1–7
```

快照包含 Prompt 内容，读取端点 `GET /observability/llm-debug-requests` 因而要求 `admin` scope，
不是普通 `state.read`。疑似 credential 字段及图片 data URL 会被遮蔽；这不是审计总账，调试结束应立即关闭。

```yaml
model_presets:
  active_routing: default        # 当前生效的路由方案名
  default_preset: deepseek-default  # 未映射 category 先落到它，再回退 chat → 第一个 preset

  defaults:                      # 全局参数默认值，preset 未声明的从这里回退
    temperature: 1.0
    top_p: 0.9
    max_tokens: 4000
    frequency_penalty: 0.3
    presence_penalty: 0.4

  presets:
    deepseek-default:
      provider_kind: deepseek    # 决定参数白名单 + 默认 prompt_style
      api_protocol: chat_completions  # 省略时保持此旧行为
      base_url: https://api.deepseek.com
      api_key: sk-xxx
      model: deepseek-chat
      tool_call_mode: function_calling
      # prompt_style 省略 → 用 provider_kind 默认（deepseek→narrative）
      params:                    # 只写想覆盖的字段
        temperature: 1.0
        frequency_penalty: 0.3
        presence_penalty: 0.4

    claude-sonnet:
      provider_kind: anthropic_compat
      base_url: https://your-oneapi.example/v1
      api_key: sk-xxx
      model: claude-sonnet-4-6
      tool_call_mode: function_calling
      # 可选：仅暴露命名工具预设中的 schema；预设目录归 tool_loop.tool_presets 所有
      tool_preset: claude-minimal
      # prompt_style 省略 → anthropic_compat 默认 xml
      params:
        temperature: 0.8
        # frequency_penalty / presence_penalty 被白名单过滤，不会发给 API

    claude-native-relay:
      provider_kind: anthropic_compat
      api_protocol: anthropic_messages
      # 根地址、.../v1、.../v1/messages 三种形式都可；适配层最终请求 /v1/messages。
      base_url: https://your-claude-relay.example
      api_key: sk-xxx
      # 官方 Anthropic API 选 x_api_key；Claude Code 示例中的
      # ANTHROPIC_AUTH_TOKEN 中转通常选 bearer。
      anthropic_auth_mode: bearer
      model: claude-sonnet-4-6
      tool_call_mode: function_calling

    local-qwen:
      provider_kind: local
      base_url: http://127.0.0.1:8000/v1
      api_key: none
      model: qwen2.5-72b-instruct
      tool_call_mode: xml_fallback
      prompt_style: narrative

    responses-example:           # 独立示例，不加入 routing_profiles 即不会生效
      provider_kind: openai
      api_protocol: responses
      base_url: https://api.example.invalid/v1
      api_key: YOUR_RESPONSES_API_KEY
      model: gpt-5.5
      tool_call_mode: function_calling

  routing_profiles:
    default:                     # 全 DeepSeek，等价旧行为
      chat:           deepseek-default
      intent:         deepseek-default
      sensor_judge:   deepseek-default  # 后台事件裁决；固定短 timeout、零 SDK retry
      probe:          deepseek-default
      summary:        deepseek-default
      detect_emotion: deepseek-default
      consolidation:  deepseek-default
      event_edge_proposer: deepseek-default # optional bounded Memory Event candidate relations
      perform:        deepseek-default   # 句级表演意图映射（仅 performance_mapping.provider=llm 时用到）
      monologue:      deepseek-default   # 前置独白；缺省按 default_preset → chat → 第一个 preset 解析
      rpg_kp:         deepseek-default   # RPG Dream 中立裁决；缺省按同一条缺配置链解析

    claude-main:                 # 主对话走 Claude，杂活留 DS 省钱
      chat:           claude-sonnet
      intent:         deepseek-default
      sensor_judge:   deepseek-default
      probe:          deepseek-default
      summary:        deepseek-default
      detect_emotion: deepseek-default
      consolidation:  deepseek-default
      event_edge_proposer: deepseek-default
      perform:        deepseek-default
      monologue:      deepseek-default
      rpg_kp:         deepseek-default

  # 失败兜底：独立的 profile → category → preset 映射，不嵌进 category 字符串。
  # 空/缺省 = 关闭。主路由用尽现有重试后最多换一次；旧配置默认关闭。
  # fallback_routes:
  #   default:
  #     chat: claude-sonnet
```

### `api_protocol`

`provider_kind` 表示服务商兼容类型，`tool_call_mode` 表示模型的工具能力；两者都不推导
实际 wire API。每个 preset 的 `api_protocol` 独立指定为：

| 值 | 行为 |
|---|---|
| `chat_completions`（默认） | 调用 `client.chat.completions.create(...)`，完整保持旧配置行为 |
| `responses` | 调用 `client.responses.create(...)`，由适配层转换消息、工具和结果 |
| `anthropic_messages` | 调用 Anthropic 原生 `POST /v1/messages`，转换 system、tool_use/tool_result 与 SSE 文本流 |
| `gemini_generate_content` | 显式选择 Gemini 原生 generateContent / streamGenerateContent；provider_kind=gemini，x-goog-api-key 鉴权 |

原生 Gemini 示例（与 OpenAI-compatible Gemini 连接分别保存）：

```yaml
provider_kind: gemini
api_protocol: gemini_generate_content
base_url: https://generativelanguage.googleapis.com/v1beta
api_key: <local-secret>
model: <available-model-id>
tool_call_mode: function_calling
force_stream: false
params:
  temperature: 0.7
  max_tokens: 1024
```

管理面支持创建、编辑、JSON 导入、模型目录、连接测试、保存与热重载。
base_url 必须为显式原生 `/v1beta` 或 `/v1` 根路径；空值使用上例官方根路径。
官方实测系统指令在 `/v1` 返回 INVALID_ARGUMENT，要求使用 `/v1beta`；
需要系统提示或完整工具能力时请明确配置上例 `/v1beta`，适配器不会静默切换 API 版本。
`/v1beta/openai` 不会被静默改写。支持 temperature/top_p/top_k/max_tokens/stop/seed，
未知参数拒绝，OpenAI reasoning_extra_body 不适用于该协议。force_stream 可用于原生工具调用，
完整校验 STOP 后才返回可执行函数；截断、拒答、空候选与冲突调用均失败，绝不提前执行。
同一协议续轮保留 functionCall、functionResponse 的身份与 thoughtSignature 等不透明字段，
显式 thought 文本仅进入独立思考存档。断流和工具后 failover 沿用同一回合闸门。
没有新增客户端字段、权限或运营总开关，切回原 preset 即回滚。Interactions 不在本协议范围内。

参考：[Google GenerateContent REST](https://ai.google.dev/api/generate-content)、
[Google function calling](https://ai.google.dev/gemini-api/docs/function-calling)。

未知值会在该 preset 首次构建时 fail-fast，并在错误中包含 preset、provider、model 和非法值。
legacy `llm:` 合成 preset 始终是 `chat_completions`。不根据模型名、`provider_kind` 或
`tool_call_mode` 猜测协议，也不会在失败后静默换用另一个 API。

`anthropic_messages` 的认证头由 `anthropic_auth_mode` 明确指定：`x_api_key`（默认，官方
Anthropic API）发送 `x-api-key`，`bearer` 发送 `Authorization: Bearer ...`，用于采用
`ANTHROPIC_AUTH_TOKEN` 约定的 Claude Code 中转。两种模式都会发送
`anthropic-version: 2023-06-01`。该选项对 Chat Completions 和 Responses preset 无效。

Responses 分支将当前的 `system` / `developer` / `user` / `assistant` 上下文保持为结构化输入；
工具定义从 Chat 的 `function` 包装转换为 Responses function schema。多步工具循环中，模型的
`function_call` 和本地执行结果的 `function_call_output` 使用同一个 `call_id` 回填，绝不伪装成
普通 user 文本。适配器统一产出 assistant text、`{id,name,arguments}` 工具调用、完成状态、可选
usage 和仅当前请求可用的 raw response；raw response 不写入 memory 或持久化调试记录。

主聊天已经消费 SDK 真流式输出。`responses` 因而消费 `response.output_text.delta`，并校验函数参数
delta、output item 完成、`response.completed` 与失败/未完成事件；不会悄悄退化为非流式。Responses
请求显式 `store: false`，不使用 `previous_response_id`，每轮上下文仍由 PresenceKit 自己维护。

Anthropic Messages 分支把内部 `system` / `developer` 消息合并到顶层 `system`，把 OpenAI 形状的
function schema 转为 `input_schema`，并把模型的 `tool_use` 与本地执行结果的 `tool_result` 以同一
调用 ID 往返。它消费 `content_block_delta.text_delta` 和 `message_stop`；内部 thinking block 不展示、
不写入历史。

### 三个彼此独立的选择

- `api_protocol`：网关收什么 HTTP 路径与 JSON/SSE 形状（Chat Completions、Responses、Anthropic Messages）。
- `tool_call_mode`：模型是否采用结构化函数调用；`function_calling` 在三种 wire protocol 都可用。
  `xml_fallback` 只供隔离的 Path A probe / relay adapter 把工具描述和调用退化成文本标签，主聊天
  `run_llm()` 不携带 tools，也不会解析聊天正文里的 XML 为工具调用。
- `prompt_style`：system prompt 用自然段还是 XML 包装；它不决定 HTTP 协议，也不把 function calling 变成 XML。

### `tool_call_mode` 取值与 tool loop 的组合行为

| `tool_call_mode` | 隔离 probe adapter（`llm_client.chat(tools=)`） | Brief 28/109 tool loop（有效开关开启） |
|---|---|---|
| `function_calling` | 支持，Path A 严格接受原生 tool call；Path B 主生成不传 tools | 支持：`chat` preset 为此模式且有效开关开启时 `tool_loop_active()` 才可能为真，主生成走 `run_agentic_loop`（多步自主调用） |
| `xml_fallback` | 支持隔离 probe 返回单个 `<tool_call>`；严格解析失败即 fail-soft | 不支持：`tool_loop_active()` 恒为假，即使有效开关开启也维持原 `run_llm` 单发生成；聊天正文不会被当成工具调用 |

只有有效 routing profile 的 `chat` 指向 `function_calling` preset 时，tool loop 才可能激活；
有效开关优先取活跃角色卡 `presence_ext.tool_loop`（`"on"`/`"off"`），字段缺失或非法值才回落
全局 `config.tool_loop.enabled`。`intent` / `probe` 等轻量 preset 的 `tool_call_mode` 与 tool loop 无关
（探针在 tool loop 激活时会被跳过，见 `docs/tools.md` 路径C）。

模型 `tool_preset` 仍只维护内置工具白名单，不保存某次连接发现的动态 MCP 目录。MCP 的可选
domain 分类与筛选归各 server 的 `metadata_mapping` / `metadata_overrides` / `domain_selector`
控制；它们是客户端扩展，不是 MCP 官方分类标准。selector 在 category、MCP allowlist/local
policy、连接、registry、角色 proficiency 和 exclude_tools 之后继续收窄。原生 function-calling
与 tail-brace relay 使用同一份已筛选 schema；任何 preset 或 metadata 都不能自动把 Path A 或
不含 `mcp` 的角色类别扩大到 MCP。

### 路由解析规则

0. **per-char 覆盖**（Brief 29 · 3.2）：活跃角色卡 `presence_ext.model_routing` 声明的 profile
   名若存在于 `routing_profiles` → 替换第 1 步的 `active_routing`；profile 不存在时记 warning
   并回落全局 `active_routing`（fail-open，不因为角色卡配置错误就打不出字）。这一步对所有
   `call_category` 都生效，不只是 `chat`——本我挂 Claude 时 probe/summary/consolidation 等杂
   活类别也会跟着这个 profile 走，是预期行为，卡里自己在 profile 定义里把杂活类别指到便宜
   preset（参照下方 `claude-main` 样例）。
1. 取 `routing_profiles[active_routing]`（第 0 步可能已替换）。
2. 用 `call_category` 查 preset 名；查不到 → `model_presets.default_preset`（若该名仍存在）；再查不到 → 该 profile 的 `chat`；再查不到 → 第一个 preset。
   这是缺配置时的路由选择，不是请求失败后的跨 preset 兜底。失败兜底走独立的
   `fallback_routes`（profile → category → preset）；空/缺省关闭，不自动替用户选模型。
   `sensor_judge` 是例外的兼容链：`sensor_judge → intent → chat → first preset`。所有新建
   profile 应显式声明它，并指向稳定、低成本的 `chat_completions` preset；旧 profile 缺失时仍可
   安全运行。该类别使用 10 秒超时与零 SDK 重试，且按 `preset + category` 独立缓存，不影响同一
   preset 的主聊天策略。失败 fail-closed 为不主动发言的裁决；失败台账经
   `GET /observability/api-calls` 以 `caller=sensor_judge` 查询，记录安全错误分类而不记录 prompt。
   文本模型失败兜底统计另见 `GET /observability/llm-failover`（`state.read`），分母是尝试次数、
   逻辑调用和实际发出的兜底尝试，不保存 prompt/正文/密钥。
   `scenario_reconcile` 使用独立的安全路由：`scenario_reconcile → intent → chat → first preset`；
   旧 profile 缺失该 category 时仍兼容，默认单次超时 8 秒、零 SDK retry，且调用发生在
   可见 Dream 回复之后。模型路由管理面展示实际 effective preset 和来源；reconciler 审计
   只记录 category、preset/source、决定与是否应用，不记录输入、回复、剧本或 Prompt。
   **`probe`/`summary` 等轻量角色未在某个 profile 里单独声明时走的就是这条回退**：
   缺失不报错、不阻塞聊天，直接落到该 profile 的主聊天 preset（Brief 93 §5 核实项，见
   `tests/test_model_presets.py::TestRoutingFallback`）。管理面板「配置」页 §1 的
   probe/summary 只读展示（`GET /character/{char_id}/model-routing` /
   `resolve_routing_info()`）读的就是这份真实解析结果，不是另一套展示专用逻辑。
   `rpg_kp` 走普通 category → `default_preset` → chat → 第一个 preset（30 秒超时、零 SDK retry），管理面 Routing Profiles
   与 `GET /model-presets` 的 `routing_effective` 会展示其 effective preset。`monologue`
   是前置独白，缺省同样按这条缺配置链解析，不是“未配置直接回落 chat”。思考卡片只读当前角色实际生效的
   profile / 主 preset / 兜底 / 来源，不把正在编辑的 profile 当成当前生效方案；角色卡固定绑定时会标明覆盖。
   `sensor_judge` 已进入同一编辑器，不必再手改 yaml。
   少数明确声明“直接 preset 名”的配置可通过 `preset_name` 绕过这条回退链；显式 preset
   不存在时抛 `ValueError`。`practice.reviewer_preset` 使用此严格语义；常规配置推荐用
   `practice.reviewer_category: consolidation`，继续继承 per-character routing profile。
3. 图像连接不进文本 `routing_profiles`：走独立 `image_presets`（命名连接 + 用途路由）。
   无该块时从 `vision:` / `image_recognition:` / 旧 `phone_control_vision:` 合成，语义不变。
   所有截图链路（含手机自动化）共用 `screen` 路由并可配备用连接；未保存过 `screen` 时它沿用
   `phone_automation` 的连接，已有安装的行为不变。

   2026-09-28：本地图像模型此前只对视频通话生效。三处修正——
   (a) 任何 loopback（127.0.0.1 / localhost / ::1）vision 连接都设 `_local_only`（禁代理、
   `max_retries=0`），不再只给 `video_call`；此前 `chat_upload` 会走 `_get_proxy_url()`，
   全局代理为 follow_global/auto 时 127.0.0.1 请求被送进代理，本地模型根本收不到。
   (b) 带 `vision_purpose` 的调用失败或路由不可用时抛 `llm_client.VisionRouteError`
   （含 `reason`），不再吞成空串或静默回落到文本 preset（那会把图片块发给主聊天模型）；
   `media_processor` 把 `reason` 带进 `vision_failed` 的 422 message。`video_call` 行为不变，
   仍直接 `raise`。(c) vision 分支遵循 preset 的 `api_protocol`：支持 `chat_completions` 与
   `responses`，其他值明确拒绝，不再一律按 `chat.completions` 发出并把日志 protocol 写死。
   `video_call` 和 `video_call_tool` 由 `video_call_ready` 单独授权（默认 loopback HTTP；可显式授权匹配的私网 IP URL；均要求 Chat Completions）；
   其他用途只要 `connection_ready`。

ModelClient 缓存（`core.model_registry._model_clients`）以**解析出的 preset 名**为 key，不是
call_category 或 profile 名——每次调用都重新走上面 0~2 步解析 preset 名，天然随角色切换取到
正确的 client，无需额外失效逻辑。

模型、路由、代理或 vision 配置热更新时，管理端点会 `await llm_client.reload_client()`：先把
缓存与 vision singleton 从可解析集合摘除，再关闭所有旧 AsyncOpenAI/httpx 连接池；同一底层
client 只关闭一次，单个 close 异常只记 warning，不把设置请求或后端进程带崩。下一次 LLM
调用才按新配置惰性重建。

第 0 步还支持**显式 char_id**（Brief 30，非活跃角色路径，如 Stage 群聊里非活跃角色说话）：
调用方传 `char_id` 时只读该角色自己的卡 `presence_ext.model_routing`，不回落到活跃角色的
override；`char_id=None`（默认）才走活跃角色卡逻辑。`core.model_registry._char_model_routing()`
是这条路径的实现；`core.stage.views.StageCharacterView` 的所有生成方法都显式传 `char_id`。
后台记忆固化（profile / episodic / identity）和梦境 summary / impression 同样使用任务入队或
session 冻结的 `char_id` 直传最终 LLM 调用，不能在执行时重新读取当前活跃角色。
Dream solo 主生成与 invariants 观察/归并、Perform 标注、Coplay session close 摘要，以及
pipeline 反坍缩重试、tool loop 收尾 `run_llm` / relay `probe`、scheduler `_pipeline_send`
主生成，都必须把已经拥有的会话角色传到最终 `get_model_client`；中途把 live active 切到
另一个角色，不得改写这次解析。`use_vision=True` 仍走独立 vision 连接，不经文本 preset；
调用方仍应传入拥有该会话的 `char_id`，只是它不参与 vision 模型选择。不向不支持 realm
的 API 增加 realm 参数。

角色卡的 `model_routing` 绑定由 `GET/PATCH /character/{char_id}/model-routing` 管理
（Brief 87 §1，见下方「Admin 接口」）。只有 `null` 或字段缺失表示跟随全局
`active_routing`；字符串值（包括名为 `default` 的 profile）都是显式固定绑定。可选 profile
清单由 `GET /model-presets/routing-profiles` 提供。

### `reasoning_native` / `reasoning_extra_body`（Brief 32 · 内部思考链）

preset 侧可选字段，供 `config.thinking.mode: auto` 判断该 preset 走 native reasoning 还是
前置独白（`mode: native` / `mode: monologue` 显式指定时忽略这两个字段的自动判定语义，
但 `reasoning_extra_body` 仍在 `mode: native` 下生效）：

```yaml
    deepseek-reasoner:
      provider_kind: deepseek
      model: deepseek-reasoner
      tool_call_mode: xml_fallback    # deepseek-reasoner 不支持 function_calling
      reasoning_native: true          # 声明该 preset 有原生思考
      reasoning_extra_body: {}        # 原样经 OpenAI client 的 extra_body 透传，绕过参数白名单
```

- `reasoning_extra_body` 是**逃生舱**：`core/model_registry.py` 的 `PROVIDER_PROFILES` 参数白名单
  只放行 `temperature`/`top_p`/`max_tokens` 这类通用生成参数，reasoning 类参数（o 系
  `reasoning_effort`、anthropic 网关的 thinking budget 等）网关方言差异太大，代码不做每家适配
  （与 Brief 29 §4.3 同一原则）——用户自己按目标网关文档把整个 dict 填进 `reasoning_extra_body`，
  `llm_client` 在构建请求 kwargs 时原样并入 `extra_body=`（OpenAI python client 支持），不经白名单。
- `reasoning_extra_body` 只在**主生成**（`call_category=="chat"`）且解析到 native 路线时被注入；
  `intent`/`probe`/`summary` 等杂活类别不受影响，成本不会因为开了思考而全面翻倍。
- 管理面 Preset 编辑器可勾选「该连接有原生思考」并填写 `reasoning_extra_body` JSON；
  思考总开关在同一页的「思考」卡片，不进桌面客户端设置。
- 详见 `cc-tasks/32-内部思考链.md` 与 `config.thinking` 顶层配置块。

---

## provider_kind 适配表

| provider_kind | 参数白名单 | 默认 prompt_style |
|---|---|---|
| `deepseek` | temperature, top_p, max_tokens, frequency_penalty, presence_penalty | narrative |
| `openai` | 同上 | narrative |
| `anthropic_compat` | temperature, top_p, max_tokens（**无 penalty**） | xml |
| `local` | temperature, top_p, max_tokens | narrative |

### 参数合并顺序

```
1. model_presets.defaults（全局默认）
2. preset.params（preset 覆盖）
3. provider_kind 白名单过滤（剔除不支持的参数）
4. max_tokens_override（调用方最后覆盖，如有）
```

---

## prompt_style 说明

| style | 行为 |
|---|---|
| `narrative` | 无操作，等于现状（默认） |
| `xml` | system 层用 `_layer` 名作标签包裹：`<1_system_prompt>…</1_system_prompt>`；user/assistant 不变 |

**重要**：`apply_prompt_style` 在 `sanitize_messages` **之前**调用，因为 `_layer` 字段会被 sanitize 剥掉。

---

## 向后兼容

扁平 `llm:` 合成已退出。`config.yaml` 必须有 `model_presets` 块；缺失时路由和管理面
fail-loud，不再静默合成 `legacy` preset。残留的顶层 `llm:` 键不参与路由。

---

## 新增模型步骤

1. 在 `config.yaml` 的 `model_presets.presets` 下添加 preset（4 行最少：kind/base_url/api_key/model）。
2. 在 `routing_profiles` 下新建或修改一个 profile，把需要切换的 category 指向新 preset。
3. 切换：`PUT /model-presets/active-routing {"active_routing": "new-profile-name"}`，或直接改 `config.yaml` 重启。
4. 如果新 provider 的参数白名单与现有不同，在 `PROVIDER_PROFILES`（`core/model_registry.py`）中添加新条目。

---

## Admin 接口

| 端点 | 说明 |
|---|---|
| `GET /model-presets` | 返回 presets（api_key 打码，含 `api_protocol`）、routing_profiles、独立 `fallback_routes`、active_routing、default_preset；`routing_effective` 含 `scenario_reconcile` / `event_edge_proposer` / `rpg_kp` / `sensor_judge` / `monologue` 的解析摘要（含 `fallback_preset` / `fallback_source` / `fallback_refused_reason`）；活动角色有有效固定绑定时附带 `active_character_routing`（角色、profile、实际 chat preset），供管理面提示全局切换不会影响它 |
| `PUT /model-presets/active-routing` | 切换 active_routing 并热重载（仅 model_presets 模式） |
| `PUT /model-presets/default-preset` | 设置未映射 category 的默认 preset；空字符串清除；必须是已存在的 preset 名 |
| `PUT /model-presets/presets/{name}` | 新增或更新一个 preset（合并更新；新建须提供 provider_kind；仅 model_presets 模式） |
| `POST /model-presets/presets/{name}/rename` | 重命名 preset；同一次原子写入会更新所有 routing profile 的 category→preset 引用、`default_preset` 和 `fallback_routes` 并热重载；目标名不能为空且不得已存在 |
| `DELETE /model-presets/presets/{name}` | 删除一个 preset；被任意 routing_profile / `fallback_routes` 引用、仍是 `default_preset`、或是唯一剩余 preset 时 409 |
| `PUT /model-presets/routing-profiles/{name}` | 新增或更新一个 routing profile 的 call_category → preset 映射（合并更新；非空值须是已存在的 preset；空字符串清除该 category，走 default_preset）。可选独立 `fallback` 映射不嵌进 category 字符串；缺省不改已有兜底；空字符串关闭该 category 的失败兜底 |
| `POST /model-presets/routing-profiles/{name}/rename` | 重命名 routing profile；同步 `active_routing` 与 `fallback_routes` 键，并改写角色卡 `presence_ext.model_routing` |
| `DELETE /model-presets/routing-profiles/{name}` | 删除 routing profile；不能删最后一个；若删的是当前生效方案则切到剩余方案（优先名为 `default` 的）；绑定该方案的角色卡清除为跟随全局；该 profile 的 `fallback_routes` 一并删除 |
| `GET /model-presets/routing-profiles` | 可选 profile 清单（名字 + 各 category→preset 映射摘要 + 独立 `fallback`），角色绑定下拉框数据源 |
| `GET /observability/llm-failover` | `state.read` 只读失败兜底统计：尝试失败率、逻辑最终失败率、兜底成功率、跳过原因；不含 prompt/正文/密钥 |
| `POST /model-presets/presets/{name}/test` | 连通性测试：实际发一条 `max_tokens=1` 的请求，返回 `{ok, latency_ms, error?}`，不经缓存 |
| `GET /llm-params` | 读取当前 chat preset 的生成参数 |
| `PUT /llm-params` | 修改当前 chat preset 的生成参数并热重载；无 `model_presets` 时 400 |
| `GET /character/{char_id}/model-routing` | 读取角色卡 `model_routing` 声明 + 解析结果（`effective_profile`/`resolved_chat_preset`）（Brief 87 §1） |
| `PATCH /character/{char_id}/model-routing` | 绑定/清除角色卡的 routing profile；`model_routing: null` 清除声明回落全局 `active_routing`；非法 profile 名 422（Brief 87 §1） |

`GET /settings/prompt-assets` 的 `characters[]` 每项也带 `model_routing`/`effective_profile`/`resolved_chat_preset`
（`resolve_routing_info()` 现算，fail-soft：`model_presets` 配置缺失/损坏时省略这三个字段，不影响角色列表本身），
设置页角色列表可以直接读，不必对每个角色再单独调一次 `GET /character/{id}/model-routing`。

### Forced streaming compatibility (2026-09-09)

Preset `force_stream` defaults to false and supports Chat Completions only. The admin Preset editor saves it through PUT `/model-presets/presets/{name}` with hot reload; GET `/model-presets` returns the configuration. All calls using that preset, including tool decisions and final generation, buffer SSE into the existing normalized result. Tool fragments are assembled by index and require a complete finish and valid JSON before execution. Interrupted streams close and fail. Returned reasoning still uses the separate archive. Request snapshots record the actual stream flag.

Mobile still receives complete HTTP JSON; poll, ack, TTL and relay are unchanged. This is gateway compatibility, independent of client typing animation. Unsupported protocol combinations return 422. Real gateway diagnosis remains observe pending deployment verification.

## 模型目录发现（2026-09-11）

管理面「模型连接」编辑框提供获取可用模型、选择和手填。admin-only
`POST /model-presets/discover` 接收 base_url、api_key、preset_name（可选）、
api_protocol、anthropic_auth_mode；use_base_model 可引用基础模型连接。
空 key 仅在目录地址与已保存连接相同时复用密钥。请求不会保存或修改配置。
根 URL 映射 /v1/models；已有版本/代理路径保留，完整生成端点替换为 /models。
返回 status、models，成功可含 has_more；不支持、空目录、鉴权、格式、网络和超时
分别返回状态，均保留手填。目录不验证生成协议、工具能力或实际生成可用性。
管理面是唯一编辑入口，双端仍消费既有 routing profile，无需新增客户端设置。
本地 36 项回归通过，真实静态资源浏览器清缓存刷新验证了选择与手填降级；
远端目录响应在浏览器测试中模拟，真实中转可用性属于 observe。
## 聊天回合思考读取（2026-09-11）

`current`：GET `/chat/turns/{turn_id}/reasoning` 要求 memory.read，标准 desktop/mobile
profile 可读取已关联的 Reality owner 回合，返回 available/entries（含 parts）。
桌面/手机共享 owner 入口在生成期间关联调用，工具循环子任务同样关联，post-process
前停止采集关联，防止后台思考串入；关联失败不影响回复。旧归档不推测关联。
原 admin-only 全局归档接口不变。无新增生成开关，不修改正文、WS、poll、ack 或 TTL。
`roadmap`：客户端按气泡展示和真机验收、QQ/主动消息/Dream/Stage 回合关联。
前端工单见 cc-tasks/244-frontend-reasoning-handoff.md；按用户要求未跨仓修改。

## Model probe diagnostics (2026-09-11)

Admin-only preset test now uses 256 output tokens, a 30-second total budget and zero SDK retries. It returns category, safe error/hint, HTTP status, error type, declared protocol and request path. Provider bodies and credentials are never echoed; UI uses textContent. Empty visible output is a warning rather than evidence of working conversation. Network/TLS/timeout, authentication, quota, endpoint/model, rejected parameters and response schema are distinguished.

Validation: 69 related tests passed; cache-cleared Chromium Model Routing test rendered quota/protocol/status guidance. Live bounded probes succeeded for the configured Grok Responses and Gemini Chat Completions presets; another relay returned HTTP 403 INSUFFICIENT_BALANCE. No protocol/routing setting was changed. This is unrelated to desktop/device WS protocols. Native clients continue to open the backend management UI; no new local settings or secrets.

## Autonomy XML compatibility and cadence (2026-09-12, partial)
Autonomy opts into existing XML tool encoding in chat_turn; ordinary native-only callers keep
strict FC semantics. Parsed tools remain bounded by the exposed names; private prose never sends.
Existing run.events now retain safe evaluation_error/error_type metadata. No new store or scope.
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 48 evaluations/day,
global proactive gap 45 minutes; daily talk cap 8 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
Screenshot planning remains separate: desktop visual sampling is shadow-only and local consent is off;
mobile offers a text snapshot, not this requested on-demand image capture. See desktop docs/modules/autonomy/proactivity-2026-09-12.md.

## 生活记录分类识别（2026-09-12）

Brief 253.6 的语音转写使用独立 `stt_presets` 命名连接和 `voice_message` 用途，默认关闭；不占用聊天模型 routing profile。管理面、兼容协议和超时边界见 [audio-perception.md](audio-perception.md)。

生活记录 diet/cart 使用现有独立 vision 连接并带分类描述提示词；bill 使用 image_recognition 独立 OCR 连接。没有额外 routing profile 或影子配置。普通聊天图片的 image_recognition.mode、手机自动化 vision 覆盖不变。管理面模型页说明消费范围，生活记录状态页逐分类显示配置/有效状态。OCR 缺失只阻塞账单，配置完整不代表服务实测成功。

## Jev 原生决策协议（263 A）

263 D：scenario_reconcile 使用 stay/advance_next/uncertain choice；低置信失败不推进，stale/版本 CAS 保持现状。letter_eval 使用5档 score 投影1–5分，失败为0，letter_write 仍文本。invariants_relation 使用 same/contradicts/different；未映射沿用 summary preset，失败跳过本次合并，observe 的 items 提取仍走 summary 文本。三个用途已在模型路由编辑器提供。perform 本次不接；rpg_kp、event_edge_proposer、consolidation、身份资料提取与 vision 不接原生，不留自动替代逻辑。

263 C：probe 加入原生白名单；从本轮可见 schema 选工具，开放参数仅由本行显式文本预设补写，无文本则沿用缺参询问；MCP/开放对象/复杂参数或含 none 超32项只允许显式完整文本回落。Path C 与 relay 不改，见 [工具探针合同](tools.md)。effective 的 open_fields 与 open_fields_preset 同时适用于 probe。

`api_protocol=systemone` 使用独立 httpx / Bearer / PresenceKit User-Agent，沿用可热更新模型代理与客户端生命周期。base_url 可填根地址、/v1 或完整 /v1/systemone；不会追加 chat/completions。不发送 messages、temperature、tools 或 max_tokens；不支持生成正文和流式。

当前可配 sensor_judge、detect_emotion（含 affection）、minecraft_reaction、ime_judge、probe、scenario_reconcile、letter_eval、invariants_relation（263 A–D）；其余用途拒绝绑定。chat、default_preset、首个默认兜底和失败兜底必须是文本后端。失败兜底仍默认关：仅尝试用户明确指定的完整文本 preset、最多一次；鉴权/坏输出不跨模型重试。无兜底则 drop / neutral / false / Minecraft 本地规则，不暗中换主聊天模型。文本判断仍使用原单次请求，情绪宽松标签匹配保留。IME 原生通过后才用本行显式文本预设补开放字段，缺少预设则 failed 不入队；effective 包含 open_fields/open_fields_preset，详见 [IME 合同](ime-ingest.md)。

合同 `core/decision_contract.py`：具名 task、state、choice/score/noul questions、failure_policy、固定 projection。choice 校验闭集、confidence、概率分布；score 为 0 起始档位而非百分数，sensor 五档归一为 0–100；affection noul >=0.65 为 true。sensor 并行辅助 noul 仅排障，不替代调度器硬闸。Minecraft 3 秒总预算，confidence >=0.65 才接受动作；角色表达仍走主模型。

配置与 effective protocol 在模型路由页；连通性测试发送合成 choice。`GET /observability/decisions`（state.read）返回进程内最近原生决策的闭集结果/分数/confidence/实际版本，无输入正文；持久尝试与失败统计复用 `/observability/api-calls` / `/observability/llm-failover`。生产 routing_profiles 不自动修改。已保存 jev 预设仅修正协议，原生合成 ping 实测 437ms 成功；不是业务校准或 Minecraft 真机验收。

263 E：合成对照已完成，Jev 通用判断有2.4–3.6秒有效返回及10秒超时，Minecraft六选一与现用文本均在3秒预算超时；不能宣称稳定快速。保持生产路由不变，完整样本与限制见 [263 工单](../cc-tasks/263-jev-decision-adapter-and-dual-backend.md)。常驻后端需正常重启加载，真实业务校准仍 observe。

## Windows Computer Use 视觉路由（302 CU-05）

`image_presets.routes.computer_use` 默认留空。管理面「模型路由 → 图像用途」可热更新，连接须启用并支持 Chat Completions 视觉输入。`local_private` 沿用显式标记本地的 HTTP 回环或私网 IP（含 Tailnet）；`cloud_proxy` 使用已保存的公网 HTTPS 连接，截图出站须有本次桌面授权。管理视图显示 `transport_mode` 和 `blocking_reason`，密钥继续遮罩。关闭路由后仍可用 Windows UI Automation。用途独立于屏幕观察、摄像头和手机，也没有备用连接。

本地模式由桌面 Rust 客户端直连视觉服务；云端模式由后端代理本次获准的截图。管理面「多模态管理 → 图像用途」将 Computer Use 单列，与普通屏幕观察分别保存。

### 303 持续桌面工作的文本路由

`agent_session` 使用角色的现有文本路由，沿用普通类别的默认 Preset 解析。`computer_use` 显式指定时供桌面 Worker 使用。持续会话未指定 Worker 时沿用上层的有效 Preset，无需新增连接。单任务 Computer Use 保留已有路由。可通过现有 `PUT /model-presets/routing-profiles/{name}` 合并更新类别映射；截图定位仍使用独立图像用途。
