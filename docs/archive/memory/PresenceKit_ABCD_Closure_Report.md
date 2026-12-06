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

## Final acceptance matrix

PASS below means verified by the recorded automated/synthetic checks and
deployment diagnostics. It does not claim the owner's live conversation,
desktop or phone acceptance. No production conversation was generated as a test.

| ID | Result | Observable evidence |
|---|---|---|
| A-01 | PASS | RRF-selected canonical evidence text reaches the final prompt; revoked evidence is absent. |
| A-02 | PASS | Q1/Q7 and independent Q2/Q3/Q4/Q5 reads, with Q6 unified facts, run through real fetch. |
| A-03 | PASS | Short reply/thread context reaches semantic retrieval; explicit none makes no embedding call. |
| A-04 | PASS | Bounded summaries, decisions, commitments and open questions evolve across turns. |
| A-05 | PASS | capture_turn receipt IDs resolve through context fetch and final prompt construction. |
| A-06 | PASS | Independent store/process updates retain both references; stale CAS is rejected; OS lock initialization is protected. |
| A-07 | PASS | Final assembly preserves exact quoted text inside user-role data boundaries. |
| A-08 | PASS | Reported, fictional, tool/web and third-party speech fails confirmed-fact admission. |
| B-01 | PASS | Migrated facts and current scoped relationship snapshots reach unified reads and Q6 text. |
| B-02 | PASS | Dietary preferences use attribution-checked profile/unified facts; meals use the normal event ledger; old extraction/settings are retired. |
| B-03 | PASS | Relationship, quote and document source references survive migration; current edits leave legacy sources unchanged. |
| B-04 | PASS | Atomic records/chunks, interrupted repair, rerun and corruption detection pass; existing 116-record verification passes read-only. |
| B-05 | PASS | Atomic durable reservation permits one writer; restart preserves unknown submissions. |
| B-06 | PASS | Python 3.10 and 3.12 write timeouts retain outcome_unknown semantics. |
| B-07 | PASS | Read/write/discovery and hard/per-kind caps reject calls before invocation. |
| C-01 | PASS | Production scheduler tick invokes the bounded scoped goal driver. |
| C-02 | PASS | First ready step creates one stable linked wake; duplicate ticks do not duplicate it. |
| C-03 | PASS | Registered manage_goal Invocation binds owner/character/space/thread and existing permissions. |
| C-04 | PASS | Disabled/unreadable/terminal goals cannot execute; retry/backoff, pause, cancel and receipts are covered. |
| D-01 | PASS | Task category reaches actual text model selection with explicit presets preserved. |
| D-02 | PASS | One final assembly boundary provides provenance, budget, priority and content-free explain metadata. |
| D-03 | PASS | Original media must be authorized for the owner, character and space; revoked derivations disappear. |
| D-04 | PASS | Sensor observations and inferred interpretations remain separate; inference cannot become confirmed fact. |
| P-01 | PASS | Final code CI is green on Python 3.10/3.12, browser, architecture and offline evaluations. |
| P-02 | PASS | Production enqueue/suggester paths are retired; migrated scopes have one current write authority; compatibility readers remain explicit. |
| P-03 | PASS | Exact program manifest, protected-state hashes, authenticated health checks and verified program rollback are recorded below. |

Completed construction groups: P0-A1 through P0-A5; P1-B1 through P1-B7;
P1-C1/C2; P1-D1/D2; and P2-1 through P2-6. The matrix expands these groups
into the work order's individual acceptance IDs.

## Production call-chain changes

| Area | Before closure | Delivered path |
|---|---|---|
| Recall | Fusion IDs existed beside older injected text. | fetch -> independent candidates -> RRF -> canonical scoped hydration -> final prompt. |
| Thread evidence | Preview state could cite unpersisted message IDs. | capture receipt -> real event ID -> locked CAS thread update -> anchor. |
| Facts | Attribution and migrated reads were disconnected. | interpretation/gate -> existing profile/event writers -> unified facts -> task projection. |
| Domain edits | Legacy and migrated stores could compete. | Explicitly migrated scope -> self DB carrier; retained legacy data is compatibility evidence. |
| Goals | Stored plans lacked production driving. | scheduler tick -> scoped driver -> stable pin -> guarded wake -> execution receipt. |
| Models/media | Policy and digest availability were insufficient. | actual routed text client; scoped original-media reauthorization before projection. |

## Review finding closure and retained compatibility

PR #143 findings are covered as follows: #1 food capture (B-02); #2 migrated
fact reads (B-01); #3 default-enabled relationship classification (B-03);
#4 food settings/browser (B-02); #5 contextual recall (A-03); #6 execution
budgets (B-07); #7 lookup failure and #16 disabled goals (C-04); #8 scheduler
driving (C-01/C-02); #9 media grants (D-03); #10 prompt authority (A-07);
#11 quoted and #12 reported speech (A-08); #13 lossless quote reads (B-03);
#14 repairable migration (B-04); #15 working-memory concurrency (A-06);
#17 cross-version timeouts (B-06); #18 duplicate writes (B-05).

Reference scan used `rg` over the production pipeline, post-process, scheduler
and core modules. No food enqueue/extraction job or relationship suggester
remains in the live path. Remaining food references are the read-only store,
historical migration, path inventory/data accounting and compatibility profile/
identity projections; unified facts owns the replacement read projection.
Unmigrated scopes retain explicit legacy compatibility until authorized migration;
they are not silently switched to an empty new store. No historical user data
was removed. Future deletion candidate: remove compatibility readers, guards,
tests and documentation together after the rollback window and scope audit.
That additional cleanup was not executed in this task.

