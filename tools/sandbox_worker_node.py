#!/usr/bin/env python3
"""PresenceKit sandbox Worker node: plain-VPS deployable, stdlib only.

Run on any ordinary Linux VPS with Docker installed:

    PRESENCEKIT_SANDBOX_API_KEY=<token> python3 tools/sandbox_worker_node.py --port 8710

Each session is one Docker container created with the requested quota flags
(--cpus / --memory / --pids-limit, tmpfs disk cap, per-command timeout).
Sessions are destroyed on DELETE, on task TTL expiry, or after the idle
timeout, whichever comes first.  No cloud vendor API or metadata service is
used; quota and lifecycle live entirely on this host.

Protocol (consumed by core/agent_runtime/sandbox_provider.HttpWorkerProvider):
    GET    /healthz
    POST   /v1/sessions                 {quota} -> {session_id}
    POST   /v1/sessions/{id}/env        {env} (in-memory only, injected on exec)
    POST   /v1/sessions/{id}/exec       {command, timeout_s}
    PUT    /v1/sessions/{id}/files      {path, content_b64}
    GET    /v1/sessions/{id}/files?path=
    GET    /v1/sessions/{id}/list?path=
    GET    /v1/sessions/{id}/artifact?path=
    DELETE /v1/sessions/{id}
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

API_KEY = os.environ.get("PRESENCEKIT_SANDBOX_API_KEY", "")
IMAGE = os.environ.get("PRESENCEKIT_SANDBOX_IMAGE", "python:3.12-slim")
WORK_ROOT = Path(os.environ.get("PRESENCEKIT_SANDBOX_WORK_ROOT", "/var/lib/presencekit-sandbox"))

_sessions: dict[str, dict] = {}
_lock = threading.Lock()


def _docker(args: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def _safe_rel(raw: str) -> str | None:
    # PurePosixPath on purpose: host Path("/etc/passwd").is_absolute() is
    # False on Windows, which would let POSIX absolutes slip through.
    text = str(raw or "").replace("\\", "/").strip()
    pure = PurePosixPath(text)
    drive = bool(pure.parts) and ":" in pure.parts[0]
    if not text or text.startswith("/") or pure.is_absolute() or drive or ".." in pure.parts:
        return None
    return "/".join(part for part in pure.parts if part not in {"", "."})


def _destroy(session_id: str) -> None:
    with _lock:
        session = _sessions.pop(session_id, None)
    if session is None:
        return
    _docker(["rm", "-f", session["container"]], timeout=30)
    workdir = session["workdir"]
    import shutil
    target = Path(workdir).resolve()
    root = WORK_ROOT.resolve()
    if target == root or root not in target.parents:
        raise ValueError("sandbox_workdir_outside_root")
    shutil.rmtree(target, ignore_errors=False)


def _reaper() -> None:
    while True:
        time.sleep(15)
        now = time.time()
        doomed = []
        with _lock:
            for session_id, session in list(_sessions.items()):
                if now > session["expires_at"] or now - session["last_used"] > session["idle_destroy_s"]:
                    doomed.append(session_id)
        for session_id in doomed:
            _destroy(session_id)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep stdout clean
        pass

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not API_KEY:
            return True
        return self.headers.get("Authorization", "") == f"Bearer {API_KEY}"

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _session(self, session_id: str) -> dict | None:
        with _lock:
            session = _sessions.get(session_id)
            if session is not None:
                session["last_used"] = time.time()
            return session

    def do_GET(self):
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        query = parse_qs(parsed.query)
        if parsed.path == "/healthz":
            ok = _docker(["info", "--format", "{{.ServerVersion}}"], timeout=15).returncode == 0
            return self._send(200 if ok else 503, {"ok": ok})
        if not self._authorized():
            return self._send(401, {"error_code": "sandbox_unauthorized"})
        if len(parts) == 4 and parts[:2] == ["v1", "sessions"]:
            session = self._session(parts[2])
            if session is None:
                return self._send(404, {"error_code": "sandbox_session_not_found"})
            rel = _safe_rel((query.get("path") or [""])[0])
            if rel is None and parts[3] == "list" and not (query.get("path") or [""])[0].strip():
                # 纵深防御：list 的缺省/空 path 视为根目录（与主端发 "." 等价）；
                # files/artifact 的空 path 仍判 forbidden，不放宽文件读取面。
                rel = ""
            if rel is None:
                return self._send(400, {"error_code": "sandbox_path_forbidden"})
            target = session["workdir"] / rel if rel else session["workdir"]
            if parts[3] == "files":
                if not target.is_file():
                    return self._send(404, {"error_code": "sandbox_file_not_found"})
                return self._send(200, {"content_b64": base64.b64encode(target.read_bytes()).decode("ascii")})
            if parts[3] == "artifact":
                if not target.is_file():
                    return self._send(404, {"error_code": "sandbox_file_not_found"})
                return self._send(200, {"content_b64": base64.b64encode(target.read_bytes()).decode("ascii")})
            if parts[3] == "list":
                if not target.is_dir():
                    return self._send(404, {"error_code": "sandbox_file_not_found"})
                entries = [
                    {"name": child.name, "is_dir": child.is_dir(),
                     "size": child.stat().st_size if child.is_file() else 0}
                    for child in sorted(target.iterdir(), key=lambda p: p.name)
                ][:500]
                return self._send(200, {"entries": entries})
        return self._send(404, {"error_code": "sandbox_not_found"})

    def do_PUT(self):
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        if not self._authorized():
            return self._send(401, {"error_code": "sandbox_unauthorized"})
        if len(parts) == 4 and parts[:2] == ["v1", "sessions"] and parts[3] == "files":
            session = self._session(parts[2])
            if session is None:
                return self._send(404, {"error_code": "sandbox_session_not_found"})
            body = self._body()
            rel = _safe_rel(str(body.get("path") or ""))
            if rel is None:
                return self._send(400, {"error_code": "sandbox_path_forbidden"})
            try:
                payload = base64.b64decode(str(body.get("content_b64") or ""))
            except Exception:
                return self._send(400, {"error_code": "sandbox_worker_error"})
            target = session["workdir"] / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            return self._send(200, {"ok": True})
        return self._send(404, {"error_code": "sandbox_not_found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        if not self._authorized():
            return self._send(401, {"error_code": "sandbox_unauthorized"})
        if parts == ["v1", "sessions"]:
            body = self._body()
            quota = body.get("quota") if isinstance(body.get("quota"), dict) else {}
            session_id = uuid.uuid4().hex
            workdir = WORK_ROOT / session_id
            workdir.mkdir(parents=True, exist_ok=True)
            container = f"pk-sandbox-{session_id[:16]}"
            disk_mb = int(quota.get("disk_mb") or 1024)
            result = _docker([
                "run", "-d", "--name", container,
                "--cpus", str(quota.get("cpu_cores") or 1.0),
                "--memory", f"{int(quota.get('memory_mb') or 1024)}m",
                "--pids-limit", str(int(quota.get("pids_limit") or 256)),
                "--shm-size", "256m",
                "--tmpfs", f"/scratch:size={disk_mb}m",
                "-v", f"{workdir}:/work",
                "-w", "/work",
                IMAGE, "sleep", str(int(quota.get("task_ttl_s") or 1800)),
            ])
            if result.returncode != 0:
                return self._send(503, {"error_code": "sandbox_worker_unavailable"})
            now = time.time()
            with _lock:
                _sessions[session_id] = {
                    "container": container, "workdir": workdir,
                    "created_at": now, "last_used": now,
                    "expires_at": now + int(quota.get("task_ttl_s") or 1800),
                    "idle_destroy_s": int(quota.get("idle_destroy_s") or 300),
                    "cmd_timeout_s": int(quota.get("cmd_timeout_s") or 120),
                }
            return self._send(200, {"session_id": session_id})
        if len(parts) == 4 and parts[:2] == ["v1", "sessions"] and parts[3] == "env":
            session = self._session(parts[2])
            if session is None:
                return self._send(404, {"error_code": "sandbox_session_not_found"})
            body = self._body()
            env = body.get("env")
            if not isinstance(env, dict):
                return self._send(400, {"error_code": "sandbox_worker_error"})
            # Credential env lives only in this process's memory: never
            # written to disk, never logged; dropped with the session dict
            # when _destroy() pops it.
            with _lock:
                stored = session.setdefault("env", {})
                stored.update({str(k): str(v) for k, v in env.items()})
            return self._send(200, {"ok": True})
        if len(parts) == 4 and parts[:2] == ["v1", "sessions"] and parts[3] == "exec":
            session = self._session(parts[2])
            if session is None:
                return self._send(404, {"error_code": "sandbox_session_not_found"})
            body = self._body()
            timeout = int(body.get("timeout_s") or session["cmd_timeout_s"])
            started = time.monotonic()
            env_flags = [
                flag
                for key, value in (session.get("env") or {}).items()
                for flag in ("-e", f"{key}={value}")
            ]
            try:
                result = _docker(
                    ["exec", *env_flags, session["container"], "/bin/sh", "-c", str(body.get("command") or "")],
                    timeout=timeout + 10,
                )
                return self._send(200, {
                    "exit_code": result.returncode, "stdout": result.stdout,
                    "stderr": result.stderr, "timed_out": False,
                    "duration_s": time.monotonic() - started,
                })
            except subprocess.TimeoutExpired as exc:
                return self._send(200, {
                    "exit_code": -1,
                    "stdout": (exc.stdout or b"").decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
                    "stderr": "command timed out", "timed_out": True,
                    "duration_s": time.monotonic() - started,
                })
        return self._send(404, {"error_code": "sandbox_not_found"})

    def do_DELETE(self):
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        if not self._authorized():
            return self._send(401, {"error_code": "sandbox_unauthorized"})
        if len(parts) == 3 and parts[:2] == ["v1", "sessions"]:
            _destroy(parts[2])
            return self._send(200, {"ok": True})
        return self._send(404, {"error_code": "sandbox_not_found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="PresenceKit sandbox Worker node")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8710)
    parser.add_argument(
        "--allow-insecure-no-auth", action="store_true",
        help="调试专用：允许在未设置 PRESENCEKIT_SANDBOX_API_KEY 时无鉴权启动",
    )
    args = parser.parse_args()
    if not API_KEY and not args.allow_insecure_no_auth:
        parser.error(
            "PRESENCEKIT_SANDBOX_API_KEY is required: set a strong random token, "
            "or pass --allow-insecure-no-auth for local debugging only"
        )
    if not API_KEY:
        print("WARNING: starting WITHOUT authentication (--allow-insecure-no-auth); "
              "anyone who can reach this port can run commands in sandbox containers")
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_reaper, daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"sandbox worker listening on {args.host}:{args.port} image={IMAGE}")
    print(f"session workdirs: {WORK_ROOT} bind-mounted into containers as /work "
          "(host directory, not size-capped); quota disk_mb caps only the /scratch tmpfs")
    server.serve_forever()


if __name__ == "__main__":
    main()
