<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 982–1208 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

## Brief 228 character knowledge recall

| Interface | Scope / consumers | Status |
|---|---|---|
| `search_documents`, `read_document`, `search_character_notes` | Explicit owner tool loop; frozen `uid + char_id`; bounded results; no automatic memory writes | `current`, backend |
| `GET /observability/character-library?uid=&char_id=` | Admin `state.read`; aggregate counts/failures only | `current`, admin-only |
| `DELETE /character-library/{document_id}?uid=&char_id=` | Admin `admin`; tombstone and optional raw-blob cleanup | `current`, admin-only |
| Desktop/mobile settings and protocol | No new client UI or payload in Brief 228 | `roadmap`, backend capability remains admin-only |

## Brief 230 / Agent Runtime Task Manager

`GET /observability/agent-runtime-tasks` is a backend-only, `state.read` projection of the
Reality Task Manager. It returns bounded task status/timestamps, capability/source labels, and
bounded result metadata; user IDs, lease secrets, raw causation references, content, prompts,
full paths, and raw tool output are excluded. There is no desktop, mobile, WebSocket, relay, or
settings surface for task creation in this brief. Task lifecycle completion does not create an
EventContext or Memory Event; a future visible notification must enter through a fresh Reality
ingress adapter. Dream tasks require a separate store and allowlist and are not accepted here.
`DELETE /observability/agent-runtime-tasks/{task_id}?uid=&char_id=` is an admin-scoped cancellation
entry point; it records a durable cancel request and never replays or delivers the task.

## Briefs 231-233 / Trigger, Work Session, Workspace

Work Sessions are the same character's durable/specialized 副链 sessions. They are not a second
agent; capability admission on the foreground 主链 remains a permission/confirmation/deployment
question.

| Interface / path | Scope / consumers | Status |
|---|---|---|
| Scheduler trigger lifecycle -> autonomy signal or silent worker | Backend only; no new desktop/mobile payload | `current`; each producer has one registered lifecycle and no compatibility direct-speech lane |
| `GET /observability/agent-runtime-work-sessions?uid=&char_id=&limit=` | Admin `state.read`; redacted session/task/artifact lifecycle only | `current`, admin-only; no context, prompt, content, user ID, token, or path |
| `GET /observability/agent-runtime-workspace` | Admin `state.read`; effective status, grants, root count, and limits | `current`, admin-only; no configured root or file content is returned |
| `workspace_list/read/create/update/delete/undo` | Backend Reality tool loop; local deployment and explicit configured roots only | `current`, backend; Dream and `remote_server` fail closed, writes return Task receipts whose `causation_ref.kind` is `tool_request` (request fingerprint), not `reality_turn` |
| `GET /observability/agent-runtime-processes` | Admin `state.read`; redacted process capability state and `process.run` task receipts | `current`, backend-only; no source, output, full path, environment, or secret is returned |
| `process_run` | Backend Reality tool loop; structured args, allowlisted interpreter/program type, configured workspace root, explicit confirmation | `current`, backend; local-only, bounded, no shell/network, Dream and `remote_server` fail closed |
| Desktop/mobile Agent Runtime task/result UI | No REST mutation, WS, relay, Tauri, Flutter, or Android contract added | `roadmap`; clients must not infer capability from tool names |

## Work order 256 / character self, backend read, Agent task

Backend-only. No desktop/mobile settings, WS, or protocol fields are authorized by ticket A.
Ticket B landed backend-read observability. Ticket C landed self space tools and
`GET /observability/character-self`. Ticket E landed reminder tools and
`GET /observability/character-reminders`. Tickets F/G landed bounded Agent-task
tools and centralized admin observability. Details:
[character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md).

| Interface / path | Scope / consumers | Status |
|---|---|---|
| `GET /observability/backend-read` | Admin `state.read`; configured/effective, redaction version/counts, no file body | `current`, admin-only |
| `GET /observability/character-self` | Admin `state.read`; quota remaining, grant revision, file counts, no private notes | `current`, admin-only |
| `GET /observability/character-reminders` | Admin `state.read`; status counts, revision, due, repeat kind, legacy migration counts; no reminder bodies | `current`, admin-only |
| `GET /observability/character-file-autonomy` | Admin `state.read`; combined effective state, quotas, grant revisions, redaction metadata; no private content or physical paths | `current`, admin-only |
| Character tools `self_list/read/create/update/move/delete/restore` | Reality tool loop / autonomy (sandboxed writes; default grant, admin may revoke) | `current`; category `info` |
| Character tools `list/get/add/update/cancel/restore_reminder` | Reality tool loop / autonomy (sandboxed writes; frozen uid/char) | `current`; category `info` |
| `start/get/cancel_agent_task` | Reality tool loop / autonomy after explicit admission; result delivery uses the ordinary chat path | `current`; server manifest and deployment gates apply |
| Desktop/mobile confirmation UI for Agent-task grants | No new client field; missing grant waits on authenticated admin configuration | `roadmap`; do not claim client support |

