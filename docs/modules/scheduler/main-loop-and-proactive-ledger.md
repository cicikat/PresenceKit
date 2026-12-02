<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 173–361 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## 主循环

每 60 秒检查一次。每个 tick 先跑 `core/scheduler/gating.py::run_shadow_tick()` 收集原生
proposal、记录 `data/logs/gating_shadow.jsonl`，再根据 `core/scheduler/execution.py`
的 `EXECUTE_MODE` 决定是否执行 winner。当前常量为 `EXECUTE_MODE = "live"`：所有发言型
winner（含 Watch 事件到达路径）均先经 `gating._decide()`，再由
`execute_prompt(dry_run=False)` 真正发送，成功后才 `_mark()`。

随后 `loop.py` 仍用 `asyncio.gather(..., return_exceptions=True)` 跑 **真实维护**
与缓存刷新（天气、sensor 候选、Runtime 备忘录投递、`letter_writer` 由 gating 的
active executor 发送 SMTP）。已迁移发言 `_check_*` 已从 gather 删除；它们的
proposer 只经 `run_shadow_tick()` 产 signal，不再有 live 模式让路垫片。维护型扫描
（如 `garden_water`、`garden_daily`、`episodic_sweep`、`log_maintenance`、`hidden_state_decay`、`hidden_state_consolidate`、`event_log_salvage`、`memory_janitor`、`memory_consolidation`）仍需执行状态变更。

```
owner turn ──notify_owner_turn──→ state_machine
sensor tick ─feed_sensor_tick───→ state_machine
                                  ↓
loop.py tick ──gating log──→ logs/gating_shadow.jsonl
        │      └─ winner ──migrated──→ autonomy signal；compatibility──→ _pipeline_send()
        └────legacy/maintenance asyncio.gather──→ 维护扫描 / 天气缓存 / sensor 候选 / Runtime 备忘录
```

`MIGRATED_TRIGGERS` 中的 winner 不再调用 LLM、`turn_sink` 或 channel；兼容边界
`_pipeline_send()` 只把它转换为 autonomy signal 并返回 `None`。只有不在迁移注册表中的
窄范围 compatibility trigger 才能走下方的 execution-only pipeline，最终是否向用户发言
仍由 autonomy 的 `talk_owner` 或既有显式兼容调用方决定。

非迁移兼容触发进入 `_pipeline_send()` 后的执行顺序（P1 gate）：

```
receive_perceive_event(source="scheduler", kind="scheduled")
  → Dream Guard (fail-closed) + TTL dedup (60s bucket, key = trigger_name)
  → ACCEPTED → log perceive_event=true + correlation_id + event_id
conversation_lock(uid)
  → fetch_context → build_prompt → run_llm
  → record_assistant_turn(bypass_gate=True)
```

- **conversation_lock** 是 uid 级，`_pipeline_send` 与 `run_owner_chat_turn` 的 reality LLM
  共享同一把锁。`desktop_wake` Path B 不在 HTTP 请求中取得这把锁或调用 Pipeline；若
  autonomy 最终选择发言，统一由 `talk_owner` 在发送边界取得既有会话门闩。
- **desktop_wake Path A delivery ledger**：回放前在 uid 锁内读取 `wake_delivered: {turn_id: ts}`，
  筛选时排除已送达 turn，并在 HTTP 返回前原子写入；因此重复/并发 wake 对同一 turn 至多返回一次。
- **Dream Guard** 通过 `receive_perceive_event` fail-closed：BLOCK_ACTIVE / BLOCK_UNCERTAIN → 直接返回 None，不进 LLM。
- **TTL dedup**：同一 trigger_name 在同一 60s 时间桶内重复触发 → DUPLICATE，静默丢弃。
- **dedupe_key 组成（scheduler）**：`scheduler:uid:char:system:scheduled:hash({"trigger_name":name}):bucket` — payload 只含 trigger_name，key 稳定。
- **dedupe_key 组成（desktop_wake）**：`desktop_wake:uid:char:desktop:wake:hash({}):bucket` — payload 固定为 `{}`，last_seen 等 per-request 字段不入 hash，rapid reconnect 内幂等。
- **dedupe 原则（P1.1 稳定化）**：`event_id` / `correlation_id` 仅用于 tracing，不参与 dedupe（event_id is tracing only）。`dedupe_key` 只能包含稳定语义字段；`last_seen`、timestamp、随机 UUID、request time 等观测字段不得加入 payload（last_seen must not be part of dedupe payload）。违反此原则会导致同语义请求因 key 不同而各自通过去重、产生多个候选机会。
- **DUPLICATE / BLOCKED_DREAM no-op 保证**：命中 DUPLICATE 或 BLOCKED_DREAM 的调用必须立即返回，不入队 signal、不进入 LLM、不调用 record / post_process、不向任何 channel fanout。
- `bypass_gate=True` 传给 `record_assistant_turn`，避免锁重入。

