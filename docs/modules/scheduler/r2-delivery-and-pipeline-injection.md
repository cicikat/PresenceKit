<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 590–842 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## R2-A（2026-06-10）+ R2-B（2026-06-11）+ R2-C（2026-06-11）+ R2-D（2026-06-11）

> R2-A 是审计和决策包。R2-B 完成"发言决策前移第一段"。R2-C 完成 legacy 安全网删除、
> 执行层收口到 send + mark only。R2-D 完成 defer 队列最小实现 + DND 主入口接线。

### 最终调度决策路径图（R2-D 后）

```
owner QQ 消息
    ↓ main.py::handle_message()
    ├─ notify_owner_turn(uid)       → state_machine
    ├─ mark_user_active()           → _last_user_message_time
    └─ detect_and_set(uid, content) → dnd._dnd_expire  ← R2-D DND 接线

每 60s tick
    ↓ loop._loop()
    ├─ gating.run_shadow_tick(uid)
    │     ↓ _collect_native_proposals(ctx)   → proposer_registry 每个 proposer
    │     ↓ _decide(uid, proposals)
    │         1. scan_expired(uid)           → defer_queue 过期处理 (R2-D)
    │         2. state filter               → TriggerState 门控
    │         3. active_window filter       → POLICY_TABLE.active_window_behavior
    │            ├─ force_send_names 豁免   → 过期 defer + on_defer_expire=force_send
    │            └─ 被过滤 defer → enqueue_defer(uid, name)  (R2-D)
    │         4. DND filter                 → is_dnd(uid), emergency 豁免
    │         5. cooldown filter            → _is_ready(name, char_id=) 角色键；维护省略 char_id
    │         6. max urgency 选 winner
    │         7. release_defer(uid, winner) → defer_queue 释放 (R2-D)
    │     ↓ winner.execute(dry_run=False)
    │         → migrated: signal-first（不进入 pipeline，不跑历史 prompt executor）
    │         → active（如 letter_writer）: 自有 executor（SMTP），不经 autonomy signal
    │         → compatibility: execute_prompt() → _pipeline_send() → perceive_event gate
    │           → conversation_lock → run_llm → record_assistant_turn → _mark
    └─ legacy asyncio.gather(_check_*...)
          只保留维护、天气缓存、sensor 候选、Runtime 备忘录
          已迁移发言 `_check_*` 已删除；live gather 不再依赖
          `legacy_tick_should_send()` 让路垫片挡双发
```

**最终合约**：
- 发言 trigger winner 决策 **只在** `gating._decide()`（含 POLICY_TABLE + defer_queue + DND + state）。
- migrated winner 不进入 `_pipeline_send()` 的 LLM/channel 段；compatibility 的
  `_pipeline_send()` / `execution.execute_prompt()` **只负责** send + mark，block/defer 不调 `_mark()`。
- maintenance tick 不受 active-window / DND / defer 误伤（不在 MIGRATED_TRIGGERS，不走发言路径）。
- `WATCH_EXECUTE_MODE` 仅是事件到达时 live/dry-run 的 rollback/config switch；两种模式都经过统一 `gating._decide()`。
- `policy.py` 是运行时决策权威，被 `gating.py` 通过延迟 import 引用，`loop.py` 不直接引用。

### 当前执行面总览（R2-D 后）

