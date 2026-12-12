<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 446–570 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：现行契约（三仓契约区） -->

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
  落盘、配置或观测接口。桌面已移除打开管理面板的入口和本地 `open_admin_panel` 桥接；手机设置、relay 和后端管理服务契约不变。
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
  45 秒有效。桌面在摄像头开启时可发布尔字段 `video_call_camera_context=true`，此时忽略单次 ID，只读取同 owner、角色、token 标签及会话授权下不足 45 秒的最新周期观察，没有合格快照就跳过。该提示不触发新拍摄，省略或 false 保留原行为。`GET /observability/video-call`（state.read）只读计数和状态。
- `current`（DIST-03/04）：桌面及手机使用既有 `/tts/synthesize` 和 `/transcribe` 请求主后端。私网 GPT-SoVITS 资源映射、命名 STT 的直连和备用策略归后端管理员配置，两端继续消费 WAV/语音凭据。实际异机摄像头、合成及转写仍为 `observe`，见 [验证矩阵](distributed-inference.md#实际-http-验证)。
- `current`（DIST-08）：GPU 并发组由主后端管理，客户端沿用现有 `busy` 和语音降级合同。隔离 VPS/Windows 的语音推理与同卡限额已实测，真实桌面摄像头到角色回复及生产语音切换为 `observe`。见 [设备验证](distributed-inference.md#两台设备验证)。
- `current`（工单 265）：桌面视频电话开着摄像头时，周期观察按 60 秒节流进入既有 autonomy signal；静止画面也可产生候选，候选保留 10 分钟；最近 120 秒无用户发言的通话可进入主动评估，Dream/DND/预算与发言门控仍有效。`POST /video-call/camera/poll` 领取角色按需查看摄像头的新帧请求，`POST /video-call/camera/result` 回传新 JPEG；请求 10 秒过期、只领一次并绑定现有 chat 身份。`POST /video-call/close` 撤销会话和未消费观察。按需工具 `observe_video_call_camera` 使用独立的 `image_presets.routes.video_call_tool`（未配置时沿用 `video_call`），且已与视频通话解耦（工单 A，2026-12-10）；`observe_user_screen` 保留原独立屏幕识别链。实验性 `/perception/visual` 影子上传已于 2026-12-10 工单 C 删除。用户已确认真实 Windows 摄像头与本地视觉模型通过；静默主动通知仍为 `observe`。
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
    backend["PresenceKit\nFastAPI + pipeline + data truth"]
    admin["Backend admin panel\nsettings / observability"]
    desktopWeb["PresenceKit-desktop WebView\nReact / TypeScript"]
    desktopRust["PresenceKit-desktop Tauri Rust\nHTTP + native WS bridge"]
    mobileFlutter["PresenceKit-mobile Flutter\nBackendClient + controllers"]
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
| 后端 REST | `PresenceKit/admin/admin_server.py`、`admin/routers/*.py`、`/openapi.json` | 路由、鉴权依赖、请求/响应 schema 和业务真值 |
| 后端通道 | `channels/desktop_ws.py`、`channels/mobile.py`、`channels/relay_publisher.py` | WS 帧、mobile durable queue、relay signal-only |
| 桌面 HTTP/WS 桥 | `PresenceKit-desktop/src-tauri/src/lib.rs`、`src-tauri/src/ws_bridge.rs` | WebView 不直接持有 token，不直接 fetch 后端 |
| 桌面消息协议 | `PresenceKit-desktop/docs/protocol-v0.md` | v0.1 当前正式协议；v1 envelope/输入 WS 仍是 roadmap |
| 手机 HTTP | `PresenceKit-mobile/lib/services/backend_client.dart` | 手机端所有后端请求集中在 `BackendClient` |
| 手机原生桥 | `PresenceKit-mobile/lib/services/app_settings_store.dart`、`android/app/src/main/.../MainActivity.kt` | 稳定 channel 名为 `presence_mobile/settings` |
| 中继 | `PresenceKit-mobile/docs/protocols/relay-publish-contract.md` | 中继只唤醒，正文必须回源 `/mobile/poll` |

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

