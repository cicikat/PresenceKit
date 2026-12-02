<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/feature-control-surface.md` 第 552–811 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/feature-control-surface.md`。类别：现行真相（autonomy 模块包） -->

## Brief 203 Memory Event candidate relations

`event_edge_proposer.enabled` is exposed through the existing hot-reloaded
`GET/PUT /settings/feature-flags` desktop Runtime Configuration surface. The
feature is disabled by default and never sends a turn. Its bounded runtime
settings live in `event_edge_proposer` (`cooldown_seconds`, event window,
per-run candidates, daily call/token budget, and `scope_timeout_seconds`);
the dedicated `event_edge_proposer` routing category is selectable on the
desktop Model Routing page. `GET /observability/memory-event-edge-proposals`
requires `state.read` and returns only content-free counters, daily budget use,
and process-local discovery/timeout counts. No desktop or mobile channel
consumes candidate-edge records.

## 工单 S1 召回兜底

`recall.semantic_min_similarity`（config.yaml，默认 0.0 = 不过滤）：episodic 纯语义候选（无关键词命中）相似度低于该值时不进候选池。管理面见“工单 S 系列开关接入管理面”，下一轮生效。`fetch_context(query_free_fallback=)` 为代码参数，非配置：普通聊天 False，调度器主动开口 True；recall_trace 新增 `episodic_fallback_mode`（`GET /observe/recall/{uid}`）。

## 工单 S5b 隐性状态置信度门控

`hidden_state.confidence_gating`（config.yaml，默认 false）与 `hidden_state.min_confidence`（默认 0.3）：开启后按字段置信度门控 overflow `hidden_need_score`、letter_writer 隐性原因与 dream 快照（不足输出 `unknown` 不渲染）。管理面见“工单 S 系列开关接入管理面”，下一轮生效；关闭时行为与现状一致。观测：`GET /debug/user-hidden-state`（`scalar_views` / `evidence`）与 autonomy overflow Signal evidence 的 `hidden_need_raw/gated/confidence`。

## Brief 204 Memory Event shadow recall (retired at T7-C)

`event_shadow_recall` rollout flags (`/settings/event-shadow-recall`,
`/observability/memory-event-shadow-recall`, and the `event_shadow_recall`
feature flag) were retired after T7-C cutover when `core/memory/event_recall.py::fetch()`
became the sole primary Reality recall reader.

## Brief 158 TTS resource selection

The admin TTS status card queries `/tts-config?char_id=<logical-id>` and
`/tts-resources`. Responses expose the character's named-preset resolution and
logical authored voice resources without local filesystem paths. Preview calls
carry the selected character ID through the same `resolve_tts_config()` path as
real synthesis. Character preset binding remains owned by the existing
character asset-binding endpoint, so role inspection cannot overwrite global
TTS configuration.

## Brief 171 deployment mode and integration controls

`deployment.mode` is a process-owned enum with `local` as the compatibility
default and `remote_server` as the explicit server deployment mode. It is not
an admin hot-switch and is not accepted from owner-turn requests, prompts, or
models. The admin surface exposes only the read-only capability and preflight
projections:

- `GET /observability/deployment-capabilities` (`state.read`) reports logical
  enabled/disabled/online-required states and recent desktop WS ack time.
- `GET /system/deployment-preflight` (`state.read`) reports redacted topology
  and persistence checks; it does not scan ports or claim external tunnel,
  backup, HTTPS, or WSS health.

Remote mode disables server-local shutdown/sleep, exit signaling, filesystem
browsing, and desktop file fallbacks. Desktop actions require WS ack. Diary
mirror writes are a separate `diary.sync` capability and are not part of the
general admin settings surface.

## Brief 173 owner-turn API and admin observability

The admin navigation entry 「工具与连接 → 接口与部署」 is a read-only control
surface for the v1 owner-input contract, token metadata, receipt observability,
and deployment/diary summaries. It does not proxy chat, create a test turn, or
display token plaintext, request bodies, prompts, tool inputs/results, hashes, or
filesystem paths. Its receipt table reads `GET /observability/owner-turns` with
bounded filters and opaque cursor pagination; the endpoint requires `state.read`.

