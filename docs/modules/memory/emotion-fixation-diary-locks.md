<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1353–1540 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 情绪、表达与认知重评（2026-10-25）

当前合同见 [affective-engine.md](affective-engine.md)。沿用 char-only 的 mood_state 路径，schema_version=3：外层字段保留有来源、最多30分钟的明确表达；affect_events 保存有界的混合感受、可修正评价及证据引用，affect 为只读时间投影。旧v2只迁移表达，不倒推内心。

发送后先提交明确表达，再在锁外对合格真实用户对话执行一次有时限认知评价，重读来源水位后提交；不阻塞当前回复或表情。角色可以生气仍微笑；重评替换原事件贡献并保留旧解释与更正来源。新状态不写用户事实/画像/长期记忆/hidden_state。源事件撤回精确失效相关贡献，使用既有可逆级联；原始对话仍由既有事件账本保管。

prompt 分为 expression_afterglow 与 affective_state 两个低优先级可裁剪投影。没有有效信号就不注入；钟点 sleepy、工具 thinking、关键词 yandere、召回 nudge、漂移和两轮门槛不恢复。花园使用内在概括；TTS、avatar、贴纸及客户端维持明确表达。scheduler 不因隐藏的不悦自动制造打断。关闭 affective_engine 热开关恢复仅明确表达。

观测：/mood/state（state.read，省略事件正文）、/mood/events（memory.read，有界事件/更正/来源）、runtime 与 Prompt 观测；失败统计复用 runtime-signals，模型调用复用 api-calls。状态读取不写盘、不续期，不用视觉基线证明心理事实。

---

## 三点八、信息固化 pipeline（fixation_pipeline）

**文件**：`core/memory/fixation_pipeline.py`

### 当前主流向

```
capture_turn
    │ turn_id
    ▼
summarize_to_midterm
    │ mid_id  source_turn_id
    ▼
reflect_to_episodic  ←─── episodic_sweep（调度器，冷却 30min，aged > 11h）
    │ ep_id  source_mid_ids  consolidated_at=None
    ├─────────────────────────────────────────────┐
    ▼                                             ▼
consolidate_to_identity                  storyline_weekly（调度器，周频 7d，Brief 80）
    │ 更新 user_identity.yaml                │ 读同一批 episodic（含已被 identity 消费的）
    └─ 标记 episodic.consolidated_at，       │ + storyline_inbox.json（episodic 上限裁剪
       重置 fixation_state                  │   淘汰批次，见下）+ 过滤后的 event_log
                                             └─ open_arc/append_node/set_arc_status → storyline.json
```

两条出口互不排斥：同一条 episodic 既可以被 `consolidate_to_identity` 提炼进稳定属性，
也可以被 `storyline_weekly` 提炼成叙事弧节点——`identity` 回答"是什么样的人"，
`storyline` 回答"在经历什么弧线"，写入路由层（各自的 LLM prompt）显式排除对方的内容类型。
episodic 上限裁剪淘汰的条目不再走 `consolidate_to_identity`/`reflect_to_episodic` 链，
而是由 `handler_storyline_evicted_input` 暂存进 `storyline_inbox.json`，作为
`storyline_weekly` 的第二路输入（详见「四点六、storyline 叙事弧层」）。

自动阈值出口为 `consolidate_to_identity`（写 `user_identity.yaml`）。
`consolidate_to_growth` 是 pre-S5 遗留名称，从未注册 handler，R8-E1 已从当时的
`LEGACY_TASK_TYPES` 移除；`LEGACY_TASK_TYPES` frozenset 本体已于 Brief 35 随
`mid_term_append` / `episodic_compress` legacy handler 一并删除（见 §改动溯源 TD-3）。
`character_growth.md` 不再被任何工具读取——`get_growth` 工具与 `character_growth` 模块
已于 Brief 35 一并删除。

### schema 字段（新增）

