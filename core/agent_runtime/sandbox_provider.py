"""Cloud sandbox provider: session/exec/file/artifact protocol to a Worker.

The Worker runs on an independent node (any plain Linux VPS; Docker on that
host enforces CPU/memory/PID/disk quota and destroy semantics).  No cloud
vendor API or metadata service is involved anywhere in this protocol.

Security invariants:
- The main process never sends its config, secrets, cookies, environment or
  data/ directory into the sandbox; only the bounded task request crosses.
- Unconfigured or unreachable Worker is fail-closed: callers get a
  SandboxProviderError with a stable code, never an unhandled exception.
- Command output returned towards the LLM is head/tail truncated; pulled
  artifacts are extension/size/path validated before they land on the host.
"""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from core.agent_runtime.sandbox_contracts import SandboxQuota

MAX_OUTPUT_CHARS = 12_000
MAX_FILE_CHARS = 2_000_000
_SESSION_ID_LEN = 32


class SandboxProviderError(RuntimeError):
    """Provider failure with structured diagnosis (E0-04).

    ``code`` keeps the legacy stable sandbox_* token consumers rely on.
    Extra fields carry the unified diagnosis without leaking internals:
    ``http_status``, ``transport_code`` (normalized transport fault),
    ``execution_state`` and a redacted, truncated ``error_detail`` that
    never contains the endpoint, credentials or headers.
    """

    def __init__(self, code: str, *, http_status: int | None = None,
                 transport_code: str = "", execution_state: str | None = None,
                 retryable: bool | None = None, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.transport_code = transport_code
        self.execution_state = execution_state
        self.retryable = retryable
        self._detail = detail

    @property
    def error_detail(self) -> str:
        from core.errors.redaction import redact_text
        parts = [self.code]
        if self.http_status is not None:
            parts.append(f"http_status={self.http_status}")
        if self.transport_code:
            parts.append(f"transport={self.transport_code}")
        if self.execution_state:
            parts.append(f"state={self.execution_state}")
        if self._detail:
            parts.append(redact_text(self._detail))
        return " ".join(parts)[:400]

    def to_error_info(self, *, operation: str = ""):
        """Project onto the unified error model (core.errors)."""
        from core.errors import normalize_error
        from core.errors.normalize import HttpStatusError
        if self.http_status is not None:
            info = normalize_error(
                HttpStatusError(self.http_status, code_hint=self.code),
                source="sandbox_provider", operation=operation or "request")
        else:
            info = normalize_error(
                ConnectionError(self.transport_code or self.code),
                source="sandbox_provider", operation=operation or "request")
            # Transport projection: the worker-level semantics win over the
            # generic network mapping.
            from core.errors.model import ErrorInfo
            state = self.execution_state or "not_started"
            info = ErrorInfo(
                code="sandbox.worker_unavailable", category="dependency",
                severity="error", source="sandbox_provider",
                operation=operation or "request",
                safe_message="沙盒暂时无法连接",
                retryable=(state == "not_started") if self.retryable is None else self.retryable,
                execution_state=state,
                details={"transport_code": self.transport_code} if self.transport_code else {},
            )
        if self.execution_state:
            object.__setattr__(info, "execution_state", self.execution_state)
            if self.execution_state == "outcome_unknown":
                object.__setattr__(info, "retryable", False)
        return info


@dataclass
class ExecResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    truncated: bool = False
    duration_s: float = 0.0


def truncate_head_tail(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    """Keep head 60% + tail 40% so both the start and the failure tail survive."""
    if len(text) <= limit:
        return text, False
    head = max(1, int(limit * 0.6))
    tail = max(1, limit - head)
    return text[:head] + "\n...[truncated]...\n" + text[-tail:], True


def validate_remote_path(path: str) -> str:
    """Normalize a sandbox-relative path; reject traversal and absolutes.

    PurePosixPath on purpose: host-platform Path("/etc/passwd").is_absolute()
    is False on Windows, which would let POSIX absolutes slip through.
    """
    text = str(path or "").strip().replace("\\", "/")
    pure = PurePosixPath(text)
    drive = bool(pure.parts) and ":" in pure.parts[0]
    if (not text or len(text) > 1024 or text.startswith("/")
            or pure.is_absolute() or drive or ".." in pure.parts):
        raise SandboxProviderError("sandbox_path_forbidden")
    return "/".join(part for part in pure.parts if part not in {"", "."})


def validate_artifact_pull(name: str, size: int, quota: SandboxQuota) -> str:
    """Validate one artifact before it is pulled back to the main process."""
    from core.tools.chat_artifacts import ALLOWED_EXTENSIONS, IMAGE_EXTENSIONS

    rel = validate_remote_path(name)
    suffix = Path(rel).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS and suffix not in IMAGE_EXTENSIONS:
        raise SandboxProviderError("sandbox_artifact_extension_forbidden")
    if size < 0 or size > quota.max_artifact_bytes:
        raise SandboxProviderError("sandbox_artifact_too_large")
    return rel


class SandboxProvider:
    """Async provider interface implemented by every sandbox backend."""

    kind = "base"

    async def create_session(self, quota: SandboxQuota) -> str:
        raise NotImplementedError

    async def set_session_env(self, session_id: str, env: dict[str, str]) -> None:
        """Inject one-shot env vars into an existing session (PR-3 Vault).

        Fail-closed by default: a provider that cannot inject must refuse
        rather than silently dropping credentials the task depends on.
        Values are session-scoped only — never persisted by the provider.
        """
        raise SandboxProviderError("sandbox_credential_injection_unsupported")

    async def exec_command(self, session_id: str, command: str, *, timeout_s: int | None = None) -> ExecResult:
        raise NotImplementedError

    async def read_file(self, session_id: str, path: str) -> str:
        raise NotImplementedError

    async def write_file(self, session_id: str, path: str, content: str) -> None:
        raise NotImplementedError

    async def list_files(self, session_id: str, path: str = "") -> list[dict[str, Any]]:
        raise NotImplementedError

    async def pull_artifact(self, session_id: str, remote_path: str, quota: SandboxQuota) -> tuple[str, bytes]:
        raise NotImplementedError

    async def destroy_session(self, session_id: str) -> None:
        raise NotImplementedError

    async def healthcheck(self) -> bool:
        raise NotImplementedError


def _scrubbed_env(workdir: Path) -> dict[str, str]:
    """Minimal environment for sandbox processes: no host secrets leak in."""
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(workdir),
        "LANG": "C.UTF-8",
        "TERM": "dumb",
    }


class LocalTempSandboxProvider(SandboxProvider):
    """Local stub provider: a temp workspace + scrubbed subprocess shell.

    Used for development, CI and as the test double for the remote protocol.
    It enforces command timeout and output truncation, but only the remote
    Worker (or the Docker adapter) enforces hard container quota.
    """

    kind = "local_temp"

    def __init__(self) -> None:
        self._sessions: dict[str, dict[str, Any]] = {}

    def _root(self, session_id: str) -> Path:
        session = self._sessions.get(session_id)
        if session is None:
            raise SandboxProviderError("sandbox_session_not_found")
        session["last_used"] = time.time()
        return session["root"]

    async def create_session(self, quota: SandboxQuota) -> str:
        session_id = uuid.uuid4().hex
        root = Path(tempfile.mkdtemp(prefix="pk-sandbox-"))
        self._sessions[session_id] = {"root": root, "quota": quota, "last_used": time.time()}
        return session_id

    async def set_session_env(self, session_id: str, env: dict[str, str]) -> None:
        self._root(session_id)
        self._sessions[session_id].setdefault("env", {}).update(
            {str(k): str(v) for k, v in (env or {}).items()}
        )

    async def exec_command(self, session_id: str, command: str, *, timeout_s: int | None = None) -> ExecResult:
        root = self._root(session_id)
        quota: SandboxQuota = self._sessions[session_id]["quota"]
        timeout = int(timeout_s or quota.cmd_timeout_s)
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=str(root),
                env={**_scrubbed_env(root), **self._sessions[session_id].get("env", {})},
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
                timed_out = False
            except asyncio.TimeoutError:
                proc.kill()
                out, err = await proc.communicate()
                timed_out = True
        except SandboxProviderError:
            raise
        except Exception as exc:
            raise SandboxProviderError("sandbox_exec_failed") from exc
        stdout, t1 = truncate_head_tail(out.decode("utf-8", errors="replace"))
        stderr, t2 = truncate_head_tail(err.decode("utf-8", errors="replace"))
        return ExecResult(
            exit_code=-1 if timed_out else int(proc.returncode or 0),
            stdout=stdout,
            stderr=stderr,
            timed_out=timed_out,
            truncated=t1 or t2,
            duration_s=time.monotonic() - started,
        )

    async def read_file(self, session_id: str, path: str) -> str:
        root = self._root(session_id)
        rel = validate_remote_path(path)
        target = root / rel
        if not target.is_file():
            raise SandboxProviderError("sandbox_file_not_found")
        return target.read_text(encoding="utf-8", errors="replace")[:MAX_FILE_CHARS]

    async def write_file(self, session_id: str, path: str, content: str) -> None:
        root = self._root(session_id)
        rel = validate_remote_path(path)
        if len(content) > MAX_FILE_CHARS:
            raise SandboxProviderError("sandbox_file_too_large")
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    async def list_files(self, session_id: str, path: str = "") -> list[dict[str, Any]]:
        root = self._root(session_id)
        rel = validate_remote_path(path) if path else ""
        base = root / rel if rel else root
        if not base.is_dir():
            raise SandboxProviderError("sandbox_file_not_found")
        entries = []
        for child in sorted(base.iterdir(), key=lambda p: p.name):
            entries.append({
                "name": child.name,
                "is_dir": child.is_dir(),
                "size": child.stat().st_size if child.is_file() else 0,
            })
        return entries[:500]

    async def pull_artifact(self, session_id: str, remote_path: str, quota: SandboxQuota) -> tuple[str, bytes]:
        root = self._root(session_id)
        rel = validate_remote_path(remote_path)
        target = root / rel
        if not target.is_file():
            raise SandboxProviderError("sandbox_file_not_found")
        validate_artifact_pull(rel, target.stat().st_size, quota)
        return rel, target.read_bytes()

    async def destroy_session(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is not None:
            shutil.rmtree(session["root"], ignore_errors=True)

    async def healthcheck(self) -> bool:
        return True


class HttpWorkerProvider(SandboxProvider):
    """Remote Worker over HTTP(S).  See module docstring for the protocol."""

    kind = "remote_http"

    def __init__(self, endpoint: str, api_key: str = "", *, request_timeout_s: float = 30.0,
                 cmd_timeout_s: int | None = None) -> None:
        self._endpoint = str(endpoint or "").rstrip("/")
        self._api_key = api_key
        self._timeout = request_timeout_s
        # 默认单命令超时（来自 config quota）：exec 的 read timeout 按它放大，
        # 避免固定 request_timeout 把长命令误杀成 worker unavailable。
        self._cmd_timeout_s = int(cmd_timeout_s) if cmd_timeout_s else None
        if not self._endpoint.startswith(("https://", "http://")):
            raise SandboxProviderError("sandbox_endpoint_invalid")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        # E2-00: propagate the ambient trace across the worker HTTP
        # boundary (ids only — never credentials or content).
        try:
            from core.errors.trace import current_trace

            ambient = current_trace()
            if ambient is not None:
                headers.update(ambient.child().to_headers())
        except Exception:
            pass
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def _request(self, method: str, path: str, *, timeout: Any = None,
                       dispatched: bool = False,
                       **kwargs: Any) -> dict[str, Any]:
        """One Worker HTTP call with structured failure diagnosis (E0-04).

        Transport faults keep the legacy ``sandbox_worker_unavailable``
        code (callers branch on it) but now carry the normalized transport
        code and execution state: a call that was already dispatched
        (exec / write) and then lost is ``outcome_unknown`` and must not
        be replayed; a call that never connected is ``not_started``.
        HTTP failures retain status; malformed JSON is a protocol error,
        never an empty success.
        """
        import httpx

        try:
            # 直连 Worker 节点：不吃宿主机系统代理 env，避免节点地址被代理劫持。
            async with httpx.AsyncClient(timeout=timeout if timeout is not None else self._timeout,
                                         trust_env=False) as client:
                response = await client.request(
                    method, f"{self._endpoint}{path}", headers=self._headers(), **kwargs
                )
        except Exception as exc:
            from core.errors import normalize_error
            info = normalize_error(exc, source="sandbox_provider", operation="worker_request")
            raise SandboxProviderError(
                "sandbox_worker_unavailable",
                transport_code=info.code,
                execution_state="outcome_unknown" if dispatched else "not_started",
            ) from exc
        if response.status_code >= 400:
            code = "sandbox_worker_error"
            try:
                body = response.json()
                raw_code = body.get("error_code") if isinstance(body, dict) else None
                if isinstance(raw_code, str) and raw_code.replace("_", "").isalnum():
                    code = raw_code
            except Exception:
                pass
            raise SandboxProviderError(code, http_status=response.status_code)
        if response.headers.get("content-type", "").startswith("application/json"):
            try:
                data = response.json()
            except Exception as exc:
                raise SandboxProviderError("sandbox_protocol_invalid",
                                           http_status=response.status_code) from exc
            if not isinstance(data, dict):
                raise SandboxProviderError("sandbox_protocol_invalid",
                                           http_status=response.status_code)
            return data
        return {"content_b64": base64.b64encode(response.content).decode("ascii")}

    async def set_session_env(self, session_id: str, env: dict[str, str]) -> None:
        await self._request(
            "POST", f"/v1/sessions/{session_id}/env",
            json={"env": {str(k): str(v) for k, v in (env or {}).items()}},
            dispatched=True,
        )

    async def create_session(self, quota: SandboxQuota) -> str:
        data = await self._request("POST", "/v1/sessions", json={"quota": quota.to_dict()})
        session_id = str(data.get("session_id") or "")
        if len(session_id) < 8:
            raise SandboxProviderError("sandbox_protocol_invalid")
        return session_id

    async def exec_command(self, session_id: str, command: str, *, timeout_s: int | None = None) -> ExecResult:
        import httpx

        # /exec 在 Worker 侧同步等命令跑完：read timeout 必须按当次命令超时
        # 放大（max(默认超时, cmd_timeout+15s)），否则 >30s 的安装/抓取命令
        # 会被固定短超时误杀；connect 仍保持 10s 短超时，节点真挂时快速失败。
        effective_cmd_timeout = int(timeout_s or self._cmd_timeout_s or 0)
        read_timeout = (max(self._timeout, effective_cmd_timeout + 15.0)
                        if effective_cmd_timeout else self._timeout)
        timeout = httpx.Timeout(
            connect=10.0, read=read_timeout,
            write=max(10.0, self._timeout), pool=10.0,
        )
        data = await self._request(
            "POST", f"/v1/sessions/{session_id}/exec",
            json={"command": command, "timeout_s": timeout_s},
            timeout=timeout, dispatched=True,
        )
        # exit_code must be present and a real int: a missing/invalid code
        # means the response cannot prove the command ran — fail closed
        # instead of the old default of 0 (success).
        raw_exit = data.get("exit_code")
        if isinstance(raw_exit, bool) or not isinstance(raw_exit, int):
            raise SandboxProviderError("sandbox_protocol_invalid")
        stdout, t1 = truncate_head_tail(str(data.get("stdout") or ""))
        stderr, t2 = truncate_head_tail(str(data.get("stderr") or ""))
        return ExecResult(
            exit_code=raw_exit,
            stdout=stdout,
            stderr=stderr,
            timed_out=bool(data.get("timed_out")),
            truncated=t1 or t2 or bool(data.get("truncated")),
            duration_s=float(data.get("duration_s") or 0.0),
        )

    async def read_file(self, session_id: str, path: str) -> str:
        rel = validate_remote_path(path)
        data = await self._request("GET", f"/v1/sessions/{session_id}/files", params={"path": rel})
        try:
            return base64.b64decode(str(data.get("content_b64") or ""), validate=True).decode("utf-8", errors="replace")[:MAX_FILE_CHARS]
        except Exception as exc:
            raise SandboxProviderError("sandbox_protocol_invalid") from exc

    async def write_file(self, session_id: str, path: str, content: str) -> None:
        rel = validate_remote_path(path)
        if len(content) > MAX_FILE_CHARS:
            raise SandboxProviderError("sandbox_file_too_large")
        await self._request(
            "PUT", f"/v1/sessions/{session_id}/files",
            json={"path": rel, "content_b64": base64.b64encode(content.encode("utf-8")).decode("ascii")},
            dispatched=True,
        )

    async def list_files(self, session_id: str, path: str = "") -> list[dict[str, Any]]:
        rel = validate_remote_path(path) if path else ""
        # 节点只认 "." 表示根目录：归一后的空 rel（"" / "." / "./"）必须发 "."，
        # 发 "" 会被节点判 sandbox_path_forbidden，列根目录与会话存活检查恒失败。
        data = await self._request(
            "GET", f"/v1/sessions/{session_id}/list", params={"path": rel or "."}
        )
        entries = data.get("entries")
        if not isinstance(entries, list):
            raise SandboxProviderError("sandbox_protocol_invalid")
        return entries

    async def pull_artifact(self, session_id: str, remote_path: str, quota: SandboxQuota) -> tuple[str, bytes]:
        rel = validate_remote_path(remote_path)
        data = await self._request("GET", f"/v1/sessions/{session_id}/artifact", params={"path": rel})
        try:
            payload = base64.b64decode(str(data.get("content_b64") or ""), validate=True)
        except Exception as exc:
            raise SandboxProviderError("sandbox_protocol_invalid") from exc
        validate_artifact_pull(rel, len(payload), quota)
        return rel, payload

    async def destroy_session(self, session_id: str) -> None:
        await self._request("DELETE", f"/v1/sessions/{session_id}")

    async def healthcheck(self) -> bool:
        try:
            data = await self._request("GET", "/healthz")
        except SandboxProviderError:
            return False
        return bool(data.get("ok", True))


def _docker_run(args: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "DOCKER_CLI_HINTS": "false"},
    )


class LocalDockerProvider(SandboxProvider):
    """Optional local Docker adapter (development/self-host experiments).

    Default off; the factory refuses to build it unless config explicitly
    enables it.  Quota is applied as container flags on the local host.
    """

    kind = "local_docker"

    def __init__(self, image: str = "python:3.12-slim", work_root: Path | None = None) -> None:
        self._image = image
        self._work_root = work_root or Path(tempfile.mkdtemp(prefix="pk-sandbox-docker-"))
        self._sessions: dict[str, Path] = {}
        self._session_env: dict[str, dict[str, str]] = {}

    async def create_session(self, quota: SandboxQuota) -> str:
        session_id = uuid.uuid4().hex
        workdir = self._work_root / session_id
        workdir.mkdir(parents=True, exist_ok=True)
        name = f"pk-sandbox-{session_id[:16]}"

        def _create() -> None:
            result = _docker_run([
                "run", "-d", "--name", name,
                "--cpus", str(quota.cpu_cores),
                "--memory", f"{quota.memory_mb}m",
                "--pids-limit", str(quota.pids_limit),
                "--shm-size", "256m",
                "-v", f"{workdir}:/work",
                "-w", "/work",
                self._image, "sleep", str(quota.task_ttl_s),
            ])
            if result.returncode != 0:
                raise SandboxProviderError("sandbox_worker_unavailable")

        await asyncio.to_thread(_create)
        self._sessions[session_id] = workdir
        return session_id

    def _workdir(self, session_id: str) -> Path:
        workdir = self._sessions.get(session_id)
        if workdir is None:
            raise SandboxProviderError("sandbox_session_not_found")
        return workdir

    async def set_session_env(self, session_id: str, env: dict[str, str]) -> None:
        self._workdir(session_id)
        self._session_env.setdefault(session_id, {}).update(
            {str(k): str(v) for k, v in (env or {}).items()}
        )

    async def exec_command(self, session_id: str, command: str, *, timeout_s: int | None = None) -> ExecResult:
        self._workdir(session_id)
        name = f"pk-sandbox-{session_id[:16]}"
        started = time.monotonic()
        timeout = int(timeout_s or 120)
        env_flags = [
            flag
            for key, value in self._session_env.get(session_id, {}).items()
            for flag in ("-e", f"{key}={value}")
        ]

        def _exec() -> subprocess.CompletedProcess:
            return _docker_run(
                ["exec", *env_flags, name, "/bin/sh", "-c", command], timeout=timeout + 10,
            )

        try:
            result = await asyncio.to_thread(_exec)
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            result = exc
            timed_out = True
        stdout_raw = (getattr(result, "stdout", "") or "") if not timed_out else ""
        stderr_raw = (getattr(result, "stderr", "") or "") if not timed_out else "command timed out"
        stdout, t1 = truncate_head_tail(stdout_raw)
        stderr, t2 = truncate_head_tail(stderr_raw)
        return ExecResult(
            exit_code=-1 if timed_out else int(getattr(result, "returncode", 1) or 0),
            stdout=stdout, stderr=stderr, timed_out=timed_out,
            truncated=t1 or t2, duration_s=time.monotonic() - started,
        )

    async def read_file(self, session_id: str, path: str) -> str:
        workdir = self._workdir(session_id)
        rel = validate_remote_path(path)
        target = workdir / rel
        if not target.is_file():
            raise SandboxProviderError("sandbox_file_not_found")
        return target.read_text(encoding="utf-8", errors="replace")[:MAX_FILE_CHARS]

    async def write_file(self, session_id: str, path: str, content: str) -> None:
        workdir = self._workdir(session_id)
        rel = validate_remote_path(path)
        if len(content) > MAX_FILE_CHARS:
            raise SandboxProviderError("sandbox_file_too_large")
        target = workdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    async def list_files(self, session_id: str, path: str = "") -> list[dict[str, Any]]:
        workdir = self._workdir(session_id)
        rel = validate_remote_path(path) if path else ""
        base = workdir / rel if rel else workdir
        if not base.is_dir():
            raise SandboxProviderError("sandbox_file_not_found")
        return [
            {"name": child.name, "is_dir": child.is_dir(),
             "size": child.stat().st_size if child.is_file() else 0}
            for child in sorted(base.iterdir(), key=lambda p: p.name)
        ][:500]

    async def pull_artifact(self, session_id: str, remote_path: str, quota: SandboxQuota) -> tuple[str, bytes]:
        workdir = self._workdir(session_id)
        rel = validate_remote_path(remote_path)
        target = workdir / rel
        if not target.is_file():
            raise SandboxProviderError("sandbox_file_not_found")
        validate_artifact_pull(rel, target.stat().st_size, quota)
        return rel, target.read_bytes()

    async def destroy_session(self, session_id: str) -> None:
        workdir = self._sessions.pop(session_id, None)
        self._session_env.pop(session_id, None)
        name = f"pk-sandbox-{session_id[:16]}"
        await asyncio.to_thread(lambda: _docker_run(["rm", "-f", name], timeout=30))
        if workdir is not None:
            shutil.rmtree(workdir, ignore_errors=True)

    async def healthcheck(self) -> bool:
        def _ping() -> bool:
            try:
                return _docker_run(["info", "--format", "{{.ServerVersion}}"], timeout=15).returncode == 0
            except Exception:
                return False

        return await asyncio.to_thread(_ping)


def build_provider(config: dict[str, Any] | None = None) -> SandboxProvider | None:
    """Build the configured provider, or None when unconfigured (fail-closed)."""
    from core.agent_runtime.sandbox_contracts import (
        get_sandbox_config,
        quota_from_config,
        sandbox_api_key,
        sandbox_provider_kind,
    )

    block = get_sandbox_config(config)
    kind = sandbox_provider_kind(config)
    if kind == "remote_http":
        endpoint = str(block.get("endpoint") or "").strip()
        if not endpoint:
            return None
        return HttpWorkerProvider(
            endpoint, sandbox_api_key(config),
            cmd_timeout_s=quota_from_config(block).cmd_timeout_s,
        )
    if kind == "local_docker":
        if not block.get("local_docker_enabled", False):
            return None
        image = str(block.get("image") or block.get("local_docker_image") or "python:3.12-slim")
        return LocalDockerProvider(image=image)
    return None
