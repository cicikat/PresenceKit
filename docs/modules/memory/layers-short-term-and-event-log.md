<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 635–819 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 记忆层一览

| 记忆类型 | 文件（S6 新路径） | 更新时机 | prompt 位置 |
|---|---|---|---|
| 短期历史 | `data/runtime/memory/{char_id}/{uid}/history.json` | 每轮实时写 | 层9 |
| 事件流水账 | `data/runtime/memory/{char_id}/{uid}/event_log/{date}.md` | 每轮实时写 | 层6b（搜索后） |
| 中期记忆 | `data/runtime/memory/{char_id}/{uid}/mid_term.json` | 每轮慢队列压缩 | `mid_term` |
| 情景记忆 | `data/runtime/memory/{char_id}/{uid}/episodic.json` | mid_term 显著情绪 eager 晋升，或 sweep 老化晋升 | 层6c |
| 用户稳定行为模式 | `data/runtime/memory/{char_id}/{uid}/identity.yaml` | fixation pipeline 达阈值后固化更新 | 层6a |
| 情绪状态 | `data/runtime/characters/{char_id}/inner/mood_state.json` | 每轮 run_deferred_effects（send 后异步）/ 工具触发 / 深夜调度（capture_critical） | 层1内嵌软提示 |
| 用户隐性状态（Phase 6） | `data/runtime/memory/{char_id}/{uid}/hidden_state.json` | Reality-side integrator + WriteEnvelope；调度器 decay/consolidate tick；Dream exit afterglow 已接线（Phase 6：`wire_afterglow_from_summary()`） | Dream D4.5 tag-gated bucket 只读快照（body_intimate / physical_closeness；不含 float） |
| Afterglow 残差（Phase 6/7） | `data/runtime/memory/{char_id}/{uid}/afterglow_residue.json` | Dream exit 时 `wire_afterglow_from_summary()` 写入（`core/dream/dream_exit_afterglow.py`）；8h TTL | Phase 6 数值层：由 `integrate_afterglow_and_save()` 消费后影响 sensitivity.current / embodied_ease；Reality 文本层先由 summary 提供 0–5h 的 `6f_dream_afterglow`，随后由 residue 提供至 8h 的 `dream_afterglow_soft_hint`；两层互斥、只读、非现实事实；Dream 无直接写权限 |
| 梦境预构种子 | `data/runtime/memory/{char_id}/{uid}/dream_seed.json` | Dream Seed activity close 后写入；12h TTL；下一次入梦一次性消费 | 仅拼入 Dream `context_snapshot.entry_reason`，不进入 Reality prompt / 主记忆链 |
| episodic 淘汰归档（时期摘要，已退役） | `data/runtime/memory/{char_id}/{uid}/memory_digest.md` | **不再写入**——Brief 80 §3 起，episodic 淘汰批次改走 storyline_inbox；存量文件原地只读保留，`GET /memory/digest/{user_id}` 仍可读 | 不注入 prompt |
| storyline 叙事弧（Brief 80） | `data/runtime/memory/{char_id}/{uid}/storyline.json` | `storyline_weekly` 调度器周频（7d）聚合：episodic 新增条目 + `storyline_inbox.json`（episodic 淘汰批次暂存）+ 过滤后的 event_log，LLM 产出 ops，经 `core/memory/storyline.py` 的 append-only 写 API（`open_arc`/`append_node`/`set_arc_status`）落盘 | 层 `6h_storyline`（tagged，relevance 门控，非常态） |

> **当前 v1 写布局**：per-user 主链统一写入 `get_paths().user_memory_root()`，即
> `data/runtime/memory/{char_id}/{uid}/`。event_log 的 uid-only 兼容读不再走通用
> `for_read(new, old)`（该 helper 会把旧树交给任意新路径缺失的角色），而是由
> `may_read_legacy_event_log()` 按冻结历史默认角色授权后的 union。其余主记忆
> loader 已直接读新路径。

> **character_growth 已整体删除（Brief 35）**：
> `core/memory/character_growth.py` 模块与 `get_growth` 工具已于 Brief 35 一并删除——
> grep 确认 `character_growth.load()` 唯一读者就是 `get_growth` 工具本身，零其他读者。
> 当前长期认知写链是 `consolidate_to_identity`（→ `identity.yaml`）和 `trait_tracker_update` slow_queue task，
> 与本次删除无关（该写链早在 R8-E2 就已完全接管）。
> 磁盘上历史遗留的 `data/runtime/characters/{char_id}/character_growth/角色_{uid}.md` 文件
> 不会被自动清理，也不再被任何工具读取；`core/data_paths.py::DataPaths.character_growth()`
> 与 `core/memory/path_resolver.py` 的 `LEGACY_ARTIFACTS` 只读路径解析为审计/迁移脚本
> （`scripts/migrate_data_v1.py`）保留，**不要**在新代码里以此为由重新引入读写调用。

