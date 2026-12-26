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
    _spec("memory.embedding_unavailable", "dependency", "向量服务暂时不可用", "memory", retryable=True),
    _spec("memory.recall_timeout", "timeout", "记忆召回超时", "memory", retryable=True),
    _spec("memory.query_invalid", "validation", "召回查询不合法", "memory"),
    _spec("memory.partial_recall", "dependency", "记忆召回只完成一部分", "memory", severity="warning"),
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
    # config / storage / database / cache / scheduler (E1-01)
    _spec("config.missing", "validation", "配置文件缺失", "config_loader"),
    _spec("config.invalid", "validation", "配置文件格式或取值不正确", "config_loader"),
    _spec("config.secret_missing", "validation", "配置缺少必需的密钥项", "config_loader"),
    _spec("storage.not_found", "storage", "文件不存在", "storage"),
    _spec("storage.disk_full", "storage", "磁盘空间不足", "storage"),
    _spec("storage.partial_write", "storage", "文件写入未完成", "storage", severity="critical"),
    _spec("storage.commit_unknown", "storage", "存储提交结果未知，请勿自动重复写入", "storage", severity="critical"),
    _spec("database.locked", "storage", "数据库正忙（locked）", "storage", retryable=True),
    _spec("database.constraint_violation", "conflict", "数据库约束冲突", "storage"),
    _spec("database.transaction_failed", "storage", "数据库事务失败", "storage"),
    _spec("cache.unavailable", "dependency", "缓存暂时不可用", "storage", retryable=True),
    _spec("scheduler.task_failed", "execution", "后台任务执行失败", "scheduler"),
    _spec("auth.token_expired", "authentication", "登录凭据已过期，请重新获取", "auth"),
    # mcp (E1-02)
    _spec("mcp.server_unavailable", "dependency", "MCP 服务不可用", "mcp_client", retryable=True),
    _spec("mcp.handshake_failed", "protocol", "MCP 握手失败", "mcp_client"),
    _spec("mcp.tool_not_found", "validation", "MCP 工具不存在", "mcp_client"),
    _spec("mcp.invoke_timeout", "timeout", "MCP 工具调用超时", "mcp_client"),
    _spec("mcp.invalid_result", "protocol", "MCP 工具返回了无效结果", "mcp_client"),
    _spec("mcp.outcome_unknown", "execution", "MCP 工具执行结果未知，请勿自动重试", "mcp_client", severity="critical"),
    # media providers (E1-04)
    _spec("media.provider_unavailable", "dependency", "多媒体服务暂时不可用", "media_provider", retryable=True),
    _spec("media.authentication_failed", "authentication", "多媒体服务鉴权失败", "media_provider"),
    _spec("media.quota_exceeded", "resource_exhausted", "多媒体服务额度已用完", "media_provider"),
    _spec("media.content_rejected", "validation", "内容被多媒体服务拒绝", "media_provider"),
    _spec("media.invalid_input", "validation", "输入文件或参数不被支持", "media_provider"),
    _spec("media.parse_failed", "protocol", "文件解析失败", "media_provider"),
    _spec("media.task_outcome_unknown", "execution", "多媒体任务结果未知，请勿重复提交", "media_provider", severity="critical"),
    # agent / orchestration (E1-05)
    _spec("agent.planning_failed", "execution", "任务规划失败", "agent_runtime"),
    _spec("agent.discovery_failed", "dependency", "工具发现失败", "agent_runtime", retryable=True),
    _spec("agent.budget_exhausted", "resource_exhausted", "任务步数或预算已用完", "agent_runtime"),
    _spec("agent.child_failed", "execution", "子任务执行失败", "agent_runtime"),
    _spec("agent.partial_completion", "execution", "任务部分完成", "agent_runtime", severity="warning"),
    _spec("agent.approval_required", "authorization", "等待用户批准", "agent_runtime", severity="info"),
    _spec("agent.computer_use_target_missing", "validation", "目标界面元素不存在", "agent_runtime"),
    _spec("agent.computer_use_permission_denied", "authorization", "设备控制权限不足", "agent_runtime"),
]

REGISTRY: dict[str, ErrorSpec] = {}
for _s in _SPECS:
    if _s.code in REGISTRY:
        raise RuntimeError(f"duplicate error code in registry: {_s.code}")
    REGISTRY[_s.code] = _s

# Legacy / alias codes -> canonical code (E1-06 deprecation table).
# Old wire codes keep parsing forever through this table; new code must
# emit canonical codes only.  Never rename a canonical code — extend
# this table instead.  Mirrors contract.LEGACY_CODE_MAP plus the agent
# runtime legacy codes mapped in E1-05.
ALIASES: dict[str, str] = {
    "invalid_token": "auth.authentication_failed",
    "insufficient_scope": "auth.insufficient_scope",
    "node_busy": "resource.node_busy",
    "session_model_budget": "resource.session_model_budget",
    "auth_rate_limited": "auth.rate_limited",
    "dependency_unavailable": "dependency.unavailable",
    "upstream_unavailable": "dependency.unavailable",
    "request_conflict": "request.conflict",
    "execution_outcome_unknown": "execution.outcome_unknown",
    "too many failed auth attempts": "auth.rate_limited",
    "task_step_budget_exceeded": "agent.budget_exhausted",
    "task_time_budget_exceeded": "agent.budget_exhausted",
    "invalid_worker_plan": "agent.planning_failed",
    "agent_task_worker_failed": "agent.child_failed",
    "sandbox_worker_unavailable": "sandbox.worker_unavailable",
    # Persisted RPG sessions retain this diagnostic when the turn receipt was lost.
    "RPG_RECEIPT_WRITE_FAILED": "execution.outcome_unknown",
    "execution_outcome_unknown_legacy": "execution.outcome_unknown",
}


def get_spec(code: str) -> ErrorSpec | None:
    return REGISTRY.get(ALIASES.get(code, code))


def canonical_code(code: str) -> str:
    return ALIASES.get(code, code)
