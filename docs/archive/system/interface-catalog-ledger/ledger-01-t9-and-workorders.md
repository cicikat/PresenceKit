<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 1–156 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

## T9 Control / Execution / Recovery（2026-12-02）

三仓共享 fixture 的唯一所有者仍为后端 `tests/protocol_fixtures/v1/`；新增
`conversation_control.json` 覆盖 running 优先停止、withdrawn request 与 turn visibility，
以及 mobile 禁止 archive/restore、desktop 要求 `chat.recovery` 的服务端权限。
固定 SHA workflow 同时运行真实挂载路由的 recovery 用例和两端生产消费者。
这属于合同验证，不代表完整原生端到端或生产部署验收。

`GET /conversation/state`、`POST /conversation/executions/{id}/stop`、
`POST /conversation/requests/{id}/stop`、`POST /conversation/turns/{id}/delete`
使用 frozen Reality Session 和 `chat`；`GET /conversation/deletions`、
`GET /conversation/deletions/{id}`、`POST /conversation/deletions/{id}/restore`
额外要求 `chat.recovery`。控制 revision 与 mobile poll 的 ACK/seq 分属独立账本；
恢复不得重跑生成或移动 ACK。正式归档/历史 parser 与执行 receipt 保留理由、
精确版本和实际设备范围见 [T9 报告](docs/archive/system/migration-cutover-t9.md)。

## T5-ID 角色 ID 贯穿（2026-12-01）

后端 `core.data_paths.safe_character_id` 是角色语法所有者：canonical ID 保留原 Unicode，
不 trim、归一化、slug 或转拼音；注册表仍负责存在性，Session 严格 exact resolve。
owner UID 与 session/request opaque ID 的现行规则保持，wire 字段、scope、grant 生命周期
及停止/删除/恢复语义不变。后端拒绝首尾空白、路径/设备/共享命名空间冲突及等价 ID。