## Brief 239 / Browser worker confirmation hardening

| Interface / path | Scope / consumers | Status |
|---|---|---|
| `/agent-runtime-browser/tasks*` and `GET /observability/agent-runtime-browser` | Brief 72 removed the former Emerald-client Tauri commands; current `rg` finds no source caller | none | `retired`; routes, legacy request schema, whitelist entries and duplicate serialization deleted |
| `GET/PUT /settings/agent-runtime-browser` | Admin-only browser policy and worker control; allowlist and bounded limits; no credentials/profile/path values | `current`, backend admin surface |
| `/settings/agent-runtime-browser/tasks*` | Admin-only owner-scoped task submission, confirmation and metadata-only task list; uses backend scheduler owner and active character; confirmation revalidates immutable fingerprint before mutation | `current`, sole backend admin submission surface |
| `browser_automation` | Reality tool loop; isolated per-task profile outside runtime data root, bounded projection, Workspace-only upload/download, remote/Dream/disabled fail closed; one-shot confirmation | `partial`; Playwright binding unavailable in this acceptance environment and no desktop/mobile result UI |

## Preset forced streaming compatibility (2026-09-09)

`current`: admin Preset editing and existing GET/PUT configuration add force_stream (default false, Chat Completions only), including complete tool-call aggregation before execution. Mobile HTTP/poll/ack/TTL/relay and desktop HTTP/WS contracts remain unchanged. No new client setting or scope. `observe`: browser verification is incomplete (no Browser execution tool), and real gateway/device recovery still needs verification; local regressions cover protocol aggregation, configuration writes and legacy request behavior.

## Mobile inline typography (2026-09-09)

`current`: optional display_text on mobile owner-chat/upload JSON and durable poll items retains hl/big/sm styling. Existing reply/content stays plain. Flutter parses a matching display copy only, preserves styles across paragraphs/reveal/selection and copies/quotes plain text. Desktop inline styles are the reference (accent weight 600, 1.18x, .85x/.8 opacity); desktop WS contract is unchanged. Backend admin needs no switch for optional presentation metadata; mobile uses existing font size/theme preferences. Android notifications/TTS consume canonical content, ntfy still sends IDs only. Existing chat-scoped poll observes the same queue field; no new store or permission. Tests cover canonical/display separation, queue ack, phone controller HTTP/poll dedup, stale fallback and animation.

`observe`: device visual verification is pending; Flutter widget tests and Dev APK build are alternative validation. `roadmap`: old plain-text chat-log history cannot restore discarded styles; independent Dream/group display transport is outside the reality implementation.


### 角色模型状态摘要（2026-09-10，current）

`GET/PATCH /character/{char_id}/model-routing` 在原有字段上追加安全展示字段
`resolved_chat_model/global_profile/binding_source/chat_configured`，沿用 persona scope。
无密钥或 URL；配置齐全不表示上游可用。清除绑定仍用 null。
桌面只读状态 UI 已接入；手机现有调用不变。关联验证：
`tests/test_global_effective_state_overview.py`。

## 设置重整（Brief 242，跨仓指针）

