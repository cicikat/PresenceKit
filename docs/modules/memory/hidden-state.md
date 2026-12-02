<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1625–1811 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 八、用户隐性状态（user_hidden_state）— Phase 4

**文件**：
- `core/memory/user_hidden_state.py` — 数据结构、常量、primitive 函数（全部已实现）、`to_dict` / `from_dict` / `to_dream_snapshot`
- `core/memory/user_hidden_state_integrator.py` — 中期层 integrator（integrate_event/impression）+ Phase 3 长期层入口（integrate_body_cue*）+ TypeError 类型守卫 + `_assert_not_long_term`
- `core/memory/user_hidden_state_store.py` — 磁盘 I/O（`load_hidden_state` / `save_hidden_state` / `load_dream_snapshot`）
- `core/scheduler/triggers/hidden_state_decay.py`（Phase 3 新增）— 12h decay tick + 7d consolidate tick
- `core/dream/dream_context.py`（Phase 4）— `build_snapshot()` 在入梦时调用 `load_dream_snapshot()` 并冻结进 `context_snapshot`
- `core/dream/dream_prompt.py`（Phase 4）— D4.5 层 tag-gated 注入；`_should_inject_hidden_state_snapshot()` / `_format_hidden_state_snapshot()` helpers

**当前状态（Phase 4 完成）**：所有长期层写路径已激活并经 WriteEnvelope 门控。Dream 只读接入已完成（D4.5，tag-gated，bucket-only，fail-closed）。Dream 无写路径：`DREAM_DIRECT_WRITABLE = frozenset()`。

### 持久化（Phase 1.5）

| 函数 | 文件 | 说明 |
|---|---|---|
| `to_dict(state)` | `user_hidden_state.py` | 序列化为 JSON-compatible dict，纯函数，不写磁盘 |
| `from_dict(data)` | `user_hidden_state.py` | 反序列化；缺字段回退 default；`schema_version` 缺失→lenient 警告；`schema_version` 不匹配→返回 default |
| `load_hidden_state(uid)` | `user_hidden_state_store.py` | 从磁盘加载；文件缺失/损坏/schema 不匹配均返回 default，不抛异常 |
| `save_hidden_state(uid, state)` | `user_hidden_state_store.py` | 原子写入（`safe_write_json`）；返回 bool，不抛异常 |

**schema v2 证据化（工单 S5b）**：每个 `ScalarState` 新增 `evidence`（环形缓冲，最多 12 条 `{at, source, event_type, delta, ref}`，`ref` 为 turn_id / dream_id，不存原文与命中词）、`last_confirmed_at`（最近一次非衰减、非合并更新）、`last_decay_at`（衰减单独记录，`apply_time_decay` 不再覆盖 `last_update_source` / `last_confirmed_at`）。v1 经 `_MIGRATIONS[1]` 升级：evidence 为空，`last_confirmed_at` 取原 `last_updated`（原 source 为 time_decay/consolidation/init 时为空）。`integrate_event` / `integrate_impression` / `integrate_afterglow` 把 FieldDelta 追加为 evidence（`body_memory` 不记）。

读时派生量 `scalar_view(state, field)`（不持久化）：`confidence = min(1, n_recent/5) * exp(-days_since_confirmed/7)`，`n_recent` 为 14 天内 evidence 条数，无 `last_confirmed_at` 为 0。它是「对该估计值的可信度」，不是「强度」。另输出 `evidence_refs` / `counterevidence_refs`（按 delta 与 value 偏离中性值方向同号/反号分组）、`last_confirmed_at`、`update_source`。

门控开关 `hidden_state.confidence_gating`（默认 false）与 `hidden_state.min_confidence`（默认 0.3）：开启后 `hidden_need_score` 乘字段 confidence（低于阈值为 0）、letter_writer 隐性原因在置信不足时不触发、dream 快照置信不足字段输出 `unknown` 且 `_format_hidden_state_snapshot` / mirror 不渲染。关闭时行为不变，autonomy overflow Signal evidence 额外记录 `hidden_need_raw` / `hidden_need_gated` / `hidden_need_confidence`。观测：`GET /debug/user-hidden-state` 的 `scalar_views` 与 `evidence`。

**路径**：`user_memory_root(uid) / hidden_state.json`

**WriteEnvelope 说明**：store 本身不执行 envelope 门控。调用方在调用 `save_hidden_state` 前必须已持有 `WriteEnvelope(can_write_memory=True)`。

### Disk-wired integrator（Phase 2 + Phase 3）

| 函数 | 说明 | 可写层 |
|---|---|---|
| `integrate_event_and_save(uid, event_type, envelope, now)` | load → integrate_event → 仅 accepted + can_write_memory 时原子保存 | 中期层（deficit） |
| `integrate_impression_and_save(uid, impression, envelope, now)` | load → integrate_impression → 仅 accepted + can_write_memory 时原子保存 | 中期层（sensitivity.current） |
| `integrate_body_cue_and_save(uid, cue, response_tag, strength, envelope, now)` | load → integrate_body_cue → 仅 accepted + can_write_memory 时原子保存 | 长期层（body_memory） |