Deployment capability, preflight, desktop WS, and diary sync are shown as
separate signals. `configured`, `online`, `last_success_at`, and `E2E verified`
must not be collapsed into one health claim.

## Brief 163 Admin status and configuration UX

「系统状态」是只读摘要页：`/status` supplies runtime/data-environment basics;
`/model-presets`, `/proxy`, `/settings/relay`, `/scheduler/status`,
`/settings/feature-flags`, `/tts-config`, and the bounded error-log query supply
the remaining summaries. The logs page also exposes a separate admin-only
`GET /logs/runtime-warnings` window over WARNING+ JSONL (UTC start/end, level,
logger substring, offset/limit). It reports retention, truncated days, and
write/read faults; an unreadable rotated file is never shown as “no warnings”.
Clearing still only empties `error.log`. Desktop/mobile do not consume this
endpoint; no new client settings. Each card shows its current value, source, effective
scope, refresh result, and a conservative note when configuration does not prove
external health. In the Phase B single-UI consolidation, editing routes to the consolidated sections under `other` (`runtime-config`), `model-routing` (TTS/STT/routing), `autonomy-settings` (scheduler policy), `setup` (proxy), and `client-settings` (relay).

The runtime configuration page uses boolean controls for boolean flags, selects
for enums, and bounded numeric/range controls with units. It keeps the endpoint's
apply mode visible, including `restart_required` for `qq.enabled`. The TTS page
keeps character scope, named-preset binding, global fallback, logical authored
resource selectors, provider parameters, emotion tiers, preview, and call logs in
one independent editor. Provider keys are write-only; advanced key/value rows are
folded and boolean values use a selector rather than free text. Resource labels
are logical and redacted, with no local physical-path input. Preview success is
reported as synthesis success only, never as client playback or provider health.

## Brief 216 Memory Event control and effective state

The backend-only shadow recall and relation proposer remain disabled by default.
Runtime Configuration shows desired state, effective state, and apply mode. The
shadow card retains global, UID, and character allowlists and hot-reload result.
The proposer flag states that it writes unreviewed candidates only; Model Routing
shows the effective `event_edge_proposer` preset and model separately from the
feature flag. Effective states distinguish disabled, no eligible scope, running,
schema blocked, route blocked, and enabled but not yet run.

The Memory Event evidence page consumes the existing `state.read` endpoints and
shows aggregate calls, budgets, source filtering, failures, timeouts, coverage,
latest-run evidence, and a pending retirement draft. Empty evidence is labelled
`未运行`, never healthy. No prompt, body, event ID, token text, or local path is
projected. Desktop and mobile clients do not add settings or consume these
backend diagnostics. Existing owner-turn, Agent Runtime, autonomy, proactive,
action, mail, and API ledgers keep their own endpoints; I does not add a
universal ledger.

## Brief 217 EventContext observer

`event_context_observer.mode` is a hot-reloaded admin runtime-config control with
`disabled` as the default. `GET`/`PUT /settings/event-context-observer` require
`admin`; `observe` records content-free traces, while `enforcing` is accepted
only when the durable S1 sample gate has at least 200 committed canonical turns
and 100 accepted stimuli with no hard identity/orphan failures. Otherwise the
endpoint returns readiness gaps and leaves the mode unchanged. `GET /observability/event-context` requires `state.read` and
returns only desired/effective/run state, aggregate counters, latency buckets,
and redacted status codes. It never returns source text, complete IDs, user IDs,
or media data. No desktop/mobile setting or protocol is introduced.
## Brief 228 character document retention

`character_document_library.retain_raw_uploads` is an admin-only deployment
configuration switch and defaults to `false`. It is read during upload import;
there is no desktop/mobile setting or hot-reload endpoint. Observability reports
effective retention counts without content, raw bytes, or filesystem paths.

## Brief 217 EventContext readiness repair