| 编号 | 执行面 | 文件 | 状态 |
|---|---|---|---|
| S1 | **Gating/Proposer live 路径** | `gating.py::run_shadow_tick()` → signal 或 compatibility executor | migrated winner 只入 autonomy signal；仅未迁移 compatibility trigger 进入 `_pipeline_send()` |
| S2 | **Legacy `_check_*` gather 路径** | `loop.py::_loop()` → `asyncio.gather(_check_*...)` | 只保留维护、天气缓存、sensor 候选与 Runtime 备忘录；已迁移发言检查已删除 |
| S3 | **`legacy_tick_should_send()` 兼容垫片** | `execution.py` | 仍供 force/debug 与旧测试使用；live gather 不再依赖它挡住双发 |
| S4 | **Watch 事件到达 adapter** | `triggers/watch.py` → `gating.decide_and_execute_event()` | `WATCH_EXECUTE_MODE` 仅切换事件到达时 live/dry-run；hr_critical/hr_high/sleep_end 均经过 `_decide()`，普通 tick 可重试缓存 proposal |
| S5 | **sensor_aware signal-first 路径** | `triggers/sensor_aware.py` → `core/autonomy/signal_adapters.py` | `handle_tick()` 只入 signal store；autonomy runner 合并 opportunity，显式 `talk_owner` 后才进入 `talk_gate.send()` / `record_assistant_turn()`。旧 LLM/action/send 直发已删除 |
| S6 | **policy.py 決策表** | `policy.py` | **R2-C 完成**；gating._decide() 以 POLICY_TABLE 为单一权威；_pipeline_send 不再参与决策 |
| S7 | **`_pipeline_send` 执行层（仅 send + mark）** | `loop.py::_pipeline_send()` | **R2-C done**：`_legacy_active_window_blocks()` / `_legacy_dnd_blocks()` 已删除；_pipeline_send 不再做 active-window / DND 过滤 |

### 触发器分类表

**类型一：Live Proposer Speaking Trigger（已迁移，gating 执行）**

| 触发器 | 文件 | 让路逻辑 |
|---|---|---|
| morning_greeting, night_reminder, random_message, weather_alert, daily_journal, spontaneous_recall | time_based.py | proposer 接管；`_check_weather()` 只刷新缓存，不发言；daily_journal 只负责发言，日记文件由类型四 `inner_diary_write` 写 |
| diary_reminder, diary_share_reminder | diary.py | proposer 接管；legacy `_check_*` 已删除 |
| period_reminder | period.py | proposer 接管；legacy `_check_period` 已删除 |
| birthday_midnight/eve/afternoon/night | birthday.py | proposer 接管；legacy `_check_birthday_*` 已删除 |
| timenode, festival, holiday_boost | timenode.py / festival.py | proposer 接管；legacy `_check_*` 已删除 |
| reminders | reminders.py | proposer 仅观测（`execute=None`，不入 autonomy 发言队列）；live 投递由 `_check_reminders()` 读 Runtime `due_across_owner`，经 `begin_delivery` / `_compose_trigger_reply`（角色生成文本）/ talk_gate / `finish_delivery` |
| topic_followup | memory.py | proposer 接管；legacy stub 已删除 |
| garden_bloom | garden_water.py | legacy 通过 `legacy_send` 变量门控 + proposer 接管 |
| garden_harvest_expired/handle_ask/handle_gift/handle_self/vase_wilted | garden_daily.py | 同上 |

**类型二：Watch 事件驱动 Speaking Trigger（统一 gating 路径）**

| 触发器 | 执行路径 | 备注 |
|---|---|---|
| hr_critical, hr_high | `on_watch_event("heart_rate", ...)` → `decide_and_execute_event()` → `_decide()` → proposal execute | `WATCH_EXECUTE_MODE` 仅控制即时 live/dry-run；普通 tick 可重试缓存 proposal |
| sleep_end | `on_watch_event("sleep_end", ...)` → 同上 | state / active-window / DND / cooldown / policy 均统一决策 |

**类型三：Sensor 实时 Speaking Signal（signal-first）**

| 触发器 | 执行路径 | 备注 |
|---|---|---|
| sensor_aware | `_check_sensor_aware()` → `handle_tick()` → `emit_trigger_signal()` → autonomy runner → `talk_owner` → `record_assistant_turn` | 先过 ProactiveLedger + DND；信号 15 分钟 bucket 去重；不直接跑 LLM/channel |

