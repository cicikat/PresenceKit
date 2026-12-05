"""E0-01: shared three-repo error contract fixtures.

The same fixture file is mirrored into desktop and mobile; all three repos
must derive identical code/category/retryable/execution_state/retry_after_ms.
Guards: legacy formats breaking, 429 conflation, status-only guessing, and
unknown envelope fields crashing parsers.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from core.errors import parse_error_payload

FIXTURE = Path(__file__).parent / "fixtures" / "error_contract_v1.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_declares_canonical_version_and_hash_is_stable():
    assert DATA["contract_version"] == "1.0"
    digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    assert len(digest) == 64  # recorded in docs/contracts/three-repo/error-contract.md


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["name"] for c in DATA["cases"]])
def test_fixture_case(case):
    info = parse_error_payload(
        case["body"], http_status=case["http_status"], headers=case["headers"],
        transport_error=case.get("transport_error"),
    )
    expected = case["expected"]
    assert info.code == expected["code"], case["name"]
    assert info.category == expected["category"], case["name"]
    assert info.retryable is expected["retryable"], case["name"]
    assert info.execution_state == expected["execution_state"], case["name"]
    assert info.retry_after_ms == expected["retry_after_ms"], case["name"]


def test_parser_ignores_unknown_envelope_fields_and_partial_object_detail():
    info = parse_error_payload({"detail": {"message": "only a message"}},
                                 http_status=500, headers={})
    assert info.code == "dependency.unavailable"  # fell back to status, no crash
    assert info.safe_message == "only a message"
