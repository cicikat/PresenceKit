"""Public MCP client facade; implementation lives in policy/transport/observability."""
from __future__ import annotations

from core import mcp_observability as _obs
from core import mcp_policy as _policy
from core import mcp_transport as _transport
from core.mcp_observability import audit_context, server_runtime
from core.mcp_policy import (
    normalize_domain_selector,
    normalize_metadata_mapping,
    normalize_metadata_overrides,
    normalize_mcp_domains,
    summarize_tool_metadata,
    suggest_tool_policy,
)
from core.mcp_transport import (
    McpOutcomeUnknown,
    disconnect_server,
    init_mcp_servers,
    reload_server_from_config,
    shutdown_mcp_servers,
    sync_mcp_servers,
    test_server_config,
)

# Runtime state is owned by transport; observability reads the same handle map.
_servers = _transport._servers
_owners = _transport._owners
_server_status = _obs._server_status
_obs._servers = _servers


def validate_local_tool_policy(server_cfg: dict, *, required: bool | None = None):
    """Public validator retaining the facade's historical policy patch seam."""
    if required is None:
        required_reader = globals().get("_require_local_policy", _policy._require_local_policy)
        required = required_reader()
    return _policy.validate_local_tool_policy(server_cfg, required=required)


def _validated_local_tool_policy(server_cfg: dict):
    """Private compatibility wrapper used by transport and legacy callers."""
    return _transport._validated_local_tool_policy(server_cfg)


def __getattr__(name: str):
    """Expose historical private helper seams without copying mutable globals."""
    for module in (_transport, _policy, _obs):
        try:
            return getattr(module, name)
        except AttributeError:
            continue
    raise AttributeError(name)


def __dir__():
    return sorted(set(globals()) | set(dir(_transport)) | set(dir(_policy)) | set(dir(_obs)))
