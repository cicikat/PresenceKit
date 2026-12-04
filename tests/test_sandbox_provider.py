"""Phase 1 回归：Sandbox Provider 协议、配额护栏与 fail-closed。

覆盖：建会话、带超时跑脚本、大日志头尾截断、路径穿越拒绝、产物扩展名/大小
校验、宿主机 env 不注入、远端 Worker 离线 fail-closed、Docker adapter 默认关、
主端 REMOTE_BLOCKED 封锁不因沙盒放开。
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.agent_runtime.sandbox_contracts import SandboxQuota
from core.agent_runtime.sandbox_provider import (
    HttpWorkerProvider,
    LocalTempSandboxProvider,
    SandboxProviderError,
    build_provider,
    truncate_head_tail,
    validate_remote_path,
)


@pytest.fixture
def quota():
    return SandboxQuota(cmd_timeout_s=5, max_artifact_bytes=1024)


async def test_local_stub_session_exec_and_files(quota):
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    await provider.write_file(session_id, "notes/result.txt", "hello sandbox")
    result = await provider.exec_command(session_id, "cat notes/result.txt")
    assert result.exit_code == 0
    assert "hello sandbox" in result.stdout
    assert await provider.read_file(session_id, "notes/result.txt") == "hello sandbox"
    entries = await provider.list_files(session_id, "notes")
    assert entries and entries[0]["name"] == "result.txt"
    await provider.destroy_session(session_id)
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.exec_command(session_id, "true")
    assert excinfo.value.code == "sandbox_session_not_found"


async def test_local_stub_timeout_and_truncation(quota):
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    slow = await provider.exec_command(session_id, "sleep 10", timeout_s=1)
    assert slow.timed_out is True
    big = await provider.exec_command(
        session_id, "python3 -c \"print('x' * 50000)\" || head -c 50000 /dev/zero | tr '\\0' 'x'"
    )
    assert big.truncated is True
    assert len(big.stdout) <= 12_500
    await provider.destroy_session(session_id)


async def test_host_env_never_injected(quota, monkeypatch):
    monkeypatch.setenv("PK_LEAK_SENTINEL", "host-secret-marker")
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    result = await provider.exec_command(session_id, "env")
    assert "host-secret-marker" not in result.stdout
    assert "PK_LEAK_SENTINEL" not in result.stdout
    await provider.destroy_session(session_id)


async def test_path_traversal_rejected(quota):
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    for bad in ("../escape.txt", "/etc/passwd", "a/../../b", ""):
        with pytest.raises(SandboxProviderError):
            await provider.write_file(session_id, bad, "x")
    with pytest.raises(SandboxProviderError):
        validate_remote_path("..\\windows\\escape")
    await provider.destroy_session(session_id)


async def test_artifact_pull_validation(quota):
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    await provider.write_file(session_id, "out/report.md", "# report")
    name, payload = await provider.pull_artifact(session_id, "out/report.md", quota)
    assert name == "out/report.md"
    assert payload == b"# report"
    await provider.write_file(session_id, "out/payload.exe", "MZ")
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.pull_artifact(session_id, "out/payload.exe", quota)
    assert excinfo.value.code == "sandbox_artifact_extension_forbidden"
    await provider.write_file(session_id, "out/big.txt", "y" * 2048)
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.pull_artifact(session_id, "out/big.txt", quota)
    assert excinfo.value.code == "sandbox_artifact_too_large"
    await provider.destroy_session(session_id)


def test_truncate_head_tail_keeps_both_ends():
    text = "A" * 100 + "B" * 100
    out, truncated = truncate_head_tail(text, limit=50)
    assert truncated is True
    assert out.startswith("A")
    assert out.endswith("B")
    assert len(out) < 100


async def test_http_worker_offline_fail_closed():
    provider = HttpWorkerProvider("http://127.0.0.1:1", request_timeout_s=2.0)
    assert await provider.healthcheck() is False
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    assert excinfo.value.code == "sandbox_worker_unavailable"


class _StubWorkerHandler(BaseHTTPRequestHandler):
    seen_auth = ""

    def log_message(self, *args):
        pass

    def _reply(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).seen_auth = self.headers.get("Authorization", "")
        if self.path == "/healthz":
            return self._reply({"ok": True})
        return self._reply({"content_b64": "aGVsbG8="})

    def do_POST(self):
        type(self).seen_auth = self.headers.get("Authorization", "")
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/v1/sessions":
            return self._reply({"session_id": "stubsession1234"})
        return self._reply({"exit_code": 0, "stdout": "ran ok", "stderr": "", "timed_out": False})

    def do_DELETE(self):
        return self._reply({"ok": True})


async def test_http_worker_protocol_roundtrip():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubWorkerHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        provider = HttpWorkerProvider(endpoint, api_key="unit-test-key")
        assert await provider.healthcheck() is True
        session_id = await provider.create_session(SandboxQuota())
        assert session_id == "stubsession1234"
        result = await provider.exec_command(session_id, "echo hi")
        assert result.stdout == "ran ok"
        assert await provider.read_file(session_id, "a.txt") == "hello"
        assert _StubWorkerHandler.seen_auth == "Bearer unit-test-key"
        await provider.destroy_session(session_id)
    finally:
        server.shutdown()


def test_build_provider_fail_closed_defaults():
    assert build_provider({}) is None
    assert build_provider({"sandbox": {"provider": "remote_http"}}) is None
    assert build_provider({"sandbox": {"provider": "local_docker"}}) is None
    provider = build_provider(
        {"sandbox": {"provider": "remote_http", "endpoint": "https://node.example.test:8710"}}
    )
    assert provider is not None and provider.kind == "remote_http"


def test_remote_blocked_tools_unchanged_for_sandbox():
    from core.deployment_capabilities import REMOTE_BLOCKED_TOOLS

    assert "process_run" in REMOTE_BLOCKED_TOOLS
    assert "workspace_read" in REMOTE_BLOCKED_TOOLS
    assert "start_sandbox_task" not in REMOTE_BLOCKED_TOOLS
    assert "get_sandbox_task" not in REMOTE_BLOCKED_TOOLS
    assert "cancel_sandbox_task" not in REMOTE_BLOCKED_TOOLS
