<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/feature-control-surface.md` 第 1058–1273 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/feature-control-surface.md`。类别：现行真相（autonomy 模块包） -->

## Brief 258 memory dossier consolidation

`config.yaml:memory_consolidation` is the backend authority. It is default-off.
The admin page writes it through `PATCH /settings/memory-consolidation` (`admin`)
and can start, stop, pause, resume, revoke, or explicitly resolve unverified
scope outcomes through `POST /memory-consolidation/control` (`admin`). Revocation
increments `grant_revision`, disables new work, and causes any in-flight patch to
fail its commit-time authority check.

`GET /observability/memory-consolidation` (`state.read`) reports
configured/effective state, blocking reason, night window, limits and remaining
daily budgets, backoff, current batch, checkpoint, backlog, status counts and
hashed run/task/session identifiers. With `uid + char_id` it adds one Reality
scope; without them it returns only global state. Dossier text, evidence and
revision detail are excluded and require `memory.read` through
`GET /memory/dossiers*`.

The controls are backend-admin only. Desktop and mobile have no duplicated
switch, permission, protocol field, queue, acknowledgement or TTL change.

## Brief 259 history reconciliation

The read-only inventory is exposed at
`GET /observability/memory-history-inventory` (`state.read`). A persisted,
content-free store-level manifest and status ledger are created with
`POST /memory-history-reconciliation/manifest` and read through
`GET /observability/memory-history-reconciliation`. Creating a manifest also
seeds the scoped dossier `source_items` table with one pending receipt per
stable source identity; it never copies source prose. Status reports both
store-level counts and `source_item_counts`. Bounded claims mark a stably
ordered slice `running` with a recoverable lease; related dossiers are looked
up by evidence ID, not title. Bounded item receipts and processing reasons are
read with `GET /memory/history-source-items`
(`memory.read`). Admin pause/resume/dry-run uses
`POST /memory-history-reconciliation/control`; `action=calibrate` runs an
isolated same-character side-chain sample (latency, estimated tokens, retry
rate, structural quality flags, rate band with headroom) and freezes the
first-night priority range. It does not apply patches, enable the scheduler, or
admit production first-night. `action=freeze` pins the
manifest revision and that frozen range before apply, and `action=apply` additionally
requires a server-side verified offline snapshot path and a bounded batch size.
`action=admit` freezes production-admission artifacts: go-live date, timezone,
first-night manifest revision, range totals, character grant, preset,
call/token/cost hard budgets, morning stop, and verified-snapshot restore
strategy. It records 258 B–E, recovery drill, and spot-check as preconditions
and never enables the scheduler. Isolated calibration freeze is not admission.
`action=run` is the explicit first-night runner: it additionally requires the
frozen manifest revision, a verified snapshot, a matching admission record, and
a stop deadline no later than the admitted morning cutoff, then returns a
metadata-only closeout report. Dossier passes go through
`run_operator_pass`, which bypasses only scheduler enablement and the night
window; it never flips `memory_consolidation.enabled` or sends a conversation
message. A later claimed attempt reopens a failed work session for the same
task, and the maintenance request keeps a user turn. After a terminal failed
first-night task, a later operator pass opens a new claimable task; leftover
dossier backlog is not treated as understood. Conservation checks after each batch stop that batch on count/revision
regression while leaving other scopes untouched. Status exposes `last_closeout`
and combinable `source_item_outcomes`; excluded/deferred are never treated as
understood. It is never invoked by the scheduler automatically. The apply path
is default-off at the operational level and is not a production rollout switch.

The current adapter applies the existing event-log migration in bounded
batches. When `consolidate=true` (the admin apply default), it then admits one
same-scope dossier pass through the existing `memory.consolidation` capability,
pinned to the configured cheap `便宜小模型grok-see` preset. Other historical
derived historical stores may be closed only as `evidence_only` when the
provider is unavailable; this is not semantic calibration or an active dossier
conclusion. The verified offline snapshot and recovery drill are recorded
outside this control surface. Isolated calibration may freeze a first-night
range from inventory; that freeze is not production admission. Production
admission may freeze go-live artifacts after 258 B–E, recovery, and
spot-check; it still does not run first-night. Isolated tests now cover the
operator-pass bypass, conservation stop, incremental watermark and closeout
denominator. No production snapshot, first-night apply, or morning closeout
has been performed in this slice.

