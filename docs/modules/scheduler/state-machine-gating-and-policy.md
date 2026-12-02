<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 362–589 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## 触发状态机（Phase 2 Step 1）

`core/scheduler/state_machine.py` 维护每个 uid 的三态：

| 状态 | 含义 |
|---|---|
| `CHATTING` | 最近收到 owner turn，主动触发器应在后续 gating 接管时静默 |
| `QUIET` | 安静期，主动触发器可作为候选 |
| `RESTLESS` | sensor 事件频繁，后续由 sensor_aware 优先 |

当前状态机只观测不干预。入口：

- `main.py` 收到 owner 的 QQ turn 后调用 `notify_owner_turn(uid)`
- `admin/routers/chat.py` 的 owner 对话入口调用 `notify_owner_turn(uid)`
- `loop.py` 在 `sensor_aware` tick 后读取现有审计结果里的候选数，调用 `feed_sensor_tick(uid, count)`

状态持久化在 `data/runtime/scheduler_user_state.json` 的 `trigger_state` 段，不覆盖同文件里的
`last_diary_share` / `followed_topics` 等运行态。每次状态切换追加到
`data/logs/trigger_state.jsonl`。冷却时间单独保存在 `data/scheduler_cooldowns.json`。

`CHATTING → QUIET` 的滞后按会话 owner turn 数和 `mood_state.get_intensity()` 动态计算；
`QUIET ↔ RESTLESS` 按 sensor 事件率和持续时间确认，避免短暂鼠标/键盘动作造成状态抖动。

---

## Gating 并行观测（Phase 2 Step 2）

`core/scheduler/gating.py` 定义 `TriggerProposal` 并实现 `collect_and_decide(uid, proposals)`：

1. 过滤 `requires_state` 不包含当前状态的候选，`bypass_state_machine=True` 跳过此过滤
2. 过滤冷却未到的候选，冷却沿用 `loop.py` 的 `_COOLDOWNS` / `_is_ready`；proposal 携带
   `char_id` 时读取 `{char_id}:{trigger_name}` 角色键，否则读取旧全局键
3. 多候选按 `urgency` 选最高者
4. 一个 tick 最多返回一条候选

候选已不再有 `_adapt_legacy_triggers()` 桥接，只来自
`core/scheduler/proposer_registry.py` 注册的原生 proposer；未迁移触发器不会在
`gating_shadow.jsonl` 里报名。`EXECUTE_MODE="dry_run"` 时只记录 would-send；当前
`EXECUTE_MODE="live"` 时 winner 由统一执行层真实发送，已迁移 legacy tick 自动让路。

已迁移 proposer 覆盖：watch（`hr_critical/hr_high/sleep_end`）、生日四档、`period_reminder`、
time_based 的早晚安/随机/天气/日记/主动回忆、diary 两档、`timenode`、`festival/holiday_boost`、
`reminders`、`topic_followup`、`overflow`、`dream_exit`、花园伴生事件（bloom/harvest/handle/vase）。
`letter_writer` 仍是 gating `active` executor（SMTP），不是 migrated signal。`garden_water`、
`garden_daily` 扫描本体、`episodic_sweep`、`episodic_decay`、`dlq_monitor`、`sensor_aware`
仍只走 legacy 真实检查或事件驱动路径。

`run_shadow_tick()` 对 `migrated` winner 只入 autonomy signal，不调用历史 prompt
`execute()`。`active` winner（如 `letter_writer`）仍走自有 executor。Watch 心率和睡醒事件到达时，
`watch.py::on_watch_event()` 通过 `gating.decide_and_execute_event()` 进入同一套 `_decide()`；
migrated Watch 同样只排队 signal。普通 tick 也可重试缓存 proposal。`WATCH_EXECUTE_MODE`
仅控制事件到达时立即 live 或 dry-run，是 rollback/config switch，不能绕过 gating/policy。
urgency 分档统一由 `core/scheduler/urgency.py` 提供。同一个日志也记录 live execute 被 `_pipeline_send()` 拦下的
`blocked=true` 条目，用于观察 active window 真实拦截分布；该日志只做可观测性，不改变发送、
mark 或重试行为。

shadow log 格式：

```json
{"ts": 1748000000.0, "uid": "1234567890", "state": "QUIET", "candidates": [], "would_pick": null, "reason": "no_candidates"}
```

dry-run log 格式：

