<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/feature-control-surface.md` 第 812–1057 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/feature-control-surface.md`。类别：现行真相（autonomy 模块包） -->

## Image upload OCR routing

Model Routing exposes named image connections (`GET /image-presets`,
`PUT/DELETE /image-presets/presets/{name}`, `PUT /image-presets/routes`) plus
legacy `GET/PUT /image-recognition` for the OCR slot and chat-upload mode.
Purpose rows pick any saved connection. GLM Layout Parsing uses an exact Endpoint
URL; OpenAI Chat Completions uses a Base URL. Keys are write-only; blank saves
preserve keys. Ready is not tested. Runtime metadata uses
`/observability/api-calls?caller=image_ocr` (`state.read`). Desktop/mobile keep
`/upload/ingest`; screen automation never inherits OCR.

## Forced streaming compatibility (2026-09-09)

2026-11-15: The admin Preset editor also exposes `stream_compatibility` (`strict` by default,
optional `openlux`) and `protocol_recovery` (`off` by default, optional `fallback` or
`nonstream_then_fallback`). Existing admin GET/PUT model configuration hot reloads both and
returns effective defaults; non-default policies require Chat Completions. `openlux` also
deduplicates a complete tool snapshot under the same terminal event ID only when every tool
index, ID, name, argument string and signature metadata matches the assembled calls exactly.
It retains the first copy and never replays an action. It also buffers the observed per-tool
terminal packets (same event, one complete function per packet, distinct tool IDs, reused index
zero) until the same event's empty outer stop trailer arrives. Incomplete packets or missing
outer stop fail the entire group before dispatch. Strict mode is unchanged. Turning them off
restores strict trailer parsing and the existing protocol-error behavior. Recovery applies to
buffered create calls before tool results exist: at most one nonstream attempt and one configured
fallback within the existing time budget. Completed tool receipts prohibit automatic replay,
including after prompt conversion. API-call observability retains the failed primary and each
recovery/fallback attempt. No new scope or desktop/mobile setting is needed. Chromium hard-refresh
verification completed for defaults, saving, reopening, disabling and credential preservation
through the actual admin API. See [model-presets.md](../agent-runtime/model-presets.md) for the exact parser boundary
and live-probe evidence limits.

`model_presets.presets.<name>.force_stream` defaults to false. The admin Preset editor exposes it through existing admin-only GET/PUT model configuration with hot reload. Chat Completions only; unsupported protocol combinations are rejected. The selected preset governs both tool decisions and final generation for all channels. Clients do not duplicate this setting or request extra scopes. Request snapshots expose the actual stream flag. Browser verification is incomplete: this session provides no Browser execution tool. JS syntax and focused API/protocol regressions provide alternative validation; real gateway verification remains observe.


## 设置重整：角色模型只读状态（2026-09-10）

角色模型绑定 GET/PATCH 返回追加 `resolved_chat_model`、`global_profile`、
`binding_source`、`chat_configured`。不返回密钥或连接地址；配置齐全不代表网络测试成功。
清除绑定仍发送 `model_routing: null`，返回当前全局方案和实际模型。
全局生效投影已修正角色开启多步工具循环覆盖全局默认关闭时的错误展示。

## 设置重整（Brief 242，2026-09-10）

当前管理面一级导航为概览、功能与行为、服务配置、创作、观测、运维与调试。
功能页区分全局配置、工具执行许可和后端 effective state，支持搜索；调度、自主活动、
语音和工具各自进入真实细分页。服务首页只展示配置状态，未知与未配置分开，配置齐全
不证明连通性；模型、向量、邮件、日记、代理分别编辑。

角色模型/声音/形象绑定位于服务配置；模型重置仍为 PATCH 的 `model_routing:null`，
纯文本卡在 UI 中只读。创作页可保存 Reality 世界书/提示词启用组合，上传或恢复角色头像。
对话模式、风格、分条、思考、多步工具调用在对话设置；消融、请求快照和自主测试入队
在生成调试，完整自主提示词也移至该页。观测首页按排查任务分组，调用记录显示时间、
状态、调用方、模型、失败类别及耗时，支持筛选，原始详情按需展开。语音入口限定 caller=tts。

