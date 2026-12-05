# Error Infrastructure（EIR-1.0）

现行结论文档。施工过程记录见各工作包进度报告，不写进本文头部。

## 定位

`core/errors/` 是进程内共享代码与跨仓契约，不是远程错误服务，业务执行不依赖任何新增在线服务。

五层职责：

| 层 | 职责 |
|---|---|
| 执行源 | 返回原始异常、HTTP 状态、系统调用结果 |
| 业务模块 | 识别本模块异常、决定局部恢复与重试 |
| Error Infrastructure（本模块） | 错误模型、注册表、标准化、脱敏、Trace 关联、序列化 |
| 调用/编排边界 | 决定请求、Agent 回合或任务如何结束 |
| 展示与观测层 | 安全呈现、日志检索、Trace 诊断 |

## 契约版本

- `CONTRACT_VERSION = "1.0"`（`core/errors/model.py`）。
- 对外 envelope 形状见工单 §2.2；`to_public_envelope()` 是唯一出口投影，字段为 allowlist。
- 错误码格式：`<domain>.<specific_reason>`，小写；改名走 `ALIASES` 别名表，不直接改 canonical code。

## 模块

| 文件 | 内容 |
|---|---|
| `core/errors/model.py` | `ErrorInfo` / `StructuredError`、`PresenceKitError`、类别/严重度/执行状态枚举 |
| `core/errors/registry.py` | `REGISTRY`、`ErrorSpec`（domain、默认类别、展示键、安全文案、建议 owner）、`ALIASES` |
| `core/errors/normalize.py` | `normalize_error()`、`HttpStatusError`；未知异常归 `internal.unexpected`，不猜测来源 |
| `core/errors/redaction.py` | `safe_details()` allowlist + `redact_text()`；复用 `admin.log_filter.redact_log_text`，不另建正则体系 |
| `core/errors/serialize.py` | `to_public_envelope()`（客户端）与 `to_internal_diagnostic()`（内部日志/管理员，二者不可混用） |
| `core/errors/trace.py` | `TraceContext`、contextvars 传播、W3C `traceparent` 互转 |

## 所有权规则（硬性）

- 注册表的 `retryable_default` 只是建议；本次执行上下文（幂等性、副作用状态、执行阶段）经 `retryable_override` 决定最终值。
- `execution_state == "outcome_unknown"` 时 `retryable` 被模型强制为 `False`，任何调用方都不能覆盖——结果未知不得自动重放。
- 取消（`asyncio.CancelledError`）保留 cancelled 语义，归类 `internal.cancelled`，不重试、不转普通错误。
- 重试所有权属于各业务 owner（LLM 为 `llm_failover`，工具为 Tool Runtime，沙盒为 Sandbox Provider，轮询为各客户端 polling controller，Outbox 为其状态机）；本模块不执行任何重试。
- Normalizer 只转换、不恢复、不吞异常；本模块不含全局 catch-all。

## Trace 规则

- 复用既有 `request_id` / `turn_id` / `logical_call_id` / `attempt_id` / `task_id`，只新增 `trace_id` / `span_id` / `parent_span_id`。
- 跨 async task 用 contextvars；跨进程/任务边界必须显式传 `TraceContext` 或其 headers，不得依赖不可靠的全局变量。
- 无上下文时不伪造关联 ID：字段留空，`TraceContext.from_headers({})` 只生成新的 trace/span，不生成 request/turn 等业务 ID。
- Trace 数据只记元数据，不记 Prompt、正文、工具原始参数。

## 安全规则

- `details` 只允许 allowlist 键（见 `redaction.ALLOWED_DETAIL_KEYS`），且含 token/secret/password/authorization/cookie/prompt/stack/path/url 等子串的键直接丢弃。
- 公开 envelope 永不包含堆栈、异常原文、绝对路径、签名 URL、Token、Prompt。
- 内部诊断的异常 message 与堆栈必须先经 `redact_text()` 并截断。

## 已接入点

- E0-00：`core/error_handler.log_error()` 在原有日志行为之外附标准化 `code` / `category`（有上下文时附 `trace_id`）。
- 其余调用点按 E0-01 起的工作包顺序逐步接入，不得把「核心层已落地」表述为「全系统已接入」。
