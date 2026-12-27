<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 924–981 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：现行契约（三仓契约区） -->

## 9. 维护规则

通知栏托管配置及安全回退以 [mobile-relay-bootstrap.md](mobile-relay-bootstrap.md) 为准。

1. 后端先改 router/contract，再更新本文件、`docs/contracts/api-reference.md` 和对应客户端文档。
2. 改桌面 HTTP、WS 或 IPC 时，至少同步 PresenceKit-desktop 仓的 `docs/backend-integration.md`、
   `docs/protocol-v0.md`（若涉及消息）和本文件。
3. 改手机 HTTP、relay、sensor 或 MethodChannel 时，至少同步
   PresenceKit-mobile 仓的 `docs/backend/integration.md`、`docs/protocols/mobile-channel.md`、
   `docs/protocols/relay-publish-contract.md`（若涉及中继）和本文件。
4. 新增落盘状态、trace、队列或台账时，必须同单提供按敏感度授权的只读观测端点。
5. 新增功能开关时，必须说明默认值、作用域、effective state、管理面入口，以及桌面/手机
   是否需要对应设置；不把“配置存在”写成“用户可配置”。
6. 三仓都必须维护本总账入口；若跨仓文件位置变化，先更新链接和权威来源，再改调用方。
# Brief 214 / MER-09 backend-only closure

No desktop or mobile wire contract changed. Existing `memory.read` and
`state.read` scopes remain in force. Storyline admin projection now exposes a
redacted aggregation status, cursor version, inbox count, and consumed count;
it does not return prompts, raw material, or complete receipt IDs. Memory Event
migration/shadow/proposer/ledger observability remains backend-only and
content-free. The four evidence relations without complete production
producers remain `roadmap`, not advertised as cross-client capabilities.

# Brief 215 / MER-10 backend-only post-gate closure

No desktop, mobile, WebSocket, or relay contract changed. The storyline admin
projection now reports cursor v3 with separate canonical/legacy checkpoint
summaries, bounded receipt count, inbox pending count, and content-free latest
aggregation success/failure state. Migration observability distinguishes plan
and ledger duplicate/conflict counts plus explicit read-only comparison
status. Shadow observability retains bounded timeout/busy/cancelled outcomes;
proposer observability adds content-free source-policy input/filtered counts.
All remain under the existing `memory.read` or `state.read` scopes, and no
prompt text, evidence body, or complete receipt/event-ID inventory is exposed.

# Briefs 219-222 / RPG Dream backend contract

`GET /dream/capabilities`, `GET /dream/rpg/state`, and
`GET /observability/dream-rpg` are backend contracts. `POST /dream/enter`
accepts `dream_mode="rpg"` with a required existing Scenario `script_id`; while
active, `POST /dream/chat` returns `RPG_ENDPOINT_REQUIRED` (409). The v1
gameplay, transcript, correction, archive, and capability endpoints are
backend REST contracts documented in `docs/contracts/rpg-dream-api.md` and
`docs/contracts/rpg-dream-client-guide.md`. Desktop reads the active dream ID and revision from `session` in state.
After a lost reply, check transcript by `correlation_id` and obtain the
stored receipt by replaying the identical turn (same request ID and original
revision). A user entry alone does not confirm adjudication. A revision
conflict requires refresh and explicit confirmation. Hide RPG when capability
discovery is unavailable. Mobile remains **open: no v1
UI consumer**. There is no RPG WebSocket or relay contract.

A resolution's content is display text, including the selected public
consequences only. Old clients can render it unchanged. A failed primary
proposal returns a failed turn receipt (format, timeout, provider failure or
kernel refusal), without adding the attempted text to the transcript. Use a
fresh ID only on explicit resubmission after a definitive failure.

# Brief 216 / MER-11 backend-only control and observability closure

No desktop, mobile, WebSocket, relay, or channel contract changed. Admin Runtime
Configuration now distinguishes desired/effective state for shadow recall and
the relation proposer; Model Routing separately exposes the effective proposer
category route. The Memory Event evidence page consumes the existing scoped
`state.read` endpoints for content-free run, budget, timeout, source-policy,
mapping, coverage, and latest-run metrics. Empty scopes are reported as not run.
Both features remain off by default; shadow never enters the production prompt,
and proposer rows remain unreviewed candidates rather than deterministic edges.
| `/settings/event-context-observer`, `/observability/event-context` | Brief 217 identity soak control and durable aggregation | Admin Runtime Config exposes `disabled`/`observe`; no desktop/mobile protocol. `admin` writes and `state.read` reads redacted readiness, linkage, and latency only |


## 气泡心情

POST /v1/chat/moods 使用 chat 与 X-Presence-Session。读取传 turns（最多 64 个稳定轮 ID），返回 rows 和 palette。写入传 turn、服务端 anchor、version、op、emoji（空串撤销）。409 刷新，conversation_changed 的 mood 只刷新当前态，断线重读。无锚点不操作。

rows 按 turn、side、index 分段，anchor 绑定原始内容版本，text 仅校验投影。用户只能写 assistant 侧，角色只能写 user 侧。version 为会话修订号，emoji 为空是撤销，bonus 为当前贡献。旧端无须处理。observe：跨端设备回放待验。
