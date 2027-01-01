## 第一轮：手机环境候选

R4手机ACK：原有 `/mobile/ack`、ack_seq与队列协议保持不变。确认属于客户端已持久化收件，
不代表用户已读；按队列中的owner/char/message ID更新对应Autonomy回执，其他scope不受影响。
先持久化回执再删队列；任一持久化失败返回503（mobile_ack_persistence_unavailable），
保留原信封供同一ACK重试，不重新执行生成或工具。桌面正文仍fire-and-forget，无收件ACK。

POST /sensor/ambient 保持既有 Reality session、mobile profile、120秒TTL和30秒前台节奏。
新增 GET/PATCH /sensor/ambient/policy 控制后端候选授权，不改变采集或消息 poll/ACK。
手机进入后台以既有会话上传 unavailable 清除三项事实；网络失败仍由TTL兜底。
撤权/换token/换角色/会话失效在候选消费与取得对话锁后重新校验，重启不恢复观测基线。
当前合成链路和管理面浏览器通过；真机、真实模型及线上投递 observe。

## 手机前台 R2 本地实现（mobile43）

2026-10-26修复：已有段落兜底开关开启时，双端共同展示出口按句号合同处理普通正文，只在`。`后分段；逗号旁及句中单换行/空行合并，代码/列表结构保留。桌面delta与最终正文共用状态机并在结束时flush。字段、消息身份与ACK不变，不改原始生成/记忆或既有历史；Dream不受影响。首轮词内修复及后续句号修正均已选择性部署，245项本地/65项服务器规则验证通过；完整证据见 [reply-boundaries.md](reply-boundaries.md)，手机R2仍未部署。

独立 `/ws/mobile` 只分发同一 Reality turn 的持久最终消息（final_only），不转发桌面模型 delta、不推进队列 ACK。`/mobile/history` 加原 chat-log 支持清队列后的稳定身份和展示恢复。逐帧鉴权、前后台、热关闭、scope 与覆盖边界见 [mobile-realtime-r2.md](mobile-realtime-r2.md)。尚未部署，真实设备/代理及首字时延仍 observe。

## 手机可靠投递 R1b（2026-10-24）

current：ACK队列写盘False抛出明确异常，不返回ok=true；恢复后重试与重复ACK保持幂等。turn_sink先完成mobile持久镜像再按原相对顺序发送其他通道，保留独立fanout_failures，不再被前面网络/动作ACK拖延。seq、TTL、单消费者、字段和scope不变。52项相关回归通过（新测试先2失败/1通过，再全部通过）。observe：真实手机/线上部署未验收；其余网络恢复/本机交接仍由手机工单42施工。

# docs/modules/channels/channels.md — 通道与桌宠通信

## 通道 ↔ 实现文件对照（篇首索引）

| 通道 | 实现文件 | 本篇对应节 | 备注 |
|---|---|---|---|
| QQ 私聊 | `channels/qq.py` | 「输出通道 · QQ 与独立 NapCat 部署」 | 经 NapCat / OneBot |
| QQ 空间 | `channels/qq.py`（onebot-qzone transport） | 「输出通道」内 272 B 段 | 独立 REST transport，不进私聊广播 |
| 个人微信 | `channels/wechat.py` | 「输出通道 · 个人微信」 | **实验/参考实现**（2026-12-02 cici 拍板 Q11），非正式通道 |
| 桌面（桌宠/新客户端） | `channels/desktop.py`、`channels/desktop_ws.py` | 「桌宠控制端点」「桌宠 WebSocket」「桌宠流式输出协议」 | 协议权威在桌面仓 `docs/protocol-v0.md` 与 `docs/contracts/three-repo/` |
| 手机 | `channels/mobile.py` | 「手机端轮询通道」及篇首手机 R1b/R2 段 | `/mobile/chat`、`/mobile/poll`、`/mobile/ack` 等 |
| 设备（ESP32 具身） | `channels/device.py`、`channels/device_ws.py` | 「设备 WebSocket」 | `/ws/device` |
| 广播与 UI 推送 | `channels/registry.py`、`channels/ui_push.py` | 「定位」「设备 WebSocket · ui_push」 | turn_sink fanout 的通道侧 |
| 推送补充 | `channels/fcm_publisher.py`、`channels/relay_publisher.py` | —（见各文件头） | FCM 与 relay 发布 |

284 P1：实时设备摘要仅投影给配置的 scheduler owner；同一 owner 的各角色可读取同一用户设备观测，不能把它当成角色活动。`sensor.write` / `state.read` 权限不变，敏感窗口仍整帧跳过。prompt 使用服务器接收时间，活跃窗口小于 180 秒、活动询问小于 300 秒；过期、无数据或未来接收时间不注入。类别与输入标记只描述设备上报，不能证明任务、注意力、情绪或身体姿势。旧 `activity_snapshot.json` 无生产写入者，已退役其 prompt 读取，历史文件及迁移路径保留。当前协议没有独立设备身份字段，最新整帧覆盖不等于多设备隔离验收。

272 B：QQ 空间使用独立 onebot-qzone REST transport，复用 NapCat 空间 Cookie，不进入 QQ 私聊广播；配置、权限与部署见 [qzone-integration.md](qzone-integration.md)。

Brief 253.6：QQ record、单音频上传与桌面/手机既有 `/transcribe` 入口接入可选 STT。
桌面/mobile chat 可附带 `audio_perception_id`（或多段累积的 `voice_receipt_ids` + 可选 `voice_receipt_texts`，工单 A3），只关联未编辑的本轮转写语调与 ASR 质量，并给本轮打 `input_modality=voice` 记忆标记；原通知、poll/ack 和 WS 不变。
工单 260 C：同一凭据可携带服务端声学摘要；客户端协议字段不变，不能自报特征。
字段、作用域和失败降级见 [audio-perception.md](audio-perception.md)。

---

## 协议权威

桌面端当前正式协议为 **v0.1（legacy 冻结版）**。本仓只维护实现说明，协议消息全集、ack/nack 语义、9 类 desktop action allowlist 与 HTTP/WS 对账契约统一见 [三仓契约（contracts/three-repo）](../../contracts/three-repo/) 和桌面仓的 `docs/protocol-v0.md`。固定会话 scope 是加法能力 `session_scope=v1`：新客户端先绑定 session，再以 header 调用既有路由；早期 stream/canonical/segments 可带 `request_id` 与冻结角色。旧客户端省略 header 时仍保持 v0.1 live-active 行为。详见 [session-scope-contract.md](../../contracts/session-scope-contract.md)。

实现真值：`channels/desktop_ws.py`（帧与心跳）、`admin/admin_server.py`（Bearer WS 鉴权）、`admin/routers/chat.py`（`POST /desktop/chat`）。

## 定位

群梦 HTTP 入场冲突使用结构化 409 `detail`（`code`、`message`、`retryable`），这不是新的桌面 WebSocket 帧，也不改变 v0.1 消息全集。桌面 bridge 只向 WebView 透传预期 4xx 的受限 detail；5xx 不透传响应正文。

通道层只负责**把已经生成好的回复送到用户能看到的地方**。QQ、桌宠、调度器广播共用同一个 `Pipeline`，区别只在入口和发送方式。

桌宠功能已并入新客户端，"desktop" channel 名义保留，实际承载新客户端。QQ 桌宠本体已废弃。

```
QQ 收消息 → main.handle_message → Pipeline → text_output.send() 直发 QQ
桌宠发消息 → POST /desktop/chat；手机发消息 → POST /mobile/chat → 共享 Pipeline → HTTP 返回 reply + turn_sink fanout
调度器主动消息 → scheduler._pipeline_send → turn_sink → channels.registry.broadcast()
                                          ├─ DesktopChannel
                                          ├─ MobileChannel
                                          └─ DeviceChannel
```

桌宠（`/ws/desktop`）和设备（`/ws/device`，ESP32 等具身硬件）是两条独立的 WS 单例，互不踢线、可同时在线。
交互式流式/分段推送（`message_stream_*` / `message_segments`）不走 `registry.broadcast()`，
由 `channels/ui_push.py` 直接 fan 到所有已连的 UI 客户端（桌宠 + 设备），见下方「设备 WebSocket」一节。

注意：QQ 主入口的可见发送由 `_qq_reality_reply_adapter` 调用 `text_output.send()`，LLM reply
记忆写入统一走 `core.turn_sink.record_assistant_turn()`；冻结管理面板 `/chat` 已返回 410。
`/desktop/chat`、`/mobile/chat`、scheduler、sensor_aware 同样走 turn sink。legacy
`/desktop/trigger` 已确认零调用方并删除。手机端前台发消息调用 `/mobile/chat`，保留
`mobile` provenance 与 mobile durable mirror；桌宠前台发消息调用 `/desktop/chat`，保留
`desktop` provenance 与桌面交付语义。手机侧独立收发路径还包括
`/mobile/poll` `/mobile/ack` `/mobile/push` `/mobile/activate` `/mobile/deactivate`。

---

## 输出通道

### QQ 与独立 NapCat 部署（269）

QQ 关闭、standalone 或 outbound_mode=muted 时连接与发送均跳过，只记 DEBUG；转换语音、查询图片文件前也先检查禁用状态。
启用后的异常断连按 5、15、30、60、120、300 秒退避，成功连接后重置；等待期间每秒检查开关和地址变更。
重连异常保留一次 WARNING 与既有 QQ 运行状态中的 last_error、retry_delay、connection_attempts，不再每五秒写重复错误堆栈。
其他通道仍由注册表及各自 enabled/is_active 过滤；没有投递目标只记 DEBUG，实际发送失败仍保留错误反馈。QQ 空间使用独立授权与 transport，不随 QQ 私聊开关改动。

