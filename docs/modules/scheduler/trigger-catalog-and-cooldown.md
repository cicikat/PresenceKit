<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 843–1002 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## 完整触发器列表与冷却时间

| 触发器名 | 冷却 | 优先级 | 所在文件 | 说明 |
|---|---|---|---|---|
| `morning_greeting` | 8h | 低 | time_based | 早安问候 |
| `night_reminder` | 5h | 低 | time_based | 晚安 |
| `random_message` | 4h | 低 | time_based | 随机日间碎碎念 |
| `weather_alert` | 6h | 低 | time_based | 特殊天气联动 |
| `daily_journal` | 1h | 低 | time_based | 他写今日手账并发出来（深夜触发，只负责发言）|
| `episodic_decay` | 20h | 低 | time_based | 情景记忆每日衰减 |
| `inner_diary_write` | 2h | 维护 | time_based | 同一角色 specialized 副链静默写内心日记，与 daily_journal 发言解耦；不是第二个 Agent；23:00–次日05:00 窗口，落盘幂等靠当日日记文件是否存在。同一 logical day 的 Reality task 两次失败后会另开新任务继续写，不因稳定幂等键终态锁死窗口。与 `backfill_diary` 共用 `authored_diary:{char_id}:{date}` 生成锁和独占创建落盘，已有文件（含空文件）不覆盖 |
| `spontaneous_recall` | 4h | 低 | time_based | 主动回忆触发 |
| `dlq_monitor` | 6h | 低 | time_based | 经 `core/dlq_inspect.py` 扫 DLQ 目录（只读、不返回 task 载荷）：按任务类型/失败原因分组、最早积压、最近错误末行；首次检查、积压增长或距上次告警满 24h 才升 WARNING，其余 INFO；条数超 `retention.dead_letter_queue.max_files`（默认 200）时**物理删除最旧**（既有行为，现在以 WARNING 记录）。此前文档写的「legacy task 超 30 天自动归档到 `expired/`」在代码里并不存在，已更正 |
| `log_maintenance` | 24h | 维护 | loop.py 内联 | 清理 event_log、done reminders、dream archive、inbox/image cache，并压缩 observations |
| `diary_reminder` | 20h | 低 | diary | 提醒用户写日记；冷启动门控见下 |
| `diary_inject` | 6h | 低 | diary | 日记上下文注入 |
| `diary_share_reminder` | 8h | 低 | diary | 很久没看到日记时提一句；冷启动门控见下 |
| `period_reminder` | 24h | **高** | period | 生理期关心；仅在 uid-global `health_state.last_period_date` 已记录时产生候选 |
| `topic_followup` | 24h | 低 | memory | 未完结话题追问 |
| `birthday_midnight` | 365天 | **高** | birthday | 生日零点告白 |
| `birthday_eve` | 20h | **高** | birthday | 生日前夜预热 |
| `birthday_afternoon` | 20h | **高** | birthday | 生日下午关心 |
| `birthday_night` | 20h | **高** | birthday | 生日夜间收尾 |
| `timenode` | 20h | 低 | timenode | 时间节点感知 |
| `festival` | 20h | 低 | festival | 节日感知 |
| `holiday_boost` | 2h | 低 | festival | 长假加速发送 |
| `episodic_sweep` | 30min | 低 | episodic_sweep | mid_term 老化扫描，aged > 11h 且未晋升的条目批量入队 reflect_to_episodic |
| `garden_water` | 300min | 低 | garden_water | 30% 概率按当前 mood_state 给对应花槽自动浇水 |
| `garden_daily` | 24h | 低 | garden_daily | 扫描 harvest 过期、采后处理、花瓶枯萎 |
| `garden_bloom` | 8h | 低 | garden_water | 开花事件发言名；事件发言前单独 check/mark |
| `garden_harvest_expired` | 4h | 低 | garden_daily | 收获过期事件发言名；事件发言前单独 check/mark |
| `garden_handle_gift` | 4h | 低 | garden_daily | 采后送给用户事件发言名；事件发言前单独 check/mark |
| `garden_handle_self` | 4h | 低 | garden_daily | 采后自己处理事件发言名（仅 vase 分支，G4 之后 dry/ask 不再发消息）；事件发言前单独 check/mark |
| `garden_vase_wilted` | 4h | 低 | garden_daily | 花瓶枯萎事件发言名；事件发言前单独 check/mark |
| `hidden_state_decay` | 12h | 维护 | hidden_state_decay | apply_time_decay：所有标量向目标半衰期衰减；不发言，stamp_trigger |
| `hidden_state_consolidate` | 7天 | 维护 | hidden_state_decay | consolidate_baselines：sensitivity/touch baseline 轻推向 SCALAR_CENTER；不发言，stamp_trigger |
| `event_log_salvage` | 24h | 维护 | event_log_salvage | 抢救 age 27-29 天、尚未归档的 event_log 日文件里的持久事实，产出走 Brief 45 冲突裁决入口；每次上限3文件；不发言，stamp_trigger |
| `memory_janitor` | 24h | 维护 | memory_janitor | 闲时整合 pass（深夜时段）：episodic 存量近似重复合并（复用写入时去重同一相似度函数，核心记忆不参与，单轮上限10对）+ vec_meta 对照 episodic/近30天event_log 孤儿向量核对（超阈值触发 rebuild）；不发言，stamp_trigger |
| `memory_consolidation` | scheduler poll；仅配置夜窗与空闲阈值满足时 | 维护 | memory_consolidation | 默认关闭。为同一角色创建/恢复 `memory.consolidation` Task 与 Work Session，按 scope 公平和日预算处理 dossier 证据；不发言、不写旧记忆链，失败退避，未知结果禁止盲重放。 |
| `event_edge_proposer` | 60s scheduler poll; per-scope configurable cooldown | 维护 | event_edge_proposer | 默认关闭。仅发送有限 reality event 窗口给独立模型类别，写未审核候选边和预算台账；不发言、不进 pipeline、不改 recall 或事实。 |
| `private_exchange` | 2h（+ 独立每日 `daily_limit` 会话预算，默认1对） | 维护 | private_exchange | 角色间私下往来（深夜时段，Brief 86）：pair 选择纯规则零 LLM，单次会话 ≤`max_turns`（默认6）次轻量调用；产物只回流 char_relations（既有6h冷却路径）+ 12h presence 提示，transcript 全文不入五大记忆库/event_log/向量库；不发言，stamp_trigger |
| `sensor_aware`（tick） | 30s（可配置） | 低 | sensor_aware | sensor 实时状态主动开口；代码默认关闭，example 与实际部署均为 `enabled: true` |
| `hr_high` | 30min | 低 | watch | 心率>100 提醒 |
| `hr_critical` | 1h | **高** | watch | 心率>120 告警 |
| `sleep_end` | 2h | 低 | watch | 睡眠结束感知；`admin/routers/watch.py` 合并睡眠片段后回到 `watch.on_watch_event("sleep_end", ...)` |
| `overflow` | 3h | 低 | overflow | 对话间隔、旧记忆牵引、隐性需求、花园事件、强情绪累计超过阈值后主动联系 |
| `presence_nag` | 2h | 低 | presence_nag | 高活跃配置 + 60min 无互动 + 负面情绪时，下发可强制全关的桌面存在感弹窗 |
| `dream_exit` | 1h | 普通 | dream_exit | 出梦后由 dream_state.char_id 对应角色主动开口；QUIET-only、一梦一次；无 afterglow 时按有限时段降级为中性问候 |
| `letter_writer` | 周频契约 | 低 | letter_writer | 每个 uid + char_id 每 ISO 周最多成功发送一封；失败不封周，梦境、久未对话、强记忆、纪念日前夕或 hidden state 溢出可作为写信缘由 |
| reminders（备忘录） | 无冷却 | 低 | loop.py内联 + Runtime store | 到点经 begin/finish 投递；CAS 更新；cancel 可恢复；完成 lease 不可复活 |

