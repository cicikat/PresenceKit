工单 288 C2：health_state（生理期、睡眠、传感器与 HDS）按 uid+char_id 保存。设备输入缺省归属接收时的当前角色；prompt、工具和主动心率链使用本轮角色。旧同角色 profile 可导入；旧 global 健康账本只经 migrate_character_user_facts.py --artifact health_state 显式归属，默认 dry-run，不覆盖目标且保留原件。GET/PUT/DELETE /period 可传 char_id，省略时使用当前角色。共享连接、鉴权与运行日志不属于角色记忆。

工单 288 C：用户事实与第三人称称谓改为 uid+char_id；记忆读写、固化/抢救、prompt、用户/记忆管理接口均传入角色。旧 global_facts 字段只是兼容名称，不再共享内容。关系称呼与 extra_prompt 保存到角色 user_relations.yaml；平台黑名单和连接配置保持安装级。traits 使用 {traits: [...]} 中性 schema，单角色数据管理新增定义编辑和所有权清单。非默认角色不再回退到默认 traits 或 author notes；缺失时为空。历史共享事实不自动认领，离线迁移脚本显式指定 uid/char-id，默认 dry-run，保留原件且不覆盖目标。

# docs/memory.md — 记忆子系统设计

P2 只读向量对账使用 `python scripts/check_memory_projections.py --owner <uid> --character <char_id>`。它输出限定 Event Log 时间窗和情景主记录的候选数、当前索引数及缺失数。命令只扫描新事件桶，避免首次读取 legacy 时写入历史归属。索引不存在时不创建，索引不可读时报告不可用。既有 janitor 复用同一计划函数，按原有授权和上限补缺，保留外部来源及现有文件布局。

第一轮 R3：`capture_turn_retry`、`summarize_to_midterm`、`reflect_to_episodic` 与 `consolidate_to_identity` 使用有界 SQLite outbox，
路径由 `DataPaths.memory_task_outbox()` 获取，属于备份 inventory 覆盖的 data/runtime。
capture 在首个投影写入前保存恢复快照，完成后清除正文；失败保留原 scope/source/授权源/
发生时间，恢复仅补记忆投影，绝不重跑工具或投递消息。每任务跨进程最多三次尝试，
event_log追加另存同一SQLite中的临时字节意图（位置、尾部校验及待追加块），
先持久化意图再追加，落盘后清除；启动最多恢复32个，积压上限1000。
只补齐已证明匹配的字节前缀，支持UTF-8字符中间退出；外部编辑冲突保留原文件并阻止追加。
不重写长日志，也不把意图作为检索证据；观测接口 projection_repair 仅给数量和最早时间。
pending/running/DLQ正文合计上限1000，保留最多1000条无正文完成回执；DLQ不自动重放。
身份整合按冻结episode ID集合去重；先保存派生执行计划，再用乐观比较写入身份，
随后提交证据标记。重启复用同一计划，不重复调用模型；中途出现新身份或画像时停止旧计划，
进入有界重试/DLQ，不覆盖用户更新。隔离来源（含混合来源列表）不进入整合。
执行计划只在恢复DB暂存，完成清正文，不参与检索。
反思按mid ID集合持久去重，已存在episode时仅补齐晋升血缘；核验实际episode与mid文件后收口。
核心合并保留source_mid_ids，计数从未固化的canonical证据重建，避免重放累加。
模型格式失败进入有界重试/DLQ（每次最多3次解析调用，任务最多3次尝试）。其余慢任务仍为内存态。
摘要重放遇到已有mid时仍补办下游；必须读回实际mid后才能完成任务。情绪段落关闭时
先持久化反思任务再清缓冲，重复mid不重复增加段落或平静轮计数；空摘要进入有限重试。
`GET /observability/memory-task-outbox`（state.read）只读状态计数、
最早积压时间和限额。其余整合任务的恢复覆盖仍见第一轮交付未验收项。
同接口的by_task_type区分任务种类，turn_manifest分别统计接收、关键写入、证据完成/
不需要证据、索引待补与慢任务待处理/完成；只覆盖保留的回执，不暴露正文、路径或turnID。
详细故障注入与恢复边界见 [第一轮故障矩阵](refactors/round1-fault-matrix.md)。
既有每日 memory_janitor 从 canonical episodic 和近30天 event_log 补回缺失向量，
每个scope每轮最多10项，不清空其他来源；隔离来源不参与恢复。失败保留缺口待下轮，
不把恢复当作新发生的事实。`GET /fixation/status`（memory.read）的 fixation_state 中
janitor_vector_repair 返回检查时间、缺失/尝试/完成/剩余数量与批次上限，不暴露正文。

329：动态事实时效复用 scoped profile 的 `temporal_facts`，不新建记忆库。
真实 owner 的明确自述在 capture 后幂等追加；fetch 在原检索后按发生时间、证据权威、
生效/失效与替代关系投影当前状态，原始历史不删。计划、推断、外部来源、低置信语音
不覆盖当前事实；压缩或晚入库不能把旧状态重新升级。metadata-only 观测为
`GET /memory/{user_id}/temporal-facts?char_id=...`（`memory.read`）。边界、前向兼容、
回滚和验证见 [329 交付](refactors/329-memory-temporality-and-read-reliability.md)。
管理员原有 profile 地点/职业编辑保留明确优先更新语义；画像/情景/dossier 工具与
聊天检索共用时效投影。被撤回的来源不再作为当前依据，证据不可用则未知。

工单 286：mid_term 存储合同不变；prompt 只补充本轮所选 history 未覆盖的来源回合。
有 source_turn_id 时精确去重，缺少血缘时仅过滤可证实的正文重复，不按整个历史时间跨度
删掉中间未选中的回合。按 occurred_at 排序（旧数据回退 ts），逐条完整日期时间，
最多8条/1200字符，不截断半条概要；保留最近能容纳的条目并以发生时间升序展示。
派生概要明确可能有偏差；原始记录与既有12h过期/20条存储上限不变。

收藏小本本是用户/角色隔离的原话快照与笔记，写入 provenance，整本不参与常驻召回；来源遗忘与删除收藏独立，见 [quote-notebook.md](quote-notebook.md)。

饮食证据独立台账、明确覆盖及口味投影见 [food-memory.md](food-memory.md)。写入带 provenance，梦境/群聊/web echo/低置信度 ASR 不进入记录；迁移默认 dry-run。

## Character topic dossiers (Brief 258)

The current storage, authority, grant, invalidation, coexistence and rollback
contract is in [character-memory-dossiers.md](character-memory-dossiers.md).
Dossiers are derived Reality-scoped state: they cite event evidence but never
write their summaries back into the evidence ledger or legacy memory writers.
Storage, bounded chat recall/tools, the silent maintenance worker, and the admin
control plane are implemented. The feature is default-off; production enablement
remains gated by Brief 259 A-C and the separately authorized Brief 258 F rollout.

Brief 259 now has a redacted inventory, a per-source-item processing ledger in
the scoped dossier store, resumable store-level manifest state, verified
offline-backup gate, recovery-drill helper, and an admin-only bounded event-log
apply endpoint. The inventory reports separate evidence / derived / archive
denominators, ingest time ranges, lineage-missing counts, and a 30-day first-
night candidate cut versus remaining history. Creating a dry-run manifest
enumerates event_store / event_log / mid_term / episodic / storyline / identity
identities into `source_items` without copying prose. Bounded claims take a
stably ordered slice, inspect already-linked dossiers by evidence ID (not
title), and recover expired leases from durable receipts before retry. The apply
path can admit one same-scope dossier pass using the configured cheap
`便宜小模型grok-see` preset. Isolated same-character side-chain calibration
records latency, estimated tokens, retry rate, structural quality flags and a
rate band with quota/failure/foreground headroom; it never applies patches or
admits production first-night. Claims freeze a first-night range
(correction → active theme → recent 30-day candidates → remaining) and keep a
cold-theme share so remaining history is not starved. Production admission is a
separate freeze: go-live date, timezone, first-night manifest, range totals,
character grant, preset, call/token/cost hard budgets, morning stop, and
verified-snapshot restore strategy. `action=run` remains blocked until that
record exists; admission itself does not enable the scheduler or send a
conversation message. The explicit first-night runner (`action=run`) uses
`run_operator_pass` so a disabled scheduler can still execute one bounded
same-scope pass; it keeps pause, grant, budget, backoff and foreground
yielding, records a metadata-only `last_closeout`, and never treats
excluded/deferred as understood. A later claimed attempt reopens a failed
work session for the same task instead of treating it as terminal, and the
maintenance request includes a user turn. After a terminal failed first-night
task, a later operator pass opens a new claimable task; leftover dossier
backlog is not reported as understood. Isolated inventory counts are not a
production scan, and this runner still needs a real first-night plus
next-morning check before Brief 259 D is accepted.

## 资料接续回执（2026-09-13）

经用户授权，owner 上传与生活记录增加有界自动投影；主动工具 safe_summary 增加 24 小时历史参考。
这替代下文 Brief 228 的“完全不自动注入”旧约束，但仍不直接写 history/event_log/episodic/identity。
context_continuity 使用独立 per-owner/char SQLite 回执与有界结果表，250ms 锁等待、事务写入、
state.read 无正文观测。模型成功评估与用户可见回复分别记账；源记录更正/撤回优先。
完整范围见 [资料接续](media-continuity-2026-09-13.md)。

## API 思考存档与记忆隔离（2026-09-09）

按用户明确要求，API 实际返回的思考默认存入独立 SQLite archive；此前“思考永不落盘”
约束改为“不进入对话记忆、检索、prompt 回流或广播”。该 archive 不是 identity/episodic/
mid_term 写入点，不参加 provenance 固化链。sandbox 路径、250ms SQLite 写锁等待、
admin-only 列表/详情接口与失败语义见 `model-presets.md`。保留期无限，不自动删除。

## Memory Event 01: scope-safe retention

The episodic/profile read tools require the current `uid + char_id` scope. The
dispatcher passes that scope explicitly and rejects an empty scope before a
reader runs; no non-default character may fall back to the configured default.

Event-log retention is likewise character-scoped. `cleanup_event_log()` takes
an explicit `char_id`, and scheduler maintenance enumerates all registered
characters. Each character is cleaned independently so one failed bucket does
not prevent retention for the others. Archive windows, rotation counts, and
full-log size limits are unchanged.

## Memory Event 02: evidence ledger schema

`core/memory/event_store.py` is an append-only, scoped evidence ledger. Each
`MemoryScope.reality_scope(uid, char_id)` resolves to its own SQLite file via
the resolver. The public adapter accepts `EventRecord`/mapping values and
returns structured append results; it does not expose SQL and is not wired into
`capture_turn`, `event_log`, `vector_store`, or prompt construction.

Schema version and table health are available through the read-only
`GET /memory/{user_id}/event-store?char_id=...` projection under the existing
`memory.read` scope. A missing ledger is reported without creating a file;
corrupt or unsupported databases fail closed with a status error.

## Memory Event 03: reality dual-write

`capture_turn()` now generates stable `{turn_id}:user` and `{turn_id}:assistant`
event IDs and appends them to the scoped ledger in addition to the existing
short-term/event-log writes. Trigger turns append the assistant event only.
The ledger keeps the frozen scope, channel/source, raw user text, visible
assistant text, memory-cleaned text, and media filename/hash references; it
does not store OCR descriptions as media evidence.

Ledger failure is fail-open for the existing send, short-term, event-log, and
slow-queue paths, while emitting a redacted runtime signal. Process-local
write health is exposed at `GET /observability/memory-event-ledger` under
`state.read`; it reports success rate, failures, and character/realm counts
without event content or user IDs. This phase does not add prompt retrieval or
change memory ranking.

## Memory Event 04: evidence query observability

`GET /memory-events/search`, `GET /memory-events/{event_id}`, its deterministic
`/window` and `/related` projections, plus `GET /memory-events/query-trace`,
form a read-only admin observability surface under `memory.read`. Every query
requires an explicit `uid + char_id + realm=reality` scope; the router validates
the character ID and every SQLite predicate includes that frozen scope. A
missing event in another user, character, or realm is therefore indistinguishable
from an ordinary `event_not_found` response.

## Memory Event 05: derived-memory lineage

`source_event_ids` is the primary evidence lineage field for newly written
mid-term and episodic memories. `source_turn_id` and `source_mid_ids` remain
compatibility fields only. Reflection copies the event IDs from its mid-term
snapshot, so mid-term expiry cannot break an episodic record's route to raw
evidence. Evicted episodic snapshots retain the same IDs in
`storyline_inbox.json`; the weekly storyline aggregator passes their union to
new append-only node `source_ids`.

Every derived write records its source event range in the fail-open provenance
ledger. `GET /memory-events/lineage/episodes/{episode_id}` and
`GET /memory-events/lineage/storyline/{arc_id}/nodes/{node_id}` resolve only
stored IDs under `memory.read`; they never infer a relationship from summary
text. Missing events and records predating this field return `legacy_unknown`.
`GET /memory-events/lineage/dry-run` reports only deterministic backfill
candidates and never modifies stored data. Storyline nodes remain append-only,
so legacy nodes are not backfilled.

The query adapter never initializes, migrates, or writes the ledger database.
It reads evidence fields and safe metadata, omits the raw transport payload,
and projects media references through the `kind` / `filename` / `sha256`
allowlist so local paths and credentials do not escape. Results are bounded:
the context window is capped at 50 entries on either side, lists at 100, and
search/related pagination uses validated opaque cursors. Corrupt or unsupported
ledgers fail closed for this observability request only.

Each lookup appends a redacted, per-scope query trace recording only timestamp,
query type, hit count, truncation reason, outcome, and the frozen `uid`,
character, and realm scope. It
never records search text, event IDs, raw evidence, payloads, tokens, or paths.
The trace endpoint is the required read-only projection for this new persisted
audit state. These endpoints are admin-panel observability only: they do not
feed Reality/Dream prompts, memory ranking, chat, or the role tool loop.

## Memory Event 07: deterministic evidence edges

The scoped evidence ledger writes only deterministic, system-origin relation
edges in the same SQLite transaction as an event. `previous`/`next` are
limited to one `uid + char_id + realm + stream`; the normal owner turn
produces `same_turn` and `reply_to` for its stored user/assistant pair.
`triggered_by`, `derived_from`, `correction_of`, and `media_of` require an
explicit stored event ID in the same ledger. No edge uses an LLM or text
matching, and external stimulus or media references are not forged into event
nodes merely to create an edge.

