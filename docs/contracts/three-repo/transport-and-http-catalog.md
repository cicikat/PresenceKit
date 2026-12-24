<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 571–675 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：现行契约（三仓契约区） -->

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
| 结构化错误契约（EIR-1.0） | 三端统一按 [error-contract.md](error-contract.md) 解析新 envelope 与旧 `detail` 两种形状；429 按稳定 code 区分，`Retry-After` 头为等待时间权威来源 | 同左 | 新接口优先发新 envelope；旧 `detail` 在迁移期继续受支持 |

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

下面是按调用边界整理的路由族。精确操作、字段和 scope 以 `/openapi.json`、`docs/contracts/api-reference.md`
和 `admin/routers/*.py` 为准。

### 3.1 三端运行时接口

| 路由族 | 主要操作 | 调用方 | 状态/备注 |
|---|---|---|---|
| `/desktop/chat`、`/desktop/activate`、`/desktop/wake` | POST | 桌面 | `current`；桌面 Reality 对话的正式 HTTP 入口 |
| `/capabilities/mcp`、`/spaces`、`/studio/library`、`/studio/self-item`、`/moments/today` | GET/POST/PATCH/DELETE | 桌面 | `current`；桌面 v5 的 MCP 状态投影、Muse 创作空间、作品库与今日动向，契约见 [desktop-v5-studio-and-capabilities.md](desktop-v5-studio-and-capabilities.md) |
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
| `/dream/world-casts` | GET / POST | 桌面世界选角，activity | [只提交审阅后的纯文本](world-casting.md) |
| `/dream/recall-access` | GET / POST | 桌面单人回放，activity | 详见 [单场回忆权限](dream-recall-access.md)，手机端原只读回放不变 |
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
| 键鼠在场采集缺口 | 桌面/手机 → 后端 | 桌面 Rust sensor | `open`：(1) 桌面与手机共写同一内存字典、无设备维度；(2) Windows `idle_seconds` 为进程内计时而非系统级；(3) macOS/Linux 未采集；(4) 桌面不发 `edit_hint`/退格数。后端已按无数据 fail-closed 处理，见 `docs/archive/system/known-issues.md` |
| `GET /sensor/behavior/status` | 后端 → 客户端 | 手机能力检查、管理面 | `current`；只读最近行为裁决 |
| `/watch/event`、`/watch/status` | POST/GET | Watch/管理面 | `current`；外部事件进入后端状态/观测链 |
| `/perception/visual`、`/perception/visual/config`、`/perception/visual-trace` | — | — | 2026-12-10 工单 C 删除：周期视觉观察影子模式与 visual-trace 观测页一并退役 |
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
| `/settings/model-routing`、`/model-presets/*`、`/llm-params`、`/vision-params` | 模型连接和路由 | 密钥留在后端管理面；桌面和手机只切已有 profile |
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

