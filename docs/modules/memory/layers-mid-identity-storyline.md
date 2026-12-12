<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1112–1352 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 三点五、中期记忆（mid_term）

**文件**：`core/memory/mid_term.py`
**存储**：`data/runtime/memory/{char_id}/{uid}/mid_term.json`

### 定位

填补短期历史（20轮）和情景记忆（跨天）之间的空白。
记录当天/近12小时内的对话摘要，过期自动失效。

### 数据结构

文件根对象：`{"events": [...]}`。
每条事件字段：
- `ts`：写入时的 unix 时间戳（recorded_at；过期判定动态算 `now - ts > 12h`）
- `occurred_at`：**事件真实发生时刻**（P1-2）；优先由真实入站的 source_at 传递给异步任务，旧任务尝试从 turn_id 解析，旧记录缺字段再回退 ts。不能用队列消费日替换已知入站日。`reflect_to_episodic` 读此字段填充 episodic.occurred_at，不再末端解析。
- `summary`：LLM 压缩或 fallback 兜底产出的一句话摘要
- `tags`：`tag_rules.get_tags(content)` 命中的标签列表，未命中为空
- `mid_id`：形如 `mt_{uid}_{ts_ms}`，由 `fixation_pipeline.summarize_to_midterm` 写入（旧数据缺失按 None 处理）
- `source_turn_id`：来源 turn_id，形如 `{uid}_{ts_ms}`（旧数据缺失按 None 处理）
- `source`：可选来源标签；Stage 投影使用 `group:{group_id}`
- `memory_strength`：可选投影强度系数；普通私聊默认 `1.0`，群聊默认 `0.7`
- `promoted_to_episodic_id`：已晋升时填入对应 ep_id，否则为 None

上限：`MAX_EVENTS = 20`，过期阈值 `EXPIRE_SECONDS = 12 * 3600`。
追加前会先按 `ts` 过滤过期事件、再截断到 `MAX_EVENTS - 1`，最后 append 新事件。

### 写入

`run_deferred_effects`（send 后异步段）将 `summarize_to_midterm` 入慢队列，payload 中携带 `char_id`（入队时的角色快照），
handler 内调 `llm_client.summarize_turn()` 压缩本轮对话并写入对应角色桶。
payload 缺 `char_id` 时（DLQ 旧任务兼容）WARN fallback yexuan，不静默。
LLM 异常时降级 warning，不阻塞主流程。

`summarize_turn` 内部：当 `len(user_msg) + len(reply) < 8`（合计字数）才走 `_rule_fallback`，
否则一律调 LLM 压缩。fallback 也会同时利用 `user_msg` 和 `reply`，产出
"用户：xxx；他：yyy" 形式，避免把用户原话直接写成"摘要"。
（早期版本只看 user_msg < 10 字，并且 fallback 完全忽略 reply，
导致角色扮演里的短动作描写被当成 summary 写入，等于无效记忆，已修复。）

**trigger 轮种子隔离（Brief 97）**：`summarize_to_midterm(trigger_name=...)` 非空时，
`is_trigger_turn=True` 一路透传到 `summarize_turn()` / `_rule_fallback()`：user_msg 此时
是 scheduler/sensor 的种子旁白，不是真实用户发言，改用专门的系统 prompt +
消息框定（"场景旁白（非用户发言，不代表已发生的事）:..."），阻止旁白被当成"已发生
的事"概括进 mid_term。此前的泄漏路径是 `run_deferred_effects` 把 `content`（即触发器的
括号旁白文本）原样当 `user_content` 塞进 `summarize_to_midterm` payload，
旧版压缩 prompt 又要求"主语用「用户」，只描述发生了什么"，两者叠加后
LLM 会把旁白编成"已发生的事"（冷启动首轮典型产出："她收到日记分析提醒并回复了
近况"）。`reflect_to_episodic` 早已用 `is_trigger_turn` 过滤 trigger 轮不铸造 episodic
（P0 trigger boundary），但 mid_term 本身此前没有同等隔离。