`desktop_wake` Path B 现走独立的 signal-first 路径：

```
POST /desktop/wake
  → receive_perceive_event(source="desktop_wake", payload={})
  → 记录 accepted / duplicate / dream-blocked trigger audit
  → ACCEPTED + autonomy enabled
  → enqueue_desktop_wake_signal()（有界离线时长、10 分钟 TTL）
  → scheduler tick drain + 与同窗口其他低权重 signal 合并
  → autonomy runner：silent / tools-only / talk_owner
```

HTTP handler 不取得 Pipeline，不创建 task，不写 turn sink 或 ProactiveLedger。autonomy
关闭时不保留 wake signal；入队后关闭、signal 过期或入队后再次被 Dream Guard 阻断时，
都写入 autonomy 的终态观测且不在未来补发。若 Dream 阻断的是混合 opportunity，parent
job 终结且 `desktop_wake` 记为 `not_replayed`；仍在原始 TTL 内的 non-wake signals 合并为
一个带 parent job/run lineage 的 child retry job，过期项记为 terminal `expired`。纯
non-wake job 仍按原有退避重试，纯 wake job 不创建 child。parent 完成、run 追加与 child
入队在同一次 scoped state load/save 内完成，避免并发 signal/config 写入互相覆盖。Path A
的历史 turn 回放与 delivery ledger 保持原语义，不属于这次迁移。

---

## 全局主动间隔与统一发送预算：ProactiveLedger（CC 任务 19 · A/B）

> 背景：2026-06 主动触发审计的 Brief 08 #5 止血（把全局最小间隔调大）；原始快照已归档。
> **实际从未在运行中的进程里生效**——`core/config_loader.py` 的 `get_config()` 曾是
> 永久缓存单例，手改 `config.yaml` 不会被运行中进程读取；同时旧版
> `_global_proactive_gap_ready()` 每次检查都重新抽 jitter，等价于"反复抽签直到抽到
> 最松的"，有效间隔恒为配置值的 0.8 倍。CC 任务 19 从根上修复了这两个问题，并把
> "全局最小间隔" 升级为完整的 `ProactiveLedger`（间隔 + 当日预算 + 承接感三合一）。

### A1：config 热加载

`core/config_loader.py::get_config()` 现在每次调用都 `stat()` 一次 `config.yaml`；
`mtime` 与上次加载时不同（或从未加载过）就自动 `reload_config()`。stat 开销可忽略，
使手改 `config.yaml` 对运行中进程 ≤60s 内生效，无需重启。stat 失败时 fail-open：
沿用内存缓存，不抛出。

`core/scheduler/loop.py` 在调度器启动时和检测到 `global_proactive_min_gap_seconds`
变化时打一行 INFO 日志：`[scheduler] effective global_proactive_min_gap_seconds=XXXXX`，
让"配置生效没生效"直接在日志里可见（对应 `_log_effective_gap_if_changed()`，每 tick
调用一次，值不变时不重复打印）。

### B：ProactiveLedger — 所有主动发言的最后一道闸 + 唯一记账点

文件：`core/scheduler/proactive_ledger.py`。决策权威仍是 `gating._decide()`；
ledger 是它查询的数据源，两层不冲突：

```
can_send(trigger_name, *, priority) -> (bool, reason)
    # 检查 next_allowed_ts（A2：一次性 jitter 采样，只增不减）+ 当日预算
    # priority="emergency" 恒 True（间隔/预算均豁免），但仍需 record_send 记账
record_send(trigger_name, *, channel, gist) -> None
    # 写 next_allowed_ts、当日计数、最近 3 条 gist（B3 承接感）
continuity_hint() -> str
    # 读最近一条 gist，生成"别重复上次话题"软提示；fail-open
snapshot() -> dict
    # 观测用，GET /scheduler/proactive-ledger 消费
```

**A2 jitter 一次性采样**：`record_send()` 里计算并持久化
`next_allowed_ts = now + gap + uniform(0, 0.2*gap)`（jitter 只加不减，只在真实发送时
采样一次）；`can_send()` 的间隔检查退化为 `now >= next_allowed_ts`，不再每次检查都
重新抽签。

**当日发送预算**：`scheduler.max_daily_proactive`（默认 16），按 `rhythm.logical_day()`
逻辑日重置（凌晨 5 点前算前一天）。这是比"最小间隔"更符合直觉的总闸：间隔管
"别连珠炮"，预算管"一天别太吵"。emergency 优先级触发器豁免预算但仍计入统计。