工单 285：Reality 注入按六个来源区块集中排列，生成调试仍按原叶层消融和展示正文。
旧 `perception_block_disabled` 保持有效，待确认动作/接续数据移至 `1.4_perception`，
可通过既有消融接口单独关闭；角色规则不再承载此数据。没有新增 config 开关或客户端设置。

工单 286：真实性边界前置；mid_term 投影排除本轮历史已覆盖回合并有界逐条标时。
破限条目存在同 ID 的 stems 副本时，管理面 EntryManager 的正文、layer 和关闭状态优先，
防止已关闭条目被旧预设副本继续注入。独立 ID 不受此覆盖规则影响，现有 scope/API 不变。

工单 287 A：HDS 的角色读取许可也控制实时心率prompt投影，接收龄超过30秒即不注入。
复用现有HDS设置和状态端点，不新增开关。真实设备持续发送/实际模型理解尚待在线验收。

桌面只保留界面、连接、本机采集同意、播放、活动/桌宠交互和当前角色切换；当前角色
模型状态只读。Activity 外观并入聊天偏好，原五个偏好 key 不变。后端 scope、REST 写入
路径、配置锁、WS/poll/ack/TTL 与发送链未改变，没有新增存储或客户端权限判断。
`chat_configured` 对兼容协议允许无密钥连接，对原生 Anthropic 保留密钥检查；仍不表示
上游已测试。旧 REST/IPC 包装保留给其他调用方，旧独立偏好组件已删除。

验证：后端相关 UI/API 89 项通过；桌面相关 Vitest 40 项、TypeScript、生产构建通过。
Playwright 加载真实管理面资源并清缓存，18 个新页、中英文切换、搜索、重置、开关和
资产组合写请求通过；桌面真实 React 组件的阅读保持、角色切换、未知状态、聚焦刷新、
失败重试通过。浏览器 API/IPC 使用夹具，未修改生产配置。
`observe`：真实 Tauri 原生窗口与真实上游连通性未验收；手机未做设备回归，本次未修改
其设置调用、HTTP/WS、Flutter/Android、relay 或通知路径。不得把夹具结果当作实机结果。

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
## 角色心声文风（2026-09-11）

current：管理面「模型连接与分工」通过既有 GET/POST /settings/thinking（persona）控制
总开关、mode、character_voice（默认 true、随 thinking.enabled 生效）、独白预算、主动消息
和 display_prefer_monologue（默认 true，只改气泡顺序：有独白先显示独白）。
开关（生成思考 / 角色心声 / 应用于主动消息 / 气泡优先显示前置独白）用 `admin-toolbar` +
`checkbox-row` 分组，方式与独白预算单独一组 `field`，仍一次保存，不逐项 PATCH。
思考卡片只读展示当前角色实际生效的前置独白路由（profile / 主 Preset / 兜底 Preset / 继承来源 / 启用状态）
与最近一次独白状态；native 使用 chat preset，auto 说明实际解析。角色固定绑定时标明覆盖，
不把正在编辑的 profile 报成当前生效方案。GET 附加 `monologue_route` / `last_monologue` 为脱敏元数据，
不返回独白正文，桌面/手机不新增设置或权限。
「聊天方式与思考」只留跳转。voice_preview 给出当前拼接提示、
情绪/稳定变体和 enabled/effective/blocking_reason；output_guaranteed=false 明确其只是通用
提示引导。native 不增加 LLM 调用，monologue 复用已有前置调用。可能影响最终回复。
桌面只控制本地显示，不新增设置；手机思考展开 UI 仍 roadmap。见 [thinking-voice.md](../companion/thinking-voice.md)。

## IME v2 接收预备（2026-09-11，历史条目）

`current`：POST `/v1/ime/drafts`（sensor.write）按设备 token label + id + revision
事务覆盖完整草稿；默认 ime_ingest.enabled=false，通过 feature-flags 的 ime_ingest
控制。admin-only GET `/observability/ime-drafts` 提供三小时内原始字段与 effective 状态。
独立 inbox 不接入 LLM/记忆/任务/广播；原 sensor、聊天、WS、ack、TTL 不变。
`observe`：尚未启用真实 IME 传输；私网 HTTPS、证书与设备配对需部署验证。
只读核对输入法真实 v2 代码，未跨仓修改。详细协议与限制见 docs/modules/companion/ime-ingest.md。
## 周信发送断链修复（2026-09-11）