后端管理面导航、功能开关、effective state、scope 和观测的完整当前说明统一维护在
[`feature-control-surface.md`](feature-control-surface.md)。本总账只保留跨仓差异：Desktop
负责本地界面、连接、本机采集同意、播放、活动/桌宠交互和当前角色切换；模型方案、角色模型/
资源绑定、思考、工具循环、段落兜底和后端权限由管理面负责。Desktop 的设置入口和验收见
`Emerald-client/docs/settings-control-audit.md`；Mobile 当前不改变设置调用、HTTP/WS、
Flutter/Android、relay 或通知路径。历史决策见 `settings-reorganization-audit-2026-09-10.md`。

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
`current`（Brief 244）：`GET /chat-log/{date}` 条目保留 time/user/assistant，
可选 turn_id 仅来自 assistant 尾部 emotion/intensity 元数据（旧无 speaker 兼容）；
显式非 assistant、重复 ID、用户元数据及正文字段不提供关联。无 ID 缺字段，不迁移或回写。
现有 assistant_display_text 投影也使用该 canonical ID；日期、owner、角色桶和 memory.read 不变。
`current`（2026-09-17）：`/chat-log/dates` 与 `/chat-log/{date}` 的 uid-only
`data/event_log/{uid}/` 兼容读仅对该 owner 冻结的历史默认角色开放；切换 active 或
改 `character.default` 不得让未读角色看到旧日期。canonical `runtime/memory/{char_id}/{uid}/event_log/`
仍按 owner+char 隔离。旧日志不删除。`observe`：桌面/手机历史消费者做隔离回归。
桌面 ChatLogEntry.turn_id → assistant turnId → 每回合思考入口已接线。
手机历史模型已消费 chat-log `turn_id` 与 `media_refs`（kind/filename/sha256/availability）；
思考仍只走明确 `turn_id`，不用 `msg_id` 代替。旧无 footer 日志不伪造身份。
管理面复用现有历史/思考只读接口，并在观测页展示 `GET /observability/chat-identity`
覆盖率（attempted / persisted_turn_id / generated_transport_id / empty_transport_id），不展示正文。
`observe`：真实对话后原生桌面重启、单回合单入口、归档读取及空态重试未联调；
后端隔离回归及桌面既有夹具不代表真实端到端验收。
`roadmap`：QQ/主动消息/Dream/Stage 思考关联。

## 聊天产物文件（2026-09-16）

2026-10-29 桌面消费修复：`current` 启动/翻页从既有历史 artifacts 恢复首段文件卡及纯文件回合，用户确认刷新和下载可用；无新契约、存储、设置或跨端行为影响。`observe` 先前下载闪退根因未确认，真实预览及 release 仍待验收。

`current`：Path C `artifacts` 类写出沙盒文件；owner 回合 HTTP/WS 可带有界 `artifacts[]`。`GET /chat/artifacts/{id}`（chat）下载，`GET /chat/artifacts/{id}/preview` CSP 预览，`GET /observability/chat-artifacts`（state.read）只读元数据。桌面与手机气泡文件卡走带鉴权下载（手机预览为应用内文本查看，保存走系统「另存为」；工单 M2）；不新增 desktop action 类型。聊天历史 `GET /chat-log/{date}` 的 entry 带持久化的 `artifacts[]`（仅元数据，按 `turn_id` 关联，FIFO 500 回合），观测 `GET /observability/chat-artifacts` 含 `turn_links`。`observe`：手机后台（原生 pending 队列）收到的消息暂不带 artifacts，回到前台刷新历史后出现。
`observe`：真实写出 html 后的桌面预览/下载仍待运行中后端复测。2026-10-10 管理面产物观测页退役，后端下载和观测接口保留。
`roadmap`：手机产物卡 UI。产物下载与聊天原图读取分离：原图走 `GET /chat/media/{sha256}`。
## IME v2 接收预备（2026-09-11）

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

`current`（2026-09-12）：维护机读取服务改用 Windows 原生进程，继续使用原有本机地址和 HTTP detail schema，管理面及桌面/手机协议无变更；真实登录、正文及评论读取通过。`observe`：本地服务需手动启动，无后端启停联动，原生聊天入口尚未实测。部署说明见 `docs/modules/integrations/xiaohongshu-reader.md`。

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
新增管理面本地托管配置和 admin-only 安装/扫码接口；无 desktop/mobile/QQ payload 或通道变更。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/modules/integrations/xiaohongshu-reader.md。
`current`：读取服务已登录并启用，真实分享正文、WebP图片与10条评论样本通过；设置返回新增 busy/cooldown_seconds，通道协议不变。`observe`：运行中后端重启加载新代码及原生聊天验收。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## IME Tailscale deployment (2026-09-11)

current: Admin Observation home now displays IME reception, device filtering, pagination and collapsed escaped draft content. Independent ime-main sensor token is in ignored secrets.local.yaml (ime_pairing). Receive-only ingress is enabled. Local and Tailscale HTTPS empty batches returned 204. The updated IME permits 100.64.0.0/10; older APKs require an update.