**归属分开（M3）**：非 trigger 轮的压缩 prompt 改为「用户：说了/做了什么；{角色名}：回应了什么」，总长 ≤40 字，
角色名经 `get_char_name(char_id)` 插值；不再强制主语为「用户」，避免角色的回应和结论被归到用户头上。

### 注入

prompt 层位于 `6c_episodic` 和 `6d_diary` 之间，参数名 `mid_term_context`。
裁剪时优先级低于 `6c_episodic`，高于 `6d_diary`。

### 格式化：format_for_prompt()

三时间桶渲染（与 `mid_term.py` 实际代码一致）：
- < 1 小时 → "刚才"
- 1-4 小时 → "几小时前"
- 4-12 小时 → "早些时候"

只有一个桶有内容时直接输出 `{label}：{summary、…}`，多个桶时前面加
"过去 12 小时：" 总标题，按"早→近"顺序拼接。

## 四、用户稳定行为模式（user_identity）

**文件**：`core/memory/user_identity.py`
**存储**：`data/runtime/memory/{char_id}/{uid}/identity.yaml`

### 定位

`user_identity` 是当前长期模式层的主出口，描述用户跨多轮反复出现的稳定行为模式。
它按用户存储，不按角色存储；prompt 层 `6a_user_identity` 会注入 confidence >= 0.5 的维度。

### 8 个维度

| key | 含义 |
|---|---|
| `trust_pattern` | 信任建立模式 |
| `emotion_expression` | 情绪表达方式 |
| `help_seeking` | 求助风格 |
| `stress_response` | 压力反应模式 |
| `intimacy_comfort` | 亲密舒适度 |
| `sleep_pattern` | 作息模式 |
| `topic_preference` | 话题偏好 |
| `self_relation` | 自我关系 |

每个维度字段：
- `text`：第三人称"她"开头的短句
- `confidence`：0-1，把握度
- `evidence_count`：证据覆盖的**不同自然日数**（M3：由代码按所引 episode 的日期计算，同一天多条只算 1；`evidence_days` 记录日期，沿用旧 text 时累计并集）
- `last_updated`：更新时间
- `counter_evidence_count` / `last_conflict_at`：冲突证据兼容字段，缺失时读取层补默认值

### 更新机制

当前阈值满足时，`reflect_to_episodic()` 在 uid_lock 外入队：

```
capture_turn → summarize_to_midterm → reflect_to_episodic → consolidate_to_identity
```

整条 slow_queue 链路均携带 `char_id`（入队时的角色快照），确保即使用户在任务执行前切换角色，写入也只落入对应角色桶。每个 handler 读取 payload 中的 `char_id`；缺失时 WARN fallback yexuan（DLQ 兼容层）。

`consolidate_to_identity` 会读取旧 identity、未固化 episodic、user_profile，让 LLM 只固化跨多条
episode 反复出现的模式。**输入只给每条 episode 的编号 + 日期 + `user_said`（用户明确说过的话）**，不再给
`char_reading` / `narrative_summary`（角色解读不当事实证据；旧 episode 无 `user_said` 时退回 `raw_facts`）；
`voice_low_confidence`（A3 的语音低置信标记，缺失按非语音）的 episode 不参与证据。LLM 输出每个维度的
`evidence_episodes`（所依据的编号），证据数由代码按这些 episode 覆盖的不同自然日计算，不采信模型自报的 `evidence_count`。它写入 YAML 前会备份旧文件为 `.yaml.bak`，写完后标记对应 episodic 的
`consolidated_at`，并重置 `fixation_state` 计数器。

---

## 四点五、角色认知（character_growth）——已于 Brief 35 删除

`core/memory/character_growth.py` 模块与 `get_growth` 工具已于 Brief 35 一并删除：
grep 确认 `character_growth.load()`（模块内唯一读接口）的唯一读者就是 `get_growth` 工具本身，
无其他调用方，按引用计数原则整体退役。