所有函数均在 `user_hidden_state_integrator.py`，是 Reality-side 的 disk-wired 入口。Dream 不得调用。uid 参数必须为 str 或 int，否则 TypeError。

### 类型守卫（Phase 3）

| 入口 | 守卫 | 异常 |
|---|---|---|
| `integrate_event` | event_type 必须是 `RealityEventType` | `TypeError` |
| `integrate_impression` | impression 必须是 `ImpressionInput` | `TypeError` |
| `integrate_event_and_save` / `integrate_impression_and_save` / `integrate_body_cue_and_save` | uid 必须是 str 或 int | `TypeError` |
| `nudge_current_sensitivity` / `discharge_touch_deficit` / `nudge_embodied_ease` / `reinforce_body_memory` | source 必须是 `UpdateSource` | `TypeError` |

### 长期层写权限（Phase 3）

| 字段 | 合法写入路径 | 需要 |
|---|---|---|
| `body_memory` | `integrate_body_cue*` | stamp_trigger / stamp_user_chat |
| `embodied_ease` | `nudge_embodied_ease`（调度器专用 pass） | stamp_trigger |
| `sensitivity.baseline` / `touch_need.baseline` | `apply_time_decay` + `consolidate_baselines`（调度器） | stamp_trigger |

所有路径均需 `WriteEnvelope.can_write_memory=True`。Dream 不得写任何字段。

### Dream 读取接口（Phase 2 定义，Phase 4 接入）

| 函数 | 文件 | 说明 |
|---|---|---|
| `load_dream_snapshot(uid, now)` | `user_hidden_state_store.py` | 唯一的 Dream 读取路径：load → to_dream_snapshot；只读，不写磁盘 |

**Phase 4 接入**：`dream_context.build_snapshot()` 在入梦时调用 `load_dream_snapshot()`，结果以 `user_hidden_state_snapshot` 键冻结进 `context_snapshot`。`dream_prompt.build_dream_prompt()` 在 D4–D5 之间检查 tag gate 后注入 D4.5 层。

**接入约束**：
- 只读：Dream 不得调用 save_hidden_state / integrate_* / apply_time_decay / consolidate_baselines。
- Tag-gated：当前触发 tag 为 `body_intimate` / `physical_closeness`；未命中 → 不注入。
- Bucket-only：注入内容只含字符串 label，不暴露 float / uid / timestamp / weight。
- Fail-closed：load 失败 / snapshot 格式异常 / tag 判断异常 → 不注入，记 warning，不阻断 Dream。

### 字段一览（UserHiddenState）

| 字段 | 类型 | 含义 | 默认值 |
|---|---|---|---|
| `sensitivity` | `SensitivityState` | 身体敏感度（baseline 缓变 / current 快变） | baseline=50, current=50 |
| `touch_need` | `TouchNeedState` | 触碰需求（baseline 基线 / deficit 未满足累积） | baseline=50, deficit=0 |
| `embodied_ease` | `ScalarState` | 用户在身体亲密维度的基础放松/紧绷体质倾向；向 SCALAR_CENTER(50) 回归，不向 0 回归 | 50.0 |
| `body_memory` | `BodyMemory` | 条件化身体线索→反应关联，最多 32 条 | 空列表 |

### 字段准入规则

问："如果换一个伴侣对象，这个值会归零吗？"
- **是** → 关系状态，不得存放在此模块（例：`body_familiarity` / `somatic_familiarity` 属关系状态，未来放 `relationship_state`）
- **否** → 可能属于用户自身体质，允许存放

### Integrator（Phase 1/3）

`core/memory/user_hidden_state_integrator.py` 提供的纯内存入口：

| 函数 | 输入 | 允许写字段 |
|---|---|---|
| `integrate_event(event_type, state, envelope, now)` | `RealityEventType`（Phase 3 TypeError 守卫） | `touch_need.deficit` |
| `integrate_impression(impression, state, envelope, now)` | `ImpressionInput`（Phase 3 TypeError 守卫） | `sensitivity.current`（仅增） |
| `integrate_body_cue(cue, response_tag, strength, state, envelope, now)` | str / float | `body_memory`（长期层） |

**RealityEventType**：
- `SEEK_COMPANIONSHIP` → deficit 放电（减少）
- `RECEIVED_COMFORT` → deficit 放电（减少）
- `NO_INTERACTION` → deficit 积累（增加）

**fail-closed 合约**：所有变更都需要 `write_envelope.can_write_memory == True`，否则返回 `IntegratorResult.rejected`，state 不变。

**长期层保护**：`sensitivity.baseline`、`touch_need.baseline`、`embodied_ease`、`body_memory` 在 integrator 内零写入。

### Dream 写入边界

`DREAM_DIRECT_WRITABLE = frozenset()` — Dream 不得直接写任何字段。
所有写入必须经 Reality-side integrator 持有 `WriteEnvelope(can_write_memory=True)` 后进入。

### Dream 投影：to_dream_snapshot()

返回低精度分桶，不暴露精确标量：

```python
{
    "sensitivity":    "low" | "mid" | "high",
    "touch_appetite": "low" | "mid" | "high",
    "embodied_ease":  "guarded" | "neutral" | "easy",
    "memory_cues":    [str, ...],
}
```