At the same turn boundary, controlled `tag_rules` tags are computed once and
stored in `event_topics` for each successfully appended turn event. This is
rule-only, fail-open metadata: a topic write failure cannot affect message
evidence, and model-proposed relations never become deterministic topics.
`related` keeps its legacy first relation fields and also returns `relations[]`
for every relation between a returned neighbour pair.

Every edge carries `from_event_id`, `to_event_id`, `relation_type`,
`origin=system`, `confidence=1`, `created_at`, and its schema version. Both
endpoints must exist in the frozen scope/realm before insertion, so a failed
event write rolls its edges back too. Event deletion/redaction never retargets
an edge; read projections retain it as `dangling` when an endpoint is absent.

`get_related_events` remains a bounded, depth-one read of these stored edges.
`GET /observability/memory-event-edges?uid=...&char_id=...` (under
`state.read`) exposes relation counts, dangling endpoints, duplicate writes,
and failed edge writes without returning evidence text.

## Memory Event 08: model edge proposals

`event_edge_proposer` is a disabled-by-default scheduler maintenance task. It
submits only a bounded, one-scope reality event window to the configured
`event_edge_proposer` model category and accepts strict JSON candidates for
`same_topic`, `follows_up`, `possible_cause`, `contradicts`, or `supports`.
Candidates are written to `event_edge_proposals` with their model/preset/version,
prompt hash, confidence, short reason, timestamp, and `proposed` status. They
are never read by prompts, `event_log`, short-term memory, episodic memory,
identity, deterministic `event_edges`, or recall.

The scheduler discovers only existing, healthy canonical `.sqlite3` ledgers;
it never creates a ledger while scanning character directories. Each eligible
scope, including lock acquisition and the model call, is bounded by
`scope_timeout_seconds` (default 30 seconds). The same scoped SQLite ledger
persists proposal-run accounting, so per-scope cooldown and daily call/token
budgets survive restart. Parse, timeout, scope, and write failures record a
content-free run result and write no candidate.
`GET /observability/memory-event-edge-proposals?uid=...&char_id=...` requires
`state.read` and returns only run, candidate, failure, daily budget,
relation-type, and process-local discovery/timeout counters.
`possible_cause` remains explicitly tentative; there is no acceptance or
review workflow in this phase.

## Memory Event 09: shadow recall rollout

`event_shadow_recall` runs a bounded, read-only query against the reality event
ledger in parallel with the existing episodic/event-log recall. It is disabled
globally by default; `uids` and `char_ids` are optional hot-reload allowlists
for a small grey rollout. Any enabled scope still sends only the legacy recall
result to the model.

The shadow trace is appended to the existing `recall_trace` record and contains
seed/new `event_id`s plus counts, approximate character/token budgets, explicit
event-level and turn-level overlap/coverage, mapped versus unmapped legacy
results, lexical relevance followed by temporal seed ordering, scope rejection count, and truncation or
timeout/error status. Episodic/vector IDs are never compared directly:
`source_event_ids` map at event level and event-log `turn_id` maps to the
events in that turn. The compatibility `overlap_rate` is the event-level
metric only. It never contains event evidence, never creates a memory write,
and never enters prompt layers, consolidation, Dream, Stage, or
source-isolated turns. The hard timeout is fail-open: a timeout or error leaves
the old path unchanged; a cancellation flag and single active worker prevent
timed-out jobs from accumulating lock-holding work.

`GET /observability/memory-event-shadow-recall?uid=...&char_id=...` (scope
`state.read`) returns the content-free per-day shadow metrics. The existing
read-only Memory Event tools remain the explicit second-phase path: only an
active owner Path C function-calling turn can request event evidence, while
automatic shadow results remain disabled for prompt injection.

T7 unified candidate (2026-12-02): `event_recall.fetch` provides the prepared
primary reader; Shadow uses its same selection and renderer. Event Store is the
evidence authority. Existing sqlite-vec candidates are admitted by actual event
or turn identity before K; derived narratives require every lineage reference to
resolve under the same scope/source/time/withdrawal snapshot. Existing M4 ranking,
buckets, two-hop selection, explicit spontaneous selection and narrative formatting
are shared domain functions, with no alternate legacy reader on failure. Dossier
composition reuses its accepted visibility owner and suppression policy. Bounded
raw excerpts reserve space for multiple seeds and retain matching canonical text.
Only evidence actually rendered contributes coverage; trace ID truncation follows
the full lineage comparison. Historical forensic search remains literal.

Lexical n-gram postings now live in a rebuildable FTS projection inside the ledger.
Startup prepares existing ledgers before traffic; append, withdrawal and restore
update dirty postings in the evidence transaction. Queries never tokenize a corpus
or create an index. Startup also initializes semantic dependencies and prepares
existing index key metadata before the hard local query budget. A bounded 32-index
metadata cache checks file identity/revision on reuse; it contains no vectors or
visibility proof. Canonical admission is always fresh. Windows timers recheck the
original precise wall-clock deadline after early wakeups; completion after that
deadline still fails. The existing state.read observation adds semantic readiness,
derived rejection and trace truncation metadata. Budgets, rollout settings and
retirement thresholds are unchanged; the formal Reality primary remains unchanged
until authorized T7-C composition.

`scripts/migrate_event_recall.py` defaults to dry-run against a verified restored
copy or an explicitly selected installation. Apply requires an offline installation
and a new verified inventory backup. Unknown source/time, unparseable boundaries
and conflicts retain immutable source bytes and digest-linked holds in
`memory_migration_sources` / `memory_migration_holds`, outside the events namespace.
Exact turn/mid lineage is backfilled; unresolved derived records retain preimages
and become inactive. CAS and preservation receipts make retries safe. Existing
`GET /observability/memory-event-migration` reports preservation counts and reasons,
never bodies. Unresolved holds do not satisfy the original migration gate.

The CLI's explicit `--rebuild-semantic` phase fills missing canonical projections
through the configured embedding provider, without creating conversations. Existing
exact keys are reused, unresolved projections pruned, completed batches resumable;
web projections are retained. Explicit maintenance atomically upgrades the same
sqlite-vec table into physical source partitions while retaining vector bytes;
reads and chat writes never perform that upgrade. Canonical admission still precedes
K in each partition, using the same exact L2 distance and quotas. Incremental capture indexes committed canonical turn
text. Long projection inputs use complete UTF-8 chunks of at most 4096 bytes and
weighted normalized dense pooling into one actual source key; no tail is discarded
and no chunk ID becomes evidence. This bounds inputs below the installed BGE-M3
model's [8192-token sequence length](https://huggingface.co/BAAI/bge-m3); it is an
internal projection bound, not a recall threshold or provider-specific fallback.
See the [T7 implementation and authorization boundary](refactors/migration-cutover-t7.md).

T7-A/B (2026-12-01): hidden/tombstoned events expose no topics as well as no
payload. Shadow excludes them at seed/window/related admission; trace and
the existing observability records include `withdrawn_event_count`, the
distinct withdrawn IDs encountered by that bounded query, not a global
deletion count. Older traces may omit the counter. The primary recall path
is unchanged; see [T7 findings and remaining gates](refactors/migration-cutover-t7.md).

The conversation recovery owner writes archive v2 with canonical JSON
SHA-256 and uid/char_id/realm/turn_id binding. Detail/restore/repair reject
unknown versions, corrupt checksums and mismatched scope before applying
recovery. SHA detects corruption and does not replace authorization. Legal
v1 remains an explicit unsealed archive contract, never a recall fallback;
it is not rewritten on read. Both versions still have formal legacy log
parser/path consumers, so these dependencies cannot yet be retired.

T7-B review (2026-12-02): search and window/related candidate selection now
exclude durable hidden turns and tombstones before sorting, LIMIT and cursor
creation. One query reads one recovery-owned visibility snapshot in recovery
then ledger lock order; direct authorized ID diagnosis still masks tombstones.
Archive checksum and top-level scope are supplemented by projection reference
validation before writes. Only scoped day-log roots and blocks are accepted;
legal frozen uid-only archive references restore into the canonical day root,
including old Windows relative separators, without recreating retired roots.
See [review evidence](refactors/migration-cutover-t7b-review.md).

## Memory Event retirement drafts (2026-09-18)

event_store remains evidence. The current recall path is still episodic /
event-log / vector. Shadow recall and unreviewed edge proposals stay in
`recall_trace` / proposal tables and never become a prompt layer. Duplicate
storage is not a reason to delete the old recall path.

`GET /observability/memory-event-shadow-recall` and
`GET /observability/memory-event-migration` now project a content-free
`retirement_draft`. `used_as_gate` is always false and `meets_draft` stays
false while `status=pending_approval`. `numeric_ready` only says the sample
matches the draft numbers; it cannot switch recall, apply migration, or
delete Markdown.

Draft denominators:

| metric | denominator | draft threshold | window | rollback |
|---|---|---|---|---|
| shadow coverage | `event_coverage = \|overlap_events\| / \|old_mapped_event_count\|`; never `old_result_count` or `new_event_count` | average ≥ 0.80 on completed (`status=ok`) rows that have mapped old events | 14 days and at least 20 completed calls | turn the flag off or clear allowlists; timeout/busy/cancelled stay fail-open |
| unmapped legacy | residual = `old_unmapped_count - comparison_scope_rejections`, rate over `old_result_count` | residual rate ≤ 0.15 | same 14-day completed sample | keep legacy recall; isolated `web`/`dream_echo`/`coplay` and scope mismatches are expected unmapped, not residuals |
| fallback hit rate | `timeout + busy + cancelled` over non-disabled observability calls | ≤ 0.05 | same scan of real (non-disabled) traces | immediate legacy path after config reload |
| migration completeness | `event_migration_state` `plan_total`; artifacts stay `inventory_only` | `status=completed`, `next_offset >= total`, `failed=0`, `conflict=0`, `would_write=0`, not indeterminate | per-scope apply batches | Markdown fallback remains; dry-run default; tombstone is not physical delete |

These drafts stay open until an explicit retirement decision reuses the same
denominators. Existing business ledgers keep their own authorities; I does
not add a universal ledger.

## Memory Event 10: legacy migration, retention, and forget semantics

`scripts/migrate_memory_events.py --uid <uid> --char-id <char_id>` defaults to
a read-only dry run. It scans the union of canonical per-character and legacy
uid-only Markdown `event_log` directories, deduplicates deterministic
turn/actor IDs, and reports per-source coverage alongside total, parsed,
malformed, `legacy_unknown`, duplicate, and conflict counts. Per-message
`speaker`/`turn_id` metadata is parsed within each Markdown block, so a normal
user-plus-assistant turn imports both actors without guessing. Short-term,
mid-term, episodic, and storyline stores are explicitly `inventory_only`:
their current/legacy item counts are reported but they are never imported as
ledger events. Unknown Markdown blocks keep only a stable
`filename#sha256-prefix` reference in the evidence ledger; the migrator never
guesses actor, original time, or causality.

`--apply` requires a new, verified offline `backup-state` snapshot on an
explicit protected volume. It imports at most one bounded batch per invocation
and persists content-free progress at `event_migration_state.json`; reruns use
deterministic IDs, so interruption is safe and old Markdown fallback remains
available if migration fails. `GET /observability/memory-event-migration`
(`state.read`) exposes only counters, source coverage, inventory summaries,
status, and a `retirement_draft` that is not a gate, never source text or
local paths.

Retention is explicit: ledger rows retain raw text, media references and their
hash/description metadata; old Markdown day files and full-log rotations are
gzip archives. `DELETE /memory-events/{event_id}` is an idempotent tombstone,
not a physical delete: it clears raw/visible/memory text and media references,
preserves event identity, timing/provenance fields, relation edges, and any
derived-memory lineage. Derived memories are marked for manual review rather
than silently rewritten. The old broad `DELETE /memory/{uid}/event-log/{date}`
endpoint returns `409 physical_delete_disabled_pending_owner_policy`. No
physical deletion of evidence or media is available until the owner confirms a
separate retention/forget policy.

## Memory Event repairs: hot path, media, lineage, and source visibility

The Reality ledger's synchronous append path only queries the new event's two
adjacent neighbours in its `(stream, source)` partition and the current turn.
Ordering is always `(occurred_at, seq, event_id)`. A late insert removes only
the displaced `previous`/`next` pair before writing its replacements; duplicate
event IDs repair only that event's local neighbourhood. Full-ledger edge repair
is not a chat-path operation. `GET /observability/memory-event-ledger` includes
content-free append/edge timing, query-count, changed-edge, busy-budget and
source-rejection metrics. SQLite waits are capped at 250 ms and failures remain
fail-open for the existing short-term, event-log and visible-send paths.

QQ media dual-write preserves the user caption as `raw_text`; OCR and document
extraction remain only in `memory_text`. Image/file evidence stores only a safe
`kind`, basename, SHA-256 and availability state, never a download URL, local
path, QQ token or extracted text. Desktop/mobile upload behavior is unchanged.

Weekly storyline aggregation assigns evidence-bearing episodic/inbox material
short `material_id`s. An `append_node` may select only IDs from that batch; code
expands them to the node's stored `source_ids`. Invalid/missing/duplicate IDs
reject the whole LLM batch without advancing the cursor or clearing inbox.
Nodes based solely on legacy event-log text use an explicit empty source list
and resolve as `legacy_unknown`; historic nodes are never backfilled.

`web`, `dream_echo`, and `coplay` are source-isolated ledger evidence. The
shared source policy excludes them from default event query, role-tool and
shadow-recall reads, and includes source in deterministic adjacency partitioning.
An administrator with `memory.read` can inspect one isolated source only by
supplying the explicit `source` parameter; projections always retain the source
label. Source isolation remains a forensic/read boundary and does not delete
the original evidence.

## Path truth census（writer / read / history / prompt boundary）

代码 writer 是实现 authority；下表把运行时写入、兼容读取和 forensic 观测分开。表中的旧路径
不是新的写入建议；audit / trace 内容即使可由管理面读取，也永不直接进入 prompt。

