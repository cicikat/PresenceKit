"""Declarative contracts shared by tool registrars and the runtime.

The registry remains the single mutable source of tool specs.  These types are
intentionally structural: older and ephemeral specs may omit every optional
field and continue to use the runtime defaults.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, TypedDict


class InvocationScope(Protocol):
    user_id: str
    char_id: str
    origin: str
    is_group: bool


@dataclass(frozen=True)
class ToolExecutionOutcome:
    """Portable result shape returned by tool admission and runtime execution."""

    status: str
    result: str | None = None
    confirmation_request: str | None = None
    missing_parameters: tuple[str, ...] = ()
    failure_code: str | None = None
    failure_reason: str | None = None
    suggestions: tuple[str, ...] = ()


AdmissionCheck = Callable[
    [str, dict[str, Any], Mapping[str, Any], InvocationScope, Callable[..., None]],
    ToolExecutionOutcome | None,
]
PrincipalCheck = Callable[[str | None, str | None, bool], bool]
ExposureFilter = Callable[[str | None, str | None, bool], bool]
SchemaMutator = Callable[[dict[str, Any], str | None], dict[str, Any] | None]
ProbeVisibility = bool | Callable[[frozenset[str] | None], bool]
LoopContextProvider = Callable[[Mapping[str, Any]], Any]
PreInvokeHook = Callable[
    [dict[str, Any], InvocationScope, frozenset[str] | None],
    ToolExecutionOutcome | Mapping[str, Any] | None,
]
ResultClassifier = Callable[[Any, Any], Any | None]
FailureHint = Callable[[Exception, str], str | None]


class ToolSpec(TypedDict, total=False):
    """Optional metadata consumed by tool_runtime without importing a tool domain."""

    config_group: str
    is_enabled: Callable[[], bool]
    requires_intiface_opt_in: bool
    owner_only_hardware: bool
    scoped_memory_read: bool
    disabled_message: str
    principal_allowed: PrincipalCheck
    allowed_origins: frozenset[str]
    allow_in_group: bool
    reject_identity_args: frozenset[str]
    admission_check: AdmissionCheck
    permission_check: AdmissionCheck
    admission_denial_message: str
    probe_visible: ProbeVisibility
    expose_filter: ExposureFilter
    schema_mutator: SchemaMutator
    loop_direct: bool
    loop_owner_only: bool
    requires_image_refs: bool
    loop_context_provider: LoopContextProvider
    pre_invoke: PreInvokeHook
    fallback_message: str
    private_context_flag: str
    private_receipt: bool
    scoped_event_trace: bool
    receipt_validity_mode: str
    classify_result: ResultClassifier
    failure_hint_fn: FailureHint
    fallback_exceptions: tuple[type[Exception], ...]
    outcome_unknown_exceptions: tuple[type[Exception], ...]


class ToolRedirect(TypedDict):
    """A pre-invoke redirect request; the execution runtime re-enters all gates."""

    tool_name: str
    tool_args: dict[str, Any]
