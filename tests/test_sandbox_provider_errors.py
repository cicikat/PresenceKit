"""E0-04: Sandbox Provider/Worker error diagnosis hardening.

Guards: transport faults collapsed into one code with no diagnosis, HTTP
status lost, malformed JSON treated as success, missing exit_code treated
as exit 0, dispatched commands whose connection drops being marked as
safely retryable, and error details leaking endpoint/token.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.agent_runtime.sandbox_contracts import SandboxQuota
from core.agent_runtime.sandbox_provider import HttpWorkerProvider, SandboxProviderError

API_KEY = "<redacted>"


class _Handler(BaseHTTPRequestHandler):
    mode = "ok"

    def log_message(self, *args):
        pass

    def _send(self, status, body: bytes, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        self._send(status, json.dumps(payload).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        mode = type(self).mode
        if mode == "http401":
            return self._json(401, {"error_code": "sandbox_worker_auth"})
        if mode == "http403":
            return self._json(403, {})
        if mode == "http429":
            return self._json(429, {"error_code": "worker_busy"})
        if mode == "http500":
            return self._json(500, {})
        if mode == "malformed":
            return self._send(200, b"{not json")
        if mode == "missing_exit_code":
            return self._json(200, {"stdout": "ran", "stderr": "", "timed_out": False})
        if mode == "bad_exit_code":
            return self._json(200, {"exit_code": "zero", "stdout": "", "stderr": ""})
        if mode == "bad_session":
            return self._json(200, {"session_id": "x"})
        if mode == "bad_entries":
            return self._json(200, {"entries": "not-a-list"})
        if mode == "bad_b64":
            return self._json(200, {"content_b64": "!!!not-base64!!!"})
        if self.path == "/v1/sessions":
            return self._json(200, {"session_id": "stubsession1234"})
        return self._json(200, {"exit_code": 3, "stdout": "out", "stderr": "err", "timed_out": False})

    do_GET = do_POST
    do_PUT = do_POST
    do_DELETE = do_POST


@pytest.fixture
def worker():
    servers = []

    def make(mode):
        handler = type(f"H_{mode}", (_Handler,), {"mode": mode})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield make
    for server in servers:
        server.shutdown()


def _provider(endpoint):
    return HttpWorkerProvider(endpoint, api_key=API_KEY, request_timeout_s=3.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,status,category", [
    ("http401", 401, "authentication"),
    ("http403", 403, "authorization"),
    ("http429", 429, "rate_limit"),
    ("http500", 500, "dependency"),
])
async def test_http_status_and_category_preserved(worker, mode, status, category):
    provider = _provider(worker(mode))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    err = excinfo.value
    assert err.http_status == status
    info = err.to_error_info(operation="create_session")
    assert info.category == category
    assert info.details["http_status"] == status


@pytest.mark.asyncio
async def test_http_error_detail_never_leaks_endpoint_or_token(worker):
    endpoint = worker("http500")
    provider = _provider(endpoint)
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    detail = excinfo.value.error_detail
    assert API_KEY not in detail
    assert endpoint not in detail
    assert "Authorization" not in detail


@pytest.mark.asyncio
async def test_malformed_json_is_protocol_error_not_success(worker):
    provider = _provider(worker("malformed"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_missing_exit_code_fails_closed_not_zero(worker):
    provider = _provider(worker("missing_exit_code"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.exec_command("stubsession1234", "echo hi")
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_non_integer_exit_code_fails_closed(worker):
    provider = _provider(worker("bad_exit_code"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.exec_command("stubsession1234", "echo hi")
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_invalid_session_id_is_protocol_error(worker):
    provider = _provider(worker("bad_session"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_non_list_entries_is_protocol_error(worker):
    provider = _provider(worker("bad_entries"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.list_files("stubsession1234", "")
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_invalid_base64_payload_is_protocol_error(worker):
    provider = _provider(worker("bad_b64"))
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.read_file("stubsession1234", "a.txt")
    assert excinfo.value.code == "sandbox_protocol_invalid"


@pytest.mark.asyncio
async def test_connection_refused_is_worker_unavailable_not_started():
    provider = _provider("http://127.0.0.1:1")
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.create_session(SandboxQuota())
    err = excinfo.value
    assert err.code == "sandbox_worker_unavailable"
    assert err.execution_state == "not_started"
    # httpx hides the OS errno behind "All connection attempts failed", so
    # the transport code is the connection family, not a guessed "refused".
    assert err.transport_code in {"network.connection_refused", "network.connection_failed"}


@pytest.mark.asyncio
async def test_dispatched_exec_connection_drop_is_outcome_unknown():
    provider = _provider("http://127.0.0.1:1")
    with pytest.raises(SandboxProviderError) as excinfo:
        await provider.exec_command("stubsession1234", "echo hi")
    err = excinfo.value
    assert err.execution_state == "outcome_unknown"
    info = err.to_error_info(operation="exec_command")
    assert info.execution_state == "outcome_unknown"
    assert info.retryable is False