NapCat 可在 Linux Docker 中运行，后端继续通过宿主映射的 OneBot WebSocket
连接。容器内 OneBot 监听 `0.0.0.0`，宿主端口建议只绑定 `127.0.0.1`；
后端连接地址使用 `127.0.0.1`，QQ 开关与 standalone 模式仍沿用现有设置。
图片和转换后的 AMR 以 `base64://` 传内容，WAV fallback 同样内联，不依赖
容器读取宿主文件路径。容器配置与 QQ 登录数据必须持久化；迁移时可能需要
重新扫码。WebUI 可达不代表账号登录或消息实际送达。

### 个人微信（268，reference transport 已实现，真实 bridge 验收 observe）

> 定位标注（2026-12-02，cici 确认）：微信通道为**实验/参考实现**性质，非正式通道；
> 正式通道为 QQ、桌宠（desktop）与手机（mobile）。本节按此定位理解。

`integrations/wechat_transport.py` 是独立协议抽象，仅向上提供规范化消息和
`accepted/rejected/unknown` 投递结果。270 实现位于 `integrations/wechat/openclaw_weixin.py`，
连接腾讯 openclaw-weixin 官方模块独立桥接；wire 字段不能传入 shared ingress、Pipeline、memory 或
turn_sink。官方协议、部署与版本边界见
[wechat-reference-transport.md](wechat-reference-transport.md)。

`core/wechat_service.py` 管理生命周期、显式 owner 绑定及有界队列，规范消息经
`core/im_ingress.py` admission/去重/canonical UID lock 进入 `main.handle_message` 的共享
私聊编排。该入口接受 per-turn `IMContext`（来源、信封、回信函数、地址）；QQ 默认调用形状、
解析、媒体、群聊与分段发送均保留。现实回复仍先 `record_assistant_turn` 后可见发送，微信
来源使用 `stamp_wechat` 与 `event_channel=wechat`，不给 QQ 媒体后处理传微信地址。

仅接受配置中绑定的 owner 文本私聊、发送者与接收账号都匹配的事件；拒绝群聊、媒体、自发
回显及超过 5 分钟的同步历史（未来时间容忍 30 秒）。外部身份不作为记忆 UID，canonical
UID 沿用 `scheduler.owner_id`；入口事件 ID 使用命名空间摘要。64 项瞬态队列、2048 项/24h
进程内去重缓存不提供跨重启 exactly-once 或持久补发。未知发送结果停止余下分段，不盲重发。

`wechat.enabled` 与 `wechat.proactive_enabled` 默认均关闭；独立于 QQ/standalone。
`channels/wechat.py` 只在已连接且主动下行开启时参与广播，仅发文本到绑定 owner，忽略设备
动作与贴纸。管理面「高级运行配置与实验 → 个人微信」提供连接、绑定、开关、凭据配置状态及
计数；`GET/PUT /settings/wechat` 为 admin，`GET /observability/wechat` 为 state.read，
只读投影不暴露身份、连接 URL、凭据或正文。后端主进程启动 supervisor；保存配置立即同步，
手改配置至多下一秒同步。未启动 supervisor 时显示 runtime_not_started，不假报在线。

第三方 bridge 的登录、扫码与部署由 bridge 自己负责。本单不新增桌面/手机输入接口或协议字段。

| 通道 | 文件 | 激活方式 | 发送方式 |
|---|---|---|---|
| QQ | `channels/qq.py` | `standalone_mode=false` 且 `qq.enabled=true` 时由 `main.py` 注册 | `core/qq_adapter.send_message()` → NapCat |
| 桌宠 | `channels/desktop.py` | 总是注册；WS 连接或 `set_active(True)` 后活跃 | 主动下行优先 WebSocket，失败降级到 `data/runtime/channel_queue.json`（仅 USER_CHAT 回显 / WS 在线时的瞬时失败；proactive turn 见下条广播一次规则）；remote server 部署不写本地 fallback |
| 手机 | `channels/mobile.py` | 总是注册；`POST /mobile/activate` 或 `GET /mobile/poll` 后短时活跃 | 写入 `data/runtime/mobile_queue.json`，手机端轮询读取；通道启用且 durable mirror 开启时，`turn_sink._fanout` 的 all/broadcast 策略对所有来源（含 USER_CHAT）补入离线 mobile，入队不以 `is_active` 为门槛 |
| 设备 | `channels/device.py` | 总是注册；仅 `/ws/device` 连接后活跃 | 只走 WebSocket（MVP 无文件降级），WS 未连接时 `send()` 直接返回 |

`channels/registry.py` 维护通道注册表：
- `register(channel)`：启动时注册通道。
- `get_active()`：返回 `is_active=True` 的通道。
- `broadcast(content, user_id, behavior=None, *, char_id=None)`：向所有活跃通道广播；`behavior` 会透传给支持动作包的通道，QQ 通道忽略它；`char_id` 是可选发言人字段。

---

## 手机端轮询通道

文件：`channels/mobile.py`

接口由管理面板服务提供：

| 接口 | 用途 |
|---|---|
| `POST /mobile/activate` | 手机端上线，激活 mobile channel |
| `POST /mobile/deactivate` | 手机端下线，停用 mobile channel |
| `GET /mobile/poll?after=<seq>&limit=20&wait=55` | 非销毁拉取 `seq > after` 的最多 20 条手机主动消息；响应含 `cursor`；`wait` 可选，0-60 秒，用于后台长轮询 |
| `POST /mobile/ack` | 传入 `{ack_seq}`，删除 `seq <= ack_seq` 的已持久化消息 |
| `POST /mobile/push` | 后端工具/调试入口：通过 `MobileChannel.send()` 写入一条主动消息 |

上述接口使用管理面板 Bearer token。手机端当前不连接 `/ws/desktop`，因此不会抢占桌宠 WebSocket。
桌宠 `/ws/desktop` 与管理面、手机 HTTP 共用同一条 asyncio 循环：`send_text` 超过 0.5s 即丢弃该帧并关掉半开连接，避免心跳或 `tool_status` / `tool_activity` 卡住 `/mobile/activate`、`/mobile/poll` 或 `/mobile/chat`。
`POST /mobile/push` 可选接收 `char_id`，写入主动消息信封供新客户端渲染发言人。

MobileChannel 的活跃状态有 120 秒 TTL：手机端持续轮询时保持活跃。停止轮询后，统一 `turn_sink` 的 all/broadcast 策略仍会在通道启用且 `durable_mobile_mirror=True` 时将回复与主动消息写入手机队列；TTL 到期不等于停止入队。关闭 mirror 只取消强制补入离线 mobile，活跃手机仍可成为普通广播目标。`client_channels.mobile=false` 会阻止发送入队并保留已有队列。原始 `registry.broadcast()` 以及显式指定通道的 fanout 仍按活跃状态筛选，不自动补入离线手机。

主动消息队列采用单调 `seq` 游标并保留到 `/mobile/ack`；未 ack 项最多保留 500 条或 24 小时，避免离线客户端令队列无限增长。
该队列是共享的单消费者收件箱，ACK 删除全局前缀；当前不提供每台手机独立的 ACK 游标，不能作为多设备独立补收保证。

`MobileChannel.send()` / `send_with_behavior()` 在通道启用时以持久化完成为发送边界：发送时预留 seq 或最终队列写入返回 False、或入队过程抛异常，均向调用方报告异常。`turn_sink` 将其记入 `TurnResult.fanout_failures`，发送正常完成后才计入 `fanout_targets`；其他通道继续发送。这里的成功不代表手机已经读取或展示。relay 唤醒调度失败单独记录日志，不将已持久化消息误报为入队失败；本轮不改变 poll/ack 自身的写盘失败语义。

配置 `relay_base_url` / `relay_topic`（`relay_token` 按服务端鉴权要求选填）后，每条消息写盘成功会异步发布一条
signal-only 中继唤醒（仅含 `id` / `seq` / `user_id` / `timestamp` / `signal`）；正文和
`behavior` 只保留在 `/mobile/poll` 队列。base URL 或 topic 缺失时跳过中继发布，并记录一次未配置提醒；不影响队列留存。

手机普通聊天使用 `/mobile/chat`，桌宠使用 `/desktop/chat`；两者复用同一个
`run_owner_chat_turn()` 与
经 `core/conversation_gate.py` 的 per-user 锁：同一用户的并发请求不会并行进入
`fetch_context → LLM → capture_critical`（Brief 37：只锁到落盘的关键段；`run_deferred_effects` 里的
`detect_emotion` / mood_state 更新是 send 后异步 `asyncio.create_task` 出去的，不占这把锁，
下一条消息不需要等它跑完）。
本端 reply 通过 HTTP response 返回；`exclude_origin_channel` 只排除实时来源，
mobile durable mirror 则由独立策略控制，使手机发消息后立即切后台仍可通过 poll 补收成功持久化的副本。

HTTP assistant reply 保留 `turn_id`（仅 persisted memory id，可为空），并同时返回兼容字段
`msg_id`（传输 correlator）。手机非流式且 critical 已落盘 turn_id 时，两者相等；无 persisted
turn_id 时 `msg_id` 仍由 sink mint 不透明 transport id，`turn_id` 保持空，不伪造旧日志身份。
桌面流式路径的 `_stream_msg_id` 可与 persisted `turn_id` 不同。mobile 普通聊天的
provenance 是 `mobile`（prompt、probe 与观测），实时来源也是 `mobile`（不启用 desktop stream，
不激活 desktop），但 USER_CHAT 的 mobile durable mirror 是独立策略，在通道启用且 mirror 开启时尝试入队一次。该
transport `msg_id` 也用于同一 assistant turn 的 WS `channel_message.msg_id` /
`message_segments.msg_id` 与 mobile queue `id`/`turn_id`。
`/desktop/wake` 只有 Path A 回放已有 assistant turn 时返回 reply，并保持该次回放的
`turn_id` / `msg_id`。Path B 只确认 autonomy signal 已入队，不生成新 turn ID。