| logical data | canonical writer path/accessor | compatibility read fallback | historical/retired path | prompt eligibility |
|---|---|---|---|---|
| short-term history | `data/runtime/memory/{char_id}/{uid}/history.json`；`core/memory/short_term.py` / `path_resolver` | `data/history/{uid}.json` | uid-only history layout | 经过 scrub、speaker grouping 和 budget 后可进入 layer 9 |
| event log | `data/runtime/memory/{char_id}/{uid}/event_log/{date}.md`；`core/memory/event_log.py` | `data/event_log/{uid}/{date}.md` 仅冻结的历史默认角色可 union 读取；freeze 记录在 `data/runtime/memory/global/{uid}/legacy_event_log_owner.json` | 旧 uid-only event-log tree；旧 `full_log.md` 只供导出 | 仅经 `event_log.search()` / 时间召回；trigger stub、source-isolated blocks 和被过滤内容不可进入；非归属角色不得把 uid-only 树注入 Reality prompt |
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
| shadow recall | `core.memory.event_shadow_recall` | recall_trace date + mapped event/turn IDs | daily traces; observability scans 31d | `GET /observability/memory-event-shadow-recall` |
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

## 多角色记忆隔离（P0 审计 2026-06-04）

### P0 不变量（已验收，所有测试绿）

以下为 P0 Final Gate 通过后的已落地契约：

| 不变量 | 验收来源 |
|---|---|
| `pipeline.context.fetch()` 所有读路径均透传 `active_character_id` 作为 `char_id` | T-01 / test_pipeline_read_scope.py |
| `pipeline.effects.capture_critical()` → `capture_turn()` 写 short_term + event_log 均使用 active char_id | T-02 / test_pipeline_write_scope.py |
| `slow_queue` payload 携带入队时的 char_id 快照；handler 透传至各 writer | T-03 / test_slow_queue_char_scope.py |
| `mood_state.update/get_current` 均通过 active char_id 隔离，path 不含 uid | T-04 / test_mood_state_char_scope.py |
| `impression_store` / `distill_impression` 读写均按 char_id 路由 | T-05 / test_impression_char_scope.py |
| `dream_pipeline` 入梦时冻结 `dream_state.char_id`；close/summary/impression/afterglow 均使用 session char_id，不读 active_character | T-05.5 / test_dream_session_char_scope.py |
| `hidden_state_store` / `afterglow_residue` / `integrate_afterglow_and_save` 均按 char_id 路由 | T-06 / test_hidden_state_char_scope.py |
| `_refresh_character_if_needed()` fail-loud：active_character 缺失/空/非法 → 抛 ValueError；character 保持原值；不写 short_term/event_log；不入队 slow_queue；不更新 mood | T-07 / test_active_character_fail_loud.py |
| 内容级隔离 A/B：yexuan 写入内容不出现在 character_b fetch_context 返回值，反之亦然 | P0 Final / test_memory_isolation_p0_final.py |
| 内容级隔离 C：yexuan afterglow 不污染 character_b hidden_state bucket | P0 Final / test_memory_isolation_p0_final.py |
| 内容级隔离 D：入梦 active=yexuan → 切 active=character_b → close → summary/impression 仍写 yexuan 桶 | P0 Final / test_memory_isolation_p0_final.py |

### P0 Final 审计调用点分类（2026-06-04，状态核对 2026-06-11）

| 调用点 | 文件 | 类别 | 说明 |
|---|---|---|---|
| `data_paths.py` 所有方法签名 `char_id: str = DEFAULT_CHAR_ID` | `core/data_paths.py` | **legacy/test 兼容层** | 签名默认值供旧代码 / 测试向后兼容；生产主链路调用方均显式传 char_id。`DEFAULT_CHAR_ID` 是 `_DEFAULT_CHAR_ID`（import 时冻结自 `character.default`）的公开导出别名——Brief 25 §3 P1 起，全仓其余 `char_id: str = "yexuan"` 默认参数已统一改为 `from core.data_paths import DEFAULT_CHAR_ID` + `char_id: str = DEFAULT_CHAR_ID`，不再各自硬编码字面量 |
| `_get_char_id_from_payload` fallback `"yexuan"` | `core/pipeline.py` / `core/memory/fixation_pipeline.py` | **DLQ 兼容层** | 仅在 DLQ 残留任务缺 char_id 时触发，WARN 日志可见，不静默 |
| `mood.py GET /state` fallback `"yexuan"` | `admin/routers/mood.py` | ~~admin/debug~~ **✅ 已修复 P1-0F.2** | `_active_char_id()` fail-loud，不再 fallback yexuan；无写路径 |
| `hidden_state_debug.py` 读 active_char_id | `admin/routers/hidden_state_debug.py` | **admin/debug，可接受** | fail-loud：active 空则 ValueError，不 fallback |
| `admin/routers/memory.py` `short_term.load/clear` | `admin/routers/memory.py` | ~~P1 TODO~~ **✅ 已修复 P1-0C** | `_resolve_char_id()` fail-loud：active 空则 503，char_id 非法则 422 |
| `admin/routers/users.py` `user_profile.load/save` | `admin/routers/users.py` | ~~P1 TODO~~ **✅ 已修复 P1-0E** | `_resolve_char_id()` fail-loud：active 空则 503，char_id 非法则 422 |
| `main.py` `_reply_with_tool_result` 读 short_term + user_profile | `main.py` | ~~P1 TODO~~ **✅ 已修复 P1-0A** | 使用 `frozen_scope.character_id`（N1 scope freeze）；fallback 到 `_active_character_id` |
| `core/garden/manager.py` `get_current()` 无 char_id | `core/garden/manager.py` | ~~P1 TODO~~ **✅ 已修复 P1-0F** | `get_current(char_id=char_id)` 显式传入 |

### 已落地基础设施（P0 后补齐，2026-06-11 核对）

以下曾为 P1 TODO，当前已实现：

- **`MemoryScope` dataclass**（`core/memory/scope.py`）：frozen dataclass，字段 `uid / domain / character_id / world_id`；`__post_init__` fail-loud 校验；`to_payload` / `from_payload` 供慢队列序列化；`require_character_id()` 守卫函数。
- **path_resolver**（`core/memory/path_resolver.py`）：统一路径构造入口；`test_memory_direct_path_lint.py` 覆盖 `user_memory_root(...)` 直调门禁。
- **慢队列 scope payload**：`summarize_to_midterm` 及后续 handler 均在入队时携带 `char_id` 快照，handler 透传至写入层。
- **`user_facts` 全局域拆分**：跨角色通用事实（姓名、生日等）已归入 global scope，不再混在 per-char 的 `user_profile` 内。
- **`health_state` 全局域**：`data/runtime/memory/global/{uid}/health_state.json` 保存 uid-only 的睡眠、心率、手机传感与 `last_period_date`；后者仅接受 `YYYY-MM-DD`，旧 profile 值只作一次性兼容导入。
- **R3 CI 门禁**（2026-06-11）：`tests/test_r3_scope_lint.py` — core/ 不得新增 `char_id="yexuan"` 函数默认参数或裸 `data/` 路径构造；`tests/test_r3_memory_scope_cleanup_contract.py` — 迁移目标文件仍有违规时通过（文件清理后失败，提示移除 allowlist 条目）；admin/ 不得新增 char_id 默认参数。

### 残余工作（P0 范围外，2026-06-11 核对）

以下问题已知且已隔离，**不属于 P0 blocker**（不产生新串味存储写入）。编号保持原序以便 git blame 追溯。

1. ✅ **CI grep 门禁** — 已落地 `tests/test_r3_scope_lint.py`（R3-CI，2026-06-10）：core/ 不得新增 `char_id="yexuan"` 函数默认参数或裸 `data/` 路径构造；现有违规文件列入 allowlist（含原因注释）。`tests/test_r3_memory_scope_cleanup_contract.py`（R3-cleanup，2026-06-11）追踪 allowlist 清理进度并守卫 admin/ 不引入新违规。

2. ✅ **路径构造门禁** — 已落地 `tests/test_r3_scope_lint.py`（R3-CI，2026-06-10）：覆盖 `Path("data/...")` / `f"data/...` / `"data/" +` 三种模式；Dream scenario loader 已改走 userdata-first `DataPaths` 分层，不再需要裸 `data/` 路径豁免。

3. ✅ **`main.py._reply_with_tool_result` reader bypass** — 已修复（P1-0A）：优先使用 `frozen_scope.character_id`（N1 scope freeze），无 frozen_scope 时 fallback 到 `_active_character_id`；两条路径均显式传 char_id。

4. ✅ **`core/garden/manager.py` mood 读取** — 已修复（P1-0F）：`auto_water_tick()` / `force_water()` 均调用 `get_current(char_id=char_id)`，char_id 由调用方传入。

5. ✅ **`admin/routers/memory.py` char_id 兼容** — 已修复（P1-0C）：`_resolve_char_id()` helper：char_id=None 时读 active_prompt_assets，非法 char_id 返回 422，active 空返回 503；永不 fallback yexuan。

6. ✅ **`admin/routers/users.py` char_id 兼容** — 已修复（P1-0E）：同上，`_resolve_char_id()` fail-loud。

7. ✅ **`hidden_state_decay` 仅处理 active 角色** — 已修复（P1-0G）：`_check_hidden_state_decay()` 遍历 `get_registry().list_all("character")` 所有注册角色，不依赖 active_character。

8. ✅ **`user_facts` global 拆分** — 已完成（P1-4）：跨角色通用事实归入 global scope；`pipeline.fetch_context` / `build_prompt` 已注入。

9. **旧 uid-only 数据迁移**（R3-followup）— 旧 `data/history/{uid}.json`、`data/event_log/{uid}/` 等 legacy 文件未自动迁移至 `data/runtime/memory/{char_id}/{uid}/`。干跑脚本见 `scripts/migrate_uid_only_memory_dry_run.py`；实际迁移待定。event_log 旧树的读取资格已按冻结历史默认角色收口，不等于已完成物理迁移，也不授权删除旧日志。

10. ✅ **`dream_state` 物理路径 v1** — `_LAYOUT_DREAM="v1"` 已走 `runtime/dreams/{char_id}/state/...`，legacy 兼容期完成。

11. ✅ **`ShortTermMemory` 类方法默认值** — 已修复（Brief 25 §3 P1）：`ShortTermMemory.load/clear/append/get_history` 及模块级同名函数改为 `char_id: str = DEFAULT_CHAR_ID`（`core/data_paths.DEFAULT_CHAR_ID`），不再硬编码 `"yexuan"`；`test_r3_scope_lint.py` CHAR_ID_DEFAULT_ALLOWLIST 已相应清空（仅剩 `core/data_paths.py` 与 `core/dream/dream_pipeline.py` 的 `enter_dream()` 功能性网关）。

12. **轮级 scope freeze 尚未统一**（R3-followup）— `fetch_context / build_prompt / post_process` 各自接收独立 `char_id` 参数，未在轮入口处构造单一 `MemoryScope` 贯穿全程。极短窗口期内 active_character 切换时各步骤 char_id 可能不一致。建议：在 `Pipeline._run_turn()` 顶端一次性构造 `MemoryScope.reality_scope(uid, active_char_id)` 并向下传递。

> **最近核对**：2026-06-11。第 1–8、10 项已全部落地；第 9、11、12 项为已知 followup，不影响 P0 隔离结论。
> **2026-07-06 更新**：第 11 项已随 Brief 25 §3 P1 落地（`DEFAULT_CHAR_ID` 全仓迁移），CHAR_ID_DEFAULT_ALLOWLIST 从 ~25 个文件缩到仅 `core/data_paths.py` + `core/dream/dream_pipeline.py`。

### `user_facts` 写入者（2026-07-18，Brief 89）

`update_user_facts(uid, patch)` 是唯一落盘入口（带 ALLOWED/DENIED 名单），但调用方
曾经只有 admin 手写（`admin/routers/users.py` 的 `PATCH /{user_id}/pronoun`）——
宪章有 `user_facts` 席位，主链零自动写入者。Brief 89 给两个既有 LLM 固化点加了
可选输出段分流（不新增 LLM 调用）：

- **`consolidate_to_identity`**（`core/memory/fixation_pipeline.py`）：identity
  合成 prompt 增加可选顶层字段 `global_facts: [{key, value}]`，与 9 维校验分开
  解析（该段格式错误不影响 identity 主产物）。
- **`event_log_salvage`**（`core/scheduler/triggers/event_log_salvage.py`）：抢救
  prompt 输出改为 `{"important_facts_ops": [...], "global_facts": [...]}`，
  `global_facts` 段同样可选、独立解析。

两处均通过共享入口 `user_facts.apply_global_facts_patch(uid, char_id, items,
trigger_signal=)` 落盘：每次 run ≤3 条（超出截断）、同值跳过（不留 provenance
噪音）、写入走 `update_user_facts`（`rejected_keys` 非空时 `logger.warning`，
观测 prompt 侧排除是否漏）、成功写入的 key 各记一条
`provenance_log.append(artifact="user_facts", field=<key>, ...)`——`user_facts`
是 global scope 无 char_id，provenance 落 uid 维度，`char_id` 取发起固化/抢救
的角色。观测端点：`GET /{user_id}/facts`（`admin/routers/users.py`，只读，返回
完整 facts）。

---

## Reality 输出 Scrub 契约（R6-B，2026-06-10）

> **核心规则：任何写入 short_term / event_log 的现实 assistant 文本必须经过 `scrub_reality_output_text`。**
> 权威 scrub 点是 `capture_turn`（`core/memory/fixation_pipeline.py`）；上游预清洗（main.py、turn_sink）是 defense-in-depth。

| 路径 | 分类 | 处理 |
|---|---|---|
| QQ / desktop / mobile 用户可见输出 | REALITY_VISIBLE | 只用 `strip_render_tags`；**保留**动作描写 |
| short_term / event_log / mid_term / episodic | REALITY_MEMORY | `scrub_reality_output_text`（由 `capture_turn` 权威执行） |
| Dream 模式输出 | DREAM_VISIBLE | 不经过任何 reality scrub |

**不变量（由 `tests/test_r6b_reality_scrub_contract.py` 守卫）：**
- `short_term.append` / `event_log.append` 在 production 代码中只从 `capture_turn` 调用
- Dream 文件不导入 `reality_output_scrubber`
- `scrub_reality_output_text` 幂等（双重 scrub 安全）
- `turn_sink._fanout` 只用 `strip_render_tags`，不用 reality scrub

详见 [docs/assistant-turn-sink.md](assistant-turn-sink.md) §十。

---

## 注入层顺序（P1 骨架，prompt_builder.py）

