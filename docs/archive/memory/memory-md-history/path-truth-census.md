<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 413–469 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：历史/过程性质，归档保留 -->

## Path truth census（writer / read / history / prompt boundary）

代码 writer 是实现 authority；下表把运行时写入、兼容读取和 forensic 观测分开。表中的旧路径
不是新的写入建议；audit / trace 内容即使可由管理面读取，也永不直接进入 prompt。

| logical data | canonical writer path/accessor | compatibility read fallback | historical/retired path | prompt eligibility |
|---|---|---|---|---|
| short-term history | `data/runtime/memory/{char_id}/{uid}/history.json`；`core/memory/short_term.py` / `path_resolver` | `data/history/{uid}.json` | uid-only history layout | 经过 scrub、speaker grouping 和 budget 后可进入 layer 9 |
| event log | `data/runtime/memory/{char_id}/{uid}/event_log/{date}.md`；`core/memory/event_log.py` | `data/event_log/{uid}/{date}.md` 仅冻结的历史默认角色可 union 读取；freeze 记录在 `data/runtime/memory/global/{uid}/legacy_event_log_owner.json` | 旧 uid-only event-log tree；旧 `full_log.md` 只供导出 | `event_log.search()` 已在 T7-C 退休，主召回改由 `event_recall.fetch()` 从 Event Store 召回；旧日文件只读解析器保留给 `short_term`、`long-message`、`conversation_recovery`、`event_log_salvage` |
| mid-term / episodic / profile / identity | `data/runtime/memory/{char_id}/{uid}/mid_term.json`, `episodic.json`, `profile.json`, `identity.yaml`；各自 memory module + `path_resolver` | 各模块的 migration `for_read()` 旧布局 | `data/mid_term`, `data/episodic_memory`, `data/user_identity` 等 uid-only roots | 仅由对应 prompt layer loader 选择；不是任意文件扫描 |
| hidden state / afterglow / impression | hidden state 与 afterglow 在 `data/runtime/memory/{char_id}/{uid}/`；Dream impression 在 `data/runtime/dreams/{char_id}/impressions/{uid}.json` | 只按各 accessor 的显式兼容规则读取 | 旧 dream/reality 混合落盘 | hidden-state snapshot / afterglow / impression 均需专用 tag gate；不直接注入原始文件 |
| trigger / perceive-event audit | `data/event_log/{uid}/trigger_audit.jsonl`；`fixation_pipeline._write_trigger_audit_log()`；`core/perceive_event_audit.py` 查询同一 forensic tree | 无 prompt-side fallback；历史坏行由 query fail-open 跳过 | 该 `data/event_log` 子树是 forensic audit，不是当前 event-log memory writer | 永不进入 prompt、memory consolidation 或 stimulus；仅 `state.read` observability |
| recall / provenance / action trace | `data/runtime/memory/{char_id}/{uid}/recall_trace/`, `provenance_log.jsonl`, `action_trace.json` | 由各 accessor 处理历史缺失，不做目录猜测 | 旧散落 trace/log 文件 | 永不直接进入 prompt；只供观测、溯源和重复动作审计 |
| scheduler / gating / dry-run / API audit | `data/logs/trigger_state.jsonl`, `gating_shadow.jsonl`, `execute_dryrun.jsonl`；API calls 在 `data/runtime/observability/api_calls-*.jsonl` | 无业务 memory fallback | 旧临时日志文件 | 永不进入 prompt 或 memory；仅管理面 forensic/observability |
| owner receipts / runtime tasks / autonomy / mail | `owner_turn_receipts`、Agent Runtime task/work-session/process、`autonomy_state`、`proactive_ledger`、`mail_executions.jsonl` | 各模块现有观测入口，无跨 ledger 兼容读 | 无；不另造万能 ledger | 永不进入 prompt；关联 ID 与保留期见下表 |

### Observability ownership map（I3，无缺口不新增台账）