**mid_term entry**（旧数据缺字段按 None 处理，不阻塞读路径）：
| 字段 | 含义 |
|---|---|
| `mid_id` | 形如 `mt_{uid}_{ts_ms}` |
| `source_turn_id` | 来源 turn_id |
| `promoted_to_episodic_id` | 已晋升时填入 ep_id，否则 None |

**episodic entry**（旧字段保留）：
| 字段 | 含义 |
|---|---|
| `source_mid_ids` | 来源 mid_id 列表 |
| `consolidated_at` | 已被 consolidate_to_identity（或 legacy growth handler）消费时填时间戳，否则 None |

**fixation_state**（`data/runtime/memory/{char_id}/{uid}/fixation_state.json`，重启不丢状态）：
| 字段 | 含义 |
|---|---|
| `last_consolidated_at` | 上次固化时间戳 |
| `episodic_since_last` | 上次固化后新增 episodic 数量 |
| `high_strength_since_last` | 其中 strength ≥ 0.6 的数量（观测用） |
| `high_strength_days` | 这些高强度 episodic 覆盖的自然日（去重，M3 触发条件 1 使用） |
| `open_emotional_run` | M2：打开中的情绪段落缓冲 |
| `strength_accumulated` | 上次固化后累积 strength 和 |
| `last_sweep_at` | 上次 sweep 时间戳 |
| `salvaged_dates` | event_log_salvage 已处理的 `YYYY-MM-DD` 列表，滚动保留 60 个（Brief 46 §2） |

### consolidate_to_identity 触发阈值（满足任一）

| 条件 | 说明 |
|---|---|
| `high_strength_days` 去重后 ≥ 3 | 高强度记忆来自 ≥3 个不同自然日（M3；一场争执拆成多条也只算一天） |
| `strength_accumulated ≥ 4.0` | 累积强度达标 |
| `距上次固化 ≥ 24h AND episodic_since_last ≥ 3` | 自然老化 |

### 可观测日志

每个 job 完成/失败后追加一行到 `data/logs/fixation.jsonl`（路径走 sandbox）：
```json
{"ts": 1748000000, "job": "reflect_to_episodic", "uid": "...", "trigger": "eager", "ep_id": "...", "duration_ms": 1200, "status": "ok"}
```

### 来源隔离（web / dream / coplay，Brief 79）

「web 与梦境来源同等隔离，不固化」（见 AGENTS.md 速查表）覆盖固化链 + event_log 两段：

- **固化链**：`handler_summarize_to_midterm` 见 payload 的 `dream_echo` / `web_echo` /
  `coplay_echo` 标记即跳过 mid_term → episodic → identity 写入。
- **event_log**：`event_log.append(source=)` / `capture_turn(source=)` 把同一次判定
  写进 meta 行（`> ... source:web|dream_echo|coplay`），`dream_echo` 由
  `core/pipeline.py` `_detect_dream_echo()` 只读判定（不消费
  `forced_impression_rounds_left`，那个计数器仍只在 `run_deferred_effects` 消费一次）。
- **event_log_salvage 抢救链**：`_split_blocks` 出的块若 meta 带非空 `source:`，
  拼 LLM 输入前整块跳过（`_filter_salvageable_text`）——否则 27 天后这些外部信息会
  绕过固化隔离，经抢救直达 `important_facts`。

**契约**：任何直接读 event_log 做聚合/固化的新代码（storyline、未来 reflection 类），
必须过滤 `source:` 非空块。`event_log.search()` / `get_recent_days()`（注入侧召回）
**不过滤**——隔离的是「固化为长期记忆」，不是「短期可见」，注入侧本来就允许引用外部信息
（如 web_recall 层）。


## 六、他日记（yexuan_inner_diary）

**触发**：调度器每日 23:00 窗口，由维护任务 `_check_inner_diary_write()` 静默生成；`daily_journal` 只是同窗的主动发言 proposer，不再写日记文件。owner 私聊可用 `backfill_diary` 在当天 23:00 后补当天、或全天补昨天；只写缺失文件，无记录不编造。生成失败且 Reality task 已终态时，同一窗口内会另开新任务继续写，不以稳定幂等键锁死当天。

