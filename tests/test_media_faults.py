"""E1-04: multimodal provider fault classification."""
from core.errors.faults import classify_media_error


class _HttpError(Exception):
    def __init__(self, status, text=""):
        super().__init__(text or f"HTTP {status}")
        self.status_code = status


def test_auth_quota_and_5xx_are_distinct():
    assert classify_media_error(_HttpError(401)).code == "media.authentication_failed"
    quota = classify_media_error(_HttpError(429, "quota exceeded"))
    assert quota.code == "media.quota_exceeded"
    limited = classify_media_error(_HttpError(429, "slow down"))
    assert limited.code == "llm.rate_limited"
    assert limited.retryable is True
    down = classify_media_error(_HttpError(503))
    assert down.code == "media.provider_unavailable"
    assert down.retryable is True


def test_content_rejection_is_not_provider_outage():
    info = classify_media_error(_HttpError(403, "content policy violation"))
    assert info.code == "media.content_rejected"
    assert info.category == "validation"


def test_timeout_before_submission_vs_after_submission():
    before = classify_media_error(TimeoutError("slow"), task_submitted=False)
    assert before.code == "network.timeout"
    assert before.execution_state == "not_started"
    after = classify_media_error(TimeoutError("slow"), task_submitted=True)
    assert after.code == "media.task_outcome_unknown"
    assert after.execution_state == "outcome_unknown"
    assert after.retryable is False


def test_parse_failure_is_not_generation_failure():
    info = classify_media_error(ValueError("invalid base64 payload"))
    assert info.code == "media.parse_failed"
    bad_input = classify_media_error(ValueError("unsupported size"))
    assert bad_input.code == "media.invalid_input"


def test_details_carry_no_provider_body():
    info = classify_media_error(_HttpError(500, "secret provider body"), provider="p", model="m")
    assert "secret provider body" not in str(info.details)
    assert info.details.get("provider") == "p"
    assert info.details.get("http_status") == 500
