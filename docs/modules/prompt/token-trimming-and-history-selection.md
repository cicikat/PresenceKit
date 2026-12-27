<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 403–498 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## token 裁剪

PK-20 增加仅限明确启用角色的私聊 Path C 投影。它不替换原始装配、全局保险丝或持久化历史。实际发送前按完整轮、已验证证据、当前工作状态投影；服务端轮内序号只用于原有只读事件接口，不能用于写入。见 [PK-20 配额、测量与回滚](../../../cc-tasks/20261213-20-prompt-orchestration-receipt.md)。

Reality 的来源分区和只读日记／历史投影由 `core/prompt_sections.py` 渲染。`core/prompt_budget.py` 按渲染后的字符数计算预算，`core/prompt_builder.py` 负责装配和输出观测结果。离线基线可用 `python -m pytest -q -s tests/round2_p2_benchmark.py` 复跑。

### 估算方式

```python
token_estimate = sum(len(m["content"]) for m in messages)
# 字符数，不是真实 token 数
# 汉字 1字符 ≈ 0.5~0.7 token
```

为兼容既有裁剪阈值，`token_estimate` 暂仍保留这个历史字符计数语义。prompt 快照新增
`char_estimate`（明确字符数）与 `estimated_tokens`（`chars / 1.7`，与裁剪使用同一估算）。预算覆盖已组装的消息，工具定义和后续工具循环单独统计。供应商分词结果会有差异。

### 阈值

| 输入 token 估算 | 行为 |
|---|---|
| > 45,000 | warning 日志 |
| > 50,000 | 超过 85,000 字符时触发分层裁剪，目标为 48,000 token。受保护内容仍保留。 |

### _drop_priority 裁剪元数据（R4-B）

每条可裁剪消息在 `messages.append()` 时附带内部字段 `_drop_priority: int`：

- **数字越小越先丢**（lower = dropped first）。
- `None` / 未声明 = 不可裁，裁剪器不得自动删除。
- `sanitize_messages()` 会在 LLM API 出口剥离此字段，不会泄漏给供应商。
- `_DROPPABLE` 中心列表已在 R4-B 退役（`_DROPPABLE` no longer exists in production code）。

### 当前裁剪顺序

| `_drop_priority` | 层 | 说明 |
|---|---|---|
| 10 | `6f_dream_afterglow` | 梦境余韵详细层，只读非事实，与软提示互斥 |
| 10 | `dream_afterglow_soft_hint` | 梦境余韵软提示，只读非事实，最先丢 |
| 12 | `coplay_residue_soft_hint` | 陪玩结束后软提示，同 dream 软提示量级，早丢 |
| 15 | `9_anti_repeat` | 跨轮开头去同质软约束，fail-open 只读，无近期历史时不注入 |
| 20 | `6g_dream_impression` | 梦境印象回流，ambient 非事实框定，次先丢 |
| 25 | `3.9_screen_awareness` | 桌面实时感知摘要，短 TTL 辅助氛围层 |
| 30 | `6b_event_search` | 关键词 + 评分搜索结果，质量较低 |
| 35 | `web_recall` | X3 向量库 web 资料召回，外部事实非记忆，早于 mid_term 丢 |
| 40 | `mid_term` | 过去 12 小时压缩视图 |
| 45 | `coplay_recall` | game_log 摘要回忆（tag 门控命中游戏名/别名） |
| 50 | `6d_diary_context` | 用户近期日记，tag 门控注入 |
| 60 | `6e_inner_diary` | 角色昨天日记（事件层 + 感受层，同 priority 整批丢；prompt 投影把文件里的今日标题改成昨日） |
| 65 | `6h_storyline` | 叙事弧回忆，tag 门控命中时最多注入一条，质量高于中期压缩、低于精筛情景记忆 |
| 70 | `6c_episodic` | LLM 压缩 + MMR 筛选的情景记忆，高质量，靠后丢 |
| 75 | `6i_self_agent_md` | 角色自写 AGENT.md 工作习惯；低于系统安全与用户指令，晚于情景记忆、早于世界书丢 |
| 80 | `5.5_lore` | 世界书设定，最后丢 |
| 85 | `coplay_context` | 陪玩模式游戏进度/动态 + 剧透压制约束，内容很小，比 lore 更晚丢 |
| 85 | `10.9_pinned_tool_results` | 已授权、有界的历史工具快照，和同优先级层整批裁剪 |

