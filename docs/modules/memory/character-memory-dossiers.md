# Character memory dossiers

This document is the current contract for Brief 258. It defines a derived,
revisioned topic-memory capability for one owner and one character in Reality.
The evidence ledger remains the evidence authority. A dossier is never evidence
and must never be dual-written back into event log, episodic memory, identity, or
storyline.

T7-B (2026-12-02): dossier candidate search and ID reads exclude conclusions
whose precise event evidence is withdrawn, including repair_pending before
projection cleanup. Ingest/late-evidence reads use the Event Query owner's
bounded visibility/source filtering. apply_operations serializes validation
and commit with recovery; existing occurrence evidence and processing receipts
are checked alongside new evidence. Committed operation receipts still replay
their original outcome. Restore requires recomputation and never reinstates a
stale understanding. See [T7 evidence](../../archive/memory/migration-cutover-t7.md).

## Authority and path census

| data | writer authority | read/prompt path | dossier relationship |
|---|---|---|---|
| Reality evidence | `event_store.append_event()` and tombstone/correction APIs | bounded `event_query` / event tools; automatic event shadow remains non-injecting | canonical evidence; referenced by stable event ID only |
| pending perception/current turn | `pending_perception` and the frozen turn scope | current turn only | may be shown as `ephemeral` input, but cannot receive a fabricated event ID or be committed as durable evidence |
| episodic / mid-term | fixation/reflection writers | legacy recall and prompt layers | compatibility derived memory; may supply `legacy_unknown` source items but never becomes evidence |
| identity/profile | dedicated identity/profile writers with provenance | prompt identity/profile layers | separate authority; dossiers do not write it and it does not overwrite dossiers |
| storyline | append-only storyline writer | storyline prompt layer | independent narrative product; both may cite the same event, neither imports the other's prose as evidence |
| dossier | `core.memory.dossiers` controlled operations | dossier tools and bounded dossier prompt layer | sole authority for current topic understanding |
| revision/provenance | dossier operation ledger plus existing fail-open provenance log | memory-detail/admin reads; not automatic prose | records the change, never acts as supporting evidence |

### Interpretation authority map (work order S3)

Authority classes follow `core/memory/authority.py`. Precedence when stores disagree:
`canonical_evidence` > `user_stated_fact` > `topic_authority` (dossier) >
`identity_authority` > `derived_compat`. `narrative`, `ambient` and `character_self`
do not take part in factual arbitration. Cross-store arbitration is not yet enforced
in code; this table is the contract later work orders implement.

| store | conclusion held | writer | prompt layer | authority / lineage | overlap with dossier | wins on conflict |
|---|---|---|---|---|---|---|
| memory event store | raw reality evidence | `event_store.append_event()` | none automatic | canonical_evidence / event_ids | cited by event id | evidence |
| profile important_facts | user-stated durable facts | profile writers | profile layer | user_stated_fact / none | same topic facts | important_facts (user-stated) |
| pinned_facts | user-pinned facts | user/admin | facts layers | user_stated_fact / none | same | pinned_facts |
| user_facts (global, uid-only) | user facts across characters | user_facts writers | user_facts layer | user_stated_fact / none | same | user_facts |
| relationship_facts / user_relation | who we are to each other | relation writers | relationship layers | user_stated_fact / none | relationship topics | relationship_facts, then dossier |
| dossier | current topic understanding | `core.memory.dossiers` | `6b_memory_dossiers` | topic_authority / event_ids | self | dossier over identity and derived |
| user_identity | stable behavior patterns | identity writers | `6a` | identity_authority / days_only | pattern-level topics | below dossier |
| episodic (incl. core memory) | derived episodes | fixation/reflection | `6c_episodic` | derived_compat / event_ids | same events | below dossier |
| mid_term | derived summaries | fixation | mid_term layer | derived_compat / event_ids | same events | below dossier |
| storyline | narrative arcs | storyline writer | `6h_storyline` | narrative / event_ids | may cite same event | not arbitrated |
| user_hidden_state | decayed internal state | integrator | D4.5 / soft hints | ambient / none | none | not arbitrated |
| traits / author note | character self | character writers | traits/author layers | character_self / none | none | not arbitrated |

Roadmap (not in S3): identity vs dossier understanding conflict detection (S2
`conflict_candidates` supplies candidates); lineage fields for important_facts and
relationship_facts.

The physical path is
`runtime/memory/{char_id}/{uid}/memory_dossiers.sqlite3`, resolved only through
`MemoryScope` and `path_resolver`. The database is derived and rebuildable. It
does not copy evidence text. Scope is always `(uid, char_id, realm=reality)`.

## Schema and identifiers

All identifiers are opaque lowercase UUID hex strings generated by the server.
Names, aliases, member lists, timestamps, and summaries are not identifiers or
idempotency keys.