```json
{"ts": 1748000000.0, "trigger_name": "morning_greeting", "would_send_prompt": "...", "would_mark": ["morning_greeting"], "would_mark_done": [], "reads_cache_ok": true}
```

blocked log 格式：

```json
{"ts": 1748000000.0, "trigger_name": "reminders", "reason": "sent_false", "would_mark": [], "would_mark_done": ["abc"], "sent": false, "blocked": true}
```

---

## Policy 表（R2-C 已完成）

`core/scheduler/policy.py` 是 **active-window / DND 决策的单一权威来源**：
`gating._decide()` 通过延迟 import 引用 `POLICY_TABLE`；`_pipeline_send()` 不再做任何
active-window / DND 过滤——R2-C 后，执行层仅负责 send + mark，仲裁全在 `gating._decide()`。

R2-C 后的状态：

- `POLICY_TABLE`（25 条）驱动 `gating._decide()` 的 active-window filter 和 DND filter。
- `loop._legacy_active_window_blocks()` 和 `_legacy_dnd_blocks()` **已删除**（R2-C）。
- `_pipeline_send()` 中无任何 active-window / DND 检查；传入的 trigger 已是 gating winner。
- `_HIGH_PRIORITY_TRIGGERS` 常量保留用于文档和测试断言（验证 POLICY_TABLE exempt 集合），
  不参与运行时决策。
- birthday_eve / afternoon / night 由 policy 的 `defer` 对齐为 `exempt`（R2-B 修复）。

两条定性保留：

- `sleep_end`：`priority=”normal”` + `active_window_behavior=”drop”`，`mark_on_drop=False`。
  `cross_marks=[“morning_greeting”]` 只表达”实际 sent 后才联动 mark”；drop 不 cross-mark，
  避免睡醒关心被拦后又压掉早安。
- `hr_high`：语义上是 defer，但 Watch proposal 受 `HEART_RATE_PROPOSAL_TTL_SECONDS=10min`
  限制，`max_defer_age_secs` 只能记为 10 分钟；超过 TTL 后 proposal 返回 `None`，等同过期 drop。

**R2-D 完成项（2026-06-11）**：

- ✅ defer 队列最小实现（`core/scheduler/defer_queue.py`，内存态）
- ✅ DND 触发词自动检测接入 `main.py` owner 消息路径

---

## Defer 队列（R2-D）

文件：`core/scheduler/defer_queue.py`

### 语义

当 `gating._decide()` 遇到 `active_window_behavior="defer"` 的触发器且用户活跃时，
不仅跳过本 tick，还将 `(uid, trigger_name)` 记录到内存队列并追踪首次推迟时间戳。
每个 tick 的 `_decide()` 调用流程：

1. `scan_expired(uid)` — 扫描超龄条目，返回 `(force_send_names, dropped_names)`；
   超龄条目从队列中删除。
2. 若 `trigger_name in force_send_names`（即 `on_defer_expire="force_send"` 且已超龄），
   该触发器被加入 `aw_allowed`，**即使用户仍在活跃窗口也可通过**。
3. 若用户活跃且触发器未能通过 `aw_allowed`，对 `defer` 行为的触发器调用 `enqueue_defer`
   （幂等：首次推迟时间戳不会被后续 tick 覆盖）。
4. 触发器被选中（`picked`）后，调用 `release_defer(uid, trigger_name)` 从队列删除。

### 到期行为

| `on_defer_expire` | 超龄后的行为 |
|---|---|
| `"force_send"` | 即使用户活跃也强制发送（bypass active_window filter） |
| `"drop"` | 清除队列条目，下次重新从零累积 age |

### 限制与生命周期

- **内存态**：进程重启后队列清零；所有 `defer` 触发器的 `max_defer_age_secs` 均较短
  （10 分钟 ~ 4 小时），重启后从新的 tick 开始重新累积 age，无实质影响。
- **不扩大发送频率**：defer 队列只做 age 追踪 + 过期决策，不创建新 proposal；
  proposal 仍来自 proposer registry 每 tick 正常返回。
- **可观测**：`get_queue_snapshot(uid)` 返回当前队列快照，含 `enqueue_ts` 和 `age_secs`；
  候选序列化中新增 `force_send` 和 `deferred_age_secs` 字段，写入 `gating_shadow.jsonl`。

### 键鼠在场信号融入 gating（工单 E3）

`gating._decide()` 的 `user_active` 不再只看聊天（`_user_active_recently()` 120s），
还融合桌面键鼠在场（`gating._desk_busy_signal()`，复用 `presence_model.derive_presence_state`）：

