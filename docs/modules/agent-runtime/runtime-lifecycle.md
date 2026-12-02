# Runtime 生命周期

第一轮 R3：slow_queue 仍由原启动入口注册 handler/start_worker，shutdown drain/cancel。
worker 启动时恢复 memory-task outbox 的未完成幂等任务；跨重启最多三次尝试，不创建额外 worker。
capture 的恢复只补记忆投影，不重新执行工具或发送消息。详见 memory.md 与 round1-delivery。

282：Windows Proactor 的 AcceptEx 遇到 WinError64（接入连接断开）时，支持环境 Python3.12 会将错误传至 serving loop 并关闭监听 socket。admin server 在 serve 生命周期安装 `core/windows_accept_recovery.py` 的局部 accept 适配，失败连接关闭后以0.1至1秒退避重试，保留 listener；取消、listener 已关闭及其他错误继续传播。结束 serve 时撤销适配。保留 Proactor 子进程能力，不改系统 Python或跨端协议。首次失败及每60秒重复失败进入已有运行告警，成功接入记录恢复；无新持久状态或配置。

依据：[CPython issue 93821 的修复讨论](https://github.com/python/cpython/pull/124779)。该适配依赖 Windows IOCP 私有 API，升级 Python时必须运行 Windows accept 回归；真实 TCP 故障注入覆盖 listener 保留与下一连接恢复，不代替手机实际收发验收。

> PresenceKit 的 runtime 启动顺序和长期组件 ownership。
>
> 本文描述当前 runtime topology，不是未来 architecture proposal。

---

## 1. 进程入口

QQ 热更新：startup 始终安装 `core/qq_service.py` supervisor、注册 QQ 通道及工具发送回调。
`qq.enabled` / host / port 保存后立即 apply；手改配置至多下一秒协调。standalone 阻止连接。
关闭与连接变更撤销 generation、cancel/await 连接任务、关闭 socket 并结束待响应请求；
排队输入及已开始回合的外发通过同一代校验，已开始回合的本地处理不取消。
进程退出 cancel/await supervisor，不在 router 单独创建服务。运行状态复用
`/settings/clients` 与 `/settings/feature-flags`（admin），无新增持久 trace。

工单 274：`main._main_with_services` 安装 MinecraftService 并持有 supervisor task，
关闭时 cancel/await；router 不创建服务。默认关闭仍安装 supervisor，以支持热启停。
它管理角色共玩会话、租约与模型任务，Docker/Compose 独立管理 Node 身体进程。
配置变化、角色切换、Reality guard 拒绝或 Activity TTL 过期撤销绑定；15 秒无心跳
由身体自行停止断开。后端重启不恢复旧连接或旧动作。

工单 268：`main._main_with_services` 创建并注册 `WechatService` 与 `WeChatChannel`，
supervisor 即使默认关闭也由 startup 持有，以支持管理面热启停。配置变更停止旧 receiver、
关闭旧 transport，并拒绝旧 generation 的排队输入/发送；worker 不被配置变更中途取消，
已开始的 turn 仍按原顺序落盘，停用后的外发拒绝。进程关闭取消 supervisor 并 await receiver、
worker 与 transport.close；管理 router 不单独创建运行时服务。服务队列和去重为瞬态内存，
无关闭后补发或自动重放。

Backend entry point：

```text
python main.py
```

`main.py` 负责应用启动。

除 startup path 外，任何 subsystem 都不应独立创建 global runtime instance 或 background service。

---

## 2. 后端启动顺序

当前启动顺序：

```text
main.py
|
+-- 加载配置
|
+-- 在 sandbox 路径已知后安装 WARNING+ JSONL handler
|
+-- 校验 admin authentication
|
+-- 加载 active character
|
+-- 初始化 lore engine
|
+-- 创建 Pipeline
|
+-- 注册 Pipeline
|
+-- 注册 slow handler
|
+-- 清理 pending state
|
+-- initialize_existing_ledgers：升级可重建 FTS 投影并排空 dirty queue
|
+-- event_recall.prepare_runtime：初始化语义依赖及现有索引键元数据（无模型/网络/证据正文读取）
|
+-- 恢复 Agent Runtime tasks；遗留 running task -> outcome_unknown
|
+-- 恢复 Agent Work Sessions；遗留 running session -> outcome_unknown
|
+-- 启动 background service
|
+-- 启动 HTTP/admin service
```

WARNING+ 运行日志：`core.runtime_warning_log` 在 `sandbox.init_paths()` 之后安装（生产 `main._init_modules` 在首次 `get_paths()` 后再确保一次）。只持久化 WARNING/ERROR/CRITICAL，按日 JSONL，UTC 时间戳，默认保留 14 天并有单日/总量上限。安装幂等；进程关闭时 flush/close。早于 sandbox 初始化的记录只走控制台 StreamHandler，不写入任何数据目录。写失败只记内存故障计数，不递归进同一 handler，也不阻断聊天。`error.log` traceback 仍由 `core.error_handler` 单独追加，本 handler 不清空或迁移它。管理面 `GET /logs/runtime-warnings` 只读查询当前沙箱文件，不接受路径参数。

### 日志台账：排障该查哪里（工单 E）

两条台账各管一半，**`error.log` 不是全量 ERROR 视图**：

| 台账 | 谁写 | 内容 | 怎么查 |
|---|---|---|---|
| `data/logs/error.log`（及 `error-YYYY-MM-DD.log[.gz]`） | `core.error_handler`：`log_error()` 与 `with_retry` 的每次失败（`core/error_log.py`） | 带 traceback 的异常，纯文本，可直接 `tail` | `GET /logs?lines=N`（admin）；每个文件首行写明「只含 error_handler 路径」 |
| `data/logs/runtime_warnings-YYYY-MM-DD.jsonl` | root logger 上所有 WARNING+ 记录（`core.runtime_warning_log`） | 包括**只走 `logging.error()`/`logging.warning()`、从不进 `error.log`** 的记录，例如 `[scheduler] autonomy tick failed` | `GET /logs/runtime-warnings`（admin，按时间窗/级别/logger 过滤） |

经 `log_error()` 的异常两边都有（`log_error` 同时调 `logging.error`）；只走 `logging.error()` 的只在后者。所以查「系统最近出了什么错」要以 `runtime-warnings` 为准，`error.log` 用来看完整 traceback。
`error.log` 的轮转/保留/上限直接取 `runtime_warning_log` 的同一组值（14 天、单日 8 MiB、总量 48 MiB）：活跃文件保持 `error.log` 名字，首次在新的 UTC 日写入时改名为 `error-YYYY-MM-DD.log`；单日超限后当日后续记录丢弃并计数（`GET /logs` 的 `ledger.dropped_records` / `truncated_days`）；每条写入前过 `admin.log_filter.redact_log_text`。迁移前的旧 `error.log`（无首行标记、未脱敏）在启动时被改名为 `error.log.legacy-migrating`，后台逐行脱敏后写成 `error-<最后写入日>.log.gz` 再删除原文件——一次性、可重入（中断后下次启动继续），归档同样按 14 天保留期淘汰，期间内容完整保留。管理面「清空」现在删除活跃文件、轮转文件与归档。

---

## 3. 核心 Runtime Owner

### Pipeline

Owner：

```text
main.py
```

创建：

```text
Pipeline(character, lore_engine, active_character_id)
```

注册：

```text
pipeline_registry.register()
```

生命周期：

```text
进程生命周期
```

职责：

- 组合唯一 CharacterSession（角色、世界书、author note）和无状态 ReplyGeneration（LLM 输出治理）
- prompt construction 的实际实现；不再拥有模型算法或重复角色状态
- 创建并持有 RealityContextReader、ToolTurnRunner、TurnEffects 三个领域实例
- 领域实现各自执行检索、工具回合、关键写入和发送后慢段；不经旧方法转发

T3.1 保留 `pipeline_registry` 为 main 创建的唯一进程级运行实例引用，不新增任意 service key 或另一套状态。
HTTP 角色读写依赖使用既有 FastAPI dependency_overrides 在 main 初始化时绑定；独立 Admin 无运行会话时仍报告不可用。
后台和工具入口的暂存查找逐点审查；turn_sink 必须由调用者提供 effects，角色标识由显式 char_id / frozen_scope 传入。
Slow handler 必须绑定角色读取和条件写入能力；avatar 只持有 CharacterSession 的活动角色判断能力。
完整调用者清单与保留边界见 [T3.1 报告](docs/archive/agent-runtime/migration-cutover-t3.1.md)。

进程入口可通过 registry 取得同一运行实例；回合与领域实现显式注入依赖，不自行创建第二个运行实例。

---

## 4. Scheduler 生命周期

Owner：

```text
main.py
```

启动：

```text
core.scheduler.loop.start()
```

生命周期：

```text
background asyncio task
```

职责：

- 周期性检查
- proactive proposal
- trigger evaluation
- gating
- execution coordination

Scheduler 结构：

```text
scheduler loop
|
+-- trigger module
|
+-- proposer registry
|
+-- gating
|
+-- execution
|
+-- turn sink / output
```

重要约束：

Scheduler 依赖 Pipeline 先完成初始化。

Pipeline 注册前执行 trigger 是无效行为。

---

## 5. Registry Ownership

系统当前使用多个 registry。

它们解决不同问题；没有明确理由时不能合并。

---

## Pipeline Registry

用途：

保存 active Pipeline instance。

流程：

```text
main.py
|
v
Pipeline creation
|
v
pipeline_registry.register()
```

---

## Tool Registry

用途：

注册可用工具。

流程：

```text
tool module
|
v
tool dispatcher registry
|
v
LLM/tool execution
```

---

## Scheduler Proposer Registry

用途：

允许 trigger module 提交 proposal。

流程：

```text
trigger module
|
v
register_proposer()
|
v
scheduler gating
|
v
execution
```

---

## 6. 长期组件

| 组件 | Owner | 生命周期 |
|---|---|---|
| Pipeline | main.py | 进程生命周期 |
| Lore Engine | main.py | 进程生命周期 |
| Scheduler Task | core.scheduler.loop.start() | 进程生命周期 |
| Hardware job manager | main.py → `core.hardware.jobs.startup()` | 进程生命周期；shutdown 时停止/取消 worker |
| FastAPI Admin Server | main.py | 进程生命周期 |
| Sensor worker | 对应 runner | 启用时为进程生命周期 |

FastAPI admin server 和 QQ listener 在 `main.py` 后面运行于独立的 service boundary。某个 service 的 bind failure、`SystemExit` 或普通 exception 会被记录，但不会取消另一个 service。进程 shutdown 时，协作式 task cancellation 仍会传播。

---

## 7. Background Worker

Background service 必须具备：

- 明确的 owner
- 明确的 startup location
- 明确的 shutdown behavior

当前示例：

```text
scheduler task
sensor runner
visual observation runner
hardware worker
```

Hardware job manager 在 Pipeline setup 后由 `main.py` 启动。它会把前一个进程留下的 active job 标记为 `expired`，尝试显式停止，并在 shutdown 时注销 device-disconnect listener。Worker 永远不会从 module import 时启动。

本地文件 Agent worker 由 owner 的 Path C 工具启动，退出时由 `main.py` 停止。已下发的写入保留回执绑定，重启后只核对回执。

模块不应在 import 时静默创建 background task。

---

## 8. Import 规则

Import module 不应：

- 启动 thread
- 创建 network connection
- 创建 global runtime object
- 启动 asyncio task

初始化属于 startup code。

---

## 9. Event Flow

当前消息流：

```text
Input
|
v
Channel / API
|
v
Pipeline
|
v
LLM + tools + memory
|
v
Turn Sink
|
v
Output
```

Proactive flow：

```text
Sensor / Scheduler / Trigger
|
v
Proposal
|
v
Gating
|
v
Execution
|
v
Pipeline / Output
```

---

## 10. EventBus 状态

当前系统不使用 universal EventBus。

现有机制：

- pipeline registry
- tool registry
- proposer registry
- perceive_event
- turn sink

它们目前代表不同的边界。

只有在明确需要以下能力时，未来才应引入 EventBus：

- 跨模块异步通知
- 多个独立 consumer
- lifecycle ownership

不要只为了 abstraction 就用 generic event bus 替换现有 registry。

### Agent Runtime target contract (Brief 229)

未来 Agent Runtime 按 Clock/Trigger、Task、Agent、Capability、Interaction 五个 plane 分层，
但不通过 EventBus 合并现有 registry。这里的 Agent plane 是同一角色 durable / specialized
副链的生命周期所有权层，不是独立人格或第二执行主体。完整目标和现有组件迁移映射见
`agent-runtime-architecture.md`。本 brief 不创建 runtime owner、worker、store 或 startup/shutdown
hook；这些必须由 Brief 230-237 逐项实现并补齐生命周期验证。

---

## 11. Dream continuation recovery（Brief 170）

`main.main()` 注册 channel 后，进程会调度有界的 `core.dream.reality_continuation.recover_pending()` 扫描。它只消费现有 Dream exit lifecycle ledger，并重新排队 `pending` 或 `failed` row。Continuation worker 随后等待 per-owner conversation gate，并使用正常 Reality pipeline；它不是 scheduler tick、proposal、winner 或单独的 persistent ledger。Send marker 在 `record_assistant_turn()` 返回后写入；客户端负责匹配 Dream active-to-closed transition 和一次性 navigation close。

## Brief 171：Remote deployment preflight

`deployment.mode` 是进程配置（默认 `local`，或 `remote_server`），不能由 request、prompt 或 model 修改。只读的 `/system/deployment-preflight` projection 报告 bind mode、声明的 TLS/WSS、persistent-root 可写性、desktop WS state、已禁用 capability、diary-sync state，以及未执行 port scan。它是 readiness projection，不证明外部 tunnel 或 backup 健康。

在 remote mode 下，服务端本地 OS operation 和客户端 file fallback 被禁用。Desktop action 使用现有 heartbeat/ack WebSocket path；owner turn 和 mobile polling 仍使用正常 HTTP/queue path。

## External Companion receipt/session ownership（Brief 193）

`main.py` 创建并注册 Pipeline；companion router 不创建第二个 Pipeline，也不直接调用
LLM。请求通过 `core/companion/service.py` 读取 pipeline registry，在执行前冻结 owner
和 active `MemoryScope`，再调用共享 owner-turn executor。

`core/companion/store.py` 拥有 `data/runtime/companion/` 下的 metadata-only
receipt/session/stats 文件，路径全部来自 `core/sandbox.get_paths()` 的 DataPaths
accessor，写入使用 atomic replace。receipt 以 caller + `session_id + event_id`
幂等；`running` 先持久化，完成后 terminalize。进程重启不会恢复或重跑旧 running
任务，后续请求返回 execution outcome unknown 的 503。新 session 只有在
`created_at` 严格更新时推进 current，旧 session 永久失效。

进程内 companion service 维护 inflight 集合，仅用于判断当前任务是否仍由本进程拥有；
它不是持久化执行证明。每次 reserve 会按 30 天窗口和每 caller 1000 条上限 prune
terminal receipts。`GET /observability/companion-events` 是对应的 `state.read`
只读 projection，返回运行可用性、session 更新时间、计数、bounded metadata rows
和 prune 信息，不返回正文、reply、token、owner 或路径。

---

## 12. 已知缺口

### 缺少 shutdown 契约

当前生命周期文档重点描述 startup。

未来工作：

- service shutdown 顺序
- task cancellation
- resource cleanup

### 缺少 runtime topology 视图

未来改进：

记录：

- 正在运行的 worker
- owned task
- persistent state owner
- communication path

## Brief 217 EventContext startup gate

During `_init_modules()`, existing Reality event ledgers are discovered and
upgraded before channel or scheduler work starts. With observer mode set to
`observe`, any failed ledger or bounded-scan truncation aborts startup. When the
service starts with observation disabled, the PUT setting repeats this check
before enabling observation. Schema work stays outside the realtime send path,
while a failed trace write remains fail-open.

## Brief 176：Dream WAKE 确认与跨进程收口

Dream 的 `DREAM_EXIT_REQUESTED` 是退出确认待决态，不是已关闭态。客户端的“留下”通过带同一 `dream_id` 的 `/dream/resume` 恢复 `DREAM_ACTIVE`；“还是要醒来”、再次 WAKE 或 Esc 通过唯一的 `force_exit_dream()` / `_do_close_dream()` 收口。只有后端确认 close/archive 成功后，桌面窗口才关闭；请求失败时保留 current session 和可重试出口。

后端关闭成功的持久不变量是：active `dream_id` 清除、`last_dream_id` 固定、current transcript 移入对应 archive，后续 archive replay 只读且不能 resume、send、WS/TTS 或重新写 current。`archive_ok=false` 时保持 `DREAM_CLOSING`，不得由 UI 关闭掩盖失败。重复调用返回首次关闭 metadata，并通过 operations 观测重复次数；旧 `dream_id` 的迟到请求不得影响新梦。

这条链路的单元/协议检查不替代真实跨进程验收。完整验收仍需在不污染真实 runtime/userdata 的隔离环境中，真实启动 backend 与 desktop，验证“挽留 → 确认醒来 → 窗口关闭 → 只读回放 → 旧梦不可发送 → 新梦 ID 不同”。