---

## 桌宠控制端点（SEC-AUTH-1，2026-06-11 已收口）

以下端点均需 `Authorization: Bearer <YEXUAN_ADMIN_SECRET>` header，无 token 或 token 错误返回 401/403：

| 端点 | 影响 |
|---|---|
| `POST /desktop/activate` | 激活 desktop channel；鉴权失败不执行通道操作 |
| `POST /desktop/wake` | Path A 回放一次已有 trigger turn；否则 Path B 只入队有时效的 autonomy signal。鉴权失败不回放、不入队 |

`POST /desktop/deactivate` 已作为 legacy 删除（下线由 `/ws/desktop` 断连触发
`set_active(False)` 处理，HTTP 版从未被调用；cc-tasks round-接口盘点，2026-07-11）。

---

## 桌宠 WebSocket

### 工单 305 · 桌面聊天请求对账

`POST /desktop/chat` 和桌面 `POST /upload/ingest` 可携带 `X-Presence-Chat-Request: dc-<13 位 Unix 毫秒>-<32 位小写十六进制>`。后端在工具与附件处理前写入持久回执，使用原 chat scope 和桌面执行链。调用方 token label 与 owner 共同限定回执，键与 `/v1/owner/turns` 隔离。同 ID 异载荷返回 409，同 ID 在途或已失败也不会再执行。提交 ID 的时钟窗口为过去 24 小时及未来 5 分钟，回执至少覆盖该窗口，之后沿用最多 30 天及既有数量限制。

`GET /desktop/chat/requests/{request_id}` 使用同一 chat scope，返回 `request_id` 与 `status`。状态包括 `running`、`completed`、`failed`、`not_executed`、`interrupted_unknown`、`unknown`。已完成回执带 `turn_id`、可用时带 `msg_id`，历史可读时返回 `result`。持久回执复用现有 owner-turn 观测，不保存请求或回复正文。进程退出后未终结的回执保留未知状态。找不到记录、旧后端没有查询接口、传输失败都只能继续对账。

模型额度拒绝且无可用回复时，`POST /desktop/chat` 返回 503，`detail` 为
`upstream_quota_exhausted`。对应 `failed` 回执可带同值的 `error_code`，
供桌面保留草稿并显示明确的手动重发提示。过程不会自动重放。

HTTP 回复、`tool_activity`、`message_stream_start` 和 canonical `channel_message` 携带同一 `request_id`。同轮流式增量和结束帧通过既有 `msg_id` 关联。工具状态独立于整轮状态。确认前置拒绝时使用 `not_executed` 与 `X-Presence-Chat-Rejected: 1`，桌面可使用新 ID 发送。无请求头的客户端沿用旧协议。手机消费端无需升级。

### 工单 307 · 连接所有权与正文恢复

每次接纳桌面 WS 都分配单调 connection generation。hello/pong/ACK 在无 await 的临界区检查
WS 与代次，只有当前连接可修改共享心跳、ACK 和连接状态。待确认动作绑定发送代次，替换或断线以
connection_replaced/disconnected 收尾；旧接收循环、finally 或心跳超时不能清理或关闭新连接。
channel_message、stream 与 segments 继续使用原 fire-and-forget 协议。

桌面将服务器执行完成与正文已呈现分开：completed 无 result 时保留 request_id/msg_id/turn_id，
显示已执行但回复暂不可恢复，只查询原回执或按显式 turn_id 恢复历史。unknown、failed、
interrupted_unknown 不自动重发，仅 not_executed 允许用户以新 ID 重试。
客户端有界退避查询最多观察 90 秒、间隔最多 15 秒，请求年龄上限 12 分钟；独立截止计时覆盖挂起
GET。终态或完整 canonical 回复停止自动查询，配置/角色切换使旧观察失效。无新增 scope、设置或
持久服务端状态；旧客户端保持原恢复界面，手机合同不变。部署顺序为后端先行、桌面随后。

确定性所有权测试撤销消息入口检查时，迟到 pong/ACK 污染回归失败；恢复后相关 WS/视频通话测试
56 项通过（本地 Python 3.14 仅作补充，标准验收以当前 head 的 3.10/3.12 CI 为准）。桌面隔离
浏览器与单测覆盖正文恢复、去重及只读查询。真实 Windows/Tauri 与 OrangeVPS 断网/重启联调仍 open，
Gmail 不在 307 验收范围。详见桌面 docs/chat-correlation.md。

文件：`channels/desktop_ws.py`

端点：`ws://127.0.0.1:8080/ws/desktop`

### 鉴权方式（R9 / SEC-WS-1 final，2026-06-11）

服务端鉴权集中在 `admin/auth.authenticate_ws()`，只接受安全的 header 鉴权：

| 方式 | Header / Param | 状态 |
|---|---|---|
| Authorization header | `Authorization: Bearer <secret>` | **唯一支持方式** |
| query param | `?token=<secret>` | **已移除；请求会被拒绝** |

- token 值在任何情况下均不出现在日志输出或错误响应中。
- uvicorn access log 的 `QuerySanitizeFilter`（`admin/log_filter.py`）仍就位，覆盖其他 query 参数泄漏风险。
- 失败（无 token / 错 token / 未配置 secret）时以 code `1008` 关闭连接。

**客户端迁移（PresenceKit-desktop）已完成**：客户端通过 Tauri Rust native bridge 在连接头中发送
`Authorization: Bearer <secret>`；服务端不再读取或接受 URL query token。

行为：
- 单连接：新桌宠连接会替换旧连接。
- 普通消息：`push_message()` 发送 `channel_message`，不等 ack。
- 叙事分段：`turn_sink` 在普通消息之后并行发送 `message_segments`，不等 ack。
- 桌面动作：`push_action_and_wait()` 发送 `action`，最多等 5 秒 ack。
- 所有自动生成的 `msg_id` 使用 UUID hex，是不透明字符串；客户端/固件不得按数字或时间戳解析。
  并发 action 各自持有唯一 ID，避免 `_pending_acks` 互相覆盖；需要关联流式帧与 canonical
  消息时仍由调用方显式复用同一个 ID。
- 梦境邀请：desktop 工具推送 `dream_invite` action；PresenceKit-desktop 收到并 ack 后打开 Dream 窗口。
- 玩耍邀请：desktop 工具推送 `toy_invite` action；PresenceKit-desktop 在「玩耍模式」开关开启时打开 ToyWindow，关闭时忽略并正常回 ack。
- 心跳：服务端每 20 秒发 `ping`，超过约 70 秒没有 `pong` 会断开。

桌宠上线时会把 `DesktopChannel` 设为活跃；断开时取消文件 fallback 活跃标志。

### Proactive turn 广播一次，不落盘补发

`_fallback_active` 由 `admin/routers/chat.py` 在每次 `/desktop/chat` 请求时置 `True`，无 TTL，只在
WS 断开时才清掉（见 `channels/desktop_ws.py`）。这意味着桌宠客户端长时间未连 WS（例如整个 App
被关掉）时，`DesktopChannel.is_active` 仍可能因为这个陈旧标志返回 `True`。

`core/turn_sink.py::_fanout` 因此对 `TurnSource != USER_CHAT`（trigger / sensor / watch）的
proactive turn 单独加了一层过滤：只有 `channels.desktop_ws.is_connected()` 为真时才把 desktop
留在 fanout 目标里；WS 未连接时直接把 desktop 从 targets 里摘掉，**不会**调用
`DesktopChannel.send()`、也就不会写 `channel_queue.json`。此前的行为是照样写文件，等桌宠端下次
打开时一次性把积压的所有 proactive 消息都当作"刚收到"弹出来，跟触发时间完全脱节，很出戏。

USER_CHAT 来源（`/desktop/chat` 或 `/mobile/chat` 的同步回显）不受此过滤影响——那是当次请求的直接响应，理应可靠送达。
WS 在线时因瞬时网络问题导致 `push_message` 失败，仍然走 `channel_queue.json` 兜底（短时缓冲，不
是长期补发队列）。

---

## 设备 WebSocket（ESP32 等具身硬件）

文件：`channels/device_ws.py`

端点：`ws://<后端局域网IP>:8080/ws/device`

独立于 `/ws/desktop` 的模块级单例（独立的 `_current_ws` / `_lock` / `_pending_acks` / `_last_pong` /
`_connect_time` / `_heartbeat_task`），设备和桌宠可同时在线、互不踢线。鉴权方式、心跳规则、
消息帧格式（`hello_ack` / `ping` / `pong` / `channel_message` / `message_segments` /
`message_stream_*` / `action` / `ack`）与 `/ws/desktop` **完全一致**，板子和 PC 客户端解析逻辑一致。

设备上线时会把 `DeviceChannel` 设为活跃；断开时设为不活跃（MVP 无文件 fallback，`DeviceChannel.send()`
在 WS 未连接时直接返回）。

### 出站队列 + 单 writer 任务（CC-18，设备通道解耦）

`device_ws` 的所有 `push_message` / `push_segments` / `push_stream_start/delta/end` 不再逐帧
`await send_text`，而是先 `enqueue_json()` 非阻塞入队，真正的网络发送收敛到连接建立时启动的
单个 `_writer_loop()` 协程。动机：ESP32 走 WiFi 且渲染时不读 socket，TCP 缓冲一满 `send_text`
就阻塞——旧实现下整条流会被最慢的客户端限速，桌宠端跟着变慢。

- 出站队列（`maxsize=64`）随连接建立创建、断开或被新连接顶替时清空并取消 writer。
- 队满时：新帧若与队尾同为 `message_stream_delta` 且 `msg_id` 相同，原地合并 delta 字符串（无损）；
  其余情况丢弃并 WARN——`stream_start/end`、`channel_message`、`segments` 不该在 64 深度下丢，
  真丢了说明设备端已经死了，心跳会在 70s 内踢掉。