| 层号 | 名称 | mode | 说明 |
|---|---|---|---|
| 1 | system_prompt | always | 角色系统提示 |
| 1.5 | fact_boundary | always | 事实边界声明 |
| 2 | char_desc / jailbreak | always | 角色描述 + 破限层2 |
| 2.5 | time | always | 当前时间 |
| 2.55 | last_seen | cond | 上次消息间隔（≥6h） |
| 2.6 | activity | cond | 角色此刻活动 |
| 3 | relation | always | 与该用户关系 |
| **3.5** | **period** | **tagged** | 生理期感知（`topic.body`等）；一行 |
| **3.6** | **watch** | **tagged** | 睡眠摘要（`topic.health`等）；一行 |
| **3.7** | **sensor** | **fresh** | 手机传感器今日摘要；一行 |
| **3.8** | **activity** | **tagged** | 桌宠活动快照（`query.what_doing`等）；一行 |
| **3.9** | **screen_awareness** | **tagged/fresh** | 桌面实时感知；一行；drop_priority=25 |
| 4 | group_context | cond | 群聊上下文 |
| 4.2 | stage_transcript | cond | 共享舞台对话；drop_priority=90 |
| 5 | profile | cond | 用户画像 core（白名单客观字段；360 字符硬预算） |
| 5_profile_pref | profile_pref | cond | 偏好/习惯类事实（pref.\*/habit/health tag）；recency/tag 命中、最多 6 条且 360 字符 |
| 5.1 | user_facts | cond | 跨角色客观信息 |
| 5.2 | reminders | cond | 待办备忘 |
| 5.5 | lore | cond | 世界书；drop_priority=80 |
| 6a | user_identity | cond | 用户稳定行为模式 |
| 6b | event_search | cond | 相关往事；drop_priority=30 |
| 6c | episodic | cond | 情景记忆；drop_priority=70 |
| mid_term | mid_term | cond | 中期记忆；drop_priority=40 |
| 6d | diary_context | cond | 用户日记摘要；drop_priority=50 |
| 6e | inner_diary | cond | 角色内心独白；drop_priority=60 |
| 6f | dream_afterglow | cond | 梦境余韵详情 |
| 6g | dream_impression | cond | 梦境印象 |
| 7 | mes_example | cond | 对话示例 |
| 8 | perception | cond | 感知块 |
| 9 | history | always | 短期对话历史 |
| 10 | tool_result | cond | 工具结果 |
| 11 | author_note + jailbreak | always | 作者注释 + 破限层11 |
| 11.5 | post_history | cond | 角色卡 post-history 约束 |
| **11.7** | **pinned_facts** | **cond** | **用户特意强调的高价值事实（不可裁，无 drop_priority）** |
| 12 | time_hint + user_message | always | 时间提示 + 用户消息 |

> 层 3.5–3.9 归拢于层 3 之后、层 4 之前（P1 骨架，2026-06-26）。
> 层 11.7 schema：`profile["pinned_facts"] = [{text, ts, source}]`，`source ∈ {"manual","auto"}`；写入接口待 G3/观察链补。
> Brief 248 已删除 system 正文的全文称呼替换。框架模板明确主体；记忆、日记、用户资料与 authored 内容保留原文，不推断用户性别。规则见 `docs/prompt-unification-audit.md`。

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

## 三、情景记忆（episodic_memory）

**文件**：`core/memory/episodic_memory.py`

### 数据结构

每条记忆的字段：

```json
{
  "id": "ep_1234567890",
  "timestamp": 1234567890.0,
  "occurred_at": 1234500000.0,
  "raw_facts": ["用户提到最近失眠严重", "用户说'睡不着'", "用户表达了疲惫"],
  "topic_keywords": ["失眠", "深夜", "陪伴"],
  "emotion_peak": "gentle",
  "emotion_texture": "像是被什么东西轻轻压着，说不清是担心还是不舍",
  "emotion_arc": "从担心到平静",
  "user_state": "tired_and_struggling",
  "narrative_summary": "用户说最近失眠严重，他陪他聊到很晚",
  "temporal_ref": "none",
  "strength": 0.85,
  "is_core": false,
  "status": "open",
  "resolved_at": null,
  "resolved_by": null,
  "retrieval_count": 2,
  "last_retrieved": 1234567890.0,
  "source_mid_ids": ["mt_123_1748000000000"],
  "consolidated_at": null
}
```

字段语义（P0-3 双时间戳）：

| 字段 | 语义 |
|---|---|
| `timestamp` | **recorded_at**：这条记忆被反思/写入的时刻。decay / index / MMR 排序用此字段。 |
| `occurred_at` | **事件真实发生时刻**的最佳估计。`format_for_prompt()` 渲染时间锚（"刚刚" / "N个月前"）一律读此字段；旧数据缺失时回退 `timestamp`。 |
| `temporal_ref` | `"future"` / `"past"` / `"none"`。`"past"` 时渲染层禁用刚刚/几小时前/今天等近期锚点，改为"之前" / "前几天" / "N个月前"，防止回顾型提及被渲染成刚发生的事。 |
| `event_time` | **未来**事件的预定时刻（TTL/expires_at 用）。与 `occurred_at` 含义不同，勿混用。 |
| `emotional_intensity` | M1：当时情绪激烈程度（0-1），仅记录；旧数据为 `None`。不参与留存/召回排序。 |
| `last_decay_at` | M1：上次衰减时刻；`decay_all` 只按距此的天数衰减。 |
| `episode_kind` / `outcome` / `repair_note` / `repaired_by` / `repaired_at` | M2：冲突整段入库与事后修复挂回，见下「写入」。 |

### 写入：reflect_to_episodic()

当前主路径不再是"每轮直接压缩 episodic"。每轮先写入 `mid_term`，再由两类触发晋升为 episodic：

- eager：`summarize_to_midterm` 完成后，如果本轮 emotion 是 `happy`（或 `force_reflect`），立即入队 `reflect_to_episodic`
- **emotional_run（M2）**：`sad/angry` 轮不再逐轮 reflect，而是并入 `fixation_state.open_emotional_run`
  （`{started_at, last_at, mid_ids, calm_streak}`，按 uid+char 一份）。run 打开期间后续每轮（不论情绪）都追加；
  关闭条件任一：连续 3 轮非 sad/angry；距 `last_at` 超 30 分钟（下一次写入或 `episodic_sweep` 检查）；长度达 12。
  关闭时整段入队一次 `reflect_to_episodic(trigger="emotional_run")`，生成**一条**含起因/经过/澄清/结果的记忆。
- sweep：调度器 `episodic_sweep` 每 30 分钟扫描，处理 age > 11h 且尚未晋升的 mid_term；同时收尾已闲置的情绪段落

**冲突/修复字段（M2）**：emotional_run 的 reflect 额外输出 `episode_kind`（conflict/emotional/ordinary）、
`outcome`（repaired/clarified/unresolved/paused）、`repair_note`（≤40 字）。任一 reflect 还输出 `repairs_conflict`：
为真时在同 scope 72 小时内找最近一条 `episode_kind=conflict` 且 `outcome in (unresolved, paused)` 的条目，更新为
`outcome=repaired` + `repair_note` + `repaired_by`(新 episode id) + `repaired_at`，写 provenance（`conflict_repaired`）；
**不设 `status=resolved`**（resolved 会被召回排除），所以冲突与修复点都保持可召回。`format_for_prompt` 把 conflict 渲染为
「{摘要} → 后来：{repair_note}（已和好/已说清楚/尚未解决/暂时搁置）」。`memory_janitor` 合并时保留修复字段（repaired 优先）。

### 实际 prompt 结构

位于 `core/memory/fixation_pipeline.py`，异步慢队列触发。

prompt 格式：单轮 user 消息，客观分析器视角，要求 LLM 输出纯 JSON，字段如下：
- user_said / char_reading（M3）：用户明确说出的内容（尽量贴原话） / 角色当时的理解推测（明确标为理解）。
  输入除 mid_term 摘要外，还会按 `source_event_ids` 取对应**用户原话**（每条 ≤120 字、总 ≤1200 字，事件账本读取，fail-open）。
  `raw_facts` 保留为两者合并（兼容老读者）；旧输出只有 `raw_facts` 时 `user_said` 视为缺省。`user_state` 标注为推测
- topic_keywords：3到5个话题关键词，用于未来召回（list）
- user_state：用户当时状态的短语，如 stressed_about_work / tired（str）
- narrative_summary：一句自然语言描述发生了什么，15字以内（str）
- emotion_peak：枚举值（neutral/happy/sad/gentle/surprised/angry）
- emotion_texture：情绪质感描述，20字以内，可留空
- emotion_arc：情绪流动，10字以内，可留空
- is_closure：本批摘要是否明确完成、取消或更新了先前事件（bool）
- closure_keywords：完结事件所对应的关键词列表；非完结事件为空数组
- strength：0到1浮点数

晋升时，`reflect_to_episodic()`：
- 用 LLM 把一批 mid_term 摘要反思成一条记忆（JSON 格式）
- 若 LLM 标记 `is_closure=true`，先用 `closure_keywords` 关闭近 72 小时内匹配的非核心 open 记忆
- `emotion_peak == "neutral"` 且 `strength < 0.4` → 跳过，不写入（避免平淡对话噪声）
- 写入后规则校正 strength（见下）；LLM 另输出 `emotional_intensity`（当时情绪多激烈，仅记录，不参与留存/召回排序；旧数据缺失按 `None`）
- 回写 mid_term 的 `promoted_to_episodic_id`
- 更新 `fixation_state`，达阈值后入队当前主链路 `consolidate_to_identity`

`pipeline._do_compress_episode()` 仍保留给旧 DLQ 任务重试使用，新入队任务不走它。

**strength 语义（M1）**：`strength` 表示「以后回想你们的关系时，这件事有多大代表性/还需要记得多久」，
**不再因情绪或冲突标签加成**（旧版 sad/angry +0.1、happy +0.05、冲突标签 +0.2 已删除；一次争执的多轮来回只算一件事）。
情绪激烈程度另存 `emotional_intensity`。写入时仅保留下面两条规则校正：

| 条件 | 加值 |
|---|---|
| tags 超过 4 个 | +0.05 |
| 含"第一次/生日/纪念"等 | +0.15，同时标记 `is_core=True` |

存量数据重算：`python scripts/rebalance_episodic_strength.py`（默认 dry-run，只打印各桶改动数与强度分布；
`--apply` 先备份 `episodic.json.pre_rebalance_<ts>.bak` 再按旧加成反向扣减并写 provenance，带 `rebalanced_at` 幂等）。

**去重（P1-3 双防线）**：
1. **血缘 exact-dup**（全量扫）：新 episode 的 `source_mid_ids` 与**任意**存量 episode 有重叠 → 跳过；血缘精确，不漏不误。
2. **文本近似**（近场）：与最近 10 条做 `narrative_summary` / legacy `summary` 相似度检查，相似则跳过；覆盖"同一真实事件被新轮次重新提及"的血缘不同情形。
两道互补，不互相替代；血缘去重在前，文本去重在后。`source_mid_ids` 为空时跳过血缘检查，仅走文本近似。

**上限**：最多 200 条，超过时只从非核心记忆中按 strength 排序删掉最低的 20 条；
`is_core=True` 不参与自动上限裁剪。

**遗忘=降级而非删除（Brief 46 §1，Brief 80 §3 起改道）**：被裁的 20 条不是直接丢弃——
`write_episode` 会先把条目全文快照 + `char_id` 入队 slow_queue 任务
`storyline_evicted_input`，再从 episodic.json 删除。handler
（`core/memory/fixation_pipeline.py::handler_storyline_evicted_input`）**不再做即时 LLM
压缩**——只把 `{id, summary, ts, strength}` 追加进 `storyline_inbox.json`（滚动保留 200 条），
等 `storyline_weekly` 周频聚合统一消费+清空，省一路即时 LLM 调用。原 `digest_evicted_episodes`
job（即时压缩写 `memory_digest.md`）已随之删除；存量 `memory_digest.md` 文件原地只读保留，
`GET /memory/digest/{user_id}` 仍可读，但不会再有新内容写入。详见下方「storyline 叙事弧层」。

### 事件完结 / 状态

新写入的 episode 默认 `status="open"`，并带有空的 `resolved_at` / `resolved_by`。
完结型 reflect 会在 neutral skip 之前执行关闭逻辑，因此“吃完了”“考完了”“不去了”
这类中性、低强度摘要即使自身不写入 episodic，也能关闭对应旧事件。

自动关闭只匹配近 72 小时内、非核心、尚未 resolved 的记忆；匹配文本来自
`topic_keywords`（兼容旧 `tags`）和 `raw_facts`。命中后写入完成时间与关闭来源 episode id，
并将 strength 压至不高于 0.2。核心记忆不会被自动关闭。

### 前瞻事件 TTL / 时间分辨率

reflect 输出可选 `temporal_ref`（future/past/none）与 `event_time_hint`。系统用本地时区
保守解析“明天 / 后天 / N 天后 / 这周末 / 下周末 / 下周 X / 常见具体日期”；解析失败不报错，
episode 的 `event_time` / `expires_at` 保持 `None`。可解析的 future 事件以
`event_time + 1 天` 作为 TTL。

召回时，超过 `expires_at` 的事件即时按 0.3 系数降权，无需等待用户明确说“结束了”；
格式化时把摘要中的“明天 / 后天 / 周末 / 下周 X”等相对未来锚点只读渲染为“那天”，
并追加“那时说要做的事应该已经发生了”。本档未增加持久化 elapsed 调度扫描，
因此磁盘 status 仍保持原值，由读路径即时判断兜底。近程时间锚点细分为“刚刚”
（不足 1 小时）、“几小时前”（不足 6 小时）以及同一日历日内的“今天上午 /
今天早些时候”；日历日判断使用系统本地时区。

### 召回：retrieve()

在 `fetch_context` 里调用：

```python
episodic_memories = retrieve(
    user_id=user_id,
    topic=content,   # 用用户消息全文做关键词匹配
    top_k=3,
)
```

候选集匹配优先用 `topic_keywords`，兼容旧记忆回退到 `tags`，同时匹配 `raw_facts` 文本。无匹配时全量参与评分。
`status="resolved"` 的记忆在主召回和 fallback 召回中均被排除；旧记忆缺少 status 时按 open 处理。

