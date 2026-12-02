<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1812–1971 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 语义向量库（X1）

阶段 A 已落地。见 [`docs/modules/data/vector-store.md`](vector-store.md)。

- 存储：per-user `vector_store.db`（sqlite-vec，派生数据，gitignore）
- 接口：`embed()` in `core/memory/embedding.py`；`upsert/query/rebuild` in `core/memory/vector_store.py`
- 挂接：episodic 落盘后异步 upsert；event_log 每轮 capture_critical 后异步 upsert；fetch_context 并联语义召回
- fail-open：embedding 不可达时回退关键词路径，主回复不受影响。缺失连接字段或示例 YOUR_ / YOUR- 凭据在统一编码边界直接判为未配置，不发起网络重试；每次编码结束（含失败、取消）关闭客户端。

---

## 工具已读指纹日志（P2，2026-06-26）

**文件**：`core/memory/tool_read_log.py`

**目的**：防止 `persist=True` 工具（日记读取、玩具文件、身体数据、日记搜索）在同一轮对话里对同一内容重复触发、重复占用上下文。

**存储路径**：`data/runtime/memory/{char_id}/{uid}/tool_read_log.json`
**格式**：`{"fingerprints": ["diary:2026-06-26", "toy:wishlist", ...]}`（最近 30 条，FIFO）

### 工具 persist 标记

在 `_TOOL_REGISTRY` 中，`persist=True` 的工具：

| 工具 | 指纹格式 |
|---|---|
| `read_diary` | `diary:{date}`（date 为空时取当日 YYYY-MM-DD） |
| `read_toy_file` | `toy:{file_key}` |
| `read_watch` | `watch:{today}:{query}` |
| `search_diary` | `search_diary:{query}` |

其余工具（`get_time`、`weather`、桌面控制等）为易失类，`persist` 字段缺省（False），结果只进本轮 prompt 层 10，不沉淀。

### 去重与回写流程

`tool_dispatcher.execute_structured()` 的 `char_id` 为必传 kwarg（无默认值，调用方必须显式传入）：

1. **指纹检查**：persist 工具执行前调用 `build_fingerprint()` + `is_recently_read()`；命中 → 返回"刚读过这个，这次跳过"，不调用底层函数。
2. **执行**：未命中 → 正常执行。
3. **回写**：执行成功后调用 `record_read()` 记录指纹；并以 `format_read_memo()` 生成"把你今天的日记读了一遍。"这类角色视角一句，经 `_sanitize_assistant_message()` 脱敏后以 `role=assistant` 写入 `short_term`，让角色"记得"读过这个内容。

---

## 用户画像条目模型（P3，2026-06-26）

**文件**：`core/memory/user_profile.py`

### important_facts 条目格式

**抽取口径（M3）**：`user_profile.extract_and_update` 只喂用户轮，且只记用户**自己明确说出**的、关于自己的事实
（生活习惯、重要经历、身体状况、明确偏好）；不再有「性格特点」「精神状态」「稳定的情感/关系」这类推断类目，
不确定是否是用户原意的不写。`input_modality=="voice"` 且 `asr_low_confidence` 的轮次（A3 标记，缺失按非语音）不参与抽取。

`important_facts` 元素升级为兼容 dict 格式：

```json
{"text": "喜欢听周杰伦", "tag": "pref.music", "ts": 1719360000}
```

旧 str 条目在读取时由 `_normalize_fact()` 归一化为 `{text, tag:"misc", ts:0}`，不强制迁移磁盘。

### 受控 tag 集合

| tag | 含义 | 层 5 行为 |
|---|---|---|
| `pref.music` | 音乐偏好 | recency 门控 |
| `pref.food` | 饮食偏好 | recency 门控 |
| `pref.media` | 影视/游戏偏好 | recency 门控 |
| `habit` | 日常习惯 | recency 门控 |
| `health` | 身体状况 | recency 门控 |
| `stable` | 历史稳定自由文本 | archival，默认不注入 |
| `misc` | 其他（旧数据默认） | archival，默认不注入 |

### 层 5 注入规则（prompt_builder.py）

- **core 段**（层 `5_profile`）：只允许 `name / location / occupation / pets`，总长度硬限制为 360 字符。`interests` 是偏好，不得绕过相关性门控进入 core。
- **legacy archival**：tag 为 `stable/misc` 的 `important_facts` 继续原样保留在 profile 文件中，但读取侧不再注入 prompt；它们等待后续原子事实迁移，绝不在本阶段自动摘要或删除。
- **偏好/习惯段**（`pref.* / habit / health` tag，层 `5_profile_pref`）：
  - `(now - ts) < 90天`：可候选注入（`status.project` 为 30 天）
  - 当前轮次 tag 命中该偏好前缀（如 query tag 含 "music" 且 fact tag = "pref.music"）：无论新旧均为高优先候选
  - 结果按 tag 命中优先、再按新鲜度选择，最多 6 条、总长度硬限制为 360 字符
  - 明确的性/亲密敏感内容在读取侧默认不注入；数据仍保留在档案中

