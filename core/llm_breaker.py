"""Cooldown breaker state, error classification and recovery decisions."""
from __future__ import annotations
from dataclasses import dataclass

_GEO_MARKERS = (
    "geo-blocked",
    "geoblocked",
    "geo_blocked",
    "geographic restriction",
    "not available in your region",
    "not available in your country",
    "unsupported_country",
    "unsupported region",
    "region_blocked",
    "territory restricted",
    "country not supported",
)


_BREAKER_THRESHOLD = 3


_BREAKER_COOLDOWN_S = 60.0


_BREAKER_TRIP = frozenset({"auth_or_forbidden", "upstream_5xx", "upstream_auth_failed", "upstream_unavailable",
                           "upstream_quota_exhausted"})


_CONTENT_FILTER_MARKERS = (
    "content_filter",
    "content-filter",
    "content_policy",
    "content policy",
    "contentpolicy",
    "safety system",
    "refused to respond",
    "responsibleai",
)

@dataclass
class _Breaker:
    failures: int = 0
    open_until: float = 0.0
    half_open_in_flight: bool = False
    trip_category: str = ""

_BREAKERS: dict[tuple[str, str], _Breaker] = {}


class UpstreamQuotaExhausted(RuntimeError):
    code = "upstream_quota_exhausted"

    def __init__(self, *, partial_text: str = "") -> None:
        super().__init__(self.code)
        self.partial_text = partial_text


class FailoverSkip(Exception):
    def __init__(self, reason: str, category: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.category = category or reason


def _status_of(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    if isinstance(exc, UpstreamResponseFormatError) and isinstance(exc.http_status, int):
        return exc.http_status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def _is_explicit_geo_blocked(exc: BaseException, status: int | None) -> bool:
    text = str(exc).lower()
    if not any(marker in text for marker in _GEO_MARKERS):
        return False
    if status in (401,):
        return False
    return True


def classify_exception(exc: BaseException) -> tuple[str, str]:
    """Return (ledger_or_breaker_category, failover_reason_or_empty)."""
    if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt)):
        return "cancelled", ""
    if isinstance(exc, FailoverSkip):
        return exc.category, ""
    if isinstance(exc, UpstreamQuotaExhausted):
        return exc.code, exc.code

    status = _status_of(exc)
    text = str(exc).lower()
    type_name = type(exc).__name__.lower()
    if _is_explicit_geo_blocked(exc, status):
        return "geo_blocked", "geo_blocked"

    if any(marker in text for marker in _CONTENT_FILTER_MARKERS) and status not in (401, 429):
        if not (isinstance(status, int) and status >= 500):
            return "content_filtered", ""

    if status == 403 and isinstance(exc, APIStatusError) and exc.code == "local:insufficient_quota":
        return UpstreamQuotaExhausted.code, UpstreamQuotaExhausted.code
    if status in (401, 403):
        return "upstream_auth_failed", ""

    if (
        isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException))
        or "timeout" in type_name
        or "timeout" in text
    ):
        return "timeout", "timeout"
    if (
        isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionError))
        or "connect" in type_name
    ):
        return "connection_error", "connection_error"
    if isinstance(exc, httpx.TransportError) and status is None:
        return "connection_error", "connection_error"

    if status == 429 or "rate limit" in text or "too many requests" in text:
        return "upstream_rate_limited", "upstream_rate_limited"
    if isinstance(status, int) and status >= 500:
        return "upstream_unavailable", "upstream_unavailable"
    if "unauthorized" in text:
        return "upstream_auth_failed", ""
    if "forbidden" in text and status is None:
        return "upstream_auth_failed", ""

    ledger = error_category_for_exception(exc)
    return ledger, ""


def breaker_category_for(error_category: str) -> str:
    if error_category in {"upstream_auth_failed", "auth_or_forbidden"}:
        return "auth_or_forbidden"
    if error_category in {"upstream_unavailable", "upstream_5xx"}:
        return "upstream_5xx"
    return error_category


def _breaker_key(preset: str, call_category: str) -> tuple[str, str]:
    return (preset, call_category)


def breaker_permits(preset: str, call_category: str, now: float | None = None) -> bool:
    now = time.monotonic() if now is None else now
    key = _breaker_key(preset, call_category)
    breaker = _BREAKERS.setdefault(key, _Breaker())
    if breaker.open_until <= now:
        if breaker.open_until and breaker.half_open_in_flight:
            return False
        if breaker.open_until:
            breaker.half_open_in_flight = True
        return True
    return False


def _breaker_skip_category(preset: str, call_category: str) -> str:
    breaker = _BREAKERS.get(_breaker_key(preset, call_category))
    if breaker is not None and breaker.trip_category == UpstreamQuotaExhausted.code:
        return breaker.trip_category
    return "breaker_open"


def breaker_record(
    preset: str,
    call_category: str,
    category: str,
    *,
    ok: bool,
    protocol_recovery: bool = False,
    now: float | None = None,
) -> None:
    now = time.monotonic() if now is None else now
    key = _breaker_key(preset, call_category)
    breaker = _BREAKERS.setdefault(key, _Breaker())
    breaker.half_open_in_flight = False
    if ok:
        breaker.failures = 0
        breaker.open_until = 0.0
        breaker.trip_category = ""
        return
    trip = breaker_category_for(category)
    if trip in _BREAKER_TRIP or (protocol_recovery and category == "protocol_incompatible"):
        breaker.failures += 1
        if breaker.failures >= _BREAKER_THRESHOLD:
            breaker.open_until = now + _BREAKER_COOLDOWN_S
            breaker.trip_category = trip


def confirm_business_success(preset: str, call_category: str) -> None:
    breaker_record(preset, call_category, "", ok=True)


def confirm_format_failure(preset: str, call_category: str) -> None:
    """HTTP succeeded but the business validator rejected the body.

    Do not reset health, and do not treat this as a 5xx trip.
    """
    key = _breaker_key(preset, call_category)
    breaker = _BREAKERS.setdefault(key, _Breaker())
    breaker.half_open_in_flight = False


def clear_breakers() -> None:
    _BREAKERS.clear()
