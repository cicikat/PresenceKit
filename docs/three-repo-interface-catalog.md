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
精确版本和实际设备范围见 [T9 报告](refactors/migration-cutover-t9.md)。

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
open：手机真机十项仍 NOT RUN，独立审查未记录；见 [T4-02](refactors/t4-02-final-acceptance.md)。
下文旧 Session 兼容说明记录切断前状态，
详见 [T4 施工记录](refactors/migration-cutover-t4.md)。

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

## 双端中文句中断行（2026-10-26，observe）

current：现有后端段落兜底开启时，普通正文只在中文句号`。`后保留或新增分段，逗号旁及句中单换行/空行合并，显式代码/列表结构保留；桌面delta在正常结束flush，与最终正文共用规则，手机消费同一最终展示副本。现有控制面、默认关闭、热更新、身份字段、scope及ACK不变，无新增客户端设置或持久状态。首轮词内修复遗漏标点，后续句号修正已选择性更新4文件，245项本地/65项服务器规则检查与3份线上资源哈希/缓存通过；详见 [reply-boundaries.md](reply-boundaries.md) 与 [工单](work-orders/reply-period-only-2026-10-26.md)。observe：未改线上配置，真实模型新生成与双端设备未验收；不回写原始生成/记忆和既有坏历史，手机R2未部署。

## 手机前台 R2（2026-10-25，mobile43）

current（仅本地自动验证）：`/ws/mobile` 独立 Bearer + X-Presence-Session + client instance；ready/final/ping/pong，final_only，手机最终 msg_id=turn_id 在持久成功后绑定，WS不ACK。`/mobile/history` 按授权 scope 分页读既有证据对应的展示投影，无投递seq；chat-log补齐长期 request_id/display_text/artifacts。后端管理面独立热开关与 state.read 观测已接入；Flutter复用协调器，后台关WS/取消升级、前台HTTP补收，HTTP critical_written=false不作成功。桌面协议与 Android 后台服务不改。

observe：未部署、未安装、真实手机/V2Ray/网络切换/真实模型与p50/p95；reply_apply_ms仅客户端应用时点。open：上线前无投影的旧记录仍旧历史降级；无稳定父turn的独立贴纸/behavior不猜关联，仍走队列/inbox。roadmap：安全增量token流、R3设备游标。完整合同和证据见 [mobile-realtime-r2.md](mobile-realtime-r2.md)。

## 手机可靠收件 R0/R1 本地实现（2026-10-24，mobile42）

current：后端19176cc已修ACK写盘失败传播、mobile镜像先入队；手机1ae32a9/f251c1e/4663d6c/06387c0已实现HTTP打开/总期限与接收取消、网络epoch、连续wait25/limit50补收、history并行、完整inbox先持久化再ACK、非删除peek与精确scope/id/seq确认、后台回源失败秒级退避。settings ABI为加法，legacy consume/seq/TTL/单消费者和desktop WS合同保留；没有新后端字段、运营开关或状态库。手机inbox复用既有pendingCount/pendingLimit观测，不引入第二份业务真值。

三面核对：后台client_channels与relay配置不变，管理面无新控件；桌面只读、不会被手机HTTP抢占；request_id/turn_id/msg_id/seq、auth、去重、ack、TTL、epoch与fallback按完整调用链回归。手机新增presence_mobile/network只传epoch、不改VPN策略；原生能力授权/动作边界未改。393项Flutter全量/零分析问题、后端52项与Android25项相关回归通过，设备/线上仍observe。R2独立mobile WS与流式、R3多设备游标、连接池和更细投递时延观测保持roadmap，不把接口或构建存在当作真机完成。实现细节：手机 docs/mobile/reliable-message-delivery.md；工单42/43。

## 手机可靠投递 R1b（2026-10-24）

current：ACK队列写盘False抛出明确异常，不返回ok=true；恢复后重试与重复ACK保持幂等。turn_sink先完成mobile持久镜像再按原相对顺序发送其他通道，保留独立fanout_failures，不再被前面网络/动作ACK拖延。seq、TTL、单消费者、字段和scope不变。52项相关回归通过（新测试先2失败/1通过，再全部通过）。observe：真实手机/线上部署未验收；其余网络恢复/本机交接仍由手机工单42施工。

## 手机投递重构评估（2026-10-24，mobile 41，open / roadmap / observe）

current：手机前台HTTP轮询、后台ntfy signal回源；未接desktop WS，不会与桌面互踢。既有condition长轮询入队即唤醒已隔离验证。仅完成源码审计与故障注入，没有交付新传输功能。

open：手机打开请求缺少全程deadline/取消及网络变化恢复（显式HTTPS代理CONNECT黑洞16,011ms仍占用前台收件，非真实V2Ray归因）；前台5秒tick/单页积压；后台signal回源失败及时重试；native删除式consume/inbox持久交接；后端ack写盘False假成功、共享单消费者、串行fanout拖延离线mirror。roadmap：先网络/连续poll/可靠确认，后独立mobile WS+HTTP；多设备独立游标按产品需求另立合同。不得复用desktop单连接，也不得把WS在线视为持久收到。

三面：管理面需投递/ack/retention/逐通道耗时只读观测，新增运营开关须effective/default；手机需接收健康/权限/降级与本机inbox观测，桌面既有鉴权/动作/会话归属保持；request_id/turn_id/msg_id/seq、ack/TTL、generation、fallback需全链验收。observe：真机/线上版本与V2Ray路由/Doze未测。后端53、手机78+1实验通过不代表真机。仅文档，无跨端运行行为影响。证据与依赖见[联合审计](work-orders/channel-delivery-audit-2026-10-24.md)及手机 `docs/mobile/message-delivery-audit-2026-10-24.md`。

工单 288 C3：现实世界书/提示词启用组合按角色保存在 active_prompt_assets.by_character；旧全局组合仅属于其 active_character，切换新角色从空组合开始。条目管理文件改到角色 authored 目录，API CRUD/import/export 支持 char_id 并在 await 前冻结。共享模块文件是安装级素材目录，只有用户为角色显式选择的模块可注入；条目文件不跨角色回退。历史共享条目可用迁移脚本 --artifact lorebook/jailbreak_entries 显式归属，默认 dry-run 并保留原件。单角色管理清单补条目文件与资产绑定。

工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 MCP 默认不要求本地分类白名单（用户可主动收窄），工具无需风险说明或确认。手机自动化与设备动作已去除起手/敏感页面确认；设备系统权限、连接、取消和执行预算保持有效。

工单 288 C2：health_state（生理期、睡眠、传感器与 HDS）按 uid+char_id 保存。设备输入缺省归属接收时的当前角色；prompt、工具和主动心率链使用本轮角色。旧同角色 profile 可导入；旧 global 健康账本只经 migrate_character_user_facts.py --artifact health_state 显式归属，默认 dry-run，不覆盖目标且保留原件。GET/PUT/DELETE /period 可传 char_id，省略时使用当前角色。共享连接、鉴权与运行日志不属于角色记忆。

工单 288 C：用户事实与第三人称称谓改为 uid+char_id；记忆读写、固化/抢救、prompt、用户/记忆管理接口均传入角色。旧 global_facts 字段只是兼容名称，不再共享内容。关系称呼与 extra_prompt 保存到角色 user_relations.yaml；平台黑名单和连接配置保持安装级。traits 使用 {traits: [...]} 中性 schema，单角色数据管理新增定义编辑和所有权清单。非默认角色不再回退到默认 traits 或 author notes；缺失时为空。历史共享事实不自动认领，离线迁移脚本显式指定 uid/char-id，默认 dry-run，保留原件且不覆盖目标。

# 工单 288 权限更新

角色工具默认全开，不再设 safe/danger 模式，不要求执行风险说明或二次确认。用户可在管理面手动调整工具及角色权限；首次配置与连接检查提供提示。`/system/meta-mode` 已删除，消费端不得再依赖该接口。鉴权、来源、参数、角色范围和实际依赖检查仍适用。

## 284 P3 成长系统退役

删除 `/growth/*` 和 feature-flags 的 practice 项；客户端没有成长消费入口，无新 WS 消息。管理页成长入口及其 fragment 删除，群聊仲裁和支出观测仍保留。MCP权限与真实自主工具不变。浏览器硬刷新核对导航和观测总览没有成长入口；生产后端未重启，当前浏览器 feature-center 仍停在读取中，完整动态控件验收列 observe。

## 284 P2 真实活动投影（current / observe）

`GET /activity/current` 保持原字段与 state.read scope；text/id/started_at 来自同一 owner/char 的真实会话，无会话 text 为空、时间为空；arc/next_switch_at 为空、thinking_about_eligible 为 false。Dream 沿原独立状态展示。桌面归一化支持空字符串及 nullable 时间，手机保留原 ActivityCurrentState 读取；没有新增 WS 广播或主聊天消息。并发活动全量投影及真实端验收留给 P4/P7。

## 2026-10-11 手机梦境 Flow 外观（current / observe）

current：Flutter 新增金色剧场/经典卷曲与靛蓝轨道/伪随机流体，独立日夜颜色和参数预设由本机 ThemeController JSON 保存；设置外观入口提供当前选用、全部参数与原生实时预览，原 getCustomThemePalette 是只读观测路径。管理面无能力开关/effective/audit 要求，桌面无同步要求；Dream REST/鉴权/segments/reveal/醒来、poll/ack/TTL/通知和角色归属未改，无新服务端状态或业务台账。observe：真实手机 GPU、软键盘、相册/OEM、重启与功耗 not-run，不把构建或预览视为真机完成。手机细节：docs/mobile/dream-flow-appearance.md、cc-tasks/33-dream-flow-integration.md。

## Room TV screen playback consumer (2026-10-10)

current: desktop Room consumes existing message_segments.perform for immediate sentence expression and maintains a separate WS baseline layer. Actual TTS start/end owns spoken performance; text mode uses its own presenter exclusively. Screen assets are client-local opt-in screen.json, PNG/sequence/built-in procedural preset; backend never sends image names or screen-material identifiers. No new server events, LLM calls, capabilities/settings, mood writes, persistent traces or mobile delivery changes were introduced. The existing performance_mapping configuration remains authoritative.

observe/open: real model expression coverage, Windows Tauri/audio playback and call-session correlation for delayed legacy events require acceptance. A dedicated asynchronous call-only inference/provider/control plane remains roadmap and is not enabled. Desktop screen package metadata is optional and does not alter mobile chat or polling ack. Client contract: Emerald-client docs/tv-screen-contract.md.

## 手机聊天交接复查（2026-10-08，271 / mobile 27）

280 长文档：QQ 与 `/upload/ingest` 初始摘录带稳定资料引用，全文在后端按 uid/char 保存；read_document 提供连续分页、目录、进度和分块概要。上传保持原 multipart/chat scope/media_refs/HTTP/WS合同；422 原 `{code,message}` 新增 `document_text_too_large`（解析超过50万字符）及 `document_archive_failed`（全文保存失败）。支持 TXT/MD/DOCX，旧 DOC 需转换。资料库观测 state.read 增无正文概要覆盖/提供进度；summary 路由发送后后台默认分块生成。客户端无新增设置/权限/队列，真机/真实模型效果 observe。详见 [document-reading.md](document-reading.md)。

current：chat-log plain/display 同源 ledger visible_text，消除未分段记忆正文与分段显示正文混用；mobile/desktop chat 仅在工具执行/turn sink 前失败可同 ID 重试，未知副作用与 upload 保留 unknown，context/probe 失败取消并等待兄弟任务。观测仍是 /observability/session-scope（request_failed 的 retryable_failed/failed 与 request_retry）；无新管理开关或持久库。手机前台周期交接 pending 并补偿 poll，成功证据不被迟到 HTTP 错误覆盖；Android 固定 30 分钟冷却已按用户授权移除，重连立即补拉、有界分页排空，pending 上限 500 且满载拒绝 ack，seen+pending 一次提交。只读 getBackgroundPollStatus 增 pendingCount/pendingLimit。桌面协议兼容，代码未改。

observe：真机/真实模型/弱网/Doze/通知联调 not-run。open：后台无信号仍可能等 15 分钟系统补偿；consume 到页面呈现崩溃窗口、后台 artifacts/sticker 补全、旧无 ledger 历史/旧失败回执阶段未知、跨后端重启 exactly-once。细节见 [session-scope-contract.md](session-scope-contract.md) 与手机 docs/mobile/chat-handoff-2026-10-08.md。

## 手机聊天完整性联动（2026-10-07，267 / mobile 26）

F6：desktop/mobile `reply_to.message_id` 复用 `turn_id:user|assistant`，Rust桥及手机模型透传；backend在冻结现实作用域核验作者、原文、完整带时区时间。旧 text+ts 未经核验，缺锚点不做同文定位。角色 `read_message_context` 查上/下最多10条现实台账消息，无新增设置/存储。QQ精确引用由用户取消，保留普通消息/引用文本降级；真实设备与模型链路 observe。

current：同 token label+owner+char+domain 的 request_id 在 grant 重绑后继续去重/回放；HTTP 字段与鉴权保持兼容。chat-log 可附加 ts/user_ts 与 bounded completed request_id；tool_activity 在真实 owner 执行上下文绑定 turn_id/request_id，精确时间排序。管理面沿用 tool-traces/session-scope 观测，无新开关、队列或存储。手机统一逐段合并、保留引用重试和 native pending request_id；seen 不再代表页面呈现。桌面代码未改。observe：真机、真实模型与跨端联合链路。open：legacy 无时间/身份、30 条 trace 淘汰、native consume 到呈现的崩溃窗口、后台 artifacts/sticker 补全；进程内 30 分钟 receipt 不提供跨后端重启 exactly-once。

# 三仓接口总览与闭环审计

## 292-B 陪玩设备采集（current / observe）

current：桌面Windows runner消费POST `/coplay/device/poll|result`，activity+sensor.write+ws.desktop；20秒一次性租约绑定token身份、连接、owner/char、配置和陪玩轮次。上传单个匹配游戏和可选有界JPEG/存档变更布尔值，不上传完整进程清单、存档正文或路径；remote_server无后端OS采集fallback。GET `/coplay/state` 新增可选collection状态，旧客户端继续工作但不产生远程报告；无新WS/IPC消息。服务端配置、鉴权变更、disarm、角色切换撤销旧结果；异步视觉分析提交前复核授权与TTL。手机无ws.desktop，不参与该采集链，无需增加入口。