The observer remains backend-only and defaults to `disabled`. Its read projection
now includes startup ledger readiness, persistent chain linkage, and latency
percentiles. Enabling `observe` reruns existing-ledger initialization and returns
503 without changing config if a ledger fails or the bounded scan truncates.

## Brief 229 Agent Runtime architecture contract

Brief 229 only freezes the future Clock/Trigger, Task, Agent, Capability, and Interaction plane
boundaries. The Agent plane is the same character's durable/specialized 副链 lifecycle layer, not a
second agent. It adds no setting, endpoint, worker, client control, or capability. Existing autonomy,
scheduler, tool, deployment, and EventContext controls retain their current ownership and semantics.
Future Briefs 230-237 must add configured/effective/runtime-observed controls in the same change as
each implemented task or capability; clients must not infer availability from existing tool names,
and must not infer that a capability is unavailable on the foreground 主链 merely because it also
has a durable 副链 path.

Brief 237 closes legacy scheduler execution lanes: due schedules use the normal Reality interaction
adapter, the reminder JSON fallback is retired, and manual direct-trigger execution is unavailable.
Task cancellation is admin-only via the metadata endpoint in the interface catalog.

Work order 256 B is current for backend/external read effective state. Historical sentence
above remains true for Brief 229 itself. See
[character-files-and-agent-autonomy.md](../../contracts/character-files-and-agent-autonomy.md).
`fs_access.backend_read` defaults on unless explicitly `false`; `external_read` follows the
new key or legacy `enabled`. `allow_roots` are discovery hints, not the sole admission for
ordinary external files. Whole `data/` deny and substring `deny_names` are retired for fs
reads. `GET /observability/backend-read` (`state.read`) reports configured/effective,
blocking reasons, redaction version and counts; no file body, secret, or full path.
Self space is H current: default grant, admin revoke, quotas in `self_access`
(including `agent_md_chars`, default 2000 / hard 4000), tools `self_*` plus thin
`read_toy_file`/`write_toy_file` self-relative compatibility entry in category `info`, observability
`GET /observability/character-self` (`state.read`) with remaining quota, grant
revision, file counts, AGENT.md inject status (no body), legacy toy ownership
and recent op metadata; no private notes. `toy_autogrow.enabled` remains the
character habit switch; its cooldown is owner+char scoped in self meta. Reminders are H current: tools
`list/get/add/update/cancel/restore_reminder` write Runtime schedules for the
frozen character; `GET /observability/character-reminders` (`state.read`) is
metadata-only; legacy JSON live readers and maintenance fallbacks are retired. Agent-task
lifecycle observation reuses the existing metadata-only `GET /observability/agent-runtime-tasks`.
`agent_tasks.enabled` is the separate, default-off admission gate for the F worker.
`start_agent_task/get_agent_task/cancel_agent_task` use the frozen owner+character
principal and a server-defined `workspace_manifests.<workspace_id>` revision/expiry. A
manifest narrows operations to `read/create/update/run`; it cannot add an operation
disabled by `workspace_access` or `process_runner`. Chat tool visibility grants no
autonomy authority: autonomy also requires its existing explicit tool allowlist,
character capability, deployment gate, and the same manifest. `max_steps`,
`max_seconds`, `max_tokens`, and `max_concurrent_per_character` are hard-capped by
the worker. The worker makes one routed model call, so token capping is also its
current cost bound; no currency estimate is exposed because presets have no pricing
metadata. Task receipt observation remains metadata-only; private goals, bounded
input text, model plans, and command output stay in the Agent-task payload store.

`workspace_access` roots now also accept `{id, path}` entries. Legacy string roots
retain compatibility IDs (`default`, `workspace-2`, ...). Process/browser behavior
is otherwise unchanged and model-facing reads/outputs reuse the same redaction service.

## Brief 232 Agent Work Sessions

