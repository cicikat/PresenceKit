<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 820–1111 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 三、情景记忆（episodic_memory）

**文件**：`core/memory/episodic_memory.py`

### 数据结构

每条记忆的字段：

```json
{
  "id": "ep_1234567890",
  "timestamp": 1234567890.0,
  "occurred_at": 1234500000.0,
  "raw_facts": ["用户提到最近失眠严重", "用户说'睡不着'", "用户表达了疲惫"],
  "topic_keywords": ["失眠", "深夜", "陪伴"],
  "emotion_peak": "gentle",
  "emotion_texture": "像是被什么东西轻轻压着，说不清是担心还是不舍",
  "emotion_arc": "从担心到平静",
  "user_state": "tired_and_struggling",
  "narrative_summary": "用户说最近失眠严重，他陪他聊到很晚",
  "temporal_ref": "none",
  "strength": 0.85,
  "is_core": false,
  "status": "open",
  "resolved_at": null,
  "resolved_by": null,
  "retrieval_count": 2,
  "last_retrieved": 1234567890.0,
  "source_mid_ids": ["mt_123_1748000000000"],
  "consolidated_at": null
}
```

字段语义（P0-3 双时间戳）：

| 字段 | 语义 |
|---|---|
| `timestamp` | **recorded_at**：这条记忆被反思/写入的时刻。decay / index / MMR 排序用此字段。 |
| `occurred_at` | **事件真实发生时刻**的最佳估计。`format_for_prompt()` 渲染时间锚（"刚刚" / "N个月前"）一律读此字段；旧数据缺失时回退 `timestamp`。 |
| `temporal_ref` | `"future"` / `"past"` / `"none"`。`"past"` 时渲染层禁用刚刚/几小时前/今天等近期锚点，改为"之前" / "前几天" / "N个月前"，防止回顾型提及被渲染成刚发生的事。 |
| `event_time` | **未来**事件的预定时刻（TTL/expires_at 用）。与 `occurred_at` 含义不同，勿混用。 |
| `emotional_intensity` | M1：当时情绪激烈程度（0-1），仅记录；旧数据为 `None`。不参与留存/召回排序。 |
| `last_decay_at` | M1：上次衰减时刻；`decay_all` 只按距此的天数衰减。 |
| `episode_kind` / `outcome` / `repair_note` / `repaired_by` / `repaired_at` | M2：冲突整段入库与事后修复挂回，见下「写入」。 |

### 写入：reflect_to_episodic()

当前主路径不再是"每轮直接压缩 episodic"。每轮先写入 `mid_term`，再由两类触发晋升为 episodic：

- eager：`summarize_to_midterm` 完成后，如果本轮 emotion 是 `happy`（或 `force_reflect`），立即入队 `reflect_to_episodic`
- **emotional_run（M2）**：`sad/angry` 轮不再逐轮 reflect，而是并入 `fixation_state.open_emotional_run`
  （`{started_at, last_at, mid_ids, calm_streak}`，按 uid+char 一份）。run 打开期间后续每轮（不论情绪）都追加；
  关闭条件任一：连续 3 轮非 sad/angry；距 `last_at` 超 30 分钟（下一次写入或 `episodic_sweep` 检查）；长度达 12。
  关闭时整段入队一次 `reflect_to_episodic(trigger="emotional_run")`，生成**一条**含起因/经过/澄清/结果的记忆。
- sweep：调度器 `episodic_sweep` 每 30 分钟扫描，处理 age > 11h 且尚未晋升的 mid_term；同时收尾已闲置的情绪段落

**冲突/修复字段（M2）**：emotional_run 的 reflect 额外输出 `episode_kind`（conflict/emotional/ordinary）、
`outcome`（repaired/clarified/unresolved/paused）、`repair_note`（≤40 字）。任一 reflect 还输出 `repairs_conflict`：
为真时在同 scope 72 小时内找最近一条 `episode_kind=conflict` 且 `outcome in (unresolved, paused)` 的条目，更新为
`outcome=repaired` + `repair_note` + `repaired_by`(新 episode id) + `repaired_at`，写 provenance（`conflict_repaired`）；
**不设 `status=resolved`**（resolved 会被召回排除），所以冲突与修复点都保持可召回。`format_for_prompt` 把 conflict 渲染为
「{摘要} → 后来：{repair_note}（已和好/已说清楚/尚未解决/暂时搁置）」。`memory_janitor` 合并时保留修复字段（repaired 优先）。

