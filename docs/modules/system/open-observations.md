# 跨模块待验收事项

> 最近核对：2026-08-23（补充 SCHED-1/SCHED-2 调度器后续风险；23 点日记回归已修复）。
> 这里只保留仍需行动或观察的条目；已关闭条目的完整背景保留在 Git 历史。

### 管理面新导航的原生容器验收

**状态**：`observe`（2026-09-10）。可折叠分类、文档快捷入口及返回历史已经在本地
admin 真实静态资源上完成 Chromium 桌面和窄屏验证，包含清缓存刷新、输入保留、
语言切换及快速跳转。浏览器回归拦截业务 API，不使用生产 token；真实登录、桌面
原生桥接窗口与手机 WebView 仍待部署验证。参见 `docs/admin-navigation-guide.md`。

### API 思考存档的展示接入

**状态**：`roadmap` / `observe`（2026-09-09）。后端默认独立保存已返回的思考并提供
admin-only 列表/详情。管理面板查看页、聊天 turn_id 关联、桌面/手机可选展开尚未实现，
当前 call_id 仅代表一次 API 尝试，不能按时间近似匹配聊天回合。跨三协议本地模拟回归
覆盖存档、流式中断与权限；真实中转返回字段及真机界面尚未验收。

### 空回复后的客户端恢复验证

**状态**：`observe`（2026-09-09）。共享 owner chat 已在写入前拒绝空/纯空白正文，
返回 HTTP 502 与安全提示，不写 assistant 记忆、不广播伪回复。回归覆盖手机与桌面
流式路径、工具循环开关、失败后同一用户再次发送成功及锁释放。
手机已有错误展示与 sending/typing 的 finally 清理；真实中转、手机及桌面 UI 连续
失败后恢复仍需部署验证。桌面 bridge 对 5xx 保留通用错误，不保证展示后端 detail。
原报告的“首次失败后一直失败”尚未复现，不能据此认定存在持久会话锁死。
空输出增加 `llm_client.empty_completion` 元数据日志：协议、结束原因、正文清理前后
长度、Chat Completions reasoning 长度与原始/归一化工具数，不记录响应正文。
`observe`：等待中转复现以区分上游空正文、仅思考内容及工具字段适配；目前不能
从 owner_chat 的空回复日志确认具体根因。Chat Completions 仅在 finish_reason 为
tool_calls 时接收工具字段，非标准中转结束标记可能使工具调用被忽略，尚未确认本例命中。

### OCR service and device verification

**Status**: `observe` (2026-09-09). Independent OCR supports GLM Layout Parsing and
OpenAI-compatible OCR. Focused regressions cover protocol, cache, configuration and
phone inheritance. Real GLM credentials and physical desktop/mobile uploads need
deployment verification; configuration readiness does not claim live provider success.
PDF input and combined scene-plus-OCR routing remain `roadmap`.

### RPG Dream client handoff

The RPG backend contract is complete through Brief 222. Desktop dual-column
UI and mobile consumption remain `open`; clients must use generated
`/openapi.json` schemas and `docs/contracts/rpg-dream-api.md`, not runtime files or
proposed payload examples.

The shared legacy `/dream/enter` and `/dream/archive*` routes still publish
generic object schemas in OpenAPI. The client guide lists their bounded fields;
strict typed request/response models are a follow-up backend hardening item.

### AUTONOMY-195：生产校准观察

**状态**：`observe`（2026-08-27 已定位并修复一类假沉默；模型决策偏置仍待部署后观察）

Brief 195 已提供按 source/disposition 的 24h/7d 漏斗和隔离 `talk_sent` 回归。  
**2026-08-27 现场数据（Brief 224）**：`yexuan/<owner_uid>` 当日 `evaluations=266`、`talks=0`，
留存 runs 全是 `blocked_user_active`。根因不是“没候选/模型太保守”，而是：

1. 卡住的 `dream_seed` ActivitySession（自 2026-08-06 `active`）让 admission 永久返回 `blocked_user_active`
2. admission-only 失败仍计入 `daily.evaluations` 并推进 `last_evaluated_at`，打爆预算并触发跨 source 冷却

