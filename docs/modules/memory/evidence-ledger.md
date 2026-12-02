<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 114–412 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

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

## Memory Event 09: T7-C primary recall cutover (retired shadow rollout)

**T7-C 已切换（2026-12-02）**：`core/memory/event_recall.py::fetch()` 已正式接管
Reality 主召回（`RealityContextReader.fetch()` 与 `agent_context.build_agent_context()`），
旧主召回直接入口 `event_log.search()`、`episodic_memory.retrieve_mixed()`、
`episodic_memory.retrieve_fallback()` 以及 `event_shadow_recall` / `event_retirement`
陪跑比较链已退休删除（`event_recall.py` 仍复用 `episodic_memory` 中的 `_load_memories`、
`select_mixed`、`select_spontaneous`、`format_for_prompt` 等底层函数；`event_log`
日文件只读解析器保留给 `short_term`、`long-message`、`conversation_recovery`）。

`event_recall.fetch` is the single primary Reality reader. Event Store is the
evidence authority. Existing sqlite-vec candidates are admitted by actual event
or turn identity before K; derived narratives require every lineage reference to
resolve under the same scope/source/time/withdrawal snapshot. Existing M4 ranking,
buckets, two-hop selection, explicit spontaneous selection (`recall_policy="spontaneous"`)
and narrative formatting are shared domain functions, with no alternate legacy reader on failure.
Dossier composition (`memory_dossiers`) runs inside `event_recall.build_candidate_context()`
using the same canonical visibility snapshot and suppression policy (`global` or `overlap`).
Bounded raw excerpts reserve space for multiple seeds and retain matching canonical text.
Low-information backchannels still run bounded mixed episodic selection against visible
lineage. They request no event seeds, dossier, embedding, web or spontaneous fallback;
unmatched backchannels remain empty. `recall_policy="none"` skips all primary recall.
`recall_trace` records content-free `event_recall` metadata (`event_ids`, `episode_ids`,
`semantic_status`, `history_state`, `withdrawn_event_count`, `elapsed_ms`), never bodies.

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
See the [T7 implementation and authorization boundary](../../archive/memory/migration-cutover-t7.md).

T7-A/B (2026-12-01): hidden/tombstoned events expose no topics as well as no
payload. Shadow excludes them at seed/window/related admission; trace and
the existing observability records include `withdrawn_event_count`, the
distinct withdrawn IDs encountered by that bounded query, not a global
deletion count. Older traces may omit the counter. The primary recall path
is unchanged; see [T7 findings and remaining gates](../../archive/memory/migration-cutover-t7.md).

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
See [review evidence](../../archive/memory/migration-cutover-t7b-review.md).

## Memory Event retirement status (T7-C cutover complete)

T7-C 主召回切换已在用户明确授权下完成，`event_shadow_recall` 与 `event_retirement`
草稿门控模块及 `/observability/memory-event-shadow-recall` 已退休删除；
`GET /observability/memory-event-migration` 保留用于查看每 scope 历史迁移状态（不含 `retirement_draft`）。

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

