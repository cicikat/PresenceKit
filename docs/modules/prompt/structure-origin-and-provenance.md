<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 626–783 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## 结构定界约定（XML 成对标签）

所有**注入外部内容**的层（记忆片段、日记、关系、世界书等）content 均以成对中文 XML 标签包裹，格式：

```
<标签名>
【内部小标题】（可选）
...实际内容...
</标签名>
```

已包裹的层和对应标签名：

| 层 | 标签 |
|---|---|
| `3_relation` | `<与用户关系>` |
| `4_group_context` | `<群聊上下文>` |
| `4.2_stage_transcript` | `<群聊对话>` |
| `5_profile` | `<用户概况>` |
| `5_profile_pref` | `<用户偏好>` |
| `5.1_user_facts` | `<用户客观信息>` |
| `5.2_reminders` | `<待办备忘>` |
| `5.5_lore` | `<世界书>` |
| `6b_event_search` | `<相关往事>` |
| `6c_episodic` | `<情景记忆>` |
| `mid_term` | `<近12小时摘要>` |
| `6d_diary_context` | `<近期日记>` |
| `6e_inner_diary_facts` | `<昨日记录>` |
| `6e_inner_diary_feeling` | `<昨日心情>` |
| `web_recall` | `<查到的资料>` |
| `coplay_context` | `<陪玩状态>` |
| `coplay_recall` | `<陪玩回忆>` |
| `7_mes_example_item`（包裹整组） | `<语气示例 note="...">` |
| `9_history`（包裹整组） | `<对话记录 note="...">` |
| `9_anti_repeat` | `<避免复读>` |
| `12_time_hint` | `<时间提示>` |

**配套完整性检查**：`build()` 末尾在 token 估算前会对所有 content 以 `<非斜线` 开头的消息做配平检查，不配平打 `WARNING [prompt_integrity]`。

**规则**：新增外部内容层时必须用成对标签包裹，并在上方表格补充登记。标签名用中文保持可读，内部可保留 `【小标题】` 抬头。

---

## 来源维度（origin）

每一轮快照的顶层字段 `origin` 标识这轮 `build_prompt()` 的调用来源：

| `origin.origin` | 管理面板徽章 | 含义 |
|---|---|---|
| `"user"` | 灰色「用户」 | QQ / 外部消息触发（默认；现有调用方无需改动） |
| `"desktop"` | 蓝色「桌宠」 | 桌宠 chat 入口（`admin/routers/chat.py::run_owner_chat_turn`） |
| `"proactive"` | 绿色「主动 · trigger_name」 | 调度器触发（`_pipeline_send`）；额外字段 `trigger_name`、`seed_prompt`、`search_query`、`recall_policy` |
| `"stage"` | 群聊标记 | Stage 群聊生成；额外字段 `group_id`、`speaker`、`round_id`，供管理面板按群过滤 |
| `"private_exchange"` | 私下往来标记 | 角色私下往来生成；额外字段 `pair`、`speaker`，不带 `group_id` |

实现：`core/observe/prompt_capture.py` 的 `ContextVar _capture_origin`（默认 `{"origin":"user"}`）；
各调用方在 `build_prompt()` 前调用 `set_capture_origin(info)` 写入。
ContextVar 保证同一 asyncio task 内隔离，不同并发请求互不影响。
Reality prompt 环形缓冲按 uid 保存最近 10 轮，足够群聊页聚合最近 10 次生成；进程重启后清空。
`capture_sequence` 是进程内递增的采集顺序；主动触发器目录按该顺序选最新记录，避免时钟精度不足或回拨导致旧记录覆盖新记录。注入刷新保留原记录的顺序与 `captured_at`，不算新一轮。

**主动轮额外字段**（仅 `"proactive"`）：

| 字段 | 含义 |
|---|---|
| `trigger_name` | 触发器名（如 `"daily_journal"`） |
| `seed_prompt` | 喂给第 12 层的内容（触发器组装的"用户位"消息） |
| `search_query` | fetch_context 用的 RAG 锚点；空 = 与 seed_prompt 相同 |
| `recall_policy` | CC 任务 19 · C：`"none"`（跳过 6b_event_search/6c_episodic/web_recall 三层检索，只保留状态层）/ `"anchored"`（检索开启，锚点是触发器自带具体话题）/ `"seed"`（检索开启，锚点是 search_query 或 prompt 全文，默认值）。详见 `docs/scheduler.md`「召回锚点治理：recall_policy」 |

---

## 固定/召回 标注（provenance）