observe：真实Windows游戏/存档/前台切换/锁屏、桌面完全退出及云端端到端验收尚待完成；旧已安装桌面程序需更新后才能采集。详见[合同](coplay-device-contract.md)和桌面backend-integration.md。

## 个人微信入口（2026-10-07，268，backend reference current / live observe）

新增后端管理端点 `GET/PUT /settings/wechat`（admin）及 `GET /observability/wechat`
（state.read），配置与脱敏状态归后端管理面；桌面/手机输入、WS、poll/ack 及字段不变。
270 使用腾讯 openclaw-weixin 独立桥接，扫码凭据归桥接；transport=openclaw_weixin，
后端环境变量是本机桥接密钥。桌面/手机字段不变。
微信绑定到现有 canonical owner UID，复用 conversation_lock 与 turn_sink。第三方 REST/WS
只存在于独立 transport 实现，不作为三仓业务协议。observe：真实微信与三端并发对话链路；
open：部署版 wire 响应核对、跨重启去重与媒体/群聊未实现。详见
[微信 reference transport](wechat-reference-transport.md)。

## 语音转写整段等齐才开始（工单 B，2026-10-01，open）

`/transcribe`（桌面/手机录音）与 QQ 语音都是「整段音频等齐 → 一次转写」的请求/响应模型：
客户端录完才上传，后端（本地 faster-whisper 或远程 `audio/transcriptions`）也是整段到齐才开始识别，
**没有流式/分段识别**。这是长语音延迟的结构性上限；要改成边说边识别需要三仓同步改录音协议
（客户端分段上传或 WS 流式、后端增量返回、手机/桌面 UI 的中间结果）。本期只补了后端可观测性
（远程 STT 写 `api_call_log`，`purpose=transcribe_remote`）与本地模型启动预热，**没有**动协议。
`open`：桌面/手机录音流式协议；远程路径本地 VAD 预裁剪是否值得做，取决于埋点跑出来的延迟构成。

## 257 运行时回归（2026-09-19）

`current`：R1–R7 已落地。R8 复用既有测试形成验收记录
[`runtime-recovery-257.md`](runtime-recovery-257.md)。手机 session-scope 消费者（发现/
绑定/角色归属/失败气泡 `request_id` 复用）与日记/花园/mood/activity/Dream `char_id`
查询已自动化覆盖。天气直连开关与模型分类超时已单独诊断，不并入架构回归。
`open`（257 当时记录，T4 更新见顶部）：桌面消费者代码现已接入；固定 SHA 三仓 matrix；真机冷启动、前后台、重连、
后台、撤权。手机 `seq` 仍是 owner 共享游标。天气实网与 LLM 超时 soak 为 `observe`。
本轮不宣称其余功能全部正常。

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

Current: GET /chat-log/stats/calendar requires memory.read + state.read. All four metrics are scoped to owner + character; period=day/week/month/year with date, or start/end (up to 366 days). Missing history is null, never zero. Coverage and totals_partial disclose incomplete data. See backend docs/conversation-calendar.md.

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
定义见 docs/thinking-voice.md。回合思考读取关联主聊天与 source=monologue 独白归档，默认独白在前。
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

## 1. 系统边界与权威来源

### 生活记录手机先行（2026-09-11）

- `roadmap`：饮食/账单/购物车图片的识别、正式数据、角色只读检索、管理面开关与 scoped auth；后端工单 `cc-tasks/245-life-records-backend-handoff.md`。本轮仅交接文档，未新增后端代码或实际 HTTP 路由。
- `open`：`/life-records/capabilities`、`/life-records/sync`、列表/详情和 `/life-records/observability` 均为 proposed。enabled 默认 false，background_sync 与角色读取由后端 effective state 决定；观测、审计和删除清理必须与存储同单交付。
- 手机侧独立 Flutter controller/widget 与 Android 私有 SQLite outbox、源图、JobScheduler；队列绑定 origin+owner，操作 ID 幂等、revision 冲突保留、匹配 ack 才清队列。采用独立 `presence_mobile/life_records` channel，不改 legacy settings、聊天 ingest、mobile poll/ack、通知/中继或自动付款链路。
- `observe`：手机本机测试/Dev 构建证据见手机工单 17；真实后端及真机后台网络矩阵待联调。淘宝直连导入、桌面记录 UI、上传后原图跨端重取列 roadmap，不把接口草案写成功能完成。

### 管理面分组导航与页面指南（2026-09-10）

- `current`：管理面恢复可折叠分类及细页直达；底部文档提供任务路线、术语解释和
  62 个页面快捷入口。面板内返回记录本标签页访问顺序，保留已挂载页面的输入与滚动。
  详见 `docs/admin-navigation-guide.md`。
- `current`：沿用既有页面、API 与 scope；只有浏览器本地导航状态，无新增服务端
  落盘、配置或观测接口。桌面 `open_admin_panel` 桥接、手机设置和 relay 契约不变。
- `observe`：本地真实静态资源的 Chromium 桌面/窄屏验证通过，业务 API 被测试拦截；
  未以真实 token 验证登录、桌面原生窗口或手机 WebView，本次不声明这些链路完成联调。

### API 思考独立存档（2026-09-09）

- `current`：协议边界默认保存实际返回的 thinking/reasoning/inline 标签内容，独立
  SQLite 存储走 sandbox，不写对话记忆或广播。保留期无限，写入失败不阻断生成。
- `current`：admin-only `GET /observability/llm-reasoning` 支持 limit/before/model，
  列表为元数据；`GET /observability/llm-reasoning/{call_id}` 返回 parts 思考文本。
  call_id 每次 API 尝试独立，重试不覆盖；正常完成和中断分开标记。
- `roadmap`：管理页/双端展开 UI、chat turn_id 关联、客户端适用的受限读取契约。
  不给标准 desktop/mobile token 扩大权限，不改变现有 HTTP/WS 回复、ack、TTL 或中继。
- `observe`：真实中转与真机验收尚未完成；本地测试不代表所有网关思考字段均可获取。

### Owner chat 空回复边界（2026-09-09）

- `current`：`/mobile/chat` 与 `/desktop/chat` 共用入口在生成（含工具循环 fallback）
  结束后拒绝空/纯空白正文，返回 HTTP 502，detail 为安全重试/切换预设提示；不进
  turn sink，不产生 assistant 历史、广播或 mobile mirror。既有鉴权和成功字段不变。
- `current`：沿用模型路由管理面，不增加设置或落盘状态；后端记录不含正文的 warning。
  回归验证同一用户失败后可继续发送，桌面空流仍发送既有 stream_end。
- `observe`：手机 BackendClient 消费错误 detail，ChatController finally 释放发送状态；
  桌面 5xx 仍走通用错误。真实中转和双端 UI 连续失败恢复尚未实测，详见 known-issues。
- `current`：LLM 空输出诊断沿用后端日志，仅记录协议、结束原因和内容长度/工具数，
  不新增响应正文落盘、REST/WS 字段或客户端设置；上游根因仍为 `observe`。

### Image recognition routing (2026-09-09)

- `current`（工单 264 / DIST-02）：`video_call` 默认空路由，可配置本机 HTTP 或经管理员授权的匹配私网 IP
  `chat_completions` 视觉连接。桌面 `GET /video-call/state`（chat）的顶层 `effective` 仍表示配置就绪；新增 `runtime_effective`、`endpoint_type` 和 `retry_after_seconds` 展示当前退避；
  `POST /video-call/observe`（chat，multipart JPEG）返回 `ready` 时的一次性
  `observation_id`，`busy` 时丢帧，不返回或持久化图像描述。
  `POST /desktop/chat` 可带 `video_observation_id`，凭据绑定 owner、角色和 token 标签，
  45 秒有效。`GET /observability/video-call`（state.read）只读计数和状态。
