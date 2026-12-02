<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 267–445 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

## 固定会话 scope（T4 更新：三仓代码 current，设备验收 open）

`current`：`GET /auth/whoami` 广告 `capabilities.session_scope=v1`；`POST /v1/sessions`
按 chat token、服务端 owner 与角色资产签发 24 小时进程内 grant。带
`X-Presence-Session` 的 desktop/mobile chat、upload、wake、media、chat-log/calendar 与
reasoning 全部复用冻结 owner/char；当前无 header 返回 422 `session_scope_required`。
`request_id` 有 30 分钟有界 receipt；同 payload 重放、冲突、in-flight 和 unknown-result
不与 `msg_id`/`turn_id` 混用。WS start/canonical/segments 与 mobile envelope 透传关联字段。
这条 30 分钟约束指手机及通用 Session request 路径；桌面正式客户端以
`X-Presence-Chat-Request: dc-...` 复用持久 owner-turn receipt（caller + owner/char/reality），
新请求 24 小时准入，且每次仍要求有效 Session。
观测：`GET /observability/session-scope`（state.read，无正文/凭据）。provider fixture：
`tests/protocol_fixtures/v1/session_scope.json`。
手机 chat/upload 失败气泡保留同一 `request_id`；手动重试、会话重绑与 completed
receipt 回放都复用该 ID，不另 mint。手机端消息状态 sending → sent / uncertain / failed（M3）：
无 HTTP 状态的超时/断网、`in_flight`、unknown-result 标 `uncertain`（显示「确认中」、无重试钮），
仅服务端明确 4xx/5xx 标 `failed`；`uncertain` 超过窗口（默认 5 分钟）仍未对上才转 `failed`。
对账键是 `request_id`：`/mobile/poll` item 带 `request_id`（已有），手机端读取后清除对应本地消息
状态；历史条目若带 `request_id`（可选，后端暂未提供，缺失时按文本+时钟/turn_id 对账）同理。
响应缺 `turn_id` 不再算失败；不再有「最近一条」兜底标记。`/mobile/chat`、`/upload/ingest`
对同 session 同 `request_id` 已幂等（completed 回放、in-flight 202、payload 冲突 409），
retained receipt 阻止重复执行，但不提供跨进程 exactly-once。桌面消费者已接入；真实重连/后台/撤权联调仍 `open`。
固定 SHA matrix 仅对实际运行的组合有效，最终组合未验收时保持 `not_verified`。手机 `seq` 仍是 owner 共享游标，不能按角色
跳过后推进 ack。
Dream settings 归属为 per-character：`GET/PATCH /dream/settings` 读写当前角色树，
旧 uid-only 文件仅冻结历史默认角色可读。观测：`GET /observability/dream-settings`
（state.read，无正文）。桌面/手机消费者无新设置 UI，相关场景回归 open。

## 跨来源消息身份（2026-09-17）

`current`：`record_assistant_turn` 优先用 persisted `turn_id` 作传输 `msg_id`；无 turn_id 时 mint
不透明 transport id，不依赖 desktop WS。mobile queue 的 `id`/`turn_id` 与该 correlator 对齐。
`GET /chat-log/{date}` 可投影 `media_refs`（kind/filename/sha256/availability），不把磁盘路径当 URL。
`GET /observability/chat-identity`（state.read）只返回覆盖率。管理面观测页消费该端点，不展示正文。
桌面本轮无需改代码：流式 `_stream_msg_id` 可不同于 persisted `turn_id`；思考仍用 turn_id。
手机消费 HTTP `msg_id`/`turn_id`、chat-log 身份与 media_refs；有身份时不再猜正文；reasoning 不用
msg_id 代替 turn_id；Dream 仍为 session-local。旧无 footer 日志不伪造身份。
`observe`：真机跨端同文同分钟、附件对账与覆盖率卡片硬刷新。

## 聊天媒体读取与缓存生命周期（2026-09-17）

`current`：媒体身份为 sha256。`GET /chat/media/{sha256}`（chat）按 owner+活跃角色读取仍可恢复的原图/原文件；410 表示不可恢复，不承诺已删数据。inbox 7 天 / image_cache 30 天或 500 条仍执行，但事件 `media_refs` 与资料库 raw blob 仍引用时跳过。`POST /upload/ingest` 只回 `media_refs`，不再回 `stored_path(s)`。`GET /observability/chat-media`（state.read）只计引用与保留策略。管理面观测页消费该端点，不塞进手机能力页。
手机消费 canonical 引用：有本机附件优先预览；否则鉴权下载；失败或缺图占位。未同步/冲突生活记录图不走该 GC。旧无 sha256 记录不能恢复。
`observe`：换设备、重装、权限失效与容量上限真机验收。桌面本轮无需施工：类型里的 `stored_path` 已不被后端返回。

## Chat Completions 工具续轮白名单（2026-09-15）