### 实际 prompt 结构

位于 `core/memory/fixation_pipeline.py`，异步慢队列触发。

prompt 格式：单轮 user 消息，客观分析器视角，要求 LLM 输出纯 JSON，字段如下：
- user_said / char_reading（M3）：用户明确说出的内容（尽量贴原话） / 角色当时的理解推测（明确标为理解）。
  输入除 mid_term 摘要外，还会按 `source_event_ids` 取对应**用户原话**（每条 ≤120 字、总 ≤1200 字，事件账本读取，fail-open）。
  `raw_facts` 保留为两者合并（兼容老读者）；旧输出只有 `raw_facts` 时 `user_said` 视为缺省。`user_state` 标注为推测
- topic_keywords：3到5个话题关键词，用于未来召回（list）
- user_state：用户当时状态的短语，如 stressed_about_work / tired（str）
- narrative_summary：一句自然语言描述发生了什么，15字以内（str）
- emotion_peak：枚举值（neutral/happy/sad/gentle/surprised/angry）
- emotion_texture：情绪质感描述，20字以内，可留空
- emotion_arc：情绪流动，10字以内，可留空
- is_closure：本批摘要是否明确完成、取消或更新了先前事件（bool）
- closure_keywords：完结事件所对应的关键词列表；非完结事件为空数组
- strength：0到1浮点数

晋升时，`reflect_to_episodic()`：
- 用 LLM 把一批 mid_term 摘要反思成一条记忆（JSON 格式）
- 若 LLM 标记 `is_closure=true`，先用 `closure_keywords` 关闭近 72 小时内匹配的非核心 open 记忆
- 中性且强度低于 0.4 时，普通完结已成功关闭旧事件就不重复建档。持久状态改变仍按新信息评估。已有生活事件覆盖、摘要为空或强度低于 0.15 时跳过，冲突修复与群聊来源沿用各自的豁免。
- 检索时每路只给不同命中分配排名，多路命中仍可共同加权。按角色、空间校验后，同一类型和 ID 的候选只读取并渲染一次。事件、事实、情景即使使用相同 ID 也各自保留。
- 写入后规则校正 strength（见下）；LLM 另输出 `emotional_intensity`（当时情绪多激烈，仅记录，不参与留存/召回排序；旧数据缺失按 `None`）
- 回写 mid_term 的 `promoted_to_episodic_id`
- 更新 `fixation_state`，达阈值后入队当前主链路 `consolidate_to_identity`

`pipeline._do_compress_episode()` 仍保留给旧 DLQ 任务重试使用，新入队任务不走它。

**strength 语义（M1）**：`strength` 表示「以后回想你们的关系时，这件事有多大代表性/还需要记得多久」，
**不再因情绪或冲突标签加成**（旧版 sad/angry +0.1、happy +0.05、冲突标签 +0.2 已删除；一次争执的多轮来回只算一件事）。
情绪激烈程度另存 `emotional_intensity`。写入时仅保留下面两条规则校正：

| 条件 | 加值 |
|---|---|
| tags 超过 4 个 | +0.05 |
| 含"第一次/生日/纪念"等 | +0.15，同时标记 `is_core=True` |

存量数据重算：`python scripts/rebalance_episodic_strength.py`（默认 dry-run，只打印各桶改动数与强度分布；
`--apply` 先备份 `episodic.json.pre_rebalance_<ts>.bak` 再按旧加成反向扣减并写 provenance，带 `rebalanced_at` 幂等）。

**去重（P1-3 双防线）**：
1. **血缘 exact-dup**（全量扫）：新 episode 的 `source_mid_ids` 与**任意**存量 episode 有重叠 → 跳过；血缘精确，不漏不误。
2. **文本近似**（近场）：与最近 10 条做 `narrative_summary` / legacy `summary` 相似度检查，相似则跳过；覆盖"同一真实事件被新轮次重新提及"的血缘不同情形。
两道互补，不互相替代；血缘去重在前，文本去重在后。`source_mid_ids` 为空时跳过血缘检查，仅走文本近似。