不在裁剪表里（无 `_drop_priority`）：`6a_user_identity`、`5_profile`、`5_profile_pref`、`5.1_user_facts`、`9_history`、`11_author_note`、`11.5_post_history`、`10.5_action_trace`（够小且时效性强，不参与裁剪）、`10.6_hardware_jobs`（当前设备状态事实，不参与裁剪）、`anti_collapse_hint`（触发时才存在，内容是纠偏软提示，裁掉即失去纠偏效果，够小不参与裁剪）等核心层。

### 裁剪算法

1. 收集所有 `_drop_priority is not None` 的消息，按 priority 升序排列，同 priority 按原始顺序（稳定排序）。
2. 按 priority 分组，整批原子性丢弃，丢完后检查预算是否达标。
3. 达到目标（≤81,600 字符）即停止，更高 priority 的层保留。
4. 无 `_drop_priority` 的层永不被裁剪器触碰。
5. 裁剪结果写入 `debug_info["removed_layers"]`，与实际删除严格一致。

### 新增可裁剪层规范

新层如果可裁，必须在 `messages.append()` 时声明 `_drop_priority`：

```python
messages.append({
    "role": "system",
    "content": some_text,
    "_layer": "Nx_new_layer",
    "_drop_priority": 35,   # 插入已有层之间，不需要改中心列表
})
```

不再需要修改任何中心列表。`sanitize_messages()` 保证此字段不出 LLM 边界。

`_layer` 和 `_drop_priority` 在 R4-A/R4-B 之后已在 `llm_client.chat()` 入口统一剥离，不再透传给供应商（见下方 **PromptLayer 与 LLM 边界** 章节）。

---

## 层9短期历史选择

默认私聊工具循环发给模型前，对最后 12 条历史发言按记录的本地时间标到分钟。无时间证据不补写，不更改存档、当前消息或群聊与主动消息。该步骤在装配预算之后，最多增加 228 个字符。PK-20/21 保持各自的时间投影。发言间隔不能证明期间发生了什么。

近期消息检索（Q4）仍为其他通道命中的往事加权，单独命中的候选在占用名额前排除，诊断原因是 recent_only。中期记忆按原有预算分别选取近期和 12–72 小时补充记录，再以发生时间合并展示。

`fetch_context()` 调 `short_term.load_for_prompt()`，不是简单读取磁盘末尾 20 轮。

- 磁盘保留上限：`memory.short_term_disk_rounds`，没有则回退 `memory.short_term_rounds`
- prompt 预算：`memory.short_term_rounds`
- 分组：优先按 `_turn_id` 把同一轮所有 speaker 连续消息绑在一起，旧数据按相邻 user+assistant 分组
- 存储 entry 带 `speaker_id`；当前单聊层9投影为标准 `{role, content}`，不把元数据发送给 LLM
- 选择：固定保留最近 `NEAR_K=5` 组；更早的组按长度、实体、问句、数字/日期、tag、情绪信号打分择优补足预算
- 私聊开启召回且历史超出预算时，从更早的组中最多给当前提问直接提及的内容保留两组。按原文中共同出现的连续字词和区分度排序，兼顾紧随其后的用户更正。没有匹配时沿用原排序。不会把匹配结果当作新事实写入记忆。
- 启用精简投影时，超出字符预算的历史保留最新一轮，再按本轮原话选择相关轮次，保持发言顺序。长回复的中间节选优先保留对应原句和相邻细节。仅有代词、别名且没有相同字词时，仍需结合最近对话和已有召回判断。
- 日志：`short_term_weight` debug 会记录每组分数和是否入选

---

