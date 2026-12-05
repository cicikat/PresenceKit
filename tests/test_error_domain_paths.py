"""E1-06: every error domain exposes the four canonical paths —
success / permanent failure / transient failure / outcome unknown —
through the unified model, and legacy codes resolve via the alias table.
"""
import pytest

from core.errors.model import PresenceKitError
from core.errors.registry import ALIASES, canonical_code, get_spec

DOMAINS = {
    "llm": ("llm.authentication_failed", "llm.rate_limited"),
    "tool": ("tool.permission_denied", "tool.dependency_unavailable"),
    "sandbox": ("sandbox.protocol_invalid", "sandbox.worker_unavailable"),
    "mcp": ("mcp.tool_not_found", "mcp.server_unavailable"),
    "memory": ("memory.query_invalid", "memory.embedding_unavailable"),
    "media": ("media.invalid_input", "media.provider_unavailable"),
    "agent": ("agent.budget_exhausted", "agent.discovery_failed"),
    "storage": ("storage.disk_full", "database.locked"),
    "auth": ("auth.authentication_failed", "auth.rate_limited"),
    "config": ("config.missing", None),
}


@pytest.mark.parametrize("domain", sorted(DOMAINS))
def test_domain_has_permanent_and_transient_codes(domain):
    permanent, transient = DOMAINS[domain]
    assert get_spec(permanent) is not None, permanent
    assert get_spec(permanent).retryable_default is False
    if transient is not None:
        assert get_spec(transient) is not None, transient
        assert get_spec(transient).retryable_default is True


def test_outcome_unknown_codes_exist_and_are_never_retryable():
    for code in ("execution.outcome_unknown", "tool.outcome_unknown",
                 "sandbox.outcome_unknown", "mcp.outcome_unknown",
                 "media.task_outcome_unknown", "storage.commit_unknown"):
        spec = get_spec(code)
        assert spec is not None, code
        err = PresenceKitError(code, source="test", operation="test",
                               execution_state="outcome_unknown", retryable=True)
        assert err.info.retryable is False, code


def test_alias_table_resolves_legacy_codes():
    assert canonical_code("invalid_token") == "auth.authentication_failed"
    assert canonical_code("node_busy") == "resource.node_busy"
    assert canonical_code("task_step_budget_exceeded") == "agent.budget_exhausted"
    for legacy, canonical in ALIASES.items():
        assert get_spec(canonical) is not None, (legacy, canonical)


def test_no_legacy_fallback_symbols_remain():
    import core.error_handler as handler

    assert not hasattr(handler, "with_retry")
    assert not hasattr(handler, "TOOL_FAIL_RESPONSES")