**类型四：Maintenance Tick（纯状态/清理，不发言）**

| 触发器 | 文件 |
|---|---|
| episodic_decay, dlq_monitor, inner_diary_write | time_based.py |
| log_maintenance | loop.py 内联 |
| episodic_sweep | episodic_sweep.py |
| hidden_state_decay, hidden_state_consolidate | hidden_state_decay.py |
| event_log_salvage | event_log_salvage.py |
| memory_janitor | memory_janitor.py |
| memory_consolidation | memory_consolidation.py |
| private_exchange | private_exchange.py |
| diary_inject | diary.py（维护型：读日记存 diary_context，无 legacy_tick_should_send 检查）|

### 决策位置表（R2-B 后）

| 决策项 | 位置 | 备注 |
|---|---|---|
| state（CHATTING/QUIET/RESTLESS）过滤 | `gating._decide()` | 软门 |
| cooldown 过滤 | `gating._decide()` → `_is_ready()` | 基于 `_COOLDOWNS` + `_last_trigger` |
| active-window 过滤（proposer 路径）| `gating._decide()` → `_policy_active_window_behavior()` | **R2-B done**；以 POLICY_TABLE 为权威 |
| active-window 过滤（legacy 路径安全网）| ~~`loop._legacy_active_window_blocks()`~~ | **R2-C 已删除**；gating 是唯一权威 |
| DND 过滤（proposer 路径）| `gating._decide()` → `_policy_is_emergency()` | **R2-C done**；emergency 豁免，其余 blocked |
| DND 过滤（legacy 路径安全网）| ~~`loop._legacy_dnd_blocks()`~~ | **R2-C 已删除**；gating 是唯一权威 |
| 高优先级豁免（exempt） | `POLICY_TABLE.active_window_behavior == "exempt"` | hr_critical / period_reminder / birthday 系列全部 exempt |
| priority/urgency 排序 | `gating._decide()` → 按 `urgency` 选最高者 | POLICY_TABLE priority 字段未接入 urgency 排序；R2-C 范畴 |
| defer 队列 | `core/scheduler/defer_queue.py`（内存态） | **R2-D done**；`enqueue_defer` 追踪首次推迟时间；超龄后 force_send / drop；restart 清零（可接受，所有 defer 触发器 TTL 均较短） |

### 执行与 mark 表

| 路径 | 谁调用 send | 谁调用 _mark | 未发送是否 mark | 异常是否可观测 |
|---|---|---|---|---|
| Gating live（execute_prompt）| `execute_prompt()` 调用 `_pipeline_send()` | 仅在 `sent=True` 后调用 `loop._mark()` | 否（write_execute_blocked 记录）| 是（execute_dryrun.jsonl blocked 条目）|
| Legacy speaking（步退）| N/A（live 模式下不执行）| N/A | N/A | N/A |
| Watch event-driven | `decide_and_execute_event()` → `_decide()` → `execute_prompt()` → `_pipeline_send()` | 仅 sent 后 mark | 否 | 是（log_error）|
| sensor_aware | autonomy `talk_gate.send()` → `record_assistant_turn()` | `record_send("autonomy")` 记账 | signal enqueue / autonomy run / talk disposition 均可观测 |
| Maintenance tick | 不 send | 立即 mark（不依赖 send 结果）| N/A | 是（log_error 各步独立）|

**A4 失败退避（sent=False）**：`execute_prompt()`（含 `letter_writer` 自有的
`_send_letter_if_worthy()` 执行路径，它不经过 `execute_prompt()` 但同样接了这条）在
`sent=False` 时调用 `loop._record_attempt_failure(trigger_name)`：首次退避 15min，
此后每次失败翻倍，封顶该触发器自身 `_COOLDOWNS`。`loop._is_ready()`（`gating` 的
`_proposal_cooldown_ready()` 底层）同时检查正式冷却和 attempt-cooldown，两者都过才
`ready=True`。成功发送后 `loop._clear_attempt_backoff()` 清除退避状态，下次失败重新
从 15min 起算。修复 RC4：此前失败（DUPLICATE / Dream Guard / LLM 空回复 / 质量门
拒发）不留痕，下个 tick 同一 proposer 立即重新报名重试一遍完整 pipeline
（`letter_writer` 质量门拒发是最明显案例：3269 次 pick 里连续数小时每 tick 被选中）。