**持久化**：`data/runtime/proactive_ledger.json`（原子写，`core/safe_write.py`），
含 `next_allowed_ts` / `daily_count` / `daily_logical_day` / `recent`（最近 3 条
`{trigger_name, gist, ts, channel}`）。

**接入点（全量记账，修复 RC5 "残缺的上次主动时间"）**：

| 出口 | 记账方式 |
|---|---|
| `execution.execute_prompt()` | 发送成功后 `record_send()`（替代旧 `_mark_global_proactive`） |
| `sensor_aware.handle_tick()` | judge 前先 `can_send()`；通过后只入 signal store；最终由 autonomy `talk_owner` 成功送达时以 `trigger_name="autonomy"` 统一 `record_send()` |
| autonomy `talk_owner`（包括由 `desktop_wake` signal 合并出的机会） | `talk_gate` 先查间隔/预算，真实发送成功后以 `trigger_name="autonomy"` 调用 `record_send()`；仅入队或静默不记发送账 |
| `manual_trigger`（管理面板测试） | record-only：绕过冷却/条件检查属设计，但也该记账 |
| watch emergency（`hr_critical` 等） | 经 `execute_prompt()` 自动覆盖；`priority="emergency"` 豁免限流但仍记账 |

**gating 集成**：`gating._decide()` 的候选过滤阶段对每个候选按其
`_policy_is_emergency()` 结果调用 `can_send(name, priority=...)`；全部被拒时返回
`global_gap_filtered`（间隔未到）或 `daily_budget_filtered`（当日预算已用完）。

**观测端点**：`GET /scheduler/proactive-ledger` 返回 `effective_gap_seconds`（内存
实际生效值）、`next_allowed_ts` / `next_allowed_in_seconds`、`daily_count` /
`daily_budget` / `daily_logical_day`、最近 3 条 `recent`。管理面板"调度器"页新增
「主动发言账本」卡片消费此接口。

**配置**（`scheduler:` 块）：

```yaml
scheduler:
  global_proactive_min_gap_seconds: 5400   # 90 分钟；想更克制就调大；改后 ≤60s 内热加载生效
  max_daily_proactive: 16                   # 当日主动消息总条数上限；emergency 豁免但仍计数
```

**读写字段名**：`PUT /scheduler/config` 接受 `global_proactive_min_gap_hours`（小时，
校验范围 `(0, 24]`），换算后落盘为 `global_proactive_min_gap_seconds`；以及
`max_daily_proactive`（1–64，热加载后立即作为当日主动发言上限）。`_hours` 这个 key
本身从不落盘。`GET /scheduler/config` 补两类派生字段做对称/一致性回显：
`global_proactive_min_gap_hours`（由 `_seconds` 换算，避免调用方 PUT hours 后在 GET
里读不到同名字段，Brief 08 #5 止血修复的 key mismatch）；`effective_gap_seconds` +
`effective_gap_reload_needed`（D5：内存实际生效值与文件值并列，A1 落地后应恒一致，
`effective_gap_reload_needed=True` 说明热加载链路出了问题）。

---

## Overflow 主动互动

`core/scheduler/overflow_bucket.py` 每个 tick 只读计算五类 `0~1` 信号：
距上次对话时长、高强度且三天未召回的 episodic、hidden state 高需求、
六小时内 fresh harvest、强度超过 `0.75` 的 mood。单个信号读取失败只贡献 `0`，
不会阻断其余信号。

加权分数为 `time_gap*0.6 + episodic*0.5 + hidden_need*0.4 + garden*0.3 + mood*0.4`。
分数达到 `1.6`（每次判断带 `±15%` jitter）时，`overflow` proposer 才报名；
最高加权信号会成为 prompt 的具体缘由。proposal 仅允许在 `QUIET` 状态发送，
成功发送后进入三小时冷却。`scheduler.overflow_trigger=false` 可完全关闭。

## 存在感弹窗

`presence_nag` 是默认关闭的 QUIET-only proposer。开启 `scheduler.presence_nag` 后，仅在
`scheduler.activity_level=high`、距上次 owner 互动达到 `presence_nag_minutes`（默认 60 分钟）、
且当前角色 mood 为 `sad` / `angry` / `yandere` 时报名。它受统一 active-window 和 DND
过滤，用户正活跃时直接 drop，成功发送后进入两小时冷却。

执行时台词由 LLM 生成，只投递到 desktop，并随
`{"action_type":"presence_nag","params":{"text":...,"avatar":...}}` action 下发。
客户端设置开关通过 `PUT /scheduler/config` 同步此配置；默认关闭时不会弹窗。

---

