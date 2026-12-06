<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 2103–2156 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## Brief 228: character knowledge recall is not long-term memory

280：文档全文的分块概要和已提供范围保存在同一资料库，按冻结 uid/char 接续，不进入长期记忆；现有资料接续层只带有界概要和进度，状态更新不重新触发新资料。详见 [document-reading.md](document-reading.md)。

281：自动分段概要可作为带字符锚点的只读文档笔记检索；角色注释同资料索引持久保存，可版本校验后追加或替换，独立于用户画像与情景记忆。此写入不是用户记忆写入点；作用域、撤回、重传与只读观测合同见同一文档。

Uploaded files/images and character-authored notes live in a separate
`character_library` runtime bucket partitioned by `uid + char_id`. Import is
fail-open and records only content-free failure counters. Recall is explicit and
bounded through `search_documents`, `read_document`, and `search_character_notes`;
it is not prompt-injected by default and never enters short-term, event-log,
episodic, identity, or storyline memory. Deletion tombstones the index and removes
an optionally retained raw blob.


## Proactive history and inline display (2026-09-11)

current: talk_owner stamps the trigger write envelope; autonomy is conversational. The existing capture/slow pipeline records assistant-only history and trigger-aware memory with existing provenance. No candidate signal is represented as a user message. New trigger event-log blocks have timestamps and the reader handles assistant-only entries and canonical turn_id. The canonical ledger keeps inline display markup separately from sanitized memory text. /chat-log/{date} adds optional assistant_display_text by scope and turn ID; desktop replays it through the existing inline renderer with plain-text fallback. No new store, scope, notification or ack policy.

Validation: 48 related regressions plus 3 focused persistence/reload tests passed; desktop TypeScript and production build passed. observe: native desktop restart/phone rendering has not been tested; mobile optional styled history consumption remains roadmap. Historical stripped styles and previously unrecorded proactive messages cannot be reconstructed.

## Brief 256 Agent-task memory boundary

Agent-task goals, workspace inputs, model plans, and outputs are private Runtime
payloads rather than memory evidence. They do not enter short-term, event-log,
mid-term, episodic, identity, storyline, or prompt recall. Terminal notification
uses the existing bounded autonomy signal and ordinary assistant delivery path;
only a later real conversation turn may enter memory through the existing
provenance rules.

## 遗忘级联（工单 S4b）

事件被墓碑（`DELETE /memory-events/{id}` / `event_store.tombstone_event`）后，`core/memory/invalidation.py::invalidate_by_events` 把以它为证据的派生结论**可逆失效**（标记，不物理删除）。

- dossier：沿用 `dossiers.invalidate_source`（需重算）。
- mid_term：`source_event_ids` 相交的条目加 `invalidated`，`format_for_prompt` 跳过。
- episodic：全部来源失效 → `status="invalidated"`（检索/fallback/置顶全部排除，并清向量，episode 本体保留）；部分失效 → 记 `invalid_source_event_ids`、强度上限 0.3、不排除；无 `source_event_ids` 的旧 episode 不处理，计入 `unlinked`。
- storyline：node 的 `source_ids` 相交 → node 标 `invalidated`，`list_recallable_arcs` 过滤失效节点，arc 全部节点失效则不可召回。
- event store 下游派生边（`derived_from` / `correction_of`）只在摘要 `downstream_events` 列出，不自动墓碑。
- 无事件级 lineage 的存储（user_identity、important_facts、user_facts、relationship_facts）只在摘要 `manual_review` 提示，不做模糊匹配删除。
- `delete_episode` / `forget_episodes` 不级联到 storyline（删 episode 不等于撤回证据）。

台账 `memory_invalidations.jsonl` 每次一条，只含 ID/计数/回滚所需旧值，不含正文；被改动的存储各写一条 `provenance_log`（`trigger_signal="invalidation:<reason>"`）。重复调用幂等。`revert_invalidation(scope, invalidation_id)` 恢复标记；dossier 由 worker 重算，episodic 向量不自动重建（走 janitor 重建）。管理端暂不暴露 revert。观测：`GET /observability/memory-invalidations`（`memory.read`）。

限制：级联为同步文件读改写，不持 uid 异步锁。


## 2026-11-27：精确轮次删除、停止与恢复（current）

Reality `turn_id` 删除经 `core/conversation_recovery.py`，私有独立 SQLite 路径由 `DataPaths.conversation_control` 提供并纳入数据 registry/既有保护清单。先落 archive、再落持久 visibility/source 栅栏、最后清理精确 history/event/long-message/mobile finals/vector 及有可靠 lineage 的派生投影。中途异常保留 repair_pending 和栅栏，跨进程重启读侧/迟到写入不能复活。

修改锁序为 conversation_lock → uid_lock → 存储临界区；对话忙时拒绝删除/恢复，不排队跨越新轮次快照。恢复按实体补丁 CAS 与相邻锚点保留后续无关写入；冲突不覆盖，失败仍隐藏，可用原 operation_id 重试。无可靠 lineage 的旧 identity/facts/情绪列 manual_review，不按文字猜删；向量恢复 index_pending 走既有缺失投影重建，Dossier 只还原源证据，旧结论需重算。

真正停止后的输入/安全可见前缀只存控制库 stopped 展示记录，不写普通 short_term/向量/固化链。恢复不会重跑模型、工具或通知。归档不默认物理清除，恢复入口仅 desktop profile 的 chat.recovery 权限；读取也受 grant owner/character/domain 约束。当前实现、负向回归和实体端到端未验收项见 [实施记录](conversation-control-delivery.md)。

## 引用事件邻近窗口

Reality 的 Q2 仅以当前 uid/char/domain 内可见的 Event Store message_id 为锚点，通过 event_query.window 读取前后各最多两条可见消息。原文先于邻近消息排序，共享 typed hydration 与字符预算；当前历史已有事件按真实 event_id 或 turn_id + actor 去重。引用原文不因 Dossier overlap 被替代。

目标缺失、撤回或跨 scope 时不查询邻近内容，不根据客户端 text 或时间戳猜测锚点。统一 hydration 再查可见性；recall_policy=none 不调用 Q2 窗口或语义召回。