### R2-B 完成情况（2026-06-11）

**完成项**：
1. ✅ birthday_eve/afternoon/night policy 对齐为 `exempt`（与 `_HIGH_PRIORITY_TRIGGERS` 一致）
2. ✅ `gating._decide()` 接入 POLICY_TABLE active-window filter（proposer 路径主决策）
3. ✅ `gating._decide()` 接入 DND filter（emergency 豁免）
4. ✅ `loop._pipeline_send()` active-window 检查替换为 `_legacy_active_window_blocks()`（policy 委托）
5. ✅ `loop._pipeline_send()` DND 检查添加 `_legacy_dnd_blocks()`（policy 委托）
6. ✅ `_HIGH_PRIORITY_TRIGGERS` 与 POLICY_TABLE exempt 集对齐（无 mismatch）

### R2-C 完成情况（2026-06-11）

**完成项**：
1. ✅ `loop._legacy_active_window_blocks()` 已删除
2. ✅ `loop._legacy_dnd_blocks()` 已删除
3. ✅ `_pipeline_send()` 中无任何 active-window / DND 过滤（执行层仅 send + mark）
4. ✅ 全量发言 trigger（28 个）均有 proposer 注册，均在 `MIGRATED_TRIGGERS` 中
5. ✅ Legacy speaking `_check_*` 已从 gather 删除；维护型与天气缓存保留
6. ✅ `_HIGH_PRIORITY_TRIGGERS` 保留为文档/测试断言常量

**R2-D 完成情况（2026-06-11）**：
1. ✅ `defer` 队列实现（`core/scheduler/defer_queue.py`，内存态，age 跟踪 + 过期 force_send/drop）
2. ✅ `dnd.detect_and_set` 接入 `main.py` owner 消息路径（R2-D 主入口接线）

**仍为遗留项（R2 外或后续迭代）**：
- 120s active window 长度迁入配置（当前硬编码，影响 `_user_active_recently` 默认值）
- POLICY_TABLE `priority` 字段接入 urgency 排序（目前 priority 仅用于 DND emergency 判断；
  urgency 由 proposer 自身决定，priority 未参与 max() 选择）

---

## Pipeline 注入方式

调度器统一从 `pipeline_registry` 获取 Pipeline 实例（R7-B 后已统一）：

```python
# main.py 初始化时注册一次即可
from core.pipeline_registry import register
register(pipeline)
```

`scheduler.set_pipeline(pipeline)` 兼容壳已删除（Brief 35）；调用点直接用
`pipeline_registry.register()`，调度器不维护自己的 `_pipeline` 副本。

注入后，调度器通过 `_pipeline_send()` 走完整四步流程生成回复：

```python
# _pipeline_send 内部
_pipeline = pipeline_registry.get()   # 从 registry 读取
context  = await _pipeline.context.fetch(owner_id, prompt)
messages, _ = _pipeline.build_prompt(owner_id, prompt, context)
reply    = await _pipeline.generation.run_llm(messages)
await record_assistant_turn(
    assistant_text=reply,
    uid=owner_id,
    source=TurnSource.TRIGGER,
    trigger_name=trigger_name,
    fanout="all",
    effects=_pipeline.effects,
    char_id=frozen_scope.character_id,
    frozen_scope=frozen_scope,
)
```

Pipeline 未注入时，只有未迁移 compatibility trigger 才可降级直接发送 prompt 原文（不经过 LLM）。
迁移触发器在 pipeline lookup 之前就已转为 autonomy signal，因此不会因为 pipeline 缺失而恢复旧直发。

