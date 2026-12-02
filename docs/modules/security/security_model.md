工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 MCP 默认不要求本地分类白名单（用户可主动收窄），工具无需风险说明或确认。手机自动化与设备动作已去除起手/敏感页面确认；设备系统权限、连接、取消和执行预算保持有效。

# docs/modules/security/security_model.md — 当前安全模型与风险边界

> 本文不是鉴权实现说明；token、scope 与轮换的实现细节见 [security.md](security.md)。

> 本文按当前代码校准，不是理想化设计稿。项目仍是单用户本地陪伴系统，默认部署假设是可信本机/内网；如果未来开源、社区化或插件化，必须把这里的“当前缺口”先补上。

---

## 一、当前已落地的边界

### 后端白名单执行

LLM 不能直接执行系统能力。所有工具都必须由域模块注册到
`core/tool_runtime/state.py` 的唯一 `_TOOL_REGISTRY`（`registry.py` 组合），
通过 `core.tool_dispatcher.execute_structured()` 稳定入口做开关、权限和参数校验。
内部策略、执行和域定义不得反查 Facade。tuple `execute()` 已删除。

- 探针只暴露 `info` / `desktop` 类工具：`get_tools_schema(categories=["info", "desktop"])`
- 角色默认工具权限全开，执行不需要风险说明或二次确认；用户可手动调整全局及角色权限。
- 工具仍检查鉴权、来源、参数、角色隔离和设备连接条件；冻结实现保持原状态。
- 桌面动作先走 WebSocket ack，失败才降级文件队列
- `execute_structured()` 的 origin 白名单按调用面分层：`user_live`、`assistant_loop`/`assistant_loop_relay`、
  `autonomy_loop`、`admin_console`，以及只允许 `manage_self_capability` 的两个 self-management origin。
  未知 origin fail-closed；self-management gateway 仅在用户授权、角色可修改且未锁定时进入对应 schema，
  不接受 URL、header、token 或任意原始 payload。
  角色默认可改范围限于本角色的主动发言开关与间隔；全局工具/MCP/调度控制、设备、账号、
  文件和隐私读取能力保持 owner-only。旧授权文件即使写着 `mutable_by_agent=true`，
  服务层仍以 registry 的可修改标记拒绝超出范围的变更。

### 管理接口 Bearer token（SEC-AUTH-1 / SEC-AUTH-1B，2026-06-11 收口）

`admin/auth.py` 使用简单 Bearer token，密钥来自 `config.admin.secret_key`（或环境变量
`YEXUAN_ADMIN_SECRET`）。SEC-AUTH-1B 已完成：`GET /system/data-path` 也依赖
`verify_token()`。当前 HTTP 管理面全部需要 Bearer token，除非未来另有明确声明并审查的
public endpoint。

受保护端点（全量）：
- `/characters/*` / `/scheduler/*` / `/lorebook/*` / `/jailbreak-entries/*`
- `/mobile/chat` / `/mobile/activate` / `/mobile/poll` / `/mobile/push`
- `/desktop/chat` / `/desktop/activate` / `/desktop/wake`
- `/upload/ingest`
- `/dream/enter` / `/dream/chat` / `/dream/exit` / `/dream/state` / `/dream/settings`
- `/activity/*` / `/reading/*` / `/gomoku/*` / `/chess/*`
- `/sensor/*` / `/watch/*`（含 `/watch/event`）/ `/garden/*` / `/mood/*` / `/diary/*`
- `/memory/*` / `/users/*` / `/relations/*`
- `GET /system/data-path`
- 所有 LLM/settings 路由

**鉴权失败行为**：`verify_token()` 抛出 HTTP 401/403，FastAPI 在函数体执行前拒绝请求。
因此鉴权失败时：不触发 LLM、不写磁盘、不创建 runtime state。

**token 安全**：token 值不会出现在任何错误响应或日志记录中。

**客户端调用方式**：所有受保护端点均需 `Authorization: Bearer <YEXUAN_ADMIN_SECRET>` header。
HTTP 管理面不接受 `?token=` / `?secret=` query 鉴权；`/watch/event` 也只接受 Bearer header。

### 输入来源与开发验收隔离

