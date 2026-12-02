# 后端集成契约（跨仓共用字段）

本页收录不适合放进 [api-reference.md](api-reference.md) 端点表（那是端点/scope 目录，不
是字段 schema）、又需要 desktop / mobile 两端客户端与后端保持一致理解的请求体字段
契约。新增字段前先确认三端（本仓 + PresenceKit-desktop + PresenceKit-mobile）对齐范围，
避免任一端单边扩展导致字段语义漂移。

固定会话 scope 后端已提供 `session_scope=v1`，见
[session-scope-contract.md](session-scope-contract.md)。客户端先从 `/auth/whoami` 发现能力，
再 `POST /v1/sessions`，后续以 `X-Presence-Session` 传不透明句柄；不要把 `char_id` 当请求权威。
T4 要求 Session Header，缺失返回 `422 session_scope_required`；不再使用 live active。
T4 验收已完成（2026-12-02 确认）；原合并/部署/验收状态注记已归档至
[T4 状态头部归档](../archive/companion/t4-status-headers-2026-11-25.md)。
完整设备验收与精确 SHA 组合证据见 [T4 施工记录](docs/archive/companion/migration-cutover-t4.md)。
grant 为 24 小时进程内授权；过期/后端重启返回 `404 session_not_found`，不同 token
返回 `403 character_not_authorized`。没有 refresh/destroy API；客户端不能自动创建新
Session 后重放失败请求，用户明确重新打开窗口或选择角色/连接后才建立新绑定。
媒体、产物预览/下载、历史、思考与转写沿用同一 owner_id/char_id/domain。
桌面 `X-Presence-Chat-Request: dc-...` 走持久 owner-turn receipt（caller label +
owner/char/reality 键，新请求 24 小时准入）；手机及通用 Session request_id 仍使用
30 分钟进程内 receipt。两者都先核验 Session，不能因回执存在绕过失效 grant。

## Versioned owner turns and diary sync (Brief 171)

Trusted owner adapters may use `POST /v1/owner/turns` with an
`owner-input` token. The request is deliberately smaller than the legacy chat
body: `client_turn_id`, `message`, optional `reply_to`, and bounded opaque
`upload_ids`. The server resolves owner and active-character scope from its
process configuration and preserves the existing Reality pipeline.

The `(caller label, client_turn_id)` receipt is durable metadata. Same-payload
retries project the canonical retained turn; payload conflicts are `409`, and
an old receipt whose canonical history has expired is
`completed_result_expired` instead of a second LLM run. Use
`GET /v1/owner/turns/{client_turn_id}` for the caller-scoped redacted status
projection.

Obsidian synchronization is separate from the character inner-diary display
API. `POST /integrations/diary/sync` (scope `diary.sync`) accepts only bounded
`YYYY-MM-DD.md` entries plus hash/revision/generation metadata. Remote diary
tools read the server mirror; local mode retains the existing configured
Obsidian path and fallback behavior.

## 引用回复（reply_to）

**适用端点**：`POST /desktop/chat`（`admin/routers/chat.py` → `run_owner_chat_turn()`）。
mobile 端聊天发送入口复用同一套 `run_owner_chat_turn(reply_to=...)` 参数，接入时直接
透传即可，无需单独适配。

**请求体**，在现有聊天请求体上追加的可选字段：

```jsonc
{
  "message": "……",
  "reply_to": {          // 可选；不带时行为与现状完全一致
    "text": "被回复的角色气泡原文",   // 客户端截断至 ~200 字；服务端也会二次截断兜底
    "ts": 1752900000.0               // 该气泡消息的时间戳（epoch seconds）
  }
}
```

F6 新增可选 `message_id`，复用 `turn_id:user` 或 `turn_id:assistant`。后端在冻结的
owner/character reality scope 核验原文、作者和完整带时区时间。旧 text+ts 标为未经核验；
缺失、已遗忘或跨作用域锚点明确不可核验，不按同文猜测。

**服务端行为**：`core/reply_context.py::apply_reply_prefix()` 在 `run_owner_chat_turn()`
入口处校验并拼接前缀：

```
用户引用回复：作者={用户或角色}，时间={ISO日期时间含时区}，message_id={稳定锚点}，原文「{text}」：{原始 message}
```

旧相对时间 helper 保留兼容测试，当前引用使用完整时间，不省略年份：

| 与当前时间的自然日差 | 格式 |
|---|---|
| 当天（差 0） | `今天 HH:MM` |
| 1–6 天 | `N 天前` |
| ≥7 天 | `M月D日` |

拼接后的 message 整体作为「本轮用户消息」进入 pipeline（`fetch_context` /
`build_prompt` / `capture_turn`），short_term / mid_term / event_log 因此自然捕获这条
引用上下文，不需要任何记忆层改造，也不新增 prompt 层。

**校验与降级**：以下情况一律**静默降级为普通消息**（不带前缀，不报错）——引用回复
是体验增强，客户端传参异常不应打断整轮对话：

- `reply_to` 不是对象，或 `text` 为空/非字符串
- `ts` 非数字、为负数，或明显是未来时间（服务端允许 ~5 秒时钟误差容忍）
- `text` 超过约 200 字时，服务端二次截断而非拒绝

**探针隔离**：前缀只影响进入 pipeline 的 message，不影响 pre-pipeline 工具探针
（`_probe_text`）——探针始终读取拼接前的原始用户文本，避免被引用原文里的操作性短语
（例如引用了一条包含"打开音乐"的历史消息）误判为当轮指令。

**单测**：`tests/test_reply_context.py`（相对时间三档边界、非法输入降级、超长截断）。

`read_message_context(message_id, direction, count)` 读取锚点上/下1..10条保留现实消息，返回作者、时间、稳定ID和裁剪状态；复用台账，无新数据库。web/dream/coplay隔离，非消息事件不计数，遗忘消息不可读。旧消息未入账时 unavailable。工具读取同角色持续 owner 对话，不读取 Stage/Dream/work session transcript。QQ 引用仍沿现有原文链，尚未接入稳定 reply_to 锚点。