* `dossiers`: stable ID, title, aliases, description, status
  (`active|dormant|merged|retired`), revision, redirect target, timestamps.
* `occurrences`: stable ID, optional occurrence key, participants, time lower and
  upper bounds, time certainty, assertion kind
  (`user_stated|observed|inferred|legacy_unknown`), experience state
  (`confirmed|planned|cancelled|reported|hypothetical|assistant_suggestion`),
  status, revision. An
  occurrence has one or more evidence references; it stores no evidence prose.
* `occurrence_evidence`: occurrence ID, reference kind, source ID and source
  revision. `event` references must resolve in the same scope. Missing historical
  lineage uses `legacy_unknown`; it is never upgraded by guessing.
* `memberships`: dossier-to-occurrence membership with active/retired state.
  An occurrence may belong to several dossiers.
* `relations`: typed dossier relation (`related|follows|tentative_cause`) with a
  tentative flag. A model-proposed cause can only be `tentative_cause`.
* `understandings`: immutable versions containing summary, conditions, time
  range, supporting and counterexample occurrence IDs, confidence reason,
  `character_feeling`, coverage ingest sequence, source-policy revision,
  revision and `supersedes_id`. Exactly one active understanding is selected by
  each dossier revision.
* `operations`: durable receipt keyed by operation ID and request digest. It
  records actor, chain (`owner_chat|maintenance|admin_recovery`), expected and
  committed revisions, source-policy/rules revision, result, reversal link and
  timestamps. Reuse with another digest fails closed.
* `source_items` and `processing_commits`: the Brief 259 per-item ledger.
  Keys are scope + store kind + stable source ID + source revision. Processing
  status and semantic outcome are separate. The read-only inventory reports
  evidence/derived/archive denominators, ingest time ranges and a 30-day
  first-night candidate cut without copying prose. Creating a dry-run history
  manifest seeds pending rows without copying source prose; a changed revision
  leaves the old row and opens a new pending row. Bounded claims take a stably
  ordered
  `pending`/`retryable_failed` slice by `priority_class`
  (correction → active_theme → recent → remaining), keep a cold-theme share for
  remaining history, mark the slice `running` with a task id and
  lease, and look up already-linked dossiers by evidence ID. Titles, aliases
  and membership lists are presentation only and are never idempotency keys.
  An expired lease is reconciled against `processing_commits` before retry: a
  receipt makes the item `committed`, otherwise it returns to `retryable_failed`.
  A write failure releases the claim without a receipt. A committed source
  watermark is an ingest sequence/revision, never only `occurred_at`.
  Store-level JSON progress remains an operator snapshot, not the item
  authority.

Times are UTC instants. Uncertain experience time is an inclusive lower/upper
interval and retains its certainty label. Ingest sequence is monotonic within
the evidence source and detects late/backfilled evidence. Counts use confirmed,
deduplicated active occurrences and always report coverage plus unknown fields.
Plans, cancellations, quotations, hypotheticals, assistant suggestions, and
duplicate summaries are not confirmed user occurrences.

## Operations and concurrency

Create, rename, merge, split, relate, revise, retire, restore, invalidate, and
revert are structured operations. Every batch validates all same-scope
references, status transitions, redirects, expected revisions and source-policy
revision before a single SQLite transaction commits. A conflicting CAS returns
`revision_conflict`; maintenance must reread and recompute. No model or network
call runs while the database lock or transaction is held.

Merge retires sources with a redirect and is reversible. Split creates new
stable IDs and explicit memberships; it never infers evidence lineage from
prose. Rename changes presentation only. Retire removes a derived object from
normal recall without deleting evidence. Restore/revert creates a new revision
and operation linked to the old one; history is not rewritten.

## Grants and principals

The server constructs the principal from the frozen Reality owner/character
scope. Model arguments cannot select a principal, realm, grant, or source
policy.

| chain | grant | allowed | forbidden |
|---|---|---|---|
| owner chat | `memory.dossier.read`, `memory.dossier.write` | bounded search/read and structured derived-memory edits | SQL/files, source evidence mutation, workspace/process, cross-scope access |
| maintenance Work Session | `memory.consolidation` | bounded evidence read and the same dossier operation validator | conversation send/capture, slow queue, workspace/process/browser, evidence mutation |
| admin metadata | `state.read` | configuration, counters, backlog and error metadata | dossier/evidence prose |
| admin detail | `memory.read` | bounded dossier, evidence and revision detail | unscoped reads or arbitrary writes |
| admin control | `admin` | configure, pause, revoke, resume and explicit recovery | becoming a model-selected principal |

Revocation stops new claims and operations. Running external model calls may
finish, but their patch is rejected when the grant or policy revision is
rechecked at commit.

## Invalidation and recovery