## Final validation and deployment evidence

Baseline: `6d88b8df8382bd83ac8555ebeba3ebc931034b79`.
Final deployed code: `ab83dd8cb6da1822b46e2f03d86627dd945cf5b6` (PR #150).
The subsequent report-only commit changes no program inventory entry.

Final source CI: [Tests run 47590463141](https://github.com/cicikat/PresenceKit/actions/runs/47590463141)
and [offline-evals run 47590463200](https://github.com/cicikat/PresenceKit/actions/runs/47590463200),
both successful at the exact deployed SHA. Full pytest: Python 3.10 **10012 passed,
71 skipped, 13 subtests passed** (144.47s); Python 3.12 **10012 passed, 71 skipped,
13 subtests passed** (118.79s). Serial state-isolation follow-up: **83 passed** on
each version. Browser, architecture, skip classification and bounded business
mutation checks passed. No unexpected skip or unresolved failed test remains.

Focused commands included the seven ABCD suites, `tests/test_abcd_closure.py`,
`tests/test_domain_legacy_verification.py`, document/quote cutover, goal/self-wake,
tool-failure, prompt-perspective and stage suites. The last focused Windows run
passed **83 tests** on Python 3.12.13. Python 3.10.20 focused routing/context
validation previously passed **172 tests**. Before-fix evidence failed at real
business assertions for reported speech, prompt authority, stale CAS and legacy
verification; it was not a collection/fixture failure. The final legacy test
also damages a synthetic stored annotation and requires hash verification to fail.

Local full regression at the preceding code revision reported 10073 passed,
5 failed and 4 skips; the final merged Linux matrix below supersedes that
failure list. No failure is left unassigned: the five CI contract/fixture gaps,
36 historical representation mismatches and Windows lock race were repaired
and retested. The Linux skip classification and state-isolation/mutation gates
passed. The smoke-only job is intentionally disabled on main in favor of full CI.

Admin browser acceptance used a synthetic isolated installation: open memory
center -> character records -> query, observe retired food settings, migration
verification/history counts and enabled return state. Visible empty-fixture
result: zero pending, failed and stored records; no null-route request. Versions
are `abcd-closure-final-e` for tools/i18n and `abcd-closure-20261206` for fragments.

VPS runtime: Python 3.12.3. Final deployment matched **972
program files**, with zero missing, changed or extra files. Protected-state
inventory before/after the stopped update: **6330 files, 993854955 bytes,
unchanged**, aggregate SHA-256 `c4a8bb3fa1e4bd029d77ab78f34c53973367a5e9ba022373326b93711d088818`.
The final stop/update/start interval was **23.21 seconds**.
Service is active/running with NRestarts=0. Authenticated read-only checks all
returned 200: health, model presets, feature flags, API-call observability and
tool-idempotency observability. Post-start ImportError, ModuleNotFoundError,
SyntaxError, NameError and AttributeError counts were all zero.
Program rollback `_update_backup_source-ab83dd8cb6da` passed manifest validation.
The program ZIP SHA-256 is
`1becac3bdbf63c79a219515fc2f025d644690bb74e958f9fe13eaa1b4c2f1178`.
Config/private roots were not replaced; dependency files did not change from
baseline and no dependency upgrade or unrelated infrastructure change ran.

Production migration statistics were obtained only by read-only verification:
**116 checked, 0 missing, 0 duplicates, 0 hash mismatches**. Existing sources and
targets were retained; no production migration, deletion or new data backup ran.
Synthetic migration tests cover dry-run, run, verify, retry, chunk loss and scope
isolation; these counts are distinct from the production read-only inventory.

Rollback: stop the service, use the existing updater's `--restore-backup` with
the verified program rollback named above, verify its manifest and restart.
It restores program files without overwriting private roots. No data restore is
needed for this program-only update; any separate state incident follows the
existing inventory-based backup/restore runbook and requires a selected existing
restore point. No fresh data recovery point was created, per the owner's request.
See `docs/user/server-backup-and-upgrade-runbook.md` and
`core/backup_state.py` for that established procedure.

Deployment admission: **PASS**. No remaining implementation or CI blocker.
The owner's live conversational/client acceptance remains to be performed by
the owner and is not represented as automated PASS.

## Construction commits

| Phase | Commit | Merged PR |
|---|---|---|
| A | `a6920548fe542d435d9b3b41d590b419259cc1c0` | #144 |
| B | `beb697acce2e1093e734b9d767676c41521eb8f3` | #145 |
| C | `257a2cdfb8541a45f3c4a1c6ae07803d56904540` | #146 |
| D | `99d729565db75f45c1f787bdf7a6383744e24c14` | #147 |
| E | `725c3c26672745d04daa80d35ad1dc05e0e3060a` | #148 |
| CI closure | `624938fd53e7e7b4bf0cfe9cb3fe2a191db43775` | #149 |
| Historical compatibility/Windows lock | `dd58ffd1d1124918a5ac9cdf089e7f453e9ac1e2` | #150 |

Merge commits, phases A/B/C/D/E/CI/historical compatibility respectively:

- `d13a1de5d4b883feb3c04b00a91878f477f6f96d`
- `7326293c4d1b2f8f0d4fa71fb970831b46050614`
- `9e83843662f770cbb743123dc28c07da9eaf25cf`
- `70574b09e3917908857a28e5d14a7d94218b77a8`
- `07b3e4ae40361717e342edadeb68837c1bb03e77`
- `03919c6672723570655dfbf7059fc8e3ee28dcb0`
- `ab83dd8cb6da1822b46e2f03d86627dd945cf5b6`