- writer 对连续同 `msg_id` 的 delta 帧做 ~100ms 聚合再发送（单帧不超过 512 字节），设备屏幕
  不需要逐 token 刷新。
- `push_action_and_wait`（action + 等 ack）和心跳 ping/pong 不走队列，保持直发。
- 桌宠通道（`desktop_ws`）不受影响，仍是直接 `await send_text`（本机回环，快且保序习惯不变）。

### `channels/ui_push.py` — 交互式推送 fanout

`admin/routers/chat.py` 的流式推送（`message_stream_start/delta/end`）与 `core/turn_sink.py` 的
`message_segments` 推送不走 `channels.registry.broadcast()`，而是通过 `channels/ui_push.py` 直接
fan 到所有已连接的 UI 客户端（桌宠 + 设备）：

- `ui_push.any_connected()`：桌宠或设备任一在线即为 `True`，作为流式路径的启用 gate。
- `ui_push.push_stream_start/delta/end(msg_id, ...)`：向所有已连客户端广播流式帧。
- `ui_push.push_segments(...)`：`turn_sink` 内部按「该 channel 是否确实在本轮 fanout targets 内」
  精确门控，避免向从未收到过对应 `channel_message` 的客户端推送孤立的 `message_segments`
  （破坏单一展示路径的不变量）。
- `ui_push.pseudo_stream_push(text, *, msg_id, char_id="", round_id="", profile="default")`
  （Brief 84）：服务器端伪流式打字机回放，见下方「伪流式」一节。

### 伪流式（Brief 84）

真流式（token 级）只接在 1v1 owner chat（`/desktop/chat`，见下方协议）。Stage 群聊、梦境聊天、
coplay/活动聊天（chess/gomoku/reading 的 `*_chat`/`*_comment`）原本都是整段 `push_message` 或
纯 HTTP 响应，视觉生硬。`ui_push.pseudo_stream_push()` 复用 1v1 已有的 `message_stream_*` 帧
契约，把整段回复按标点/换行切句、句内切 2-6 字一块，逐块推 `push_stream_delta`，前端零新帧类型：

- 行为：`push_stream_start(msg_id, char_id?, round_id?)` → 按块 `push_stream_delta` →
  `push_stream_end`。**不发 canonical 帧**——调用方仍需照旧发送 `push_message`（同一个
  `msg_id`）完成替换，与 1v1 契约一致。
- 分块/节奏：块间 30-80ms 随机；总时长上限默认 ~4s，超长文本自动加速收敛到该上限，不会让
  一段长文回放数十秒。全部参数进 `config.yaml` 的 `pseudo_stream:` 节（含总开关，默认开），
  支持按 `profile` 覆盖（如梦境模式 `profile="dream"` 更慢一档贴合气氛）。
- fail-open：未连接、配置关闭、文本切不出多块、或推送过程中任何异常，都直接返回，绝不影响
  调用方后续的整段消息发送——这也是为什么函数本身从不抛异常。
- 接入面：
  - **Stage 群聊**（`core/stage/runtime.py` `deliver()`）：msg_id 在 pseudo-stream 帧与
    desktop canonical `push_message` 之间共享；`device` 通道的 canonical 推送同样显式传入
    这个 msg_id（`device_ws` 也会收到 pseudo-stream 帧，firmware 靠 msg_id 匹配 stream 帧
    与 canonical 帧，两者必须一致，见 `firmware/ws_client.cpp`）。多角色连续发言天然串行
    回放（deliver 本就逐条 await）。
  - **梦境聊天**（`admin/routers/dream.py` `dream_chat`）：`dream_turn()` 全程零 WS 副作用
    （isolation 不变量），伪流式改在路由层、拿到 `reply` 之后调用，不占用 `conversation_lock`；
    HTTP 响应新增可空的 `msg_id` 字段，供前端与本次响应去重关联（同 1v1 的 HTTP fallback
    机制）。
  - **coplay/活动聊天**（`core/activity/pseudo_stream.push_companion_reply`，被
    `chess_chat`/`chess_comment`/`gomoku_chat`/`gomoku_comment`/`reading_chat` 复用）：只有
    产出角色对话正文的接口接入；落子/翻页等纯状态接口不接。`comment=None`（本步不评论）时
    不推送，响应 `msg_id` 为 `null`。
  - device_ws 已有的 delta 合并背压逻辑（见上）对伪流式帧天然兼容，不需要改。

### 设备动作 fanout

`core/tool_dispatcher._push_desktop_action()` 会向所有已连接的 `desktop_ws` / `device_ws` 推送
动作并等 ack，**任一 ack 成功即返回 "ok"**（例如 `show_heart` 的实际执行方是设备）。全部离线或全部
ack 失败时降级到 `data/runtime/agent_actions.json` 文件队列。

---

## 桌宠流式输出协议（Spec #9，2026-06-13）

`/desktop/chat` 且 WS 已连接时，主生成回复通过 WS 流式推送；记忆写入和 scrub 依赖完整文本，不受影响。

```
HTTP /desktop/chat 触发 turn
        ↓ conversation_lock 内
  route_pretool ⇉ fetch_context（并行，互不依赖）→ build_prompt
    ├─ desktop: info + desktop；mobile: info
    ├─ 先尝试统一白名单快速路径；Path C 激活时只跳过普通 probe
    └─ confirmation / missing input 直接形成结构化回复，不进入主生成
        ↓
  run_llm_stream() ── 逐 token ──→ 可选段落状态机 → push_stream_delta()
                                      达阈值后的句末即时补空行，前端实时拆泡
        ↓（流结束，拿到完整 reply）
  scrub / clean_reality_reply_text
        ↓
  record_assistant_turn(exclude_origin_channel="desktop")  ← 不通过 fanout 推 desktop
        ↓
  push_message(canonical, msg_id=_stream_msg_id)           ← 前端用干净版替换临时气泡
        ↓
  HTTP response 返回（msg_id=_stream_msg_id，与 WS 帧共享）← 3s fallback 计时器凭此 dedup
```

`run_owner_chat_turn` 每轮结束会打一行 `[owner_chat/timing]` INFO 日志（`probe` / `ctx` /
`prompt` / 流式分支的 `first_delta` + `stream` 或非流式分支的 `llm` / `chars` + `c/s` / `post` /
`total`），纯 logging 不改变行为，用于定位"感觉慢"是否有真实机制支撑。

### 流式帧类型

三种帧共享同一个 `msg_id`，前端凭此关联到同一条消息：

| 帧类型 | 方向 | 含义 |
|---|---|---|
| `message_stream_start` | server→client | 流开始，前端创建空临时气泡；同时停 loading 指示器 |
| `message_stream_delta` | server→client | 增量 token（`delta` 字段），前端追加到临时气泡文本 |
| `message_stream_end` | server→client | 流结束，前端关闭打字光标，等 canonical 替换 |
| `channel_message`（同 msg_id）| server→client | scrub 后干净版，前端用此内容替换临时气泡 |

### 表情包副作用 payload（Brief 109）

`core/output/sticker.py` 保持 QQ 的 OneBot 图片发送不变；同时通过
`channels.registry.broadcast()` 向活跃的 desktop/mobile 通道发送一条空文本消息，并在 payload
中附带可选 `sticker` 字段。字段值为 `{"kind":"sticker","emotion":"...","data_url":"data:image/...;base64,..."}`。
它不包含本机绝对路径，桌宠 WebSocket 的 `channel_message` 与 mobile poll 队列均原样携带。
客户端是否以及如何渲染该字段由各自仓库的独立工单决定；不识别该字段的旧客户端可忽略它。

### 聊天产物 payload（可选字段，sticker 同模式）

`channel_message` 与 mobile poll 队列可附带 `artifacts[]`：`id`/`filename`/`mime`/`size`/`download_url`，可预览文件加 `preview_url`。不含正文与本机绝对路径。只经 desktop/mobile `send()` kwargs 传递；QQ/设备不接此字段。旧客户端可忽略未知字段。手机 App 已解析并显示文件卡片（预览/下载，`current`，工单 M2）。artifacts 元数据按 `turn_id` 持久化为 `runtime/chat_artifacts/{char_id}/{uid}/turn_links.json`（仅公开 payload，FIFO 500 回合，不复制文件），`GET /chat-log/{date}` 的 entry 带 `artifacts[]`，刷新历史后卡片仍在；观测见 `GET /observability/chat-artifacts` 的 `turn_links`。

**约束：**
- QQ / mobile 链路不走流式，只收完整 `channel_message`。
- Dream pipeline 不经 `run_owner_chat_turn`，不受影响。
- 前置工具路由（快速路径、probe、确认/补参）本身不走流式，只有主生成那一步流式推送。
- WS 断流时，`run_llm_stream` 累积已产出的 token 作为 reply，`record_assistant_turn` 用完整文本。
- `output.segment_enforce.enabled=true` 时，只改发往 UI 的 delta 与最终 canonical；原始 chunk 仍单独
  累积并写入 memory。状态机达到 `min_len` 后等到 `。！？…`，在下一句开始前补 `\n\n`；右引号与
  XML/NMP 闭合标签先完整发出，避免拆坏流式渲染。关闭或异常时 delta 原样透传。

### 群聊回合帧的 `domain` 字段（Brief 100）