When the configured provider is unavailable, admin may explicitly use
`action=evidence_only` with a non-empty `reason`. This closes only the
processing receipt as `evidence_only`; it creates no dossier fact or inference
and does not alter source evidence. Provider timeout remains observable in the
consolidation task and work-session status.
# HDS 本地心率接收

`GET/PUT /settings/hds-local`（`admin`）由调度器管理页读写本机 `config.yaml`
中的 `enabled`、`port`、`source_mode`、`interface`、`allowed_subnets`。
默认关闭；自动模式按选中网卡实时发现地址和网段，不保存当前 IP。
开关启用或端口变更需要重启后端；来源网段变化即时生效。独立 HTTP 接收端口不走代理；
`GET /watch/hds-local`（`state.read`）只读显示留存样本和最近接收状态。
此功能不提供桌面或手机设置入口。
实机 HDS 普通 IP 输入只填当前网卡 IP（不含协议、端口和斜线），关闭 Advanced IP entry；
该模式使用默认 3476 端口。接收端会确认并忽略非心率的 motion/calories 报文，
仅留存 `heartRate:<bpm>` 样本。

## 工单 S2 StatePacket 影子模式

`state_composer.shadow`（`enabled` 默认 false，`uids` / `char_ids` 灰度名单，语义同
`event_shadow_recall`）在 `build_prompt()` 之后记录每轮各 prompt 层的来源、authority、
字符数、reason 与 item id，写入 recall_trace 同级的 `state_packet/{date}.jsonl`。
关闭时不计算；不改变 prompt。观测：`GET /observability/state-packet`（`state.read`）。

## 工单 S3 Dossier 解释权收拢

`memory_dossiers.prompt_injection`（默认 true）：false 时 `6b_memory_dossiers` 不注入且不触发
对 episodic / event_search 的抑制；dossier 工具与夜间 worker 不受影响。
`memory_dossiers.suppression`（`global` 默认 | `overlap`）：`global` 为 dossier 有文本即整体清空旧召回
（现状）；`overlap` 只移除与本轮 dossier 引用证据（event id）有交集的 episodic 项。event_search 命中拿不到
event id 时整体抑制并在 recall_trace `dossier_suppression.suppression_fallback` 标记。观测：
`GET /observe/recall/{uid}` 的 `dossier_suppression`（mode / removed_episode_ids / removed_event_ids / kept_count）。

## 工单 S 系列开关接入管理面（状态权威）

`GET/PUT /settings/state-authority`（`admin` scope，热生效，写 config.yaml 后 `reload_config()`）统一管理：
`state_composer.shadow`（enabled / uids / char_ids，观察用，默认关）、`memory_dossiers.suppression`（`global|overlap`，默认 global）、
`memory_dossiers.prompt_injection`（默认 true）、`hidden_state.confidence_gating`（默认 false）与 `hidden_state.min_confidence`（0~1，默认 0.3；
confidence 是估计的可信度而非强度）、`recall.semantic_min_similarity`（0~1，默认 0 = 不过滤，页面放“高级设置”）。取值非法返回 422。
页面位置：管理面「运行配置」页“状态权威与记忆解释开关”卡片。所有默认值保持现状，关闭/恢复默认即回到现状。
上方 S2 / S3 / S5b 小节中“无管理面开关”的描述以本节为准。

小红书续读工具已接入同一控制面，具体统计、缓存、限额及远端分页边界见 [续读合同](../../contracts/xiaohongshu-continuation.md)。


271：管理面新增「消息分发与客户端设置」，集中客户端开关、QQ/微信连接与手机唤醒。`GET/PUT /settings/clients`（admin）热更新桌面/手机入口与投递开关，缺省开启，关闭不删除队列；QQ 开关及 host/port 保存后热启停 / 重连，返回实际连接状态，standalone 仍阻断。不改变客户端协议；真实设备投递验收仍为 observe。详见 [客户端分发设置](../channels/client-distribution-settings.md)。