桌面日记目录绑定移除 ASCII-only 限制，computer-use 的 UTF-8 byte 上限对齐 128；
JSON、Rust URI query 与 TypeScript scope/cache 保留 exact ID。手机现有 URI/JSON/缓存
消费者无需源码迁移；合法 ID 不含首尾空白或分隔符 `|`，不会被现有处理改名或串键。
本单的合成/本地证据、三仓 SHA 和真实恢复结果见
[T5-ID](authored-root-migration.md#t5-id-2026-12-01-角色身份收口与真实恢复解阻)。
原有协议矩阵记录的旧精确 SHA 证据继续只适用于其原组合，不自动视为本单组合已验证。
无生产部署或正式客户端发布。

## T4 Session Scope 切断验收（2026-11-25，partial / open）

本地后端相关聊天、回执、上传、wake、媒体、产物、历史、思考与转写入口要求
`X-Presence-Session`；不再允许缺失 Header 时使用 active character。
桌面共享请求层及 Rust 桥已接入；手机移除 Session 失效后的自动重绑重发，转写携带 grant。
旧版无 Session 客户端不能与本检查点后端组合使用；三仓原 PR 已合并。
2026-11-26 用户后续授权 VPS 部署，后端已切换，健康与 Session 签发通过；未发布客户端安装包。
精确 SHA 合同及三端 CI 已通过；matrix 的 overall 仍为 not_verified，设备/独立审查门禁未关闭。
2026-11-26 补齐桌面思考、产物预览/下载、B 切换及同 grant HTTP 拒绝、重启/重开与断网不重发。
后端 #41 修补了全局 inbox 媒体与生成图工具引用的跨角色读取，相关回归通过。
open：手机真机十项仍 NOT RUN，独立审查未记录；见 [T4-02](docs/archive/companion/t4-02-final-acceptance.md)。
下文旧 Session 兼容说明记录切断前状态，
详见 [T4 施工记录](docs/archive/companion/migration-cutover-t4.md)。

## 第一轮：手机环境与 Autonomy（current / observe）

R4：`/mobile/ack` 的chat scope、ack_seq、累计删除和请求/成功响应字段保持不变；
回执/队列持久化失败明确503、detail=mobile_ack_persistence_unavailable，保留队列重试ACK。
原客户端持久inbox→ACK→精确本地确认链继续有效，无需新增手机或桌面wire字段。
后端 `/observability/autonomy-deliveries` 增加acknowledgement_channels，mobile为
durable_client_inbox，desktop为not_available；receipt保留transport_id及每通道reason_code。
服务器接受、客户端持久收件和用户已读分开；后两者不能从桌面WS写入成功推断。

新增 GET/PATCH /sensor/ambient/policy：mobile profile，同token Reality session，
header X-Presence-Session；GET state.read+chat，PATCH persona+sensor.write+chat。
PATCH 仅接收 enabled/light/motion/usage 布尔值，未知字段422，保存失败503；
GET返回 char_id/configured（含服务端revision）/effective/reason_codes/source_status，
foreground_only=true、ttl_seconds=120。角色切换后不得用旧设置写新角色。
管理面复用 /admin/autonomy/config（admin写）及 /observability/phone-ambient（state.read），
诊断只显示来源/去抖/新鲜度/抑制码和哈希设备会话，不显示包名、令牌或会话原文。
手机设置可编辑、能力页只读，后台尽力清空观测，网络失败由120秒TTL兜底；
不新增后台采样。桌面无需新增消费者或协议字段；原手机poll/ACK和桌面WS不变。
合成与管理面浏览器 verified；真机、模型实际发言、生产端到端 not verified。

## 330 自动记账（current / observe）

第一轮原生 Gemini（current / observe）：后端独立文本 preset，不扩展桌面/手机消息协议；
双端继续选择既有 routing profile，预设配置由后端管理面持有。admin-only `/llm-params`
增加 frequency_penalty_supported（原生 Gemini=false），不授权客户端读取密钥。
官方模型冒烟未执行（无可用官方凭据），联合 CI 与生产仍 not_verified。

第一轮主动投递回执（observe）：后端新增只读 `/observability/autonomy-deliveries`
（state.read，当前 owner/char，无正文）。accepted 为通道接受，客户端送达/ACK 接线仍 open，
不改变 desktop WS / mobile poll ACK 字段，也不重发已消费候选。

current：手机独立通知监听/finance Channel/SQLite队列与Flutter确认页消费专用finance_ingest scope（标准mobile profile含此scope）。`/finance/capabilities`、`/finance/candidates/sync`、列表/详情由后端固定owner，用户账本不带char_id；operation_id稳定、revision冲突不自动覆盖、同一交易纠错保留ID、删除为墓碑。后端默认关，总开关与角色只读开关在管理面热更新，`/observability/finance`只读计数。手机origin+owner本机收集开关不能替代后端effective，系统通知读取授权独立于POST_NOTIFICATIONS。原通知全文不上传，库存/记忆/LifeRecords/chat/mobile-poll/ACK不变。桌面无原生消费者，使用后端管理页。

observe：原生合成通知/真实loopback HTTP与后端持久化已联调，Android14真实支付通知、后台/强停/重启、已安装Flutter全链路、真实模型查询和生产部署仍NOT RUN。跨渠道模糊重复进入人工核对，完整报表/导入后续单。合同见 [finance-ingest.md](finance-ingest.md)，手机实现/恢复/验收见手机 docs/mobile/auto-bookkeeping-330.md。

## 工单56 聊天失败正文与历史清理（2026-11-15，current / open / observe）

current：桌面失败/未知显式感叹号重发、断流正文保留与晚到 canonical 原位替换；手机无气泡投递说明及旋转补读图标，既有失败按钮、长按取消保留。后端未回复历史尾注过滤、缓冲失败安全正文投递复用既有 stream 消息和 request_id；failed 不被伪装 completed。无新端点、设置、权限或持久字段，mobile session/ACK/cursor/TTL/通知不变。open：历史坏流尾包缺原始报文、配置重载在途连接竞争。observe：原生设备及修改后的线上验收未运行。详见 [56交付](chat-recovery-stream-56.md)。

## 桌面失败提示与工具回合接续（2026-11-15，current / open / observe）

2026-11-22 额度拒绝接管（observe）：已配置的模型备用路由可接管网关明确报出的配额拒绝，桌面和手机共享这一后端行为。桌面主聊天无可用回复时，HTTP 503 `detail` 和对应 `failed` 回执的可选 `error_code` 使用 `upstream_quota_exhausted`。桌面沿用原请求对账和手动重发，旧客户端忽略新增的可选字段。手机 HTTP、收件 ACK 与 WS 字段沿用现有合同。详见 [通道合同](channels.md#工单-307--连接所有权与正文恢复)。

current：桌面失败或未知结果保留本地草稿，红色感叹号允许显式使用新 request_id 重发，复用用户气泡、保留新输入，恢复查询不自动重放；无 REST/WS/IPC、scope、运营开关或手机行为变更。observe：隔离浏览器已验证点击/双击及去重，真实安装版 Windows/Tauri 重发未验收。open：生产主模型 503 后，工具回合可能重新选择已熔断主模型，再被 tool_history_present 阻止备用，造成最终 HTTP 500；服务日志与 API 台账已互证，未改生产模型路由。详见 [已知问题](known-issues.md#工具回合在模型切换后再次回到熔断主模型2026-11-15open) 和桌面 docs/chat-correlation.md。

## 工单 314 · 桌面 Browser + Visual Workbench（current / open / observe）

current：device-file-agent.v1 poll 的 operations 增加 browser，响应增加 browser_tasks；browser 动作复用 grant/revision/epoch/nonce/lease/ACK 与 Task/Work Session，未知 ACK 不重放。Windows 打包 Chromium 处理授权文本副本与可信 React/Three runtime，VPS 不读本机物理路径。截图分块/hash绑定，600秒内存 TTL、state.read/no-store 诊断和管理面复核；视觉复用 screen 主备。无新增运营开关、scope 或手机协议，手机不执行浏览器。先更新后端，再更新含worker的桌面；回滚反向。详见 [协议](device-file-agent-contract.md#isolated-desktop-browser-preview-314)。

observe：真实 packaged Chromium、Windows Rust执行器/保存回读/刷新/撤权进程树清理，以及合成HTTP broker→Chromium→真实screen VLM已分别验证。open：完整Tauri窗口→远程HTTP→Chromium→VLM同链、真实网络故障/重启、修复后VLM复评与Canvas专门VLM评审未验收。源码预览不执行Vite服务器/插件/任意npm依赖。固定三仓SHA组合尚为 not_verified；证据及限制见 [314交付记录](browser-workbench-314-delivery.md)。

## 手机 #52 跟随、等待与接入（2026-11-15，open / observe）

current：手机发送显式跟随、手势/惯性阅读意图与限时120秒本地等待；复用消息锚点及uncertain详情，无新增后端/桌面开关、持久状态或mobile wire，原scope/request_id/final_only/ACK/TTL/fallback保留。Flutter428项通过。open：跨进程running恢复仍缺安全手机只读接口，禁止复用desktop request endpoint；生产/ws/mobile公网及loopback匿名Upgrade均404，需核查部署/路由/鉴权拒绝行为。observe：本机Fake-IP/代理影响直连证据，无VPN的手机Wi-Fi/移动网络及Windows业务链未验收；生产配置未修改。详见手机docs/mobile/chat-follow-wait-direct-52.md的网络证据与配置/回滚计划。本记录仅文档同步。

## 手机 #49 感知入口与原生通知（2026-11-14，open / observe）

current：手机复用既有settings通道提供明确设备感知入口、读取失败/重试与恢复刷新，本机电量及授权不冒充后端receipt；普通能力观察只读。native常驻通知按文字去重，重复start不重置，复用60秒断线宽限；真实消息频道、FCM/SSE所有权及poll/inbox/ACK/TTL不变。无新增后端/桌面配置、接口或持久状态。open：逐项硬件/权限/本机意愿/后端effective/最近成功上报的统一观测仍需后端依赖及手机接入；不能以接口存在或本机开关认定完成。observe：真实权限往返、SSE/FCM/前后台/ROM通知未验收。手机Flutter416与Android19项通过，详见手机 docs/mobile/device-permissions-relay-49.md。本记录仅文档同步。

## 手机 #50 聊天恢复与阅读位置（2026-11-14，open / observe）

手机本机 Outbox 增加可选 status_code 和明确 skipped（保留原 request_id 对账，不是服务器取消），通过既有本机快照/详情只读观测；队列阻塞安全出口与虚拟列表真实消息锚点已实现。无后端运行代码、管理开关或桌面合同变更；原 scoped session、final_only、poll/ACK/TTL 不变。open：手机缺安全 scoped 只读 request running 证据，不能借用 desktop 端点或以 WS ready/HTTP 在途冒充生成；需独立后端依赖，合同草案见手机 docs/mobile/chat-reliability-50.md。observe：真实手机/网络/杀进程/签名升级未验收。手机 #49 跟踪感知与原生通知收尾；本记录仅文档同步。

## 工单 313 B · 设备原子发现（current / open / observe）

current：文件 poll 加 `operations` 广告；新增只读模型入口 list_dir/stat/find_name/search_text/read，复用 Task Manager、Work Session、grant/epoch/revision/lease/nonce/ACK，effect=read。旧桌面缺操作时明确 unsupported_operation；新桌面须在后端更新后部署。名称查询仅元数据，正文搜索独立 opt-in，目录结果带排序、分页、截断，读页带 hash/has_more。无新增 scope、设置或手机协议，既有后端开关和桌面授权控制面不变；观测复用 `/observability/device-file-agent`。详见[文件合同](device-file-agent-contract.md)。

current：每条文件命令新增必填、任务内不可升级的 `operation_intent`。后端与桌面均拒绝 inspect/search/read 的 create/patch/undo；桌面在写入及 journal 前独立检查，即使 grant 可写。字段缺失拒绝而非默认 edit。先部署后端，再部署桌面；回滚顺序相反。旧桌面不具备新增本地守卫，新桌面与旧后端组合拒绝执行；配对实机验收仍为 observe。手机无执行协议变动。

current：新增独立开发 profile/scope `development/development.run` 和 `/v1/development/turns` 合成入口。开发身份不能调用正式桌面、手机或 owner-input 聊天，即使混入 admin/chat；不复用生产角色上下文与工具。现有正式 adapter 保留有副作用合同，来源标为 integration、真人作者未验证。桌面/手机无需新增设置或 UI；合成测试不走其正式聊天。

open：桌面扫描期间授权变更与扫描串行，尚无逐条扫描的合作式取消；扫描硬上限一秒，后端撤权/取消后拒绝回执并不返回正文。no-change 与复合必要目标合同尚缺，保持 P0 遗留。observe：Windows Rust 临时文件 6 项、Python 3.10/3.12 定向各 192 项及兼容回归各 46 项通过；真实 Tauri→HTTP→模型全链、macOS、三仓固定 SHA CI 未验证，不能据此宣称实机完成。固定提交、dirty 工作区及浏览器限制见 [313 交付证据](agent-capabilities-313-delivery.md)。

## 工单 318 · 本地文件 Agent（open）

桌面通过独立 `POST /device-file-agent/poll`、`POST /device-file-agent/result` 连接，使用 `ws.desktop + sensor.write`。授予的物理路径留在客户端。手机和 QQ 通过既有对话入口发起角色请求，手机接口与队列无需新增字段。协议、权限、限制和回执见 [设备文件合同](device-file-agent-contract.md)。真实跨平台设备验收待完成。

322：`POST /computer-use/poll` 可通过 `switch_authorization: true` 协商可续期的开关授权，开始任务后使用 `list_windows` 与 `focus_window` 选择当前任务的窗口。旧桌面可继续发送时限授权。文件 Agent 全盘授权沿用现有 grant 字段。手机没有这两个本机设置入口。请先更新后端。Windows 实机选窗和真实模型端到端（open）。

## 工单 307 · 桌面连接所有权与正文恢复（2026-11-12）

current：后端以 WS/generation 共同限定 hello、pong、ACK、心跳与 finally 清理，动作 ACK 绑定
发送代次，替换/断线明确收尾。桌面分离执行状态与正文可用性，completed 无 result 保留定位身份，
显式 canonical/history 恢复单气泡；有界退避查询及独立截止计时覆盖挂起 GET，未知结果不重发。
只有 not_executed 允许用户创建新请求。无新增 wire 字段、scope、配置开关或服务端状态库；复用
既有回执观测。手机未消费桌面恢复协调器，其 HTTP/poll/ACK 合同不变。

observe/open：隔离 ChatPanel 浏览器与单元回归通过；真实 Windows/Tauri 断网、快速重启、HTTP
中断与 OrangeVPS 部署联调仍 open。旧 WebView 缺 Web Locks 时只保证单 WebView 内 GET 合并。
Gmail 不在 307 范围。先部署后端，再更新桌面；旧客户端保持原恢复提示。三仓兼容结果仅以绑定
三个完整 SHA 的 workflow 产物为证，静态 protocol-matrix 的 not_verified 计划快照不代表运行验收。
关联 PR：后端 #4、桌面 #2。详见 [通道合同](channels.md#工单-307--连接所有权与正文恢复)。

## 工单 308 · 手机发件队列

current：手机在 Android 私有原子文件保存按 origin/owner/角色隔离的待投递项，复用 scoped session、稳定 request_id、实时最终消息、poll 和 chat-log 对账。HTTP 5xx 和读超时保留结果未知。桌面协议、管理开关和后端 schema 沿用既有合同。observe：真实 Android 连发、切网、进程重启及后台验收。

## 工单 309 · Gmail 处理账本

current：`GET /settings/gmail` 增加脱敏待办统计，管理面可用 admin-only `GET/PUT /settings/gmail/pending` 标记及撤销。Gmail OAuth 范围不变。角色工具与 Autonomy 共用原授权链，桌面和手机无新增消费者。observe：真实 Google 账号收信至完成的验收。隔离 Chromium 已核对管理页计数和人工处理。

## 工单 311 · 角色私有意图

current：`GET/PATCH /admin/autonomy/config` 增加默认关闭的 `character_intents_enabled`，`GET /observability/character-intentions` 以 state.read 返回脱敏状态。取消和清理走 admin-only `POST /admin/autonomy/intents/cancel|clear`。沿用后端角色、授权和任务回执，桌面及手机无新增执行器或协议字段。音乐事实沿用现有听歌 occurrence。observe：真实模型质量、外部设备自主体验与其他桌面共听实现的联调。

## 工单 305 · 桌面聊天请求对账

current：后端 chat scope 内新增可选桌面请求头与只读查询，沿用 owner-turn 回执存储和观测。桌面持久化待对账 ID，按 request_id 关联 HTTP、工具活动和 canonical WS。断线与旧后端降级保留未知，只有确认未执行才开放新回合。手机调用合同保持现有形态。见 [通道协议](channels.md#工单-305--桌面聊天请求对账)。

observe：真实 Windows 客户端经 VPS 断网重连、外部 Gmail 结果未知场景的交互仍需设备验收。自动验收使用虚拟副作用和隔离数据。