| ledger | authority | association IDs | retention | existing endpoint |
|---|---|---|---|---|
| owner receipt | `core.owner_turn_receipts` | caller_label + client_turn_id + canonical_turn_id | 30d and 1000 receipts per caller; live running skipped | `GET /observability/owner-turns` (`state.read`) |
| Agent Runtime task | `core.agent_runtime.task_manager` | uid + char_id + task_id; `causation_ref.kind`/`digest` | terminal 30d; max 1000 tasks per scope | `GET /observability/agent-runtime-tasks` |
| work session | `core.agent_runtime.work_sessions` | uid + char_id + work_session_id | durable scoped state; page is bounded | `GET /observability/agent-runtime-work-sessions` |
| process runner | `core.agent_runtime.process_runner` | `process.run` task receipts | task terminal 30d; capability snapshot is live | `GET /observability/agent-runtime-processes` |
| workspace | `core.agent_runtime.workspace` | capability snapshot; mutating tools use `tool_request` fingerprint | configured roots; no file content in observability | `GET /observability/agent-runtime-workspace` |
| autonomy | `core.autonomy.store` | uid + char_id + job/run/signal_id | 60 jobs / 100 runs / 120 pending signals; funnel 24h and 7d | `GET /observability/autonomy-opportunities` |
| proactive | `core.scheduler.proactive_ledger` | uid gap/budget; speech cooldown `{char_id}:{name}` | daily budget plus last 3 sends; `continuity_by_uid` | `GET /scheduler/proactive-ledger` |
| event evidence | `core.memory.event_store` | uid + char_id + realm=reality + event_id/turn_id | append-only; DELETE is tombstone pending owner policy | `GET /observability/memory-event-ledger` |
| event recall | `core.memory.event_recall` | recall_trace `event_recall`（`event_ids`/`episode_ids`/`semantic_status`/`history_state`） | daily traces | `GET /observe/recall/{uid}` |
| state packet | `core.state_composer` | `state_packet/{date}.jsonl`（recall_trace 同级目录），只记层/ID/指标 | 影子模式，默认关；观测默认扫 8 天 | `GET /observability/state-packet` |
| event migration | `core.memory.event_migration` | uid + char_id + `event_migration_state.json` | resumable content-free progress; Markdown fallback remains | `GET /observability/memory-event-migration` |
| action | `core.memory.action_trace` | uid + char_id + `execute_structured` traces | ring of last 30 | `GET /observability/tool-traces` |
| mail | `core.mail.execution_ledger` | execution_id + uid + char_id + ISO week | append-only jsonl; query is bounded | `GET /observability/mail-executions` |
| API | `core.api_call_log` | caller + provider + request_id | 7 daily jsonl files | `GET /observability/api-calls` |
| chat media | `core.chat_media` | sha256 live refs | inbox 7d / image_cache 30d or 500; media_refs skip GC | `GET /observability/chat-media` |

因此，`data/event_log/{uid}/trigger_audit.jsonl` 与 `data/logs/*` 不能被机械改名成 memory 路径：
它们的 writer/read 语义是审计；而 event-log 日文件本身已由 writer 迁移到
`data/runtime/memory/{char_id}/{uid}/event_log/`。

uid-only `data/event_log/{uid}/` 日文件不是“任意角色可读的共享历史”。合法归属是该
owner 在**首次兼容读**时冻结的历史默认角色（当时的 `character.default`），写入
`data/runtime/memory/global/{uid}/legacy_event_log_owner.json`。这与当前
`character.default`、当前 active 角色都不是同一概念；切换角色或改配置不得重新认领。
未 freeze 前，非默认角色的 `get_recent_days` / `search` / `list_days` / `count_real_turns`
及管理面日期/单日读取都不得把旧树并进 Reality prompt 或历史 API。旧日志不删除、
ownership 不自动分配给未读过的角色。

多层记忆并行运作，各司其职，互不替代。

> **P0 写入边界（2026-06-02）**：当前已落地 Write Envelope v0，采用 fail-closed
> 准入。未 stamp 的事件默认不写 memory / mood；`is_test=true` 或 `is_debug=true`
> 强制不可写；sensor / watch 原始感知默认不写 profile。该边界不等于完整权限系统，
> 也不表示 `policy.py` 或完整字段契约已经接入。

---