<!-- qzone-272-control-surface -->
QQ 空间控制：消息分发与客户端设置 → QQ 空间卡片，`GET/PUT /settings/qzone`（admin）热更新启用、写操作、桥地址、write-only Token、预期账号与角色白名单；默认关，关闭只停止空间能力。`POST /settings/qzone/probe` 只读验登录，`login-cookie` / `sync-napcat-cookie` 更新桥登录；`GET /observability/qzone`（state.read）返回脱敏进程计数与最后状态。没有新增桌面/手机设置；见 [qzone-integration.md](../integrations/qzone-integration.md)。

<!-- qzone-273-control-surface -->
273：同一卡片新增事件开关（默认关）、关注 QQ（空默认主用户 QQ）、收到回复（默认开，依赖事件总开关）、轮询间隔（默认 120 秒，60–3600）、自主评论/回复/点赞（默认关，依赖写总开关）。关闭回到按需工具，不触发主动机会；首次/换来源只建基线，热更新撤销旧候选。`GET /observability/qzone` 增加活动角色持久事件元数据；管理面显示有效关注、扫描状态、入队与去重。自主工具沿原 autonomy 矩阵显式禁用优先，不开放自主发布/删除。完整边界见 [空间事件](../integrations/qzone-integration.md#273空间事件--主动机会)。
<!-- minecraft-274-control-surface -->
275：Minecraft 共玩增加 `reaction_enabled` 默认false、每会话120次、间隔5秒；同页快速模型选择与模型路由页 `minecraft_reaction` 共用生效profile。接口严格校验预设与profile，不另存游戏模型；修改路由关闭会话。靠近/持续陪伴/跟随保护从管理页显式开启，保护需 `allow_defend`。
274 D：`allow_mining` 默认 false，管理面热更新并撤销旧会话。`collect_iron` 参数 count/radius 均为 1–8 整数，最多120秒，限定当前会话的可见铁矿；不探索地下、不跨重启恢复。观测提供采集阶段、数量、回执与最近模型延迟，尚需真实采集验收。
274：管理面“Minecraft 共玩”通过 `GET/PUT /settings/minecraft`（admin）热更新总开关、
Docker 桥地址、游戏连接、owner UUID、拾取/PVE 权限及模型预算。默认关闭，拾取与防守默认关；
关闭停止活动连接，普通聊天不变。任何配置变化撤销当前会话，需显式重新开始。
`GET /observability/minecraft`（state.read）提供无聊天/坐标/账号内容的状态和动作回执；
`/activity/minecraft/*`（activity）提供显式会话、手动指令与活动内聊天。
凭据通过 ignored 本地文件注入，不回显；无桌面/手机设置入口，见 [Minecraft Activity](../activities/minecraft-activity.md)。

Minecraft建造：`minecraft.allow_building=false`，`GET/PUT /settings/minecraft`（admin）热更新并撤销会话；共玩页提供5×5小屋材料、显式整数坐标和停止按钮，80块用户材料，不拆块/续建。动作接口activity scope，只读回执placed/total由state.read观测。不涉及桌面/手机设置。

276：消息分发与客户端设置 → QQ 回复范围。`GET/PUT /settings/feature-flags`（admin）的 `qq_group` / `qq_other_users` 对应 `qq.group_enabled` / `qq.allow_other_users`，均默认 false、逐消息热读。关闭在解析及队列消费前拒绝输入，阻止状态、媒体和模型处理；群聊不受其他用户私聊开关控制。effective_state 返回 disabled / standalone-blocked / qq-disabled / enabled；enabled 仅表示配置准入，连接实际状态仍看 QQ 通道观测。QQ 总开关已由 startup supervisor 热启停，关闭同时撤销旧代回合投递。无桌面/手机协议变化。

QQ 群聊和其他用户私聊仅开放外部文本回复。两个开关均不授予私人工具、主用户历史或勿扰控制权。旧关系表中 default.agent_control 即使为 true，也不向其他用户授予设备控制。主用户保留既有权限与显式拒绝，其他身份的单独授权不改变 QQ 外部文本入口的限制。

263 A/B：模型连接与分工的 preset 协议新增 `systemone`，原生 Jev 当前可选 sensor_judge / detect_emotion / minecraft_reaction / ime_judge。API preset CRUD、profile CRUD、默认 preset 与运行时均校验兼容性；失败兜底只允许文本。profile 编辑显示实际协议与未配兜底失败语义提示；IME 还说明该文本预设用于通过后的开放文案，缺预设不入队，effective 返回 open_fields/open_fields_preset。连通性测试改用具名 choice，不做聊天 ping。`GET /observability/decisions`（state.read）显示无正文的近期原生判断，持久尝试复用既有 API 账本。无新的桌面/手机设置和接口。

263 C：probe 可选原生 Jev；管理面说明文本预设承担开放补参及不兼容 schema 的完整探针，未配文本不暗中选主模型。有效状态同样返回 open_fields/open_fields_preset。MCP relay 和 Path C 不切原生。

263 D：模型路由新增 letter_eval 与 invariants_relation 行（后者未映射沿用 summary），并允许 scenario_reconcile 原生 choice。各行 effective protocol 与失败文本兜底复用既有状态；信件正文、梦境观察提取与主回复仍是文本用途。未引入跨客户端字段。

## 文档笔记（281）

`read_document_notes` / `write_document_note` 复用既有工具开关与 capability 授权，后端 owner 私聊闸门和冻结角色作用域生效；无新配置。现有 `/observability/character-library`（state.read）增加每文档自动概要条数及角色笔记条数，不输出内容。桌面和手机无新设置字段，通过原工具链使用；详见 [document-reading.md](../agent-runtime/document-reading.md)。

### Temporary admin copy editing

The admin toolbar provides temporary text overrides and sidebar ordering, persisted in browser local storage. Export the edits before removing the editor so approved copy can be applied to source. These overrides do not change backend settings or API data. Global effective state is shown under system status; experimental observations group arbitration and spending intentions. Generation debugging is grouped under prompt inspection. User pronoun preferences are edited on the character page.

Approved operator text lives in `admin-copy.js`; it remains independent of the temporary editor. The current sidebar order is stored in the shell. New UI places tool presets/exposure and detailed tool configuration under Feature switches; only the feature-switch list edits global execution switches, while the tool table shows that state read-only. Conversation settings and service configuration are folded into Character behavior. Image recognition records live under Memory index; runtime signals and API compatibility live under Access credentials. Page introduction/related-navigation panels are removed.

The temporary editor additionally persists card order within each existing parent container. Drag a card heading after enabling editing; collapse buttons remain operational. Export includes `cards` alongside `text` and `order`. Stable module keys preserve order across fragment reloads; existing IDs, fields and save handlers move intact. Removing the editor requires retaining the approved copy projection and applying any newly exported card order to source.

Image records are written to the sandbox-managed runtime ledger (the admin visual-trace page and its `GET /perception/visual-trace` endpoint were removed 2026-12-10, work order C; the recording interface remains). VLM, OCR, chat uploads and cached reuse, image rereads, life-record recognition, camera/video calls, screen observation, phone automation, coplay fallback, Xiaohongshu image analysis and admin connection tests report actual results. Each row identifies source/model and result or failure state; sensitive observations and confirmation-stopped phone output omit content. Neither images nor request credentials are recorded. Rows cap result text at 12000 characters (explicit `truncated`), keep 30 days, and compact the log around a 16 MiB bound. These diagnostic results never feed prompt or long-term memory by this ledger. Existing recognition permissions, routes, camera loopback restriction and all lifecycle controls stay in effect; recording does not initiate any extra recognition call.


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。该段是284的表达基线；2026-10-25新增事件评价热开关、内在投影与观测，当前合同见 [affective-engine.md](../companion/affective-engine.md)。随机活动与成长等级控制仍不恢复。

QQ 发送模式：消息分发与客户端设置 → QQ 回复范围，qq.outbound_mode 默认 reply_only，admin PUT /settings/clients 的 qq_outbound_mode 可选 reply_only/muted/all；返回 outbound_mode、broadcast_enabled。all 恢复旧广播，muted 停止 QQ 消息而保留空间。空间同卡片新增 request_interval_seconds（默认3，1–60）、write_interval_seconds（默认60，10–3600），poll_interval_seconds 默认改600，现有显式值保留。GET /observability/qzone 的 pacing 返回进程内剩余冷却/退避及计数；无关闭节流选项，关闭空间仍回到无空间请求。

管理面「消息分发与客户端设置 → QQ · 空间说说与互动」的“自动扫描关注用户空间”控制 events_enabled。关闭停止周期扫描和空间事件候选；qzone_get_feeds/posts/comments 的自主按需读取不依赖该开关，仍需总开关、owner/角色授权、工具许可及主动性准入。只读模式关闭 write_enabled 与 autonomy_interactions_enabled，不改变桌面/手机协议。
# 288 日记源角色归属

后端日记源 `/settings/diary` 以 char_id 为键保存于 diary.by_character，管理页固定加载角色后保存并热重载。新角色没有源时只读自己的日记目录，旧全局 obsidian_path 不自动继承；旧值保留供人工归属。Obsidian 日记同步（桌面推式镜像）已于 2026-12-10 删除（工单 G）：角色改经本地文件 Agent 按需读取本地文件，日记读取工具只走本地 obsidian_path 直读。

## 框架提示词语言（291）

管理面登录后的语言菜单同时管理 `prompt_language: zh|en`（默认zh；切回zh恢复原中文框架）。`GET /settings/prompt-language`（persona）返回 language/effective_language/default；`POST`（admin）严格校验并原子保存、热重载。前端先保存后切换，失败恢复旧显示并报错；登录以服务端为准。所有后端聊天/主动链共享，桌面和手机没有独立设置。角色卡、历史及原始资料不翻译，不强制回复语言。详见 [prompt-language.md](../prompt/prompt-language.md)。

292补齐陪玩与视觉辅助模型模板及工具结果失败提示，沿用同一设置，不增开关；视觉caption仍按既有合同输出中文，STT纯词表保持用户原文。既有游戏日志不重写，数据/权限/JSON枚举与路由不变。

## 事件情绪引擎（2026-10-25）

affective_engine.enabled 默认 true；管理面通用高级功能开关热保存，enabled / expression-only 表示实际消费模式。关闭恢复仅明确表达余韵，不删除事件。GET /mood/state（state.read）新增省略证据正文的 affect / 资格 / 状态；GET /mood/events（memory.read）返回有界来源与重评。Prompt 实际注入另查观测。模型沿 detect_emotion 路由发送后运行，旧单标签检测器已删除，硬件爱意探针仍复用路由。新控件与事件卡已接入「情绪·花园」，客户端无新的心理开关或状态写入者。完整合同见 [affective-engine.md](../companion/affective-engine.md)。

## 294 生图配置与提示词约束
管理面「模型连接与分工 → 图像生成」独立于 VLM/OCR。GET/PUT/DELETE `/image-gen-presets` 预设接口保留；新增 POST `/image-gen-presets/discover` 查询模型目录（目录可混有文本模型，允许手填），POST `/image-gen-presets/presets/{name}/test` 真实生成单图并丢弃图片（可能计费，不写聊天/记忆），PUT `/image-gen-presets/default-preset` 设置默认连接。全部 admin scope；密钥不回显，变更地址须重新提供密钥；全局默认仅在该角色可见连接中生效。
PUT `/image-gen-presets/prompt-constraints` 保存 `{selected, custom, presets}`。selected 为空不附加，`__custom__` 用手写内容，否则选命名预设；最多50项，每项4000字符。实际文生图与参考图编辑均在画面描述后附加当前用户约束，extra_params 不能覆盖 prompt。默认不附加；用户可随时选择、改写、另存或停用。
角色 asset-bindings.image_gen 为 list[str] 或 null：null 继承全局，[] 禁止生图，非空列表为白名单；角色调用时可选连接。配置完成不代表可调用：仍需启用生图总闸、角色允许 media 工具且使用 Path C function calling。真实服务费用/效果与实际设备仍需验收。

## 295 Runware与管理面登录
生图预设 provider_kind 新增 runware，使用用户配置的 Runware Native Models API（官方URL https://api.runware.ai/v1），POST任务数组。模型目录调用modelSearch，可填写搜索词并返回最多100条AIR ID，has_more表示仍有后续项；用户仍可手填模型。文生图/参考图分别用imageInference与inputs.seedImage，服务返回base64 PNG后沿原产物链交付；单次1图，沿用用户已选prompt约束。同步120秒预算，超时不自动重复付费请求，原OpenAI Images适配保留。密钥仅在私有配置，不回显上游错误正文。
管理登录改用/auth/whoami确认admin scope；10秒鉴权超时，自动/手动登录按代际隔离，后者取消前者。语言和首次配置检查最多8秒后台执行，不阻塞已通过鉴权的用户。401、权限不足、网络超时和HTTP错误分别展示。主题在head同步恢复，body挂载时继承首屏主题；公共管理静态资源gzip压缩，带版本号资源immutable缓存，HTML与无版本资源仍revalidate，API/WS/SSE不进入此压缩层。

## 296 高质量生图与低成本测试
生图预设新增 test_model、test_extra_params，仅用于管理面测试；配置后测试接口返回 configured_model/tested_model/same_model。低成本连接测试不代表高级模型生成已验证。角色只从已公开且白名单允许的模型中选型。管理面测试去除浏览器原生confirm依赖，按钮/行内反馈显示进度、成功或错误；模型目录显示可见选择框，仍允许手填，目录25秒、测试140秒前端预算。
provider_kind 新增 venice。Base URL为 https://api.venice.ai/api/v1，原生POST /image/generate，GET /models?type=image；填写完整/image/generate时保存为根地址。此适配暂不开放参考图。Runware高级编辑模型可在extra_params设置reference_input=referenceImages（适配器消费，不透传此选项）；扩散模型仍用seedImage。

角色侧 `generate_image` 的可选 `preset` 枚举仅包含公开、已配置且角色获准使用的连接名。没有符合条件的连接时不提供工具定义。省略参数时沿用当前默认选择。指定无效连接时返回可用连接提示，且不自动改用另一付费连接。

## 302 CU-05 Windows Computer Use 视觉定位

管理员通过「多模态管理 → 图像用途 → Computer Use · Windows 视觉定位」或 `PUT /image-presets/routes` 修改 `image_presets.routes.computer_use`。默认空值，关闭后仅使用 UI Automation。`GET /image-presets` 显示 `ready`、`transport_mode` 和 `blocking_reason`；`GET /computer-use/status` 另显示会话视觉状态及最近一次云端请求的结果、时延与尺寸。云端路由就绪后，桌面仍需在开启每次会话时勾选授权。

「看屏幕与操作电脑」通过 `PUT /computer-use/vision/settings`（`admin`）热更新 `computer_use.local_vision_timeout_s`（默认 18，范围 1–18 秒）和 `computer_use.cloud_vision_timeout_s`（默认 25，范围 1–25 秒）。修改对下一次步骤分发生效，状态端点显示当前有效值。总闸关闭即撤销会话；UIA 会话无须勾选云端截图。

## 301 CU-04 Windows Computer Use 授权与状态

`computer_use.enabled` 默认 `false`，管理面「看屏幕与操作电脑」通过 `PUT /settings/feature-flags` 热更新。有效状态为 `disabled`、`no-active-device` 或 `ready`。关闭后撤销桌面执行租约，普通聊天照常。桌面「偏好 → 系统设置」提供本机授权开关，开启后由角色选择窗口。授权无固定倒计时，关闭、紧急停止、锁屏或失去后端连接都会结束本机授权。主人现实私聊可通过普通探针或工具循环调用，继承 `desktop` 类别和角色权限。

管理面状态卡通过 `GET /computer-use/status` 展示授权范围、模型路由、当前或最近任务、动作数、平均步时延和最后错误。状态不含用户目标、输入内容、UIA 文本或截图。

QQ 外部收件的只读状态由管理员 GET /settings/clients 的 qq_social 返回。逐群显示来源、配置、绑定、最近交付和可见范围，未注册返回空列表。只收不发需要适配器已获接收许可，muted 表示停止连接。在同页「会话接入」以严格 admin 权限 GET/PUT /settings/social/qq，写入 qq.social 下当前角色的 entries、routes 和 revision。角色或修订已变化返回 409。按账号、群或指定好友分别选只收、模拟、正式发送。群可选普通文本或点名、只回点名或延续对话或自然接话、关注对象及委托摘要。按当前角色单独选阅读决策、文本摘要和发言的 Routing Profiles，对应 intent、summary、chat，留空跟随角色。页面展示生效预设和模型、登录不匹配、停发或未启用等原因。

QQ · 回复范围内的停发按钮只暂停当前 OneBot 账号发信，接收和全局模式保持原状。管理权限 GET /settings/clients 返回 qq_guard 的范围、原因、拒绝次数和各投递状态计数。POST /settings/clients/qq-guard 需当前账号及 pause 或 resume，恢复需显式 verified，账号变更拒绝旧请求。状态保存在账号运行库，跨重启即时生效。账号风险与手动停发需核实，已知恢复时间的限流按平台时间恢复，未给出时间的限流待核实。单次拒绝、结果未知、重复和额度不足按目标显示最近原因及时间，和当前停发分开。

「消息分发与客户端设置 → QQ · 回复范围」通过 GET/PUT /settings/clients 读取和保存 qq_limits、qq_profile。qq.limits 默认 {}，owner、guest、group、groups 分别控制主用户、每位外部联系人、每群和全部群的滚动一分钟发送次数。每次发送请求计一次，群同时适用两项。正整数生效，清空字段并保存即取消对应额度。qq.public_profiles 默认 {}，按当前角色保存 traits、style、interests、stance。旧 QQ 群和外部联系人生成时只带角色名称和填写的公开资料，切换角色后旧编辑请求返回 409。保存后热加载，停用或未连接时只保存配置，不授予渠道权限。

## 社交与决策回放

管理面「消息分发与客户端设置 → 社交与决策回放」使用严格 admin 权限的 GET/POST /settings/social。只列当前角色已注册的适配器。无注册时不创建群、不连接平台。群与人物代号在服务重启后变化，写入校验服务端代号和版本。显示保留期内仍有效的本地计数与动作，随来源清除，耗时为本地秒数，开销按实际摘要调用计数。查看不触发阅读或模型。摘要需专用路由、群授权、来源许可。

逐群限制样例为 `{"action":"settings","room":"<当前响应中的 id>","settings":{"receiving":true,"simulation":true,"summaries":true,"hours":168}}`。前三项为布尔值，默认允许适配器按原授权工作。关闭收件同时禁止阅读与回复，关闭模拟只收紧模拟出口，关闭摘要不禁原文。调整立即使旧菜单、草稿和在途结果失效，重新授权仍受限制。hours 为正整数或 null，留空不设置到期时间。保留旧配置，缩短会立即清理超期原文及随缓存的判断。不会复活已删除的数据。限制与回放随角色收件库备份。删除本群或遗忘指定人在群内的收件会级联移除来源判断、衍生经历及关联场景，保留防重放、拒绝联系与独立身份关联。解除关联另行操作。更正称呼只适用获准场所，不扩权。

QQ 显示实际收件范围、发送方式及暂停原因。Gmail 仅在已注册且绑定有效时统计本地未读与待办。空间写入还需在空间设置查看有效账号、实际扫描与互动权限和桥状态。论坛未排期。OneBot 正式出口沿用账号保护，桌面和手机接口不变。

### Telegram 文本群

`core.social_telegram.Telegram` 使用「消息分发与客户端设置 → 社交」里的 Bot Token 和逐群配置，独立于 QQ。getMe 确认身份，getChatMember 和 getChat 核对群权限。普通文本取决于订阅、管理员身份及隐私模式。群号为负数，话题编号留空表示全部，例如 7,8 表示仅这两个话题。可指定主用户 Telegram ID。getUpdates 保存后才推进游标。正式回复只走 sendMessage，保留原消息和话题，话题关闭、平台限流或断线不改发其他场所。刷新可见当前登录、权限、状态和缺口。与其他轮询或 Webhook 冲突需处理接收冲突。密钥留空保留，停用后可清除。

### 外部社交渠道

管理员 GET/PUT /settings/social/external/{gmail|zone|telegram} 使用当前 character、该渠道 revision 和 settings。默认未启用。保存即按渠道热更新，启用需要调度主用户及当前角色。示例为 zone 的 settings = {"enabled":true,"memory":true,"like":false,"comment":false}。角色私有配置在 auth/social 下，不进入通用配置、前端导出和常规备份。密钥只写不回显。停用不清历史，移除角色前应在面板停用渠道并清空密钥，角色目录以外的私有配置独立保留。社交库沿原备份，space_sources 仅保存动态、受众的散列索引，随来源清除。笔友片段位置跟随邮箱原账本。

- 「邮件连接 → 角色 Gmail 邮箱」配置阅读、摘要、记忆、人工地址、起草和回信。需要原有 OAuth 及同步，回信同时需要写权限、草稿许可与核实的直接人工来信。界面显示读取、回信能力、草稿及确认回信数。关闭恢复旧提醒。
- 「QQ · 空间说说与互动」配置选择性阅读、记忆、点赞、评论。先保存空间账号、扫描、关注及授权角色，写操作还需原有写入和自主互动许可。桥状态与本地授权分别显示。关闭恢复原空间事件路径。
- 「社交」保留各场所人物来源，可手动关联、拆分及拒联，不跨渠道重发。模型沿用角色的社交决策、摘要和回复路由。

更新去重按角色库中的 bot 和 update_id 持久化七天，入库事务完成才确认。tg_sessions 保存会话代次与限流截止时间，tg_closed 保存迁群和话题边界，随收件库备份和删除。只处理 message 与 edited_message，撤回、补拉历史和已读回执不可用。回复在本地按原聊天、话题和原消息构造，失去目标拒绝降级。响应缺失按未知终止，429 按 retry_after 暂停，不重发。断开和替换会话不转移草稿。未注册公网 webhook 或生产密钥。

### QQ 主动社交

逐群开启「允许在此群主动开话题」，逐人开启「允许主动私聊此人」。需全局 all 和对应会话发送权限，保存不自动切换全局模式。角色可以自行选择以本场合已读经历或已展示摘要为线索发起交流。主动关闭、拒绝联系、账号暂停、权限撤销和来源失效在发送前复查。直接回复失效不转主动补发。原 social_initiative_cycle 保留隔离回放。

群内参与判断使用已打开的同话题原文。生成回复时按时间顺序提供可引用的内容，reply_index 从零起标明本次回应的消息，和实际投递目标对应。speaker 仅用于区分这份材料中的同名发言者，跨批次身份仍以渠道核实结果为准。等待后读到别人补充的答复也可纳入材料。社交入口按原快照有效期复用，打开其他群不会挤掉仍有效的入口。

### 社交与决策回放 · 人物、缓存及经历

在「消息分发与客户端设置 → 社交与决策回放」展开 OneBot 会话。未读、关注未读、角色主动沉默、失去回复资格、投递失败、未知与平台确认分别展示。无可见场所时先去同页 QQ 回复范围检查桥账号、角色和订阅。关注名单和三个模型路由仍在会话接入设置，当前状态以实际登录和授权为准。

管理接口 POST /settings/social 的 settings 可选字段 memory 取 cache（随原文）、durable（新选择长期保留概述）、off（清除且停记经历）。切回 cache 清理没有原文的长期概述。diary 和 share 默认关闭，分别允许选择为本地日记候选、向已确认本人延续其公开群话题。关闭时移除相应标记，不为之前的资料补授权。私聊不能反向共享。保留时长仅针对原文，长期概述在原文到期后仍可单独撤销。不设置期限可能增加磁盘占用。设置写入社交数据库，重新接入后使用。撤销、删除、缩短不能通过切回旧值还原。

人物列表显示本会话使用过的称呼、特别关注、关系证据和已确认关联。可以更正称呼、关联或拆分、拒绝或恢复联系、撤销印象或经历、按人遗忘或清空。拒绝只影响对相应身份的联系，不改全局 QQ 发送方式。脱敏记录不显示原文或模型草稿。回放查看不会替角色阅读或改变关系。修改后重建服务视图，旧候选失效。