已做：运维关闭僵尸 session + 重置当日计数；代码侧 per-type activity TTL、dream_seed 放弃也关闭、
admission-only 不计评估预算、`talks==0` 预算兜底。详见 `cc-tasks/224-autonomy-admission-stale-activity-budget.md`。

部署后继续观察漏斗。只有高价值 signal 已稳定到达模型、`talk_owner` 可用且仍长期
`evaluated_silent` 时，才评估 prompt 决策准则；不得新增 festival/period 直发出口，也不得恢复
legacy `_pipeline_send()`。

### SENSOR-1：sensor signal-first 尚未恢复旧行为 action payload

**状态**：`open`（直发已删；action payload 仍需另立设计）

`core/scheduler/triggers/sensor_aware.py::handle_tick()` 只把 `behavior_id` 等事实放入
`emit_trigger_signal()`，随后由 autonomy `talk_owner` 通过 `talk_gate.send()` 进入普通
`record_assistant_turn()`。旧的 `build_action_packet()`、`_pipeline_send(output_mode="return")`
和 `SENSOR` turn sink 直发已删除。因此 `passive_speak` 等文字候选仍可进入 autonomy 评估，但
`pet_emote` / `notify` / `execute` 不能从这条 signal 自动执行。

若要恢复行为动作，需另立 autonomy payload、危险模式闸门、desktop/mobile 协议和验收方案；
不能恢复已删除的直发。

### ACT-1：阅读动向跨角色串桶

**状态**：`observe`（前端已分桶，待复现观察）
**位置**：后端 activity 路径；前端 `SubFlow.tsx`

后端已确认按 `char_id + uid` 隔离且无角色默认参数。PresenceKit-desktop 已于 2026-07-16 将时间轴改为 `subflow_timeline:{charId}`，旧全局桶一次性迁入当时激活角色并删除。若仍复现，再核对操作时的 `active_character` 与后端请求。

> 验不了：串桶点在桌面仓 `SubFlow.tsx`，不在本仓，无法核验（需跨仓看 PresenceKit-desktop）。

### ACT-2：反坍缩重试未覆盖流式路径

**状态**：`observe`（方案 B 已落地，观察单轮坍缩率）
**位置**：`core/pipeline.py::Pipeline.run_llm_stream()` / `Pipeline._check_stream_collapse()`

`cc-tasks/105` 已裁决并实现方案 B——流式路径不丢弃重试（暂缓前 N token 的方案 A 已封存），
命中句首同质坍缩（S2 同源检测）时只记观测日志（`[anti_collapse] stream_soft_degrade`）+ 写入
下一轮一次性信号，由下一轮 `build_prompt` 注入 `stream_collapse_hint` 层纠偏，详见
`docs/prompt-layers.md` §反坍缩治理 · ACT-2。**观察项**：若上线后单轮内坍缩率（同一条流式回复
内部即出现重复句首，而非跨轮）显著高于非流式路径，需复议启用方案 A。

### F8：管理面板对话 UI 右键历史未实现

**状态**：`post-v0.1`
**位置**：`admin/static/index.html`

不影响主链路。需要时另开管理面体验工单，不在后端技术债清盘中扩张范围。

### DREAM-1：身份稳定性测试仍是弱代理

**状态**：`observe`

人称与依恋关键词只提供最低限度信号；`GET /dream/invariants` 已补跨梦矛盾观测。继续以实际游玩和 identity eval 双轨观察。

### TD-1：`sandbox.py` 兼容层

**状态**：`observe`

`core/data_paths.py` 已承接实现，但大量调用与测试 fixture 仍依赖 `core.sandbox.get_paths()`。当前把它当稳定兼容层，不为命名整洁做大范围替换。

### Brief 28/29 运行观察

**状态**：`observe`

- Brief 136 已收口 QQ/desktop/mobile 的前置路由：快速路径成功后从 Path C schema 排除同名工具，
  快速失败才允许 loop 重试；原“QQ 快速路径同轮重复执行”观察项已关闭。快速白名单仍只允许无参、
  无副作用工具，新增成员前必须重新评估。
