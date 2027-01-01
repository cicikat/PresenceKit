<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 737–843 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：现行契约（三仓契约区） -->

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

桌面玩耍模式已废弃：`toy_invite` 仅作为 legacy 已知动作返回成功 ack，不再开窗、
发布玩耍事件或访问硬件；保留此兼容确认以免旧服务端反复重投。桌面 Toy 组件、本地
`playMode.enabled` 读取、专用硬件 IPC 已移除。`dream_invite` 等相邻动作、手机与 relay
契约不变；后端 `/hardware/*` 管理面和受控工具仍按原权限工作。

以下目标仍未实现，属于 `roadmap`：`assistant_message`、`state_update`、`user_message`、
`client_event`、统一 `v/ts/payload` envelope 和 capabilities 协商。当前不能让任一端单边
发送这些类型。

### 5.2 Tauri IPC（WebView ↔ Rust）

| IPC 族 | 代表 command | 后端接口/边界 |
|---|---|---|
| 聊天原图（observe） | `preview_chat_media` 按当前会话读取历史 `media_refs` 中的可用图片，核对 SHA-256；无附言也保留图片气泡 | `GET /chat/media/{sha256}` 需要 chat 权限与对应角色会话。原件回传原始媒体类型，与识图模型使用的副本分开。原生双端联调待验收。 |
| 对话/历史 | `send_chat`、`desktop_wake`、`load_history`、`load_chat_log_dates`、`load_chat_log_day` | `/desktop/chat`、`/desktop/wake`、`/memory/*`、`/chat-log/*` |
| 状态/内容 | `load_garden_state`、`load_diary_list`、`load_diary_entry`、`load_mood_state`、`load_activity_state`、`load_sensor_realtime` | `/garden/*`、`/diary/*`、`/mood/*`、`/activity/current`、`/sensor/realtime` |
| 原生 WS | `native_ws_connect`、`native_ws_send`、`native_ws_disconnect` | `/ws/desktop`；Rust 通过 `client-ws-message` / `client-ws-close` 事件转给 WebView |
| Dream/群梦 | `dream_*`、`dream_group_*`、`get_prompt_assets`、`patch_prompt_assets` | `/dream/*`、`/group/{id}/dream/*`、`/settings/prompt-assets` |
| 活动/群聊 | `activity_*`、`group_*` | `/activity/*`、`/group/*` |
| 运行设置 | `get/set_chat_*`、`get/set_model_routing`、`get/set_desktop_tts`、`get/set_tool_loop_settings`、`get/set_thinking_settings`、`get/set_output_segment_enforce_settings` | `/chat-*`、`/settings/model-routing`、`/settings/tts-*`、`/settings/tool-loop`、`/settings/thinking`、`/output-segment-enforce` |
| 资产/本地资源 | `save_avatar`、`load_avatar`、`list_themes`、`read_theme_css`、`list_layouts`、`list_live2d_models` | 本地 app data / 打包资源；不属于后端 REST |
| 本地配置/同步 | `load_public_client_config`、`get_token_status`、`test_backend_auth`、`save_client_config` | 本地 `config/client.local.json` 与 `/auth/whoami` |

WebView 只能通过 Tauri command 触发后端请求；token 不进入 React state、URL、WS query 或
前端日志。任何新增 command 必须同时更新桌面 `docs/contracts/backend-integration.md` 和本总账。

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

手机专用 GET /mobile/relay/config 见[通知中继引导合同](mobile-relay-bootstrap.md)。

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


### 5.3 对话顺序层字段（2026-12-03 工单 Phase A/B，向后兼容新增）

- `conversation_changed` 的 `history_revision` 在查询原文落盘 `turn_pending`、轮次提交完成 `completed`、停止落盘 `stopped`、`turn_deleted`、`turn_restored` 时递增。`queued` / `running` / `committing` 等纯状态流转只递增 `revision`。`GET /conversation/state` 与 `GET /conversation/mutations` 同步返回 `history_revision`，`mutations` 每条含布尔字段 `history`。
- 当前会话的 `executions[].background=true` 表示用户输入已保存，允许后续消息独立发送。查询轮次使用 `query_` 前缀的稳定 `turn_id`，按 `user_ts` 排原问题，按 `ts` 排最终回复。暂停保留原文，模型不读取暂停的助手残片。删除隐藏整轮。
- 可选 `recent_results` 提供最近 128 条完成或失败的执行摘要，按 `request_id` 核对并补读，缺失时沿用历史版本与原有回执。它不含正文，不替代送达确认。`recent_terminal` 保持停止和中断语义，客户端不能据超时重放工具。
- `channel_message` 与 `message_segments` 新增可选字段 `turn_id`（落盘后由后端显式透传，包括主动消息与 wake 回复）；老客户端可忽略。客户端应在 WS 到达当下建立 `msg_id ↔ turn_id` 绑定，不要等 HTTP 回包补写。
- `message_stream_start` 仍携带 `request_id` 顺序槽位；后端改为在首段可见文本到达时才发出该帧（工具活动先行时不再抢占工具卡片上方的位置），`message_stream_end` 仍无条件成对发出。


### 单人梦境会话

新局开场由服务端发起。`opening_status` 为 pending 时可继续输入，retry 时可用同一 dream_id 和 retry_opening=true 重试进入。开场消息不计玩家回合。状态里的 suggestion 仅供编辑，按角色、场次和场景更新。桌面双回车、手机点按采纳后均走原发送入口。

单人聊天可用 msg_id 对齐 WS 增量与 HTTP 终稿。expected_revision 只允许跨过同一场次刚提交的开场，其他过期版本需刷新。长期偏好写入携带 char_id，缺目标返回 428，旧版本返回 412，显式空预设列表保持为空。

POST /dream/enter 接收 session_choices。preview=true 仅解析新局，不建档、不结算家园、不消费梦境种子。成功返回 session_spec，GET /dream/state 返回同一结构及 session_fields。字段的 modes 指示玩法，live 表示本场可调。PATCH /dream/session 使用 dream_id、revision、changes，持有会话锁更新本场，下一轮生效。冲突重新读取本场。PATCH /dream/settings 修改角色长期偏好，下次开局使用。桌面和手机不自行合并角色预设。
