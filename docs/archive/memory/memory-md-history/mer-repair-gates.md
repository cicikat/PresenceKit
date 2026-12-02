<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 2026–2102 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：历史/过程性质，归档保留 -->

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

