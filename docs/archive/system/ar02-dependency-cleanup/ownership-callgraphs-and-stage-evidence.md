<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/refactors/ar02-dependency-cleanup.md` 第 730–1024 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/refactors/ar02-dependency-cleanup.md`。类别：决策记录，归档保留 -->

## Ownership and regression matrix

| Opening edge / reason | Unique owner after migration | Regression |
|---|---|---|
| dispatcher → registry → dispatcher; domain implementation lookup, mutable registry replacement | registry initializes one identity; definitions import actual domain owners; scoped temporary overrides | modularization, MCP lifecycle, schema snapshots |
| policy / exposure / execution → facade for config / grants / result / helpers | policy admission, exposure presentation, invoker trusted binding, outcome classification; direct imports from actual owning modules | production execution, permissions, schema, tool loop, result / ACK / audit |
| owner service → chat router for probe monkeypatch | owner_chat.prepare; core callers invoke it directly | mobile/owner/desktop receipts, cancellation, frozen role, streaming failure |
| dream child → dream facade for shared helpers, paths and peers | dream_common HTTP validation; domain routers own HTTP helpers; core/dream owns state and authoring | Dream CRUD / hard exit / wake / isolation and OpenAPI |

## Call graphs

Before: facade → implementation → facade (runtime lookup and test patch seams).

After target:
```text
tool_dispatcher (stable API) → registry / exposure / execution
registry → domain definitions + existing register_tools; MCP → same registry
exposure → policy; execution → policy / validation / invoker / outcome
invoker → registered domain adapter → domain implementation
chat/mobile/owner_turn → owner_chat.service → prepare / generation / delivery
prepare → pretool_router → pipeline; delivery → turn_sink → channels
dream (composition) → sessions / archives / observability / presets / worlds / scenarios
Dream children → dream_common / core.dream state, authoring and layered paths
```

## Stage evidence

Baseline and each stage are recorded below after execution. Full synthetic snapshots/logs: ignored `.tmp/ar02-*`. No user-private data is an input.

### A — registry and domain ownership

- Opening targeted run: **165 passed / 0 failed / 0 skipped**, Python 3.12.13.
- Registry/schema/probe/OpenAPI/routes snapshots are byte-equivalent as JSON values:
  163 entries, 96 default schemas, 4515-character probe, 65 mounted routes.
  Registry hash `40c9fbf7ca1856c00f988944babd1a882e1e051b46f10df83fa49c1ebe2857f8`;
  OpenAPI hash `6d7ba2b70a6048dfb09d650661d6f6cfb8bd1cfe5bacf17035753e95d855952f`.
- Definitions now import actual owners, including their own adapters/functions.
  Action transport mapping belongs to devices; legacy active-character fallback
  belongs to context. No copied business state or new service container.
- Registry owns composition/identity and explicit `temporary_registry`; reload
  and repeated initialization preserve entries and extensions. MCP mutates it
  directly. Full-attribute test replacement migrated to identity-preserving
  overrides; per-test registry teardown prevents dynamic MCP state leakage.
- First expanded run: 118 passed / 5 failed (test isolation leaked entries);
  repaired teardown, same group 123 passed; additional lifecycle test included
  in final A run. Failure assertions were not loosened.
- Commands: `python -m pytest -q tests/test_tool_modularization.py
  tests/test_mcp_client.py tests/test_tool_schema_portable.py
  tests/test_execute_structured_production.py tests/test_action_trace.py
  tests/test_tool_probe_reader_scope.py tests/test_mcp_local_effect_policy.py
  tests/test_mcp_optional_metadata.py --tb=short`.
- A matrix: registry→dispatcher **0**, definitions→dispatcher **0**;
  runtime policy/exposure/execution/outcome and Dream/owner back edges remain
  scheduled for B/C/D. The facade retains same-object public aliases.
- Final A run: **124 passed / 0 failed / 0 skipped**. The new synthetic MCP
  test explicitly supplies real registration metadata (`mcp_server/mcp_tool`);
  missing metadata was correctly denied during test development.

### B — runtime direction and responsibility

- Runtime→dispatcher **0** and definitions→dispatcher **0** (imports, local
  imports and dynamic lookups). The single dictionary is owned by `state.py`;
  registry alone composes it. This separates policy reads from composition and
  avoids a definitions→policy→composer initialization cycle.
- `InvocationScope` carries trusted identity only. Policy owns ordered admission
  and shares principal/grant checks with schema exposure. Validation recurses
  locally. Invoker uses the registered adapter directly, with no domain scan.
  Explicit builtin override inheritance is resolved before calls.