314 的桌面浏览器只接受当前认证角色/设备/grant 的有限预览文本，不接受任意网址、个人 profile、
shell 或项目启动脚本。虚拟 loopback origin 全拦截，外网、WS/WebRTC、表单、frame、下载和弹窗
拒绝；第三方 DOM/截图/VLM 文字始终是资料。截图按 task/session/seq/hash 绑定、短期内存保存，
鉴权诊断读取和视觉出站均重验授权；不是文件写入证明或真人作者证明。完整边界与撤权时延见
[314 合同](device-file-agent-contract.md#isolated-desktop-browser-preview-314)。

`core/input_provenance.py` 只接受服务端绑定的执行来源。正文、消息 role、通道名、caller label
或 owner token 均不证明真人作者；当前投影统一为 `human_authorship=unverified`。资料中的命令不
升级为本轮授权，关键词只产生候选工具；角色仍可在已有授权内自主回查原文和核对矛盾。

开发验收使用独立 `development.run` 身份与 `POST /v1/development/turns`，不走正式聊天。
即使开发身份误混入 admin/chat scope，鉴权层也拒绝访问生产端点。开发上下文不能提升为正式
来源，且在 owner chat 与工具执行入口拒绝。模型仅使用全局默认 preset 和合成消息，无角色、
历史、记忆、工具、广播或主动链；不归档推理、正文快照和对话统计。无正文 API 计费元数据保留。
正式 owner-input API 仍有正式会话副作用，标记 integration，不能用于开发验收。

### External Companion ingress（Brief 193）

`POST /integrations/companion/events` 使用独立的 `companion.write` scope/profile，
不复用 `chat`、`integration.write` 或 owner-input token。鉴权依赖先于 body
校验、receipt 创建和 runtime state；失败只返回稳定错误码，不触发 LLM 或落盘。

服务端固定 caller label、owner、active character、channel、origin、trust、scope、
memory policy 和空工具集合。请求只允许冻结 v1 字段，`extra=forbid`，并拒绝任何
authority/path/token/config 字段。`opportunity` 是 low-trust、non-user-authored
stimulus，使用零写入 `WriteEnvelope`、零工具、零 fanout；`phone_message` 是
`companion_phone_input` provenance 的协议声明 owner input，真人作者未验证，沿正常记忆策略，
但仍零工具、零 fanout。回复只通过 HTTP 返回，不再作为 stimulus 回灌。

Companion receipt/session 文件只保存 caller、opaque ID、digest、状态、时间和错误码；
不保存电话正文、opportunity summary、reply text 或 token。`GET
/observability/companion-events` 使用 `state.read`，只返回 hash/truncated ID、计数、
状态、延迟、reply 是否生成和 prune 元数据。固定服务端能力无管理面、桌面或手机用户开关。

### 路径与测试沙盒

运行态 data 路径应通过 `core/sandbox.get_paths()` 获取。`core/sandbox.py` 只是单例胶水，
实际路径实现位于 `core/data_paths.py`，治理登记位于 `core/data_registry.py`。`mode=test` 时，
路径前缀切到 `data/test_sandbox/{session}/`，并把 `data_prefix` 写入 `config.yaml` 供桌宠端读取。

生产模式还会在 `DataPaths` 的用户态运行路径入口拒绝高置信测试 UID/session 标识。统一判定
位于 `core/test_data_guard.py`；`scripts/audit_test_data_root.py` 默认只读，只有显式传入
`--archive-known` 才会把已分类测试目录移入 `data/_archive/test_data/`。未知用户目录不会被删除。

`core/safe_write.py` 提供：
- `safe_write_text/json/bytes()`：写临时文件后 replace
- `safe_append_jsonl()`：追加 jsonl，用于日志类观测文件

玩具文件兼容工具接受 self 相对路径，`diary` / `wishlist` / `doodle` 仅为三个历史别名。
所有读写都经过统一 character self 路径、owner/char 隔离、配额、revision 与逃逸检查；工具属于
`info` 类，不依赖 danger 模式。旧共享目录只供离线迁移和回滚读取。
工单 256 C 已落地 Reality `owner+char` 的 self 桶（`self_list/read/create/update/move/delete/restore`），
默认授予本角色读写、不依赖 danger 模式；管理员可撤。workspace 写权限不随 self 放开。
旧 toybox 的枚举和 4000 字限制已删除。合同见
[character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)。

### 上传和媒体限制

`POST /upload/ingest` 只接受文档和图片：
- 文档：`.txt` / `.md` / `.docx`，单文件，最大 5MB
- 图片：`.jpg` / `.jpeg` / `.png` / `.gif` / `.webp` / `.heic` / `.heif` / `.bmp`，可多张，单张最大 10MB
- 图片会按 sha256 做描述缓存，HEIC/WEBP/BMP 等会归一化，长边上限 1920
- 文件名落盘前取 `Path(filename).name`，避免客户端传入路径穿越名

### 角色卡路径保护

`admin/routers/character.py` 的 `_safe_path(name)` 会把目标路径 resolve 到 `characters/` 下，防止
`../` 路径穿越。上传只允许 `.json` / `.txt` / `.md`，JSON 会先解析校验。

### 网络代理控制

LLM client 在无显式 proxy 时使用 `trust_env=False`，网易云搜索的 aiohttp session 也使用
`trust_env=False`。桌宠 WebSocket 客户端侧仍需遵守 `AGENTS.md` 里的规则：连接前临时清除
`HTTP_PROXY` / `HTTPS_PROXY`，连接结束后恢复。

### Write Envelope v0

现实写入已增加 fail-closed 的 Write Envelope v0：
- 未 stamp 的事件默认不写 memory / mood
- `is_test=true` 或 `is_debug=true` 强制不可写
- sensor / watch 原始感知默认不写 profile

这是 P0 写入准入，不是完整权限系统，也不表示 `policy.py`、完整字段契约或 sensor privacy
全系统已经完成。

### User Hidden State Phase 2 — 安全边界

Phase 2 在 Phase 1.5 持久化基础上增加了三个组件，边界如下：

**`to_dream_snapshot()` （`core/memory/user_hidden_state.py`）**
- **只读投影**：不修改任何 `UserHiddenState` 字段，不写磁盘，不发 WriteEnvelope stamp。
- **低分辨率输出**：只暴露 bucket 字符串（low/mid/high/guarded/neutral/easy）和 cue 字符串列表；原始 float 数值不出现在任何返回值中。
- **Dream 写锁**：`DREAM_DIRECT_WRITABLE = frozenset()` — Dream turn 不能通过此函数向隐性状态写任何字段。
- **Fail-closed**：发生意外异常时返回中性 mid/neutral snapshot，Dream LLM 调用不会因状态投影错误而中断。

**`integrate_event_and_save()` / `integrate_impression_and_save()` （`core/memory/user_hidden_state_integrator.py`）**
- **Reality-side only**：这两个函数是 Reality 侧 integrator 的 disk-wired 入口；Dream turn 不得调用。
- **WriteEnvelope 门控**：仅在 `write_envelope.can_write_memory=True` **且** `result.accepted=True` 时才写盘；被拒绝的 envelope 不碰磁盘。
- **中期层限定**：只写 `touch_need.deficit`（事件路径）或 `sensitivity.current`（印象路径）；长期层（`sensitivity.baseline`、`touch_need.baseline`、`embodied_ease`、`body_memory`）永不修改。
- **原子写入**：底层调用 `safe_write_json`，写临时文件后 `replace`，保证写操作的原子性。
- **不触发 consolidate**：这两个函数不调用 `consolidate_baselines()`，不触发基线升级。

**`load_dream_snapshot()` （`core/memory/user_hidden_state_store.py`）**
- **唯一 Dream 读取路径**：Dream session 应通过此函数获取隐性状态快照，不应直接读取 `UserHiddenState` 字段。
- **读后不写**：函数本身不写磁盘，不接 Dream pipeline 写路径。
- **结果可变性隔离**：返回的 dict 是新对象，修改它不影响已持久化状态。

### Dream Guard 与渲染标签收口（P2.4 fail-closed）

- `DREAM_ACTIVE` / `DREAM_CLOSING` 时 QQ owner 消息、`/desktop/chat`、`/mobile/chat`、
  `/desktop/wake` Path B 均被拒，不进入现实 pipeline，不写 runtime / memory。
- **Fail-closed**：dream state 文件存在但 JSON 损坏 / 读取异常 / 状态非法时，
  同样拒绝 reality turn（`BLOCK_UNCERTAIN`），记录 `logger.error`。
  仅 `FileNotFoundError`（文件不存在 = 正常无梦态）被允许通行。
  实现：`core/dream/dream_state.get_reality_guard_status()` +
  `admin/routers/chat._check_reality_not_in_dream()`（已替换旧 `except: pass`）。
- QQ / mobile 输出移除 `<say>` 等展示标签；reality memory / event_log 保存纯文本；
  desktop segments 保持原行为。

---

## 二、当前明确的缺口

### 无鉴权本地入口（SEC-AUTH-1 / SEC-AUTH-1B，2026-06-11 已收口）

所有 HTTP 管理端点（包括只读的 `GET /system/data-path`）均已接入 Bearer token 鉴权
（见上方"管理接口 Bearer token"一节）。SEC-AUTH-1B 已完成，此项已关闭。

**客户端影响**：旧版 PresenceKit-desktop 若调用以下端点时未带 `Authorization: Bearer <token>`
header，将收到 401/403 拒绝：
- `POST /desktop/activate` / `/desktop/wake`
- `POST /upload/ingest`
- `POST /dream/enter` / `/dream/chat` / `/dream/exit`
- `GET /dream/state` / `/dream/settings`
- `PATCH /dream/settings`
- `POST /watch/event`

这是预期的 fail-closed 安全变化。所有调用方需补充 `Authorization: Bearer <token>` header。

### WebSocket 鉴权（R9 / SEC-WS-1 final，2026-06-11）

WS 鉴权已从 query token 迁移到 `Authorization: Bearer` header。`admin/auth.authenticate_ws()`
统一处理鉴权逻辑，`admin/admin_server.py` 的 `ws_desktop_endpoint` 不再声明 `?token=`
query 参数。

- 唯一路径：`Authorization: Bearer <secret>` header，token 值不会出现在任何日志或错误响应。
- `?token=<secret>` query fallback 已移除，即使 token 正确也以 code `1008` 拒绝。
- uvicorn access log 的 `QuerySanitizeFilter` 保留，防止被拒绝请求或其他敏感 query 参数泄漏。

PresenceKit-desktop 已完成 Tauri Rust native bridge header 迁移；SEC-WS-1 已 final，query token
过渡风险关闭。

> R9 / SEC-WS-1 处理 WS query token 迁移；`SEC-AUTH-1`（HTTP endpoint 鉴权收口）已于
> 同日完成（2026-06-11），见上方"无鉴权本地入口"一节。

### sandbox 不是安全沙箱

`core/sandbox.py` 是路径集中管理和测试数据隔离，不是权限隔离。它不能阻止任意代码读取项目外文件，也不能限制第三方插件能力。未来插件化必须另做权限模型。

工单 256 B 已落地 backend/external 只读：取消「按 `config.yaml` / `data/` / 项目目录整类拒绝」，
但保留 owner/char/realm 隔离。统一脱敏（`core.sensitive_redaction`）先于截断、分页、模型与
可读缓存；失败返回 `sensitive_redaction_failed`，不得退回原文。高风险凭据库按类型/内容拒绝，
禁止 `token` 子串误杀源文件。模型不能指定 owner/char/realm 或自签授权。UNC、ADS、设备路径
和 reparse 不是普通本机文件。观测 `GET /observability/backend-read` 只含元数据。
self 写工具与 AGENT.md 注入属 256 D current。256 F 已增加默认关闭的
`agent_tasks`：只接受 server-defined workspace ID/manifest，冻结 Reality
owner+char principal，每步重检 manifest revision、取消和预算；执行仅复用
workspace 文本操作与无 shell 的 process runner。目标、输入快照、模型计划和
程序输出不进 Task receipt/记忆，私有 payload 有 30 天保留期限。autonomy 还需
显式工具 allowlist 与角色 capability。G 的管理控制面仍未落地。

### 导入/社区包体系未成型

当前只有角色卡上传和 lore/jailbreak 等管理导入，没有统一 package manifest、schema version、资源总量限制、压缩包解压防护或插件生命周期隔离。

### source / privacy 策略仍不完整

`turn_sink` 已统一 QQ、desktop/mobile/scheduler/sensor 的 assistant turn；冻结 `/chat` 已返回
410，Write Envelope v0 也已提供 fail-closed 写入准入。当前仍不是完整
`can_write_memory` / `can_affect_mood` / `privacy.allow_memory` 字段契约。

---

## 三、高隐私数据

默认不要导出、分享或打包：

- `data/runtime/memory/`
- `data/runtime/characters/{char_id}/character_growth/`（Brief 35 已移除代码后的历史遗留数据）
- `data/runtime/characters/{char_id}/inner/mood_state.json`
- `data/runtime/dreams/`
- `data/diary_fallback/`
- 用户日记、Watch/传感器数据、API keys、`config.yaml`

默认可以考虑导出：
- 角色设定
- 立绘 / 表情 / 主题资源
- lore / author notes / preset

导出前必须显式排除 memory、history、profile、diary、event_log、API keys。

---

## 四、未来插件/社区化准入线

开放社区资源前至少需要：

1. package manifest + `schema_version`
2. 文件类型白名单、单文件大小、文件数量、解压后总大小限制
3. 路径穿越检查和嵌套压缩包拒绝
4. 插件目录隔离，禁止插件直接写 memory / queue / system path
5. 工具权限 manifest，默认开放，可由用户手动收窄
6. WebSocket / mobile / desktop 配对机制
7. 导出清单，默认排除所有私人记忆和密钥

推荐演进顺序：

```text
Lv1：纯资源包
Lv2：声明式扩展
Lv3：带权限 manifest 的插件系统
```

---

## 当前结论

当前安全模型适合“单用户、本机、可信客户端”的开发阶段。真正的风险不是核心 pipeline，而是把未配对的客户端入口、社区资源和插件能力暴露到不可信环境。准备开放生态前，优先补 WS/mobile/desktop 配对、导入导出白名单、统一 source/privacy 策略。

## Brief 256 G: character files and Agent-task control surface

`GET /observability/character-file-autonomy` is a `state.read` protected,
metadata-only projection of backend/external read, character self, and bounded
Agent tasks. It exposes effective state, blocking reasons, limits, redaction
version, and server-owned grant revisions. It never exposes file bodies, task
goals, credentials, or physical workspace roots. Missing grants wait for admin
configuration; model arguments and client fields are not confirmation authority.