### Layer 5 观测

`GET /observe/prompt-layers/{uid}` 的 layer 5 快照会返回 `budget_chars`、`budget_items`、`over_char_budget` 与完整 `provenance`。其中可观察选择字段、被视为 archival 的旧事实数、敏感阻断数和预算排除数；不在 provenance 中复制档案原文。

快照顶层同时保留旧字段 `token_estimate`（历史兼容：实际为字符计数），并新增单位明确的 `char_estimate` 与 `estimated_tokens`。全局裁剪阈值仍按原有字符估算运行，本次不改变裁剪器。

### extract_and_update LLM 提示

新的提取 prompt 要求 LLM 为每条 important_fact 输出 `{text, tag, ts}` 格式，ts 填当前 Unix 时间戳。`_compress_facts()` 也已更新，压缩后保留 dict 格式。

---

## 改动溯源（provenance_log，G3）

**文件**：`core/memory/provenance_log.py`
**存储**：`data/runtime/memory/{char_id}/{uid}/provenance_log.jsonl`（append-only JSONL，上限 5 MB，滚动保留 3 份）

### 定位

记录"记忆写入侧"的改动轨迹——identity/mid_term/episodic 被更新/漂移时，写入一条带溯源信息的日志条目，回答"这条概括为什么变成这样"。历史上的改动无法回溯重建；日志从接入当日起前向积累。

与注入/回复溯源（`core/observe/prompt_capture.py`，内存态 ring buffer）**互补**，不替代。

### 记录 schema

```json
{
  "ts": 1234567890.0,
  "turn_id": "uid_1234567890000",
  "artifact": "identity",
  "field": "trust_pattern",
  "before_gist": "旧文本摘要（最多120字）",
  "after_gist": "新文本摘要（最多120字）",
  "trigger_signal": "触发本次改动的用户信号摘要（最多120字）",
  "origin": {"origin": "user"}
}
```

- `artifact`：写入的记忆层（`identity` / `episodic` / `mid_term` / `trait_state` / `author_note_state`）
- `field`：identity 时为维度 key（如 `trust_pattern`）；其他层为空串
- `before_gist` / `after_gist`：变更前后摘要，不存全文
- `origin`：直接复用 `prompt_capture._capture_origin`（user/proactive/desktop）

### 当前已接入的写入点

| 写入点 | artifact | field | 时机 |
|---|---|---|---|
| `fixation_pipeline.summarize_to_midterm()` | `mid_term` | `` | 每条 mid_term 追加后 |
| `fixation_pipeline.reflect_to_episodic()` | `episodic` | `` | 每条 episodic 写入后（非 core_dedup 合并路径） |
| `fixation_pipeline.consolidate_to_identity()` | `identity` | `{维度key}` | identity text 有实际变化的每个维度 |
| `fixation_pipeline.handler_storyline_evicted_input()` | `storyline` | `inbox` | 每次上限裁剪淘汰批次暂存进 inbox 后，`trigger_signal="evict_to_inbox"`（Brief 80 §3，取代已删除的 `digest_evicted_episodes`） |
| `storyline.open_arc()` / `append_node()` / `set_arc_status()` | `storyline` | `{arc_id}` | 每次弧线写操作，`trigger_signal` 为对应操作名（Brief 80 §1） |

写入失败时只打 DEBUG 日志，不抛异常、不阻塞主写路径。

### 两个查询视图

**视图 A（改动溯源）**：按 `artifact` / `field` 查"这条概括什么时候、因为什么变的"。

```
GET /provenance/{uid}?artifact=identity&field=trust_pattern
```

**视图 B（yexuan-self）**：`scope=yexuan_self` 过滤 `artifact ∈ {trait_state, author_note_state}` 的条目，即"叶瑄自身被用户改变/漂移"的轨迹。是过滤视图，不是新库。

```
GET /provenance/{uid}?scope=yexuan_self
```

详见 `admin/routers/provenance.py`。

### 扩展写入点（G2 协同）

G2 显式遗忘（已落地，2026-06-28）每次删除/覆盖均记一条 `trigger_signal="explicit_forget" origin={"source":"admin"}` 的 provenance。

---