| 条件 | 结果 |
|---|---|
| 键鼠数据新鲜且 physical=present、归因 `PRESENT_IDLE`（2~30 分钟前聊过、此刻仍在操作） | 「在场但在忙」，等同 `user_active`，走既有 active_window / defer 队列 |
| 归因 `FOCUSED_SILENT`（聊天沉默 >=30 分钟、仍在操作） | 不拦截 |
| 无数据或快照 >90s（桌面未开、macOS/Linux 未采集） | `presence=unknown`，只按聊天信号判定，不额外放行或拦截 |

观测：`gating_shadow.jsonl` 每个候选带 `desk_presence`、`desk_attribution`、`user_active_reason`（`chat`/`desk_busy`/null）。
在场口径统一在 `core/memory/realtime_state.py` 常量：新鲜度 90s（`get_presence()`/`rhythm.is_present()`/`sensor_events.tick()` 共用）、
active<60s、away>=300s；`get_presence()` 在无数据/过期时返回 `"unknown"` 而非 `"active"`。
键鼠历史仅存内存（<=600s、<=40 条，每 30s 一个窗口），绝不落盘。`sensor_aware` 事件链未改动。

### 当前配置表（defer 触发器）

| 触发器 | max_defer_age_secs | on_defer_expire |
|---|---|---|
| `hr_high` | 10 分钟 | drop |
| `weather_alert` | 30 分钟 | drop |
| `topic_followup` | 2 小时 | drop |
| `reminders` | 10 分钟 | **force_send** |
| `diary_share_reminder` | 4 小时 | drop |
| `diary_reminder` | 4 小时 | drop |

---

## DND 主入口（R2-D）

文件：`core/scheduler/triggers/dnd.py`（逻辑），`main.py`（接线）

**R2-D 完成**：`detect_and_set()` 已接入 `main.py` 的 owner 消息处理路径。

### 接线位置

`main.py::handle_message()` — 在确认 `user_id == owner_id` 的 try 块内，
`mark_user_active()` 调用之后，立即调用：

```python
from core.scheduler.triggers.dnd import detect_and_set as _dnd_detect
_dnd_detect(user_id, message.get("content", ""))
```

- 仅对 owner 消息生效（非 owner 消息不触发 DND 检测）。
- `detect_and_set` 是纯内存操作，不阻塞快速路径。
- 不调用任何 LLM，不影响 pipeline 流程。

### 触发词（设置 DND）

`学习` / `开会` / `上班` / `工作` / `在忙` / `忙着` / `复习` / `备考` / `做题` / `写作业` / `写报告`

### 结束词（清除 DND）

`下课` / `散会` / `下班` / `忙完` / `做完了` / `写完了` / `结束了` / `搞定了`

结束词优先于触发词（同一消息中若两者都出现，结束词生效）。

### DND 生效期间

- DND 默认持续 3 小时（`_DND_DURATION = 3 * 3600`），超时自动失效。
- `gating._decide()` 在 DND 活跃时，只有 `priority="emergency"` 的触发器（`hr_critical`）可通过，
  其余全部返回 `dnd_filtered`。
- Maintenance tick（`log_maintenance` / `episodic_sweep` / `hidden_state_decay` 等）不经过
  发言 gating，不受 DND 影响。

---

## proactive=off 闸门（Brief 29 · per-char，3.3）

角色卡 `presence_ext.proactive`：`"full"`（默认，现状）/ `"off"`。判定函数
`core.character_loader.is_proactive_disabled(char_id=None)`，fail-soft（加载失败/未注册 →
`False`，不阻断发言）。两处闸门入口：

- `core/scheduler/gating.py::_decide()`：proposals 非空且活跃角色 `proactive=off` 时，直接
  返回 `(None, "proactive_off", candidates)`，拒绝全部发言类 proposal（不区分 trigger_name）。
- `core/scheduler/execution.py::legacy_tick_should_send(force=False)`：`force=True`（手动/
  强制触发）无条件放行，语义不变；`force=False` 时叠加同一判定。

**维护任务不受影响**：`episodic_decay`、`inner_diary_write`（Brief 26）、`diary_inject`、
`hidden_state_decay`、garden 自动浇水等不经过 `gating._decide()` 或 `legacy_tick_should_send()`
的扫描型任务照常运行——这两个闸门只挡"发言"这一件事。

v1 不做 `"minimal"` 档（reminders 也一并压掉）；真有需要再分级。

---