Agent Work Sessions are backend-only and have no client setting. They are the same character's
durable/specialized 副链 sessions, not a second acting subject. The scheduler's
`inner_diary_write` maintenance task uses the Reality Task Manager plus the independent
`work_session_id` store. `GET /observability/agent-runtime-work-sessions` exposes bounded lifecycle,
artifact-kind, digest, and error metadata only; it never exposes work context, prompts, diary正文, or
paths. `daily_journal` remains governed by the existing autonomy signal controls.
A failed session may be explicitly retried while its task is queued, or while a
claimed worker already holds a valid lease for that same task. If that day's
Reality task is already terminal and the diary file is still missing, the next
scheduler tick mints a fresh task instead of reusing the exhausted key.

`backfill_diary` is an owner-private info write tool (`tools.backfill_diary.enabled`，默认启用)
that reuses the same authored_diary Work Session, fact/feeling generator, and
`authored_diary:{char_id}:{date}` lock. Local time 23:00 onwards may backfill today;
yesterday may be backfilled all day. Existing files, including empty files, are never
overwritten. Missing records are not invented. Desktop/mobile keep consuming the existing
diary and chat interfaces; there is no new protocol or settings UI. Observation reuses
Agent Runtime task / work-session read endpoints and the existing diary read tools.

## Brief 233 workspace capability

`workspace_access` is a local deployment capability with explicit roots and independent read/list/create/
update/delete permissions. It defaults disabled and is unavailable in `remote_server` mode. Limits are
bounded by file bytes, aggregate bytes, concurrent operations, read characters, and listing entries.
The backend adapter rejects project data, symlinks, and sensitive names; mutating operations use the
Reality Task Manager receipt boundary with `causation_ref.kind=tool_request` (request fingerprint),
not `reality_turn`. The current control surface is backend configuration, the
generic admin feature-flag control, and read-only `GET /observability/agent-runtime-workspace` plus
Task receipt observation; no desktop/mobile setting or protocol is introduced until a client consumes
workspace results.

## Brief 234 process runner capability

`process_runner.enabled` is a local-only, default-off capability. It executes only allowlisted
program types already inside a configured `workspace_access` root, accepts structured argument
arrays, never invokes a shell, and keeps network disabled. `process_runner.limits` bounds wall time,
CPU, memory, process count, and captured output. The effective redacted state and task outcomes are
available from `GET /observability/agent-runtime-processes` with `state.read`; `remote_server`
always disables execution. Desktop and mobile do not yet expose a task/result control surface.

## Brief 239 browser worker confirmation hardening

Brief 239 binds each task to a normalized `http/https` URL (fragment removed, query retained),
operation, typed bounded parameters, Reality principal, and Workspace path digest. The server
stores only a `browser-request.v1` fingerprint and safe summaries; substitutions fail before claim

Browser policy and task control are owned by the backend admin surface. The admin-only
`GET/PUT /settings/agent-runtime-browser` contract edits the local allowlist, worker adapter,
bounded limits, and upload/download switches; task creation and confirmation use the same
backend-owned owner/character scope. Desktop clients do not expose browser task submission or
require a manually entered `botUserId`.
with `task_request_mismatch`. High-risk confirmation is a one-shot state transition, while raw
queries, paths, profiles, credentials, and page payloads stay out of receipts and observability.

`browser.enabled` is an opt-in local capability and remains disabled by default. Explicit
`allowed_domains`, bounded page limits, and an optional reviewed Playwright adapter are required.
Each task runs in a private profile and uses Reality Task Manager receipts; credentials, cookies,
headers, profile paths, URLs, and page source are excluded from observations. High-risk operations
park in `waiting_confirm`; pause, cancel, timeout, browser disconnect, and unknown results are
durably represented. Downloads and uploads must use the Workspace capability. The browser
observability endpoint exposes only effective state, limits, worker health, and aggregate counters.

The backend admin surface is the sole configuration and submission control plane. The former
`/agent-runtime-browser/*` owner-bridge routes and `GET /observability/agent-runtime-browser` had
no current PresenceKit-desktop source callers after Brief 72 removed the Tauri commands, so the routes,
legacy request schema, and duplicate serialization have been retired. The three-repository catalog
and OpenAPI assertions record the deletion. The remaining settings/task projections do not return
URL/query, cookie, token, profile path, page body, or raw params in receipts/observability.