- Outcome owns validity/status/observer classification and privacy. Execution
  retains one deliberate per-name redirect: phone video invitations re-enter
  the complete desktop admission path. This must remain orchestration because
  invoking a domain adapter directly would bypass the destination gates.
- Signature/permission helpers belong to the definitions; mutable config/name
  integration boundaries are read from their actual module. Tests now patch
  those owners. Capability registry/policy were migrated too, removing their
  indirect facade cycle.
- Minimal security fix: failure diagnostics no longer log raw arguments or
  exception bodies, which could expose private memory, mail or MCP secrets.
  Error type/origin/tool/count remain. Safe outward business-error handling is
  unchanged. A short mutation restoring raw exception logging failed the
  private-text absence assertion; restored implementation passes.
- Main tools command (A group plus `test_tool_loop`, `test_pretool_router`,
  `test_tool_read_log_bypass`, `-n auto`): **220 passed / 0 failed / 0 skipped**.
  First B run caught an incomplete removed-loop fragment (28 failures); fixed
  the SyntaxError and reran the identical group successfully.
- Domain command: `python -m pytest -n auto -q
  tests/test_device_file_agent.py tests/test_computer_use.py
  tests/test_browser_workbench.py tests/test_gmail_messages.py
  tests/test_gmail_pending.py tests/test_qzone.py tests/test_qzone_events.py
  tests/test_memory_event_read_tools.py tests/test_memory_dossier_tools.py
  tests/test_tool_permission_defaults.py tests/test_tool_result.py
  tests/test_tool_result_pins.py tests/test_action_routing.py
  tests/test_phone_control_tool.py tests/test_diary_backfill.py
  tests/test_document_notes.py tests/test_fs_browse.py tests/test_chat_artifacts.py
  --tb=short`: **253 passed / 0 failed / 0 skipped**.
- Registry/reload/scope/privacy group: **3 passed**. Snapshot is unchanged
  (all registered metadata/order, schema, probe, OpenAPI, mounted route order).
- B matrix: runtime→facade **0**, domain definitions→facade **0**;
  Dream and owner reverse calls still await C/D. No client/config/UI change.

### C — Dream layering

- All Dream children→dream facade edges: **0**. `dream_common` owns HTTP
  owner/character validation and write-source diagnostics; domain children
  import their actual peers. Core owns the Dream ID grammar and wake/resume
  state transitions in `session_control`, returning typed domain errors that
  routers translate to the identical HTTP status/detail.
- `scenario_authoring` now owns YAML/document validation and canonical writes;
  `world_authoring` owns copy/materialize/rename/delete/preset writes. HTTP
  authorization/validation and canonical-vs-legacy checks remain in adapters.
  Existing state storage, layered path providers and hard-exit chokepoint are
  reused; there is no second state machine or root path.
- Facade includes and old callable exports remain outward-only. Tests patch
  `dream_common` / domain owners. Endpoint descriptions were restored after
  an initial OpenAPI comparison caught two lost docstrings.
- Command: `python -m pytest -n auto -q tests/test_dream_invariants.py
  tests/test_dream_scenario_crud.py tests/test_dream_world_management.py
  tests/test_dream_wake_confirmation.py tests/test_dream_isolation.py
  tests/test_dream_guard_fail_closed.py tests/test_dream_archive_operations.py
  tests/test_dream_flow_entries.py tests/test_dream_ui_endpoints.py
  tests/test_dream_state_projection.py tests/test_dream_session_char_scope.py
  tests/test_dream_rpg_api.py tests/test_dream_settings_ownership.py
  tests/test_activity_pseudo_stream.py tests/test_dream_isolation_guard.py
  --tb=short`: **150 passed / 0 failed / 0 skipped**.
  Initial 149 passed / 1 failed caught an aliased path import; fixed and reran
  the complete same group after all authoring changes.
- Final C snapshot matches all opening values, including exact OpenAPI and
  route registration order/defaults. Core modules have no Admin imports.
- Matrix: runtime→dispatcher **0**, definitions→dispatcher **0**,
  Dream children→dream **0**; owner service still awaits D.

### D — owner chat direction and per-turn contracts

- Owner core→chat router **0**. Service directly calls `owner_chat.prepare`;
  prepare owns the sole pretool adapter and accepts an explicit request-local
  probe override. Private test patches moved from Router to prepare.
- `OwnerChatTurn` / `PreparedTurn` / `GeneratedTurn` have concrete types for
  frozen scope, event identity, SessionState, booleans, timing, tool result and
  stream identity. The public `run_owner_chat_turn` signature is unchanged.
  One frozen turn object now crosses the locked service phases, eliminating a
  redundant 27-field unpack/repack. No new shared state or message writer.
- Removed only the body after `/chat`'s unconditional 410 and its two unused
  constants. Repository callers were checked first; mounted route, response,
  dependency, summary and description are retained exactly.