current：后端 Chat Completions 工具续轮只发送协议允许字段；管理面沿用 API 账本
`error_category`。桌面/手机无新设置、REST/WS/IPC、scope、ack 或 TTL 变更。
observe：续轮白名单实网已通；memory 整包曾因 forget_episodic 的 required-only anyOf
被中转拒绝，已在 registry 与协议出口剥离，需重启后再点一次真实饮食记录查询。

## 现实来源边界（2026-09-13）

current：1.5 不再否定其他来源或复制桌面数据；3.9 保留原 3/5 分钟闸，观测标为 fresh。
管理面复用 Prompt 检视，桌面 sensor/realtime 与手机聊天入口不变，无新设置或落盘物。
observe：实际桌面活动与用户自述同轮的模型表现待运行服务加载后验证。

## 主聊天角色定位（2026-09-13）

current：Reality 主提示删除框架人称说明，改用用户所选称谓表达非助手定位。
管理面沿用 Prompt 检视和用户称谓设置；桌面与手机共用后端聊天生成，无新增设置、
REST/WS/IPC 字段或落盘状态，原发送、ack 和权限链不变。
observe：真实模型文风与双端聊天体验待运行服务加载后验证。

## 资料回读与上下文接续（2026-09-13）

`current`：已就绪生活记录/上传资料随 owner 对话或原主动机会提供，成功评估后去重，
静默主动工具结果保留 24 小时。GET /settings/life-records 新增 continuity；
GET /observability/context-continuity 为 state.read 无正文投影。管理面清缓存浏览器实测通过。
桌面/手机仍消费原聊天结果、上传与生活记录 outbox，通知、poll、ack、TTL、IPC 不变，无须新客户端包。
`open`：路径总登记既有四个 accessor 缺项导致 5 项审计失败，本次 accessor 已登记。

`current`：图片回读选择 cached/vision/ocr，按角色校验；文档支持摘录/正文/关键词前后文。
三端上传入口及通知/ack 协议不变。详见 [施工说明](media-continuity-2026-09-13.md)。
`observe`：真实三端上传与模型服务联合验收尚未完成。

## 工具类型联合兼容（2026-09-13）

current：共享 Chat Completions 出口把 type 数组转为等价 anyOf，覆盖 QQ/桌面/手机工具请求。
管理面沿用模型连接、工具配置与 API 观测；客户端设置、REST/WS/IPC、scope、ack、TTL 和
本地工具校验不变，无新落盘状态。56 项回归及合成上游请求通过。
observe：动态 MCP 全集和真实双端聊天仍需重启验证，不将合成请求等同于端到端交付。

## 生活记录工具空枚举（2026-09-13）

current：共享 read_life_records schema 的可选 category 仅枚举 diet/bill/cart，省略查询全部。
管理面沿用角色读取授权及观测；桌面/手机聊天和手机生活记录同步、权限、ack、TTL 不变，
无新增设置或落盘物。observe：真实中转原生工具调用及双端聊天待重启复测。

## 工具探针超时（2026-09-13）

current：后端 probe 请求预算 10 → 15 秒。QQ/desktop/mobile 共用 pretool 路由；
有效 Path C 自动跳过前置 LLM 探针，Path A 超时降级继续聊天。管理面保留模型路由、
tool loop 设置和 API 调用观测；桌面保留 persona 级 tool-loop API，手机消费后端聊天。
无新配置、状态存储、REST/WS/IPC 字段或客户端 UI 改动，原 scope/ack/TTL 保持不变。
observe：重启后真实模型与双端聊天体验待验证，不以连接测试替代交付验收。

## 图像连接探针预算（2026-09-13）

current：admin-only POST /image-recognition/test/{connection} 的视觉预算提高到 1024，
既有 error_category 增加 output_truncated；管理页原错误展示直接消费该值。
桌面与手机无独立探针消费者，不增加设置。OCR、正式图片识别、手机覆盖继承、
鉴权、超时、统计排除和原消息链不变，无新落盘状态。observe：部署后按钮及实际
聊天图片联调待完成；本次不把合成探针成功视为双端图片链验收。


## Conversation calendar (2026-09-12)

管理面图像连接与用途分开编辑，新增 admin 合成图片连通性探针，沿用现有 API 账本观测；
所有者配置唯一入口、删除重复身份与签名表单。current/observe/open 验收边界与全站 i18n 既有缺口见
[admin-settings-visual-review.md](admin-settings-visual-review.md)。不改变客户端消息、上传识别、手机覆盖、WS/poll/ack/TTL。

Current: GET /chat-log/stats/calendar requires memory.read + state.read. All four metrics are scoped to owner + character; period=day/week/month/year with date, or start/end (up to 366 days). Missing history is null, never zero. Coverage and totals_partial disclose incomplete data. See backend docs/modules/conversation/conversation-calendar.md.

2026-10-10：历史聊天轮数回退已支持 canonical 角色桶的按日 `.md.gz` 归档，同日 `.md` / `.md.gz` 合并去重；保持原 schema、scope 与不完整覆盖标识，不推算其他用量，不认领未归属旧目录。current：代码及真实数据函数查询；observe：服务 reload 后客户端显示验收。
Roadmap: native desktop/mobile heatmap and day detail UI. Observe: real provider streaming usage and independent automation transport coverage. Existing history, WS/poll/ack/TTL remain unchanged.