---

## 冷却状态持久化

## Gmail 新邮件候选（303）

gmail_poll 是 maintenance-only 扫描，在调度器现有 gather 中分页轮询已授权角色的收件箱。游标从连接时的基线开始，发送箱、自发和自动回环邮件不产生候选。每次最多检查一页。失败退避，成功同步时间和有效状态由邮件连接页读出。启用自主能力时，新邮件通过现有 signal 队列交给角色，证据仅含存在事实，来源关闭后待处理信号失效。详见 [Gmail OAuth](gmail-oauth.md)。

## 邮件周频契约与观测

`letter_writer` 不再把“7 天冷却”解释为每周计划。它按 `uid + char_id + ISO year/week`
持久化 `unattempted` / `failed` / `sent` 三种状态：只有 SMTP 接受邮件后才写入
`sent`，本周其余调度轮次不会再生成或投递；失败仍可在周窗口内再次候选。SMTP 失败使用
有限指数退避，质量拒绝延后到下一次合法调度机会并受本周最大生成次数限制。进程内租约
避免并发 tick 对同一周重复投递。

本周仍欠一封时，候选仅豁免全局 proactive gap 与旧 `letter_writer` 冷却，仍受 QUIET 状态、
用户活跃窗口和 DND 限制；不改变其他 proposer 的通用行为。默认周窗口为周一至周日，可用
`mail.weekly_window_start_day` / `mail.weekly_window_end_day`（0=周一，6=周日）收窄。

