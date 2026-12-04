"""Phase 1 回归：Sandbox Provider 协议、配额护栏与 fail-closed。

覆盖：建会话、带超时跑脚本、大日志头尾截断、路径穿越拒绝、产物扩展名/大小
校验、宿主机 env 不注入、远端 Worker 离线 fail-closed、Docker adapter 默认关、
主端 REMOTE_BLOCKED 封锁不因沙盒放开。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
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
    result = await provider.exec_command(
        session_id,
        f"{sys.executable} -c \"import pathlib; print(pathlib.Path('notes/result.txt').read_text(), end='')\"",
    )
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
    slow = await provider.exec_command(
        session_id, f"{sys.executable} -c \"import time; time.sleep(10)\"", timeout_s=1)
    assert slow.timed_out is True
    big = await provider.exec_command(
        session_id, f"{sys.executable} -c \"print('x' * 50000)\""
    )
    assert big.truncated is True
    assert len(big.stdout) <= 12_500
    await provider.destroy_session(session_id)


async def test_host_env_never_injected(quota, monkeypatch):
    monkeypatch.setenv("PK_LEAK_SENTINEL", "host-secret-marker")
    provider = LocalTempSandboxProvider()
    session_id = await provider.create_session(quota)
    result = await provider.exec_command(
        session_id, f"{sys.executable} -c \"import os; print(os.environ)\"")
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
    # PurePosixPath 校验：POSIX 绝对路径与 Windows 盘符在任何宿主平台都必须被拒
    for bad in ("/etc/passwd", "C:/Windows/evil.txt", "C:\\Windows\\evil.txt", "d:relative.txt"):
        with pytest.raises(SandboxProviderError):
            validate_remote_path(bad)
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


# ── B1: /exec read timeout 按命令超时动态放大（修固定 30s 误杀） ─────────────

class _SlowWorkerHandler(_StubWorkerHandler):
    def do_POST(self):
        if self.path.endswith("/exec"):
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            time.sleep(2)
            return self._reply({"exit_code": 0, "stdout": "slow ok", "stderr": "", "timed_out": False})
        return super().do_POST()


@pytest.fixture
def slow_worker():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowWorkerHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()


async def test_http_exec_read_timeout_scales_with_cmd_timeout(slow_worker):
    # 基准短超时 0.5s：靠当次 timeout_s 放大后，2s 的慢命令不应被误杀
    provider = HttpWorkerProvider(slow_worker, request_timeout_s=0.5)
    result = await provider.exec_command("stubsession1234", "slow", timeout_s=5)
    assert result.stdout == "slow ok"
    # 靠构造时注入的默认 cmd_timeout_s 同样放大
    provider = HttpWorkerProvider(slow_worker, request_timeout_s=0.5, cmd_timeout_s=5)
    result = await provider.exec_command("stubsession1234", "slow")
    assert result.stdout == "slow ok"
    # 两者都没有时仍是短超时：慢命令如实报 unavailable，不假装成功
    provider = HttpWorkerProvider(slow_worker, request_timeout_s=0.5)
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.exec_command("stubsession1234", "slow")
    assert excinfo.value.code == "sandbox_worker_unavailable"


def test_build_provider_passes_config_cmd_timeout():
    provider = build_provider({"sandbox": {
        "provider": "remote_http",
        "endpoint": "https://node.example.test:8710",
        "cmd_timeout_s": 7,
    }})
    assert provider is not None
    assert provider._cmd_timeout_s == 7
