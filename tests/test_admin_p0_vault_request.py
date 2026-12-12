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


@pytest.mark.parametrize("committed", [False, True])
def test_restart_on_either_side_of_commit(panel, monkeypatch, committed):
    class PowerLoss(BaseException):
        pass

    save = vault._save_store

    def stop(store):
        if committed:
            save(store)
        raise PowerLoss

    fields = pending()
    request_id = fields.pop("credential_request_id")
    with monkeypatch.context() as patch:
        patch.setattr(vault, "_save_store", stop)
        with pytest.raises(PowerLoss):
            vault.submit_request(request_id, **fields)
    vault.reset_key_cache_for_tests()
    assert count(panel) == int(committed)
    assert vault.get_request(request_id)["status"] == ("submitted" if committed else "pending")
    response = panel.post("/vault/credentials", json=dict(fields, credential_request_id=request_id))
    assert response.status_code == 200
    assert count(panel) == 1


def test_repair_after_lost_ack_then_delete_does_not_resurrect(panel, monkeypatch):
    fields = pending()
    request_id = fields["credential_request_id"]
    save = vault._save_requests

    def miss_ack(ledger):
        if any(x.get("status") == "submitted" for x in ledger["requests"]):
            raise vault.VaultError("vault_store_write_failed")
        save(ledger)

    with monkeypatch.context() as patch:
        patch.setattr(vault, "_save_requests", miss_ack)
        assert panel.post("/vault/credentials", json=fields).status_code == 200
        assert panel.post("/vault/credentials", json=fields).status_code == 200
    item = vault.get_request(request_id)
    assert item["status"] == "submitted"
    path = "/vault/credentials/" + item["submitted_credential_id"]
    assert panel.delete(path).status_code == 200
    assert panel.post("/vault/credentials", json=fields).status_code == 409
    assert vault.get_request(request_id)["status"] == "submitted"
    assert count(panel) == 0


def test_target_conflict_and_consumer_and_signal_once(panel, monkeypatch):
    calls = []
    monkeypatch.setattr(vault, "emit_request_signal", lambda req, event: calls.append(event))
    req = vault.create_request(label="Fixture", url="https://fixture.invalid/", kind="token",
                               sandbox_task_id="synthetic")
    body = dict(label="Fixture", secret_value=secrets.token_hex(16),
                credential_request_id=req["credential_request_id"])
    for edits in ({"url": "https://other.invalid/"}, {"kind": "other"}, {"label": "Other"}):
        assert panel.post("/vault/credentials", json=dict(body, **edits)).status_code == 409
    assert count(panel) == 0 and not calls
    response = panel.post("/vault/credentials", json=body)
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    assert panel.post("/vault/credentials", json=body).status_code == 200
    changed = dict(body, secret_value=secrets.token_hex(16))
    assert panel.post("/vault/credentials", json=changed).status_code == 409
    assert calls == ["submitted"]
    assert count(panel) == 1
    item = response.json()["credential"]
    assert item["url"] == req["url"] and item["kind"] == req["kind"]
    cid = item["credential_id"]
    materials = vault.build_injection([cid])
    consumed = materials["secrets"] == [body["secret_value"]]
    assert consumed
    assert panel.patch("/vault/credentials/" + cid, json={"enabled": False}).status_code == 200
    with pytest.raises(vault.VaultError, match="credential_disabled_or_missing"):
        vault.build_injection([cid])


def test_write_rejection_and_no_key_and_validation_privacy(panel, monkeypatch, sandbox):
    fields = pending()
    with monkeypatch.context() as patch:
        patch.setattr(vault, "_save_store", lambda _: (_ for _ in ()).throw(OSError()))
        assert panel.post("/vault/credentials", json=fields).status_code == 503
    with monkeypatch.context() as patch:
        patch.setattr(vault, "_fernet", lambda: (_ for _ in ()).throw(vault.VaultError("vault_key_unavailable")))
        assert panel.post("/vault/credentials", json=fields).status_code == 503
    assert count(panel) == 0
    invalid = panel.post("/vault/credentials", json=dict(fields, secret_value=[fields["secret_value"]]))
    assert invalid.status_code == 422
    audit = sandbox.auth_audit_log().read_text(encoding="utf-8")
    private = fields["secret_value"] not in invalid.text + audit
    assert private
    results = [json.loads(line) for line in audit.splitlines()]
    assert sum(row.get("result") == "failed" for row in results) >= 3
    assert not any(row.get("event") == "vault_submitted" for row in results)


def test_cancel_submit_race_has_one_winner(panel, monkeypatch):
    req = vault.create_request(label="Fixture", sandbox_task_id="synthetic")
    body = dict(label="Fixture", secret_value=secrets.token_hex(16),
                credential_request_id=req["credential_request_id"])
    calls = []
    monkeypatch.setattr(vault, "emit_request_signal", lambda req, event: calls.append(event))
    barrier = Barrier(2)

    def action(route, data):
        barrier.wait(timeout=5)
        return panel.post(route, json=data).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        cancel = pool.submit(action, f"/vault/requests/{req['credential_request_id']}/cancel", {})
        submit = pool.submit(action, "/vault/credentials", body)
        assert sorted([cancel.result(timeout=15), submit.result(timeout=15)]) == [200, 400]
    state = vault.get_request(req["credential_request_id"])["status"]
    assert calls == [state]
    assert count(panel) == int(state == "submitted")


def _separate_worker(barrier, store, ledger, request_id, fields, results):
    from unittest.mock import patch

    with patch.object(vault, "_vault_path", return_value=store), patch.object(
        vault, "_requests_path", return_value=ledger
    ):
        vault.reset_key_cache_for_tests()
        barrier.wait(timeout=30)
        item, _, created = vault.submit_request(request_id, **fields)
        results.put((item["credential_id"], created))


def test_independent_workers_share_one_binding(panel):
    import multiprocessing

    ctx = multiprocessing.get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    fields = pending()
    request_id = fields.pop("credential_request_id")
    args = (barrier, vault._vault_path(), vault._requests_path(), request_id, fields, results)
    workers = [ctx.Process(target=_separate_worker, args=args) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=60)
            assert worker.exitcode == 0
        replies = [results.get(timeout=5) for _ in workers]
        assert len({cid for cid, _ in replies}) == 1
        assert sum(created for _, created in replies) == 1
        assert count(panel) == 1
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        results.close()
