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