- MCP 工具描述和结果是不可信输入；v1 只有截断和来源边界，后续需要时按 web 召回同级做内容隔离。

### Memory Event external relation endpoints

**status:** `open` / `roadmap`

`triggered_by`, `derived_from`, `correction_of`, and `media_of` are written
only when both endpoints already exist in the same reality ledger. Scheduler,
sensor, stimulus, and media references do not yet have a shared typed event
node contract, so the system deliberately does not synthesize IDs or dangling
edges for them. A future implementation needs an explicit read-only reference
node lifecycle plus scoped endpoint validation before these relations can gain
additional production sources.

**2026-07-16 全部拍板关闭**，裁决与理由见 `DESIGN.md` §十一（决策 3–8）。摘要：

- D7：**不回流**（自产内容不固化原则）。
- G4：**最小方案**，全落 `storage.json` history；gift 可触发一次性主动消息（走 ledger）。
- DESIGN-1：**默认只影响态度**，直说需 tag 命中 / 健康告警 / 用户显式问三者之一。
- DESIGN-2：**追认现状三级**（健康可打断 / 情感 QUIET+ledger / 信息可 defer）。
- SC1：**维持冻结**。
- REC1：**observe**，出现实际坏召回样本再动。
- PB1：**并入决策 1**（数据级来源标记原则，Brief 79 模式），召回链复评时执行。

需要写码的两条（G4 最小方案、P2-1）已各自出单落地（Brief 83 / Brief 82），见「本轮已核对关闭」。
其余为纯设计裁决无代码工作。

## Memory Event identity soak (Brief 217)

- `observe`: EventContext now carries the frozen Reality ingress scope through
  the turn sink to ledger evidence provenance. The observer defaults to
  `disabled`; enforcement is intentionally unavailable until the focused S0
  matrix and S1 short soak have accumulated the required restart, duplicate,
  multi-channel, and ledger-unavailable samples. No recall, prompt, ranking,
  Dream/Stage lifecycle, or client protocol consumes this trace.

## Agent Runtime architecture (Briefs 229-233)

Agent Runtime is the same character's durable/specialized 副链 runtime, not a second agent.
Foreground 主链 capability admission remains a permission/confirmation/deployment question.

- `current`: the Reality-only general Task Manager and its metadata-only
  `state.read` observability endpoint are implemented. It provides atomic scoped
  storage, idempotent creation, lease/attempt/TTL/cancel handling, and restart
  recovery to `outcome_unknown` without replay.
- `current`: Brief 231 gives every registered scheduler producer one lifecycle. Proactive candidates
  become autonomy signals, maintenance workers remain silent, and `dream_postcards` is an independent
  scheduled artifact-delivery entry rather than a `dream_exit` alias.
- `current`: Brief 232 provides Reality-only bounded same-character Work Sessions and migrates
  `inner_diary_write`; work context is digested in observation and no work session is an ingress,
  assistant turn, evidence item, or automatic memory fact. A work session is a specialized 副链,
  not a second personality.
- `current`: Brief 233 provides local-only controlled workspace read/list/create/update/delete/undo
  with explicit roots and grants, durable version snapshots, Task receipts, and redacted observation.
- `current`: Brief 234 provides a local-only, workspace-scoped bounded process runner with no shell/network
- `partial`: backend now contains a Reality-only, opt-in browser worker with per-task isolated
  profiles, domain/operation checks, owner confirmation states, pause/cancel/timeout and
  `outcome_unknown` handling, bounded redacted results, and Workspace-only file transfer hooks.
- `open`: Playwright is optional and disabled by default; no desktop/mobile task/result surface or
  production soak is claimed until Brief 239 and an operator-reviewed adapter deployment exist.
- `partial/open` (Brief 239): request fingerprints, one-shot confirmation, redaction, and route
  guards are implemented and covered by backend tests. The local acceptance environment lacks the
  Playwright Python binding, so an actual Chromium fixture and client-side owner bridge remain
  unverified; no completion claim is made.

### KNOW-228: character knowledge client surface

The scoped character knowledge library and admin observability endpoint are
implemented. Desktop/mobile browsing and upload-management UI are intentionally
not added in this brief; they remain `roadmap` and must be specified in the
three-repo interface catalog before client work begins.