**上限**：最多 200 条，超过时只从非核心记忆中按 strength 排序删掉最低的 20 条；
`is_core=True` 不参与自动上限裁剪。

**遗忘=降级而非删除（Brief 46 §1，Brief 80 §3 起改道）**：被裁的 20 条不是直接丢弃——
`write_episode` 会先把条目全文快照 + `char_id` 入队 slow_queue 任务
`storyline_evicted_input`，再从 episodic.json 删除。handler
（`core/memory/fixation_pipeline.py::handler_storyline_evicted_input`）**不再做即时 LLM
压缩**——只把 `{id, summary, ts, strength}` 追加进 `storyline_inbox.json`（滚动保留 200 条），
等 `storyline_weekly` 周频聚合统一消费+清空，省一路即时 LLM 调用。原 `digest_evicted_episodes`
job（即时压缩写 `memory_digest.md`）已随之删除；存量 `memory_digest.md` 文件原地只读保留，
`GET /memory/digest/{user_id}` 仍可读，但不会再有新内容写入。详见下方「storyline 叙事弧层」。

### 事件完结 / 状态

新写入的 episode 默认 `status="open"`，并带有空的 `resolved_at` / `resolved_by`。
完结型 reflect 会在 neutral skip 之前执行关闭逻辑，因此“吃完了”“考完了”“不去了”
这类中性、低强度摘要即使自身不写入 episodic，也能关闭对应旧事件。

自动关闭只匹配近 72 小时内、非核心、尚未 resolved 的记忆；匹配文本来自
`topic_keywords`（兼容旧 `tags`）和 `raw_facts`。命中后写入完成时间与关闭来源 episode id，
并将 strength 压至不高于 0.2。核心记忆不会被自动关闭。

### 前瞻事件 TTL / 时间分辨率

reflect 输出可选 `temporal_ref`（future/past/none）与 `event_time_hint`。系统用本地时区
保守解析“明天 / 后天 / N 天后 / 这周末 / 下周末 / 下周 X / 常见具体日期”；解析失败不报错，
episode 的 `event_time` / `expires_at` 保持 `None`。可解析的 future 事件以
`event_time + 1 天` 作为 TTL。

召回时，超过 `expires_at` 的事件即时按 0.3 系数降权，无需等待用户明确说“结束了”；
格式化时把摘要中的“明天 / 后天 / 周末 / 下周 X”等相对未来锚点只读渲染为“那天”，
并追加“那时说要做的事应该已经发生了”。本档未增加持久化 elapsed 调度扫描，
因此磁盘 status 仍保持原值，由读路径即时判断兜底。近程时间锚点细分为“刚刚”
（不足 1 小时）、“几小时前”（不足 6 小时）以及同一日历日内的“今天上午 /
今天早些时候”；日历日判断使用系统本地时区。

### 召回：retrieve()

在 `fetch_context` 里调用：

```python
episodic_memories = retrieve(
    user_id=user_id,
    topic=content,   # 用用户消息全文做关键词匹配
    top_k=3,
)
```

候选集匹配优先用 `topic_keywords`，兼容旧记忆回退到 `tags`，同时匹配 `raw_facts` 文本。无匹配时全量参与评分。
`status="resolved"` 的记忆在主召回和 fallback 召回中均被排除；旧记忆缺少 status 时按 open 处理。

**查询侧时间过滤（Brief 48）**：`retrieve(..., since_ts=, until_ts=)` 可选参，默认
`None`=现行为不变。非 None 时按 `occurred_at`（缺失回退 `timestamp`）过滤候选，过滤
发生在关键词/语义候选之后、评分之前；过滤后为空则退化为"时间范围内全量记忆"参与
评分，让"上周聊了什么"这类没有关键词的 time-only 查询也能召回；时间范围内确实
没有任何记忆时按空结果 abstain，不越界兜底。`[since_ts, until_ts)` 为半开区间。
调用方是 `pipeline.context.fetch()`：每轮开头调一次 `core.memory.temporal_query.
parse_query_time_range(content, now)` 解析用户消息里的时间意图（纯规则，无 LLM；
"昨天/前天/N天前/上周/上周末/上个月/周X（最近一个）/具体日期M月D日"；模糊表述如
"之前/很久以前"保守返回 `None`，宁可不过滤也不误过滤），解析结果同时透传给
`event_log.search(since_ts=, until_ts=)`（只扫范围内的日文件）与 episodic 语义预取
`vector_store.query_async(..., since_ts=)`；不影响 `retrieve_fallback()`（本来就是
近 7 天兜底，不接时间过滤）；解析结果记入 `recall_trace` 的 `parsed_time_range`
字段（`null` 或 `[since, until]`），供盲区排查。

