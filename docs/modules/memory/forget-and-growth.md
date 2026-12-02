<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1972–2025 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## G2 粒度删除 API（显式遗忘，2026-06-28）

各记忆层均已增加细粒度删除/覆盖入口，并调用 `provenance_log.append(trigger_signal="explicit_forget")`。

### 核心函数

| 层 | 函数 | 键 |
|---|---|---|
| episodic | `episodic_memory.delete_episode(uid, ep_id, char_id=)` | 条目 `id`；连带删向量 |
| profile.important_facts | `user_profile.delete_important_fact(uid, index, char_id=)` | list index |
| profile.important_facts | `user_profile.overwrite_important_fact(uid, index, text, char_id=, tag=)` | list index |
| user_identity | `user_identity.delete_dimension(uid, key, char_id=)` async | 维度 key |
| user_identity | `user_identity.overwrite_dimension(uid, key, text, char_id=, ...)` async | 维度 key |
| mid_term | `mid_term.delete_event(uid, mid_id, char_id=)` | `mid_id` |
| user_facts | `user_facts.delete_user_fact(uid, key)` | ALLOWED_FIELDS key（全局域，无 provenance） |
| event_log | `event_log.delete_day(uid, date_str, char_id=)` | `YYYY-MM-DD`（仅删新布局文件） |
| vector_store | `vector_store.delete(uid, char_id, source, source_id)` | `(source, source_id)` |

### 管理端端点

均挂在 `prefix=/memory`（`admin/routers/memory.py`）：

```
DELETE /memory/{uid}/episodic/{ep_id}
DELETE /memory/{uid}/profile/important-facts/{index}
PUT    /memory/{uid}/profile/important-facts/{index}   body: {text, tag}
DELETE /memory/{uid}/identity/{key}
PUT    /memory/{uid}/identity/{key}                    body: {text, confidence, evidence_count}
DELETE /memory/{uid}/mid-term/{mid_id}
DELETE /memory/{uid}/user-facts/{key}
DELETE /memory/{uid}/event-log/{YYYY-MM-DD}
```

所有端点均支持 `?char_id=` 参数（user-facts 除外）。404 = 条目不存在，422 = 参数非法，不崩。

### 重要约束

新增记忆写入点时，**必须同步调用 `provenance_log.append()`**（fail-open，wrap in try/except）。否则改动无法追溯。

### 自主记忆更正（Brief 107 B1）

`revise_memory` 与 `revise_user_profile` 默认只通过 Path C tool loop 向角色开放，不提供用户手工编辑入口；管理员可明确加入共享 Path A，但不会绕过用户确认、执行闸门或审计。前者按 episode id 将旧条目降强度、标记更正，并追加一条更正记录；后者覆写一个合法 `user_identity` 维度。两者均写 provenance，工具调度器自动写 action_trace；管理面板可通过既有 `GET /provenance/{uid}?artifact=episodic` 或 `artifact=user_identity` 查询历史。

---

## 角色成长状态（Brief 58-60）

- 兴趣唯一真值：`data/runtime/characters/{char_id}/inner/interest_state.json`，角色级、不分 uid。
- 兴趣名必须是角色可执行的短学习目标；用户 `pref.*` 事实只保留在用户画像，不能镜像为角色兴趣。历史 `user_pref_mirror` 条目读取时视为 `retired`，保留原记录供审计但不再驱动练习、prompt 或动向。
- 练习作品：`data/runtime/characters/{char_id}/works/{interest_id}/`，正文与盲评永不进入对话记忆链。
- 技巧笔记：`data/runtime/characters/{char_id}/notes/{interest_id}.md`，只注入后台练习 prompt，不注入对话 prompt。
- 唯一回流面是 `action_trace` 的一行“练习发生过”事实；兴趣新增、状态迁移、升级、笔记学习和 MCP 解锁均写 provenance。
- `practice.enabled: false` 是 58-61 共用的默认关闭总闸。