- `current`（DIST-03/04）：桌面及手机使用既有 `/tts/synthesize` 和 `/transcribe` 请求主后端。私网 GPT-SoVITS 资源映射、命名 STT 的直连和备用策略归后端管理员配置，两端继续消费 WAV/语音凭据。实际异机摄像头、合成及转写仍为 `observe`，见 [验证矩阵](distributed-inference.md#实际-http-验证)。
- `current`（DIST-08）：GPU 并发组由主后端管理，客户端沿用现有 `busy` 和语音降级合同。隔离 VPS/Windows 的语音推理与同卡限额已实测，真实桌面摄像头到角色回复及生产语音切换为 `observe`。见 [设备验证](distributed-inference.md#两台设备验证)。
- `current`（工单 265）：桌面视频电话开着摄像头时，周期观察按 60 秒节流进入既有 autonomy signal；静止画面也可产生候选，候选保留 10 分钟；最近 120 秒无用户发言的通话可进入主动评估，Dream/DND/预算与发言门控仍有效。`POST /video-call/camera/poll` 领取角色按需查看摄像头的新帧请求，`POST /video-call/camera/result` 回传新 JPEG；请求 10 秒过期、只领一次并绑定现有 chat 身份。`POST /video-call/close` 撤销会话和未消费观察。按需工具 `observe_video_call_camera` 使用独立的 `image_presets.routes.video_call_tool`（未配置时沿用 `video_call`）；`observe_user_screen` 保留原独立屏幕识别链，实验性 `/perception/visual` 不作主动候选来源。用户已确认真实 Windows 摄像头与本地视觉模型通过；静默主动通知仍为 `observe`。
- `current`（工单 266）：角色工具 `invite_video_call` 可在主人聊天及显式允许的 autonomy 中发起桌面来电。WS `video_call_invite` 只传 `invite_id`、`char_id` 和 10 秒期限；桌面独立置顶窗口经 `POST /video-call/invite/respond`（chat + 固定会话身份）回传接通或拒绝，迟到/错角色回执返回 409。超时工具结果为 `unanswered`。接通后进入既有视频页，主人挂断走 `POST /video-call/invite/hangup`（chat）并只生成一次 `video_call_hangup` 候选；桌面断线撤销未决邀请。`GET /observability/video-call`（state.read）提供邀请计数，不含画面或正文。手机无消费链；真实 Windows 窗口和通知验收仍为 `observe`。
- `current`（工单 264）：`GET/PUT /stt-vocabulary`（admin）保存有界转写词表；
  `/transcribe` 旧本地路径可在声学分析启用时返回 `tone/audio_perception_id`。 工单 A3：所有 STT 路径都返回 `audio_perception_id`（本地路径未开声学分析时为仅语音来源标记），并可返回 `asr_quality`；`POST /desktop/chat`、`/mobile/chat` 接受 `voice_receipt_ids`（+`voice_receipt_texts`）累积多段回执，后端打 `input_modality=voice` 记忆标记。
  桌面持续录音合并文字时可附加 `audio_perception_text`，后端仅在该原转写段
  出现在消息中时消费对应一次性凭据。手机仍用原样全文匹配，不变更其请求层。
- `observe`：真实摄像头、麦克风、本地图像模型与 TTS 在桌面窗口的联合延迟和设备释放。
- `current`（工单 264 复测）：`POST /video-call/observe` 另有 `unavailable`
  （本地服务不可达，含短期重试秒数）与 `timeout` 状态；均不排队。`POST /desktop/chat`
  对附带声学凭据的请求可返回 `audio_perception_applied`，仅表示本轮提示已构建听觉层，
  不代表模型正确判断情绪。无声分段由桌面跳过，真实转写失败仍可见。

- `current`, `admin-only`: `GET /image-presets`, `PUT/DELETE /image-presets/presets/{name}`
  and `PUT /image-presets/routes` own named image connections and purpose routing.
  Legacy `GET/PUT /image-recognition` still configures the OCR slot and chat-upload
  mode (`glm_layout_parsing`/`chat_completions`). GET returns redacted fields,
  configured/effective state and request URL. Model Routing owns editing.
- `current`: QQ and `/upload/ingest` images use the selected route; existing upload schema,
  owner scope, attachment hashes and delivery paths remain compatible. Desktop Rust and
  Flutter `BackendClient` retain the same upload endpoint; phone automation inherits
  `vision`, never OCR. No new client setting or secret distribution is required.
- `current`: `/observability/api-calls?caller=image_ocr` (`state.read`) exposes call
  metadata; image cache validity includes the recognition connection signature.
- `observe`: real GLM credentials and physical desktop/mobile uploads need deployment
  verification. Local mocks and admin browser tests do not establish provider availability.
  PDF parsing and combined scene-plus-OCR routing remain `roadmap`.

```mermaid
flowchart LR
    backend["Emerald-presence\nFastAPI + pipeline + data truth"]
    admin["Backend admin panel\nsettings / observability"]
    desktopWeb["Emerald-client WebView\nReact / TypeScript"]
    desktopRust["Emerald-client Tauri Rust\nHTTP + native WS bridge"]
    mobileFlutter["Emerald-mobile Flutter\nBackendClient + controllers"]
    mobileAndroid["Android native\nMethodChannel + background service"]
    relay["ntfy-compatible relay\nsignal only"]

    admin -->|Bearer HTTP| backend
    desktopWeb -->|Tauri invoke / events| desktopRust
    desktopRust -->|Bearer HTTP| backend
    desktopRust -->|Bearer WS header| backend
    mobileFlutter -->|Bearer HTTP| backend
    mobileFlutter -->|MethodChannel| mobileAndroid
    mobileAndroid -->|Bearer HTTP poll| backend
    backend -->|signal only| relay
    relay -->|SSE wake signal| mobileAndroid
```

| 层 | 当前权威 | 说明 |
|---|---|---|
| 后端 REST | `Emerald-presence/admin/admin_server.py`、`admin/routers/*.py`、`/openapi.json` | 路由、鉴权依赖、请求/响应 schema 和业务真值 |
| 后端通道 | `channels/desktop_ws.py`、`channels/mobile.py`、`channels/relay_publisher.py` | WS 帧、mobile durable queue、relay signal-only |
| 桌面 HTTP/WS 桥 | `Emerald-client/src-tauri/src/lib.rs`、`src-tauri/src/ws_bridge.rs` | WebView 不直接持有 token，不直接 fetch 后端 |
| 桌面消息协议 | `Emerald-client/docs/protocol-v0.md` | v0.1 当前正式协议；v1 envelope/输入 WS 仍是 roadmap |
| 手机 HTTP | `Emerald-mobile/lib/services/backend_client.dart` | 手机端所有后端请求集中在 `BackendClient` |
| 手机原生桥 | `Emerald-mobile/lib/services/app_settings_store.dart`、`android/app/src/main/.../MainActivity.kt` | 稳定 channel 名为 `presence_mobile/settings` |
| 中继 | `Emerald-mobile/docs/protocols/relay-publish-contract.md` | 中继只唤醒，正文必须回源 `/mobile/poll` |

本文件中的状态标记：

- `current`：代码和现行文档均有对应实现。
- `compat`：为旧客户端或迁移窗口保留，不应作为新功能的默认入口。
- `admin-only`：后端有接口，但只属于管理面，不代表桌面/手机必须提供同样的编辑 UI。
- `open`：接口或实现的一环仍未闭环，不能按“接口存在”验收为完成。
- `roadmap`：明确未排期，不属于当前 v0.1 缺陷。

Agent Runtime 总体合同（Brief 229）当前为 `roadmap` 架构冻结：不新增 REST、WebSocket、Tauri、
Flutter/Android 字段或设置面。Agent Runtime 是同一角色的 durable / specialized 副链运行时，不是
角色外的第二个 Agent；桌面和手机不得把现有 autonomy job、scheduler 状态或 tool 注册表解释为
通用 Task Runtime，也不得从「走 Work Session」推出「主链角色不能直接拥有该能力」。后续 Brief
230-237 若新增 task/capability 接口，必须逐项回到本总账登记；分层、身份和 Reality/Dream 隔离
合同见 `agent-runtime-architecture.md`。

## 2. 共同传输规则

### 2.1 鉴权、代理和错误

| 项目 | 桌面 | 手机 | 后端约束 |
|---|---|---|---|
| HTTP 鉴权 | Tauri Rust 读取本地配置，发送 `Authorization: Bearer` | Flutter / Android 使用 mobile scoped token | 受保护 HTTP 默认拒绝；scope 由 router 依赖决定 |
| WebSocket 鉴权 | Rust 原生 WS 使用 Bearer header | 不连接桌面 WS | query token 不接受；`/ws/desktop` 需要 `ws.desktop` |
| 代理 | `reqwest.no_proxy()`；WS 连接前绕过系统代理 | 后端请求关闭自动重定向，并按 origin policy 校验 | 不把代理或 token 规则下沉到 WebView |
| 401 | token 无效 | token 无效 | 不应重试同一凭证到触发 429 |
| 403 | scope 不足 | scope 不足；`/system/data-path` 对 mobile token 是预期的 admin-only 403 | 客户端不得把 403 当作“未登录”或静默成功 |
| 429 | 鉴权失败限流 | 鉴权失败限流 | 展示可重试提示，避免自动刷请求 |
| JSON 业务失败 | 以 HTTP 状态和 `detail` 为准 | `/mobile/*` 即使 HTTP 200 也必须检查 `ok` / `active` / `error` | `200` 不等于业务成功 |

### 2.2 关联键与持久化边界

- 普通助手回复的传输关联键是不透明 `msg_id`；persisted `turn_id` 仅在 critical 落盘后存在。
  手机非流式且有 persisted turn_id 时 HTTP `msg_id == turn_id`；无 turn_id 时 `msg_id` 仍非空。
  桌面流式 `_stream_msg_id` 可不同于 `turn_id`。桌面 HTTP、桌面 WS、手机同步响应和
  mobile durable mirror 必须按不透明字符串做关联，不能解析格式，也不能用 seq/正文 hash 冒充身份。
- 后端拥有记忆、Dream、花园、日记、调度、人格和队列真值；桌面/手机状态均是镜像或消费端。
- mobile 队列的顺序是 `seq`，消息身份是 `id`。客户端必须先持久化消费/去重，再调用
  `/mobile/ack`，ack 成功后才推进 `lastAckedSeq`。
- relay 只携带 `id`、`seq`、`user_id`、`timestamp`、`signal`；正文和 `behavior` 不得进入中继。

## 3. 后端 HTTP 总目录

下面是按调用边界整理的路由族。精确操作、字段和 scope 以 `/openapi.json`、`docs/api-reference.md`
和 `admin/routers/*.py` 为准。

### 3.1 三端运行时接口

| 路由族 | 主要操作 | 调用方 | 状态/备注 |
|---|---|---|---|
| `/desktop/chat`、`/desktop/activate`、`/desktop/wake` | POST | 桌面 | `current`；桌面 Reality 对话的正式 HTTP 入口 |
| `/mobile/chat`、`/mobile/activate`、`/mobile/deactivate`、`/mobile/poll`、`/mobile/ack`、`/mobile/push` | POST/GET | 手机、后台服务、管理面测试 | `current`；poll 是非销毁式 durable queue |
| `/upload/ingest`、`/transcribe` | POST | 桌面、手机 | `current`；上传必须带 Bearer，文件路径不由客户端直接写后端 data。`/upload/ingest` 解析失败返回 `422 {code,message}`：缺依赖 `dependency_unavailable`，Word/文件解析失败 `file_parse_failed`，坏图 `invalid_image`，识别失败 `vision_failed`；不得把缺依赖伪装成 invalid_image，也不得把 Word 解析失败继续当空正文成功。2026-09-28：`vision_failed` 的 `message` 现在带真实原因（路由不可用 / 拒连 / 超时 / 协议不支持），`code` 与状态码不变，客户端无需改动 |
| `/memory/{user_id}/short-term`、`/chat-log/dates`、`/chat-log/{date}` | GET；短期记忆另有 DELETE | 桌面、手机、管理面 | `current`；客户端不假定后端文件布局。`/chat-log/dates` 与 `/chat-log/{date}` 按请求角色读 canonical 桶；uid-only 旧日志仅冻结的历史默认角色可 union，非归属角色看不到那些历史日期。日历统计仍只扫 canonical 桶。不删除旧日志、不自动分配 ownership |
| `/diary/list`、`/diary/{date}` | GET | 桌面、手机、管理面 | `current`；只读，`emotion` 若为空必须安全显示。可选 query `char_id` 读指定角色；未知/隐藏角色 `422 character_unavailable`，省略则跟 live active |
| `/garden/state` | GET | 桌面、手机、管理面 | `current`；现阶段客户端是只读状态页。可选 query `char_id`；未知/隐藏角色 `422 character_unavailable`，省略则跟 live active |
| `/mood/state`、`/activity/current`、`/period` | GET/PUT/DELETE | 桌面、手机、管理面 | `current`；手机只消费允许的状态字段。`/mood/state` 与 `/activity/current` 可选 query `char_id`；未知/隐藏角色 `422 character_unavailable`，省略则跟 live active |

### 3.2 Dream、Stage 和活动

| 路由族 | 主要操作 | 调用方 | 状态/备注 |
|---|---|---|---|
| `/dream/state`、`/dream/invariants`、`/dream/stats`、`/dream/operations` | GET | 桌面、手机、管理面 | `current`；只读状态/运维投影。`/dream/state`、`/dream/invariants`、`/dream/stats` 可选 query `char_id`，未知/隐藏角色 `422 character_unavailable`；省略则跟当前 Dream 角色，不套用 Reality session |
| `/dream/enter`、`/dream/chat`、`/dream/exit`、`/dream/wake`、`/dream/resume` | POST | 桌面、手机 | `current`；`wake` 可能返回 retained，硬退出仍必须可达。`/dream/enter` 可选 body `char_id` 指定入梦角色，未知/隐藏角色 `422 character_unavailable` |
| `/dream/archive`、`/dream/archive/{dream_id}` | GET | 桌面回放 | `current`；只读，不回流 Reality pipeline |
| `/dream/settings`、`/dream/presets*`、`/dream/worlds*`、`/dream/scenarios*` | GET/PATCH/CRUD | 桌面、手机部分设置、管理面 | `current`；Reality Prompt Assets 与 Dream 设置分离。`GET /dream/settings` 可选 query `char_id`；`PATCH` 可选 body `char_id`。未知/隐藏角色 `422 character_unavailable`，省略则跟当前 Dream 角色。旧 uid-only 文件仅冻结历史默认角色可读 |
| `/group/list`、`/group/create`、`/group/{id}/*` | GET/POST/PATCH/DELETE | 桌面、手机、管理面 | `current`；Stage transcript 和 roster 由后端拥有 |
| `/group/{id}/dream/state|enter|send|exit|transcript|settings` | GET/POST/PATCH | 桌面、手机部分消费、管理面 | `current`；群梦回复通过 dream-domain WS/轮询读取 |
| `/activity/reading/*` | GET/POST | 桌面、手机 | `current`；含书库、翻页、聊天、关闭 |
| `/activity/gomoku/*`、`/activity/chess/*` | GET/POST | 桌面、手机 | `current`；棋盘状态和 AI 回合由后端裁决 |
| `/activity/dream_seed/*` | GET/POST | 桌面、手机 | `current`；梦境预构活动 |

### 3.3 感知、设备和手机自动化

| 路由 | 请求方向 | 调用方 | 状态/边界 |
|---|---|---|---|
| `POST /sensor/push` | 手机 → 后端 | `BackendClient.pushSensorData()` | `current`；步数、电量、亮屏次数等 objective sensor，写 health state，不是 `/sensor/realtime` |
| `GET /sensor/status`、`GET /sensor/today` | 后端 → 客户端 | 管理面/诊断 | `current`；手机端不应把它们当长期记忆写入口 |
| `POST /sensor/realtime` | 桌面/手机 → 后端 | 桌面 Rust sensor、Flutter screen context | `current`；实时短期上下文，服务端再次敏感窗口 fail-closed |
| `GET /sensor/realtime` | 后端 → 客户端 | 桌面、手机 | `current`；无快照返回 `{ "_no_data": true }`；快照超过 90s 时 `presence` 为 `"unknown"`（客户端枚举需容错） |
| 键鼠在场采集缺口 | 桌面/手机 → 后端 | 桌面 Rust sensor | `open`：(1) 桌面与手机共写同一内存字典、无设备维度；(2) Windows `idle_seconds` 为进程内计时而非系统级；(3) macOS/Linux 未采集；(4) 桌面不发 `edit_hint`/退格数。后端已按无数据 fail-closed 处理，见 `docs/known-issues.md` |
| `GET /sensor/behavior/status` | 后端 → 客户端 | 手机能力检查、管理面 | `current`；只读最近行为裁决 |
| `/watch/event`、`/watch/status` | POST/GET | Watch/管理面 | `current`；外部事件进入后端状态/观测链 |
| `/perception/visual`、`/perception/visual/config`、`/perception/visual-trace` | GET/POST | 桌面视觉 sidecar、管理面 | `current`；原图不进 prompt/记忆，是否上传受本地 opt-in 与后端开关共同约束 |
| `/phone_control/step`、`/phone_control/status`、`/phone_control/debug/start` | POST/GET | Android 手机自动化、能力检查 | `current`；高风险动作仍受 danger mode 和用户确认；status 返回兼容 `tool_enabled` 与 `path_a_enabled`/`path_c_enabled`，按共享角色暴露解析器判断，角色加载失败时三个能力布尔值均 fail-closed |
| `/hardware/devices`、`/hardware/connect`、`/hardware/jobs*` | GET/POST | 管理面、受控工具 | `admin-only` / hardware scope；桌面 UI 不应自行扩展硬件动作 |

### 3.4 Prompt 资产、角色和设置

| 路由族 | 用途 | 当前 UI 边界 |
|---|---|---|
| `/settings/prompt-assets` | Reality 角色卡、世界书、破限的可选项和 active patch | 桌面/手机提供当前项选择；完整 CRUD 在管理面 |
| `/settings/character-avatar/{char_id}`、`/settings/characters/{char_id}/avatar` | 角色头像读/上传/删除 | 桌面可上传；物理落盘由后端 DataPaths 决定 |
| `/characters*`、`/character/{char_id}/model-routing`、`/character/{char_id}/asset-bindings` | 角色卡、模型路由、资产绑定 | `admin-only` 或对应 settings scope |
| `/lorebook*`、`/jailbreak-entries*` | Prompt 资产 CRUD | 管理面完整编辑；手机仅提供受限启停/读取 |
| `/settings/feature-flags`、`/settings/tools`、`/settings/tool-loop`、`/settings/thinking`、`/settings/mcp` | 功能开关、工具暴露、tool loop、思考、MCP | `admin-only`；思考编辑在模型连接页；MCP 热重载区分 reloaded / connection_failed / restart_required；桌面不新增这些设置 |
| `/settings/model-routing`、`/model-presets/*`、`/llm-params`、`/vision-params` | 模型连接和路由 | 密钥留在后端管理面；桌面只切已有 profile |
| `/settings/tts-*`、`/tts-config*`、`/tts/synthesize` | TTS provider、按 `char_id` 独立角色路由与 `reference_texts` 音频文本绑定、桌面播放、自动播放、合成 | 后端管理面默认跟随活跃角色；参考音频取 authored `voice`，GPT/SoVITS 权重按后缀从角色 authored 目录及子目录发现；桌面保留播放设置，合成按角色解析 |
| `/chat-mode`、`/chat-style`、`/chat-multi-message`、`/output-segment-enforce` | 对话行为和输出兜底 | 桌面可见设置必须与后端读写接口同单更新 |
| `/scheduler/*`、`/system/meta-mode`、`/coplay/*`、`/settings/relay`、`/settings/screen-peek` | 调度、安全模式、陪玩、中继、屏幕查看 | 主要是管理面或本地设置；danger 常驻到手动关闭，忽略 ttl；不能只改 config 而没有 effective-state/观测 |

### 3.5 管理、观测和外部集成

| 路由族 | 用途 | 状态 |
|---|---|---|
| `/status`、`/system/health`、`/system/logs`、`/system/reload`、`/system/data-path` | 启动、健康、日志、数据根和热重载 | `admin-only` / read scope；客户端只消费明确允许的诊断字段 |
| `GET /logs/runtime-warnings` | WARNING+ 轮转 JSONL 只读查询（UTC 时间窗 / 级别 / logger / 分页） | `current`；`admin`；管理面错误日志页消费；不接受文件路径；桌面/手机不消费 |
| `/observability/*`、`/observe/*`、`/debug/*`、`/provenance/*` | API 调用、stimulus、runtime signal、recall、来源和落盘追溯 | `current`；新增落盘状态必须增加只读观测端点 |
| `/observability/dream-settings` | Dream settings 归属：effective char、canonical 是否存在、legacy 资格 | `current`；`state.read`，无正文；桌面/手机不消费 |
| `/observability/listening`、`/listening/history`、`/listening/notes` | 工单 260 D 听歌账本只读观测 | `current`；前者 `state.read` 仅元数据（无标题/注释/occurrence 正文/音频）；后两者 `memory.read`。桌面/手机本轮不消费；E 才接播放宿主 transport |
| `/observability/memory-event-ledger` | Memory Event 双写成功率、失败计数、角色/realm 聚合，以及热路径/来源拒绝计数 | `current`；后端 `state.read` 观测面，进程内脱敏计数，桌面/手机不消费 |
| `/settings/event-context-observer`、`/observability/event-context` | Brief 217 入口事件→turn→evidence 身份链的默认关闭旁路观测控制与汇总 | 管理面 Runtime Config 提供前者的 `admin` 热切换 `disabled/observe`；后者 `state.read`，无桌面/手机新协议；仅聚合、状态码和延迟桶，不返回正文、完整 ID、用户 ID、媒体或路径 |
| `/memory-events/search`、`/memory-events/{event_id}`、`/memory-events/{event_id}/window`、`/memory-events/{event_id}/related`、`/memory-events/query-trace`、`/memory-events/lineage/*`、`/observability/memory-event-edge-proposals`、`/observability/memory-event-shadow-recall` | Memory Event 证据账本的 scoped 只读检索、受控 topics、确定性关联边、派生记忆血缘、脱敏查询审计、候选边调度和 shadow recall 观测 | `admin-only`；前者需 `memory.read`，请求必须显式 `uid + char_id + realm=reality`，`related` 对同一邻居保留兼容首关系并返回完整 `relations[]`；两类观测需 `state.read`，候选边只含 run/budget、发现和超时计数，shadow 只含事件/turn 覆盖、mapped/unmapped、超时指标和待批准 `retirement_draft`（`used_as_gate=false`）。默认过滤 `web`/`dream_echo`/`coplay`，管理员只能以显式 `source` 查看隔离证据，响应保留 source 标签；lineage 仅消费落盘的事件 ID，旧数据/已删除事件为 `legacy_unknown`，dry-run 不写回；管理面消费，桌面/手机不消费，不进入 prompt 或 tool loop |
| `DELETE /memory-events/{event_id}`、`GET /observability/memory-event-migration` | Memory Event 10 的可逆遗忘与迁移进度 | `admin-only`；前者需 `admin`，只墓碑化正文/媒体引用并保留关系边（返回 `derived_memories` 为 S4b 级联真实摘要：dossier/mid_term/episodic/storyline 可逆失效，无 lineage 存储列入 `manual_review`；台账观测 `GET /observability/memory-invalidations`，`memory.read`），后者需 `state.read`，返回无正文的计数、当前/旧 Markdown 来源覆盖、`inventory_only` 资产摘要和待批准 `retirement_draft`；桌面/手机不消费，管理面事件证据页消费，物理删除为 `disabled_pending_owner_policy`。阈值未批准前不得删旧召回 |
| `/spend/*`、`/autonomy/*`、`/debug/user-hidden-state`、`/deployment/*` | 支出、主动性、隐性状态、部署能力观测 | 以管理面为主；客户端只能读已脱敏投影 |
| `/auth/*` | token 创建、轮换、禁用、whoami、profile | `admin-only`；任何客户端都不应回显完整 token |
| `/integrations/diary/sync*`、`/integrations/*`、`/v1/owner/turns*` | Obsidian 镜像、外部刺激、远程 owner turn | `current`；远程 HTTPS/WSS、重启幂等和跨设备仍需真实验收 |
| `/integrations/companion/events` | Independent Companion opportunity/phone ingress and optional HTTP reply | `current`；`companion.write`，严格 v1 body，服务端固定 owner/char/channel/origin/trust/tool policy，reply 不 fanout |
| `/observability/companion-events` | Companion receipt/session/count/latency projection | `current`；`state.read`，只返回 hash/truncated opaque IDs 和脱敏 metadata |
| `/user-data/assets*`、`/users/*`、`/relations/*`、`/relationship-facts/*` | 用户 authored 资产、用户画像和关系 | 管理面/受控写入；保留旧读路径，不在客户端直接改文件 |

## 4. 核心请求/响应合同

### 4.1 Reality chat（桌面与手机共用 pipeline）

```json
{
  "message": "用户消息",
  "reply_to": {
    "text": "可选的被引用文本",
    "ts": 1770000000
  }
}
```

响应的稳定字段：

```json
{
  "reply": "助手正文",
  "emotion": "可选情绪标记",
  "turn_id": "opaque-correlation-id",
  "msg_id": "opaque-correlation-id"
}
```

`reply_to` 可省略；旧后端忽略它时，客户端必须退化为普通消息。`msg_id` 缺失时才允许
短时内容指纹兜底，不能把指纹当正式协议键。body 不接受权威 `char_id`；固定会话由
`X-Presence-Session` 提供，见 [session-scope-contract.md](session-scope-contract.md)。

### 4.2 Mobile durable queue

```text
GET /mobile/poll?limit=20&after=<lastAckedSeq>&wait=<0..60>
→ { ok, active, messages, count, cursor, error? }

POST /mobile/ack
{ "ack_seq": 42 }
→ { ok, remaining, error? }
```

队列消息至少包含 `id`、`seq`、`content`、`user_id`、`timestamp`，可带 `char_id` 和
`behavior`。`poll` 不销毁消息；只有 ack 成功后后端才清理已确认范围。前台和后台必须
共享 `lastAckedSeq`、`seenMobileMessageIds` 与同一去重顺序。`seq` 是 origin+owner 共享
游标，不是 per-char cursor：可按 `char_id` 显示过滤，但不得跳过未消费角色却推进
`ack_seq`。拟议规则见 [session-scope-contract.md](session-scope-contract.md) §5。

### 4.3 Sensor 两条接口不能混用

`/sensor/push` 是手机周期性客观指标上报；`/sensor/realtime` 是桌面/手机实时上下文快照。
前者的字段可为 `steps`、`battery`、`location`、`screen_sessions`，后者包含受窗口和隐私
策略约束的 `input`、`focus`、可选 `screen`。把两者合并会破坏 health state 与 realtime
snapshot 的不同保留/隐私语义。

### 4.4 Dream / 群梦

- `/dream/enter` 冻结本场 mode；`/dream/chat` 不得把 Dream 消息写回 Reality transcript。
- `/dream/wake` 是软挽留闸门；确认后 `/dream/resume` 恢复，强退仍由 `/dream/exit` 完成。
- 群梦使用 `/group/{id}/dream/*`，状态、设置、发送、退出与 transcript 是独立域；群梦
  回复由 WS round/stream/channel 帧或 transcript 轮询承载，不改写单人 Dream 协议。
- 回放接口只读，不启动 pipeline、TTS、实时去重或状态写入。

## 5. 桌面 WebSocket 与 Tauri IPC

### 5.1 当前桌面 WS v0.1

2026-10-18 desktop current / observe：原生 bridge 启用 native-tls，WSS 使用系统证书校验。
默认或空白 websocketBase 由 backendBase 推导（HTTPS→WSS，保留端口与路径前缀），非默认
自定义 WS 地址保留；首启/连接设置页联动默认地址，保存后自动重连，Ribbon 等 hello_ack。
Bearer/ws.desktop、消息、ack、TTL、后端连接观测和手机 HTTP poll/relay 均无变更，未新增
控制面开关或持久台账。真实云端证书/反代/心跳/主动推送验收 observe；桌面工单为
`Emerald-client/cc-tasks/2026-10-18-remote-websocket-status.md`。

连接：`ws://127.0.0.1:8080/ws/desktop`（生产以本地配置为准），Rust bridge 使用 Bearer
header。当前消息全集：

| 类型 | 方向 | 关键字段 | 处理 |
|---|---|---|---|
| `hello` / `hello_ack` | 双向/服务端 | `client`、`version` / `server_version` | 建连握手 |
| `channel_message` | 服务端 → 桌面 | `content`、`msg_id`、可选 `domain`、`char_id`、`round_id`、`sticker` | canonical 气泡；桌面回 `ack ok:true` |
| `message_segments` | 服务端 → 桌面 | `content`、`segments`、同一 `msg_id` | 叙事分段增强，不能重复追加 canonical |
| `message_stream_start/delta/end` | 服务端 → 桌面 | `msg_id`、`delta` | 流式临时气泡；最终由 canonical 收口 |
| `action` | 服务端 → 桌面 | `msg_id`、`action` | 执行后回 `ack` / `nack` |
| `group_round_start/end` | 服务端 → 桌面 | `round_id`、`group_id`、可选 `domain` | 群聊/群梦轮次边界 |
| `tool_status` | 服务端 → 桌面 | `status_id`、`kind`、`label`、`ttl_ms` 等 | 只显示 NOW 动向，不写聊天历史 |
| `ping` / `pong`、`ack` | 双向 | `msg_id`、`ok`、可选 `error` | 保活和动作确认 |

当前 action allowlist 是：`minimize_window`、`open_url`、`show_notify`、
`media_play_pause`、`play_netease`、`dream_invite`、`toy_invite`、`presence_nag`、
`avatar_directive`。缺少动作名、参数非法、未知动作或执行失败都必须回 `ok:false`；不得
把 LLM 文本反向解析成动作。

以下目标仍未实现，属于 `roadmap`：`assistant_message`、`state_update`、`user_message`、
`client_event`、统一 `v/ts/payload` envelope 和 capabilities 协商。当前不能让任一端单边
发送这些类型。

### 5.2 Tauri IPC（WebView ↔ Rust）

| IPC 族 | 代表 command | 后端接口/边界 |
|---|---|---|
| 对话/历史 | `send_chat`、`desktop_wake`、`load_history`、`load_chat_log_dates`、`load_chat_log_day` | `/desktop/chat`、`/desktop/wake`、`/memory/*`、`/chat-log/*` |
| 状态/内容 | `load_garden_state`、`load_diary_list`、`load_diary_entry`、`load_mood_state`、`load_activity_state`、`load_sensor_realtime` | `/garden/*`、`/diary/*`、`/mood/*`、`/activity/current`、`/sensor/realtime` |
| 原生 WS | `native_ws_connect`、`native_ws_send`、`native_ws_disconnect` | `/ws/desktop`；Rust 通过 `client-ws-message` / `client-ws-close` 事件转给 WebView |
| Dream/群梦 | `dream_*`、`dream_group_*`、`get_prompt_assets`、`patch_prompt_assets` | `/dream/*`、`/group/{id}/dream/*`、`/settings/prompt-assets` |
| 活动/群聊 | `activity_*`、`group_*` | `/activity/*`、`/group/*` |
| 运行设置 | `get/set_chat_*`、`get/set_model_routing`、`get/set_desktop_tts`、`get/set_tool_loop_settings`、`get/set_thinking_settings`、`get/set_output_segment_enforce_settings` | `/chat-*`、`/settings/model-routing`、`/settings/tts-*`、`/settings/tool-loop`、`/settings/thinking`、`/output-segment-enforce` |
| 资产/本地资源 | `save_avatar`、`load_avatar`、`list_themes`、`read_theme_css`、`list_layouts`、`list_live2d_models` | 本地 app data / 打包资源；不属于后端 REST |
| 本地配置/同步 | `load_public_client_config`、`get_token_status`、`test_backend_auth`、`save_client_config`、`diary_sync::*` | 本地 `config/client.local.json` 与 `/auth/whoami`、`/integrations/diary/sync*` |

WebView 只能通过 Tauri command 触发后端请求；token 不进入 React state、URL、WS query 或
前端日志。任何新增 command 必须同时更新桌面 `docs/backend-integration.md` 和本总账。

## 6. 手机接口与 Android MethodChannel

### 6.1 Flutter 后端调用分组

`BackendClient` 当前覆盖：

| 分组 | 路由 |
|---|---|
| 主对话/队列 | `/mobile/chat`、`/mobile/activate`、`/mobile/deactivate`、`/mobile/poll`、`/mobile/ack` |
| 历史/只读 | `/chat-log/*`、`/diary/*`、`/garden/state`、`/mood/state`、`/activity/current` |
| Dream | `/dream/state|enter|chat|exit|stats|wake|resume|settings` |
| Prompt/语音/上传 | `/settings/prompt-assets`、`/lorebook*`、`/jailbreak-entries*`、`/tts/synthesize`、`/upload/ingest`、`/transcribe` |
| Sensor/诊断 | `/sensor/push`、`/sensor/realtime`、`/sensor/behavior/status`、`/system/data-path`、`/system/meta-mode`、`/status`、`/characters/active-info`、`/phone_control/status` |
| 活动 | `/activity/reading/*`、`/activity/gomoku/*`、`/activity/chess/*`、`/activity/dream_seed/*` |
| 群聊/群梦 | `/group/*`、`/group/{id}/dream/state|enter|send|exit|transcript` |
| 手机自动化 | `/phone_control/step`、`/phone_control/debug/start`、`/mobile/push` |

上述路由中，`/system/data-path` 是 admin-only 诊断；mobile token 得到 403 是预期，不应
为了“能力检查全绿”而扩大 mobile token scope。

### 6.2 `presence_mobile/settings` 原生桥

当前稳定 channel 名是 `presence_mobile/settings`。它不是后端 REST 的替代品，而是 Flutter
与 Android 原生能力的本地 IPC：

| 能力族 | 代表方法 | 规则 |
|---|---|---|
| 后端/凭证/语言 | `get/setBackendBaseUrl`、`get/setAdminToken`、`get/setOwnerUserId`、`get/setAppLanguage` | token 优先 secure storage；不写进可 track 源码 |
| origin/安全策略 | `getTrustedCleartextOrigins`、`addTrustedCleartextOrigin`、`isAllowedBaseUrl`、`normalizeOrigin` | 公网 HTTP 拒绝，私网明文需确认 |
| relay | `get/setRelayBaseUrl`、`get/setRelayToken`、`get/setRelayTopic` | relay token 与后端 API token 分离 |
| durable queue | `get/setSeenMobileMessageIds`、`get/setLastAckedMobileSeq` | 先落库/去重，再 ack，再推进 seq |
| 后台服务/观测 | `start/stopBackgroundNotifications`、`isBackgroundNotificationServiceRunning`、`getBackgroundPollStatus`、`getRelayConnectionStatus`、`getLastOverlayError`、`getNotificationGateStatus` | 只反映 Android 服务/闸门状态，不代替后端观测 |
| 屏幕/设备 | `captureScreenContext`、`captureScreenContextForUpload`、`readBatteryPercent`、`readTodaySteps` | 敏感页面 fail-closed；上传开关独立存在 |
| 用户确认能力 | `showFloatingBubble`、`showOrderBubble`、`lockScreen`、`requestOverlayPermission`、`requestDeviceAdmin`、`requestAccessibilityPermission` | 锁屏、购物、辅助点击必须用户确认 |
| 文件/语音/外观 | `pickUploadFile`、`pickPdfFile`、`pickUploadImages`、录音方法、`playTtsAudio`、头像/主题方法 | 本地能力，不自动获得后端写权限 |

`yexuan_memery` 仅是历史 `SharedPreferences` 存储名，不是当前 channel 名；修改 channel
字段时必须同时更新 Dart、`MainActivity.kt`、原生服务和协议文档。

### 6.3 Relay signal-only

后端向 `<relay-base-url>/<topic>` 发布：

```json
{
  "id": "message-id",
  "seq": 42,
  "user_id": "<owner_user_id>",
  "timestamp": 1770000000,
  "signal": "new_message"
}
```

Android 收到 SSE 后必须回源 `GET /mobile/poll?after=<lastAckedSeq>`，中继不得承载正文或
`behavior`。中继断线时由 `AlarmManager` 做补偿 poll；这条补偿路径与前台 poll 共用去重、
ack 和游标推进，不得另造一套消息真值。

## 7. 设置面、观测面和功能闭环

### 7.1 当前控制面映射

| 功能 | 后端设置/观测 | 桌面 | 手机 | 结论 |
|---|---|---|---|---|
| 模型路由 | `/settings/model-routing`、`/model-presets/routing-profiles` | 只读当前方案；在管理面修改绑定、改名/删除 profile、选 `default_preset` 与失败兜底。`rpg_kp` / `sensor_judge` / `monologue` 仅管理面 Routing Profiles 可配，客户端不新增开关；失败兜底不进桌面/手机设置 | 不持有 provider 密钥 | 当前边界完整 |
| TTS | `/tts-config*`、`/settings/tts-*`、`/tts/synthesize` | 播放/自动播放设置和桥接 | 合成/播放能力 | provider 管理面与客户端播放分离 |
| tool loop / thinking / 输出兜底 | `/settings/tool-loop`、`/settings/thinking`、`/output-segment-enforce` | 保留协议桥；思考编辑在管理面模型连接页，桌面不新增设置 | 无同等编辑面 | 新增字段必须同步管理面，不要往桌面塞开关 |
| Reality / Dream Prompt 资产 | `/settings/prompt-assets`、`/dream/settings` | Reality 启用组合迁管理面；世界书/破限 label 为显示名，PATCH 仍提交 id；Dream 设置 per-character，无新客户端 UI | 受限选择/编辑 | 不能交叉提交字段；observe：手机若展示 stem 需改消费 label；Dream settings 消费者需按角色回归 |
| sensor / screen peek | `/sensor/realtime`、`/sensor/behavior/status`、`/settings/screen-peek`、`/perception/visual/config` | 本地采样 + 后端 opt-in | screen upload 开关 + 原生过滤 | 任何扩大采集范围的改动都需隐私回归 |
| 危险模式 | `GET/PATCH /system/meta-mode` | 管理面功能与行为及 device-policy 常驻开关 | 无 hardware 写权；若仍传 ttl 被忽略 | danger 保持到手动关；observe：手机旧 TTL UI |
| mobile proactive delivery | `/mobile/*`、`/settings/relay`、`/observability/*` | 不消费 mobile queue | 前台 poll + Android relay | relay 只 signal，正文回源 |
| scheduler/autonomy | `/scheduler/*`、`/admin/autonomy/*`、`/observability/autonomy-opportunities` | 管理面显示 24h/7d 无正文漏斗 | 只接收结果 | 不在客户端复制触发规则；主动正文仍由后端 `talk_owner` 投递 |
| 花园/日记/hidden state | `/garden/state`、`/diary/*`、`/debug/user-hidden-state` | 只读 UI | 只读 UI | 写接口和长期状态仍由后端拥有 |

“后端存在配置字段”不等于“已经有用户可用设置 UI”；“有设置 UI”也不等于“有有效状态
观测”。新增或修改功能必须在这三列逐项给出结论。

### 7.2 必做调用链回归

每次小功能增、减、改，都必须沿以下链路检查：

```text
输入/触发器
  → 后端 router / pipeline / queue / WS
  → 认证 scope、设置开关、effective state、观测端点
  → 桌面 Tauri IPC / React 或手机 BackendClient / Android service
  → 去重、ack、生命周期、fallback、错误处理
  → 原功能与相邻功能的回归测试
```

至少要回答：

1. 是否改变了已有调用方的路径、字段、状态枚举、关联键或时序？
2. 是否影响其他通道、Dream/Reality 隔离、后台队列、WS 重连、锁、TTL、权限或数据保留？
3. 是否需要管理面板的设置开关、只读观测、effective-state 或审计记录？
4. 桌面和手机是否各自需要功能设置、能力降级、错误文案或协议字段同步？
5. 若未做全，是否已在对应仓库 `docs/known-issues.md` 和本总账标为 `open`？

## 8. 本次自查结论（2026-08-11）

### 已补齐的文档问题

- 将三仓 HTTP、WS、Tauri IPC、Android channel、relay 和设置/观测关系集中到本文件。
- 补记移动端实际调用但原移动接口表遗漏的 `/sensor/push`、`/tts/synthesize`、活动、群聊、
  群梦、诊断和 phone-control 路由。
- 明确区分 `/sensor/push` 与 `/sensor/realtime`，避免后续把两种保留语义合并。
- 明确当前桌面 action 是 9 类、v1 WS 是 roadmap；不再把 v1 目标误写成现行接口。

### 当前仍未做全的功能

| 状态 | 缺口 | 影响和下一步 |
|---|---|---|
| `open` | sensor signal-first 尚未恢复 action payload | 文字 signal 可进入 autonomy，但 `pet_emote` / `notify` / `execute` 不能沿该链自动执行；需另立 payload、危险模式、桌面/手机协议和验收，不能恢复已删除的直发 |
| `open` / `roadmap` | 支出意向单没有公开读面 | confirm/reject writer、购买执行器和商家 adapter 仍不存在（Brief 63/64/226）。预留 `GET /spend/mandates` 已删；`/spend/ledger`、`/spend/budget`、`POST /spend/check` 保留。历史 `mandates.jsonl` 不由代码清掉。客户端不能猜路由补写 |
| `open` | 桌面 Reality park/退梦 flush 仍缺真实后端跨进程验收 | 静态实现存在，但需真实 WS 注入确认 Dream 不显示、退梦只 flush 一次且分段不重复 |
| `post-v0.1` | 桌面 v1 WS envelope、`user_message`、`client_event`、`state_update` | 当前 HTTP `/desktop/chat` + legacy WS 是正式协议，不应半接入新协议 |
| `post-v0.1` | 桌面花园 harvest/vase 详情与交互、日记 `emotion` 数据 | 当前接口/UI 只保证槽位、正文等已有字段；需先冻结后端 schema 再做客户端 |
| `open` | 桌面 macOS 真人冒烟和真实 Tauri/Live2D/WebGL 验收 | Windows 静态检查不能替代 macOS/真实窗口证据 |
| `observe` | 手机重启后后台通道不自恢复 | 当前能力页可发现失活；若要求自恢复，需 boot receiver 和闹钟恢复工单 |
| `open` | 手机 `app_shell.dart` 仍有结构债 | 主要影响维护性，但新增领域功能仍应走 controller/widget，不再回流领域状态 |
| `environment` | 当前机器 Flutter tester 曾在断言前断开 | `flutter analyze` / APK build 不能替代可执行 widget test，须在 tester/回环问题修复后重跑 |
| `docs-drift` | 三仓局部文档仍可能漏记新增调用点；本次已补移动 `/sensor/push`、`/tts/synthesize` 等接口 | 后续接口变更继续以本总账为入口，并同步 OpenAPI、后端管理面、桌面/手机调用点 |

这些项目不是本次文档任务擅自扩大的实现范围；它们是按代码、现有 `known-issues` 和三仓
接口调用点复核后保留的未闭环项。完成后应逐项更新状态，不要删除历史证据。

## 8.1 管理面板 native bridge（Brief 194）

管理面板的 no-proxy 浏览器入口由 `Emerald-client` Tauri Rust 拥有：桌面端临时启动仅绑定
`127.0.0.1` 的随机端口和内存 capability，将浏览器 HTTP 请求转发到当前保存的 `backendBase`。
上游使用 Rust `reqwest` `.no_proxy()`，不会改变后端监听地址、鉴权 scope、token 传递方式或
普通 tailnet/browser 直连路径。bridge 不是新的 backend transport 或鉴权边界，浏览器仍自行
携带 scoped token；手机端不继承该入口，状态为 desktop-only。

当前管理面板代码只使用 HTTP fetch，未发现管理面 WebSocket / SSE 消费者；WS relay 因此保留为
后续 roadmap，不把它写成现行协议。bridge 的状态由桌面端命令管理，不产生后端落盘状态或新增
观测端点。实机系统代理开启下的 Windows 浏览器 whoami、设置读写和上传验证仍标记为 `observe`。

## 9. 维护规则

1. 后端先改 router/contract，再更新本文件、`docs/api-reference.md` 和对应客户端文档。
2. 改桌面 HTTP、WS 或 IPC 时，至少同步 `Emerald-client/docs/backend-integration.md`、
   `Emerald-client/docs/protocol-v0.md`（若涉及消息）和本文件。
3. 改手机 HTTP、relay、sensor 或 MethodChannel 时，至少同步
   `Emerald-mobile/docs/backend/integration.md`、`docs/protocols/mobile-channel.md`、
   `docs/protocols/relay-publish-contract.md`（若涉及中继）和本文件。
4. 新增落盘状态、trace、队列或台账时，必须同单提供按敏感度授权的只读观测端点。
5. 新增功能开关时，必须说明默认值、作用域、effective state、管理面入口，以及桌面/手机
   是否需要对应设置；不把“配置存在”写成“用户可配置”。
6. 三仓都必须维护本总账入口；若跨仓文件位置变化，先更新链接和权威来源，再改调用方。
# Brief 214 / MER-09 backend-only closure

No desktop or mobile wire contract changed. Existing `memory.read` and
`state.read` scopes remain in force. Storyline admin projection now exposes a
redacted aggregation status, cursor version, inbox count, and consumed count;
it does not return prompts, raw material, or complete receipt IDs. Memory Event
migration/shadow/proposer/ledger observability remains backend-only and
content-free. The four evidence relations without complete production
producers remain `roadmap`, not advertised as cross-client capabilities.

# Brief 215 / MER-10 backend-only post-gate closure

No desktop, mobile, WebSocket, or relay contract changed. The storyline admin
projection now reports cursor v3 with separate canonical/legacy checkpoint
summaries, bounded receipt count, inbox pending count, and content-free latest
aggregation success/failure state. Migration observability distinguishes plan
and ledger duplicate/conflict counts plus explicit read-only comparison
status. Shadow observability retains bounded timeout/busy/cancelled outcomes;
proposer observability adds content-free source-policy input/filtered counts.
All remain under the existing `memory.read` or `state.read` scopes, and no
prompt text, evidence body, or complete receipt/event-ID inventory is exposed.

# Briefs 219-222 / RPG Dream backend contract

`GET /dream/capabilities`, `GET /dream/rpg/state`, and
`GET /observability/dream-rpg` are backend contracts only. `POST /dream/enter`
accepts `dream_mode="rpg"` with a required existing Scenario `script_id`; while
active, `POST /dream/chat` returns `RPG_ENDPOINT_REQUIRED` (409). The v1
gameplay, transcript, correction, archive, and capability endpoints are
backend REST contracts documented in `docs/rpg-dream-api.md` and
`docs/rpg-dream-client-guide.md`. Desktop remains **open: client not
implemented** and must consume generated OpenAPI; mobile remains **open: no v1
UI consumer**. There is no RPG WebSocket or relay contract.

# Brief 216 / MER-11 backend-only control and observability closure

No desktop, mobile, WebSocket, relay, or channel contract changed. Admin Runtime
Configuration now distinguishes desired/effective state for shadow recall and
the relation proposer; Model Routing separately exposes the effective proposer
category route. The Memory Event evidence page consumes the existing scoped
`state.read` endpoints for content-free run, budget, timeout, source-policy,
mapping, coverage, and latest-run metrics. Empty scopes are reported as not run.
Both features remain off by default; shadow never enters the production prompt,
and proposer rows remain unreviewed candidates rather than deterministic edges.
| `/settings/event-context-observer`, `/observability/event-context` | Brief 217 identity soak control and durable aggregation | Admin Runtime Config exposes `disabled`/`observe`; no desktop/mobile protocol. `admin` writes and `state.read` reads redacted readiness, linkage, and latency only |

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
只读核对输入法真实 v2 代码，未跨仓修改。详细协议与限制见 docs/ime-ingest.md。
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

`current`（2026-09-12）：维护机读取服务改用 Windows 原生进程，继续使用原有本机地址和 HTTP detail schema，管理面及桌面/手机协议无变更；真实登录、正文及评论读取通过。`observe`：本地服务需手动启动，无后端启停联动，原生聊天入口尚未实测。部署说明见 `docs/xiaohongshu-reader.md`。

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
新增管理面本地托管配置和 admin-only 安装/扫码接口；无 desktop/mobile/QQ payload 或通道变更。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/xiaohongshu-reader.md。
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

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. Image ingest distinguishes `dependency_unavailable` from `invalid_image`. See backend docs/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.


## IME reception visibility (2026-09-11)

current: Navigation explicitly labels IME. The admin-only inbox includes device-filtered, pagination-independent draft/test counts and latest draft update time; no new storage. Existing local non-test drafts confirm reception. Browser cache-cleared verification used real assets and synthetic API data.

roadmap: Character consumption remains disabled/unimplemented. Use short-lived, source-attributed summaries, exclude test and companion-chat duplicates, preserve uncertainty; never equate draft text with sent messages or stable user facts. See docs/ime-ingest.md. Physical phone offline retry remains observe.

## 生活记录真机补传与手机时间显示（2026-09-11）

- `current`：手机新增本机 showChatTime 外观偏好，默认开启；无后端/桌面总开关或 mobile 消息字段变化。手机同步忙时合并保存触发，缓存错误不阻断发送；原生按序批量补传（200 项/60 秒预算），foreground_only 等待不阻挡前台恢复。沿用现有 scope、origin+owner 隔离、operation_id、revision、ack、SQLite outbox 和 snapshot/observability，无新队列或通知路径。
- `observe`：正式手机原显示 3 个待办，后端 enabled=false 阻挡上传。用户授权后仅通过 /settings/life-records 开启 enabled，GET 回读 effective=true，其他设置原值保留。已验证 2 次图片上传回执；另一次本机修改为 revision 冲突，保留本机内容。手机 1.0.1+38 同签名覆盖及时间开关重启保存已验收；Flutter 154 项与 Android LifeRecordsTest 19 项通过。
- `open`：两张真实图片的识别任务 failed / ValidationError，额外不提交结果的识别诊断返回 JSONDecodeError；真实模型结构化输出尚未通过，不应标记为识别完成。后端需提供脱敏校验字段、独立提取 schema 与稳健解析后走原重试入口。
- `open`：手机冲突 UI 只有采用电脑版本，缺保留本机修改的合并入口；未经用户确认不得丢弃本机操作。生活记录页暗色自定义主题下说明文字低对比度。真实 Doze、断网恢复和新图端到端保存即传仍为 observe。


## 用户称谓接线补充（2026-09-11）

current：复用 GET/PATCH `/users/{user_id}/pronoun`（admin），默认“她”，允许“她 / 他 / 祂 / TA / 它”；管理面「个人设置 → 用户称谓」编辑，保存后下一次组装生效。GET 返回有效称谓，原始配置可经 `/users/{user_id}/facts` 观测。Reality 身份约定、事实边界、长期观察、日记/历史/重点事实框架使用所选称谓；显示名及多人 speaker 归属保留。引用、角色卡、历史正文不做全文替换。未新增配置源、存储或网络调用。

桌面使用现有 openAdminPanel 管理面桥，手机 `/mobile/chat` 继承后端组装；无新 WS/IPC/ack/TTL/锁或通知协议。手机原生称谓编辑及 Dream 专项称谓统一为 roadmap；真实模型文风、双端真机体验为 observe。

thinking 原生提示标题改为【你们约定的思维链thinking输出方式*特调】，保留原有文风正文与执行闸门。

## Desktop pet paragraphs (2026-09-12, partial)
Desktop reuses call-window newline normalization and queues canonical message paragraphs,
with msg_id deduplication and first-paragraph stickers. The composer shortcut caption is removed.
No backend/mobile settings, persistence, HTTP/WS or ack contract changes.
observe: native Tauri, TTS duration and character-switch queue behavior remain unverified.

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
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 48 evaluations/day,
global proactive gap 45 minutes; daily talk cap 8 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
Screenshot planning remains separate: desktop visual sampling is shadow-only and local consent is off;
mobile offers a text snapshot, not this requested on-demand image capture. See desktop docs/proactivity-2026-09-12.md.


## 按需截图三端接入（2026-09-12，partial）

详见仓库 `docs/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。

## 截图设置位置与样式修正（2026-09-12，partial）

手机按需截图开关移到 SettingsPage 的系统配置分组，复用 SettingsRow + Switch；能力权限页仅显示 CapabilityRow 状态标记，不再显示灰色禁用开关。系统配置中的权限操作子页不重复放置截图开关。桌面按需截图使用与“允许视觉观察”一致的左侧标题/说明、右侧滑动开关布局。两端 AGENTS.md 已写入复用周围 UI 风格约定，手机额外明确设置与权限观测边界。

三面检查：后端管理开关、effective state、观测端点、截图请求/TTL/去重和原生授权闸门不变。本次仅移动本机设置入口和统一控件；手机可先保存本地授权，实际截图仍须 Android 11+、无障碍及未锁屏。真实手机更新安装后的交互验收仍 open。

## 生活记录描述优先闭环（2026-09-12）

current：diet/cart → vision，bill → OCR；普通聊天图片路由不变。GET capabilities/settings 增加 recognition_routes（逐类 route/configured/effective/blocking_reason）；record 增加服务端只读 recognition_description/recognition_format/recognition_route，保留 schema_version=1 的可选字段兼容性。旧客户端保存不清理识别证据，用户分类/日期/备注不被识别覆盖。可读散文与部分 JSON 接受，空结果失败；过期租约、删除和分类变更有保护。

手机 Flutter 列表/编辑页展示描述，Android 原 JSON 缓存/merge/ack 保留扩展字段；后台服务、token/scope、关联键、revision 冲突与聊天中继保持原路径。桌面继续打开管理面，未增加原生设置。角色工具返回备注及未经确认的识别描述。管理页清缓存浏览器实测，后端 34 项、Flutter 16 项定向回归通过。

observe：手机新包真机展示/后台同步、真实 OCR 连接未完成；open：手机冲突保留本机修改合并入口；roadmap：桌面原生记录列表与跨端原图下载。此条更新 2026-09-11 识别错误条目的实现状态，不将配置就绪等同真实识别完成。

## 管理面样式定稿实施（2026-09-12）

灰绿状态色、中性按钮、分隔线设置区、复杂表单折叠及 JSON 填表已接入；观测与工具页复用现有 state.read 全局状态表。原保存 API、客户端管理面 bridge 和手机消费路径不变。
current / open / roadmap / observe 与验证证据见 [admin-design-implementation.md](admin-design-implementation.md)。
roadmap：逐请求的视觉、权限、队列、发送、ack/TTL 尚未合并入十类全局状态表，不能据此宣称端到端链路全部可观测。observe：原生容器与真实服务未联调。
# 聊天工具分类发现（2026-09-13）

`current`：QQ/desktop/mobile 共享 Path C 的分类按需加载；内部 `load_tools_<category>`
仅加载 schema，不发业务活动/确认/WS/poll 消息。原 REST、IPC、scope、ack、TTL、锁、
通知和中继合同不变。管理面保留原权限/角色/预设/预算控制，客户端不复制授权判断。
`GET /observability/runtime-signals`（state.read）增加 `tool_loop_discovery` 聚合信号，
不新增落盘。详见 [tool-discovery.md](tool-discovery.md)。
`observe`：真实模型网关及 QQ/原生桌面/手机端到端验证，不能用 mocked 测试替代。

## 工单 250.4：夜间自主截屏（后端策略）

current：本地 00:00–08:00 且无心跳 <30 秒、空闲 <300 秒、available 的设备时，
自主 schema 隐藏 observe_user_screen，系统提示去掉截屏引导，执行前复查。
现有 GET /admin/autonomy/tools 用唯一 AutonomyToolDecision（allowed / decision_source / denial_reason=night_no_active_device）解释拒绝，
设备观测仍用 GET /perception/screen/status。不增加 REST/WS 字段、设置或落盘；
普通聊天 Path C、peek_screen_content、talk_owner 原门控不变。
已核对 desktop visual 与 Android ScreenObservationClient 的 poll/result 和本地授权链。
observe：两端真实锁屏、输入事件与后台生命周期验收未执行，沿用按需截图专题的 open 项。

## 工单 253.3 聊天产物验收（current / observe）

三个产物工具及 owner-turn → turn sink → desktop/mobile payload 已接入；下载 chat scope，观测 state.read。HTML 预览为 sandbox iframe，响应与 srcdoc 内置 CSP 禁止脚本和联网。桌面 live 卡片实现，手机 UI 与历史卡片重放为 roadmap。后端相关回归 103 通过；两条既有全站 i18n 测试因 IME/生活记录裸文案失败，非产物页。桌面定向 5 项、build、cargo check 通过。隔离管理面硬刷新后 HTML 预览可见且测试脚本未执行；下载 HTTP 内容/鉴权通过，内置浏览器点击无报错但下载事件未返回，文件保存与原生 Tauri 实测为 observe。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

### Brief 253.5 drinking — current

GET /observability/drinking（state.read）返回当前角色强度、decay_per_hour、effective 和阻断原因；管理面「存在」可见。聊天仅明确邀请才暴露工具，桌面沿用 perform.posture/energy，手机无新增字段或设置。真实桌面动作表现 observe。

### 工单 260 A–G audio + music foundation — freeze + analyzer + speech + ledger + player + tools + admin surface

`freeze`：后端合同 `audio-music-perception.v0`（`core/audio_music_contract.py`）。
B `current`（后端内部）：`core/audio_analysis.py` 共享 PCM WAV 解码与 speech/music 特征。
C `current`（后端）：`audio_music.speech_analysis` 默认关；开启后扩展同一
`audio_perception_id` 凭据与 `3.8_audio_impression`，`/transcribe` 对外仍只返回
`text`/`tone`/`audio_perception_id`。
D `current`（后端）：听歌账本 / 注释 / 统计与 redacted 观测。
E `current`（后端管理面）：`core/player_adapter.py` + 管理面 HTMLAudioElement 宿主。
`GET /player/state` 为 `state.read`；bind/command/event/library/upload/audio 为 `admin`。
F `current`（后端内部）：六项听歌工具 + `source=music_playback` 候选；无新 REST/WS/权限。
G `current`（后端管理面）：四路 `audio_music` 开关进入 `/settings/feature-flags`；
`GET /observability/listening` 增补开关 effective 与 adapter 元数据，不含注释/正文。
管理面新增观测页 `observe-listening`。无新桌面/手机 REST、WS、IPC、poll、ack、TTL、
权限或设置。不扩展 v0.1 desktop action allowlist。手机保持 253.6 转写凭据兼容，
不增加手机播放器。网易云 `play_netease` 与 `media_play_pause` 仍是独立桌面动作。
TTS 播放队列不是音乐宿主。正式后续 transport 仍预留 `ws.desktop`。精确 schema/scope
见 [audio-perception.md](audio-perception.md)。

### Brief 253.6 audio perception — current / observe

admin 的 GET /stt-presets、PUT /stt-presets/presets/{name}、PUT /stt-presets/routes 管理命名连接、voice_message 用途和 effective state。新感知默认关闭。chat scope 的 POST /transcribe 保留 text，新路径增加 tone/audio_perception_id；POST /desktop/chat 与 /mobile/chat 接受可选凭据，原文字兼容。凭据绑定 owner/char/channel/text，5 分钟、一次性、内存上限 128，不改变 WS/poll/ack。QQ record 和 /upload/ingest 单音频也支持转写；各通道失败降级见 [audio-perception.md](audio-perception.md)。桌面 Tauri 仅透传可选字段，手机请求层同样只对原样转写文本发送凭据，无新设置或权限。真实麦克风、QQ 和远端 STT 联调为 observe。

## Brief 258 character memory dossiers (backend-only control plane)

`current`: owner-chat uses the existing function-call/result path for bounded
dossier tools and the existing prompt pipeline for layer `6b_memory_dossiers`.
Admin adds `GET /observability/memory-consolidation` (`state.read`), bounded
`GET /memory/dossiers*` (`memory.read`), and settings/lifecycle control
(`admin`). No desktop/mobile REST, WebSocket, IPC, poll, relay, notification,
ack, TTL, correlation-key, permission, or native settings contract changed.
The read-only Brief 259 inventory is exposed as
`GET /observability/memory-history-inventory?uid=...&char_id=...`
(`state.read`); it returns only redacted counts, time ranges, denominators and
source revisions and has no desktop/mobile consumer. Per-source-item processing
receipts are listed at
`GET /memory/history-source-items` (`memory.read`) and remain backend-admin
only. Isolated calibration is an admin control
(`POST /memory-history-reconciliation/control`, `action=calibrate`); status
exposes redacted rate-band and frozen first-night range metadata with no
desktop/mobile consumer. Production admission is the same admin control with
`action=admit`; status exposes go-live date/timezone, hard budgets, morning
stop and restore strategy. Admission does not enable the scheduler or invoke
`action=run`. Status also exposes metadata-only `last_closeout` after an
explicit first-night runner; that field is still empty until a real run.

`open`: real first-night/next-morning evidence remains gated by Brief 259 D
and Brief 258 F. Isolated calibration, admission freeze, operator-pass tests,
and admin browser inspection do not constitute production migration evidence.
# 2026-10-07 梦境 bug 修复补记

`/dream/enter` schema/scope 不变，当前选中角色不再受“仅默认角色”限制；owner 单会话、
会话角色冻结及群梦互斥不变。桌面 HTTP 桥保留 409/422 的字符串 detail，单人错误不套群梦文案。
后端定向回归、桌面构建及 cargo check 通过；真实窗口与模型联调为 observe。


271：管理面新增「消息分发与客户端设置」，集中客户端开关、QQ/微信连接与手机唤醒。`GET/PUT /settings/clients`（admin）热更新桌面/手机入口与投递开关，缺省开启，关闭不删除队列；QQ 开关及连接保存后热启停 / 重连，`clients.qq` 增加运行状态，`qq_apply_mode=hot_reload`。不改变客户端协议；真实设备投递验收仍为 observe。详见 [客户端分发设置](client-distribution-settings.md)。

<!-- qzone-272-interface -->
272 B current：QQ 空间工具为后端独立 OneBot-QZone REST，管理入口在消息分发与客户端设置的 QQ 卡片，接口见 [qzone-integration.md](qzone-integration.md)。owner 私聊可调用，不修改 desktop/mobile 消息、设置或 ack 合同。observe：真实写入/图片及事件订阅未验收；本轮只读登录与说说查询，不宣称写侧已实测。
<!-- minecraft-274-interface -->
275：后端新增快速路由设置、approach/accompany/protect动作及快层观测；仅后端管理面消费，无桌面/手机新协议或设置。继续使用 activity/admin/state.read 原scope。
274 D：后端增加 `collect_iron` 有界动作及 `allow_mining` 热授权；现有桌面/手机无新增消费方。采集与真实游戏验收为 partial，非 durable Agent Runtime capability。
274：Minecraft 为后端 Activity + 独立 Docker 身体；`/activity/minecraft/*` 使用 activity scope，
管理面 `/settings/minecraft` 使用 admin，观测使用 state.read。初版未修改 desktop/mobile
WS、消息投递或设置协议，不向客户端 registry 声明虚构 tab/Tauri 命令。
observe：独立 Bot 正版认证、皮肤、真实玩家/模型共玩验收仍需单独记录。
合同与部署见 [Minecraft Activity](minecraft-activity.md)。

Minecraft后端增量：`build_house`参数material/x/y/z严格白名单；`allow_building`默认false，在后端共玩页授权，回执placed/total与partial outcome沿现有Activity桥链观察。桌面/手机未消费该接口，无跨仓协议变更。

276 roadmap：QQ 非 owner 私聊的 reality/工具/turn sink 路径尚无完整访客隔离合同，工具事件仍复用面向 UI 的 push_tool_status；普通 QQ 回复正文 fanout=[] 不做 UI 广播；默认以 qq_other_users=false 暂停。QQ 群聊默认 qq_group=false；两开关为 admin 控制面，不新增 desktop/mobile 协议或设置消费。重新开放前验证接收者、用户 scope 与工具权限。
### 2026-10-10 桌面 GLB 行为呈现（observe / partial）

桌面新增内部 Tauri character://behavior 通知，request-start/end 观察现有 send_chat，audio-start/end 观察 VoiceMessageBar 实际播放；独立 id、charId、epoch at，回复可关联 msgId，音频另含 scene。仅呈现，不新增 REST/WS、后端状态/配置/观测队列，原 TTS 与 performance_mapping 管理控制保持原契约。canonical/stream/perform 使用已有单角色 reality scope，Dream/群聊不驱动当前 GLB；结束只释放自身，角色切换清理。

桌面 Pet/Room 共享仲裁，实际播放/文本反馈优先于 thinking，结束恢复可信情绪；手机仍消费 mobile TTS/原设置，不消费该内部事件，也不新增 GLB/PNG 能力。真实 Windows Tauri 聊天、TTS 与多窗口切换验收为 open；浏览器真实 GLB/PNG + 模拟 transport、真实 AudioElement 为已验证边界。桌面细节见其 docs/backend-integration.md 和 cc-tasks/2026-10-10-tv-behavior-p1-p2.md。
# 图像识别管理面观测补充

`GET /perception/visual-trace` 保留原路由和 `state.read`，兼容既有 `date`、`limit`（1..500）、`before`，新增 `source` 筛选。返回 `entries`、`count` 并新增 `sources` 与 `next_before`。来源列表来自当前日期与游标前的记录；`next_before` 是本页最早时间戳，仅仍有记录时返回，前端使用严格小于游标的下一页。空文件继续返回空列表。

条目兼容原 `ts/source/caption/dropped`，新增识别出口的 `model/provider/status/cached/image_count/truncated`。全部识别诊断使用统一台账，敏感/失败记录不返回正文，保留30天且受文本与总大小限制。后端管理面消费新字段；桌面/手机的图像上传、屏幕采集、摄像头路由和能力合同未变化，不新增客户端设置或权限。


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。没有新增模型情绪检测、随机活动或成长等级控制开关。

QQ 默认只回复 QQ 当轮输入，手机/桌面及主动消息不广播到 QQ。后端管理设置新增 qq_outbound_mode 与空间请求/写入间隔；无客户端 payload、scope、ack、TTL 或设置界面变动，无需改桌面/手机仓。observe：真实 QQ 回复、静默及空间互动尚需运行中后端验收。

## 2026-10-11 Avatar shared motion consumer (observe/roadmap)

Desktop adds local read_shared_motion_config for one character/motions/library.json and reuses
read_room_motion_file. Existing scoped message_segments.perform head/expression selects the
existing motion player; no new WS field, inference, backend setting, identity, permission,
fanout, ack, TTL, persistent mood, trace or queue. Successful Rig/clip adaptations are bounded
WebView memory only, with local diagnostics. Mobile has no GLB motion consumer and its relay
contract is unchanged. observe: real backend-to-native performance and skin switching;
roadmap: authored thinking/camera_reach and camera_closeup choreography/contact IK.

2026-10-11 UAL import: desktop's existing shared MotionLibrary now consumes real CC0
FoldArms/Talking/Yes/No/Rail clips via one offline derived resource, with local editor
play/pause/resume/idle preview. Existing speaking and perform nod/shake signals reuse
the same consumer; no new WS/REST field or backend permission. Browser real-TV-v03 and
production Pet-stage playback passed; observe: native Tauri/backend, other-skin visual
acceptance. partial: FoldArms entering/exiting and sleeve/hand contact; no contact IK.
ChatWindow refreshes existing character avatar on WS reconnect after startup failure;
browser reload/reconnect passed, native process restart remains observe. Mobile settings,
avatar endpoint and relay unchanged. No backend or mobile code modified.

## Room TV local material presets (2026-10-12)

current/local: desktop Room TV v02/v03 edit mode supports original/soft/cel, per-material palettes and bounded local presets in room.settings. No new backend capability, IPC/REST/WS or mobile consumer; no cross-end impact. observe: real Tauri window, animated overlap and GPU performance remain open. See Emerald-client/docs/room-cel-materials.md.
# 288 C4：生活记录与条目编辑归属

生活记录按角色分库；sync body 可带 char_id，列表/详情/观测/重试支持 char_id query，省略时入口固定当前角色。识别 job 固定原角色。手机缓存、编辑器及队列 realm 增加 char_id，旧无归属队列保留且不自动上传；切角色后旧编辑器失效。生活记录 capabilities 返回 char_id，观测返回对应角色状态。条目世界书/提示词 GET 返回 char_id，管理面后续写入/导入/导出固定加载时的角色。群聊上下文按角色隔离；旧共享缓存保留而不自动回流。原生活记录库只能显式指定角色、dry-run 后迁移，不覆盖目标。真实手机和模型验收 not-run。

288 C5：`/settings/diary` 和 `/integrations/diary/sync{,/status}` 支持 char_id query，镜像与后端源配置均隔离。桌面选目录保存绑定角色，批次使用该固定角色；旧未绑定目录需重新选择。日记注入读写传入当前角色，角色数据管理包含日记/镜像及三种角色行库计数。手机不消费 Obsidian 同步。原共享日记证据保留，不自动分发。

## 框架提示词语言（291）

`current`：`GET/POST /settings/prompt-language` 是管理面消费的后端设置接口，GET需persona、POST需admin；请求language仅zh/en，响应language/effective_language/default。管理面语言菜单负责保存与错误展示。后端为所有渠道组装同一语言的框架模板；桌面/手机无新协议或设置入口，角色卡、历史和证据正文保持原文。`observe`：真实模型与全部功能组合prompt快照未验收，详见 [prompt-language.md](prompt-language.md)。

## 情绪状态与表达 ABI（2026-10-25，current / observe）

current：后端沿 /mood/state 保留明确表达字段，新增 affect 内在投影与事件计数；新 /mood/events 使用 memory.read，state.read 不获证据摘录。单一后端char-only状态，不向各客户端复制情绪写入权。avatar_directive 新增可选 char_id/version/source_turn_id/source_at/expires_at，桌面统一入口校验角色/顺序/截止并扣减TTL；旧无版本包仍兼容。手机继续消费既有 current 与 has_signal，忽略内在新增字段；无新设置、动作或原生权限。开关归后端管理面，默认开启、热关闭回到仅明确表达。

observe：真实模型拟人评估、桌面原生切角/动作恢复与手机实机未验收；已完成确定性回归与前端构建。未提供新的细粒度表情/目光素材或混合声线。合同及验收细节见 [affective-engine.md](affective-engine.md) 和对应工单。

## 294 生图配置与跨端图片（2026-11-09）
后端生图控制面见 feature-control-surface.md §294。图片沿既有 HTTP chat response、WS channel_message、mobile poll 与聊天历史 `artifacts[]` 交付；可选 `kind: image`，mime 为 PNG/JPEG/WebP，旧客户端保留文件卡片兼容。无新消息类型/ACK/TTL/队列。取图使用原 chat scope `/chat/artifacts/{id}/preview` 或下载端点，无裸URL和前端令牌拼接。
桌面新增 `preview_chat_image` IPC：固定32位hex id、Bearer、禁止重定向、60秒/25MiB上限，返回data URL，仅可见卡片加载并有重试/放大，保留原文件下载。手机保存 kind 元数据，通过已有会话授权下载图片（25MiB；文本仍2MiB），ChatImage 缩略图和全屏缩放；`saveChatImage` 设置通道仅接受有界PNG/JPEG/WebP字节，经系统文件选择器保存，不新增权限、不自动写相册，不改后台通知服务。
验证：后端95项、后台Chromium隔离交互、桌面9项/构建/Rust检查及图片组件Chromium显示放大、手机11项/分析和Dev APK构建。observe：真实图像服务、桌面原生窗口、Android真机文件选择器与后台跨设备恢复尚未验收，测试数据不代表真实提供商支持。

## 295 Runware与管理页可用性
Runware适配和模型发现位于后端管理面；桌面/手机继续消费原artifacts图片，无客户端契约和权限变化。登录使用既有/auth/whoami、admin scope不变，有限时验证不等待语言/设置接口。压缩仅管理静态资源，不改聊天流/消息队列和客户端API响应。真实Runware文生图已验证1024×1024、约6秒，接口报告cost=0.0013 USD；原生桌面/手机设备验收边界沿用294。

## 296 生图反馈与日记自然段
生图新增Venice原生适配、test_model/test_extra_params和明确的测试结果模型标识。角色配置使用高级模型；管理测试使用低成本模型，不声明高级已通过真实生成。
每日23点角色日记原始生成曾在词中/句中带单换行。新生成感受层合并段内软换行，保留空行自然段、Markdown标题/列表/引用/代码；只读/diary/list与/diary/{date}给旧日记提供同一修复投影，不改写旧文件。两端继续消费原feeling/body字段，没有消息、ACK、队列或客户端协议变化；用户日记镜像不参与此处理。

## 301 CU-02 Windows Computer Use 视觉路由（current / observe）

`GET /image-presets` 和 `PUT /image-presets/routes` 提供独立的 `computer_use` 用途，默认空。CU-05 保留私网直连并增加须会话授权的云端代理，见下节。

## 301 CU-03 Windows 桌面任务协议（current / observe）

`POST /computer-use/poll` 和 `POST /computer-use/result` 采用桌面 profile 的 `ws.desktop`、`sensor.write` scopes 与 Bearer 指纹绑定；管理员 token 兼容。服务端根据实际主人、活跃角色、Dream guard 和角色工具权限校验会话，步骤发放一次。设备、授权会话、任务、服务实例、序号、nonce、TTL 和帧版本共同校验回执；发送结果丢失后的输入状态为 `outcome_unknown`。观察只上传有界 UIA 与图像元数据。手机无调用方，原 WS action 协议继续使用原有消息。

`GET /computer-use/status`（`state.read`）返回设备在线、授权范围、任务状态、步数、动作数、平均步时延、最后错误与视觉路由。聊天工具 `computer_use_start/status/cancel` 走主人现实私聊的 desktop 工具类别。远程服务 + 真实桌面 + 模型端到端待验收。

## 301 CU-04 Windows 授权控制（current / observe）

`computer_use.enabled` 默认关闭。管理面经现有 feature-flags API 热切换，并复用状态端点。桌面主窗口提供会话授权、状态与控制；桌宠只读取本机状态和执行本机停止。手机无消费者。交付与未验收项见 [Windows Computer Use 已知问题](known-issues.md#301-windows-computer-useobserve)。

## 302 CU-05 Windows Computer Use 云端视觉（current / observe）

- `GET /image-presets` 为该用途增加 `transport_mode`（`local_private | cloud_proxy | unavailable`）和 `blocking_reason`。管理面仍使用 `PUT /image-presets/routes` 选择连接。
- `POST /computer-use/poll` 可携带可选布尔值 `cloud_vision`，仅会话首轮建立授权。每个视觉步骤投影私网原有连接对象、`{"mode":"cloud_proxy"}` 或带原因的不可用状态。私网步骤最多 22 秒，云端步骤最多 35 秒，总任务仍为 180 秒。配置的请求预算经 `vision_timeout_ms` 下发。云端投影无模型、上游 URL 和凭据。旧桌面省略授权字段，私网沿用 18 秒；云端路由对其保持关闭，需要视觉时后端回执记 `cloud_vision_client_unsupported`。
- `POST /computer-use/vision/locate` 使用既有桌面 Bearer 设备绑定（`ws.desktop + sensor.write`）。请求为流式 `image/jpeg`，最长边 1280、最多 2 MiB。请求头 `X-Computer-Use-Lease` 是 JSON，包含 `device_id`、`session_id`、`task_id`、`server_epoch`、`seq`、`nonce`、`frame_version`、`target_index`。普通目标槽为 0，拖拽起点 0、终点 1。描述由后端从步骤读取。响应 `Cache-Control: no-store`，成功体为 `{"status":"found","x":0.52,"y":0.31}` 或 `{"status":"uncertain"}`，失败体为短错误码 `{"error":"vision_stale_step"}` 等。
- `GET /computer-use/status` 增加传输方式、授权诊断、有效超时和脱敏的最近一次云端定位元数据。`PUT /computer-use/vision/settings` 供管理员热更新请求超时。`POST /computer-use/result` 保持原回执结构。

## 303 AGENT-01 持续工作会话（current / observe）

- `GET /computer-use/agent-session?session_id=...` 需要 `state.read`。省略 ID 时读取当前角色最近的会话；返回 `session_id`、父级 `task_id`、`status`、`current_step`、`short_description`、`last_error_code`、`updated_at` 和计数。没有匹配项时返回 `status: unavailable`。
- `POST /computer-use/agent-session/control` 需要 `ws.desktop + sensor.write` 和当前授权设备 Bearer 绑定。请求包含 `session_id`、`action`（`steer|pause|resume|cancel`）、去重用 `request_id`，改令可传 `instruction`。聊天入口通过主人现实私聊与角色工具权限控制。
- 旧桌面执行继续使用原有 `poll/result` 协议，桌面状态消费者计划由 AGENT-04 接入。持续会话的真机和真实模型结果待 AGENT-05 验收。

AGENT-04 的桌面状态消费者经 Tauri 读取该 GET 端点，增加可空的 `current_action`（只含动作类型）。新桌面对缺少端点的后端回落为本机执行状态。授权与取消仍用原有设备轮询。手机没有新增消费者。

AGENT-05 的新桌面将传输请求上限从 2 秒调到 3.2 秒。设备执行仍由本机 4 秒租约限制。真实记事本链路通过一次，Edge 图标与云端视觉联调为 `observe`。

AGENT-06B 的 `GET /computer-use/agent-session` 区分 `waiting_user`、`paused_by_owner`、`paused_budget`、`paused_device` 和 `outcome_unknown`，增加 `question`、`can_resume`、`resume_until`。现有 `POST /computer-use/agent-session/control` 的 `resume` 可显式认领已暂停父任务，`steer` 用于回答问题。桌面 IPC 提供暂停和继续，聊天通过现有主人私聊工具回答或改令。手机没有原生执行或恢复按钮。

AGENT-06C 在设备 `poll` 回包增加可选 `agent_cue`，值为 `active` 或 `weak`。它来自绑定父会话，持续覆盖子任务之间的规划。桌面通过同一授权租约的关闭轮询发送 `stop_agent`，统一取消父会话。无父会话时，新旧桌面使用既有的子任务提示。

AGENT-06D 新后端通过 `visual_verify_supported` 声明能力，新桌面再以 `visual_verify` 协商。父会话的 `verify_visual` 是只读步骤。桌面在已有截图许可下，经原 `/computer-use/vision/locate` 和原租约上传后置 JPEG。后端将结构化视觉结果与已确认的动作、截图帧和父修订绑定，桌面仅收 `verified` 或 `uncertain`。`/computer-use/status` 的最近视觉调用增加模型、地域、模式、错误分类和可用的 Token 计数。真实百炼及实机目标覆盖见 [AGENT-06 验收记录](agent-06-acceptance.md)（`observe`）。
- 手机无消费者，普通屏幕观察和视频通话使用自己的既有接口。真实推理与 Windows 端到端进度见 [CU-05 验收](known-issues.md#302-cu-05-云端视觉实机验收observe)。

### 315-A 手机后台投递（observe）

`GET /observability/mobile-delivery` 需 `state.read`，返回进程内最多 256 条以消息 ID 的 SHA-256 前 16 位关联的时间链，以及后端入队、relay 发布 p50/p95。Android 可在能力检查中开启通知测试模式后用 `adb logcat -s PresenceDelivery` 采集同一 ID 哈希的唤醒、回源、交接、ACK 和通知提交时间。跨设备时间差需先校准时钟。系统实际弹出由真机观察记录。未连接 Android 真机，五分钟延迟、分设备 p50/p95 与功耗待验证。可回退本单提交，队列和 ACK 协议兼容。

### 313–314 环境观测（observe）

`POST /sensor/ambient` 接收显式启用后的分项统计。要求 desktop 或 mobile 单设备 profile 和同凭据 Reality 会话；服务端推导 owner、角色和设备来源。设备用独立令牌区分，轮换或撤销立即停止该令牌数据的读取。旧的 sensor 入口兼容。`GET /sensor/ambient?device=desktop|phone` 需 `state.read`。同一角色可用 `get_ambient_state` 读取短期状态。样本 120 秒内过期，过期后不暴露测量值。桌面只报摄像头相对亮度及混合声级，手机 lux 来自真实照度传感器。确认的桌面明暗变化可以进入 Autonomy 的静默反思；候选随事实过期。设备级别锁屏、权限撤销、误报率及功耗待真机验证。可分别回退两端的采集提交及后端契约。

### 317 Android system push (observe)

FCM registration requires a mobile profile and a Reality session issued to the same credential. `PUT/DELETE /mobile/push/devices/self` manage a device installation, `GET /mobile/push/devices/status` returns status only, and `GET /mobile/push/message` reads one existing queued row for a valid binding and exact message ID/sequence. That read does not ACK a shared queue prefix. Existing foreground history and poll/ACK own recovery. When a proactive row has eligible FCM targets, one FCM publish path is selected; the existing relay remains available when there is no matching registration. Desktop REST/WS remain unchanged. Live acceptance and setup are tracked in [317 device feasibility](fcm-device-feasibility.md).

## 手机 #54 发送队列恢复（2026-11-15，current / open / observe）

current：手机只调度 queued，失败/未知保留原ID和载荷，不阻挡后续；每次本机尝试120秒截止，未知不自动重发，迟到结果沿HTTP/WS/poll/history按scope/request_id去重。复用Outbox v1和本机投递详情观测，不新增后端/桌面配置、权限、持久字段或mobile wire；ACK/cursor/TTL、后台通知不变。超时释放本机等待不等于远端取消，未知与后续请求的远端完成顺序不作保证。

open：后端目前仅有desktop请求查询端点（admin/routers/chat.py），手机尚无安全scoped只读请求状态查询；手机查询按钮仅补读消息，不冒充running/failed证据或执行重试。observe：真实手机/弱网/后台杀进程/升级和真实后端往返未验收；见手机cc-tasks/54-chat-queue-recovery.md与docs/mobile/chat-queue-recovery-54.md。本次总账仅文档同步，不改后端运行代码。

## 手机 #55 发送排队一分钟与取消（2026-11-15）

current：手机私有Outbox v1新增可选queued_at（旧快照回退created_at）及expired/cancelled；未派发消息满一分钟停止自动发送，排队气泡可长按取消，保留失败内容并退出100条有效队列容量。派发与取消原子互斥；手动重试刷新排队时间；已派发的sending/outcomeUnknown不按这一期限清除，仍按原request_id对账。未修改chat/upload/mobile wire、鉴权、ACK/cursor/TTL、后台通知或桌面行为，无管理面新设置。observe：复用手机投递详情与现有loadChatOutbox读取本机状态/queued_at，不新增伪后端观测端点；手机scoped只读执行状态接口仍open，真实Android后台/重启/升级验收仍observe。保留载荷仍受64MiB物理存储上限，回退不识别新枚举的旧包前需处理记录。细节见手机docs/mobile/chat-queue-deadline-55.md与cc-tasks/55-chat-queue-deadline-cancel.md。

## 工单331：多格式聊天附件（current / observe，2026-11-16）

`POST /upload/ingest` 支持 CSV/TSV、XLSX、PDF、PPTX、JSON/JSONL、YAML、HTML、XML、日志和常用代码文本，保留 TXT/MD/DOCX及既有图片/语音入口。桌面TS/Rust/选择器与手机Dart/Android MIME和中英文提示同步；桌面附件提示可在右侧关闭，关闭不清除已选附件。

单文档5MB、图片10MB、单文档不与图片混传、正文50万字符限制不变；Bearer/chat scope、冻结角色、request_id、可信附言、media_refs、WS、队列和ACK不变。全文复用角色资料库/read_document及既有只读观测，不新增配置/权限/持久状态库。

CSV保留空格、空单元格、引号与换行；XLSX提取工作表和单元格地址、原始数字/日期值及公式文本，不执行公式；PPTX保留页序和正文/表格。PDF逐页提取文字，混合PDF无文字页标为未识别；纯扫描PDF返回422 `document_needs_ocr`，需上传页面图片或先转为可搜索PDF。容器超限返回422 `document_container_too_large`；损坏/加密/空正文返回 `file_parse_failed`；超过正文上限返回 `document_text_too_large`，均不静默截断。文档内图片、图表、版面和视频尚未自动视觉识别，旧DOC/XLS/PPT需转换。

验证：后端HTTP/资料库及相关59项、增量含换行31项、桌面7项Vitest、TS/Vite生产构建、Rust检查和附件原生测试、手机静态分析和84项发送/附件回归通过；隔离浏览器验证CSV发送、实际选择器过滤、右侧关闭和附件保留。observe：真实安装版/手机文件提供器/真实模型与生产部署未验收。详见 [331工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/331-multiformat-chat-attachments.md)。

## 财务队列恢复63（current / observe）

current：手机同步跳过本机暂停的自动账目，手动账目独立可发送；人工处理错误停止后台重排，409/422隔离单条，网络故障保留退避。scope/HTTP字段、后端effective与桌面消费者不变；状态复用手机snapshot/sync_status，恢复经显式同步或对应记录纠错入口。observe：真实支付通知、权限往返与后台/强停/重启仍未验收，合成回归不替代。

## Reality 聊天控制 A 底座（2026-11-27）

current：新增 session-scoped `GET /conversation/executions`、`GET /conversation/requests/{request_id}`、`GET /conversation/mutations?after=&limit=`。均要求 chat Bearer + Reality session，返回 no-store；request 查询限本 credential，活动执行和 metadata-only mutations 按 owner/character 隔离，revision 独立于 mobile ACK/seq/history_index。持久状态与重启 interrupted、stop/commit 仲裁见 [实施记录](conversation-control-delivery.md)。

open：A 尚未将现有生成接入控制库，停止/删除/恢复写接口、实时控制帧及双端按钮后续分单施工，当前无可用产品入口。observe：三仓联调/设备/真实模型未验收。

### 聊天控制 B：后端停止（2026-11-27）

current：session_request 与桌面持久 receipt 的实际 executor 已接入；新增 `POST /conversation/requests/{request_id}/stop`（本 credential，先到 stop 可阻止迟到 POST）及 `POST /conversation/executions/{execution_id}/stop`（同 owner/char 跨端）。committing/completed 不取消，stop_requested 不是 stopped；停止展示记录经日期 history 恢复且不入记忆。详见 [实施记录 B](conversation-control-delivery.md)。该阶段原 open 项已由下方 D 阶段完成代码接线；observe：真实 provider/实体设备完整链路仍未验收。


### 2026-11-27 Conversation control：current / observe

2026-12-01 T7-A/B 源码增量（未部署）：desktop-only deletion detail 增加可选
`archive: {version, integrity, scope_bound}`，v2 为 `verified/true`，合法 v1 为
`legacy_unsealed/false`。现有 desktop 消费者按字段读取，不要求该元信息；手机无
新增恢复权限。未知版本/坏校验和/错 scope 在 detail、restore、repair 统一拒绝。
shadow 既有 state.read 观测记录增加可选 `withdrawn_event_count`，只计有界查询遇到的
不同隐藏事件 ID，不含正文。详见 [T7 报告](refactors/migration-cutover-t7.md)。

2026-12-02 T7-B 源码增量（未部署）：Memory Event search/window/related 的候选预算
在 SQL 中排除隐藏/tombstone；按 ID 诊断仍保留无正文 tombstone，隐藏 target 不扩展。
Dossier 的 scoped search/read 与维护证据也遵守同一栅栏。无新增字段、权限、开关或
客户端代码变动；UI 历史、投递及 ACK/seq 不受此候选筛选变动影响。

- current：三个客户端入口合同以 Session grant 冻结 owner/character/reality；`GET /conversation/state` 返回独立 revision、active executions、最近 stopped/interrupted 元信息与 visibility 全快照、`withdrawn_requests` 精确请求关联集合，不含正文。`GET /conversation/mutations` 支持按独立 cursor 顺序补拉，绝不能复用 mobile seq/ACK 或 history_index。
- current：双端 `POST /conversation/executions/{execution_id}/stop`；原请求未准入时可用本 credential 的 `POST /conversation/requests/{request_id}/stop` 保存停止意图。committing/completed 不回退。手机仍是 final-only WS，并未改成 token streaming。
- current：双端精确 `POST /conversation/turns/{turn_id}/delete`，body `{operation_id,expected_revision?}`；desktop-only `GET /conversation/deletions`（before/limit）、detail、`POST .../restore`（operation_id + expected_revision）、`POST .../repair`。403 不是网络故障，禁止提权/换 scope 重试。
- current：WS `conversation_changed` 仅含 revision + char_id/domain；mobile 另带原 generation/client_type。收到只提示重读 state，不作为正文、final 或 ACK；溢出与断线按原通道恢复。前台每 2s 状态补校准、focus/reconnect 补读，删除栅栏过滤所有迟到历史/WS/HTTP；可见旧日页在变更后重读，恢复不依赖新通知序号。
- current：desktop allowlisted Tauri `conversation_request(action,identifier,body)` 使用原 no-proxy HTTP/session/connection gate；mobile BackendClient 仅暴露 state/stop/delete，无恢复 API/UI。电脑 profile 新增 `chat.recovery`，手机 profile 不含；自定义显式 scopes 的凭据需由管理员单独授权，不自动提权。
- observe：自动化的 scoped API、真实取消/stream.close、独立进程栅栏、恢复冲突、Flutter 长按菜单与 desktop 隔离组件浏览器验收已覆盖各自边界；真实模型/双实体设备/后台杀进程与新包验收不等于通过。未部署、未发布。
## 桌面 Session 生命周期修复（2026-12-01，partial / observe）

桌面原 RealitySessions 对过期新操作单飞续建、释放临时绑定失败；仅明确 session_not_found
compare-and-invalidate 旧代际，下一次操作恢复。原失败操作不重放，未知结果沿原 request_id/receipt，
旧媒体身份不迁移，401/403 与 scope 不匹配继续拒绝。后端/手机 schema、设置、落盘和权限不变。
本轮只改桌面生命周期，无后端运行时及手机改动；真实重启/丢响应/双设备验收 open。