**评分公式**：
```
relevance_bonus = 0.2 × min(命中关键词数 / 3, 1.0)
decay = max(0.3, exp(-0.05 × 天数))   # 衰减有地板，老记忆不会完全消失
score = strength × decay + relevance_bonus     # M4：已删除 emotion_bonus（情绪同调回路）
```

- 衰减项有地板 0.3，防止高 strength 的旧记忆被时间洗没
- relevance_bonus = 0.2 × min(命中 topic_word 数 / 3, 1.0)，命中越多越相关

候选池取 `top_k*2`，然后用贪心 MMR 筛选：
- 第一条保证最高分
- 后续每轮选 novelty 最大的（novelty = 1 - 与已选集合的最大 texture 相似度）
- `emotion_texture` 缺失时跳过相似度惩罚，不影响入选

**情绪同调已移除（M4）**：旧版「`emotion_peak` == 当前心情 → `+0.15 + intensity×0.15`」会形成
「心情低落 → 优先想起难过的事 → 回复更负面 → 心情更低」的回路，现已删除；融合分里 `strength × decay` 项
权重不变，但 M1 之后 strength 已是「长期代表性」而非情绪强度。

**混合分桶召回：`retrieve_mixed()`（M4，`fetch_context` 主入口）**

复用 `retrieve()` 的候选与打分（只读，不写回），按桶各取最优，总数 ≤4：

| 桶 | 条件 | 数量 |
|---|---|---|
| repair | `outcome in (repaired, clarified)`（M2 的冲突修复点，连同修复一起渲染） | 1 |
| long | >30 天或 `is_core` | 1 |
| mid | 3-30 天 | 1 |
| recent | <72h，且与 `history[-10:]` 相似的剔除（已在上下文里，不重复召回） | 1 |

返回顺序 repair → long → mid → recent，每条带内存标记 `_bucket`（不落盘）。`long_term=True`（M5 长期问题）时
recent 置 0，long / repair 各放宽到 2 条，且词面没命中时直接从 long / repair 桶按「强度×新近度」补足。
`recall_trace.episodic_hits[*].bucket` 记录每条来自哪个桶。