---

## 一、短期历史（short_term）

**文件**：`core/memory/short_term.py`

**存什么**：短期对话历史，不含工具结果。每条 entry 保留 OpenAI 兼容 `role`
以及真实发言人 `speaker_id`（owner 或 char_id）；单聊仍自然表现为 user/assistant 交替。磁盘保留上限优先读
`memory.short_term_disk_rounds`，没有则回退 `memory.short_term_rounds`。

**读写**：
- 写：`capture_critical`（send 前的关键段）内，每轮 `short_term.append()`
- 读：`fetch_context` 里 `short_term.load_for_prompt()`，按 prompt 预算选择后传入层9

### prompt 选择策略（load_for_prompt）

当历史组数不超过 `memory.short_term_rounds` 时全部注入；超过时不是简单截尾：

- 先按 `_turn_id` 把同一轮所有发言人绑成 turn-group，旧数据回退到相邻 user+assistant 分组
- 固定保留最近 `NEAR_K=5` 组，保障近场连续性
- 更早的组按长度、实体、问句、数字/日期、tag 命中、情绪 tag 打分，择优补足预算
- `_ready_signal_bonus()` 目前固定 0，预留给未来按 turn_id join mid_term/episodic 就绪状态
- debug logger：`short_term_weight` 会记录每组分数和 selected 状态

### Reality 输出出口闸（scrub_reality_output_text）

`core/reality_output_scrubber.py` — 现实 Chat 的统一出口清洗器，作用于所有出口：
- `capture_turn` 写 short_term 前 + 写 event_log 前（不再保留原始动作描写）
- `turn_sink.record_assistant_turn` 的 memory_text 传 capture_critical 前
- `_fanout` 向所有通道（含 desktop channel_message）发送前
- `admin/routers/chat.py` 的 HTTP 响应 reply 字段返回前
- `main.py` QQ 段落发送前

**清洗规则**（逐行，代码块豁免）：整行 `（…）`/`(…)` 删；整行 `*…*`/`_…_`/`> …` 删；以
他/她/动作/沉默/停顿/视线/目光/呼吸/微微/缓缓/轻轻/慢慢 开头的行删；含 抬起/低头/靠近/
尾巴/扫过/看你一眼/守着/趴/蹭/贴近/伸手/垂眸/眯眼/摸/抱(非抱歉/抱怨/抱负) 的行删。

**Segment 路径**：有 segments 时只保留 `"type": "say"` 文本，再走行级过滤。

清洗后为空 → 返回 `None`：写 short_term/event_log 时跳过该行；返回给前端时 fallback `"我在。"`。

**Dream 隔离**：`dream_pipeline.py` 永不调用此模块。Dream 的 do/feel/env/segment 渲染协议完全不受影响。

---

### 风格脱敏（_sanitize_assistant_message）

读取 history 时，对过长的 assistant 回复做脱敏处理，防止角色扮演格式自反馈导致塌缩。注意：当前实现是在 `short_term.load()` 返回前清洗内存中的内容，磁盘上的原始 history 不会被改写。

- 总长度 ≤ 80 字：原样保留
- 超过 80 字：`()` / `（）` 中 ≤8 字的短动作保留，>8 字的长动作删除
- 删除后为空（说明全是动作描写）：截断到80字加省略号
- 继续做第三人称叙事腔过滤：明显以"他/她"叙述自己、"不是……而是……"等句式会被句子级剥离

目的：LLM 在 history 里反复看到自己的动作描写，会强化这种输出格式，长期导致回复越来越"话剧化"。脱敏后 history 里只保留台词，打断自反馈链路。

###  加权裁剪（load_for_prompt）
short_term 注入 prompt 时不再固定取最近 N 轮，而是双区保留：近场无条件全留，远场按信息密度择优。
为什么不是简单 top-K：short_term 有两个职责——对话连续性缓冲（最近几轮无论信息量都得在，否则模型丢话头）与"知道当时大概说过什么"（远场可按密度取舍）。纯 top-K 会裁掉"嗯""好"这类低信息但承上启下的最近轮，破坏连续性。故分区处理。
两个独立常量，别混：

short_term_rounds（默认 20）= 注入预算，喂给 prompt 多少 turn-group。
short_term_disk_rounds（默认 50）= 磁盘保留，append() 写时 trim 上限。
磁盘存得多、注入按预算加权选子集。改其一不影响其二。