`group_round_start` / `group_round_end`（`channels/desktop_ws.py`，帧表见
`docs/modules/companion/stage.md` §四）新增可选字段 `domain: "reality" | "dream"`。缺省即
`reality`（`core/stage/runtime.py` 的既有调用点不传该参数），旧客户端忽略未知
字段即可，零破坏。群聊梦境（Dream Stage）回合固定传 `domain="dream"`
（`core/stage/dream_runtime.py`）。`channel_message` / `message_stream_*` 本身的
`"source": "reality"` 字段**未**扩展——群聊梦境的伪流式与 canonical 推送仍走这两个
帧类型（`channels/desktop_ws.py::push_message()` / `channels.ui_push.pseudo_stream_push()`），
前端目前只能靠外层 `group_round_start/end` 的 `domain` 或消息本身的 `char_id` 归属
判断域，不能依赖 `channel_message.source`。

### 前端 dedup 与 fallback

- HTTP response 的 `msg_id` 在流式路径下等于 `_stream_msg_id`（与 WS 帧一致）。
- 前端 3s fallback 计时器发现 `wsMsgIdToLocalIdsRef.has(msgId)` = true 时取消（canonical 已替换）。
- WS 流中途断开时，fallback 计时器检测到 `streamingLocalIdRef.has(msgId)` → 用 HTTP 全文替换临时气泡，避免双气泡。

### 一轮 assistant turn 的完整事件契约（CC-17）

跨 desktop / device / mobile / QQ 所有通道，一轮 assistant turn 在传输层遵守同一契约：

1. 一轮 turn = 可选的 `stream_start → stream_delta×N → stream_end`，之后**恰好一条**
   同 `msg_id` 的 `channel_message`（canonical，`strip_render_tags` 剥标签后的文本），
   之后**可选一条**同 `msg_id` 的 `message_segments`。
2. `channel_message` 是流式路径的 **finalizer**：客户端不得把它当成另一条独立消息叠加渲染
   （前端应按 `msg_id` 替换/关联同一气泡，而非追加新气泡）。`message_segments` 是可选增强，
   客户端不得依赖其存在——不认识该帧类型或帧未到达时都要能安全降级为只显示
   `channel_message` 的纯文本。
3. `stream_end` 与 `channel_message` 之间存在毫秒级间隔（Brief 37 之前曾达秒级——
   `detect_emotion` 一次 LLM 往返曾挡在这里，最长 8s 超时；Brief 37 后已挪到 send
   之后异步执行）：两者之间只会 `await pipeline.effects.capture_critical(...)`
   （`record_assistant_turn` 的关键段，只做本地落盘写短期/事件记忆），这是正常
   时序，不代表连接异常或消息丢失。`channel_message` 发出（send）之后，
   `record_assistant_turn` 才用 `asyncio.create_task` 调度
   `pipeline.effects.run_deferred_effects(...)`（detect_emotion / mood_state / mid_term
   等），不阻塞任何通道的收发。
4. 触发器 / 主动发言（`TurnSource.TRIGGER`）没有流式帧，直接发 `channel_message`
   （+ 可选 `message_segments`），前端应把它当作一条完整新消息追加。`desktop_wake`
   Path B 的 HTTP 入队动作本身不属于 assistant turn；只有 autonomy 后续选择
   `talk_owner` 时，才按这条主动发言契约收到 WS 帧。
5. 各路径实际发帧情况：

   | 路径 | 流式帧 | `channel_message` | `message_segments` |
   |---|---|---|---|
   | 聊天·流式（`/desktop/chat`，desktop 或 device 已连接） | 有（仅发往 desktop） | 有：`push_message()` 直发 desktop（不经 `exclude_origin_channel` 排除的 fanout） | 有（可选）：`push_message` 之后同 `msg_id` 直发 desktop；其余活跃通道仍走 `record_assistant_turn` 的常规 fanout，按「该通道是否在本轮 targets 内」判断是否收到 |
   | 聊天·非流式（mobile / QQ 入口，或 desktop 无 UI 连接） | 无 | 有：`record_assistant_turn` 常规 fanout 广播给除发起通道外的活跃通道；发起通道本身只通过 HTTP response 拿到 reply，不额外收 WS 帧 | 有（可选）：随常规 fanout 发给 targets 中的 desktop / device |
   | 触发器 / autonomy `talk_owner` 主动发言 | 无 | 有：`record_assistant_turn` 常规 fanout | 有（可选）：同上 |
   | `desktop_wake` Path A（历史 pending trigger turn，HTTP 直接返回） | 无 | 无——完全不经 WS，`reply`/`msg_id` 只出现在 HTTP response 里 | 无 |
   | `desktop_wake` Path B（HTTP 返回 `queued_autonomy_signal`） | 无 | 无；客户端继续监听既有 WS，queued 不承诺后续一定发言 | 无 |

---

## Narrative Message 双轨协议

`core/turn_sink.py` 通过 `core/narrative_parser.py` 把 LLM 回复解析为只读 segments 视图：

| segment type | 含义 |
|---|---|
| `say` | 台词 |
| `do` | 动作 |
| `env` | 环境 |
| `feel` | 感受 |
| `narration` | 未标记文本或容错降级 |

桌面在线时，原始 tagged 回复仍用于 desktop 双轨展示，同一个 `msg_id` 会收到两条消息：

```json
{"type":"channel_message","content":"你好","msg_id":"..."}
{"type":"message_segments","content":"你<hl>好</hl>","segments":[{"type":"say","text":"你<hl>好</hl>"}],"msg_id":"..."}
```

`channel_message.content` 已全剥标签（纯文本）；`message_segments.content` 保留段内样式标签供 PresenceKit-desktop 渲染。

PresenceKit-desktop 的 `ChatPanel` 按 `msg_id` 关联两条消息；`message_segments` 先到时会暂存。
旧客户端忽略未知 `message_segments` 即可继续工作。QQ / mobile 输出会移除所有展示
标签（含 `<hl>/<big>/<sm>`）；reality history / event_log 同样保存纯文本。

### 段内 Inline 样式标签（CC-06）

`INLINE_STYLE_TAGS = {"hl", "big", "sm"}` — 这三种标签由 `narrative_parser.py` 在 `segment.text` 里保留，
不作为段类型、不切分 segment；`content` 字段全剥（`_ALL_TAG_RE`）。

- `<hl>词</hl>` — 强调/重音（桌面渲染为主题色 + 粗体）
- `<big>词</big>` — 放大（`font-size: 1.18em`）
- `<sm>词</sm>` — 缩小（`font-size: 0.85em, opacity: 0.8`）

QQ / mobile canonical / memory / hidden_state 继续使用纯文本 — `strip_render_tags` / `_ALL_TAG_RE`
作为通用正则已覆盖这三个标签的剥除。桌面 `inlineStyle.tsx` 的 `renderInlineStyled()` 负责解析渲染。

两种信封均可携带可选 `char_id` 发言人字段；旧客户端忽略未知字段即可。mobile 主动消息队列
和 desktop 文件降级队列同样按需写入 `char_id`，QQ 当前只接受参数、不改变文本渲染。

### 句级表演 spec（perform，Brief 20）

`message_segments.segments[]` 的 `say` 段可以额外携带可选 `perform` 键，驱动桌面端 3D/Live2D
逐句表演；整体缺失 = 无表演标注，字段为 `null` = 不覆盖该通道（客户端回落 mood 基调层）：

```jsonc
{
  "type": "say",
  "text": "才、才没有等你很久呢",
  "perform": {                  // 可选
    "expression": "happy",      // neutral|gentle|thinking|happy|sad|surprised|angry|sleepy|yandere | null
    "intensity": 0.7,           // 0~1，缺省 0.6
    "head": "tilt_r",           // nod|shake|tilt_l|tilt_r|dip|null
    "posture": "lean_in",       // lean_in|lean_back|shrink|straighten|null
    "gaze": "away",             // user|away|down|wander|null
    "energy": 0.4               // 0~1，缺省 0.5
  }
}
```

由 `core/perform_mapper.py`（`enrich_say_segments`）在 `build_say_segments()` 之后、`push_segments`
之前挂上；fail-open——任何内部异常/超时都原样返回未标注的 segments，绝不影响主流程。
模块职责、rules/llm 两个 provider、词典维护方式见 `docs/modules/companion/perform-mapping.md`。
perform 字段属于 v0.1 `message_segments` 契约；权威入口见 [三仓契约（contracts/three-repo）](../../contracts/three-repo/) 和桌面仓的 `docs/protocol-v0.md`，映射细节见 `docs/modules/companion/perform-mapping.md`。

---

## Brief 171 remote delivery boundary

`/mobile/chat` is the mobile foreground owner-chat endpoint; the versioned
`/v1/owner/turns` endpoint is the new owner-input adapter with token-profile
and idempotency contracts. Both use the same Reality pipeline. The older
historical note that described `/mobile/chat` as removed is stale and is not an instruction
to remove the route.

When `deployment.mode=remote_server`, desktop delivery does not write
`channel_queue.json` or `agent_actions.json` as a client fallback. Desktop
actions are successful only after the WebSocket action ack; offline and
failed-ack results are explicit failures.

## 文件降级

当 WebSocket 不在线或发送失败时：

| 文件 | 用途 | 写入方 | 读取方 |
|---|---|---|---|
| `data/runtime/channel_queue.json` | 普通消息队列 | `DesktopChannel._write_to_queue()` | 桌宠端轮询 |
| `data/runtime/mobile_queue.json` | 手机主动消息队列 | `MobileChannel._write_to_queue()` | 手机端 `/mobile/poll` |
| `data/runtime/agent_actions.json` | 桌面动作队列 | `tool_dispatcher._push_desktop_action()` / `DesktopChannel.send(..., behavior=...)` | 桌宠端轮询 |

所有上述路径都通过 `core/sandbox.get_paths()` 获取，测试模式会切到 `data/test_sandbox/{session}/`。

---

## 文件 / 图片上传

三端统一走 `POST /upload/ingest`。该接口需 Bearer token 鉴权（SEC-AUTH-1，2026-06-11 已收口）；
接口同时兼容旧单文件字段 `file`，以及新多文件字段 `files`：

