<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1565–1624 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：历史/过程性质，归档保留 -->

## 变更记录

### 2026-06-02 — P0 安全清场

**改动**：落地 Write Envelope v0 的 fail-closed 写入准入；未 stamp 默认不写 memory / mood，
`is_test` / `is_debug` 强制不可写，sensor / watch 原始感知默认不写 profile。现实 history /
event_log 写入前移除 `<say>` 等展示标签，保存纯文本。

**边界**：这不是完整权限系统，不代表 `policy.py`、完整字段契约、mood per-user 或
sensor privacy 全系统已经完成。

---

### 2026-05-29 — S6 per-user 记忆布局迁移

**背景**：各类 per-user 记忆文件散落在十几个平级目录（`history/`、`mid_term/`、`episodic_memory/` 等），难以整体归档或按用户清理。

**改动**：`_LAYOUT_REALITY = "v1"`，写入统一落
`data/runtime/memory/{char_id}/{uid}/`；event_log 当时仍由 `for_read(new, old)` 兼容旧路径，
并保留近 30 天 union 读。该无资格 fallback 已于 2026-09-17 收口为冻结历史默认角色
才可 union。其余主记忆 loader 已直接读新路径。迁移观测逻辑位于
`core/migration.py`。

**涉及文件**：`core/data_paths.py`、`core/sandbox.py`、`core/migration.py`、
`core/data_registry.py`、`core/memory/short_term.py`、`core/memory/mid_term.py`、
`core/memory/episodic_memory.py`、`core/memory/user_profile.py`、`core/memory/user_identity.py`、
`core/memory/diary_context.py`、`core/tools/reminder.py`、`core/memory/fixation_pipeline.py`、
`core/memory/event_log.py`、`core/scheduler/last_mentioned.py`、`core/scheduler/loop.py`、
`admin/routers/chat_log.py`、`core/scheduler/triggers/episodic_sweep.py`

---

### 2026-05-14 — 信息固化 pipeline 重构（`v-fixation-pipeline`）

**历史背景**：旧固化逻辑曾散落在 `post_process` 的频率触发中，三层之间无显式晋升关系；已删除的 `character_growth` 曾靠内存计数器驱动（重启清零）。

**改动**：把固化重写为四个具名 job 的显式 pipeline，每个 job 有触发条件、输入/输出契约、幂等保证和可观测日志。

**涉及文件**：

| 文件 | 改动 |
|------|------|
| `core/memory/fixation_pipeline.py` | 新增：四 job 实现 + fixation_state 读写 + 可观测日志 |
| `core/memory/mid_term.py` | 新增 `mid_id` / `source_turn_id` / `promoted_to_episodic_id` 血缘字段；新增 `mark_promoted()` |
| `core/memory/episodic_memory.py` | 新增 `source_mid_ids` / `consolidated_at` 血缘字段 |
| `core/memory/short_term.py` | `append()` 新增 `turn_id` 参数 |
| `core/memory/event_log.py` | `append()` 新增 `turn_id` 参数 |
| `core/memory/character_growth.py` | 历史迁移记录：`should_update()` 曾改为读 `fixation_state`；R8-E2 删除 `update()` / `should_update()` 后，模块及接口又于 Brief 35 整体删除。 |
| `core/sandbox.py` | 新增 `fixation_state_dir()` / `fixation_log()` 路径 |
| `core/safe_write.py` | 新增 `safe_append_jsonl()` |
| `core/pipeline.py` | `post_process` 关键路径改用 `capture_turn()`；慢队列任务名重命名；`register_slow_handlers()` 同步更新 |
| `core/scheduler/triggers/episodic_sweep.py` | 新增：扫描 aged > 11h 且未晋升的 mid_term，batch 入队 reflect |
| `core/scheduler/loop.py` | 注册 `episodic_sweep`（冷却 30min） |
| `tests/test_fixation_pipeline.py` | 新增：22 个单元测试 |
| `docs/memory.md` / `docs/scheduler.md` / `ARCHITECTURE.md` | 同步更新 |

**未来大规模重构约定**：每个 Step 独立 commit，message 格式 `feat(子系统): [Step N] 说明`。

---