`current`：letter_writer 曾被标为 migrated，winner 仅转入通用 TALK 信号，
而 autonomy 没有邮件发送适配器，导致原邮件回调永远不执行。现将邮件能力准确标为
active，仍经原 QUIET/活跃窗口/DND/角色主动开关与周契约准入，执行仅走邮件子系统。
无论 autonomy 是否开启，scheduler 都经 run_shadow_tick：已迁移的聊天触发器只入队，
不执行旧回调；原生邮件/明信片可继续交付。没有恢复 retired assistant speech outlet。
周契约未到期（已发送、退避、租约或窗口外）时不再落入事件理由旁路。

`current`：GET `/observability/mail-weekly`（state.read）显示配置齐备、scheduler 开关、
窗口、scope_ready、当前周状态及下一次重试，沿用 `/observability/mail-executions` 查阶段。
周信是“每 ISO 周最多成功一封，到期可候选”，不是固定星期保证送达；阻断可导致本周未发。
原手动 trigger 仍只排队测试信号，不会直接发信，不能再按旧文档把它当 SMTP 验证入口。

`observe`：本地配置中 mail/scheduler 已开启且 SMTP 字段齐备，历史台账最后记录为
empty_content/quality_rejected，没有 SMTP 成功证据。本次仅 mock 回归，不发送真实邮件，
不修改收件地址、凭据或运行配置；部署后下一次合法调度需要观察生成质量和 SMTP。
`roadmap`：Task/Agent authored artifact 邮件迁移尚未完成，不把通用 TALK 信号当邮件实现。
管理面继续使用邮件配置和只读观测；桌面/手机不用新增发送控件，未跨仓修改。

验证：41 项邮件/周契约/gating/信号回归通过；相邻测试文件另有一个既有 MCP 静态版本
断言失败（要求早期 brief-195 版本字串），与邮件执行无关，未修改该旧断言。
## 小红书分享工具（2026-09-11）

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
`local_service` 开启后由后端启动、检查和回收固定版本本地服务；安装/扫码是 admin-only 操作，
GET 返回 installed/state/login_status/install_error 等只读状态。客户端只展示控制面，不自行启动进程。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/modules/integrations/xiaohongshu-reader.md。
`current`：本地 Docker 服务已部署、扫码登录并开启配置；用户分享正文、图片识别及10条评论样本实测成功。新增单进程串行与15–25秒冷却、拒绝后5分钟退避；配置查询提供 busy/cooldown_seconds。`observe`：运行中后端重启加载新代码及原生聊天验收。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## Model probe diagnostics (2026-09-11)

Admin-only preset test now uses 256 output tokens, a 30-second total budget and zero SDK retries. It returns category, safe error/hint, HTTP status, error type, declared protocol and request path. Provider bodies and credentials are never echoed; UI uses textContent. Empty visible output is a warning rather than evidence of working conversation. Network/TLS/timeout, authentication, quota, endpoint/model, rejected parameters and response schema are distinguished.

Validation: 69 related tests passed; cache-cleared Chromium Model Routing test rendered quota/protocol/status guidance. Live bounded probes succeeded for the configured Grok Responses and Gemini Chat Completions presets; another relay returned HTTP 403 INSUFFICIENT_BALANCE. No protocol/routing setting was changed. This is unrelated to desktop/device WS protocols. Native clients continue to open the backend management UI; no new local settings or secrets.


## Life records v1 backend (2026-09-11)

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. See backend docs/modules/companion/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.


## 用户称谓接线补充（2026-09-11）