每一轮 prompt 快照（`GET /observe/prompt-layers/{uid}`）里，每个层现在带一个 `provenance` 字段，指示它当轮是如何进入 prompt 的：

`5_profile` / `5_profile_pref` 还提供选择与预算字段：`budget_chars`、`budget_items`、
`over_char_budget`，以及 provenance 内的 `archived_fact_count`、`sensitive_blocked_count`、
`budget_excluded_count`。这些字段只报告计数和选择依据，不复制被归档或阻断的原文。

| mode | 管理面板徽章 | 含义 |
|---|---|---|
| `always` | 灰色「常驻」 | 无条件注入（如 `1_system_prompt`、`11_author_note`） |
| `tagged` | 蓝色「标签召回」 | 满足 tag 门控才注入；`triggers_checked` 列出检查了哪些 tag，`matched_tags` 是命中的 |
| `scored` | 紫色「打分召回」 | RAG 相似度/评分机制召回；`rag_query` 是用于检索的原始查询串 |

### 已标注的条件层

| 层 | mode | 备注 |
|---|---|---|
| `3.5_period` | `tagged` | triggers: `topic.body`、`emotion.physical_discomfort` 等 |
| `3.6_watch` | `tagged` | triggers: `topic.energy`、`topic.health` 等 |
| `6b_event_search` | `scored` | rag_query = 用户消息前 200 字符 |
| `6c_episodic` | `scored` | rag_query = 用户消息前 200 字符 |
| `6c_episodic_fallback` | `scored` | rag_query = `"(fallback: long/repair high-strength, query-independent)"` |
| `6d_diary_context` | `tagged` | triggers: `emotion.down`、`emotion.indirect` |
| `web_recall` | `scored` | rag_query = 用户消息前 200 字符；额外带 `source`（固定 `"vector_store:web"`）与 `hits`（`[(url, dist), ...]`，来自 `vs.query_with_preview(sources=["web"])`） |
| `6e_inner_diary_feeling` | `tagged` | triggers: `emotion.down`、`emotion.indirect`、`emotion.deep`、`topic.relation` |

### 实现说明

- `core/prompt_builder.py`：条件层在 `messages.append()` 时附带内部字段 `_provenance: dict`（mode + triggers/rag_query，`web_recall` 额外带 `source`/`hits`），always 层不写（`capture()` 默认推断为 `always`）。
- `core/observe/prompt_capture.py`：`capture()` 从每条消息提取 `_provenance`，生成快照 `layers[]` 中的 `provenance` 字段（白名单浅拷贝，含 `source`/`hits`）。
- `_provenance` 与 `_layer`、`_drop_priority` 性质相同——均由 `sanitize_messages()` 在 `llm_client.chat()` 入口统一剥离，**不会发送给供应商**。

---

## 探针观测（Probe Capture）

`info`/`desktop` 工具调用的完整记录，逐轮存入内存环形缓冲区，供管理面板"探针观测"页查阅。

### 架构

| 组件 | 位置 | 说明 |
|---|---|---|
| 环形缓冲区 | `core/observe/probe_capture.py` | `deque(maxlen=5)` per uid，纯内存，重启清零 |
| 捕获入口 | `main.py` → `handle_message()` | 在探针分支（快速路径 / LLM 探针）末尾调用 `capture_probe()` |
| API | `admin/routers/observe.py` | `GET /observe/probe`（uid 列表）、`GET /observe/probe/{uid}?n=0`（第 n 条，0=最新） |

### 快速路径快照字段

```json
{
  "is_fast_path": true,
  "matched_tool": "get_time",
  "matched_keyword": "几点",
  "fast_path_risk": false,
  "user_message": "...",
  "tool_calls": [{"name": "get_time", "arguments": {}}],
  "tool_results": [{"name": "get_time", "result": "...", "has_side_effect": false}],
  "captured_at": "2026-06-20T..."
}
```

### LLM 探针快照字段

```json
{
  "is_fast_path": false,
  "probe_system": "（系统 prompt，可展开查看）",
  "probe_context": "（注入 LLM 的上下文，可展开）",
  "user_message": "...",
  "tools_available": ["get_time", "water_garden", "..."],
  "probe_response_raw": "（LLM 原始输出，可展开）",
  "tool_calls": [...],
  "tool_results": [...],
  "captured_at": "2026-06-20T..."
}
```

### 设计约束

- **只读观测**：capture 不影响任何生成逻辑，capture 异常会被静默 catch，不中断主流程。
- **不持久化**：重启后环形缓冲区清空，没有磁盘写入。
- **隔离于 reality prompt 快照**：`probe_capture` 与 `prompt_capture` 是独立模块，不共享 ring。

---