写入链早在 R8-E2 就已迁移完毕，与本次删除无关：
```
trait_state 写入   → trait_tracker_update slow_queue task（R8-B）
user identity 写入 → consolidate_to_identity（fixation_pipeline）
```

磁盘上历史遗留的 `data/runtime/characters/{char_id}/character_growth/角色_{uid}.md`
（及 `.fingerprint.txt` / `.felt.md` 派生文件）不会被自动清理，也不再被任何工具读取。
`core/data_paths.py::DataPaths.character_growth()` 与 `core/memory/path_resolver.py` 的
`LEGACY_ARTIFACTS` 只读路径解析为审计/迁移脚本（`scripts/migrate_data_v1.py`）保留，
不要以此为由重新引入读写调用。

---

### trait_tracker 联动

文件：`core/memory/trait_tracker.py`

trait 统计逻辑（R8-B 起）由独立的 `trait_tracker_update` slow_queue task 承接：每个 `can_write_memory=True` 的有效 assistant turn 后入队，handler 直接写入 `data/runtime/characters/{char_id}/inner/trait_state.json`。统计最近40条对话里各性格特质的关键词命中次数，维护最近5次的滑动窗口，累计命中≤2次的特质标记为 `underrepresented`。

legacy `character_growth.update()` 内的 trait 写路径已于 R8-E2 随函数删除一并消除；
`character_growth` 模块本体已于 Brief 35 整体删除。

author_note_rotator 每次选 note 时读取此文件，命中 underrepresented 特质的 note 权重×2，让他近期较少展现的性格侧面更容易出现。

**维护要点**：`get_paths().yexuan_traits(char_id=...)` 读取的 traits 与
`get_paths().author_notes_pool(char_id=...)` 读取的 note，其 trait `id` / `trait_ids` 必须精确一致，
否则权重翻倍会静默失效。当前主路径为 `userdata/characters/authored/{char_id}/`；仅旧安装会回退
`content/characters/` 或更早的兼容种子。

---

## 四点六、storyline 叙事弧层（Brief 80）

**文件**：`core/memory/storyline.py`（存储+写API）、`core/scheduler/triggers/storyline_weekly.py`（聚合）
**存储**：`data/runtime/memory/{char_id}/{uid}/storyline.json`（弧线）+ `storyline_inbox.json`（待聚合暂存）+ `storyline_archive.md`（超限淘汰归档）

### 定位

`user_identity` 回答"他是个什么样的人"（跨情景反复出现、无特定时间跨度的稳定属性）；
storyline 回答"他在经历什么弧线"（有时间跨度的叙事：职业方向转变、一个项目的推进、
一段持续的情绪历程）。两层类型互斥，写入路由层各自的 prompt 显式排除对方的内容类型
（见 §三.3 00d 备忘的类型隔离设计）——`consolidate_to_identity` 的
system prompt 第 10 条规则、storyline 聚合 prompt 的开头都各自声明了这条边界。

### 数据结构

```json
{
  "version": 1,
  "meta": {"last_aggregated_at": 0.0, "event_log_cursor": "YYYY-MM-DD"},
  "arcs": [
    {
      "arc_id": "arc_xxxxxxxx", "title": "≤20字", "status": "active|dormant|closed",
      "tags": ["topic.learning"],
      "nodes": [{"node_id": "n_xxxxxxxx", "ts": 0.0, "span": [0.0, 0.0], "summary": "≤80字", "source_ids": []}],
      "created_at": 0.0, "updated_at": 0.0
    }
  ]
}
```

**append-only 硬约束（00d 裁决 1：增量式 + 旧节点只读只追加）**：公开写 API 只有
`open_arc()` / `append_node()` / `set_arc_status()`——不存在修改既有 node 的公开路径。
`append_node` 拒绝 ts 早于该 arc 最后一个 node（防伪造历史）、拒绝重复 node_id、
达 `MAX_NODES_PER_ARC`（40）后拒绝写入。总 arcs 超过 `MAX_TOTAL_ARCS`（24）时淘汰最旧的
closed arc 整条追加进 `storyline_archive.md` 再移除；`MAX_ACTIVE_ARCS`（8）是软上限，
由聚合 prompt 感知并自行收敛（关闭旧弧线），不做代码强制淘汰。