T7-C.1 的正式 trace 保留无正文的逐命中对象（`id/score/hop/bucket/match` 及
selector 实际提供的 `strength/sim`），fallback 独立记录。spontaneous 的
`match=query_free`，不伪造 similarity。raw 的 `event_log_hits` 使用 canonical
event ID / turn ID，keyword score 为实际索引 token 命中数，其他无词面分数的来源
记 `null`。各数组只投影实际渲染、未被 dossier 抑制的条目，聚合 evidence IDs
另存，不能替代分层引用；诊断 query 经敏感值脱敏。管理面读 `memory.read` 接口，
详细字段见 [Recall audit guide](user-teach/memory-recall-audit.md#功能-3召回检查文件当前合同t7-c1)。

**长期/关系层问题（M5）**：`core/tag_rules.py` 的 `query.relationship_longterm`（认识多久、怎么看我、我们之间、
一路走来、我们的关系…；不含「我们」「之前」这类过泛单词）命中时，`fetch_context` 强制：
`retrieve_mixed(long_term=True)`（recent=0、long/repair 各 2，词面没命中也从这两桶补足）；兜底召回不跑；
`event_log.search` 时间窗放宽到全部可用天数（`days=`，仍取 top 5）；dossier 功能启用时（默认关，本改动不打开）用空查询取最近 3 份；
并注入事实层 `2.56_relationship_span`（只一句日期事实，见 `docs/prompt-layers.md`）。相识日期由
`core/memory/relationship_span.py::first_interaction_at(uid, char_id)` 三级回退取得：事件账本 `MIN(occurred_at)`
→ `min(event_log.list_days())` → episodic 最小 `occurred_at`，全失败为 None（则不注入）。
`recall_trace` 记录 `long_term_query` 与 `relationship_span_source`（ledger / event_log / episodic / none）。`get_episodic` 工具传 `allow_strengthen=False`，
查询不再顺手给记忆加强度。`event_log.search` 的 >7 天块不再要求 `intensity>=1`，关键词命中即可入选。

**浮起阈值**：score < 0.15 的记忆过滤掉，宁可不注入也不强行关联。

**核心记忆标记**：`is_core=True` 会在格式化时标出【重要】。其写入已受 Write Envelope
写入权限保护，自动上限裁剪也会排除核心记忆；当前 `retrieve()` 排序没有额外提前核心记忆。

**召回后副作用**：
1. 被召回的记忆 `strength += 0.15`（越被想起越牢固）
2. 不写入情绪：召回不能自我强化为新的情绪证据；旧 nudge 已退役。

### 格式化：format_for_prompt()

```python
episodic_result = format_for_prompt(
    episodic_memories,
    char_name=self.character.name,
    current_emotion=mood_state.get_current(),
)
```

输出格式：
```
他脑海里浮现的片段：
- 【重要】今天，用户说最近失眠严重，他陪他聊到很晚，像是被什么东西轻轻压着
- 前几天，两人因误解吵了一架，后来又和好了（从争执到释然）
- 今天，用户在吃西瓜（这件事已经结束了）
```

若调用方显式格式化 resolved 记忆，会追加“这件事已经结束了”，避免模型将其当作进行时追问。

### 衰减：decay_all()

每日衰减，由调度器触发（对 owner 的所有已注册角色桶逐个衰减，`decay_all(uid, char_id=)`）。核心记忆不衰减。

统一基础衰减率 0.03，**不再按情绪区分**。只按「距上次衰减的天数」衰减：每条记录 `last_decay_at`
（新写入时缺省，首次遇到时只初始化不衰减），避免旧实现用「创建至今天数」反复复利。

召回次数越多，衰减越慢（`recall_factor = max(0.3, 1.0 - retrieval×0.1)`）。

### fallback 召回：retrieve_fallback()

**工单 S1：fallback 不看 query，仅限主动回忆。** `fetch_context(query_free_fallback=False)` 为默认（普通聊天不调用，
recall_trace `episodic_fallback_mode=disabled_for_chat`）；调度器主动开口传 `True`（`used` / `empty`）。其余取值：
`skipped_low_info` / `skipped_long_term`。保留的「有意图依据」补位：`retrieve_mixed(long_term=True)` 的 `long_term_fill`
（query 命中 `relationship_longterm`）与时间窗兜底（query 含时间意图）；episodic 命中 trace 带 `sim` 与
`match: keyword|semantic|time|long_term_fill`。`recall.semantic_min_similarity`（默认 0.0）可过滤低相似纯语义候选。

当主召回没有可注入结果时，（仅主动回忆路径）prompt_builder 会尝试注入一条兜底记忆。**M4 起改为从 long / repair 桶取，
不再取「近 7 天高强度」**（那会让刚吵完的冲突几乎每轮都中）：

- long 桶：`occurred_at`（缺失回退 `timestamp`）超过 30 天的非核心记忆；repair 桶：`outcome in (repaired, clarified)`
- `strength >= 0.3`（只挡噪声）；与最近 short_term 内容不相似
- **核心记忆（`is_core=True`）完全不参与 fallback**，只经关键词主召回浮现（P0-4）
- score = `strength × max(0.5, 1 / (age_days + 1))`，仅用于排序

日志中的 `selected` 是 `score >= 0.4` 的统计计数，不是实际过滤阈值。

### 调试埋点

| 日志 key | 记录内容 |
|---|---|
| `episodic_strength_init` | 每次写入时的最终 strength（LLM初值+规则校正+clamp后） |
| `episodic_fallback` | fallback 召回时的候选池大小、score 分布（min/max）、score≥0.4的统计个数 |

**fallback 调优参考**：先看 `strength >= 0.6` 是否导致候选池过窄，再看 score 分布是否需要调整排序公式。日志的 selected/pool 目前只是观测指标。

---