**查询侧时间过滤（Brief 48）**：`retrieve(..., since_ts=, until_ts=)` 可选参，默认
`None`=现行为不变。非 None 时按 `occurred_at`（缺失回退 `timestamp`）过滤候选，过滤
发生在关键词/语义候选之后、评分之前；过滤后为空则退化为"时间范围内全量记忆"参与
评分，让"上周聊了什么"这类没有关键词的 time-only 查询也能召回；时间范围内确实
没有任何记忆时按空结果 abstain，不越界兜底。`[since_ts, until_ts)` 为半开区间。
调用方是 `pipeline.context.fetch()`：每轮开头调一次 `core.memory.temporal_query.
parse_query_time_range(content, now)` 解析用户消息里的时间意图（纯规则，无 LLM；
"昨天/前天/N天前/上周/上周末/上个月/周X（最近一个）/具体日期M月D日"；模糊表述如
"之前/很久以前"保守返回 `None`，宁可不过滤也不误过滤），解析结果同时透传给
`event_log.search(since_ts=, until_ts=)`（只扫范围内的日文件）与 episodic 语义预取
`vector_store.query_async(..., since_ts=)`；不影响 `retrieve_fallback()`（本来就是
近 7 天兜底，不接时间过滤）；解析结果记入 `recall_trace` 的 `parsed_time_range`
字段（`null` 或 `[since, until]`），供盲区排查。

**评分公式**：
```
relevance_bonus = 0.2 × min(命中关键词数 / 3, 1.0)
decay = max(0.3, exp(-0.05 × 天数))   # 衰减有地板，老记忆不会完全消失
score = strength × decay + relevance_bonus     # M4：已删除 emotion_bonus（情绪同调回路）
```

- 衰减项有地板 0.3，防止高 strength 的旧记忆被时间洗没
- relevance_bonus = 0.2 × min(命中 topic_word 数 / 3, 1.0)，命中越多越相关

候选池取 `top_k*2`，然后用贪心 MMR 筛选：
- 第一条保证最高分
- 后续每轮选 novelty 最大的（novelty = 1 - 与已选集合的最大 texture 相似度）
- `emotion_texture` 缺失时跳过相似度惩罚，不影响入选

**情绪同调已移除（M4）**：旧版「`emotion_peak` == 当前心情 → `+0.15 + intensity×0.15`」会形成
「心情低落 → 优先想起难过的事 → 回复更负面 → 心情更低」的回路，现已删除；融合分里 `strength × decay` 项
权重不变，但 M1 之后 strength 已是「长期代表性」而非情绪强度。

**混合分桶召回：`retrieve_mixed()`（M4，`fetch_context` 主入口）**

复用 `retrieve()` 的候选与打分（只读，不写回），按桶各取最优，总数 ≤4：

| 桶 | 条件 | 数量 |
|---|---|---|
| repair | `outcome in (repaired, clarified)`（M2 的冲突修复点，连同修复一起渲染） | 1 |
| long | >30 天或 `is_core` | 1 |
| mid | 3-30 天 | 1 |
| recent | <72h，且与 `history[-10:]` 相似的剔除（已在上下文里，不重复召回） | 1 |

返回顺序 repair → long → mid → recent，每条带内存标记 `_bucket`（不落盘）。`long_term=True`（M5 长期问题）时
recent 置 0，long / repair 各放宽到 2 条，且词面没命中时直接从 long / repair 桶按「强度×新近度」补足。
`recall_trace.episodic_hits[*].bucket` 记录每条来自哪个桶。

**长期/关系层问题（M5）**：`core/tag_rules.py` 的 `query.relationship_longterm`（认识多久、怎么看我、我们之间、
一路走来、我们的关系…；不含「我们」「之前」这类过泛单词）命中时，`fetch_context` 强制：
`retrieve_mixed(long_term=True)`（recent=0、long/repair 各 2，词面没命中也从这两桶补足）；兜底召回不跑；
`event_log.search` 时间窗放宽到全部可用天数（`days=`，仍取 top 5）；dossier 功能启用时（默认关，本改动不打开）用空查询取最近 3 份；
并注入事实层 `2.56_relationship_span`（只一句日期事实，见 `docs/prompt-layers.md`）。相识日期由
`core/memory/relationship_span.py::first_interaction_at(uid, char_id)` 三级回退取得：事件账本 `MIN(occurred_at)`
→ `min(event_log.list_days())` → episodic 最小 `occurred_at`，全失败为 None（则不注入）。
`recall_trace` 记录 `long_term_query` 与 `relationship_span_source`（ledger / event_log / episodic / none）。`get_episodic` 工具传 `allow_strengthen=False`，
查询不再顺手给记忆加强度。`event_log.search` 的 >7 天块不再要求 `intensity>=1`，关键词命中即可入选。

**浮起阈值**：score < 0.15 的记忆过滤掉，宁可不注入也不强行关联。

**核心记忆标记**：`is_core=True` 会在格式化时标出【重要】。其写入已受 Write Envelope
写入权限保护，自动上限裁剪也会排除核心记忆；当前 `retrieve()` 排序没有额外提前核心记忆。

**召回后副作用**：
1. 被召回的记忆 `strength += 0.15`（越被想起越牢固）
2. 不写入情绪：召回不能自我强化为新的情绪证据；旧 nudge 已退役。

### 格式化：format_for_prompt()

```python
episodic_result = format_for_prompt(
    episodic_memories,
    char_name=self.character.name,
    current_emotion=mood_state.get_current(),
)
```

输出格式：
```
他脑海里浮现的片段：
- 【重要】今天，用户说最近失眠严重，他陪他聊到很晚，像是被什么东西轻轻压着
- 前几天，两人因误解吵了一架，后来又和好了（从争执到释然）
- 今天，用户在吃西瓜（这件事已经结束了）
```

若调用方显式格式化 resolved 记忆，会追加“这件事已经结束了”，避免模型将其当作进行时追问。

### 衰减：decay_all()

每日衰减，由调度器触发（对 owner 的所有已注册角色桶逐个衰减，`decay_all(uid, char_id=)`）。核心记忆不衰减。

统一基础衰减率 0.03，**不再按情绪区分**。只按「距上次衰减的天数」衰减：每条记录 `last_decay_at`
（新写入时缺省，首次遇到时只初始化不衰减），避免旧实现用「创建至今天数」反复复利。

召回次数越多，衰减越慢（`recall_factor = max(0.3, 1.0 - retrieval×0.1)`）。

### fallback 召回：retrieve_fallback()

**工单 S1：fallback 不看 query，仅限主动回忆。** `fetch_context(query_free_fallback=False)` 为默认（普通聊天不调用，
recall_trace `episodic_fallback_mode=disabled_for_chat`）；调度器主动开口传 `True`（`used` / `empty`）。其余取值：
`skipped_low_info` / `skipped_long_term`。保留的「有意图依据」补位：`retrieve_mixed(long_term=True)` 的 `long_term_fill`
（query 命中 `relationship_longterm`）与时间窗兜底（query 含时间意图）；episodic 命中 trace 带 `sim` 与
`match: keyword|semantic|time|long_term_fill`。`recall.semantic_min_similarity`（默认 0.0）可过滤低相似纯语义候选。

当主召回没有可注入结果时，（仅主动回忆路径）prompt_builder 会尝试注入一条兜底记忆。**M4 起改为从 long / repair 桶取，
不再取「近 7 天高强度」**（那会让刚吵完的冲突几乎每轮都中）：

- long 桶：`occurred_at`（缺失回退 `timestamp`）超过 30 天的非核心记忆；repair 桶：`outcome in (repaired, clarified)`
- `strength >= 0.3`（只挡噪声）；与最近 short_term 内容不相似
- **核心记忆（`is_core=True`）完全不参与 fallback**，只经关键词主召回浮现（P0-4）
- score = `strength × max(0.5, 1 / (age_days + 1))`，仅用于排序

日志中的 `selected` 是 `score >= 0.4` 的统计计数，不是实际过滤阈值。

### 调试埋点

| 日志 key | 记录内容 |
|---|---|
| `episodic_strength_init` | 每次写入时的最终 strength（LLM初值+规则校正+clamp后） |
| `episodic_fallback` | fallback 召回时的候选池大小、score 分布（min/max）、score≥0.4的统计个数 |

**fallback 调优参考**：先看 `strength >= 0.6` 是否导致候选池过窄，再看 score 分布是否需要调整排序公式。日志的 selected/pool 目前只是观测指标。

---

## 三点五、中期记忆（mid_term）

**文件**：`core/memory/mid_term.py`
**存储**：`data/runtime/memory/{char_id}/{uid}/mid_term.json`

### 定位

填补短期历史（20轮）和情景记忆（跨天）之间的空白。
记录当天/近12小时内的对话摘要，过期自动失效。

### 数据结构

文件根对象：`{"events": [...]}`。
每条事件字段：
- `ts`：写入时的 unix 时间戳（recorded_at；过期判定动态算 `now - ts > 12h`）
- `occurred_at`：**事件真实发生时刻**（P1-2）；由 `summarize_to_midterm` 从 turn_id 解析写入；旧数据缺失时回退 `ts`。`reflect_to_episodic` 读此字段填充 episodic.occurred_at，不再末端解析。
- `summary`：LLM 压缩或 fallback 兜底产出的一句话摘要
- `tags`：`tag_rules.get_tags(content)` 命中的标签列表，未命中为空
- `mid_id`：形如 `mt_{uid}_{ts_ms}`，由 `fixation_pipeline.summarize_to_midterm` 写入（旧数据缺失按 None 处理）
- `source_turn_id`：来源 turn_id，形如 `{uid}_{ts_ms}`（旧数据缺失按 None 处理）
- `source`：可选来源标签；Stage 投影使用 `group:{group_id}`
- `memory_strength`：可选投影强度系数；普通私聊默认 `1.0`，群聊默认 `0.7`
- `promoted_to_episodic_id`：已晋升时填入对应 ep_id，否则为 None

上限：`MAX_EVENTS = 20`，过期阈值 `EXPIRE_SECONDS = 12 * 3600`。
追加前会先按 `ts` 过滤过期事件、再截断到 `MAX_EVENTS - 1`，最后 append 新事件。

### 写入

`run_deferred_effects`（send 后异步段）将 `summarize_to_midterm` 入慢队列，payload 中携带 `char_id`（入队时的角色快照），
handler 内调 `llm_client.summarize_turn()` 压缩本轮对话并写入对应角色桶。
payload 缺 `char_id` 时（DLQ 旧任务兼容）WARN fallback yexuan，不静默。
LLM 异常时降级 warning，不阻塞主流程。

`summarize_turn` 内部：当 `len(user_msg) + len(reply) < 8`（合计字数）才走 `_rule_fallback`，
否则一律调 LLM 压缩。fallback 也会同时利用 `user_msg` 和 `reply`，产出
"用户：xxx；他：yyy" 形式，避免把用户原话直接写成"摘要"。
（早期版本只看 user_msg < 10 字，并且 fallback 完全忽略 reply，
导致角色扮演里的短动作描写被当成 summary 写入，等于无效记忆，已修复。）

**trigger 轮种子隔离（Brief 97）**：`summarize_to_midterm(trigger_name=...)` 非空时，
`is_trigger_turn=True` 一路透传到 `summarize_turn()` / `_rule_fallback()`：user_msg 此时
是 scheduler/sensor 的种子旁白，不是真实用户发言，改用专门的系统 prompt +
消息框定（"场景旁白（非用户发言，不代表已发生的事）:..."），阻止旁白被当成"已发生
的事"概括进 mid_term。此前的泄漏路径是 `run_deferred_effects` 把 `content`（即触发器的
括号旁白文本）原样当 `user_content` 塞进 `summarize_to_midterm` payload，
旧版压缩 prompt 又要求"主语用「用户」，只描述发生了什么"，两者叠加后
LLM 会把旁白编成"已发生的事"（冷启动首轮典型产出："她收到日记分析提醒并回复了
近况"）。`reflect_to_episodic` 早已用 `is_trigger_turn` 过滤 trigger 轮不铸造 episodic
（P0 trigger boundary），但 mid_term 本身此前没有同等隔离。

**归属分开（M3）**：非 trigger 轮的压缩 prompt 改为「用户：说了/做了什么；{角色名}：回应了什么」，总长 ≤40 字，
角色名经 `get_char_name(char_id)` 插值；不再强制主语为「用户」，避免角色的回应和结论被归到用户头上。

### 注入

prompt 层位于 `6c_episodic` 和 `6d_diary` 之间，参数名 `mid_term_context`。
裁剪时优先级低于 `6c_episodic`，高于 `6d_diary`。

### 格式化：format_for_prompt()

三时间桶渲染（与 `mid_term.py` 实际代码一致）：
- < 1 小时 → "刚才"
- 1-4 小时 → "几小时前"
- 4-12 小时 → "早些时候"

只有一个桶有内容时直接输出 `{label}：{summary、…}`，多个桶时前面加
"过去 12 小时：" 总标题，按"早→近"顺序拼接。

## 四、用户稳定行为模式（user_identity）

**文件**：`core/memory/user_identity.py`
**存储**：`data/runtime/memory/{char_id}/{uid}/identity.yaml`

### 定位

`user_identity` 是当前长期模式层的主出口，描述用户跨多轮反复出现的稳定行为模式。
它按用户存储，不按角色存储；prompt 层 `6a_user_identity` 会注入 confidence >= 0.5 的维度。

### 8 个维度

| key | 含义 |
|---|---|
| `trust_pattern` | 信任建立模式 |
| `emotion_expression` | 情绪表达方式 |
| `help_seeking` | 求助风格 |
| `stress_response` | 压力反应模式 |
| `intimacy_comfort` | 亲密舒适度 |
| `sleep_pattern` | 作息模式 |
| `topic_preference` | 话题偏好 |
| `self_relation` | 自我关系 |

每个维度字段：
- `text`：第三人称"她"开头的短句
- `confidence`：0-1，把握度
- `evidence_count`：证据覆盖的**不同自然日数**（M3：由代码按所引 episode 的日期计算，同一天多条只算 1；`evidence_days` 记录日期，沿用旧 text 时累计并集）
- `last_updated`：更新时间
- `counter_evidence_count` / `last_conflict_at`：冲突证据兼容字段，缺失时读取层补默认值

### 更新机制

当前阈值满足时，`reflect_to_episodic()` 在 uid_lock 外入队：

```
capture_turn → summarize_to_midterm → reflect_to_episodic → consolidate_to_identity
```

整条 slow_queue 链路均携带 `char_id`（入队时的角色快照），确保即使用户在任务执行前切换角色，写入也只落入对应角色桶。每个 handler 读取 payload 中的 `char_id`；缺失时 WARN fallback yexuan（DLQ 兼容层）。