裁剪单位是 turn-group，不是 entry。按 _turn_id 分组：单聊正常对 = 同 id 的 {owner, char_id}；多人 turn 可包含同 id 的 {owner, char_a, char_b...}；触发消息（他主动发话）= 单条 {assistant}，是正常分支不是特例；legacy 无 _turn_id 的行退回按 role 序列贪心配对。整组增删，绝不拆出孤儿发言。同一 _turn_id 非相邻重复出现会记 warning 再按相邻兜底，不静默合并。
流程（load_for_prompt）：load()（已 sanitize）→ **入口剔除 `_source=="trigger_stub"` 条目** → _group_turns → 近场最后 NEAR_K(=5) 组无条件保留 → 远场逐组 _score_turn_group 打分、按总分降序填满剩余预算 → 选中集按原始时间顺序重排 flatten。len(groups) <= budget 时走快路径原样返回。trigger_stub（系统触发锚点，内容含内部 trigger_name 明文如 `[触发: sensor_aware]`）此前仅靠 _score_turn_group 评 0 分淘汰，但近场无条件保留与 ≤budget 快路径都绕过打分，导致触发器名被当成用户消息投影进 prompt、被 LLM 复述泄露；故在 load_for_prompt 入口统一过滤（覆盖三条路径），prompt_builder 层 9 另加防御性跳过。磁盘上的 stub 仍保留供血缘，get_history 不受影响。权重必须算在 sanitize 之后，否则话剧腔长动作描写会因"长度长"反得高分——这一步顺带淘汰话剧腔轮次，不用单独写规则。
打分信号（全部命名常量 + 独立打分函数，可解释，无魔数）：长度、具体名词/实体（结构化后缀类别 + 大写串，不枚举具体专名）、问句、数字/日期、tag_rules 命中、情绪（复用 get_tags 的 emotion.* 命中，不自建情绪词表）、assistant 发言人多样性。emotion.* 命中有意双算（既进 tag 分又进 emotion 分，情绪轮次双重重要），故单组总分 clamp 到 TURN_SCORE_CAP(=5.0) 防多信号叠加碾压；clamp 只截 total，parts 分项保真供观测。
调试：每组打一行 [short_term_weight] debug 日志（uid / turn_id / total / 分项 parts / selected），对齐 [layer_size]。
B 档钩子（v1 关闭）：_ready_signal_bonus(turn_id) 当前返回 0。将来按 _turn_id join 已就绪的 mid_term/episodic 信号补分——join 键现成：mid_term.source_turn_id == short_term._turn_id 同格式。低信息但高情感的轮次（吵架/哄睡/撒娇）当前可能被裁，B 档接 episodic strength（对"吵架/哭/和好"有加权）正好捞回。
已知边界 / 技术债：

短促情绪爆发（如孤立的"不要！"）信息密度低、可能被远场裁掉。单条丢弃通常无害（前后高分轮承接语境）；危险场景是整段全低信息情绪轮，留给 B 档。
触发消息被高权重保留 → 可能更易被 episodic 召回 → 再加强（回忆永动机风险）。v1 不给触发消息权重地板，观察后决定。
断层标记（跳过远场中间轮后插占位提示）：v1 永不插，观察实测是否出戏再加；若加必须用 system 角色，不能用 user/assistant 内容（会被当叙事腔模仿）。
clamp 单测是弱断言（未验真截顶）；ShortTermMemory.append 类封装吞掉模块级 bool 返回（实际返回 None）。碰 short_term 时顺手修。

关联：last_mentioned 召回（另线）将来可从"按时间排序"升级为"按信息密度排序"，可直接复用本节 _score_turn_group，届时无需在 short_term 侧预留接口。

---

## 二、事件流水账（event_log）

**文件**：`core/memory/event_log.py`

**存什么**：每轮对话的完整记录，按天分文件，保留 30 天。assistant 行额外带 `emotion` 字段。
写入前会移除 `<say>` 等展示标签，event_log 保存纯文本。

**写入顺序**（Brief 37 之后，注意有先后）：
1. `capture_critical`（send 前的关键段，只做毫秒级本地落盘）直接调用
   `fixation_pipeline.capture_turn(uid, ..., emotion="neutral", char_id=_active_character_id)`——
   此处没有额外情绪模型调用，`emotion` 传的是占位值 `"neutral"`，事后不会
   回写修正。这是有意的取舍：event_log 的 `emotion` 字段只是标注，不参与任何下游
   判断（mid_term eager reflect 消费的是 `run_deferred_effects` 里源回合明确表达的
   emotion，不读这份占位值）。写入规则按 envelope 区分：
   - **用户对话**（`stamp_user_chat()`）：写 short_term user + assistant 两行，写 event_log user + assistant 两行（assistant 行含 emotion，所有行含 turn_id）。
   - **调度器触发器**（`stamp_trigger()`）：**不写 short_term**（trigger 不是用户说过的话，不得进入 history/prompt 上下文）；写 event_log assistant 行；另外追加 `trigger_audit_log` 一条（metadata + SHA256[:16] reply hash，不含完整回复文本）至 `data/event_log/{uid}/trigger_audit.jsonl`。
   - `envelope.can_write_memory=False`（默认 WriteEnvelope）：所有写入均跳过，用于无副作用 dry-run。
   - `char_id` 由 `capture_critical` 显式传入，决定写入哪个角色桶。