## Relay SDK User-Agent compatibility (2026-09-12)

current: backend registry-built Chat Completions/Responses clients send `PresenceKit/1.0`.
Admin uses the existing preset test; desktop profile selection and mobile backend chat
need no new settings. Authentication, routing, REST/WS/IPC fields, queues, ack and TTL
are unchanged. No new persistent state or observation endpoint is introduced.
82 backend regressions passed; real relay probe changed from immediate 403 to timeout.
open: restart backend to load code. observe: successful generation and native client
delivery remain unverified. See [model-presets.md](model-presets.md#preset-http-client-identification-2026-09-12).

## Prompt 统一审计（Brief 247–249，2026-09-11）

- current：248/249 已删除 Reality 全文代词替换、修复 mood/perception 槽位条件断链与 Path C 静态工具规则冲突，删除两处无生产消费者的代码及专用测试。相关回归见工单验收记录。
- open：现有 Prompt 检视包含 builder 与 thinking 追加，尚非 Path C 每一步完整请求观测。
- roadmap：Dream D1/D8 与心声独立视角校准；不能直接套用 Reality 文案。
- observe：真实模型文风 A/B、同名多角色及双端真机体验未验证；重复记忆/时间强化暂保留。
- 本轮沿用管理面 memory.read 观测与 admin 消融、桌面管理面桥接、手机 owner-chat；无新 REST/WS/IPC/权限/状态存储。证据与范围见 [prompt-unification-audit.md](prompt-unification-audit.md)。

## IME 活动理解与主动关心（2026-09-11）

2026-09-13 current：核对 IME 接收端绑定的修订确认、后端整条替换与成功修订去重；历史删除
不再使本系统后续普通聊天重复送模型。既有 admin-only analyses.result 增加判定原因、响应字符数
与成功修订号，无上传/WS/IPC 或原生设置变化。observe：真实模型质量、手机重试交付与跨记录
语义重复仍需实测；最新回执不能完整还原历史成功请求的后续命运。

current：IME 编辑事件与独立 `ime_judge` 活动判定已接入 scheduler → autonomy signal →
talk_owner → turn_sink；管理面功能总开关新增 `ime_awareness`（默认关闭），接收开关独立。
模型路由页可选 ime_judge；未配置依次回退 sensor_judge / intent / chat。
「记录与状态总览 · IME」展示 effective、阻塞原因、判定结果、编辑记录和 signal_id；
最终交付在现有自主性观测中按 opportunity signals 的 source=ime / signal_id 关联。
详见 [ime-ingest.md](ime-ingest.md)。这一条替代早期“未实现角色消费/仅存储”的状态说明。

observe：真实手机安装、不同应用删除反馈、断网后上传以及真实模型主动关心体验未实测。
本地自动化采用合成资料，不给真实角色发送测试消息。桌面/手机沿用普通主动消息展示与通知，
没有新增原生设置或 IME 原文读取权限。处理事务/聊天分类不充当忙碌抑制；正在处理本系统
对话的锁、DND、梦境和主动消息预算仍有效。周期为 scheduler 的约 60 秒扫描，非即时推送。


## 角色心声通用提示（2026-09-11）

current：GET/POST /settings/thinking（persona）增加 character_voice、display_prefer_monologue
与 GET voice_preview；管理面「模型连接与分工」有真实开关、预览、前置独白实际路由和最近一次独白状态，「聊天方式与思考」只留跳转，
定义见 docs/modules/companion/thinking-voice.md。回合思考读取关联主聊天与 source=monologue 独白归档，默认独白在前。
GET 附加 `monologue_route` / `last_monologue` 为管理面只读脱敏元数据，不返回独白正文。
桌面既有 turn_id reasoning 读取与本地显示开关继续适用，不新增设置；手机无思考展开 UI，列 roadmap。
无新增 REST 消费路径、IPC/WS、队列、ack/TTL、权限或记忆写入。
observe：77 项回归和管理面清缓存浏览器验证通过；两次真实合成对话未返回 reasoning，
原生摘要口吻与真机体验仍需验证，不把提示已发送等同于模型已遵从。

> **状态**：current implementation catalog
> **核对日期**：2026-09-16
> **覆盖仓库**：`Emerald-presence`（后端）、`Emerald-client`（桌面）、`Emerald-mobile`（手机）

本文是三仓之间的接口总账和功能闭环检查入口。它整理 HTTP、WebSocket、Tauri IPC、Android
`MethodChannel`、手机主动消息中继，以及“设置 / 观测 / 回归调用链”的关系。它不是单仓代码
实现的替代品：精确 schema 仍以运行中的 `/openapi.json` 和对应源码为准，具体桌面消息字段仍
以 `Emerald-client/docs/protocol-v0.md` 为准。

按功能查文档请先看 [三仓文档总索引](three-repo-doc-index.md)；本文只维护稳定的跨仓接口、
调用链、设置/观测闭环和当前缺口，不替代各仓的实现说明或 dated 审计记录。