Validation: 10 backend tests passed; Chromium cache-cleared UI verified records, escaped/collapsed content, empty/error states using synthetic API data. IME unit tests and Debug build passed with Android Studio JBR.

observe: Phone installation, pairing, actual drafts and offline retry still require device validation. Desktop/mobile main apps do not consume this inbox; no WS/ack or memory changes.


## Model probe diagnostics (2026-09-11)

Admin-only preset test now uses 256 output tokens, a 30-second total budget and zero SDK retries. It returns category, safe error/hint, HTTP status, error type, declared protocol and request path. Provider bodies and credentials are never echoed; UI uses textContent. Empty visible output is a warning rather than evidence of working conversation. Network/TLS/timeout, authentication, quota, endpoint/model, rejected parameters and response schema are distinguished.

Validation: 69 related tests passed; cache-cleared Chromium Model Routing test rendered quota/protocol/status guidance. Live bounded probes succeeded for the configured Grok Responses and Gemini Chat Completions presets; another relay returned HTTP 403 INSUFFICIENT_BALANCE. No protocol/routing setting was changed. This is unrelated to desktop/device WS protocols. Native clients continue to open the backend management UI; no new local settings or secrets.


## Proactive history and inline display (2026-09-11)

current: talk_owner stamps the trigger write envelope; autonomy is conversational. The existing capture/slow pipeline records assistant-only history and trigger-aware memory with existing provenance. No candidate signal is represented as a user message. New trigger event-log blocks have timestamps and the reader handles assistant-only entries and canonical turn_id. The canonical ledger keeps inline display markup separately from sanitized memory text. /chat-log/{date} adds optional assistant_display_text by scope and turn ID; desktop replays it through the existing inline renderer with plain-text fallback. No new store, scope, notification or ack policy.

Validation: 48 related regressions plus 3 focused persistence/reload tests passed; desktop TypeScript and production build passed. observe: native desktop restart/phone rendering has not been tested; mobile optional styled history consumption remains roadmap. Historical stripped styles and previously unrecorded proactive messages cannot be reconstructed.


## Life records v1 backend (2026-09-11)

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. Image ingest distinguishes `dependency_unavailable` from `invalid_image`. See backend docs/modules/companion/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.


## IME reception visibility (2026-09-11)

current: Navigation explicitly labels IME. The admin-only inbox includes device-filtered, pagination-independent draft/test counts and latest draft update time; no new storage. Existing local non-test drafts confirm reception. Browser cache-cleared verification used real assets and synthetic API data.

roadmap: Character consumption remains disabled/unimplemented. Use short-lived, source-attributed summaries, exclude test and companion-chat duplicates, preserve uncertainty; never equate draft text with sent messages or stable user facts. See docs/modules/companion/ime-ingest.md. Physical phone offline retry remains observe.

## 生活记录真机补传与手机时间显示（2026-09-11）

- `current`：手机新增本机 showChatTime 外观偏好，默认开启；无后端/桌面总开关或 mobile 消息字段变化。手机同步忙时合并保存触发，缓存错误不阻断发送；原生按序批量补传（200 项/60 秒预算），foreground_only 等待不阻挡前台恢复。沿用现有 scope、origin+owner 隔离、operation_id、revision、ack、SQLite outbox 和 snapshot/observability，无新队列或通知路径。
- `observe`：正式手机原显示 3 个待办，后端 enabled=false 阻挡上传。用户授权后仅通过 /settings/life-records 开启 enabled，GET 回读 effective=true，其他设置原值保留。已验证 2 次图片上传回执；另一次本机修改为 revision 冲突，保留本机内容。手机 1.0.1+38 同签名覆盖及时间开关重启保存已验收；Flutter 154 项与 Android LifeRecordsTest 19 项通过。
- `open`：两张真实图片的识别任务 failed / ValidationError，额外不提交结果的识别诊断返回 JSONDecodeError；真实模型结构化输出尚未通过，不应标记为识别完成。后端需提供脱敏校验字段、独立提取 schema 与稳健解析后走原重试入口。
- `open`：手机冲突 UI 只有采用电脑版本，缺保留本机修改的合并入口；未经用户确认不得丢弃本机操作。生活记录页暗色自定义主题下说明文字低对比度。真实 Doze、断网恢复和新图端到端保存即传仍为 observe。