**生成方式**：两次 LLM 调用，合并写入同一个 `.md` 文件

**文件格式**：
YYYY-MM-DD
今日事件

HH:MM 发生了什么（客观事实，分析器视角）
HH:MM 发生了什么

今日感受
他第一人称的心理活动和感受……

**注入方式**（prompt 层 6e，读昨天的文件）：
- 事件层：必注入，取前 200 字；文件仍写 `今日事件`，投影改成 `昨日事件`
- 感受层：命中 `emotion.down / emotion.indirect / emotion.deep / topic.relation` 时注入，取前 150 字；文件仍写 `今日感受`，投影改成 `昨日感受`；**低信息准入闸**：用户消息为 backchannel 时跳过（`suppress_emotional_recall=True`）
- 只改 prompt 投影，不改生成侧文件格式

**规则纠察**：事件层写入前跑 `check_diary_facts()`，不合规则清空事件层，感受层仍正常写入

**素材取样**（工单 F）：`_prepare_diary_work_context()` 把当天（或补写目标日）event_log 原文交给 `core/memory/event_log_sampling.py::sample_event_log_by_period()`，不再 `[-9000:]` 尾部硬截断，也不再在二次裁剪里从头部砍。
- 按（日期，时段：上午 / 下午 / 傍晚 / 夜间）切段，各段均摊预算，用不满的份额让给更大的段；段内超额保留头尾、中间换成一行省略标记。
- 预算按实际可用值算：`MAX_CONTEXT_CHARS`（12000，不变）减去 persona_hint / voice_example / mood / agent_md / 字段名的实际 JSON 序列化占用，并循环修正中文 JSON 转义膨胀；`self_agent_md` 仍只在日志取空后才被缩短或去掉。
- 取样前先过 `event_log_source.block_is_recallable`：dream / web / coplay 等隔离来源块不进日记（日记会被次日 prompt 层 6e 注入，属于「固化为长期材料」，遵守上文来源隔离契约；此前这条路径漏接）。重复的日期头只留一份，`> emotion/speaker` meta 行与角色前缀原样保留。
- `diary_backfill` 与 23:00 触发同走此函数；产物 `## 今日事件` / `## 今日感受` 结构与两段 prompt 不变。

### 用户日记上下文（diary_context，prompt 层 6d）

`core/memory/diary_context.py`：日记快照存储。原每 6 小时的调度注入（`_check_diary_inject`）已于 2026-12-10 删除（工单 G），无注入后快照自然为空，存储与 prompt 层管道保留。

**新鲜度闸**（P0.5-1）：`save()` 现在无论内容是否为空都写入文件（clear-on-empty），同时写伴随元数据 `diary_context.meta.json`（字段：`captured_at`、`latest_entry_date`）。`fetch_context` 注入时检查 `latest_entry_date` 距今是否 ≤ `diary.context_max_age_days`（默认 4 天）；无 meta 或过旧 → 不注入，旧存量文件立即停止泄漏。

**低信息准入闸**（P0.5-2）：用户消息为 backchannel 时（`core/recall_gate.is_low_information()`），`diary_context` 在注入前被清空，无论新鲜度如何。

## 七、并发保护（locks）

**文件**：`core/memory/locks.py`

per-uid 锁（`uid_lock(uid)`）：保护关键写入和慢队列 handler 中按 uid 分文件的读-改-写操作，
包括 capture_turn、mid_term、user_profile、user_identity、episodic_memory 等。
`fetch_context()` 当前不加 uid_lock，因此用户极短时间连发时仍可能读到上一轮 post_process 尚未写完的旧状态；这是已知低概率竞态，见 `docs/archive/system/known-issues.md`。

全局锁（`global_lock("mood_state")`）：保护跨 uid 共享的 mood_state 文件。

