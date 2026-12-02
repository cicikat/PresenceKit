<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 1209–1400 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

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
mobile offers a text snapshot, not this requested on-demand image capture. See desktop docs/modules/autonomy/proactivity-2026-09-12.md.


## 按需截图三端接入（2026-09-12，partial）

详见仓库 `docs/modules/companion/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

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

桌面 Pet/Room 共享仲裁，实际播放/文本反馈优先于 thinking，结束恢复可信情绪；手机仍消费 mobile TTS/原设置，不消费该内部事件，也不新增 GLB/PNG 能力。真实 Windows Tauri 聊天、TTS 与多窗口切换验收为 open；浏览器真实 GLB/PNG + 模拟 transport、真实 AudioElement 为已验证边界。桌面细节见其 docs/contracts/backend-integration.md 和 cc-tasks/2026-10-10-tv-behavior-p1-p2.md。
# 图像识别管理面观测补充

`GET /perception/visual-trace` 保留原路由和 `state.read`，兼容既有 `date`、`limit`（1..500）、`before`，新增 `source` 筛选。返回 `entries`、`count` 并新增 `sources` 与 `next_before`。来源列表来自当前日期与游标前的记录；`next_before` 是本页最早时间戳，仅仍有记录时返回，前端使用严格小于游标的下一页。空文件继续返回空列表。

条目兼容原 `ts/source/caption/dropped`，新增识别出口的 `model/provider/status/cached/image_count/truncated`。全部识别诊断使用统一台账，敏感/失败记录不返回正文，保留30天且受文本与总大小限制。后端管理面消费新字段；桌面/手机的图像上传、屏幕采集、摄像头路由和能力合同未变化，不新增客户端设置或权限。


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。没有新增模型情绪检测、随机活动或成长等级控制开关。

QQ 默认只回复 QQ 当轮输入，手机/桌面及主动消息不广播到 QQ。后端管理设置新增 qq_outbound_mode 与空间请求/写入间隔；无客户端 payload、scope、ack、TTL 或设置界面变动，无需改桌面/手机仓。observe：真实 QQ 回复、静默及空间互动尚需运行中后端验收。

