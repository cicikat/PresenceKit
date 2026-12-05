"""Error code registry (E0-00).

The registry owns code names, default category/severity, the client
message_key, a safe default message and the *suggested* handling owner.
Registry ``retryable_default`` is only a suggestion: the execution context
(idempotency, side-effect state, execution_state) always wins — see
``normalize_error(..., retryable_override=...)`` and the hard invariant in
``ErrorInfo`` for ``outcome_unknown``.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorSpec:
    code: str
    domain: str
    category: str
    severity: str
    safe_message: str
    owner: str
    retryable_default: bool = False
    description: str = ""

    @property
    def message_key(self) -> str:
        return f"errors.{self.code}"


def _spec(code, category, safe_message, owner, *, severity="error",
          retryable=False, description=""):
    return ErrorSpec(code=code, domain=code.split(".", 1)[0], category=category,
                     severity=severity, safe_message=safe_message, owner=owner,
                     retryable_default=retryable, description=description)


_SPECS = [
    # llm
    _spec("llm.authentication_failed", "authentication", "模型服务鉴权失败", "llm_failover"),
    _spec("llm.rate_limited", "rate_limit", "模型服务限流，请稍后重试", "llm_failover", retryable=True),
    _spec("llm.timeout", "timeout", "模型请求超时", "llm_failover", retryable=True),
    _spec("llm.provider_unavailable", "dependency", "模型服务暂时不可用", "llm_failover", retryable=True),
    _spec("llm.invalid_response", "protocol", "模型服务返回了无法解析的响应", "llm_failover"),
    # tool
    _spec("tool.invalid_arguments", "validation", "工具参数不正确", "tool_runtime"),
    _spec("tool.permission_denied", "authorization", "工具权限不足", "tool_runtime"),
    _spec("tool.execution_failed", "execution", "工具执行失败", "tool_runtime"),
    _spec("tool.outcome_unknown", "execution", "工具执行结果未知，请勿自动重试", "tool_runtime", severity="critical"),
    _spec("tool.dependency_unavailable", "dependency", "工具依赖暂时不可用", "tool_runtime", retryable=True),
    # sandbox
    _spec("sandbox.authentication_failed", "authentication", "沙盒鉴权失败", "sandbox_provider"),
    _spec("sandbox.worker_unavailable", "dependency", "沙盒暂时无法连接", "sandbox_provider", retryable=True),
    _spec("sandbox.protocol_invalid", "protocol", "沙盒返回了无效响应", "sandbox_provider"),
    _spec("sandbox.command_failed", "execution", "沙盒命令执行失败", "sandbox_provider"),
    _spec("sandbox.outcome_unknown", "execution", "沙盒命令结果未知，请勿自动重试", "sandbox_provider", severity="critical"),
    # mcp / memory / storage
    _spec("mcp.connection_failed", "dependency", "MCP 服务连接失败", "mcp_client", retryable=True),
    _spec("mcp.permission_denied", "authorization", "MCP 权限不足", "mcp_client"),
    _spec("memory.recall_failed", "dependency", "记忆召回失败", "memory"),
    _spec("memory.write_failed", "storage", "记忆写入失败", "memory"),
    _spec("storage.read_failed", "storage", "存储读取失败", "storage"),
    _spec("storage.write_failed", "storage", "存储写入失败", "storage"),
    _spec("storage.permission_denied", "authorization", "存储权限不足", "storage"),
    # auth / resource / network / validation / protocol / internal
    _spec("auth.authentication_failed", "authentication", "鉴权失败", "auth"),
    _spec("auth.session_expired", "authentication", "会话已过期，请重新登录", "auth"),
    _spec("auth.insufficient_scope", "authorization", "权限范围不足", "auth"),
    _spec("auth.rate_limited", "rate_limit", "登录尝试过于频繁，请稍后再试", "auth", retryable=True),
    _spec("resource.node_busy", "resource_exhausted", "节点繁忙，请稍后重试", "backend_api", retryable=True),
    _spec("resource.session_model_budget", "resource_exhausted", "本次会话的模型额度已用完", "backend_api"),
    _spec("resource.not_found", "validation", "请求的资源不存在", "backend_api"),
    _spec("network.timeout", "timeout", "网络请求超时", "caller", retryable=True),
    _spec("network.connection_failed", "network", "网络连接失败", "caller", retryable=True),
    _spec("network.connection_refused", "network", "连接被拒绝", "caller", retryable=True),
    _spec("network.dns_failed", "network", "域名解析失败", "caller", retryable=True),
    _spec("network.tls_failed", "network", "TLS 连接失败", "caller"),
    _spec("validation.invalid_request", "validation", "请求参数不正确", "caller"),
    _spec("protocol.invalid_response", "protocol", "对端返回了无效响应", "caller"),
    _spec("dependency.unavailable", "dependency", "依赖服务暂时不可用", "caller", retryable=True),
    _spec("dependency.rate_limited", "rate_limit", "依赖服务限流，请稍后重试", "caller", retryable=True),
    _spec("request.conflict", "conflict", "请求与当前状态冲突", "caller"),
    _spec("execution.outcome_unknown", "execution", "执行结果未知，请勿自动重试", "caller", severity="critical"),
    _spec("internal.cancelled", "cancelled", "操作已取消", "caller", severity="info"),
    _spec("internal.unexpected", "internal", "发生了未预期的内部错误", "error_infrastructure", severity="critical"),
]

REGISTRY: dict[str, ErrorSpec] = {}
for _s in _SPECS:
    if _s.code in REGISTRY:
        raise RuntimeError(f"duplicate error code in registry: {_s.code}")
    REGISTRY[_s.code] = _s

# Legacy / alias codes -> canonical code.  Empty at E0-00; E0-01/E1-06 extend
# this table as old formats are mapped, never by renaming a canonical code.
ALIASES: dict[str, str] = {}


def get_spec(code: str) -> ErrorSpec | None:
    return REGISTRY.get(ALIASES.get(code, code))


def canonical_code(code: str) -> str:
    return ALIASES.get(code, code)
