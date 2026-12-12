"""Card 03: only synthetic vault records, under the per-test installation."""
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from core import credential_vault as vault


@pytest.fixture
def panel(sandbox, monkeypatch):
    from admin.admin_server import app

    admin_key = secrets.token_hex(32)
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: admin_key)
    monkeypatch.setenv("PRESENCEKIT_VAULT_KEY", secrets.token_hex(32))
    vault.reset_key_cache_for_tests()
    try:
        with TestClient(app, raise_server_exceptions=False) as api:
            api.headers["Authorization"] = "Bearer " + admin_key
            yield api
    finally:
        vault.reset_key_cache_for_tests()


def pending():
    req = vault.create_request(label="Fixture")
    return {"label": "Fixture", "secret_value": secrets.token_hex(16),
            "credential_request_id": req["credential_request_id"]}


def count(panel):
    response = panel.get("/vault/credentials")
    assert response.status_code == 200
    return len(response.json()["credentials"])


@pytest.mark.parametrize("state", ["cancelled", "expired", "not_found"])
def test_failed_request_adds_nothing(panel, monkeypatch, state):
    with monkeypatch.context() as patch:
        if state == "expired":
            patch.setattr(vault, "REQUEST_TTL_S", -1)
        body = pending()
    request_id = body["credential_request_id"]
    if state == "cancelled":
        assert panel.post(f"/vault/requests/{request_id}/cancel").status_code == 200
    if state == "not_found":
        body["credential_request_id"] = "missing-fixture"
    else:
        assert vault.get_request(request_id)["status"] == state
    response = panel.post("/vault/credentials", json=body)
    assert 400 <= response.status_code < 500
    assert count(panel) == 0


def test_interrupted_binding_leaves_no_orphan_and_can_retry(panel, monkeypatch):
    body = pending()
    target = vault._requests_path()
    write = vault.safe_write_json

    def unavailable(path, *args, **kwargs):
        return False if path == target else write(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(vault, "safe_write_json", unavailable)
        response = panel.post("/vault/credentials", json=body)
    assert response.status_code >= 400
    assert vault.get_request(body["credential_request_id"])["status"] == "pending"
    assert count(panel) == 0
    assert panel.post("/vault/credentials", json=body).status_code == 200
    assert count(panel) == 1


@pytest.mark.parametrize("concurrent", [False, True], ids=["lost_response_retry", "parallel_submit"])
def test_submission_has_one_stable_binding(panel, concurrent):
    body = pending()
    start = Barrier(2)

    def submit():
        if concurrent:
            start.wait(timeout=5)
        return panel.post("/vault/credentials", json=body)

    if concurrent:
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = [job.result(timeout=15) for job in [pool.submit(submit), pool.submit(submit)]]
    else:
        replies = [submit(), submit()]
    state = vault.get_request(body["credential_request_id"])
    assert state["status"] == "submitted"
    assert count(panel) == 1
    for reply in replies:
        assert reply.status_code == 200
        assert reply.json()["credential"]["credential_id"] == state["submitted_credential_id"]


def test_listing_does_not_decrypt_and_reports_presence_only(panel, monkeypatch):
    body = pending()
    assert panel.post("/vault/credentials", json=body).status_code == 200
    with monkeypatch.context() as patch:
        def reject(*args, **kwargs):
            raise AssertionError("list attempted to read plaintext")
        patch.setattr(vault, "reveal_secret", reject)
        response = panel.get("/vault/credentials")
    assert response.status_code == 200
    item = response.json()["credentials"][0]
    safe_fields = all(not str(item.get(field) or "").strip("•") for field in ("secret_preview", "secret_value"))
    assert safe_fields


def test_vault_write_and_reveal_audits_contain_no_secret(panel, sandbox):
    body = pending()
    created = panel.post("/vault/credentials", json=body)
    assert created.status_code == 200
    credential = created.json()["credential"]["credential_id"]
    assert panel.post(f"/vault/credentials/{credential}/reveal").status_code == 200
    text = sandbox.auth_audit_log().read_text(encoding="utf-8")
    scrubbed = body["secret_value"] not in text
    assert scrubbed
    events = [json.loads(line) for line in text.splitlines()]
    actions = {x["event"] for x in events if x.get("credential_id") == credential}
    assert "vault_revealed" in actions
    assert actions - {"vault_revealed"}
