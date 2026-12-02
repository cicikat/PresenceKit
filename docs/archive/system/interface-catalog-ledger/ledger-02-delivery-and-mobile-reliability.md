<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 157–266 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：历史/台账条目，归档保留 -->

## 双端中文句中断行（2026-10-26，observe）

current：现有后端段落兜底开启时，普通正文只在中文句号`。`后保留或新增分段，逗号旁及句中单换行/空行合并，显式代码/列表结构保留；桌面delta在正常结束flush，与最终正文共用规则，手机消费同一最终展示副本。现有控制面、默认关闭、热更新、身份字段、scope及ACK不变，无新增客户端设置或持久状态。首轮词内修复遗漏标点，后续句号修正已选择性更新4文件，245项本地/65项服务器规则检查与3份线上资源哈希/缓存通过；详见 [reply-boundaries.md](reply-boundaries.md) 与 [工单](docs/archive/conversation/reply-period-only-2026-10-26.md)。observe：未改线上配置，真实模型新生成与双端设备未验收；不回写原始生成/记忆和既有坏历史，手机R2未部署。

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

三面：管理面需投递/ack/retention/逐通道耗时只读观测，新增运营开关须effective/default；手机需接收健康/权限/降级与本机inbox观测，桌面既有鉴权/动作/会话归属保持；request_id/turn_id/msg_id/seq、ack/TTL、generation、fallback需全链验收。observe：真机/线上版本与V2Ray路由/Doze未测。后端53、手机78+1实验通过不代表真机。仅文档，无跨端运行行为影响。证据与依赖见[联合审计](docs/archive/channels/channel-delivery-audit-2026-10-24.md)及手机 `docs/mobile/message-delivery-audit-2026-10-24.md`。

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