### 聚合：storyline_weekly（周频，挂 scheduler，不挂慢队列）

00d 备忘 §三.2 的判断：slow_queue 是逐轮驱动链（capture_turn → mid_term → episodic →
identity），周频节奏在这条链上没有触发器；正确落点是 scheduler trigger，照
`hidden_state_decay._check_hidden_state_consolidate` 的 7 天冷却模式。

每次运行一次 LLM 调用，输入三路：
1. 上次聚合后新增的 episodic 条目（含已被 identity 固化的——两层互不排斥）；
2. `storyline_inbox.json` 的 episodic 淘汰批次碎片（见下）；
3. `event_log` 自 `meta.event_log_cursor` 以来的日文件，跳过 meta 含 `source:` 非空的块
   （Brief 79 标记，复用 `event_log_salvage._filter_salvageable_text` 的过滤写法）。

LLM 输出 `[{op: "open_arc"|"append_node"|"set_status", ...}]` 操作列表，代码逐条经
写 API 落盘——LLM 不直接产出全量文件，防止重写旧节点。消息结构为 `[system(规则+已有弧线), user(本批素材)]`，
`char_id` 显式传入，`max_tokens_override=3000`；prompt 说明「一段争执和后来的和好/澄清应作为同一弧线的前后节点」（叙事结构，非行为约束）。

**分批与提交**：素材（episodic + inbox 按时间，再接 event_log 块）每批 ≤40 条、≤12000 字，逐批调用 LLM、
逐批 `commit_batch`；非末批不动 `last_aggregated_at` 与 event_log cursor（已消费素材靠 `consumed_material_ids` 回执去重），
末批才推进。**逐 op 校验**：批内非法 op 丢弃并计数（`meta.aggregation.rejected_ops` / `rejected_codes`），合法 op 照常提交。

**失败重试**：LLM 输出不合法/校验/写盘失败时不动 cursor、**不消耗 7 天冷却**（`_mark` 仅在无失败时于本轮末尾执行），
`record_failure` 累加 `consecutive_failures` 并按 6h→12h→24h 写 `next_retry_at`，窗口内该 uid 跳过；连续 3 次失败写一条 WARNING；
成功提交清零。无新素材（无新 episodic、无 inbox、
无新 event_log 内容）时不调用 LLM，直接 no-op。

### memory_digest 归并退役（00d 裁决 2）

原 `digest_evicted_episodes`（Brief 46 §1，episodic 淘汰批次即时 LLM 压缩写
`memory_digest.md`）已删除。episodic 淘汰批次现在只做一件事：`handler_storyline_evicted_input`
把 `{id, summary, ts, strength}` 追加进 `storyline_inbox.json`（滚动保留 200 条），
等 `storyline_weekly` 统一消费+清空，省一路即时 LLM 调用。存量 `memory_digest.md` 文件
原地只读保留，`GET /memory/digest/{user_id}` 仍可读，但不会再有新内容写入。

### 注入：层 `6h_storyline`（tagged，relevance 门控，非常态）

同 dream 印象 / watch / growth_self 的 tagged 惯例：只在本轮 `_tags` 与某条
active/dormant 弧线的 `tags` 有交集时才注入交集最多的那一条（title + 最近 ≤3 个 node
summary，≤300 字），backchannel 低信息轮跳过（`recall_gate.is_low_information()`）。
`_drop_priority=65`，介于 `mid_term`(40) 与 `episodic`(70) 之间。

### 观测端点

`GET /memory/storyline/{user_id}?char_id=`（只读，`memory.read` scope）：返回 arcs 概要
（id/title/status/tags/node 数/updated_at）+ meta + inbox 条数（`inbox_count` / `pending_inbox`）。
meta 另含 `consecutive_failures`、`rejected_ops`、`next_retry_at`（及 `aggregation` 全量）。

---

