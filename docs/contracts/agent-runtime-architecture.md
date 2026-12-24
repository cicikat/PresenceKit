# Agent Runtime Architecture Contract (Brief 229)

T8-G Python ownership: task types are imported from `core.agent_runtime.models`,
runner types from `core.agent_runtime.process_runner`, and capabilities from their
defining modules. The package `__init__` has no runtime imports or symbol exports.
Internal diary/scheduler callers and tests use those same definitions; this does
not change the external HTTP, task record, scope or recovery contract.

> 路径口径：文中 `self/…`、`data/…` 等为运行时角色目录/数据路径，不入仓；
> 在仓库里找不到对应文件属正常现象。

## Brief 258 memory consolidation capability

The frozen capability boundary is defined in
[character-memory-dossiers.md](character-memory-dossiers.md). The owner-chat
chain receives dedicated dossier read/write grants. A maintenance Work Session
receives only `memory.consolidation`; it never inherits workspace, process,
browser, conversation-send, or evidence-write authority. The server freezes the
Reality principal and grant revision before a model call and rechecks them at
commit. The `memory.consolidation` manifest and worker are implemented but
default-off; production execution remains gated by Brief 259 A-C and Brief 258 F.

> Status: frozen architecture contract. Briefs 230-234 and 239 are implemented
> foundations. Client protocols, visible completion notification, and EventBus remain
> unchanged. Remaining briefs (235-237) are roadmap.

## Current vs roadmap (2026-09-18)

| State | What exists |
|---|---|
| current | Brief 230 Reality Task Manager (`runtime/agent_runtime/reality`); Brief 231 registered trigger adapters; Brief 232 same-character work sessions; Brief 233 workspace capability with `causation_ref.kind=tool_request`; Brief 234 local process runner; Brief 239 browser confirmation hardening |
| current (256 B) | `fs_list`/`fs_read` backend vs external split, unified sensitive-redaction, `GET /observability/backend-read`. |
| current (256 C) | Character self space `self_list/read/create/update/move/delete/restore`, `GET /observability/character-self`. |
| current (256 D) | self-authored `AGENT.md` prompt layer, thin toy `file_key` mapping onto self notes, frozen shared-archive migration. |
| current (256 E–F) | reminder lifecycle tools and a bounded coding/inspection worker launched asynchronously from chat or an explicitly admitted autonomy tool. Contract: [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md). |
| current (258 D-E) | default-off `memory.consolidation` maintenance Work Session, durable task/session recovery, budget and backoff state, and metadata-only admin control/observability. |
| roadmap | Briefs 235-237 remaining gated capabilities, coverage proof, and old-path removal together with guards/tests/docs; Dream-side Task Runtime with its own root; `letter_writer` Task/副链 artifact migration; visible completion notification via a fresh Reality `EventContext` |
| non-goal | universal EventBus, `kind=task/tool/activity` dispatcher, or a second acting subject |

Existing code remains authoritative for anything not in the current row.

`build_agent_context` obtains bounded history from the same unified Event Store
reader as Reality. It includes admitted dossier, raw-event and episodic layers
after canonical visibility and dossier suppression, then applies export redaction
before the shared 1100-character history limit. Task instructions do not authorize
an additional embedding-provider request (`embed_if_missing=False`); local lexical
and derived selection remain available under the frozen Reality principal.

## Scope and non-goals