current：复用 GET/PATCH `/users/{user_id}/pronoun`（admin），默认“她”，允许“她 / 他 / 祂 / TA / 它”；管理面「个人设置 → 用户称谓」编辑，保存后下一次组装生效。GET 返回有效称谓，原始配置可经 `/users/{user_id}/facts` 观测。Reality 身份约定、事实边界、长期观察、日记/历史/重点事实框架使用所选称谓；显示名及多人 speaker 归属保留。引用、角色卡、历史正文不做全文替换。未新增配置源、存储或网络调用。

桌面使用现有 openAdminPanel 管理面桥，手机 `/mobile/chat` 继承后端组装；无新 WS/IPC/ack/TTL/锁或通知协议。手机原生称谓编辑及 Dream 专项称谓统一为 roadmap；真实模型文风、双端真机体验为 observe。

thinking 原生提示标题改为【你们约定的思维链thinking输出方式*特调】，保留原有文风正文与执行闸门。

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

## Autonomy XML compatibility and cadence (2026-09-12, partial)
Autonomy opts into existing XML tool encoding in chat_turn; ordinary native-only callers keep
strict FC semantics. Parsed tools remain bounded by the exposed names; private prose never sends.
Existing run.events now retain safe evaluation_error/error_type metadata. No new store or scope.
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 96 evaluations/day,
global proactive gap 45 minutes; daily talk cap 16 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
Screenshot planning remains separate: desktop visual sampling is shadow-only and local consent is off;
mobile offers a text snapshot, not this requested on-demand image capture. See desktop docs/modules/autonomy/proactivity-2026-09-12.md.

## 生活记录描述与路由（2026-09-12）

后端 /settings/life-records 管理同步、后台同步、角色只读、原图保留；饮食/购物车固定 vision，账单固定独立 OCR，连接仍在模型页编辑。/life-records/capabilities 与设置观测逐分类返回 recognition_routes；普通聊天图片用途选择不影响生活记录。管理面显示任务状态和逐条重试按钮，技术台账折叠。手机展示独立图片描述与用户备注，不复制模型配置。角色查询原开关生效，用户备注优先；桌面经管理面配置，原生生活记录列表仍为 roadmap。

## 管理面样式定稿实施（2026-09-12）

灰绿状态色、中性按钮、分隔线设置区、复杂表单折叠及 JSON 填表已接入；观测与工具页复用现有 state.read 全局状态表。原保存 API、客户端管理面 bridge 和手机消费路径不变。
current / open / roadmap / observe 与验证证据见 [admin-design-implementation.md](../../admin-design-implementation.md)。
roadmap：逐请求的视觉、权限、队列、发送、ack/TTL 尚未合并入十类全局状态表，不能据此宣称端到端链路全部可观测。observe：原生容器与真实服务未联调。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

工单 253.6：语音页「语音合成与声音（TTS、STT）」提供 STT 命名连接、voice_message 用途和默认关闭的感知开关。GET/PUT /stt-presets* 为 admin；客户端仅传音频和短期凭据，不维护后端权限副本。完整兼容、有效状态和超时语义见 [audio-perception.md](../companion/audio-perception.md)。

## Brief 256 G: character file and Agent-task effective state

The admin call-records page now links to
`GET /observability/character-file-autonomy` (`state.read`). The projection
combines backend/external read, character self, and Agent-task configured/effective
state, blocking reasons, quotas, grant revisions, and redaction version. Agent-task
execution remains default-off under `agent_tasks.enabled`; each workspace also
needs a live server-defined manifest. Desktop and mobile gain no setting or
confirmation field. An absent grant is reported as waiting for admin approval.

## Brief 259 history reconciliation inventory

`GET /observability/memory-history-inventory?uid=...&char_id=...` (`state.read`)
returns a versioned, content-free inventory of the scoped history stores. It is
strictly read-only: it does not initialize stores, create migration state,
invoke a model, or change production memory. The inventory reports source
counts, byte totals, ingest time ranges, separate evidence/derived/archive
denominators, lineage-missing counts, estimated tokens, and a 30-day first-night
candidate cut versus remaining history. Independent experience counts stay
`unknown` until a later semantic pass. Metadata revisions still let a separately
authorized batch manifest detect source changes before retrying. Background
consolidation continues to use the existing
`memory_consolidation.background_preset`; set it to the configured cheap
`grok-see` preset for bulk work.