`consolidate_to_identity` 会读取旧 identity、未固化 episodic、user_profile，让 LLM 只固化跨多条
episode 反复出现的模式。**输入只给每条 episode 的编号 + 日期 + `user_said`（用户明确说过的话）**，不再给
`char_reading` / `narrative_summary`（角色解读不当事实证据；旧 episode 无 `user_said` 时退回 `raw_facts`）；
`voice_low_confidence`（A3 的语音低置信标记，缺失按非语音）的 episode 不参与证据。LLM 输出每个维度的
`evidence_episodes`（所依据的编号），证据数由代码按这些 episode 覆盖的不同自然日计算，不采信模型自报的 `evidence_count`。它写入 YAML 前会备份旧文件为 `.yaml.bak`，写完后标记对应 episodic 的
`consolidated_at`，并重置 `fixation_state` 计数器。

---

## 四点五、角色认知（character_growth）——已于 Brief 35 删除

`core/memory/character_growth.py` 模块与 `get_growth` 工具已于 Brief 35 一并删除：
grep 确认 `character_growth.load()`（模块内唯一读接口）的唯一读者就是 `get_growth` 工具本身，
无其他调用方，按引用计数原则整体退役。

写入链早在 R8-E2 就已迁移完毕，与本次删除无关：
```
trait_state 写入   → trait_tracker_update slow_queue task（R8-B）
user identity 写入 → consolidate_to_identity（fixation_pipeline）
```

磁盘上历史遗留的 `data/runtime/characters/{char_id}/character_growth/角色_{uid}.md`
（及 `.fingerprint.txt` / `.felt.md` 派生文件）不会被自动清理，也不再被任何工具读取。
`core/data_paths.py::DataPaths.character_growth()` 与 `core/memory/path_resolver.py` 的
`LEGACY_ARTIFACTS` 只读路径解析为审计/迁移脚本（`scripts/migrate_data_v1.py`）保留，
不要以此为由重新引入读写调用。

---

### trait_tracker 联动

文件：`core/memory/trait_tracker.py`

trait 统计逻辑（R8-B 起）由独立的 `trait_tracker_update` slow_queue task 承接：每个 `can_write_memory=True` 的有效 assistant turn 后入队，handler 直接写入 `data/runtime/characters/{char_id}/inner/trait_state.json`。统计最近40条对话里各性格特质的关键词命中次数，维护最近5次的滑动窗口，累计命中≤2次的特质标记为 `underrepresented`。

legacy `character_growth.update()` 内的 trait 写路径已于 R8-E2 随函数删除一并消除；
`character_growth` 模块本体已于 Brief 35 整体删除。

author_note_rotator 每次选 note 时读取此文件，命中 underrepresented 特质的 note 权重×2，让他近期较少展现的性格侧面更容易出现。

**维护要点**：`get_paths().yexuan_traits(char_id=...)` 读取的 traits 与
`get_paths().author_notes_pool(char_id=...)` 读取的 note，其 trait `id` / `trait_ids` 必须精确一致，
否则权重翻倍会静默失效。当前主路径为 `userdata/characters/authored/{char_id}/`；仅旧安装会回退
`content/characters/` 或更早的兼容种子。

---

## 四点六、storyline 叙事弧层（Brief 80）

**文件**：`core/memory/storyline.py`（存储+写API）、`core/scheduler/triggers/storyline_weekly.py`（聚合）
**存储**：`data/runtime/memory/{char_id}/{uid}/storyline.json`（弧线）+ `storyline_inbox.json`（待聚合暂存）+ `storyline_archive.md`（超限淘汰归档）

### 定位

`user_identity` 回答"他是个什么样的人"（跨情景反复出现、无特定时间跨度的稳定属性）；
storyline 回答"他在经历什么弧线"（有时间跨度的叙事：职业方向转变、一个项目的推进、
一段持续的情绪历程）。两层类型互斥，写入路由层各自的 prompt 显式排除对方的内容类型
（见 §三.3 00d 备忘的类型隔离设计）——`consolidate_to_identity` 的
system prompt 第 10 条规则、storyline 聚合 prompt 的开头都各自声明了这条边界。

### 数据结构

```json
{
  "version": 1,
  "meta": {"last_aggregated_at": 0.0, "event_log_cursor": "YYYY-MM-DD"},
  "arcs": [
    {
      "arc_id": "arc_xxxxxxxx", "title": "≤20字", "status": "active|dormant|closed",
      "tags": ["topic.learning"],
      "nodes": [{"node_id": "n_xxxxxxxx", "ts": 0.0, "span": [0.0, 0.0], "summary": "≤80字", "source_ids": []}],
      "created_at": 0.0, "updated_at": 0.0
    }
  ]
}
```

**append-only 硬约束（00d 裁决 1：增量式 + 旧节点只读只追加）**：公开写 API 只有
`open_arc()` / `append_node()` / `set_arc_status()`——不存在修改既有 node 的公开路径。
`append_node` 拒绝 ts 早于该 arc 最后一个 node（防伪造历史）、拒绝重复 node_id、
达 `MAX_NODES_PER_ARC`（40）后拒绝写入。总 arcs 超过 `MAX_TOTAL_ARCS`（24）时淘汰最旧的
closed arc 整条追加进 `storyline_archive.md` 再移除；`MAX_ACTIVE_ARCS`（8）是软上限，
由聚合 prompt 感知并自行收敛（关闭旧弧线），不做代码强制淘汰。

### 聚合：storyline_weekly（周频，挂 scheduler，不挂慢队列）

00d 备忘 §三.2 的判断：slow_queue 是逐轮驱动链（capture_turn → mid_term → episodic →
identity），周频节奏在这条链上没有触发器；正确落点是 scheduler trigger，照
`hidden_state_decay._check_hidden_state_consolidate` 的 7 天冷却模式。

每次运行一次 LLM 调用，输入三路：
1. 上次聚合后新增的 episodic 条目（含已被 identity 固化的——两层互不排斥）；
2. `storyline_inbox.json` 的 episodic 淘汰批次碎片（见下）；
3. `event_log` 自 `meta.event_log_cursor` 以来的日文件，跳过 meta 含 `source:` 非空的块
   （Brief 79 标记，复用 `event_log_salvage._filter_salvageable_text` 的过滤写法）。

LLM 输出 `[{op: "open_arc"|"append_node"|"set_status", ...}]` 操作列表，代码逐条经
写 API 落盘——LLM 不直接产出全量文件，防止重写旧节点。消息结构为 `[system(规则+已有弧线), user(本批素材)]`，
`char_id` 显式传入，`max_tokens_override=3000`；prompt 说明「一段争执和后来的和好/澄清应作为同一弧线的前后节点」（叙事结构，非行为约束）。

**分批与提交**：素材（episodic + inbox 按时间，再接 event_log 块）每批 ≤40 条、≤12000 字，逐批调用 LLM、
逐批 `commit_batch`；非末批不动 `last_aggregated_at` 与 event_log cursor（已消费素材靠 `consumed_material_ids` 回执去重），
末批才推进。**逐 op 校验**：批内非法 op 丢弃并计数（`meta.aggregation.rejected_ops` / `rejected_codes`），合法 op 照常提交。

**失败重试**：LLM 输出不合法/校验/写盘失败时不动 cursor、**不消耗 7 天冷却**（`_mark` 仅在无失败时于本轮末尾执行），
`record_failure` 累加 `consecutive_failures` 并按 6h→12h→24h 写 `next_retry_at`，窗口内该 uid 跳过；连续 3 次失败写一条 WARNING；
成功提交清零。无新素材（无新 episodic、无 inbox、
无新 event_log 内容）时不调用 LLM，直接 no-op。

### memory_digest 归并退役（00d 裁决 2）

原 `digest_evicted_episodes`（Brief 46 §1，episodic 淘汰批次即时 LLM 压缩写
`memory_digest.md`）已删除。episodic 淘汰批次现在只做一件事：`handler_storyline_evicted_input`
把 `{id, summary, ts, strength}` 追加进 `storyline_inbox.json`（滚动保留 200 条），
等 `storyline_weekly` 统一消费+清空，省一路即时 LLM 调用。存量 `memory_digest.md` 文件
原地只读保留，`GET /memory/digest/{user_id}` 仍可读，但不会再有新内容写入。

### 注入：层 `6h_storyline`（tagged，relevance 门控，非常态）

同 dream 印象 / watch / growth_self 的 tagged 惯例：只在本轮 `_tags` 与某条
active/dormant 弧线的 `tags` 有交集时才注入交集最多的那一条（title + 最近 ≤3 个 node
summary，≤300 字），backchannel 低信息轮跳过（`recall_gate.is_low_information()`）。
`_drop_priority=65`，介于 `mid_term`(40) 与 `episodic`(70) 之间。

### 观测端点

`GET /memory/storyline/{user_id}?char_id=`（只读，`memory.read` scope）：返回 arcs 概要
（id/title/status/tags/node 数/updated_at）+ meta + inbox 条数（`inbox_count` / `pending_inbox`）。
meta 另含 `consecutive_failures`、`rejected_ops`、`next_retry_at`（及 `aggregation` 全量）。

---

## 情绪、表达与认知重评（2026-10-25）

当前合同见 [affective-engine.md](affective-engine.md)。沿用 char-only 的 mood_state 路径，schema_version=3：外层字段保留有来源、最多30分钟的明确表达；affect_events 保存有界的混合感受、可修正评价及证据引用，affect 为只读时间投影。旧v2只迁移表达，不倒推内心。

发送后先提交明确表达，再在锁外对合格真实用户对话执行一次有时限认知评价，重读来源水位后提交；不阻塞当前回复或表情。角色可以生气仍微笑；重评替换原事件贡献并保留旧解释与更正来源。新状态不写用户事实/画像/长期记忆/hidden_state。源事件撤回精确失效相关贡献，使用既有可逆级联；原始对话仍由既有事件账本保管。

prompt 分为 expression_afterglow 与 affective_state 两个低优先级可裁剪投影。没有有效信号就不注入；钟点 sleepy、工具 thinking、关键词 yandere、召回 nudge、漂移和两轮门槛不恢复。花园使用内在概括；TTS、avatar、贴纸及客户端维持明确表达。scheduler 不因隐藏的不悦自动制造打断。关闭 affective_engine 热开关恢复仅明确表达。

观测：/mood/state（state.read，省略事件正文）、/mood/events（memory.read，有界事件/更正/来源）、runtime 与 Prompt 观测；失败统计复用 runtime-signals，模型调用复用 api-calls。状态读取不写盘、不续期，不用视觉基线证明心理事实。

---

## 三点八、信息固化 pipeline（fixation_pipeline）

**文件**：`core/memory/fixation_pipeline.py`

### 当前主流向

```
capture_turn
    │ turn_id
    ▼
summarize_to_midterm
    │ mid_id  source_turn_id
    ▼
reflect_to_episodic  ←─── episodic_sweep（调度器，冷却 30min，aged > 11h）
    │ ep_id  source_mid_ids  consolidated_at=None
    ├─────────────────────────────────────────────┐
    ▼                                             ▼
consolidate_to_identity                  storyline_weekly（调度器，周频 7d，Brief 80）
    │ 更新 user_identity.yaml                │ 读同一批 episodic（含已被 identity 消费的）
    └─ 标记 episodic.consolidated_at，       │ + storyline_inbox.json（episodic 上限裁剪
       重置 fixation_state                  │   淘汰批次，见下）+ 过滤后的 event_log
                                             └─ open_arc/append_node/set_arc_status → storyline.json
```

两条出口互不排斥：同一条 episodic 既可以被 `consolidate_to_identity` 提炼进稳定属性，
也可以被 `storyline_weekly` 提炼成叙事弧节点——`identity` 回答"是什么样的人"，
`storyline` 回答"在经历什么弧线"，写入路由层（各自的 LLM prompt）显式排除对方的内容类型。
episodic 上限裁剪淘汰的条目不再走 `consolidate_to_identity`/`reflect_to_episodic` 链，
而是由 `handler_storyline_evicted_input` 暂存进 `storyline_inbox.json`，作为
`storyline_weekly` 的第二路输入（详见「四点六、storyline 叙事弧层」）。

自动阈值出口为 `consolidate_to_identity`（写 `user_identity.yaml`）。
`consolidate_to_growth` 是 pre-S5 遗留名称，从未注册 handler，R8-E1 已从当时的
`LEGACY_TASK_TYPES` 移除；`LEGACY_TASK_TYPES` frozenset 本体已于 Brief 35 随
`mid_term_append` / `episodic_compress` legacy handler 一并删除（见 §改动溯源 TD-3）。
`character_growth.md` 不再被任何工具读取——`get_growth` 工具与 `character_growth` 模块
已于 Brief 35 一并删除。

### schema 字段（新增）

**mid_term entry**（旧数据缺字段按 None 处理，不阻塞读路径）：
| 字段 | 含义 |
|---|---|
| `mid_id` | 形如 `mt_{uid}_{ts_ms}` |
| `source_turn_id` | 来源 turn_id |
| `promoted_to_episodic_id` | 已晋升时填入 ep_id，否则 None |

**episodic entry**（旧字段保留）：
| 字段 | 含义 |
|---|---|
| `source_mid_ids` | 来源 mid_id 列表 |
| `consolidated_at` | 已被 consolidate_to_identity（或 legacy growth handler）消费时填时间戳，否则 None |

**fixation_state**（`data/runtime/memory/{char_id}/{uid}/fixation_state.json`，重启不丢状态）：
| 字段 | 含义 |
|---|---|
| `last_consolidated_at` | 上次固化时间戳 |
| `episodic_since_last` | 上次固化后新增 episodic 数量 |
| `high_strength_since_last` | 其中 strength ≥ 0.6 的数量（观测用） |
| `high_strength_days` | 这些高强度 episodic 覆盖的自然日（去重，M3 触发条件 1 使用） |
| `open_emotional_run` | M2：打开中的情绪段落缓冲 |
| `strength_accumulated` | 上次固化后累积 strength 和 |
| `last_sweep_at` | 上次 sweep 时间戳 |
| `salvaged_dates` | event_log_salvage 已处理的 `YYYY-MM-DD` 列表，滚动保留 60 个（Brief 46 §2） |

### consolidate_to_identity 触发阈值（满足任一）

| 条件 | 说明 |
|---|---|
| `high_strength_days` 去重后 ≥ 3 | 高强度记忆来自 ≥3 个不同自然日（M3；一场争执拆成多条也只算一天） |
| `strength_accumulated ≥ 4.0` | 累积强度达标 |
| `距上次固化 ≥ 24h AND episodic_since_last ≥ 3` | 自然老化 |

