"""Unified error infrastructure (EIR-1.0 / E0-00).

Public API: ErrorInfo / PresenceKitError (model), REGISTRY / get_spec
(registry), normalize_error (normalizer), to_public_envelope /
to_internal_diagnostic (safe serializer), TraceContext / use_trace /
child_span / current_trace (trace context).  See
docs/modules/system/error-infrastructure.md for ownership rules.
"""
from core.errors.contract import LEGACY_CODE_MAP, parse_error_payload
from core.errors.model import CONTRACT_VERSION, ErrorInfo, PresenceKitError, StructuredError
from core.errors.normalize import normalize_error
from core.errors.registry import ALIASES, REGISTRY, ErrorSpec, canonical_code, get_spec
from core.errors.serialize import to_internal_diagnostic, to_public_dict, to_public_envelope
from core.errors.trace import TraceContext, child_span, current_trace, use_trace

__all__ = [
    "CONTRACT_VERSION", "ErrorInfo", "StructuredError", "PresenceKitError",
    "normalize_error", "REGISTRY", "ALIASES", "ErrorSpec", "get_spec",
    "canonical_code", "to_public_dict", "to_public_envelope",
    "to_internal_diagnostic", "TraceContext", "use_trace", "child_span",
    "current_trace", "parse_error_payload", "LEGACY_CODE_MAP",
]
