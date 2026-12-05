"""Frozen contracts for the layer-3 cloud sandbox subagent chain.

The sandbox subagent is the same character's specialized execution chain, not
a second persona: it receives a bounded technical request, runs in a remote
quota-limited container, and returns a compact redacted result.  It never
receives persona/memory layers and never writes main-process memory or user
channels directly.

Deployment constraint: the remote Worker must be deployable on any plain
Linux VPS (Docker on the worker host enforces quota/destroy).  Nothing here
may depend on a specific cloud vendor API or metadata service.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from typing import Any

SANDBOX_SCHEMA_VERSION = "agent-runtime-sandbox-task.v1"
SANDBOX_CAPABILITY = "sandbox_exec"
SANDBOX_ARTIFACT_KIND = "sandbox_artifact"

# Task-level result statuses (frozen).  ``waiting_user_confirm`` is reserved
# for the F2 phone-control line: high-risk steps park there until the owner
# confirms.  It is a valid shared status slot, not a sandbox terminal state.
# ``waiting_input`` (PR-2) is likewise a non-terminal task status: the
# subagent parked itself via sandbox_ask_supervisor and can be resumed in
# place by reply_sandbox_task.  It must never enter SANDBOX_RESULT_STATUSES,
# so SandboxTaskResult keeps rejecting it and terminal-state consumers
# (cleanup, completion signals) never treat a parked task as finished.
SANDBOX_RESULT_STATUSES = frozenset({
    "completed", "failed", "cancelled", "timeout", "outcome_unknown",
})
SANDBOX_TASK_STATUSES = SANDBOX_RESULT_STATUSES | frozenset({
    "pending", "running", "waiting_user_confirm", "waiting_input",
})

MAX_GOAL_CHARS = 4000
MAX_CONTEXT_BRIEF_CHARS = 8000
MAX_SUMMARY_CHARS = 2000
MAX_ERROR_DETAIL_CHARS = 1000
MAX_EXPECTED_OUTPUTS = 16


@dataclass(frozen=True)
class SandboxQuota:
    """Hard resource ceilings enforced on the Worker host (container level)."""

    cpu_cores: float = 1.0
    memory_mb: int = 1024
    disk_mb: int = 1024
    pids_limit: int = 256
    cmd_timeout_s: int = 120
    task_ttl_s: int = 1800
    max_steps: int = 40
    idle_destroy_s: int = 300
    max_concurrent_sessions: int = 2
    max_artifact_bytes: int = 10 * 1024 * 1024

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


def quota_from_config(block: dict[str, Any] | None) -> SandboxQuota:
    block = block if isinstance(block, dict) else {}
    base = SandboxQuota()
    return SandboxQuota(
        cpu_cores=_clamp(block.get("cpu_cores"), 0.1, 16.0, base.cpu_cores),
        memory_mb=int(_clamp(block.get("memory_mb"), 128, 65536, base.memory_mb)),
        disk_mb=int(_clamp(block.get("disk_mb"), 64, 1048576, base.disk_mb)),
        pids_limit=int(_clamp(block.get("pids_limit"), 16, 4096, base.pids_limit)),
        cmd_timeout_s=int(_clamp(block.get("cmd_timeout_s"), 1, 3600, base.cmd_timeout_s)),
        task_ttl_s=int(_clamp(block.get("task_ttl_s"), 30, 86400, base.task_ttl_s)),
        max_steps=int(_clamp(block.get("max_steps"), 1, 200, base.max_steps)),
        idle_destroy_s=int(_clamp(block.get("idle_destroy_s"), 10, 86400, base.idle_destroy_s)),
        max_concurrent_sessions=int(_clamp(block.get("max_concurrent_sessions"), 1, 32, base.max_concurrent_sessions)),
        max_artifact_bytes=int(_clamp(block.get("max_artifact_bytes"), 1024, 256 * 1024 * 1024, base.max_artifact_bytes)),
    )


def get_sandbox_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the raw ``sandbox:`` config block (empty dict when absent)."""
    if config is None:
        from core.config_loader import get_config

        try:
            config = get_config()
        except Exception:
            # 无配置可读时按未配置处理：沙盒保持 fail-closed，不拖垮观测面。
            return {}
    block = config.get("sandbox") if isinstance(config, dict) else None
    return block if isinstance(block, dict) else {}