### Forced streaming verification

`observe` (2026-09-09): Chat Completions presets support opt-in force_stream for ordinary generation and tool decisions; incomplete calls are rejected. Real gateway reproduction remains pending, so the original empty completion cause is not confirmed. Admin browser verification is incomplete because this session lacks Browser execution tools; alternatives are JS syntax, configuration API and protocol regressions. Responses/Anthropic forced streaming remains roadmap and unsupported combinations are explicitly rejected.

### Mobile typography verification and historical fidelity

`observe` (2026-09-09): reality replies and mobile queue delivery now carry optional inline display_text; Flutter renders hl/big/sm, including reveal and selection. Widget/controller and backend regressions cover live delivery; no physical phone visual verification has been performed. `roadmap`: chat-log history already stores plain text and cannot reconstruct discarded tags after reload; independent Dream/group typography transport is not included in this reality change.

## Brief 242 验收边界（2026-09-10）

- `observe`：设置重整已通过后端 UI/API、桌面类型/构建与浏览器夹具检查；尚未完成真实
  Tauri 原生窗口和手机设备回归。浏览器使用真实静态/React 资源、夹具 API/IPC，不能
  代表真实 provider 连通、生产配置保存或 native bridge 实机结果。设置与协议事实见
  `docs/three-repo-interface-catalog.md` 的 Brief 242 条目。
- `open`（既有）：`tests/test_admin_tools_mcp_ux.py` 的工具说明覆盖检查发现 `reread_image`
  缺中英文语义说明。此次未修改该工具或放宽断言；需独立补工具文案。

## 聊天回合思考读取（2026-09-11）

`current`：GET `/chat/turns/{turn_id}/reasoning` 要求 memory.read，标准 desktop/mobile
profile 可读取已关联的 Reality owner 回合，返回 available/entries（含 parts）。
桌面/手机共享 owner 入口在生成期间关联调用，工具循环子任务同样关联，post-process
前停止采集关联，防止后台思考串入；关联失败不影响回复。旧归档不推测关联。
原 admin-only 全局归档接口不变。无新增生成开关，不修改正文、WS、poll、ack 或 TTL。
`current`：Brief 244 历史接口仅采用 assistant 尾部元数据的 canonical turn_id，
已覆盖用户 ID 不串入、同分钟回合、多段正文、角色隔离、旧日志和正文伪造字段。
桌面已消费历史 ID 并按回合展示入口；无 ID 不推测，不回写旧日志。
手机已消费 chat-log `turn_id` / `media_refs`；思考仍要求明确 turn_id。
`observe`：真实对话后原生桌面重启、单回合单入口、归档读取与空态重试尚未联调；
目前证据为后端隔离回归和桌面既有夹具。
`roadmap`：QQ/主动消息/Dream/Stage 思考关联。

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

`current`（2026-09-12）：维护机已切换 Windows 本地读取服务，真实登录、正文及评论读取通过，无需 Docker；部署及本机兼容构建见 `docs/modules/integrations/xiaohongshu-reader.md`。`observe`：没有开机自启或后端启停联动；异常退出可能遗留浏览器进程，原生聊天入口尚未实测。

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/modules/integrations/xiaohongshu-reader.md。
`current`：本地 Docker 登录及真实分享正文、WebP图片、10条评论样本验证通过；补齐 xhslink.cn 与无扩展名 WebP。`observe`：运行中后端须重启加载本轮代码，原生聊天入口尚未实测。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## IME Tailscale deployment (2026-09-11)

current: Admin Observation home now displays IME reception, device filtering, pagination and collapsed escaped draft content. Independent ime-main sensor token is in ignored secrets.local.yaml (ime_pairing). Receive-only ingress is enabled. Local and Tailscale HTTPS empty batches returned 204. The updated IME permits 100.64.0.0/10; older APKs require an update.

Validation: 10 backend tests passed; Chromium cache-cleared UI verified records, escaped/collapsed content, empty/error states using synthetic API data. IME unit tests and Debug build passed with Android Studio JBR.

