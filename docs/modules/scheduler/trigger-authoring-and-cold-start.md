<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 1176–1279 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## 新增触发器规范

1. 在 `core/scheduler/triggers/` 下选择合适文件（或新建），优先实现只读 `propose(ctx)`。
2. 在 `core.scheduler.gating.TRIGGER_MIGRATION_STATUS` 登记唯一生命周期：`migrated`、
   `maintenance-only`、`retired` 或 `active`；不得依赖未登记的兼容直发路径。
3. 主动发言候选只携带 bounded facts，经 signal-first autonomy 决定是否发言；不得新增
   `execute_prompt()` 或 `_pipeline_send()` 直发。静默维护写入由自己的 worker/capability 负责。
4. 在 `loop.py` 的 `_COOLDOWNS` 字典里加冷却时间；只有最终可见投递成功才能 `_mark()`。
5. 需要状态扫描的触发器才保留 `_check_xxx()` 并加入 `_loop()` gather；不要为纯发言新增 legacy 路径。
6. 如果是高优先级，明确 `bypass_state_machine`，必要时加入 `_HIGH_PRIORITY_TRIGGERS`。
7. 如果需要管理面板手动触发，只允许排入同一 signal/task 生命周期，不得恢复 force-send。
8. 补 proposer / live / blocked、唯一生命周期和 EventContext 非污染单测，并更新此文档列表。

### dream_postcards

### Brief 237 旧路径退役

`_check_reminders()` 先由 `_compose_trigger_reply()`（只生成、不落盘不发送，返回前释放 conversation_lock）
让角色用自己的口吻写出提醒，再通过 `talk_gate` 的 Reality interaction adapter 投递，不再调用
`_pipeline_send()`；生成失败则 `finish_delivery(sent=False)` 退回重试，`delivery_attempts>=3` 后改发中性文案「到时间啦：{content}」；交付前 `begin_delivery` 复核 revision/取消，发送中标 in-flight，
`finish_delivery` 结束该次；重复轮次生成新 Task Manager task。shadow `reminders`
proposer 仅观测，不直发也不入 autonomy 发言队列。`manual_trigger()` 对
retired/unregistered 名称 fail-closed。legacy reminder JSON 只作迁移档案，live 查询
不回落。

`dream_postcards` 是独立 `active` 的定时产物投递，不是 `dream_exit` 别名。proposer 每日扫描梦境
archive 出站明信片的 schedule；到期未发送的条目复用 Gmail 链路投递，不进入 assistant speech
outlet。SMTP 失败只递增 attempts 并保留 last_error，后续 tick 持续重试，成功后才标记 sent。

### Dream continuation（Brief 170）

用户明确退出且角色通过 `dream_control.exit=accept` 后的 Reality continuation
不是 scheduler proposal：它直接等待 uid conversation gate，走正常 Reality
`fetch_context → build_prompt → run_llm → turn_sink → fanout`，不检查 QUIET、
DND、全局 gap、主动预算或 winner。发送成功后与 `last_greeted_dream_id` 兼容
去重；发送失败保留同一 lifecycle ledger 的可恢复记录，新 Reality 用户回合以
`new_user_turn` 取消，避免插入用户对话。

`exit_lifecycle.json` 通过 `delivery_kind` 区分 `continuation` 和
`scheduled_greeting`。普通 `dream_exit` proposer 会跳过 continuation 的
pending/failed/sent 记录，因此非 continuation Dream 仍保持原有 aging、DND、
QUIET、预算和 winner 约束。

### dream_exit（Brief 164）

`dream_exit` 只从 `REALITY_AFTERGLOW` 的单人 Dream 状态产生候选，必须经过 QUIET、DND、conversation gate、全局间隔与主动消息预算。候选使用有限 aging：等待时间增长后从 reactive 提升到 window-event，再到 must-not-miss；这只影响普通候选 winner，不绕过任何发送闸门。活跃窗口不强插，超过有效窗口写入 `expired`。