An evidence tombstone/correction, changed source revision, source-policy change,
grant revocation, or reverted operation adds an invalidation in the same scope.
Affected memberships/understandings immediately leave normal recall and become
`needs_recompute`; dossier indexes and caches are keyed by dossier revision and
must not return older prose. Tombstoned evidence is not physically destroyed by
this capability. `legacy_unknown` cannot be resolved unless an explicit source
reference is later attached.

The operation receipt is checked before retrying an unknown outcome. A source
item becomes committed only in the same transaction that publishes its derived
revision and processing commit. A crash before commit leaves the claim running
until the lease expires, then reconcile returns it to `retryable_failed`. A
crash after commit is recovered from the receipt and cannot create another
active conclusion. Model success with a failed write does not mark the item
committed.

## Coexistence, cutover, and rollback

| phase | dossier path | legacy recall/writer | rollback |
|---|---|---|---|
| disabled | no prompt/tool injection | unchanged | no action |
| shadow/read | build/query dossiers without prompt injection | unchanged and authoritative for chat | disable dossier reads; derived DB retained |
| scoped rollout | dossiers are the sole current-understanding output for topics they explicitly own | legacy fallback remains for unowned topics; overlapping summaries are suppressed | disable scoped rollout and resume legacy recall |
| mature | new topic understanding writes only to dossiers | episodic/storyline keep their independent purposes; removal requires a later approved brief | restore prior active dossier revision or disable new recall; never overwrite evidence |

No phase feeds dossier prose into an old writer. Rollback disables new claims and
dossier prompt injection, restores the selected derived revision where needed,
and preserves evidence and user corrections received during the rollout.

## Owner-chat tools and prompt recall

The memory category exposes `search_memory_dossiers`, `read_memory_dossier`,
`search_dossier_events`, `update_memory_dossier`,
`request_memory_consolidation`, and `get_memory_consolidation_status`. Each tool
uses the server-frozen owner and character; group calls are rejected. Detail
reads are offset-paged and capped at 50 occurrence references. A full-history
request only creates a durable `memory.consolidation` task and returns its task
ID; it never scans history in the owner-chat request.

Automatic recall injects at most three dossiers and 1200 characters in layer
`6b_memory_dossiers`. It follows ledger ingest order (not occurrence time) to
show matching late/new evidence next to the last current understanding. Such
evidence is explicitly marked unreviewed. When a topic is owned by a dossier,
the pipeline suppresses the overlapping event-log and episodic prompt prose for
that turn while retaining their diagnostic retrieval trace. With no dossier
hit, legacy recall remains the identifiable fallback. The layer participates in
normal prompt trimming and ablation.

## Implemented control plane and rollout status

The implementation is default-off. `memory_consolidation.enabled` controls
automatic claims; `paused` is a fail-closed global stop, and per-scope task
pause/cancel remains durable in Task Manager. The worker runs only in the
configured local night window after the idle threshold, with one global worker,
per-scope fairness, global/per-scope daily budgets, provider backoff, and a
post-model grant/policy recheck before commit. Empty evidence performs no model
call. The maintenance request keeps a user turn so providers that reject
system-only chats stay usable. A failed work session for the same task
idempotency key is reopened on a later claimed attempt instead of remaining
terminal. After a terminal failed first-night task, a later operator pass
opens a new claimable task instead of reporting no work while backlog remains.
Unknown external outcomes are never automatically replayed without a
matching durable maintenance receipt. Closeout does not treat leftover
dossier backlog as understood.

The admin surface exposes content-free effective state and backlog through
`GET /observability/memory-consolidation` (`state.read`), bounded dossier detail
through `GET /memory/dossiers*` (`memory.read`), history-item receipts through
`GET /memory/history-source-items` (`memory.read`), and configuration/control
through `PATCH /settings/memory-consolidation` plus
`POST /memory-consolidation/control` (`admin`). Isolated calibration is
`POST /memory-history-reconciliation/control` with `action=calibrate`; it
records redacted latency/token/retry facts and freezes the first-night range
without applying patches. `action=admit` freezes go-live date, timezone,
manifest, range totals, grant, preset, hard budgets, morning stop and restore
strategy; it does not run first-night. Identifiers in metadata-only
observability are hashed; dossier prose and evidence remain behind `memory.read`.

Production enablement is not implied by implementation or tests. C6-C7 admits
the freeze record only. Explicit `action=run` uses `run_operator_pass` so a
disabled scheduler can still execute one bounded same-scope pass, records
`last_closeout`, and never treats excluded/deferred as understood. Real
first-night/next-morning evidence still requires Brief 259 D and the separately
authorized Brief 258 F shadow, scoped and expansion gates. Desktop/mobile
protocols, queues, ack/TTL and native settings are unchanged.