- Regression command: `python -m pytest -n auto -q
  tests/test_mobile_chat_channel.py tests/test_owner_turn_api_contract.py
  tests/test_desktop_chat_receipts.py tests/test_llm_force_stream.py
  tests/test_tool_grounding.py tests/test_reality_output_guard.py
  tests/test_short_term_history_scope.py tests/test_session_scope.py
  tests/test_output_segment_enforcer.py tests/test_chat_media.py
  tests/test_external_tool_contract_p0.py tests/test_scheduler_active_window.py
  tests/test_perceive_event.py --tb=short` (result recorded after completion).
- Final D run: **308 passed / 0 failed / 0 skipped** (193.61 seconds).
- These actual ingress tests exercise owner/desktop/mobile, stream protocol
  rejection/upstream errors/cancellation, gather sibling cleanup, attachments,
  frozen roles, receipts and canonical writes. QQ/autonomy keep their existing
  Pipeline/turn_sink chain. No desktop/mobile repo or protocol changes.
- D matrix: all three forbidden directions **0**; all six snapshots unchanged.

### E — direction guard, deleted glue and final contracts

- CI guard: `tests/test_ar02_dependency_directions.py`, included in Smoke's
  tools inventory and ordinary full collection. It AST-walks all nested runtime,
  owner, Dream core modules, definitions and Dream children, including local and
  TYPE_CHECKING imports. It rejects reverse imports, aliased/dynamic loaders,
  module/namespace service locators and reflective module lookup; legitimate
  domain-object reflection and registry reload existence checks remain legal.
  Original domain `__import__` registrations now use explicit domain imports.
- Fault injection: 27 source variants across three forbidden edges (direct,
  local, TYPE_CHECKING, aliased importlib, computed __import__, sys.modules,
  getattr and globals). A real source mutation appended a reverse import to
  execution.py: the actual repository guard failed, then passed after restore.
- Extension proof: a new synthetic domain tool plus fragmented SDK model stream
  reaches the real protocol collector, schema, dispatcher and trusted adapter;
  a new mounted Dream child uses only common validation/auth contracts. Neither
  requires a central private branch. These and lifecycle/privacy/direction tests:
  **34 passed / 0 failed / 0 skipped**.
- Removed old test-only private exports from tool and Dream facades; tests import
  their actual owners. Removed chat's private probe/locked-service exports.
  Removed per-adapter unused argument unpacking and redundant imports. Existing
  outward endpoint/function exports and `run_owner_chat_turn` remain stable.
- `prepare_overrides` is the sole explicit builtin adapter inheritance helper;
  test patches and temporary overrides share it. There is no invocation-time
  scan, copied registry authority, universal dependency bag or new DI framework.
- Final opening→current JSON comparison is exact for every registry metadata
  field/order, default schema, Path A probe, OpenAPI, routes and static script
  list. All five domain definition modules retain identical function signatures
  and INVOCATION_ADAPTERS maps (AST compared against opening Git source).
  Ignored snapshots are `.tmp/ar01-ar02-{before,a,b,c,d,e}.json`; logs and
  callable/consumer evidence are `.tmp/ar02-*`.

| Forbidden import sites | Opening | Final |
|---|---:|---:|
| tool_runtime → tool_dispatcher | 31 | 0 |
| domain definitions → tool_dispatcher | 105 | 0 |
| Dream children → dream facade | 67 | 0 |
| owner_chat → admin.routers.chat | 1 | 0 |

#### Retained compatibility and consumers

| Stable alias/API | Unique owner | Current consumers / removal condition |
|---|---|---|
| dispatcher `_TOOL_REGISTRY` | state; registry composes | settings_mcp/tools/misc, autonomy, character_permissions, action_trace, scheduler, pins, continuity, self-management/settings and recipes; same-object compatibility, no planned removal while externally used |
| dispatcher public schema/probe/effect/loop/result/execute APIs, parse_tail_brace, resolve_action_target | runtime/domain/control_markers | Pipeline, pretool, settings, main, autonomy and extensions; public APIs remain |
| T8 retired callback registration and class forwarder | dispatcher | main registration wrote unused state; registration, state and unused class retired together on 2026-12-02 |
| dream `_valid_world_layer_values` | core.dream.world_loader.valid_world_layer_values (T1) | Private exports/wrappers retired in T1; solo/group consumers use domain owner |
| dream endpoints and router | domain routers | admin_server and Python API callers; outward same-object exports remain |
| chat run_owner_chat_turn | owner_chat.service | Router export retired in T1; chat/mobile/owner_turn/companion call domain service directly |

