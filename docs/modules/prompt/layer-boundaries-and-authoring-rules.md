<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 499–625 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## PromptLayer 与 LLM 边界（R4-A）

### PromptLayer 结构

`core/prompt_layer.py` 中定义了轻量结构体：

```python
@dataclass(frozen=True)
class PromptLayer:
    name: str              # 层标识，如 "6c_episodic"
    content: str           # 发送给 LLM 的文本
    role: str = "system"   # system / user / assistant
    drop_priority: int | None = None  # 越小越先丢；None = 永不自动丢
```

`PromptLayer` 是项目内部结构，不得直接序列化给供应商。

- `prompt_layer_to_message(layer)` → 返回含 `_layer` 字段的 dict，供 prompt_builder 使用（保留裁剪元数据）。
- `sanitize_messages(messages)` → 返回新列表，剥离所有 `_` 前缀内部字段，用于 LLM API 调用。

### LLM API 边界规则

`llm_client.chat()` 在进入任何分支（function_calling / xml_fallback / plain）前，统一调用 `sanitize_messages()` 清洗入参：

- **剥离**：任何以 `_` 开头的键（`_layer`、`_debug`、`_drop_priority` 等），以及本地 transcript 元数据 `speaker_id` / `timestamp`。
- **保留**：`role`、`content`、`name`、`tool_calls`、`tool_call_id` 等标准 OpenAI 字段。
- **不修改原始对象**：返回新 list + 新 dict，调用方持有的 messages 不受影响。

这意味着：
- `_layer` 可以在 prompt_builder → 裁剪 → 日志 整个内部路径中存在。
- 但出 `llm_client.chat()` 边界后，供应商收到的 messages 里不会有任何内部字段。

### R4-B（已完成）

- 所有可裁剪层在 `messages.append` 时声明 `_drop_priority`；`prompt_layer_to_message()` 也在 `drop_priority is not None` 时写入 `_drop_priority`。
- 裁剪逻辑已迁至按 `_drop_priority` 动态排序，`_DROPPABLE` 中心列表已退役。
- `debug_info["removed_layers"]` 反映实际删除层，不依赖静态列表。

---

## 新增层的规范

新增一层时必须：

1. 在 messages.append() 时加 `"_layer": "N_name"` 字段
2. 如果是可裁剪的非核心层，加 `"_drop_priority": N` 字段（数字越小越先丢）；无需修改任何中心列表
3. 如果是 tagged 层，在 `tag_rules.py` 里确认有对应 tag 规则
4. 在此文档的层总览表格和裁剪顺序表里补充说明

---

## 新增 layer checklist（R4-C 门禁）

每次新增一个 prompt 层时，必须逐项回答以下问题。测试文件 `tests/test_r4_prompt_layer_boundary.py` 会在 CI 中自动验证标有 ⚙️ 的项。

### 1. 这个 layer 是否可裁？

| 判断依据 | 结论 |
|---|---|
| 是辅助/上下文增强层（记忆片段、日记、梦境、世界书等），去掉后不破坏对话基本能力 | **可裁** |
| 是核心身份层（system_prompt、角色描述、关系、author_note、用户消息等），去掉后对话崩坏 | **不可裁** |

### 2. ⚙️ 可裁层：必须声明 `_drop_priority`

```python
messages.append({
    "role": "system",
    "content": some_text,
    "_layer": "Nx_new_layer",
    "_drop_priority": 35,   # 插入已有层之间即可，不需要改任何中心列表
})
```

- 数字越小越先丢（lower = dropped first）
- 同 priority 的消息整批原子性丢弃
- **不得恢复 `_DROPPABLE` 中心表** — R4-B 已退役

### 3. ⚙️ 不可裁层：说明理由，加入 allowlist

若层名包含以下关键词之一（`dream`、`diary`、`episodic`、`event`、`lore`、`afterglow`、`impression`、`mid_term`），但确实不需要 drop_priority，必须在测试文件的 `NON_DROPPABLE_ALLOWLIST` 中加入理由：

```python
# 在 tests/test_r4_prompt_layer_boundary.py 中
NON_DROPPABLE_ALLOWLIST: dict[str, str] = {
    "9.5_episodic_top": "Small high-value long/repair recall retained in the memory section ...",
    "Nx_my_new_layer":  "原因：...",   # ← 新增
}
```

不含上述关键词的非核心层不需要 allowlist，但建议在此文档中备注不可裁原因。

### 4. ⚙️ `_drop_priority` 只能是 `int`

```python
"_drop_priority": 35     # ✓ 正确
"_drop_priority": "35"   # ✗ 禁止字符串
"_drop_priority": None   # ✗ 不写此字段即等效；显式 None 无意义
```

### 5. 内部字段会在 LLM 边界剥离

`_layer`、`_drop_priority` 等 `_` 前缀字段由 `sanitize_messages()` 在 `llm_client.chat()` 入口统一剥离，不会发送给供应商。可以放心在内部使用，无需手动清理。

### 6. 不得恢复 `_DROPPABLE` 中心表

R4-B 已完全退役 `_DROPPABLE`。新层的可裁性由 `_drop_priority` 字段自描述，不需要修改任何中心列表。`tests/test_r4_prompt_layer_boundary.py` 的 Rule 1 会持续检测 `_DROPPABLE` 是否重新出现。

### 快速决策树

```
新增 prompt 层
    │
    ├─ 层名含 dream/diary/episodic/event/lore/afterglow/impression/mid_term？
    │       │
    │       ├─ 是 → 是否可裁？
    │       │           ├─ 可裁 → 加 _drop_priority（选合适数字）
    │       │           └─ 不可裁 → 加入 NON_DROPPABLE_ALLOWLIST + 理由
    │       │
    │       └─ 否 → 是否可裁？
    │                   ├─ 可裁 → 加 _drop_priority
    │                   └─ 不可裁 → 不加（无需 allowlist）
    │
    └─ 在此文档层总览和裁剪顺序表里补充说明
```

---