每个 `dream_id` 的发送结果写入 `data/runtime/dreams/{char_id}/exit_lifecycle.json` 的脱敏行，管理面通过 `GET /dream/operations` 读取。发送成功后才写 `last_greeted_dream_id`；失败保留可重试记录。Shadow/gating/autonomy 之间只传递 `dream_id` 和固定事实，不传递梦境正文。

---

## 冷启动门控（Brief 97）

> 背景：全新 `data/` 首启实测复现——`diary_reminder` 首轮就说"你好久没写日记了"，
> 根因是 `yesterday_missing()` 只判断"昨天有没有日记文件"，零数据时恒为 True；
> `diary_share_reminder` 同理，`_last_diary_share` 初始为 0，`now - 0` 恒大于三天
> 阈值。两者都把"从未有过记录"误读成"有记录但很久没更新"。

`core/scheduler/rhythm.py` 新增两个 helper：

```python
real_turn_count(uid, *, char_id=None) -> int
    # 统计 short_term 里 role="user" 的真实条目数。trigger 侧种子旁白从不写入
    # short_term 的 user 位（fixation_pipeline.capture_turn 的 P0 边界规则），
    # 所以这个计数只反映真实用户交互，不会被调度器自己的主动轮污染。

has_real_interaction_history(uid, *, char_id=None, min_turns=COLD_START_MIN_REAL_TURNS) -> bool
    # real_turn_count(uid) >= min_turns（默认 5，常量 COLD_START_MIN_REAL_TURNS）
```

依赖"久未见/久未写"语义的触发器，在自己的时间窗判断之前先查 `has_real_interaction_history`，
不满足直接 skip（记 debug 日志，不算异常）：

| 触发器 | 接入点 |
|---|---|
| `diary_reminder` | `propose_diary_reminder()`（`diary.py`），额外接入 `diary_reader.has_any_diary_entry()`：即使聊天轮数够了，只要日记目录（`obsidian_path` 或本地 `diary_fallback/`）从没出现过一篇日记，也不触发——不能把"从没配置/从没写过"读成"漏了一天"（用户复核追加，2026-07-18） |
| `diary_share_reminder` | `propose_diary_share_reminder()`（`diary.py`），同时把 `_last_diary_share <= 0`（从未分享过）与"分享过但已过 3 天"拆开，前者一律不触发 |
| `interest_seed` | `_check_interest_seed()`（`interest_seed.py`） |

`festival`/`timenode`/`holiday_boost`/`overflow`/`letter_writer`/`presence_nag` 未接入：
前三者只依赖真实日历日期 + `owner_id` 是否存在，不引用"上次交互"时间差，对全新用户
不构成虚假记忆；后三者的时间差信号已经用 `if timestamps:` / `last_owner_turn <= 0 →
None` 等方式正确区分"没有数据"与"很久以前"，本就不受冷启动误判影响，不需要重复加门控。

同一原则也用于关系层注入判断（`core/user_relation.has_configured_relation()`，见
`docs/prompt-layers.md` `3_relation`）。`desktop_wake` Path B 不再构造首轮或重开 seed
prompt；它只提供 `desktop_session_reopened` 这一当前事实，是否读取有界历史、使用工具或
发言由 autonomy runner 决定。
# Memory Event maintenance final contracts (Brief 214)

`storyline_weekly` uses an all-or-nothing plan. Invalid op types, fields, arc
references, material IDs, limits, status, spans, future timestamps, or
non-monotonic timestamps reject the complete batch without advancing the
cursor or cleaning the inbox. A successful atomic storyline commit advances
the version-2 day/byte cursor and receipt before idempotent inbox cleanup.

`event_edge_proposer` discovery only considers the canonical existing
`.sqlite3` path. Its read-only health check requires the exact ledger version,
all five tables, required columns, and matching scope. Discovery classifies
`missing`, `version_mismatch`, `table_missing`, `column_missing`,
`scope_mismatch`, `database_error`, and `timeout`; it never creates or upgrades
a ledger. Proposal writes revalidate that contract and remain disabled by
default.