2. send（channel fanout）完成后，`run_deferred_effects` 才异步提交源回合表达
   提交明确表达与事件认知评价；认知评价不进入 mid_term 或 event_log，原明确表达仍供旧整合策略使用。

**写入格式（P1-1 speaker 字段化）**：每个对话块的各行之后加说话人元行：
- 用户行：`> speaker:user [turn_id:{turn_id}]`（turn_id 可选，speaker:user 恒写）
- 助手行：`> emotion:{emotion} intensity:{n} speaker:assistant [turn_id:{turn_id}] [trigger:{name}]`

**搜索**：`event_log.search(user_id, content, llm_client)` 异步执行，返回按行排列的第三人称事实卡。每张卡带明确的说话人归属和粗粒度时间标签，格式如下：

`search()` / `get_recent_days()` 均接受可选 `since_ts` / `until_ts`（Brief 48，查询侧
时间意图，`pipeline.context.fetch()` 解析出时间范围时透传）：非 None 时 `get_recent_days`
不再看 `days` 参数，只扫 `[since_ts, until_ts)` 范围内的日文件，顺带省 IO；块内容过滤/
评分逻辑不变。

```
（今天）她提到：最近睡不好
（前几天）叶瑄当时说：你要注意休息
```

**搜索评分**：
```
decay = 1 / (days_ago + 1)
score = intensity * decay + relevance
```

- 7 天外且 intensity < 1 的块直接跳过。
- 每行**按说话人单独成卡**（P0-1/P1-1），不跨说话人拼接、不截断在词中间。
  - **新格式 block**（含 `speaker:` 元字段）：按段归属——先收集正文行，遇到 `> speaker:X` 时将该段正文归属给 X；`>` 行全部跳过，不进召回正文。
  - **旧格式 block**（无 speaker 元行）：回退前缀匹配（P0-1 行为），跳过所有 `>` 行。
- 60 字以上按句末标点截断；无标点时加"…"。
- 时间粗粒度：今天 / 昨天 / 前几天 / 约N天前。
- 最多取前 5 张卡，`MIN_SCORE = 0.6`，低于阈值不注入。

**投毒防护（P0-2）**：assistant 回复写入 short_term/event_log 前，`reality_output_scrubber` 会删除以说话人标签开头的整行（如 `用户：…` / `叶瑄：…`），防止模型自写对白落库后被 search 误认为用户发言。

`get_highlights(user_id, days, max_lines, *, char_id=)` 是独立函数，
从该角色最近 N 天日志里提取有情感词的用户发言，供调度器碎碎念触发时参考，不走搜索路径。
`char_id` 必填语义与 `get_recent_days` 相同；uid-only 旧树仅冻结历史默认角色可并入。

**过期前抢救（Brief 46 §2）**：按天日文件超过 `day_archive_days`（默认 30 天）会被
`cleanup_event_log()` gzip 归档、退出 30 天搜索窗口——里面可能仍夹带"计划/承诺/生活
变化"这类低情绪但持久的信息，只靠 mid_term eager（sad/angry/happy）和 episodic_sweep
两条晋升路会漏掉。调度器 `event_log_salvage`（`core/scheduler/triggers/event_log_salvage.py`，
冷却 24h）在归档前的 age∈[27,29] 天窗口扫描尚未抢救的日文件，每文件一次 LLM 调用提取
"仍然为真的持久事实"（排除一次性事件/情绪表达），产出走下方 important_facts 冲突裁决
入口（`_apply_important_facts_ops`，op=add/update/noop）——不新建存储，已被 profile
覆盖的同义信息会被 noop 掉。每次调度 tick 最多处理 3 个到期文件（跨全部角色/用户合计，
防积压时一次打爆 LLM 配额）；已处理日期记 `fixation_state.json` 的 `salvaged_dates`
（滚动保留 60 个）。

**legacy 用途**：`character_growth.update()` 已于 R8-E2 删除；模块与 `get_growth` 工具本体已于 Brief 35 整体删除。

---