### 可观测日志

每个 job 完成/失败后追加一行到 `data/logs/fixation.jsonl`（路径走 sandbox）：
```json
{"ts": 1748000000, "job": "reflect_to_episodic", "uid": "...", "trigger": "eager", "ep_id": "...", "duration_ms": 1200, "status": "ok"}
```

### 来源隔离（web / dream / coplay，Brief 79）

「web 与梦境来源同等隔离，不固化」（见 AGENTS.md 速查表）覆盖固化链 + event_log 两段：

- **固化链**：`handler_summarize_to_midterm` 见 payload 的 `dream_echo` / `web_echo` /
  `coplay_echo` 标记即跳过 mid_term → episodic → identity 写入。
- **event_log**：`event_log.append(source=)` / `capture_turn(source=)` 把同一次判定
  写进 meta 行（`> ... source:web|dream_echo|coplay`），`dream_echo` 由
  `core/pipeline.py` `_detect_dream_echo()` 只读判定（不消费
  `forced_impression_rounds_left`，那个计数器仍只在 `run_deferred_effects` 消费一次）。
- **event_log_salvage 抢救链**：`_split_blocks` 出的块若 meta 带非空 `source:`，
  拼 LLM 输入前整块跳过（`_filter_salvageable_text`）——否则 27 天后这些外部信息会
  绕过固化隔离，经抢救直达 `important_facts`。

**契约**：任何直接读 event_log 做聚合/固化的新代码（storyline、未来 reflection 类），
必须过滤 `source:` 非空块。`event_log.search()` / `get_recent_days()`（注入侧召回）
**不过滤**——隔离的是「固化为长期记忆」，不是「短期可见」，注入侧本来就允许引用外部信息
（如 web_recall 层）。


## 六、他日记（yexuan_inner_diary）

**触发**：调度器每日 23:00 窗口，由维护任务 `_check_inner_diary_write()` 静默生成；`daily_journal` 只是同窗的主动发言 proposer，不再写日记文件。owner 私聊可用 `backfill_diary` 在当天 23:00 后补当天、或全天补昨天；只写缺失文件，无记录不编造。生成失败且 Reality task 已终态时，同一窗口内会另开新任务继续写，不以稳定幂等键锁死当天。

**生成方式**：两次 LLM 调用，合并写入同一个 `.md` 文件

**文件格式**：
YYYY-MM-DD
今日事件

HH:MM 发生了什么（客观事实，分析器视角）
HH:MM 发生了什么

今日感受
他第一人称的心理活动和感受……

**注入方式**（prompt 层 6e，读昨天的文件）：
- 事件层：必注入，取前 200 字；文件仍写 `今日事件`，投影改成 `昨日事件`
- 感受层：命中 `emotion.down / emotion.indirect / emotion.deep / topic.relation` 时注入，取前 150 字；文件仍写 `今日感受`，投影改成 `昨日感受`；**低信息准入闸**：用户消息为 backchannel 时跳过（`suppress_emotional_recall=True`）
- 只改 prompt 投影，不改生成侧文件格式

**规则纠察**：事件层写入前跑 `check_diary_facts()`，不合规则清空事件层，感受层仍正常写入

**素材取样**（工单 F）：`_prepare_diary_work_context()` 把当天（或补写目标日）event_log 原文交给 `core/memory/event_log_sampling.py::sample_event_log_by_period()`，不再 `[-9000:]` 尾部硬截断，也不再在二次裁剪里从头部砍。
- 按（日期，时段：上午 / 下午 / 傍晚 / 夜间）切段，各段均摊预算，用不满的份额让给更大的段；段内超额保留头尾、中间换成一行省略标记。
- 预算按实际可用值算：`MAX_CONTEXT_CHARS`（12000，不变）减去 persona_hint / voice_example / mood / agent_md / 字段名的实际 JSON 序列化占用，并循环修正中文 JSON 转义膨胀；`self_agent_md` 仍只在日志取空后才被缩短或去掉。
- 取样前先过 `event_log_source.block_is_recallable`：dream / web / coplay 等隔离来源块不进日记（日记会被次日 prompt 层 6e 注入，属于「固化为长期材料」，遵守上文来源隔离契约；此前这条路径漏接）。重复的日期头只留一份，`> emotion/speaker` meta 行与角色前缀原样保留。
- `diary_backfill` 与 23:00 触发同走此函数；产物 `## 今日事件` / `## 今日感受` 结构与两段 prompt 不变。

### 用户日记上下文（diary_context，prompt 层 6d）

`core/memory/diary_context.py`：每 6 小时由调度器 `_check_diary_inject()` 读取最近 2 天日记写入独立快照。

**新鲜度闸**（P0.5-1）：`save()` 现在无论内容是否为空都写入文件（clear-on-empty），同时写伴随元数据 `diary_context.meta.json`（字段：`captured_at`、`latest_entry_date`）。`fetch_context` 注入时检查 `latest_entry_date` 距今是否 ≤ `diary.context_max_age_days`（默认 4 天）；无 meta 或过旧 → 不注入，旧存量文件立即停止泄漏。

**低信息准入闸**（P0.5-2）：用户消息为 backchannel 时（`core/recall_gate.is_low_information()`），`diary_context` 在注入前被清空，无论新鲜度如何。

## 七、并发保护（locks）

**文件**：`core/memory/locks.py`

per-uid 锁（`uid_lock(uid)`）：保护关键写入和慢队列 handler 中按 uid 分文件的读-改-写操作，
包括 capture_turn、mid_term、user_profile、user_identity、episodic_memory 等。
`fetch_context()` 当前不加 uid_lock，因此用户极短时间连发时仍可能读到上一轮 post_process 尚未写完的旧状态；这是已知低概率竞态，见 `docs/known-issues.md`。

全局锁（`global_lock("mood_state")`）：保护跨 uid 共享的 mood_state 文件。

两种锁均为 asyncio.Lock，在单线程事件循环内安全。
`capture_critical`（send 前的关键段）与 `run_deferred_effects`（send 后异步的慢段，
Brief 37）各自独立获取一次 uid 锁——不再是同一把锁贯穿整轮，capture_turn 落盘完就
释放，`global_lock("mood_state")` 在 `run_deferred_effects`
里获取。单用户连发时，critical 段的排队会拖慢 send（这正是它必须"只做毫秒级本地
落盘"的原因），slow 段的排队完全在后台，不影响任何用户可见的响应延迟。

### 路径 × 保护机制对照表（Brief 34 §6，2026-07-10）

此前审计已驳回“合并 uid_lock 与
message_queue"的提案：诊断（两套串行机制=认知负债）成立，但合并的回归风险大于收益。
降级为记录：下表把"哪条路径受哪套机制保护"钉成一页纸，供后续排查竞态时查表，
不代表要统一它们。

| 机制 | 粒度 | 保护什么 | 覆盖路径 |
|---|---|---|---|
| `message_queue`（`core/message_queue.py`） | session_key（私聊=uid，群聊=group_id） | 同一会话的多条**原始消息**严格串行处理，不同会话并行 | QQ 消息入口（`main.py` 收到消息 → `message_queue.enqueue`） |
| `conversation_lock`（`core/conversation_gate.py`） | uid（不区分 char_id） | 同一用户完整一轮对话（`fetch_context → build_prompt → run_llm → record_assistant_turn`）不被并行第二轮抢跑 | QQ `handle_message` / `_reply_with_tool_result` / `_handle_group_message`；desktop `admin/routers/chat.py`；scheduler `_pipeline_send`；`perceive_event`；stage `projection.py`/`runner.py`；admin dream 路由 |
| `uid_lock`（`core/memory/locks.py`） | uid | `capture_critical`（send 前）内关键写入的读-改-写（capture_turn / profile 条件判断等）；`run_deferred_effects`（send 后异步）内 mood_state 更新的读-改-写；以及慢队列 handler 里按 uid 分文件的读-改-写 | `pipeline.effects.capture_critical` / `pipeline.effects.run_deferred_effects` 各自独立的临界区；慢队列各 handler |
| self 文件锁（256 C） | `uid+char_id` 桶 | self 用户文件的读-改-写、move 双路径校验、revision CAS | `core/character_self.py` 每桶 `threading.RLock`；不得复用 workspace 锁或只靠字符串前缀。self 内容不自动进入 identity/episodic；若误入记忆链须 `provenance_log.append()` |
| `global_lock("mood_state")`（`core/memory/locks.py`） | 全局单键 | 跨 uid 共享的 mood_state 文件（角色级，不分用户） | `run_deferred_effects` 内 mood_state.update（send 后异步，Brief 37）；源回合明确表达的余韵提交 |
| vector_store 单 worker executor（Brief 34 §2；Brief 36 收尾 episodic 一处遗留同步调用，2026-07-10） | 进程级单线程 | 同一 sqlite 向量库文件的读写不被默认线程池的多路并发撞 lock（无 WAL，rollback-journal 默认模式） | `vector_store.query_async` / `query_with_preview_async` / `upsert`（`_upsert_sync` 在 executor 内跑）；`fetch_context` 语义召回、`event_log.search` 语义相似度、`episodic_memory.retrieve` 的 X2 语义候选扩展（`fetch_context` 预取 `sem_hits` 传入，`retrieve()` 自身不再直接查库） |

**层次关系**：`message_queue` 串行化的是"消息到达顺序"，`conversation_lock` 串行化的是
"同一 uid 的完整一轮处理"，二者当前都按 uid/session 分片、职责有重叠但不是同一把锁——
这正是裁定书认定的认知负债，本表是记录，不是修复。`uid_lock`/`global_lock` 粒度更细，
只包临界区，嵌套在 `conversation_lock` 内部。vector_store executor 是本次新增的第五种
机制，保护对象是 sqlite 文件而非内存状态，与前四种锁不是同一维度，不参与嵌套关系。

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

## 八、用户隐性状态（user_hidden_state）— Phase 4

**文件**：
- `core/memory/user_hidden_state.py` — 数据结构、常量、primitive 函数（全部已实现）、`to_dict` / `from_dict` / `to_dream_snapshot`
- `core/memory/user_hidden_state_integrator.py` — 中期层 integrator（integrate_event/impression）+ Phase 3 长期层入口（integrate_body_cue*）+ TypeError 类型守卫 + `_assert_not_long_term`
- `core/memory/user_hidden_state_store.py` — 磁盘 I/O（`load_hidden_state` / `save_hidden_state` / `load_dream_snapshot`）
- `core/scheduler/triggers/hidden_state_decay.py`（Phase 3 新增）— 12h decay tick + 7d consolidate tick
- `core/dream/dream_context.py`（Phase 4）— `build_snapshot()` 在入梦时调用 `load_dream_snapshot()` 并冻结进 `context_snapshot`
- `core/dream/dream_prompt.py`（Phase 4）— D4.5 层 tag-gated 注入；`_should_inject_hidden_state_snapshot()` / `_format_hidden_state_snapshot()` helpers

**当前状态（Phase 4 完成）**：所有长期层写路径已激活并经 WriteEnvelope 门控。Dream 只读接入已完成（D4.5，tag-gated，bucket-only，fail-closed）。Dream 无写路径：`DREAM_DIRECT_WRITABLE = frozenset()`。

### 持久化（Phase 1.5）

| 函数 | 文件 | 说明 |
|---|---|---|
| `to_dict(state)` | `user_hidden_state.py` | 序列化为 JSON-compatible dict，纯函数，不写磁盘 |
| `from_dict(data)` | `user_hidden_state.py` | 反序列化；缺字段回退 default；`schema_version` 缺失→lenient 警告；`schema_version` 不匹配→返回 default |
| `load_hidden_state(uid)` | `user_hidden_state_store.py` | 从磁盘加载；文件缺失/损坏/schema 不匹配均返回 default，不抛异常 |
| `save_hidden_state(uid, state)` | `user_hidden_state_store.py` | 原子写入（`safe_write_json`）；返回 bool，不抛异常 |

**schema v2 证据化（工单 S5b）**：每个 `ScalarState` 新增 `evidence`（环形缓冲，最多 12 条 `{at, source, event_type, delta, ref}`，`ref` 为 turn_id / dream_id，不存原文与命中词）、`last_confirmed_at`（最近一次非衰减、非合并更新）、`last_decay_at`（衰减单独记录，`apply_time_decay` 不再覆盖 `last_update_source` / `last_confirmed_at`）。v1 经 `_MIGRATIONS[1]` 升级：evidence 为空，`last_confirmed_at` 取原 `last_updated`（原 source 为 time_decay/consolidation/init 时为空）。`integrate_event` / `integrate_impression` / `integrate_afterglow` 把 FieldDelta 追加为 evidence（`body_memory` 不记）。

读时派生量 `scalar_view(state, field)`（不持久化）：`confidence = min(1, n_recent/5) * exp(-days_since_confirmed/7)`，`n_recent` 为 14 天内 evidence 条数，无 `last_confirmed_at` 为 0。它是「对该估计值的可信度」，不是「强度」。另输出 `evidence_refs` / `counterevidence_refs`（按 delta 与 value 偏离中性值方向同号/反号分组）、`last_confirmed_at`、`update_source`。

门控开关 `hidden_state.confidence_gating`（默认 false）与 `hidden_state.min_confidence`（默认 0.3）：开启后 `hidden_need_score` 乘字段 confidence（低于阈值为 0）、letter_writer 隐性原因在置信不足时不触发、dream 快照置信不足字段输出 `unknown` 且 `_format_hidden_state_snapshot` / mirror 不渲染。关闭时行为不变，autonomy overflow Signal evidence 额外记录 `hidden_need_raw` / `hidden_need_gated` / `hidden_need_confidence`。观测：`GET /debug/user-hidden-state` 的 `scalar_views` 与 `evidence`。

**路径**：`user_memory_root(uid) / hidden_state.json`

**WriteEnvelope 说明**：store 本身不执行 envelope 门控。调用方在调用 `save_hidden_state` 前必须已持有 `WriteEnvelope(can_write_memory=True)`。

### Disk-wired integrator（Phase 2 + Phase 3）