| 参数 | 说明 |
|---|---|
| `file` | 单文件上传字段，向后兼容旧客户端 |
| `files` | 多文件上传字段，图片可多传 |
| `message` | 用户附言（可选，默认空） |
| `channel` | 来源通道标记（默认 `desktop`） |

- QQ 路径仍由 NapCat 推 `[CQ:file]` 触发，内部走同一个 `media_processor.ingest_file_bytes`
- QQ 图片路径仍由 NapCat 图片 URL 触发，内部走同一个 `media_processor.ingest_image_bytes`
- 文档落 `data/inbox/{ts}_{原文件名}`；图片新图落 `data/inbox/{ts}_{sha8}_{原文件名}`
- 文档支持类型：`.txt` / `.md` / `.docx`
- 图片支持类型：`.jpg` / `.jpeg` / `.png` / `.gif` / `.webp` / `.heic` / `.heif` / `.bmp`
- 文档只能单个上传；图片可以通过 `files` 多张上传；文档和图片不能混传
- 图片按原始 bytes 计算 sha256，描述缓存写入 `data/cache/image_cache/{sha256}.json`；命中缓存时不再落盘同一张图，也不再调用 vision
- 文档大小上限 5MB，图片大小上限 10MB（单张）；超出返回 413
- 不支持类型（`.pdf` / `.zip` / `.exe` 等）上传返回 415；QQ 文件路径返回"看不懂"提示
- 422 表示请求形态或解析失败，如空文件列表、文档多传、文档图片混传、图片无法解码、缺少解析依赖、文件读取失败。
- 图片允许空附言。聊天记录保留原附言和媒体引用。视觉服务报错或没有返回描述时，后端尝试保留原图，向主模型说明本轮未能识别，直接生成回复。该轮跳过工具探针和工具循环。媒体引用的 availability 仅表示原件是否可取。空描述无法命中识别缓存。
- 多图优先合并识别。视觉服务拒绝批量请求或返回的编号无法对应全部图片时，仅对缺失的图片逐张补识别，共用一次视觉超时预算。已识别的图片保留各自描述，未识别的按序号告知主模型。整批只产生一轮聊天。鉴权失败、限流或连接超时不会触发拆分重试。旧版视觉描述缓存首次复用时会重新识别，避免沿用串图结果。
- 空文档可正常处理，由 LLM 自然回应

---

## 跨通道接续

`Pipeline.build_prompt(..., channel="qq"|"desktop"|"mobile")` 会记录上一轮通道：
- 如果本轮通道和上轮不同，会在层 1 的 `perception_block` 注入一句接续提示。
- 这只影响本轮 prompt，不写入长期记忆。
- 工具结果不走 `perception_block`，只走层 10 `tool_result`。

当前 channel name 显示映射只内置了 `qq`→QQ、`desktop`→桌宠；`mobile` 会直接显示为
`mobile`。

---

## 启动模式

| 模式 | 行为 |
|---|---|
| 正常模式 | 注册桌宠通道；`qq.enabled=true` 时注册 QQ 通道并连接 NapCat；启动管理面板（如配置开启） |
| `qq.enabled=false` | 不连接 NapCat，不启动 QQ 消息队列；桌宠、管理面板和调度器照常运行 |
| `standalone_mode=true` | 不连接 NapCat，不启动 QQ 消息队列；桌宠通道直接设为活跃 |

---

## 维护要点

T1：`admin.routers.chat.run_owner_chat_turn` 的兼容转出已删除，chat/mobile/owner_turn/companion
直接调用 `core.owner_chat.service`。HTTP 会话错误映射与 Reality 准入分别归
`admin.session_requests`、`admin.reality_admission`。准入/冻结身份与锁在 service，生成前准备、
流式生成、最终 turn_sink 落盘/投递分别位于 `prepare`、`generation`、`delivery`。
Pipeline 与 turn_sink 的权威及所有通道协议、事件顺序不变；见
[AR-01 迁移证据](docs/archive/system/modularization-ar01.md) 和 [T1 切断验证](docs/archive/system/migration-cutover-t1.md)。

1. 新增输出通道时，实现 `channels.base.BaseChannel`，在 `main.py` 启动阶段注册。
2. 不要在业务模块里直接写 `runtime/channel_queue.json`、`runtime/mobile_queue.json` 或 `runtime/agent_actions.json`，统一走 `DesktopChannel` / `MobileChannel` / `tool_dispatcher`。
3. 桌面动作优先走 WebSocket ack；只有失败或离线时才降级到文件队列。
4. 如果改跨通道感知，检查 `Pipeline._last_channel` 和 `perception_block`，避免把工具结果再次注入层 1。
# Device action routing (Brief 132)

Backend actions use static ownership rather than transport fanout. `show_heart` is device-only
and is sent only through `device_ws`; it never waits for a desktop acknowledgement or enters the
desktop file queue. Desktop-owned actions are sent only through `desktop_ws` and retain their
existing file fallback. Unknown actions fail closed. Device clients return an `ack` with
`ok: false` and `error: "unsupported action type"` for unknown action types. This does not change
the desktop WebSocket v0.1 hello or introduce capability negotiation.

## Mobile inline display copy (2026-09-09)

`/mobile/chat` (including mobile upload replies) and mobile poll queue items may carry `display_text`. The original `reply`/`content` remains canonical plain text for old clients, notifications, voice, quoting and deduplication. The optional copy retains only `<hl>`, `<big>`, `<sm>` tags after normal reply cleanup. HTTP and durable mirror use the same outgoing paragraph layout. The existing poll endpoint exposes the queue field read-only under chat scope; no separate store is introduced. Ack, IDs, TTL, locks and relay signal payloads are unchanged.

Flutter validates that parsing this copy reproduces canonical text, otherwise falls back to canonical. It matches desktop inline rendering: hl uses the theme red color (danger palette slot) and weight 600, big 1.18x, sm .85x and .8 opacity. Parsing precedes animation, styles survive paragraph splitting and text selection. This covers reality HTTP replies, uploads and turn-sink mobile delivery; old plain-text chat-log history cannot recover removed tags. Dream/group formatting outside this reality contract remains roadmap.

## 聊天回合思考读取（2026-09-11）

`current`：GET `/chat/turns/{turn_id}/reasoning` 要求 memory.read，标准 desktop/mobile
profile 可读取已关联的 Reality owner 回合，返回 available/entries（含 parts）。
桌面/手机共享 owner 入口在生成期间关联调用，工具循环子任务同样关联，post-process
前停止采集关联，防止后台思考串入；关联失败不影响回复。旧归档不推测关联。
原 admin-only 全局归档接口不变。无新增生成开关，不修改正文、WS、poll、ack 或 TTL。
`current`：桌面已消费历史条目的可选 `turn_id`，按回合展示思考入口。
`GET /chat-log/{date}` 仅从 assistant 尾部 emotion/intensity 元数据返回该 ID；
user ID、正文引用、重复 ID 字段不作为关联，旧无 ID 日志缺字段且不回写。
`observe`：真实对话后原生桌面重启、归档空态和重试联调尚未完成。
`roadmap`：手机历史 ID 消费，以及 QQ/主动消息/Dream/Stage 思考关联。

## Proactive history and inline display (2026-09-11)

current: talk_owner stamps the trigger write envelope; autonomy is conversational. The existing capture/slow pipeline records assistant-only history and trigger-aware memory with existing provenance. No candidate signal is represented as a user message. New trigger event-log blocks have timestamps and the reader handles assistant-only entries and canonical turn_id. The canonical ledger keeps inline display markup separately from sanitized memory text. /chat-log/{date} adds optional assistant_display_text by scope and turn ID; desktop replays it through the existing inline renderer with plain-text fallback. No new store, scope, notification or ack policy.

Validation: 48 related regressions plus 3 focused persistence/reload tests passed; desktop TypeScript and production build passed. observe: native desktop restart/phone rendering has not been tested; mobile optional styled history consumption remains roadmap. Historical stripped styles and previously unrecorded proactive messages cannot be reconstructed.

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


## 按需截图三端接入（2026-09-12，partial）

视频电话摄像头另走工单 265 的 `/video-call/camera/poll`、`/video-call/camera/result` 与 `/video-call/close`（chat scope），仅桌面视频电话窗口在摄像头开启时轮询；角色工具领取新帧，原有周期摄像头观察同时可按时间间隔进入 autonomy。此链不使用屏幕截图 poll/result、实验性视觉 shadow 或手机通道。

工单 266 的角色来电走独立 WS `video_call_invite`，桌面固定会话经 HTTP `/video-call/invite/respond` 回传接听/拒绝，超时由后端工具返回无人接听。接通后主人挂断经 `/video-call/invite/hangup` 回传，后端生成单次主动候选；该事件不充当普通 `channel_message` 或 `action` ack。