每一次执行写入 `runtime/observability/mail_executions.jsonl`，并可通过
`GET /observability/mail-executions`（`state.read`）读取。台账只含 execution_id、uid、char_id、
触发来源、stage/result、有限 failure_code、异常类型、SMTP 状态码、重试数、耗时与时间戳；
绝不写邮件正文、prompt、地址、密码或异常原文。阶段依次为 `selected`、`generated`、
`quality_passed`、`send_attempted`、`sent`，或终止于 `generation_failed`、`quality_rejected`、
`smtp_failed`。

人工验证：先把 `mail.to_addr` 临时设为受控测试收件箱，在管理 token 下调用
`POST /scheduler/trigger/letter_writer`；响应返回 execution_id，随后按该 id 查询该端点。
`smtp_failed` 会给出脱敏 failure_code/exception_type/status_code，
`sent` 会有 Message-ID 等价投递标识。不要把真实密码、收件地址或正文放入日志、截图或工单。

旧 `data/scheduler_state.json` 已由 `_migrate_scheduler_state_once()` 在启动时一次性拆分：

- `data/scheduler_cooldowns.json`：canonical，保存 `_last_trigger`
- `data/runtime/scheduler_user_state.json`：runtime，保存 `last_diary_share`、`trigger_state`、
  followed topics 等用户级运行态

迁移成功后旧文件会删除。冷却文件示例：

```json
{
  "triggers": {
    "morning_greeting": 1748000000.0,
    "random_message": 1748003600.0
  }
}
```

用户级运行态示例：

```json
{
  "last_diary_share": 1748001234.0,
  "trigger_state": {
    "1234567890": {
      "state": "QUIET",
      "since_ts": 1748003600.0,
      "last_owner_turn_ts": 1748003000.0,
      "session_turn_count": 0
    }
  }
}
```

启动时自动恢复（`_load_scheduler_state()` 在模块导入时执行），重启不丢失冷却状态。
状态机从 `scheduler_user_state.json` 的 `trigger_state` 段恢复。

**全局主动间隔/预算独立持久化**（CC 任务 19 · B）：`data/runtime/proactive_ledger.json`
由 `core/scheduler/proactive_ledger.py` 独立维护，不复用 `scheduler_cooldowns.json`；
含 `next_allowed_ts`（A2 一次性 jitter 采样结果）、`daily_count`/`daily_logical_day`
（当日发送预算计数）、`recent`（最近 3 条发送 gist，B3 承接感）。惰性加载，进程内首次
调用 `can_send()`/`record_send()` 时读一次磁盘。

`proactive_ledger.json` 是唯一的主动发言运行时账本。旧的
`proactive_recent.json` 不属于当前运行时协议，scheduler 不会读取或创建它，也不会在
启动时自动删除既有用户文件。

### 已废弃状态文件的人工清理

升级到不含 `proactive_recent` 读写者的版本后，若要移除旧数据，只能在后端服务已停止时
执行。先再次运行全仓静态搜索确认当前版本没有生产读写者，并备份当前遗留位置的两个明确
文件：`data/runtime/proactive_recent.json` 与
`data/runtime/proactive_recent.json.bak`。确认备份可用后，才可以用 `Remove-Item -LiteralPath`
逐一删除这两个文件；不要使用通配符，也不要删除 `proactive_ledger.json`、
`scheduler_user_state.json`、`scheduler_cooldowns.json` 或任何其他 `.bak` 文件。

**A4 失败退避**（内存态，不持久化）：`core/scheduler/loop.py` 的 `_attempt_backoff_secs`
/`_attempt_cooldown_until` 记录 `sent=False` 后的指数退避窗口（首次 15min，翻倍，封顶
该触发器自身 `_COOLDOWNS`），重启清零可接受——退避窗口相对重启周期很短。

---

## 管理面板集成

- `get_status()` → 返回所有触发器的上次触发时间、冷却剩余秒数、是否 ready
- `manual_trigger(name)` → test-only 兼容入口，只排队一个 autonomy signal；不绕过冷却、
  talk gate 或生产 admission，也不直接发送。HTTP 响应带 `direct_delivery=false`。
- `manual_trigger("period_reminder")` 在 owner 没有 `last_period_date` 时稳定返回
  `missing_period_date`，不创建 signal；有日期时仍只排队 migrated autonomy opportunity，
  不恢复旧的 direct-send 分支。