两种锁均为 asyncio.Lock，在单线程事件循环内安全。
`capture_critical`（send 前的关键段）与 `run_deferred_effects`（send 后异步的慢段，
Brief 37）各自独立获取一次 uid 锁——不再是同一把锁贯穿整轮，capture_turn 落盘完就
释放，`global_lock("mood_state")` 在 `run_deferred_effects`
里获取。单用户连发时，critical 段的排队会拖慢 send（这正是它必须"只做毫秒级本地
落盘"的原因），slow 段的排队完全在后台，不影响任何用户可见的响应延迟。

### 路径 × 保护机制对照表（Brief 34 §6，2026-07-10）

此前审计已驳回“合并 uid_lock 与
message_queue"的提案：诊断（两套串行机制=认知负债）成立，但合并的回归风险大于收益。
降级为记录：下表把"哪条路径受哪套机制保护"钉成一页纸，供后续排查竞态时查表，
不代表要统一它们。

| 机制 | 粒度 | 保护什么 | 覆盖路径 |
|---|---|---|---|
| `message_queue`（`core/message_queue.py`） | session_key（私聊=uid，群聊=group_id） | 同一会话的多条**原始消息**严格串行处理，不同会话并行 | QQ 消息入口（`main.py` 收到消息 → `message_queue.enqueue`） |
| `conversation_lock`（`core/conversation_gate.py`） | uid（不区分 char_id） | 同一用户完整一轮对话（`fetch_context → build_prompt → run_llm → record_assistant_turn`）不被并行第二轮抢跑 | QQ `handle_message` / `_reply_with_tool_result` / `_handle_group_message`；desktop `admin/routers/chat.py`；scheduler `_pipeline_send`；`perceive_event`；stage `projection.py`/`runner.py`；admin dream 路由 |
| `uid_lock`（`core/memory/locks.py`） | uid | `capture_critical`（send 前）内关键写入的读-改-写（capture_turn / profile 条件判断等）；`run_deferred_effects`（send 后异步）内 mood_state 更新的读-改-写；以及慢队列 handler 里按 uid 分文件的读-改-写 | `pipeline.effects.capture_critical` / `pipeline.effects.run_deferred_effects` 各自独立的临界区；慢队列各 handler |
| self 文件锁（256 C） | `uid+char_id` 桶 | self 用户文件的读-改-写、move 双路径校验、revision CAS | `core/character_self.py` 每桶 `threading.RLock`；不得复用 workspace 锁或只靠字符串前缀。self 内容不自动进入 identity/episodic；若误入记忆链须 `provenance_log.append()` |
| `global_lock("mood_state")`（`core/memory/locks.py`） | 全局单键 | 跨 uid 共享的 mood_state 文件（角色级，不分用户） | `run_deferred_effects` 内 mood_state.update（send 后异步，Brief 37）；源回合明确表达的余韵提交 |
| vector_store 单 worker executor（Brief 34 §2；Brief 36 收尾 episodic 一处遗留同步调用，2026-07-10） | 进程级单线程 | 同一 sqlite 向量库文件的读写不被默认线程池的多路并发撞 lock（无 WAL，rollback-journal 默认模式） | `vector_store.query_async` / `query_with_preview_async` / `upsert`（`_upsert_sync` 在 executor 内跑）；`fetch_context` 语义召回、`event_log.search` 语义相似度、`episodic_memory.retrieve` 的 X2 语义候选扩展（`fetch_context` 预取 `sem_hits` 传入，`retrieve()` 自身不再直接查库） |

**层次关系**：`message_queue` 串行化的是"消息到达顺序"，`conversation_lock` 串行化的是
"同一 uid 的完整一轮处理"，二者当前都按 uid/session 分片、职责有重叠但不是同一把锁——
这正是裁定书认定的认知负债，本表是记录，不是修复。`uid_lock`/`global_lock` 粒度更细，
只包临界区，嵌套在 `conversation_lock` 内部。vector_store executor 是本次新增的第五种
机制，保护对象是 sqlite 文件而非内存状态，与前四种锁不是同一维度，不参与嵌套关系。

