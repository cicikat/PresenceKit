<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1541–1564 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 八、感知暂存（pending_perception）

**文件**：`core/memory/pending_perception.py`
**存储**：`data/runtime/pending_perception/` 时间戳命名 json 文件

### 两阶段提交（含竞态消除）

| 阶段 | 触发 | 操作 |
|---|---|---|
| 写入 | pipeline 桌面动作失败时 | 新建文件到根目录，consumed_at=null |
| 原子抢占 | build_prompt 调 read_and_mark() | os.rename 移到 processing/ 子目录，并发时只有一个 task 成功 |
| 删除 | capture_critical 成功后 confirm_delivered() | 删除 processing/ 下的文件 |
| 兜底清理 | 启动时 cleanup_stale() | 根目录超24h删除；processing/ 下 mtime 超1h删除 |

竞态消除：两个并发 build_prompt 同时看到同一文件，os.rename 是原子操作，
只有一个 task 能成功移动文件，另一个得到 FileNotFoundError 直接跳过。

### 降级行为
pipeline 中途失败时不调 confirm_delivered，文件保留。
下次 build_prompt 时因 consumed_at 已标记不会重读（避免重复注入）。
cleanup_stale 1小时后兜底删除。

---