observe: Phone installation, pairing, actual drafts and offline retry still require device validation. Desktop/mobile main apps do not consume this inbox; no WS/ack or memory changes.

## Proactive history and inline display (2026-09-11)

current: talk_owner stamps the trigger write envelope; autonomy is conversational. The existing capture/slow pipeline records assistant-only history and trigger-aware memory with existing provenance. No candidate signal is represented as a user message. New trigger event-log blocks have timestamps and the reader handles assistant-only entries and canonical turn_id. The canonical ledger keeps inline display markup separately from sanitized memory text. /chat-log/{date} adds optional assistant_display_text by scope and turn ID; desktop replays it through the existing inline renderer with plain-text fallback. No new store, scope, notification or ack policy.

Validation: 48 related regressions plus 3 focused persistence/reload tests passed; desktop TypeScript and production build passed. observe: native desktop restart/phone rendering has not been tested; mobile optional styled history consumption remains roadmap. Historical stripped styles and previously unrecorded proactive messages cannot be reconstructed.

## Life records v1 backend (2026-09-11)

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. See backend docs/modules/companion/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.

## IME reception visibility (2026-09-11)

current: Navigation explicitly labels IME. The admin-only inbox includes device-filtered, pagination-independent draft/test counts and latest draft update time; no new storage. Existing local non-test drafts confirm reception. Browser cache-cleared verification used real assets and synthetic API data.

roadmap: Character consumption remains disabled/unimplemented. Use short-lived, source-attributed summaries, exclude test and companion-chat duplicates, preserve uncertainty; never equate draft text with sent messages or stable user facts. See docs/modules/companion/ime-ingest.md. Physical phone offline retry remains observe.

### 生活记录真实图片识别与手机校正冲突（2026-09-11）

`open`：真机两张图片已通过 /life-records/sync 落库并返回回执，observability 显示两次识别 failed / ValidationError；一次不提交结果的 recognize 诊断又返回 JSONDecodeError。当前只有异常类型，未能定位具体字段，不能断言模型配置就绪等于识别可用。建议独立提取 schema、未知值/用户校正锁隔离校验和结构化输出解析，记录无输入内容的校验字段路径，修复后用原管理面 retry 验收。

另一次同记录本机修改与识别推进的 revision 冲突，手机保留操作，但目前只提供采用电脑版本，缺保留本机修改的合并入口。手机改为每轮连续补传降低等待窗口，不替代正确的冲突处理。后端总开关已按用户授权开启，其他设置不变；没有改后端识别实现或自动丢弃冲突。见 three-repo-interface-catalog 同日条目。

## Character thinking voice (2026-09-11)

current: Composed first-person voice guidance, stable daily registers, three variants per existing mood; admin toggle and read-only effective preview. See docs/modules/companion/thinking-voice.md.

observe: Native summaries are provider-controlled. Two live synthetic chat calls returned text but no reasoning, so native voice compliance is not verified. No historical rewrite; restarting/reloading the backend is required. Mobile reasoning UI remains roadmap. 77 targeted tests and cache-cleared admin browser verification passed.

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
now forwards when desktop WS is connected). A half-open desktop WS used to
block the shared asyncio loop; desktop send is now 0.5s-bounded and closes
the stalled socket. Restart the running `main.py` to load that timeout.
roadmap: mobile tool chain UI and full unbounded
historical tool receipts. Client evidence: docs/tool-activity-2026-09-12.md in the desktop repository.

## Autonomy XML compatibility and cadence (2026-09-12, partial)
Autonomy opts into existing XML tool encoding in chat_turn; ordinary native-only callers keep
strict FC semantics. Parsed tools remain bounded by the exposed names; private prose never sends.
Existing run.events now retain safe evaluation_error/error_type metadata. No new store or scope.
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 96 evaluations/day,
global proactive gap 45 minutes; daily talk cap 16 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
On-demand screenshots now have desktop and Android implementations; local opt-in and native validation are still required. See docs/modules/companion/screen-observation-2026-09-12.md.

## 按需截图三端接入（2026-09-12，partial）

详见仓库 `docs/modules/companion/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。