314 desktop browser preview is an interactive adapter on the existing device-file task transport,
Task Manager lease and same-character Work Session. It keeps one task/session across operations;
an associated file-edit task retains independent save/readback evidence and links the browser IDs.
The VPS coordinates authorized manifests and screen vision; the Windows worker renders them.
It does not enable the legacy local BrowserWorker on a remote server. Lost browser ACKs remain
unknown and are never replayed. See [device contract](device-file-agent-contract.md#isolated-desktop-browser-preview-314)
and [acceptance limits](browser-workbench-314-delivery.md).

The Path C adapter exposes `browser_session_start`, `browser_session_action`,
`browser_snapshot`, `browser_screenshot`, `browser_console`, `browser_visual_review`,
`browser_session_status` and `browser_session_cancel`. All retain the same owner,
device and workspace authorization; visual observations cannot authorize file edits.

Agent Runtime is the single architectural home for the same character's durable or
specialized 副链 work: task lifecycle, bounded work sessions, explicit capability adapters,
recovery, and optional owner notification. Later briefs still land independently:

- `EventContext` identifies one accepted Reality ingress and turn/evidence chain. It is not a task
  envelope, universal event envelope, dispatcher, or EventBus.
- `event_context_observer` remains a content-free soak observer. `enforcing` retains its existing
  readiness gate; Runtime must not treat it as globally enforcing.
- `core.autonomy` owns proactive signals, opportunities, short-lived evaluator jobs/leases and runs.
  Those records are not a general Task Store.
- `TRIGGER_MIGRATION_STATUS` is scheduler lifecycle authority: migrated sources emit signals,
  maintenance sources stay silent, and retired executors remain unavailable.
- `_TOOL_REGISTRY` plus `execute(origin=...)` remains the current tool boundary.

There is no universal event bus, `kind=task/tool/activity`, arbitrary filesystem or shell authority,
new client protocol, or Reality/Dream shared runtime in this brief.

## Product semantics: same character, different execution chains

Agent Runtime is not a second agent outside the character, and not a second subject that a
single-character chat must delegate work to. It is the same character's background execution /
durable-task runtime for specialized or long-lived work.

In PresenceKit:

- **Foreground 主链**: one character's live interaction. It uses the full Reality context, tool
  loop, turn sink, and memory chain.
- **Durable / specialized 副链**: still the same character, but a task-specific trimmed
  context / prompt / lifecycle. `inner_diary_write` is the current example.
- **Agent Runtime / Work Session**: engineering facilities (task, lease, retry, recovery,
  workspace) for those background or long-lived 副链.

"走 Agent Runtime / Work Session" only means the execution chain is different. It does not mean
the acting subject is different. Whether a capability may be used from the foreground 主链 is
decided by capability / permission / confirmation / deployment rules, not by whether the work
runs on the 主链 or a 副链.

The "Agent" plane below is a lifecycle ownership layer for durable 副链 sessions. It is not an
independent personality or a second executor.

## Implemented Task Manager foundation (Brief 230)

`core/agent_runtime/task_manager.py` now owns the Reality-only durable lifecycle. Records are scoped
by `uid + char_id + realm`, created idempotently, written atomically, and use the states `created`,
`queued`, `running`, `succeeded`, `failed`, `canceled`, `expired`, and `outcome_unknown`. Claims carry
an attempt ID and expiring lease. Retry defaults to `never`; callers must explicitly declare a safe
retry policy and bounded attempt count.

Startup recovery scans the separate `runtime/agent_runtime/reality` root before workers or scheduler
producers may claim work. Any `running` record owned by a prior process becomes `outcome_unknown` and
is never automatically replayed. Dream principals are rejected before storage access; a future Dream
runtime must add its own root, manager, worker pool, and capability allowlist.

Receipts and `GET /observability/agent-runtime-tasks` expose metadata only. Raw idempotency keys and
causation IDs are persisted only as digests; lease tokens, user IDs, content, prompts, full paths, and
raw tool output are excluded from observation. Task lifecycle code imports neither `capture_turn()`
nor Memory Event writers. A future visible completion notification must create a fresh Reality
`EventContext` through the existing ingress adapter and use only the bounded causation reference.

## Planes and ownership

```text
Clock / Trigger -> due facts, signals, task registration (never prose)
       -> Task -> durable lifecycle, lease, TTL, cancel, retry, receipt
       -> Agent -> same-character durable/specialized 副链 session and authored output
       -> Capability -> manifest, grant, policy, resource limits, adapter
       -> Interaction -> foreground 主链 Reality ingress/turn and turn_sink only for visible notification

Dream Runtime = separate realm, stores, workers, manifests, and capability set
```

| Plane | Owns | Explicitly cannot own |
|---|---|---|
| Clock/Trigger | Time and external facts; signal/task creation | LLM prose, assistant turns |
| Task | `task_id`, state, lease, TTL, cancellation, retry/recovery, metadata receipt | Prompt, memory evidence, fanout |
| Agent | `work_session_id` for the same character's durable/specialized 副链; bounded context, planning, authored artifact | A second personality, a second executor, arbitrary paths, task identity, turn/memory writers |
| Capability | Manifest, authorization, limits, adapter outcome; decides whether a capability may run on 主链 or 副链 | Scheduling, implicit cross-realm access, or "must delegate to another Agent" |
| Interaction | Foreground 主链 Reality ingress, `turn_id`, serialization, visible delivery | Background lifecycle and worker logs |
| Dream | Dream-only task/capability lifecycle if separately approved | Reality task store, capabilities, login state |

Pure helpers (locking, atomic serialization, validation, redaction, limits) may be shared; stores,
workers, runtime objects, grants, and writers are realm-owned.

## Identity and causation

`ingress_event_id`, `turn_id`, `task_id`, `work_session_id`, and `attempt_id` are disjoint namespaces.
Equal strings never make identities interchangeable.

| ID | Owner | Meaning | May appear in |
|---|---|---|---|
| `ingress_event_id` | Reality ingress | accepted external/user-visible ingress | `EventContext`, bounded causation |
| `turn_id` | Interaction / foreground 主链 | one canonical visible Reality turn | `EventContext`, bounded causation |
| `task_id` | Task Manager | one durable work unit on a 副链 | receipt, attempts, work session |
| `work_session_id` | Agent plane (same-character durable/specialized 副链) | one bounded work session for the same character | task/artifact provenance |
| `attempt_id` | worker lease | one lease-owned execution attempt | worker log, receipt |

`causation_ref` is optional, immutable, bounded lineage metadata (typed source, opaque reference,
digest). It is not evidence or authority and contains no text, prompt, tool data, secret, full path,
or `EventContext` payload. It cannot restore the source turn's scope, permissions, or lock.
`kind=reality_turn` is reserved for a canonical visible `turn_id`. Workspace mutating tools currently
receive no turn ID from `execute_structured()`, so they persist `kind=tool_request` plus the request fingerprint
digest; a content/path hash must never be labeled `reality_turn`. Historical stored kinds are left
unchanged.

```text
I1 -> EventContext(I1) -> T1 -> create K1(causation_ref=T1)
K1 -> receipt/worker log only; no EventContext, evidence, short_term, event_log
notify -> new ingress I2 -> EventContext(I2) -> new turn T2 -> turn_sink
```

Task success and notification success are separate outcomes. Notification retries never rerun the
capability task and always pass the normal Reality Dream Guard and scope checks.

### 工单 311 · 角色私有意图

私有意图索引在同一角色的 Reality self metadata 下，记录准备、推迟、阻断和已核验结果。执行阶段复用既有 Autonomy Tool Loop，或通过原 `start_agent_task` 创建已授权任务，凭 Task Manager 回执对账。意图本身不调度任务，不授予执行权限。撤销意图后停止其后续行动，关联的任务取消走 Task Manager。

## Task and receipt contract (implemented by Brief 230)

```text
created -> queued -> running -> succeeded | failed | canceled | expired | outcome_unknown
                      \-> queued (only when retry policy permits)
```

Tasks are immutable in `uid + char_id + realm`; duplicate idempotency keys resolve to one task.
Leases are owned by `attempt_id`; stale workers cannot complete or notify. Durable cancellation is
checked at bounded checkpoints. After restart, side-effecting orphan `running` becomes
`outcome_unknown` and is never auto-replayed. Read-only/idempotent retry must be declared by the
capability. Receipts and logs contain only bounded IDs, state, error code, counters, truncation and
artifact metadata: never prompts, content, raw tool output, secrets, full paths, or memory payloads.
Task observation has its own read-only store/endpoint and does not reuse EventContext, perceive-event,
Memory Event, `short_term`, `event_log`, action-trace, or autonomy counters.

## Scheduler trigger mapping

Every name in `core.scheduler.gating.TRIGGER_MIGRATION_STATUS` has one target below. Aliases emitted
inside modules resolve to the registered lifecycle name before admission.

| Current names | Status | Target owner and invariant |
|---|---|---|
| `hr_critical`, `hr_high`, `heart_rate` | migrated/active | Clock -> bounded health signal; autonomy may evaluate, never direct speech |
| `birthday_midnight`, `birthday_eve`, `birthday_afternoon`, `birthday_night` | migrated | Clock -> calendar signal with bounded urgency |
| `period_reminder` | migrated | Clock -> signal; missing owner date means no queue |
| `morning_greeting`, `night_reminder`, `good_night`, `midday`, `random_message` | migrated | Clock -> routine signal; source switches authoritative |
| `daily_journal` | migrated | Clock -> optional proactive signal; distinct from authored diary |
| `diary_reminder`, `diary_share_reminder`, `sensor_aware`, `sleep_end`, `weather_alert` | migrated | Clock -> bounded signal, no direct channel path |
| `topic_followup`, `spontaneous_recall`, `topic_reactivation`, `memory_reactivation` | migrated/active | same-character evaluator, read-only candidate; success only after delivery |
| `timenode`, `festival`, `holiday_boost` | migrated | Clock -> calendar signal |
| `garden_bloom`, `garden_harvest_expired`, `garden_handle_gift`, `garden_handle_self`, `garden_vase_wilted` | migrated | Clock -> garden signal; state is not speech |
| `reminders` | migrated | Scheduler capability -> due signal; Brief 235 owns durable schedule |
| `overflow`, `presence_nag`, `overflow_autonomy` | migrated/active | Clock -> bounded score signal; normal gates apply |
| `dream_exit` | migrated | Dream exit -> new Reality signal/turn; no shared Dream state |
| `letter_writer` | active | Bounded weekly SMTP delivery via mail subsystem; no autonomy/chat signal consumer. Task/副链 artifact migration remains roadmap until delivery is implemented. |
| `coplay_commentary` | migrated | Session fact -> optional signal, no direct executor |
| `desktop_wake`, `restart` | active | One-shot bounded signal; no direct assistant turn |
| `phone_ambient` | migrated | Consented, fresh and debounced device fact -> autonomy candidate; source authorization rechecked before speech |
| `interval`, `schedule` | active | Native clocks; produce signal/task, never prose |
| `dream_postcards` | active | Due authored postcard delivery; calls the bounded mail artifact adapter, never the assistant speech outlet |
| `coplay_watch`, `diary_inject` | maintenance-only | Silent Task worker/state maintenance |
| `gmail_poll` | maintenance-only | Bounded mailbox metadata poll; queues a Gmail autonomy fact when eligible |
| `episodic_decay`, `episodic_sweep` | maintenance-only | Existing memory maintenance writer; no speech |
| `inner_diary_write` | maintenance-only | Task -> same-character specialized 副链 work session -> authored diary; 23:00 silent |
| `dlq_monitor`, `log_maintenance` | maintenance-only | Operational cleanup only |
| `garden_water`, `garden_daily` | maintenance-only | Task -> garden capability; silent state mutation |
| `hidden_state_decay`, `hidden_state_consolidate` | maintenance-only | Hidden-state maintenance; no notification |
| `storyline_weekly` | maintenance-only | Task -> same-character specialized 副链 session -> storyline artifact |
| `event_log_salvage`, `memory_janitor` | maintenance-only | Memory maintenance; no proactive speech |
| `event_edge_proposer` | maintenance-only | Task -> bounded Memory Event candidate-edge worker; never speech/prompt/accepted evidence |
| `private_exchange` | maintenance-only | Isolated same-character specialized 副链 session; existing relationship artifact only |
| `spend_monitor` | maintenance-only | Read-only balance task/manual notice proposal; never payment |
| `scheduler_pipeline_send`, `manual_direct_trigger` | retired | No executor; adapters may only queue/test and must not restore speech |

Module/loop aliases `morning`, `night`, `weather`, `birthday`, `watch_hr_critical`, `watch_hr_high`,
`watch_sleep_end`, `weather_alert_light`, and `weather_alert_heavy`
are compatibility labels, not additional lifecycle owners. Brief 231 must either register each actual
producer name with one of the four lifecycle states or normalize it to the canonical registered name.
The implemented registry does so; an unregistered label cannot enter the compatibility speech path.

## Autonomy mapping

| Existing object | Current meaning | Target |
|---|---|---|
| `Signal` / `pending_signals` | bounded proactive candidate fact | Clock/Trigger signal, never task/evidence |
| `Opportunity` | per-tick merged evaluator input | same-character evaluator input, bounded/non-authoritative |
| `Job(source=autonomy)` | short-lived evaluator lease/TTL/retry | same-character adapter; not a general Task alias or a second agent |
| `Run` | evaluation/tool/talk audit | same-character run audit linked to future task, prompt still admin-protected |
| `interval`, `schedule`, `overflow` | native evaluation sources | Clock due facts |
| `desktop_wake`, `restart`, `heart_rate` | runtime/external facts | bounded/one-shot signals |
| `spontaneous_recall`, `topic_followup` | memory candidate evaluation | same-character read-only evaluator |
| `talk_owner` | sole proactive delivery outlet | Interaction adapter; creates new ingress/turn |
| `manage_self_capability` | autonomy-only management gateway | Capability policy adapter, separate origin |
| `agent_session_start`, `agent_session_status`, `agent_session_control` | Owner live turn only | Task Manager parent session and owner control |
| `computer_use_start`, `computer_use_status`, `computer_use_cancel` | Owner live turn only | Scoped Windows device lease and execution receipt |
| `pin_character_image_reference`, `generate_image` | Character image reference and generation | Reference pinning in the live owner turn; image preset for generation |
| `gmail_list_messages`, `gmail_search_messages`, `gmail_read_message`, `gmail_list_labels` | Authorized Gmail reads | Private owner Tool Loop or autonomy, with external data framing |
| `gmail_send_message`, `gmail_reply_message` | Authorized Gmail writes | Durable delivery reservation and OAuth send scope |
| `gmail_list_pending`, `gmail_mark_handled`, `gmail_reopen_pending` | Local Gmail handling ledger | Current owner/character mailbox authorization; revision checked writes, no Gmail label changes |
| `list_character_intents`, `propose_character_intent`, `revise_character_intent` | Private character intentions | Reality Autonomy only; verified anchors and execution receipts, never user memory |

## Tool to capability mapping

`get_ambient_state` reads recent authorized desktop and mobile ambient observations as a same-character read capability.

`read_phone_usage` is a separate life-category read for authorized private owner turns only. The
[phone usage v1 contract](phone-usage-v1.md) keeps history, alias and anonymous candidate permissions
independent; pausing or revoking access invalidates the short lease. It does not grant phone control.

Current tools remain in `_TOOL_REGISTRY` and use `execute(origin=...)`; future adapters intersect all
existing origin, role, danger, confirmation, deployment, MCP, and enablement gates. A tool living on
a durable 副链 does not by itself mean the foreground 主链 cannot use that capability.

| Tools | Target capability | Constraint |
|---|---|---|
| `manage_goal` | existing Goal/SelfWake lifecycle | Invocation-bound owner, character, space and thread; saved plans are not execution receipts; scheduler and tool permission gates remain authoritative |
| `pin_self_wakeup`, `list_self_wakeups`, `update_self_wakeup`, `cancel_self_wakeup` | private self-wake | scoped pins with revision, expiry and bounded execution; goal-linked pins recheck current goal state and configuration |
| `list_sandbox_tasks`, `reply_sandbox_task`, `list_vault_credentials`, `request_credential_input`, `inspect_image` | existing task/credential/vision adapters | current principal only; metadata handles never confer new permissions; unavailable sessions fail explicitly; vision output is untrusted |
| `space_list`, `space_create`, `space_get`, `space_add_item` | character-owned Studio Space | current owner/character grants; records remain attributed task data rather than user facts |
| `get_time`, `weather`, `web_search` | clock/network information | foreground bounded read/untrusted output |
| `list_reminders`, `get_reminder`, `add_reminder`, `update_reminder`, `cancel_reminder`, `restore_reminder` | scheduler | current (256 E): Reality owner+char schedules; CAS update; cancel recoverable; completed lease not revived; delivery rechecks revision |
| `fs_list`, `fs_read` | backend/external read | current (256 B): backend default-read, allow_roots as discovery hints, unified redaction before truncate; owner/char/realm isolation remains |
| `read_toy_file`, `write_toy_file` | character self document | current (256 H): self-relative path under frozen owner+char; three historical keys remain aliases; unified self quota/revision/security |
| `self_list`, `self_read`, `self_create`, `self_update`, `self_move`, `self_delete`, `self_restore` | character self space | current (256 C): Reality owner+char bucket, default grant, admin may revoke; not danger-gated; writes use lock+CAS+trash |
| `space_list`, `space_create`, `space_get`, `space_add_item`, `space_update`, `space_delete`, `space_update_item`, `space_edit_item`, `space_append_item`, `space_delete_item`, `space_move_item`, `space_write_file`, `space_read_file` | studio creation space | current: Reality owner+char bucket via `core.studio_spaces` (same service layer as the desktop `/spaces` routes); items are reference-only (self/artifact/diary refs), small structured payloads (note/widget), or space-owned text files (`file`: content on disk under the scope's studio dir, metadata only in spaces.json); full item CRUD with file-style text ops (whole replace via `space_update_item`, unique-passage replace via `space_edit_item`, append via `space_append_item`), structured payloads guarded by expected_revision CAS; deleting a reference item never deletes its target, deleting a file item deletes its content; not the self file space, not workspace |
| `start_agent_task`, `get_agent_task`, `cancel_agent_task` | same-character bounded coding worker | **current (256 F)**; starts asynchronously, rechecks manifest revision and budgets per step, and exposes only bounded result projection. Receipt creation ≠ coding complete |
| `list_dreams`, `search_dreams`, `recall_dream` | dream archive | scoped read, private owner loops and explicitly permitted autonomous runs, no Reality consolidation |
| `attach_web_image` | web media | owner request scoped to the current private session |
| `read_diary`, `search_diary`, `read_watch`, `get_profile`, `get_episodic`, `read_life_records` | memory/document | Reality-scoped read |
| `read_finance_records` | finance | （2026-12-10 工单 D 已删除） |
| `backfill_diary` | authored diary write | owner-private missing-only backfill of today after 23:00 or yesterday; never overwrites; no records → no file |
| `search_events`, `expand_event_window`, `get_related_events` | memory evidence | explicit Reality read; receipts never indexed |
| `reread_image` | media recall | owner-scoped image reread; cached/vision/ocr, never a write |
| `read_xiaohongshu` | network information | untrusted public post fetch from an owner-supplied share URL |
| `observe_user_screen` | device observation | explicit grant; privacy-filtered snapshot, not an instruction |
| `write_artifact`, `read_artifact`, `list_artifacts` | chat artifact | bounded downloadable files; not workspace, not memory evidence |
| `drink_with_user` | companion body cue | user-invited fictional drinking state only; never real-world control |
| `revise_memory`, `forget_episodic`, `clear_midterm`, `revise_user_profile` | memory mutation | explicit owner/provenance policy |
| `search_documents`, `read_document`, `search_character_notes` | memory/document | scoped character library (Brief 228) |
| `desktop_minimize`, `desktop_open_url`, `desktop_play_pause`, `desktop_notify`, `play_song` | desktop actuator | Reality/local; remote requires client ack |
| `toy_invite`, `dream_invite` | UI invitation | invitation does not grant cross-realm access |
| `peek_screen_content` | desktop observation | explicit grant/cooldown, bounded |
| `device_shutdown`, `device_sleep`, `exit_yandere` | local system actuator | dangerous/confirmation; remote unavailable |
| `phone_control_start` | mobile delegated task | separate mobile adapter until migration |
| `water_garden` | garden mutation | sandboxed allowlist and policy |
| `toy_vibrate`, `toy_stop`, `toy_pattern`, `toy_job_status` | hardware job | existing hardware manager remains owner |
| `workspace_list`, `workspace_read`, `workspace_create`, `workspace_update`, `workspace_delete`, `workspace_undo` | workspace capability | Brief 233; explicit roots/operation grants, Reality-only, bounded receipts |
| `process_run` | bounded process capability | Brief 234; local-only, workspace program, structured args, allowlisted interpreter, no shell/network, bounded resources |
| `browser_automation` | isolated browser capability | Brief 239 hardening; Reality-only, explicit domain allowlist, immutable `browser-request.v1` fingerprint, one-shot owner confirmation, bounded redacted result, Workspace-only file transfer |
| `manage_self_capability` | capability policy mutation | grant/revision/idempotency and dedicated origin |
| dynamic `mcp__*` | MCP transport adapter | transport is not permission; intersect local policy |

The workspace capability is implemented by Brief 233. Brief 234 process runner and
Brief 239 browser hardening are implemented; remaining network/capability briefs
must still independently satisfy their contracts.

## Store mapping

| Existing store | Owner | Target classification | Never reuse as |
|---|---|---|---|
| `autonomy_state(uid,char)` | autonomy | evaluator compatibility state | general Reality/Dream Task Store |
| `scheduler_cooldowns.json`, `scheduler_user_state.json`, `trigger_state.jsonl` | scheduler | clock/interaction state and audit | task/receipt/evidence |
| `gating_shadow.jsonl`, `execute_dryrun.jsonl` | scheduler | forensic decision logs | task completion proof |
| in-memory `defer_queue` | gating | short-lived signal deferral | durable queue |
| `proactive_ledger.json` | delivery policy | cooldown/budget history | task ledger |
| reminder file | reminder tool | scheduler compatibility state | general task queue |
| `hardware_jobs.json` | hardware manager | hardware capability state | Task Plane authority |
| `phone_control_tasks.json` | mobile runtime | mobile capability state | general Reality task state |
| `agent_actions.json` | desktop channel | transport fallback queue | receipt/audit |
| `core.message_queue` | QQ ingress | process-local Interaction input queue | durable task queue |
| `core.post_process.slow_queue` and DLQ | memory post-process | memory-owned deferred work/recovery | general task or capability receipt |
| owner-turn/companion receipts | Interaction ingress services | request idempotency and bounded response metadata | Task Manager receipt |
| wake delivery ledger / Wake Bridge state | Interaction/wake bridge | delivery/recovery state | Task Store or memory |
| Self Capability state/audit | self-management | capability grants, revisions, and policy audit | task lifecycle or business output |
| spend/mail execution ledgers | spend/mail subsystem | domain action audit | general task or memory evidence |
| character document index/stats/blobs | document library | memory/document store | task lifecycle |
| Memory Event, `short_term`, `event_log`, episodic, identity | memory | Reality evidence/memory | receipt/worker log |
| activity/reading/coplay/Stage stores | their session runtimes | domain session and transcript state | general Task Store |
| Dream state/archive/impression/RPG/Dream Stage stores | Dream | Dream-only state | Reality state |
| runtime service state and channel/mobile queues | process/channel owners | health/transport state | task completion or evidence |
| future Reality Task Store | Brief 230 | task/receipt authority | memory or Dream state |
| future Dream Task Store | separately approved | Dream-only authority | Reality store alias |

## Realm and deployment denial

Capability admission checks realm, deployment mode, authenticated scope, availability, grant,
character policy, task manifest, operation policy, and resources. Denials are stable and fail closed.
Dream cannot create/read/cancel Reality tasks, invoke Reality capabilities, or access Reality browser
login state. A shared UID/character does not weaken this rule. `remote_server` disables server-local
workspace, process, browser, desktop, shutdown/sleep and file fallback as a class; the server is never
treated as the owner's desktop. Mobile may consume only a future bounded user-visible result and does
not inherit desktop OS capabilities.

## Required negative-test design

Briefs 230-237 must provide evidence for each case:

| Case | Required assertion |
|---|---|
| silent task lifecycle | create/run/retry/cancel/expire leaves EventContext ingress/turn/evidence counters unchanged |
| receipt/memory separation | no Memory Event, `short_term`, `event_log`, episodic, identity, or fixation row |
| notification identity | task from `I1/T1` notifies through new `I2/T2`; only bounded causation links them |
| delivery failure isolation | successful task remains succeeded; Dream/offline delivery is separate; no task replay |
| namespace confusion | copied/equal ingress/turn/task IDs are rejected by schema boundary |
| Dream create/read/cancel/capability denial | no Reality store mutation, metadata leak, adapter call, prompt, or receipt |
| realm store alias denial | same UID/character resolves to distinct realm roots and workers |
| remote local capability | rejected before filesystem/process/browser adapter execution |
| restart side effect | orphan running becomes `outcome_unknown`, never automatic replay |
| stale lease and duplicate request | stale worker cannot mutate; concurrent idempotency creates one task/attempt |
| `217 soak invariance` | observer disabled/observe/not-ready enforcing preserves thresholds, metrics, and fallback |

## Migration and control-surface rules

Brief 230 adds Task Manager/observability first; 231 keeps trigger adapters and closes currently
unregistered producer labels such as `event_edge_proposer`; 232 adds same-character durable/specialized
副链 work sessions; 233-236 add independently gated capabilities; 237 connects tools/autonomy/scheduler,
proves coverage, then removes old paths together with guards, tests, settings, and docs. No brief may
rewrite scheduler in one shot or restore `_pipeline_send` as a second speech path. `inner_diary_write`
and `daily_journal` retain separate names, counters, and lifecycles.

Future durable state requires a same-change read-only backend observation endpoint and, where consumed,
admin/desktop/mobile catalog updates. Brief 229 itself adds no endpoint, setting, or client field.
Work order 256 may add read-only observability for backend-read, self, and Agent-task effective
state when those capabilities land; that does not rewrite the historical 229 sentence.
`GET /observability/backend-read` is current with ticket B.
`GET /observability/character-self` is current with ticket C. Ticket F made the
bounded Agent-task tools current; ticket G added the `state.read` protected
`GET /observability/character-file-autonomy` metadata projection. It exposes
effective grants and limits without task goals, file bodies, credentials, or paths. See
[character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md).

## Brief 232 Agent Work Sessions

`core/agent_runtime/work_sessions.py` provides the Reality-only durable/specialized 副链 work
boundary for the same character. A session has its own `work_session_id`, references exactly one
Task Manager `task_id`, accepts bounded context, and permits only manifest artifact kinds
(`authored_diary`, `document_summary`, or `workspace_artifact`). Its lifecycle and metadata-only
observation are independent from EventContext, `turn_sink`, short-term history, `event_log`,
episodic memory, and identity. Independence here is an execution-chain and writer boundary, not a
second acting subject. The migrated `inner_diary_write` scheduler task creates and claims both
records, invokes the existing fact/feeling generator, and completes the authored artifact without
creating an assistant turn. Owner-private `backfill_diary` reuses the same Work Session, generator,
and exclusive missing-only writer for today after 23:00 or yesterday. `daily_journal` remains a proactive signal. Work-session failures and
unknown outcomes never become user facts; only an explicit later fixation flow may promote an
artifact. A failed session may be explicitly retried while its task is queued, or while a
claimed worker already holds a valid lease for that same task; unknown and canceled sessions
never replay. If that day's diary file is still missing after the Reality task
is terminal, the next `inner_diary_write` tick mints a fresh task instead of
reusing the exhausted key.

## 318 device file capability

`device_workspace_list`, `device_file_task_start`, `device_file_task_status`,
`device_file_task_control` and `device_file_task_cancel` coordinate owner-bound desktop file work. The same Reality
principal and Work Session manage the task budget and receipt. See [device file protocol](device-file-agent-contract.md).
`device_file_list_dir`, `device_file_stat`, `device_file_find_name`,
`device_file_search_text` and `device_file_read` independently dispatch bounded read operations
through that same grant, lease, ACK and Work Session boundary, without a model planner.

## Brief 233 workspace capability

The workspace adapter is separate from the legacy read-only `fs_access` tools and from the proposed
per-character self space (256). It accepts only explicit
configured roots, rejects project `data/`, sensitive names, symlinks, unsupported text types, and
`remote_server` mode. Self grants never propagate into workspace roots. `read`, `list`, `create`, `update`, and `delete` are independent permissions;
writes use atomic replacement and bounded file/total/concurrency limits. Mutating tool calls create a
Reality Task Manager receipt and expose only metadata (`task_id`, operation, size, digest, version),
never content or absolute paths. The receipt's `causation_ref.kind` is `tool_request` with the request
fingerprint; it is not a `reality_turn`. Delete requires an explicit confirmation flag. Dream has no
adapter or access to the Reality workspace.

## 工单289：新增工具执行链归属

这些工具复用当前角色的前台 dispatcher；只有明确启动的任务走 durable Work Session，均不产生第二个角色。

- info：`continue_xiaohongshu_comments`, `read_xiaohongshu_images`, `read_xiaohongshu_author_posts`, `read_document_notes`, `write_document_note`, `observe_video_call_camera`, `invite_video_call`。
- memory：`read_food_preferences`, `query_activity_records`, `read_message_context`, `pin_tool_result`, `unpin_tool_result`, `list_tool_result_pins`, `save_quote`, `search_quotes`, `read_quote`, `write_quote_note`, `read_hds_heart_rate`, `read_long_user_message`, `search_memory_dossiers`, `read_memory_dossier`, `search_dossier_events`, `update_memory_dossier`, `get_memory_consolidation_status`, `request_memory_consolidation`。
- self_management：`list_self_capabilities`, `read_self_action_history`。
- artifacts：`update_artifact`。
- self：`self_db_tables`, `self_db_create_table`, `self_db_insert`, `self_db_query`, `self_db_update`, `self_db_delete`, `self_db_drop_table`, `self_tool_define`, `self_tool_list`, `self_tool_run`。
- qzone：`qzone_get_feeds`, `qzone_get_posts`, `qzone_get_comments`, `qzone_publish`, `qzone_comment`, `qzone_set_like`, `qzone_delete_post`。
- life：`get_listening_state`, `get_listening_queue`, `get_listening_history`, `get_track_note`, `write_track_note`, `choose_next_track`。

`memory_consolidation` 是同角色的静默维护 Work Session，受独立配置、预算及前台让路约束，不直接发言。

## 301 CU-03 Windows Computer Use

Computer Use 由主人现实私聊发起，采用同一角色的文本模型及 Task Manager 元数据回执。任务保留设备授权会话和可追踪的任务 ID，意图、动作、观察文本和原始图片不进入任务存储。任务使用 `RetryPolicy.NEVER`；后端重启、设备离线或回执迟到时，可能已执行的输入进入 `outcome_unknown`。WebSocket 原有动作不承载 Computer Use。后端部署在远程时，由用户 Windows 客户端执行全部 OS 操作。

CU-05 云端定位复用同一 `Run → Delivery → Result`。授权在首个设备轮询冻结并绑定已选连接，连接改变或总闸关闭会结束授权。只有当前已下发、未过期且在前台的视觉步骤可以提交一张与原观察版本、尺寸匹配的 JPEG。每个目标槽最多接受一次上传，拖拽最多两个槽。代理从冻结步骤取描述，对在途请求检查会话、角色、前台、暂停、到期和任务状态。返回值只有归一化坐标或不确定。截图、描述和供应商原文只在内存中消费，最近定位状态只暴露分类、耗时和尺寸。文本规划仍使用 `call_category="computer_use"`。

## 303 AGENT-01 持续桌面工作会话

主人现实私聊可明确委托一个持续桌面目标。会话用 `agent_session` Reality Task Manager 任务持有租约并记录进度，另有独立的 `session_id`。每个桌面子任务使用新的 Computer Use 任务 ID，并以父任务标记因果关系。子任务维持原有设备会话、单次回执、32 步及 180 秒上限；每次从观察开始。上层模型由提交、子任务回执和明确的会话控制驱动，使用结构化动作等待输入或明确结束。进度读取不会调用模型，也不会写普通聊天历史。

改令在子任务的安全检查点接管。未发出的旧动作被撤销，已经发出的动作等待回执。旧计划的结果可作为历史事实，仅当前修订的已验证证据能支持结束。等待输入、主人暂停、预算耗尽和桌面暂停可释放租约并保存 24 小时检查点。相同主人与角色可在原桌面凭据、授权范围和截图许可下显式重新认领同一父任务。用户回答通过 `steer` 接回会话，预算暂停通过 `resume` 续授一段预算。已完成目标恢复时只允许重新观察核实。角色切换、Dream 隔离、设备停机与授权撤销禁止继续派发。重启后的运行中会话由既有租约恢复机制标记为 `outcome_unknown`。用户先核实现场再重新明确委托，旧键鼠输入无自动重放。

协调器默认预算为 48 次规划调用、24,576 个预留输出 Token、72 个设备步骤、420 秒和 2 次连续子任务失败。持续会话按每次规划预留 768 个输出 Token，避免真实文本模型把原先的 320 Token 全部花在推理上。可通过 `computer_use.agent_budget` 的 `calls`、`output_tokens`、`steps`、`seconds`、`failures` 降低这些内部上限。运行 TTL 与租约跟随执行时限，并留出短暂的落盘余量。Task Manager 的暂停检查点保存用户委托、改令、回执引用及去重所需的动作元数据。状态接口暴露阶段、问题、计数及可恢复性。观察文本、图像与模型原文留在执行进程内。

### AGENT-02 同角色意图与桌面执行

上层规划在会话启动或改令后读取同一 Reality 角色卡、用户称呼、画像、相关往事和 `self/AGENT.md` 的有界投影。角色据此选择任务做法，现行委托和设备授权决定范围。桌面 Worker 每次只收到当前子目标、设备范围、简化 UIA 节点、上一步已回执的动作和少量工作习惯。UIA 文字及回执作为不可信证据使用。

Worker 通过 `next_action`、`observation_needed`、`need_user_input`、`finish_candidate` 和 `unable` 回传。完成候选须准确引用当前节点名或值。最近四个已确认动作只保留类型、键码、输入字节数和回执状态，帮助区分没有画面变化的成功快捷键。协调器根据当前修订下的证据判断整个目标是否完成；对话只在正常主人聊天中使用同一角色的口吻。两层的模型调试请求和原始推理不归档。

AGENT-06A 在当前修订中登记最多八个必需子目标，由协调器分配 ID。`agent_finish` 必须声明全部 ID，且每项都有 Worker 已核验的成功回执。另一次有预算限制的覆盖核验将证据对照主人原请求及改令，检查漏项和无关证据。改令后重建账本，旧证据只作为历史参考。同一要求重新执行时从新观察开始，并拦截已回执的相同键操作或同字节长度的输入，防止盲目重复。未收到已下发动作回执的会话进入 `outcome_unknown`。

## 第三层云沙盒子代理（工单 2026-12-04，Phase 0–3 已落地）

主脑（Reality 主进程）之下新增一条远程执行副链：主脑经 `start_sandbox_task` / `get_sandbox_task` / `cancel_sandbox_task` 只下达高层意图与约束，独立 Sandbox Subagent Runner（`core/agent_runtime/sandbox_worker.py`）在远端云沙盒容器内多步执行，终态经 autonomy `enqueue_signal`（`sandbox_task_completed`）+ conversation_gate + Dream 隔离唤醒主脑统合汇报，产物经 `chat_artifacts` 与统一 turn sink 下发。

冻结契约（`core/agent_runtime/sandbox_contracts.py`）：

- 身份与生命周期与 F1 底座同构：`TaskPrincipal.reality(uid, char_id)` + Task Manager 任务（capability `sandbox_exec`）+ WorkSession（artifact_kind `sandbox_artifact`）；状态集含 `pending / running / waiting_user_confirm / completed / failed / cancelled / timeout / outcome_unknown`，其中 `waiting_user_confirm` 为 F2 高风险确认预留位。
- 子代理独立模型路由 `call_category="sandbox_worker"`，不吃角色卡 `model_routing` 覆盖，未配置回退 `default_preset` → `chat`；系统提示词纯技术向，物理隔离 persona / memory layers / episodic / mood / short_term，零直写主端记忆与用户通道。
- Provider 协议（`core/agent_runtime/sandbox_provider.py`）只依赖 HTTP(S)：会话创建/执行/文件/产物/销毁/健康检查。Worker 部署形态为任意普通 Linux VPS + 本机 Docker 落地配额与销毁（参考实现 `tools/sandbox_worker_node.py`），不依赖任何云厂商专有 API 或元数据服务；临时节点（如云厂商免费试用机）可直接充当首个真实 Worker。
- 首期只锁资源配额（CPU/内存/PID/磁盘/单命令超时/任务 TTL/步数/闲置销毁，均在 Worker 容器侧强制），不出网白名单与禁装包约束；主端凭据、env、`data/` 绝不注入沙盒。主端 `REMOTE_BLOCKED_TOOLS` 对 `process_run` / `workspace_*` 的宿主机封锁不变。
- 总开关 `sandbox.enabled` 默认 `false`：关闭即工具隐藏、回到纯伴侣态；未配置或 Worker 离线时 fail-closed。只读观测：`GET /observability/sandbox-tasks`（`state.read`，脱敏）。

## F2 手机控制路线位（仅预留，未开发 Android 执行器）

F2 与云沙盒共用同一底座：`TaskPrincipal` / WorkSession 租约与状态机、主脑下达高层目标 → 独立规划子代理步进 → 紧凑结果 + `enqueue_signal` 唤醒的解耦模式。立项前已登记的端侧待补缺口（留待另单与 PresenceKit-mobile 协同评估）：

1. Android 端感知与注入层：`AccessibilityService`（UI 节点树读取与点击/滑动/输入）+ `MediaProjection`（按需截屏供视觉模型识别）——现 `core/phone_control/task_state.py`、`admin/routers/phone_control.py`、`channels/mobile.py` 只有任务状态草稿与 HTTP 轮询壳子，无真实端侧控制闭环。
2. 实时双向传输：需轻量 WebSocket 步进指令与 ACK 通道，现有手机轮询延迟无法支撑连贯界面操作。
3. 人机共驾安全闸门（高优先）：支付、转账、删除数据、对外发送消息/发帖等高风险操作必须先挂起进入 `waiting_user_confirm` 等待主人确认；手机端须提供随时覆盖与物理/悬浮窗一键急停优先权。