`embodied_ease` 分桶：`guarded` < 35，`neutral` 35–65，`easy` > 65。

### 关键常量

| 常量 | 值 | 含义 |
|---|---|---|
| `CURRENT_SENS_REGRESS_HL_DAYS` | 5.0 | sensitivity.current 向 baseline 回归的半衰期（天） |
| `SENS_BASELINE_CENTER_HL_DAYS` | 180.0 | sensitivity.baseline 向 SCALAR_CENTER 回归 |
| `TOUCH_DEFICIT_DECAY_HL_DAYS` | 10.0 | touch deficit 向 0 衰减 |
| `TOUCH_BASELINE_CENTER_HL_DAYS` | 180.0 | touch_need.baseline 向 SCALAR_CENTER 回归 |
| `EMBODIED_EASE_CENTER_HL_DAYS` | 90.0 | embodied_ease 向 SCALAR_CENTER 回归 |
| `MEMORY_EXTINCTION_HL_DAYS` | 45.0 | body_memory entry weight 向 0 衰减 |
| `BASELINE_LEARN_RATE` | 0.02 | consolidate_baselines 每次向 center 推进的比率 |
| `MAX_NUDGE_PER_EVENT` | 6.0 | 单次 nudge 最大 delta |
| `MEMORY_EVICT_EPS` | 0.05 | body_memory entry weight 低于此值时可被蒸发 |

### 现实侧信号映射（Brief 88 — H1 接线完成）

Phase 6 之前现实对话对 hidden_state 零写入（只被 Dream 单向喂养）；Brief 88 打通了
两条现实侧写入路径：

**§1 对话侧（`core/memory/user_hidden_state_reality_signals.py::process_reality_turn`）**：
接线点 `pipeline.effects.run_deferred_effects` 的 源回合表达解析之后，判定全部用现成数据
（tags / emotion / 现实轮 gap 快照 / 常量词表），零 LLM，fail-open。

| 事件 | 判定 | 效果 |
|---|---|---|
| `SEEK_COMPANIONSHIP` | (a) 距上次 owner 轮 ≥6h 的开场轮；(b) 命中 `_COMPANIONSHIP_WORDS` | discharge deficit |
| `RECEIVED_COMFORT` | tags ∩ {emotion.down, emotion.indirect, topic.health} 且本轮 assistant emotion ∈ {gentle, sad} | discharge deficit |
| `BODY_TOPIC` | tags ∩ {body_intimate, physical_closeness, query.body_state}（body_intimate/physical_closeness 与 Dream D4.5 门控同一标签集，由 `core/tag_rules.py` 产出） | sensitivity.current +2.0 |
| `AFFECTION_EXPRESSED` | 命中 `_AFFECTION_WORDS`（抱/贴贴/摸摸/亲/牵手级） | discharge deficit（小档 −3.0）+ sensitivity.current +1.0 |

同轮多事件允许并发触发，各自独立 capped（BODY_TOPIC/AFFECTION_EXPRESSED 的 delta 均
远低于 `MAX_NUDGE_PER_EVENT`）。**关键设计**：§1 中期层写入固定用本模块自建的
`stamp_user_chat()`，不看调用方传入的 envelope——只看 `trigger_name` 是否为空（trigger
轮零参与，scheduler 发起的发言不是 owner 的现实行为信号）。这套状态机自带阻尼
（`MAX_NUDGE_PER_EVENT` 封顶 / `current` 持续回归 `baseline`），全量映射被吸收的是
幅度不是方向。

**§2 NO_INTERACTION（调度侧）**：挂现有 `core/scheduler/triggers/hidden_state_decay.py`
的 12h decay tick（未新建 trigger），读 `presence.json`，gap ≥24h 且本逻辑日
（`core.scheduler.rhythm.logical_day`）尚未记账时 accrue。去重 stamp 落盘于
`hidden_state_no_interaction_stamp.json`（`user_memory_root(uid)` 下、hidden_state.json
旁；path_resolver artifact key `hidden_state_no_interaction_stamp`），重启后仍可读到，
不会重复 accrue。

**§3 body_memory 长期层（`integrate_body_cue_and_save`）**：`AFFECTION_EXPRESSED` /
`BODY_TOPIC` 命中且**调用方传入的 envelope.can_write_memory=True** 时，以命中词表词
（AFFECTION）或命中标签对应的 tag_rules pattern（BODY_TOPIC，取自 `body_intimate` /
`physical_closeness` 两个标签，`query.body_state` 的问询类词汇不产生 cue）为 cue 强化
长期条件化线索。这是本模块唯一检查调用方 envelope（而非固定 stamp_user_chat()）的
写入路径——长期层落盘比中期层更保守。

**观测**：`admin/routers/hidden_state_debug.py` 响应新增 `trigger_counts`
（`user_hidden_state_integrator.get_trigger_counts()`，per event_type/source 累计接受
次数，进程内计数，重启清零，仅用于验收接线是否在动）。

测试：`tests/test_hidden_state_reality_signals_brief88.py`。

---

