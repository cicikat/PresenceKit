<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 1401–1562 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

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