Brief 195 进一步收口 tick 型 migrated proposal：`write_shadow_tick()` 完成原有 state、DND、
active-user、cooldown、budget 与 winner 竞争后，只把选中的 winner 转为一个 durable autonomy
signal。适配器不会读取 legacy prompt 或调用 executor、`_pipeline_send()`、`talk_gate.send()`
或 channel。`festival` 与 `period_reminder` 仅携带 factual evidence；七夕通过 scheduler-local
现实日期与 `lunar_python` 农历转换识别，转换不可用时 fail-closed 为无候选。

`_pipeline_send` 支持 `output_mode` 参数（默认 `"speak"`）：

| `output_mode` | 行为 |
|---|---|
| `"speak"`（默认）| 生成 reply 后经 `turn_sink` 写入并广播，返回 reply 文本；被 active window 拦截、owner_id 缺失、LLM 空回复或异常时返回 `None` |
| `"return"` | 生成 reply 后经 `turn_sink` 写入但不广播，直接返回 reply 文本；失败时返回 `None` |

当前 `sensor_aware` 只调用 `emit_trigger_signal()`，由 autonomy runner 的 `talk_owner`
最终决定是否说话并进入 `record_assistant_turn(source=TRIGGER, trigger_name="autonomy")`。
旧的 `output_mode="return"` / `record_assistant_turn(source=SENSOR, payload={"behavior": action})`
直发已删除。其余未迁移 compatibility trigger 仍按各自 `output_mode` 语义执行。

---

## Active Window 与优先级（R2-B 后）

active window 决策已完全收入 `gating._decide()`（R2-C 后），以 `POLICY_TABLE.active_window_behavior`
为单一权威。`_pipeline_send()` 不再参与决策，只负责 send + mark。窗口长度仍为硬编码 120 秒
（迁入配置为 R2-D 范畴）。

发送边界（R2-B 后）：

- **exempt**（用户活跃时也发送）：`birthday_midnight` / `birthday_eve` /
  `birthday_afternoon` / `birthday_night` / `period_reminder` / `hr_critical`。
  policy.py 中 `active_window_behavior="exempt"`，与 `_HIGH_PRIORITY_TRIGGERS` 对齐。
- **defer**（用户活跃时跳过本 tick，等下次重试）：`hr_high`、`weather_alert`、
  `topic_followup`、`reminders`、`diary_reminder`、`diary_share_reminder` 等。
  真正的 defer 队列为 R2-C 范畴，当前行为等价于"等用户不活跃的下一个 tick"。
- **drop**（用户活跃时跳过）：`random_message`、`spontaneous_recall`、
  `festival`、`holiday_boost`、`timenode`、`daily_journal`、花园伴生事件等 filler；
  `sleep_end`（normal + drop，mark_on_drop=False）。
- 普通主动消息被 gating 拦截时，`execute()` 不被调用，`_mark()` 不被调用。
- execute live 路径里，`execute_prompt()` 收到 `None` 后只写 `execute_dryrun.jsonl` 的
  `blocked=true` 观测，不调用 `after_send`，不执行 `_mark()`，也不 `mark_done()`。
- reminders proposal 由 `core/agent_runtime/scheduler_capability.py` 持有；shadow proposer
  只观测（`execute=None`），不入 autonomy 发言队列。到点后通过 `talk_gate` 的 Reality
  ingress/turn 投递，成功后才完成 Task receipt。旧 reminder JSON 不再是写入或投递路径。

当前已收口的“未发送不 mark”语义覆盖 execute live 路径和 Runtime reminder delivery：被
策略拦截、无通道或发送前异常时，不完成 Task receipt。其他 legacy trigger 若仍在
`_pipeline_send()` 后无条件 `_mark()`，需逐个按 sent 结果继续收口。

---

