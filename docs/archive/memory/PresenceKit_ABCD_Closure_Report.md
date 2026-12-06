# ABCD integration closure

Baseline: `6d88b8d` (PR #143). Work is delivered in independent phases.
Untracked owner work orders are preserved. Production data migration and
deletion are outside this authorization; deployment is program-only, without
a new production backup as requested.

## Phase A — working memory and attribution

- Context preview no longer persists phantom message references. Successful
  Event Store append receipts update the thread with the real evidence ID.
- Independent Q2/Q3/Q4/Q5 lexical reads complement Q1 canonical retrieval and
  Q7 episodic retrieval. RRF-selected events are hydrated through the canonical
  visibility fence and replace the event text injected into the final context.
- Contextual short queries reach the embedding and bottom-level retrieval gate.
  Explicit `recall_policy=none` continues to prohibit retrieval.
- Disk CAS reads the latest JSON under a shared thread/process scope lock;
  unique replacement filenames and bounded CAS retries prevent lost updates.
- Thread summaries evolve with bounded decisions/questions/commitments.
  Anchor data uses a user-role JSON boundary instead of system authority.
- Reported and fictional speech is excluded from user assertions. Profile,
  temporal-fact extraction and identity synthesis apply attribution filtering.

Changed production files: `core/scoped_file_lock.py`,
`core/memory/session_working_memory.py`, `core/memory/reality_context.py`,
`core/memory/working_recall.py`, `core/memory/fixation_capture.py`,
`core/memory/fixation_identity.py`, `core/memory/turn_interpretation.py`,
`core/memory/unified_facts.py`, `core/memory/user_profile.py`,
`core/prompt_thread_anchor.py`.

Validation on Windows / Python 3.12.13:

- Baseline: seven existing ABCD suites: **149 passed**.
- Phase A: `pytest -q tests/test_abcd_closure.py
  tests/test_session_working_memory_b01.py tests/test_memory_abcd_b02.py
  tests/test_fetch_context_lowinfo_gate.py`: **98 passed** before the final
  identity filter; broader verification follows in final regression.
- Initial regression exposed duplicate initial-thread seed queries; fixed by
  only querying Q3 when a pre-existing thread exists.

The above is automated evidence, not live conversational acceptance.
Final acceptance matrix, commits, CI and deployment evidence follow below.

## Phase B — migration integrity and tool execution

- Migrated facts participate in unified task-filtered reads with readable Q6
  projection. Full fact metadata is retained in the existing value carrier.
- Relationship rows with absent `enabled` follow legacy default-on semantics;
  explicit false stays excluded. Internal migration reads bypass export
  redaction; external self-DB query output keeps redaction.
- Main records and chunks commit in one transaction. Reruns rebuild missing
  chunks from retained sources. Verification compares reconstructed stored
  values as well as hashes. No production migration was executed.
- Tool writes reserve hashed submission keys atomically in durable SQLite.
  Unknown/in-flight reservations survive restart and never expire into an
  automatic second side effect. Successful receipts obey configured TTL.
  Counts are available at `/observability/tool-idempotency` (`state.read`).
- Python 3.10 timeout exception is caught explicitly. Per-kind tool budgets
  are checked before native and relay execution, including zero/invalid caps.
- Profile extraction accepts stable dietary preferences; individual meal
  evidence remains in the normal event ledger. Food settings show retirement
  without dereferencing a null route; static JS version was incremented.

Phase B validation: Python 3.12.13, migration/preflight/closure suites:
**39 passed**. Combined with B02: prior run **61 passed**. New regressions
exercise migrated fact reads, missing-chunk repair and concurrent durable
idempotency reservation. Browser verification is tracked in final regression.

## Phase C — production goal driver

Scheduler ticks now invoke a bounded driver for each existing owner/character
self-wake scope. The driver recovers due waits/retries and schedules the first
ready step, using linked IDs, cross-process driver locking and stable pin keys.
The wake executor checks configuration, current goal state, expiry and execution
budget before calling the model. Unreadable goals fail closed with finite retries;
missing/terminal goals close their pins. Disabled goals defer without executing.

`manage_goal` uses a domain Invocation adapter, never model-provided identity,
source or authorization. It supports create/list/read/plan/ready/wait/block/cancel/
result/complete. Existing tool permissions remain authoritative for every action.
The receipt distinguishes a saved plan from actual execution.

Validation: goal, closure and self-wake suites: **61 passed** (Python 3.12.13).
Earlier schema/architecture run: 409 passed, 2 failed; both root causes repaired:
injected scheduler time was not propagated to goal admission, and a dynamic
JSON import violated the dependency guard. Final matrix reruns these guards.

## Phase D — model routing, prompt boundary and media grants

- Actual text model client selection now calls the task-routing category policy
  before the existing model registry. Main chat, summary and identity calls use
  it; explicit preset selection and specialized vision/audio clients retain
  their existing ownership. The existing consolidation category is preserved.
- Final prompt assembly isolates facts, recalled events, task context and tool
  results as user-role JSON data before budgeting. Assembly explains trust,
  source, priority and budget without introducing another prompt pipeline.
- Resource refs reauthorize through scoped original-media resolution; global
  digest presence is no longer sufficient. Character/space mismatches and
  unverifiable legacy refs withhold descriptions. Canonical event hydration
  withholds unavailable media derivations, and source visibility gates exclude
  such evidence from episodic/dossier summaries.
- Sensor observation/inference contracts remain separate and inferred sensor
  labels cannot enter confirmed facts.

Validation: routing/media/background/closure suites: **49 passed** on Python
3.12.13 before the final revocation visibility check. A routing fixture was
corrected to supply explicit `user_said` evidence rather than only a model
narrative, as required by the attribution boundary.

## Phase E — end-to-end regression and read/write cutover

`domain_cutover` is an adapter over the existing character self DB tables, not
a new store. Migrated scopes now write quote snapshots/notes and document notes
there. Relationship admin edits become a current scoped snapshot projected by
unified facts. Legacy files remain read-only compatibility evidence; unmigrated
scopes retain their original authority until explicitly migrated. New writes
and rerun migration use the same current source, avoiding overwrite by old notes.
Empty migrations get a transaction-complete marker. Legacy physical fact values
and document hashes remain verifiable without rewriting production data.

New regressions prove current quote/document/relationship writes leave the old
store unchanged, and rerunning migration preserves a new quote note. Real
`capture_turn` receipts, context fetching and final prompt construction use the
same resolvable event IDs; `none` makes no embedding request. Independent OS
processes update the same working scope without lost references, and a new
process observes an unknown durable tool reservation instead of claiming again.

Further repairs:

- RRF trace/state audit follows the evidence actually injected.
- Context role isolation occurs after section arrangement/budgeting, preserving
  exact user text, section wrappers, ordering and existing character budgets.
- Fact attribution handles list-valued original speech and self-reported
  relationship changes without misclassifying them as third-party subjects.
- Goal/self-wake and document-note mutations use shared process locks.
- Windows extended-length path aliases are normalized after link rejection;
  concurrent durable reservations still remain inside the validated data root.
- Worker directory cleanup uses a checked, scoped native filesystem operation.
- Tool error logs retain content-free frame locations; event traces omit input
  IDs from result summaries. Tool translations and contract maps are current.
- Old global dossier-suppression assertions now verify overlap-only suppression
  and preservation of uncovered evidence. UI guards follow the current navigation
  and independent versioned assets. Ephemeral UI fixtures explicitly supply a
  valid model preset, readable character policy and a realistic execution budget.
- Food admin exposes retirement, scoped migration verification and history counts.
  Updated fragments and JS/CSS load versions are checked through the browser.

Validation during this phase (Windows / Python 3.12.13):

- First full run: **10027 passed, 45 failed, 4 skipped**; failures were retained
  and repaired rather than hidden. CI at the previous SHA independently exposed
  the same functional/fixture gaps (and its platform-specific skip matrix).
- Focused cross-domain regression: **173 passed**.
- Latest new end-to-end/concurrency/cutover suite: **23 passed**.
- Quote/document/relationship cutover group: **51 passed**.
- Ephemeral-status group after fixture correction: **10 passed**.
- Final full matrix and CI are recorded below after completion.

## Final CI repair

The first full run on merge `07b3e4ae40361717e342edadeb68837c1bb03e77`
reported 10073 passed, 5 failed and 4 platform skips locally; both Linux CI
Python versions reported the same five failures (10006 passed, 71 skipped).
The canonical idempotency path is now registered; prompt coverage asserts
exact source text alongside deliberate overlap removal; the stage model mock
accepts the production character scope; redacted diagnostics retain their
Traceback marker. The browser waits for its lazily created proxy control.
Migration authority checks now query one matching row, and prompt explain
metadata retains only the layer and character count of removed duplicate text.
The corresponding focused regression run passed **353 tests** on Python 3.12.
No failed business assertion was removed or marked skipped.
## Historical physical-format compatibility

Post-deployment read-only verification found 116 retained records, with zero
missing/duplicate records but 36 representation mismatches: one old relationship
predicate and 35 old document records. Verification now reconstructs the exact
legacy relationship hash and retains original document payloads as their hash
baseline. New writes still use the current representation. Legacy relationship
reads receive source-specific predicates without changing stored bytes.
A synthetic old-format regression first failed at verification; it now also
checks that verification leaves rows unchanged and detects damaged note content.
A separate read-only candidate process verified the existing 116 production
records with zero missing, duplicate or hash mismatches; no migration was run.
A Windows concurrent-process regression exposed a lock-byte read before lock
acquisition. Initialization now occurs inside the acquired OS lock.