详见仓库 `docs/modules/companion/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。

## QQ 回复范围（276）

群聊与非 owner 私聊默认关闭，通过消息分发与客户端设置热更新。解析入口及出队入口检查同一准入规则；关闭时不记录群上下文、不更新 presence / owner 活动、不运行媒体/模型。owner 未绑定时私聊按其他用户处理。群聊打开后仍仅响应 @；不以主用户在群中发言为私聊。

群消息（包括主用户本人）和获准的其他用户私聊在梦境、活跃、主动账本、勿扰与媒体处理之前分流。两者只生成文本，提示只取角色名和当前发言，群聊另带同角色同群的近期记录。昵称和历史放在用户消息中，不读私人角色卡、日记或私聊历史，不走工具探针、工具循环、turn sink 或跨端广播。其他用户私聊暂不保留上下文。主用户私聊沿用原工具与记忆链。

OneBot 收件核对事件类型、发送人、群号、自发回声和账号，排队后再次检查账号、黑名单和开关。外部回复逐段绑定原目标，生成期间撤权或切换角色会拦截后续发送。群缓存按角色和群分桶，仍是旧点名路径的本地上下文，不提供平台送达证明或跨账号收件箱。


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。该段是284的表达基线；2026-10-25新增事件评价热开关、内在投影与观测，当前合同见 [affective-engine.md](affective-engine.md)。随机活动与成长等级控制仍不恢复。

QQ 默认 outbound_mode=reply_only：只回复 QQ 发起的当轮输入，不参与跨通道或主动广播。muted 拦截所有 QQ 文字/语音/图片，all 显式恢复旧广播。连接和空间授权独立；见 [分发设置](client-distribution-settings.md)。

## 情绪内外分离与 avatar 来源（2026-10-25）

/mood/state 的 current/intensity/has_signal 继续代表明确表达；新增 affect 为内在模拟投影，不应替代前端表情。事件正文独立在 memory.read 的 /mood/events。avatar_directive 新增可选 char_id/version/source_turn_id/source_at/expires_at；后端仍发旧白名单表达且 ttl_ms=6000，绝不由内部怒意强制覆盖微笑。更新桌面在统一 WS action 入口拒绝跨角色、过期和重复/乱序包，扣除传输延迟后保留TTL，丢弃仍ACK收件；旧无版本包兼容。手机仍使用既有轮询表达，未新增动作接口。详见 [affective-engine.md](affective-engine.md)。


### 317 mobile system push

The queue commits before wake selection. Proactive turn fanout can select data-only FCM for the matching owner and character. Ordinary chat continues to use its existing delivery paths. FCM registration is encrypted with a deployment secret and expires after 14 days without renewal. Client-side revocation suppresses new notifications immediately. Android background body reconciliation reads one exact message and leaves prefix ACK to the existing queue consumer. Provider acceptance is available in the existing delivery timing trace.

## 工单331：多格式聊天附件（current / observe，2026-11-16）

`POST /upload/ingest` 支持 CSV/TSV、XLSX、PDF、PPTX、JSON/JSONL、YAML、HTML、XML、日志和常用代码文本，保留 TXT/MD/DOCX及既有图片/语音入口。桌面TS/Rust/选择器与手机Dart/Android MIME和中英文提示同步；桌面附件提示可在右侧关闭，关闭不清除已选附件。

单文档5MB、图片10MB、单文档不与图片混传、正文50万字符限制不变；Bearer/chat scope、冻结角色、request_id、可信附言、media_refs、WS、队列和ACK不变。全文复用角色资料库/read_document及既有只读观测，不新增配置/权限/持久状态库。

CSV保留空格、空单元格、引号与换行；XLSX提取工作表和单元格地址、原始数字/日期值及公式文本，不执行公式；PPTX保留页序和正文/表格。PDF逐页提取文字，混合PDF无文字页标为未识别；纯扫描PDF返回422 `document_needs_ocr`，需上传页面图片或先转为可搜索PDF。容器超限返回422 `document_container_too_large`；损坏/加密/空正文返回 `file_parse_failed`；超过正文上限返回 `document_text_too_large`，均不静默截断。文档内图片、图表、版面和视频尚未自动视觉识别，旧DOC/XLS/PPT需转换。

验证：后端HTTP/资料库及相关59项、增量含换行31项、桌面7项Vitest、TS/Vite生产构建、Rust检查和附件原生测试、手机静态分析和84项发送/附件回归通过；隔离浏览器验证CSV发送、实际选择器过滤、右侧关闭和附件保留。observe：真实安装版/手机文件提供器/真实模型与生产部署未验收。详见 [331工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/331-multiformat-chat-attachments.md)。


## 2026-11-27：Reality 单轮删除与跨端停止（current）

`GET /conversation/state` 是独立于 mobile ACK/seq/history_index 的无正文控制快照；WS `conversation_changed` 只提示重读，不作为 assistant final。前台轮询、focus/reconnect 校准以及精确 turn/request 栅栏共同避免迟到消息、旧页或 outbox 复活。手机仍 final-only，并非 token streaming。

双端可停止一个 scoped execution，未准入用本 credential request 保存意图；实际 executor/provider stream 取消不依赖 HTTP waiter。committing/completed 不改终态，工具既成副作用不回滚。双端精确整轮删除并确认，只有桌面提供归档查看/恢复/repair；恢复不重发通知或改变 ACK 游标。协议、权限及验收边界见 [三仓总账](three-repo-interface-catalog.md) 与 [实施记录](conversation-control-delivery.md)。

### 外部文本收件箱

`core.social_inbox.GroupIngress` 接受服务端逐场所给出的 off / mentions / text 授权，缺省拒绝。OneBot 走 `core.qq_adapter.receive_group_text`，只接收已交付的群文本，不下载附件。主用户私聊保持原流程。

每个角色的 `DataPaths.social_store` 位于运行目录下的 `social/inbox.sqlite3`，按平台、接入账号、场所隔离。通知不取正文。快照上界只覆盖本地既有序号，整段清除记录水位，零散清除标记单行。只有显式 read 留下对应版本接触证据。编辑替换旧正文，撤回和淘汰删除正文与阅读证据，引用只存目标 ID。purge 按场所删除内容，保留防重放键。

原文缓存按场所设置小时数，留空不自动到期。已保存的时长继续有效。默认不按条数、字节数、页数或天数截断，实际容量仍取决于磁盘和 SQLite。显式传入的隔离测试容量用于复现淘汰。离线备份覆盖 data 运行目录，恢复时走 SQLite 完整性检查。备份中的历史副本随备份保留策略处理。

### 跨渠道交往合同

`core.social_channels.Channels` 是服务端适配器接口。Grant 由接入方按场所提供，登记授权版本、受众和到期时间。重启默认无授权，重放旧版本或同版不同权限会被拒绝。Interaction 的实际发话者与抄送、引文、转述分开。通知只列场所和数量，只有显式接触才有交往证据；关注、被搭话、确认往返分别计算。

保留交往依据和印象的来源版本，撤回和编辑级联失效。跨场所只按明确许可投影称呼或印象，关联不改变收件和发信资格。管理员检查传播来源用 propagation，不放入角色通知。跨渠道去重只信任适配器核实的原始引用，模型可重读或重新整理，工具、承诺认领与投递按来源防重复。一次性目标绑定场所、序号、代次及线程。超时和未知回执消耗投递资格，不转渠道。OneBot 使用异步投递，其他渠道的状态见各自接入记录。

### 身份与称呼

`core.social_identity.Identities` 按角色、平台、接入账号、平台内身份范围和实际发话者认人。只收件不建人物档案，接触后从来源动态解析人物。匿名不映射，代发保留场所内的代发身份。群名片以实际打开的版本为依据，按群和本地序号形成有效区间；旧群缓存不参与映射。

可信连接提供 OneBot 接入账号，特别关注逐次核对 scheduler.owner_id，展示前用 current 复验。其他平台没有验证绑定时一律不标主用户。人工昵称沿用角色 relations 配置，只有服务端单独批准对应群与账号时才取用。关联与拆分按原身份重算，不写权限表。identity_changes 保存操作、依据和时间，不含正文。

### 受众过滤与撤销

隔离回放中的模型入口是 `core.social_disclosure.Disclosure.invoke`。服务端给出来源序号、允许用途、相关人、保密标记与期限，缺少依据拒绝。公开人格单独批准且与场所授权版本绑定，不调用私人 persona、工具或记忆召回。昵称、引文、摘要和群消息只能进入用户数据。摘要模型读取不清未读，不代表角色见过原文。

来源规则保存在角色收件库，与原消息版本级联删除。派生物仅在内存保存，索引只拿不透明键。召回、生成后、交给保留接口及模拟发送前重新校验全部来源、身份操作代次、角色、受众和期限。调试只给计数。服务端可用 authorize 替换用途或禁用来源、Inbox.purge 清除场所；这些能力不作为聊天工具。真实长期保存和管理端纠错由后续单接入。

### OneBot 正式订阅和 QQ 官方回放

`core.social_qq.QQInbox` 只接受可信连接回调持有的当前连接实例。官方 GROUP_AT_MESSAGE_CREATE 按应用、群 openid、群内 member_openid 隔离，只有送达的点名。第三方 OneBot 另需明确账号授权、群绑定和普通文本范围。两种来源不互相补收，不自动发言。只收不发与 muted 停连分开。队列按接收时的连接、群授权与角色复核，撤回仅处理已交付的事件。

管理页「设备与连接 → 消息分发与客户端设置 → QQ · 回复范围 → 会话接入」按当前角色与桥登录账号指定群或确认好友。QQService 在登录成功及热重载时创建 Runtime 和独立消费任务。只接管选定会话，包括只收与仅点名范围内的分流，接管后不再走旧回复。未订阅的群、其他账号与主用户私聊仍按原流程。移除并保存恢复原分流，想保留收件且停止发送请选择只收。切换角色、断线、修改权限撤销在途选择，重启按现有授权恢复收件。未送达消息不能补读。

### 空闲选择与特别关注

`core.autonomy.runner_cycle.social_idle_cycle` 保留为独立回放。正式调度由 runner_cycle.tick 在主用户主动任务判断前调用 Runtime.schedule，当前会话忙时不抢占。每轮由阅读决策模型选择零个或多个场所，可按特别关注、主用户、回复及点名分别展开。主用户勿扰不会关闭独立阅读。回放由调用方提供当前是否空闲，勿扰或角色不匹配时不呈现。角色只接收场所、时间、条数、重叠标记和短期选择句柄。仅对实际呈现的句柄记录已展示，未入选的群继续等待。拥挤时保留普通群机会。

`Attention.decide` 支持延后、略过、清全部或普通条目、读最近原文或筛选主用户、点名及回复。清除只作用于菜单冻结的范围。略过后仍能主动浏览；历史入口可回看已清内容。打开前核对绑定和授权，未显示的裁剪部分不记阅读。提醒状态保存在收件库，随来源删除。该入口不唤醒主用户私聊或发送消息。

### 按需摘要与跳读

`core.social_digest.Summaries` 按角色所选文本路由异步整理。按每组 30 条遍历整个冻结范围，尾批保留。相同请求可复用或要求刷新，缺失部分可再次请求。摘要显示后仅清已覆盖来源，打开原文后才记实际接触。撤回和改授权使旧结果失效。开放模型对要点的准确性待盲评。

### 外部话题

`core.social_topics.Topics` 只在实际展开且仍有读取授权的原文上重建参与者、对话目标、未答问题和关闭状态。原生线程与引用优先，短时同发话者的明确续问可以沿用对象。缺失引用、同名和第三人称提及不能补造对象。摘要只提供待选线索。话题活动复验使用消息编号、版本及结构引用，不把未读正文交给判断回调。

### 参与与取消

`core.social_participation.Participation` 按已读原文及仍有效的话题交给角色选择，提供兴趣、关系、氛围、精力、近期发言和回答情况。旁听、沉默、只记住、离开不生成候选；OneBot 将角色主动选择记住的来源交给独立的经历整理步骤。等待后由角色决定是否继续等待或重评。话题变化只报告 updated，未查看更新不能交付。take 临近投递时一次性消费候选，按场所记录最近参与时间，不与主用户额度共用。

### 公开群回复与回放

`core.social_delivery.SilentDelivery` 只接受已读原文和有效参与候选。未配置时仅观察，显式配置可限制为点名、延续对话或自然加入。公开视图使用姓名、公开性格、表达习惯、兴趣与立场。昵称、原文和获准称呼留在外部数据层，角色可以自然回应多人、表达异议或沉默。自由文本的语义分寸仍需盲评。

候选随来源、授权、连接或角色变化失效，官方回复另核对平台签发的期限与剩余额度。每段重新核对来源、话题、称呼与授权。原消息根只消费一次，失败或未知不补发。模拟帧仅驻留内存，角色收件库的 social_delivery 只存来源序号、候选标识、分段、状态和时间，沿用该库的备份与保留范围，随来源级联清除。正式发送经原有任务授权及账号保护，以 OneBot 回执判定确认。运行时模拟只记 simulated，不写桥，不算成功。收件库 qq_sent_ids 仅记录已确认群消息的场所、桥消息编号和时间，按收件保留期识别对角色的引用。

### QQ 出口保护

OneBot 的普通文本、图片、语音、启动通知和通用消息调用通过同一发送检查。需已核实登录账号，继续服从原有群准入、任务、目标、总闸和连接代次。文本由结构化 text 段承载，普通 @、邮箱、换行和组合表情按原文发送。显式多段按序等待各自回执，未确认即停止后续发送。按账号、目标、来源事件、消息类型和段号去重，不按内容或对方连续追问次数判断回声。忽略自身回声及桥明确标记的自动消息。不携带消息 ID 的来信无法跨次辨认。额外分钟额度见管理面「QQ · 回复范围」，默认留空。

`runtime/qq/outbound.sqlite3` 为跨角色账号运行状态，随安装数据备份。请求编号关联连接代次、账号、目标、来源、内容摘要、时间和结果，不存正文、文件或可重发草稿。流水按 24 小时滚动清理。未完成的写入超过 120 秒记结果未知，拒绝计数累积。群禁言和移出只暂停该群，对方拒收暂停该对象。账号风险需核实后解除。格式或未分类拒绝只记录该次失败。平台限流按返回范围与等待时间执行，无恢复时间时显示待核实。人工暂停与平台等待各自保留，平台等待不可手工提前解除。恢复保留额度，不重放旧请求。原 QQ 空间服务独立。

OneBot 会话的发送方式由管理员逐项设置。官方点名使用隔离模拟元数据 `OfficialReply`，按来源、群、平台、应用、连接代次、最新期限及次数复查，最多模拟一条。未提供官方真实出口，OneBot 回复任务不能作为官方授权。

### 人物印象、方向性关系及来源纠错

`core.social_relations.Relations` 只读取当前角色在当前场所已展开且仍允许读取和保留的原文。`Participation.remember_impression` 消费一次记忆意向，异步提取后再验身份和版本。印象、对方看法推测、旁人关系分开，转述、玩笑、推测不改关系值。好感和信任等十个维度从合格证据重建，人工边界优先。已授权的本场合印象与关系变化供角色阅读和参与选择，不授予工具权限。收件库的 social_observations 和 social_forgotten 随证据级联清除，沿用原库备份。更正清空旧判断，遗忘后不重新提取。

### 群友私聊、临时来信和跨渠道拒绝联系

`core.social_guests.Guests` 在 OneBot 正式订阅中仅接管指定的确认好友，其他类型保留隔离回放。主用户由服务端账号与发件人匹配继续原流程。其他来信需依次通过 allow_other_users、私聊订阅和独立的逐来源授权。临时来源按群隔离，只有确认身份可沿用向该私聊明确放行的称呼及短背景。只读、延后、拒绝、屏蔽与单次模拟回复分开。social_letters 随收件级联删除，social_refusals 按角色保留拒绝记录并纳入原库备份，阻止已确认关联身份再次投递。不会自动添加好友。主动私聊需额外授权。

### 群体文化、约定与共同经历

`core.social_history.History` 根据已读的当前话题建立限期事件，区分用途、氛围、常见话题、明确约定、称呼和公开范围。只接受受信选择，不导入旧昵称历史和手动摘要。经角色明确同意且有确认回执的后续事件才能表示接受。发送前再次复核称呼、成员版本和个人边界。收件库 social_scenes 与 social_scene_sources 记录受众、关联事件和来源。自然到期只允许独立审核的短摘要留在本地，不能对外引用，期限由调用方指定。撤回、删群、重新授权和遗忘清除关联记录，随收件库备份。

### 个人经历、日记候选与翻群兴趣

`core.social_life.Life` 按实际阅读与已确认参与状态记录当时的心情和兴趣。只看摘要不取正文，未读不生成经历。兴趣仅打破相同优先级的排序平局，不唤醒私聊。主用户回忆和日记候选只返回再次核准的专用短文，不返回原文、人物标签或内在状态。social_experiences 随收件级联删除和备份，只存版本、状态与授权文本摘要值。读时重验授权、身份、源事件、更正及有效期，不投递到正式日记、用户画像、全文索引和消息通道。

### 角色 Gmail 收件、阅读及限范围通信记忆

`core.mail.social_mailbox.Mailbox` 由服务按角色注册，沿用 Gmail OAuth、轮询和私有 pending_ledger。不新增轮询或修改云端标签。待办、已读、已回复分别记录。换绑、关同步、待办变更时复核。菜单不带正文，角色可选信封、新内容、原文、授权摘要、稍后、清未读、办结或重新打开。笔友记忆只存已见片段的位置和校验值，回看同线程前重新取信校验，排除引用与附件。原文不进入主聊天或群提示。

### 原线程邮件回复与自动往复保护

`core.mail.social_replies.Replies` 按授权准备本地草稿，通过原 Gmail 发送接口回复或留待再决定。草稿只存在当前邮箱会话，换绑、重配该渠道或重启后失效。确认直接来信须匹配管理员核实的人工地址和 Gmail 发件域认证结果。域验证本身不能证明人工发信。自动信、列表、退信、转发、抄送和不一致的回复目标不自动回信。发送前校验最新线程、原信头、收件人、拒联及授权，写入 Auto-Submitted。按来源、同一笔友同一线程重复内容及投递账本防环路，取消固定往返次数。只有确认成功才办结，未知结果不补发。SMTP、周信、明信片及手动发信独立。模拟回调只在测试环境使用。

### 其他正式渠道与跨场合身份

空间扫描可交由选择性阅读器，先只提供菜单，阅读成功后按动态所在空间保留获准的经历。点赞和评论各自校验互动授权、登录账号和来源，撤回按动态索引清除。Telegram 通过 Bot API 长轮询接入群文本，原话题、原消息及平台回执逐项核对。三个渠道由进程服务按角色装配，在自主调度时独立决策。管理面可把新身份加入已确认的人物、拆分、拒绝或恢复联系。身份关联不开放其他受众的记录。详见 [渠道设置](../autonomy/feature-control-state-and-media.md#telegram-文本群)。

### OneBot 角色经历和私聊连续性

当前角色登录同一个桥账号时，以可靠的发言人账号辨认群和已确认好友。昵称只作为有时间顺序的称呼记录。人工关联可拆分，禁止从同名推断同一人。群内可访问本群已读印象与纠错称呼。好友私聊按本人读取已展开的原文与服务确认的回复，回群不带私聊、私信存在标记或私聊心情。只有群授权了延续、角色标明可共享、发言者有直接证据且身份已确认的公开话题才在与本人私聊时取用。发言前复验同一范围，拒绝联系按已确认身份生效。

角色可在阅读决策中选择记住，按当前来源单独整理。摘要来源仅提供已呈现的要点，不展开原文，不作为双方往来。清除未读不建记忆。社交库 social_responses 随私聊原文清理，social_retention 保存会话偏好，social_moments 保存概述、来源方式、心情、兴趣、关系变化和使用标记，moment_sources、moment_actors 关联来源与主体。按场合动态提取，不另建全文索引。长期概述与原文缓存分开，撤回、纠错、按人遗忘和清空会话会删除关联经历。角色日记候选留在该会话，只供本地受众核查，不自动写入主用户日记。以上表随角色收件库一同备份。
