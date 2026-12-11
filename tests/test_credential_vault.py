"""PR-3 回归：Credential Vault 加密保险箱 + 沙盒密文注入 + 动态脱敏。

覆盖工单 §1.1 / §4.1 安全红线：加密持久化（落盘无明文）、无有效密钥
fail-closed、list_vault_credentials 工具零明文、停用/不存在凭据注入被拒、
沙盒 stdout/read_file/审计/summary 动态 [REDACTED]、REST 登录校验/掩码/
reveal 审计无明文/请求单提交闭环/取消。全程只用假凭据。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import credential_vault
from core.agent_runtime import sandbox_store, sandbox_tasks
from core.agent_runtime.models import TaskPrincipal
from core.agent_runtime.sandbox_provider import LocalTempSandboxProvider

FAKE_SECRET = "fake-secret-123"
UID = "vault-owner"
CHAR = "vault-character"
PRINCIPAL = TaskPrincipal.reality(UID, CHAR)
VALID_SECRET = "unit-test-legacy-secret"


@pytest.fixture(autouse=True)
def _vault_key(monkeypatch):
    monkeypatch.setenv("PRESENCEKIT_VAULT_KEY", "test-vault-passphrase-0123456789")
    credential_vault.reset_key_cache_for_tests()
    yield
    credential_vault.reset_key_cache_for_tests()


def _create(sandbox, **overrides):
    fields = {
        "label": "GitHub 主账号",
        "secret_value": FAKE_SECRET,
        "kind": "password",
        "site_name": "GitHub",
        "url": "https://github.com",
        "username": "octocat",
    }
    fields.update(overrides)
    return credential_vault.create_credential(**fields)


# ── 加密持久化 ──────────────────────────────────────────────────────────────

def test_encrypted_persistence_roundtrip(sandbox):
    meta = _create(sandbox)
    raw = sandbox.credential_vault_file().read_bytes()
    assert FAKE_SECRET.encode() not in raw
    assert credential_vault.reveal_secret(meta["credential_id"]) == FAKE_SECRET
    stored = json.loads(raw.decode("utf-8"))
    item = stored["credentials"][0]
    assert "secret_value" not in item
    assert item["secret_ciphertext"] != FAKE_SECRET


def test_metadata_list_has_no_secret_material(sandbox):
    _create(sandbox)
    listing = credential_vault.list_credentials()
    assert listing[0]["credential_id"]
    assert set(listing[0]) == {
        "credential_id", "label", "kind", "site_name", "url", "username",
        "notes", "enabled",
    }
    blob = json.dumps(listing, ensure_ascii=False)
    assert FAKE_SECRET not in blob
    stored = json.loads(sandbox.credential_vault_file().read_text(encoding="utf-8"))
    assert stored["credentials"][0]["secret_ciphertext"] not in blob


def test_update_and_delete(sandbox):
    meta = _create(sandbox)
    updated = credential_vault.update_credential(
        meta["credential_id"], enabled=False, secret_value="fake-secret-456")
    assert updated["enabled"] is False
    assert credential_vault.reveal_secret(meta["credential_id"]) == "fake-secret-456"
    assert credential_vault.delete_credential(meta["credential_id"]) is True
    assert credential_vault.list_credentials() == []


# ── 无有效密钥 fail-closed ──────────────────────────────────────────────────

def test_no_valid_key_fails_closed(sandbox, monkeypatch):
    monkeypatch.delenv("PRESENCEKIT_VAULT_KEY", raising=False)

    def _no_seed():
        raise credential_vault.VaultError("vault_key_unavailable")

    monkeypatch.setattr(credential_vault, "_seed_material", _no_seed)
    monkeypatch.setattr(credential_vault, "_admin_secret_material", lambda: "")
    credential_vault.reset_key_cache_for_tests()
    with pytest.raises(credential_vault.VaultError) as excinfo:
        _create(sandbox)
    assert excinfo.value.code == "vault_key_unavailable"
    # 拒绝保存时绝不退化为明文落盘
    assert not sandbox.credential_vault_file().exists()


def test_admin_secret_derivation_when_configured(sandbox, monkeypatch):
    monkeypatch.delenv("PRESENCEKIT_VAULT_KEY", raising=False)
    monkeypatch.setattr(
        credential_vault, "_seed_material",
        lambda: (_ for _ in ()).throw(credential_vault.VaultError("vault_key_unavailable")),
    )
    monkeypatch.setattr(
        credential_vault, "_admin_secret_material", lambda: "admin-secret:configured-secret-1")
    credential_vault.reset_key_cache_for_tests()
    meta = _create(sandbox)
    assert credential_vault.reveal_secret(meta["credential_id"]) == FAKE_SECRET
    assert credential_vault.key_source() == "admin_secret"


# ── 角色工具：零明文 + 请求单 ───────────────────────────────────────────────

async def test_list_vault_credentials_tool_zero_plaintext(sandbox):
    _create(sandbox)
    from core.tools.files_agents_definitions import _list_vault_credentials_wrapper

    out = await _list_vault_credentials_wrapper(
        user_id=UID, char_id=CHAR, origin="tool")
    assert FAKE_SECRET not in out
    stored = json.loads(sandbox.credential_vault_file().read_text(encoding="utf-8"))
    assert stored["credentials"][0]["secret_ciphertext"] not in out
    payload = json.loads(out)
    assert payload["status"] == "ok"
    assert payload["credentials"][0]["site_name"] == "GitHub"


async def test_request_credential_input_tool_creates_pending_request(sandbox):
    from core.tools.files_agents_definitions import _request_credential_input_wrapper

    out = await _request_credential_input_wrapper(
        "某站登录", url="https://example.test/login", username="octocat",
        user_id=UID, char_id=CHAR, origin="tool")
    payload = json.loads(out)
    assert payload["status"] == "waiting_owner_input"
    assert "已弹出填写窗口等待主人提交" in payload["message"]
    pending = credential_vault.list_pending_requests()
    assert [item["credential_request_id"] for item in pending] == [
        payload["credential_request_id"]]
    assert pending[0]["url"] == "https://example.test/login"
    assert FAKE_SECRET not in out


def test_vault_tools_share_credential_discovery_entry(sandbox):
    from core.tool_runtime.registry import _TOOL_REGISTRY

    for name in ("list_vault_credentials", "request_credential_input"):
        entry = _TOOL_REGISTRY[name]
        assert entry["discovery_group"] == "credential_vault"
        assert not entry.get("loop_direct")
        assert entry["examples"] and entry["keywords"]
    start_entry = _TOOL_REGISTRY["start_sandbox_task"]
    assert "credential_ids" in start_entry["parameters"]["properties"]


# ── 沙盒注入 + 动态脱敏 ─────────────────────────────────────────────────────

def _turn(*calls):
    return SimpleNamespace(content="", tool_calls=list(calls), assistant_message=None)


def _call(call_id, name, **arguments):
    return {"id": call_id, "name": name, "arguments": arguments}


class _LLM:
    def __init__(self, turns):
        self._turns = list(turns)
        self.seen: list[dict] = []

    async def __call__(self, messages, tools, *, call_category="chat"):
        self.seen.extend(dict(m) for m in messages)
        if self._turns:
            return self._turns.pop(0)
        return SimpleNamespace(content="done", tool_calls=[], assistant_message=None)


def _enable_sandbox(monkeypatch):
    cfg = {"sandbox": {
        "enabled": True,
        "provider": "remote_http",
        "endpoint": "https://node.example.test:8710",
        "cmd_timeout_s": 5,
        "task_ttl_s": 600,
        "max_steps": 10,
    }}
    monkeypatch.setattr("core.config_loader.get_config", lambda: cfg)
    return cfg


@pytest.fixture()
def _provider():
    provider = LocalTempSandboxProvider()
    sandbox_tasks.set_provider_override(provider)
    yield provider
    sandbox_tasks.set_provider_override(None)
    sandbox_tasks.set_chat_turn_override(None)


async def _wait_terminal(task_id: str, timeout=10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        view = sandbox_tasks.get_sandbox_task(PRINCIPAL, task_id, collect_artifacts=False)
        if view["status"] in {"completed", "failed", "cancelled", "timeout", "outcome_unknown"}:
            return view
        await asyncio.sleep(0.05)
    raise AssertionError("sandbox task did not reach a terminal state")


async def test_disabled_or_missing_credential_rejected(sandbox, monkeypatch, _provider):
    _enable_sandbox(monkeypatch)
    disabled = _create(sandbox, enabled=False)
    for ids in ([disabled["credential_id"]], ["cred_missing000"]):
        with pytest.raises(sandbox_tasks.SandboxTaskError) as excinfo:
            await sandbox_tasks.start_sandbox_task(
                PRINCIPAL, goal="needs login", request_id=f"req-vault-{ids[0]}",
                credential_ids=ids)
        assert excinfo.value.code == "credential_disabled_or_missing"


async def test_injection_and_dynamic_redaction(sandbox, monkeypatch, _provider):
    _enable_sandbox(monkeypatch)
    meta = _create(sandbox)
    llm = _LLM([
        _turn(_call("c1", "sandbox_bash", command="echo $PK_CRED_GITHUB")),
        _turn(_call("c2", "sandbox_bash", command="printf 'fake-secret-123' > leak.txt")),
        _turn(_call("c3", "sandbox_read_file", path="leak.txt")),
        # 最终 content 直接充当 summary：验证 _finish 的 summary 出口脱敏。
        SimpleNamespace(content="login token fake-secret-123 verified",
                        tool_calls=[], assistant_message=None),
    ])
    sandbox_tasks.set_chat_turn_override(llm)
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="verify the stored login works",
        request_id="req-vault-inject-1", credential_ids=[meta["credential_id"]])
    view = await _wait_terminal(receipt["task_id"])
    assert view["status"] == "completed"
    # summary 出口被动态脱敏
    assert FAKE_SECRET not in view["summary"]
    assert "[REDACTED]" in view["summary"]
    # sandbox_store 落盘（审计 + 结果）无明文
    record_path = sandbox_store.task_record_path(UID, CHAR, receipt["task_id"])
    assert FAKE_SECRET.encode() not in record_path.read_bytes()
    # 系统发给子代理 LLM 的消息（system/user/tool）全程只见句柄名，不见明文
    seen_blob = json.dumps(
        [m for m in llm.seen if m.get("role") in {"system", "user", "tool"}],
        ensure_ascii=False)
    assert FAKE_SECRET not in seen_blob
    assert "$PK_CRED_GITHUB" in seen_blob
    assert "https://github.com" in seen_blob


async def test_reply_with_credential_ids_injects_and_redacts(sandbox, monkeypatch, _provider):
    _enable_sandbox(monkeypatch)
    meta = _create(sandbox)
    llm = _LLM([
        _turn(_call("c1", "sandbox_ask_supervisor",
                    question="I need the site credential.", need_credential=True)),
        _turn(_call("c2", "sandbox_bash", command="echo $PK_CRED_GITHUB")),
        SimpleNamespace(content="used fake-secret-123 to log in",
                        tool_calls=[], assistant_message=None),
    ])
    sandbox_tasks.set_chat_turn_override(llm)
    receipt = await sandbox_tasks.start_sandbox_task(
        PRINCIPAL, goal="log in and check", request_id="req-vault-reply-1")
    deadline = asyncio.get_running_loop().time() + 10.0
    while asyncio.get_running_loop().time() < deadline:
        view = sandbox_tasks.get_sandbox_task(
            PRINCIPAL, receipt["task_id"], collect_artifacts=False)
        if view["status"] == "waiting_input":
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("task did not park in waiting_input")
    result = await sandbox_tasks.reply_sandbox_task(
        PRINCIPAL, receipt["task_id"], reply_text="use the stored credential",
        credential_ids=[meta["credential_id"]])
    assert result["status"] == "running"
    view = await _wait_terminal(receipt["task_id"])
    assert view["status"] == "completed"
    assert FAKE_SECRET not in view["summary"]
    record_path = sandbox_store.task_record_path(UID, CHAR, receipt["task_id"])
    assert FAKE_SECRET.encode() not in record_path.read_bytes()
    seen_blob = json.dumps(
        [m for m in llm.seen if m.get("role") in {"system", "user", "tool"}],
        ensure_ascii=False)
    assert FAKE_SECRET not in seen_blob
    assert "$PK_CRED_GITHUB" in seen_blob


# ── REST API ────────────────────────────────────────────────────────────────

@pytest.fixture()
def rest_client(sandbox, monkeypatch):
    import admin.auth

    admin.auth.reset_rate_limit_state_for_test()
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: VALID_SECRET)
    from admin.routers import vault

    app = FastAPI()
    app.include_router(vault.router)
    return TestClient(app)


_AUTH = {"Authorization": f"Bearer {VALID_SECRET}"}


def test_rest_requires_login(rest_client):
    assert rest_client.get("/vault/credentials").status_code == 401
    assert rest_client.get(
        "/vault/credentials", headers={"Authorization": "Bearer wrong"}
    ).status_code == 401


def test_rest_list_masks_secret(rest_client, sandbox):
    _create(sandbox)
    resp = rest_client.get("/vault/credentials", headers=_AUTH)
    assert resp.status_code == 200
    assert FAKE_SECRET not in resp.text
    item = resp.json()["credentials"][0]
    assert item["secret_value"] == "••••••••"
    assert item["username"] == "octocat"


def test_rest_reveal_writes_metadata_only_audit(rest_client, sandbox):
    meta = _create(sandbox)
    resp = rest_client.post(
        f"/vault/credentials/{meta['credential_id']}/reveal", headers=_AUTH)
    assert resp.status_code == 200
    assert resp.json()["secret_value"] == FAKE_SECRET
    audit_text = sandbox.auth_audit_log().read_text(encoding="utf-8")
    assert "vault_revealed" in audit_text
    assert FAKE_SECRET not in audit_text


def test_rest_submit_via_request_id_closes_loop(rest_client, sandbox):
    request = credential_vault.create_request(
        label="GitHub 主账号", url="https://github.com", username="octocat")
    resp = rest_client.post("/vault/credentials", headers=_AUTH, json={
        "label": "GitHub 主账号",
        "secret_value": FAKE_SECRET,
        "credential_request_id": request["credential_request_id"],
        "enabled": True,
    })
    assert resp.status_code == 200
    assert resp.json()["credential_request"]["status"] == "submitted"
    submitted = credential_vault.get_request(request["credential_request_id"])
    assert submitted["status"] == "submitted"
    assert submitted["submitted_credential_id"] == resp.json()["credential"]["credential_id"]
    assert credential_vault.list_pending_requests() == []


def test_rest_patch_delete_and_cancel(rest_client, sandbox):
    meta = _create(sandbox)
    resp = rest_client.patch(
        f"/vault/credentials/{meta['credential_id']}", headers=_AUTH,
        json={"enabled": False, "notes": "rotated"})
    assert resp.status_code == 200
    assert resp.json()["credential"]["enabled"] is False
    assert resp.json()["credential"]["notes"] == "rotated"

    request = credential_vault.create_request(label="临时请求")
    resp = rest_client.post(
        f"/vault/requests/{request['credential_request_id']}/cancel", headers=_AUTH)
    assert resp.status_code == 200
    assert resp.json()["request"]["status"] == "cancelled"

    resp = rest_client.delete(
        f"/vault/credentials/{meta['credential_id']}", headers=_AUTH)
    assert resp.status_code == 200
    assert credential_vault.list_credentials() == []