当前手动测试触发覆盖：`morning_greeting`、`night_reminder`、`random_message`、`daily_journal`、
`period_reminder`、`diary_reminder`、`diary_share_reminder`、`topic_followup`、
生日四段、`timenode`、`festival`、`holiday_boost`。
未覆盖：天气、记忆衰减、episodic sweep、garden_water、garden_daily、watch 事件、DLQ 监控、activity switch 等。

---

## 附：triggers 全量对账表（二期 M5，2026-12-02）

`core/scheduler/triggers/` 共 30 个触发器文件（不计 `__init__`），逐个与文档覆盖对账如下。本篇未逐个收录的 6 个（coplay_watch、dnd、dream_postcards、sensor_aware_audit、spend_monitor、storyline_weekly）在他篇有覆盖，表中注明位置；无「全仓无文档」的触发器。

| 触发器文件 | 职责（一句） | 文档覆盖 |
|---|---|---|
| `core/scheduler/triggers/birthday.py` | 生日感知（config owner_birthday） | 本篇 |
| `core/scheduler/triggers/coplay_watch.py` | 陪玩模式游戏检测+感知轮询+收尾链 | `docs/modules/coplay/coplay.md` |
| `core/scheduler/triggers/diary.py` | 日记提醒的 shadow proposal（只读、不标冷却） | 本篇 |
| `core/scheduler/triggers/dnd.py` | 请勿打扰状态（学习/开会/工作时暂停主动） | `docs/modules/scheduler/observability-dnd-and-sensors.md`（DND 与门控） |
| `core/scheduler/triggers/dream_exit.py` | 出梦后让做梦的角色在现实说一次 | 本篇 |
| `core/scheduler/triggers/dream_postcards.py` | 梦境明信片每日归档投递 proposer | `docs/modules/scheduler/trigger-authoring-and-cold-start.md` |
| `core/scheduler/triggers/episodic_sweep.py` | 扫描 mid_term 找 aging 情景做 sweep | 本篇 |
| `core/scheduler/triggers/event_edge_proposer.py` | 有界的模型提议 Memory Event 关系（Brief 203） | 本篇 |
| `core/scheduler/triggers/event_log_salvage.py` | event_log 过期前抢救持久事实 | 本篇 |
| `core/scheduler/triggers/festival.py` | 节日与纪念日感知 | 本篇 |
| `core/scheduler/triggers/garden_daily.py` | 花园每日 harvest 过期/枯萎扫描 | 本篇 |
| `core/scheduler/triggers/garden_water.py` | 花园自动浇水（300 分钟 roll） | 本篇 |
| `core/scheduler/triggers/gmail_poll.py` | Gmail 维护检查（并入 scheduler gather） | 本篇 |
| `core/scheduler/triggers/hidden_state_decay.py` | 隐性状态衰减+基线收敛 tick | 本篇 |
| `core/scheduler/triggers/letter_writer.py` | owner 安静时低频事件驱动写信 proposer | 本篇 |
| `core/scheduler/triggers/memory.py` | （见本篇正文） | 本篇 |
| `core/scheduler/triggers/memory_consolidation.py` | 档案整合维护（Brief 258 D，静默） | 本篇 |
| `core/scheduler/triggers/memory_janitor.py` | 闲时整合：episodic 去重合并+向量孤儿核对 | 本篇 |
| `core/scheduler/triggers/overflow.py` | 理由积累足够时才发言的 proposer | 本篇 |
| `core/scheduler/triggers/period.py` | （见本篇正文） | 本篇 |
| `core/scheduler/triggers/presence_nag.py` | 桌面弹窗 proposer（可关，LLM 文案） | 本篇 |
| `core/scheduler/triggers/private_exchange.py` | 深夜/闲时低频角色间私聊（Brief 86） | 本篇 |
| `core/scheduler/triggers/reminders.py` | 到期提醒的 shadow proposal 支持 | 本篇 |
| `core/scheduler/triggers/sensor_aware.py` | sensor 候选事实的 signal-first 出口 | 本篇 |
| `core/scheduler/triggers/sensor_aware_audit.py` | sensor_aware 链路事后审计 ring buffer | `docs/modules/scheduler/observability-dnd-and-sensors.md` |
| `core/scheduler/triggers/spend_monitor.py` | 每日 API 额度监控（仅通知） | `docs/modules/scheduler/overview-and-ambient-triggers.md` |
| `core/scheduler/triggers/storyline_weekly.py` | 叙事弧层周频聚合（Brief 80） | `docs/modules/memory/layers-mid-identity-storyline.md` 等 memory 包 |
| `core/scheduler/triggers/time_based.py` | （见本篇正文） | 本篇 |
| `core/scheduler/triggers/timenode.py` | 时间节点感知（周一/周五等） | 本篇 |
| `core/scheduler/triggers/watch.py` | （见本篇正文） | 本篇 |