| 函数 | 说明 | 可写层 |
|---|---|---|
| `integrate_event_and_save(uid, event_type, envelope, now)` | load → integrate_event → 仅 accepted + can_write_memory 时原子保存 | 中期层（deficit） |
| `integrate_impression_and_save(uid, impression, envelope, now)` | load → integrate_impression → 仅 accepted + can_write_memory 时原子保存 | 中期层（sensitivity.current） |
| `integrate_body_cue_and_save(uid, cue, response_tag, strength, envelope, now)` | load → integrate_body_cue → 仅 accepted + can_write_memory 时原子保存 | 长期层（body_memory） |

所有函数均在 `user_hidden_state_integrator.py`，是 Reality-side 的 disk-wired 入口。Dream 不得调用。uid 参数必须为 str 或 int，否则 TypeError。

### 类型守卫（Phase 3）

| 入口 | 守卫 | 异常 |
|---|---|---|
| `integrate_event` | event_type 必须是 `RealityEventType` | `TypeError` |
| `integrate_impression` | impression 必须是 `ImpressionInput` | `TypeError` |
| `integrate_event_and_save` / `integrate_impression_and_save` / `integrate_body_cue_and_save` | uid 必须是 str 或 int | `TypeError` |
| `nudge_current_sensitivity` / `discharge_touch_deficit` / `nudge_embodied_ease` / `reinforce_body_memory` | source 必须是 `UpdateSource` | `TypeError` |

### 长期层写权限（Phase 3）

| 字段 | 合法写入路径 | 需要 |
|---|---|---|
| `body_memory` | `integrate_body_cue*` | stamp_trigger / stamp_user_chat |
| `embodied_ease` | `nudge_embodied_ease`（调度器专用 pass） | stamp_trigger |
| `sensitivity.baseline` / `touch_need.baseline` | `apply_time_decay` + `consolidate_baselines`（调度器） | stamp_trigger |

所有路径均需 `WriteEnvelope.can_write_memory=True`。Dream 不得写任何字段。

### Dream 读取接口（Phase 2 定义，Phase 4 接入）

| 函数 | 文件 | 说明 |
|---|---|---|
| `load_dream_snapshot(uid, now)` | `user_hidden_state_store.py` | 唯一的 Dream 读取路径：load → to_dream_snapshot；只读，不写磁盘 |

**Phase 4 接入**：`dream_context.build_snapshot()` 在入梦时调用 `load_dream_snapshot()`，结果以 `user_hidden_state_snapshot` 键冻结进 `context_snapshot`。`dream_prompt.build_dream_prompt()` 在 D4–D5 之间检查 tag gate 后注入 D4.5 层。

**接入约束**：
- 只读：Dream 不得调用 save_hidden_state / integrate_* / apply_time_decay / consolidate_baselines。
- Tag-gated：当前触发 tag 为 `body_intimate` / `physical_closeness`；未命中 → 不注入。
- Bucket-only：注入内容只含字符串 label，不暴露 float / uid / timestamp / weight。
- Fail-closed：load 失败 / snapshot 格式异常 / tag 判断异常 → 不注入，记 warning，不阻断 Dream。

### 字段一览（UserHiddenState）

| 字段 | 类型 | 含义 | 默认值 |
|---|---|---|---|
| `sensitivity` | `SensitivityState` | 身体敏感度（baseline 缓变 / current 快变） | baseline=50, current=50 |
| `touch_need` | `TouchNeedState` | 触碰需求（baseline 基线 / deficit 未满足累积） | baseline=50, deficit=0 |
| `embodied_ease` | `ScalarState` | 用户在身体亲密维度的基础放松/紧绷体质倾向；向 SCALAR_CENTER(50) 回归，不向 0 回归 | 50.0 |
| `body_memory` | `BodyMemory` | 条件化身体线索→反应关联，最多 32 条 | 空列表 |

### 字段准入规则

问："如果换一个伴侣对象，这个值会归零吗？"
- **是** → 关系状态，不得存放在此模块（例：`body_familiarity` / `somatic_familiarity` 属关系状态，未来放 `relationship_state`）
- **否** → 可能属于用户自身体质，允许存放

### Integrator（Phase 1/3）

`core/memory/user_hidden_state_integrator.py` 提供的纯内存入口：

| 函数 | 输入 | 允许写字段 |
|---|---|---|
| `integrate_event(event_type, state, envelope, now)` | `RealityEventType`（Phase 3 TypeError 守卫） | `touch_need.deficit` |
| `integrate_impression(impression, state, envelope, now)` | `ImpressionInput`（Phase 3 TypeError 守卫） | `sensitivity.current`（仅增） |
| `integrate_body_cue(cue, response_tag, strength, state, envelope, now)` | str / float | `body_memory`（长期层） |

**RealityEventType**：
- `SEEK_COMPANIONSHIP` → deficit 放电（减少）
- `RECEIVED_COMFORT` → deficit 放电（减少）
- `NO_INTERACTION` → deficit 积累（增加）

**fail-closed 合约**：所有变更都需要 `write_envelope.can_write_memory == True`，否则返回 `IntegratorResult.rejected`，state 不变。

**长期层保护**：`sensitivity.baseline`、`touch_need.baseline`、`embodied_ease`、`body_memory` 在 integrator 内零写入。

### Dream 写入边界

`DREAM_DIRECT_WRITABLE = frozenset()` — Dream 不得直接写任何字段。
所有写入必须经 Reality-side integrator 持有 `WriteEnvelope(can_write_memory=True)` 后进入。

### Dream 投影：to_dream_snapshot()

返回低精度分桶，不暴露精确标量：

```python
{
    "sensitivity":    "low" | "mid" | "high",
    "touch_appetite": "low" | "mid" | "high",
    "embodied_ease":  "guarded" | "neutral" | "easy",
    "memory_cues":    [str, ...],
}
```

`embodied_ease` 分桶：`guarded` < 35，`neutral` 35–65，`easy` > 65。

### 关键常量

| 常量 | 值 | 含义 |
|---|---|---|
| `CURRENT_SENS_REGRESS_HL_DAYS` | 5.0 | sensitivity.current 向 baseline 回归的半衰期（天） |
| `SENS_BASELINE_CENTER_HL_DAYS` | 180.0 | sensitivity.baseline 向 SCALAR_CENTER 回归 |
| `TOUCH_DEFICIT_DECAY_HL_DAYS` | 10.0 | touch deficit 向 0 衰减 |
| `TOUCH_BASELINE_CENTER_HL_DAYS` | 180.0 | touch_need.baseline 向 SCALAR_CENTER 回归 |
| `EMBODIED_EASE_CENTER_HL_DAYS` | 90.0 | embodied_ease 向 SCALAR_CENTER 回归 |
| `MEMORY_EXTINCTION_HL_DAYS` | 45.0 | body_memory entry weight 向 0 衰减 |
| `BASELINE_LEARN_RATE` | 0.02 | consolidate_baselines 每次向 center 推进的比率 |
| `MAX_NUDGE_PER_EVENT` | 6.0 | 单次 nudge 最大 delta |
| `MEMORY_EVICT_EPS` | 0.05 | body_memory entry weight 低于此值时可被蒸发 |

### 现实侧信号映射（Brief 88 — H1 接线完成）

Phase 6 之前现实对话对 hidden_state 零写入（只被 Dream 单向喂养）；Brief 88 打通了
两条现实侧写入路径：

**§1 对话侧（`core/memory/user_hidden_state_reality_signals.py::process_reality_turn`）**：
接线点 `pipeline.effects.run_deferred_effects` 的 源回合表达解析之后，判定全部用现成数据
（tags / emotion / 现实轮 gap 快照 / 常量词表），零 LLM，fail-open。

| 事件 | 判定 | 效果 |
|---|---|---|
| `SEEK_COMPANIONSHIP` | (a) 距上次 owner 轮 ≥6h 的开场轮；(b) 命中 `_COMPANIONSHIP_WORDS` | discharge deficit |
| `RECEIVED_COMFORT` | tags ∩ {emotion.down, emotion.indirect, topic.health} 且本轮 assistant emotion ∈ {gentle, sad} | discharge deficit |
| `BODY_TOPIC` | tags ∩ {body_intimate, physical_closeness, query.body_state}（body_intimate/physical_closeness 与 Dream D4.5 门控同一标签集，由 `core/tag_rules.py` 产出） | sensitivity.current +2.0 |
| `AFFECTION_EXPRESSED` | 命中 `_AFFECTION_WORDS`（抱/贴贴/摸摸/亲/牵手级） | discharge deficit（小档 −3.0）+ sensitivity.current +1.0 |

同轮多事件允许并发触发，各自独立 capped（BODY_TOPIC/AFFECTION_EXPRESSED 的 delta 均
远低于 `MAX_NUDGE_PER_EVENT`）。**关键设计**：§1 中期层写入固定用本模块自建的
`stamp_user_chat()`，不看调用方传入的 envelope——只看 `trigger_name` 是否为空（trigger
轮零参与，scheduler 发起的发言不是 owner 的现实行为信号）。这套状态机自带阻尼
（`MAX_NUDGE_PER_EVENT` 封顶 / `current` 持续回归 `baseline`），全量映射被吸收的是
幅度不是方向。

**§2 NO_INTERACTION（调度侧）**：挂现有 `core/scheduler/triggers/hidden_state_decay.py`
的 12h decay tick（未新建 trigger），读 `presence.json`，gap ≥24h 且本逻辑日
（`core.scheduler.rhythm.logical_day`）尚未记账时 accrue。去重 stamp 落盘于
`hidden_state_no_interaction_stamp.json`（`user_memory_root(uid)` 下、hidden_state.json
旁；path_resolver artifact key `hidden_state_no_interaction_stamp`），重启后仍可读到，
不会重复 accrue。

**§3 body_memory 长期层（`integrate_body_cue_and_save`）**：`AFFECTION_EXPRESSED` /
`BODY_TOPIC` 命中且**调用方传入的 envelope.can_write_memory=True** 时，以命中词表词
（AFFECTION）或命中标签对应的 tag_rules pattern（BODY_TOPIC，取自 `body_intimate` /
`physical_closeness` 两个标签，`query.body_state` 的问询类词汇不产生 cue）为 cue 强化
长期条件化线索。这是本模块唯一检查调用方 envelope（而非固定 stamp_user_chat()）的
写入路径——长期层落盘比中期层更保守。

**观测**：`admin/routers/hidden_state_debug.py` 响应新增 `trigger_counts`
（`user_hidden_state_integrator.get_trigger_counts()`，per event_type/source 累计接受
次数，进程内计数，重启清零，仅用于验收接线是否在动）。

测试：`tests/test_hidden_state_reality_signals_brief88.py`。

---

## 语义向量库（X1）

阶段 A 已落地。见 [`docs/vector-store.md`](vector-store.md)。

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

# Memory Event MER-09 final repair gate (Brief 214)

The Reality ledger now has separate maintenance and realtime contracts.
`event_store.initialize()` is the only create/upgrade entry point; once a path
has been verified, `append_event()` performs only the bounded event insert and
indexed adjacency/turn/relation work. Realtime writes never execute schema DDL
or migration updates. Busy, locked, and schema-mismatch outcomes are
content-free process counters and remain fail-open to the legacy memory/send
path.

Legacy migration state version 2 binds progress to both the state version and
source digest. Trusted `turn_id + actor` uses the live canonical event ID;
matching live evidence is counted as `already_live`, while mismatched evidence
stops at the current offset as a conflict. `web`, `dream_echo`, and `coplay`
sources remain isolated. Unknown sources and assistant triggers without a
provable message time become `legacy_unknown`; neither file date, the previous
block time, nor import time is represented as their occurrence time.

Storyline aggregation schema/cursor version 2 validates the complete model op
batch on an in-memory copy and atomically commits arcs, nodes, cursor, and a
bounded consumed-material receipt. The cursor is `{version, day, offset}`, so
later appends to the same day remain visible. Inbox cleanup follows the durable
receipt; a crash between main-file commit and cleanup can only leave retryable,
already-consumed inputs and cannot duplicate nodes.

Default source-policy observability reports
`policy_filtered_query_count`, the number of queries that applied the policy.
The deprecated `rejected` field remains zero and is not an event count.

# Memory Event MER-10 post-gate corrections (Brief 215)

Legacy Markdown recall, salvage, and storyline aggregation share
`core.memory.event_log_source`. Blocks with `web`, `dream_echo`, `coplay`, or
an unrecognized explicit source are removed before keyword scoring, trace
construction, prompt rendering, or consolidation. Event-log vector rebuilds
index only filtered text under the `recent-safe-v2:` identity; older shared
blobs are ignored by recall scoring.

Migration dry-run performs a short-budget, read-only comparison against an
existing ledger and never creates SQLite or state files. Plan duplicates and
conflicts are distinct from ledger duplicates and conflicts. State version 3
resets v2 offsets, and `locked`, `busy`, and `schema_mismatch` remain explicit
indeterminate outcomes with `would_write=0`. Apply still requires a verified
offline backup, rechecks each event, and never advances past a conflict.

Storyline event-log cursor version 3 keeps independent canonical and legacy
`{day, offset}` checkpoints. Stable block receipts filter conservative v1/v2
rescans before LLM input. An isolated-only scan atomically advances only these
checkpoints without invoking the LLM; model, validation, commit, and inbox
cleanup failures persist content-free aggregation status without weakening
the existing receipt-based retry contract. The admin projection exposes only
cursor version, checkpoint summaries, inbox/receipt counts, and aggregation
status.

Shadow ledger reads start alongside legacy recall, use a four-worker bounded
executor, serialize only the same scope, and set SQLite busy timeout below the
wall-clock budget. Raw event-to-turn mappings survive until one final legacy
comparison. The proposer first selects event IDs and sources, filters isolated
events before projecting text, and validates both proposal endpoints again at
write time. Shadow recall and edge proposal generation remain disabled by
default and do not enter the Reality prompt.

# Memory Event identity soak readiness (Brief 217 repair)

`core.memory.event_store.initialize_existing_ledgers()` is the bounded startup
upgrade pass for existing canonical SQLite ledgers. It upgrades v3 files before
realtime writes and reports `status`, `upgraded`, `failed`, and `truncated` in
the event-store projection. It does not create missing scopes. The EventContext
observer remains fail-open for sending, but its admin setting refuses to enable
`observe` unless the readiness pass returns `ok`.

The observer snapshot rebuilds redacted counts, latency percentiles, and
ingress-to-evidence linkage from its durable JSONL trace, so restarts do not
reset a soak. Missing timing is `not_measured`; failed ledger appends are
`evidence:failed`, never committed. Versioned owner turns use the stable client
turn ID, and companion phone turns use the existing receipt hash.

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