def sandbox_enabled(config: dict[str, Any] | None = None) -> bool:
    return bool(get_sandbox_config(config).get("enabled", False))


def sandbox_provider_kind(config: dict[str, Any] | None = None) -> str:
    return str(get_sandbox_config(config).get("provider") or "").strip()


def sandbox_configured(config: dict[str, Any] | None = None) -> bool:
    """A provider counts as configured only with everything it needs to run."""
    block = get_sandbox_config(config)
    kind = sandbox_provider_kind(config)
    if kind == "remote_http":
        return bool(str(block.get("endpoint") or "").strip())
    if kind == "local_docker":
        return bool(block.get("local_docker_enabled", False))
    return False


def sandbox_api_key(config: dict[str, Any] | None = None) -> str:
    """Resolve the Worker credential from the environment only.

    Config carries the environment variable *name*, never the secret value.
    """
    env_name = str(get_sandbox_config(config).get("api_key_env") or "").strip()
    if not env_name:
        return ""
    return str(os.environ.get(env_name) or "")


def sandbox_config_snapshot(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Redacted effective-state snapshot for admin/observability surfaces."""
    block = get_sandbox_config(config)
    return {
        "enabled": sandbox_enabled(config),
        "configured": sandbox_configured(config),
        "provider": sandbox_provider_kind(config) or None,
        "has_endpoint": bool(str(block.get("endpoint") or "").strip()),
        "quota": quota_from_config(block).to_dict(),
    }


@dataclass
class SandboxTaskRequest:
    """Bounded, persona-free task input handed to the sandbox subagent."""

    task_id: str
    uid: str
    char_id: str
    goal: str
    context_brief: str = ""
    expected_outputs: list[str] = field(default_factory=list)
    quota: SandboxQuota = field(default_factory=SandboxQuota)
    schema_version: str = SANDBOX_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["quota"] = self.quota.to_dict()
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SandboxTaskRequest":
        if not isinstance(raw, dict):
            raise TypeError("sandbox task request must be an object")
        quota_raw = raw.get("quota") if isinstance(raw.get("quota"), dict) else {}
        return cls(
            task_id=str(raw.get("task_id") or ""),
            uid=str(raw.get("uid") or ""),
            char_id=str(raw.get("char_id") or ""),
            goal=str(raw.get("goal") or "")[:MAX_GOAL_CHARS],
            context_brief=str(raw.get("context_brief") or "")[:MAX_CONTEXT_BRIEF_CHARS],
            expected_outputs=[str(item)[:256] for item in (raw.get("expected_outputs") or [])][:MAX_EXPECTED_OUTPUTS],
            quota=quota_from_config(quota_raw),
        )


@dataclass
class SandboxTaskResult:
    """Compact redacted outcome returned to the main process."""

    task_id: str
    status: str
    summary: str = ""
    steps_used: int = 0
    duration_s: float = 0.0
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    error_code: str = ""
    # Redacted raw failure detail (exception type + message) so a failed
    # task record shows the real cause next to the stable error_code.
    # Always stored redacted + truncated; never a secret carrier.
    error_detail: str = ""
    quota_hits: dict[str, int] = field(default_factory=dict)
    schema_version: str = SANDBOX_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.status not in SANDBOX_RESULT_STATUSES:
            raise ValueError(f"unknown sandbox result status: {self.status!r}")
        self.summary = str(self.summary or "")[:MAX_SUMMARY_CHARS]
        self.error_detail = str(self.error_detail or "")[:MAX_ERROR_DETAIL_CHARS]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SandboxTaskResult":
        if not isinstance(raw, dict):
            raise TypeError("sandbox task result must be an object")
        return cls(
            task_id=str(raw.get("task_id") or ""),
            status=str(raw.get("status") or "failed"),
            summary=str(raw.get("summary") or ""),
            steps_used=int(raw.get("steps_used") or 0),
            duration_s=float(raw.get("duration_s") or 0.0),
            artifacts=[dict(item) for item in (raw.get("artifacts") or []) if isinstance(item, dict)],
            error_code=str(raw.get("error_code") or ""),
            error_detail=str(raw.get("error_detail") or ""),
            quota_hits={str(k): int(v) for k, v in (raw.get("quota_hits") or {}).items()},
        )