The former `_is_tool_enabled`, `_INTIFACE_TOOL_NAMES`, `_phone_control_start_wrapper`
and `_push_desktop_action` aliases were removed after migrating **all** repository
consumers to policy/devices. This includes small import-only changes to autonomy,
continuity, pins, Pipeline, embodiment/heart and phone_control/settings_tools.
They are private symbols; public callable signatures remain unchanged. The
diary adapter's callable-identity signature fallback was also removed: scoped
reads always bind the frozen character. Its old test double now accepts the
real trusted argument contract.

#### Full-run findings and repairs

- First full run: **8595 passed / 7 failed / 12 errors / 0 skipped**, plus
  13 passing subtests. Twelve fixture errors came from a loop still patching
  removed dispatcher.get_config. Five failures exposed remaining production
  private-alias consumers after test seams moved. These consumers now import
  the actual domain/policy owner; no magic forwarding was reintroduced.
- Hardware success test used two inconsistent owner configs before migration;
  its setup now uses the shared owner config and explicitly disables result
  candidate tracing for that fixture tool. The exact original completion-text
  assertion remains, with pin behavior covered by its dedicated real-entry tests.
- One backup test hit a transient Windows rename PermissionError. The unchanged
  test passed in the repair group; backup production code was not modified.
- Cold capability lookup was audited separately: direct state import could
  observe an uninitialized builtin registry. A fresh-process, synthetic-config
  test first failed its capability assertion, then passed after capability
  lookup imported the registry composer. All reads still use the same state
  identity; no lazy facade callback or second registry was added.
- The initial repair run caught one remaining direct test attribute access
  (94 passed / 1 failed); after completing its migration, expanded repair group
  **228 passed / 0 failed / 0 skipped**. Lifecycle/Computer Use/diary rerun:
  **74 passed / 0 failed / 0 skipped**. Computer Use enablement stays in the
  original config gate, preserving denial ordering/text; principal policy only
  checks the shared owner/character grant.

#### Validation scope and deferred deletion candidates

Internal ownership changed; no settings fields, defaults, effective states,
permissions, Admin assets or client protocol changed, so no control-surface or
client audit update is needed. No static assets changed; browser UI/cache
acceptance is inapplicable. Real model/device/production acceptance and remote
Python 3.10/3.12 CI for this new head are **not_verified** (no push/deploy was
requested). Local supported Python 3.12 evidence follows below.
This records only this refactor's unperformed production regression; prior
production acceptance was not reopened or made a prerequisite.

Safe private compatibility glue and unreachable /chat code were removed here.
Legacy Admin UI and its adapters remain deletion-brief candidates, requiring
separate product scope; they were not cleaned as part of backend decoupling.

### Final validation and commits

Python **3.12.13**, Windows; `TEMP/TMP` point to ignored `.tmp/ar02-temp`,
`PYTEST_XDIST_AUTO_NUM_WORKERS=8`. Final source is covered by:

```text
python -m pytest -n auto -q --tb=short --durations=12 -o faulthandler_timeout=90
  8615 passed, 13 subtests passed, 0 failed, 0 errors, 0 skipped (275.59s)
python -m pytest -m smoke -q --tb=short
  270 passed, 8346 deselected, 0 failed, 0 errors, 0 skipped (41.66s)
python -m pytest -q tests/test_ar02_dependency_directions.py
  29 passed; included again in final full and smoke
```

The source-level reverse-import mutation and privacy mutation failed the actual
architectural/private-text assertions, then restored source passed. No xfail or
skip was added, no business assertion loosened. All stage diffs passed
`git diff --check`; normal and ignore-CR diff stats agree for staged files.
Final registry/schema/probe/OpenAPI/routes/script values equal opening values;
five domain function signatures/adapter maps also match. Full-run repair logs:
`.tmp/ar02-final-full.log`, `.tmp/ar02-e-recheck2.log`,
`.tmp/ar02-final-lifecycle.log`, `.tmp/ar02-final-full-recheck.log`,
`.tmp/ar02-final-smoke-recheck.log`.

| Stage | Independent commit | Main owners |
|---|---|---|
| A | `9341e11` | registry, context, domain definitions and test registry seam |
| B | `a7dc2a9` | state, policy/exposure/validation/invoker/execution/outcome |
| C | `ff6822e` | Dream child routers, session_control, authoring |
| D | `418aa01` | owner_chat types/service/prepare and 410 cleanup |
| E | this report's final commit | guards, remaining consumers, export cleanup and docs |

Construction stayed on the existing branch; no construction branch/worktree,
push, PR, merge, deployment or production-state/config change. Unrelated dirty
work and task files are excluded from all five commits. Remote CI for this head,
Python 3.10, real models and devices remain `not_verified`; local automated
evidence is not represented as any of those acceptances.
