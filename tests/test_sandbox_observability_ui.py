"""PR-A 后端回归：Worker /env 协议、get_sandbox_task 分页脱敏流水、
list_sandbox_tasks 作用域、observability 沙盒看板两接口鉴权与脱敏。

（本文件先落后端部分；管理面板 UI 部分由 PR-B 补。）

能抓住的回归：
- 节点 /env 未实现或 env 被写盘/未注入 exec → 远端 Vault 注入 404、凭据不生效；
- _public_record 丢 at/duration_s/snippet → 主脑看不到子代理流水；
- 观测接口泄露冻结 messages、凭据明文 → 安全事故。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from core.agent_runtime import sandbox_store, sandbox_tasks
from core.agent_runtime.models import TaskPrincipal

UID = "obs-owner"
CHAR = "obs-character"
PRINCIPAL = TaskPrincipal.reality(UID, CHAR)
SECRET_VALUE = "sk-test-plaintext-value-9876543210"
ADMIN_SECRET = "test-admin-secret-for-observability"


# ── Worker 节点 /env + exec 注入 ──────────────────────────────────────────

def _load_worker_node_module():
    node_path = Path(__file__).resolve().parent.parent / "tools" / "sandbox_worker_node.py"
    spec = importlib.util.spec_from_file_location("sandbox_worker_node_pra", node_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def node_server(tmp_path, monkeypatch):
    node = _load_worker_node_module()
    monkeypatch.setattr(node, "API_KEY", "node-test-token")
    monkeypatch.setattr(node, "WORK_ROOT", tmp_path / "workroot")
    calls: list[list[str]] = []

    def fake_docker(args, *, timeout=60):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="ok-out", stderr="")

    monkeypatch.setattr(node, "_docker", fake_docker)
    workdir = node.WORK_ROOT / "sess"
    workdir.mkdir(parents=True)
    node._sessions["envsession01"] = {
        "container": "pk-sandbox-envsession0", "workdir": workdir,
        "created_at": time.time(), "last_used": time.time(),
        "expires_at": time.time() + 600, "idle_destroy_s": 300,
        "cmd_timeout_s": 30,
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), node.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield node, base, calls, workdir
    finally:
        server.shutdown()
        node._sessions.pop("envsession01", None)


def test_worker_node_env_then_exec_injects_and_destroy_clears(node_server):
    node, base, calls, workdir = node_server
    headers = {"Authorization": "Bearer node-test-token"}

    def post(path, **kwargs):
        # 节点鉴权失败时不读 body：每请求独立连接，避免 keep-alive 残留污染
        with httpx.Client(trust_env=False) as client:
            return client.post(f"{base}{path}", **kwargs)

    # 无鉴权拒绝
    resp = post("/v1/sessions/envsession01/env", json={"env": {"A": "1"}})
    assert resp.status_code == 401
    # 未知 session 404 + 稳定错误码
    resp = post("/v1/sessions/nope00000000/env", json={"env": {"A": "1"}}, headers=headers)
    assert resp.status_code == 404
    assert resp.json()["error_code"] == "sandbox_session_not_found"
    # env 非 dict 拒绝
    resp = post("/v1/sessions/envsession01/env", json={"env": "nope"}, headers=headers)
    assert resp.status_code == 400
    # 正常写入：只进内存
    resp = post("/v1/sessions/envsession01/env",
                json={"env": {"MY_TOKEN": SECRET_VALUE, "PLAIN": "x"}}, headers=headers)
    assert resp.status_code == 200
    assert node._sessions["envsession01"]["env"]["MY_TOKEN"] == SECRET_VALUE
    # 绝不写盘：workdir 里没有任何文件
    assert list(workdir.iterdir()) == []
    # exec 时转成 docker exec -e 注入
    resp = post("/v1/sessions/envsession01/exec", json={"command": "echo hi"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["exit_code"] == 0
    exec_calls = [c for c in calls if c[:1] == ["exec"]]
    assert len(exec_calls) == 1
    args = exec_calls[0]
    assert args[1:5] == ["-e", f"MY_TOKEN={SECRET_VALUE}", "-e", "PLAIN=x"] or \
        set(args[1:5]) == {"-e", f"MY_TOKEN={SECRET_VALUE}", "PLAIN=x"}
    assert f"MY_TOKEN={SECRET_VALUE}" in args
    assert "PLAIN=x" in args
    assert args[-4:] == ["pk-sandbox-envsession0", "/bin/sh", "-c", "echo hi"]
    # _destroy 后 session 与 env 一并清理
    node._destroy("envsession01")
    assert "envsession01" not in node._sessions


def test_worker_node_create_session_sets_shm_size(node_server):
    node, base, calls, _workdir = node_server
    headers = {"Authorization": "Bearer node-test-token"}
    with httpx.Client(trust_env=False) as client:
        resp = client.post(f"{base}/v1/sessions", json={"quota": {}}, headers=headers)
        assert resp.status_code == 200
        session_id = resp.json()["session_id"]
    run_calls = [c for c in calls if c[:1] == ["run"]]
    assert len(run_calls) == 1
    assert "--shm-size" in run_calls[0]
    assert run_calls[0][run_calls[0].index("--shm-size") + 1] == "256m"
    node._destroy(session_id)


def test_local_docker_create_sets_shm_size(monkeypatch):
    import asyncio

    from core.agent_runtime import sandbox_provider
    from core.agent_runtime.sandbox_contracts import SandboxQuota

    seen: list[list[str]] = []

    def fake_run(args, *, timeout=60):
        seen.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox_provider, "_docker_run", fake_run)
    provider = sandbox_provider.LocalDockerProvider(image="custom-sandbox:1")
    session_id = asyncio.run(provider.create_session(SandboxQuota()))
    run_args = seen[0]
    assert "--shm-size" in run_args and "256m" in run_args
    assert "custom-sandbox:1" in run_args
    asyncio.run(provider.destroy_session(session_id))


def test_build_provider_reads_sandbox_image():
    from core.agent_runtime.sandbox_provider import build_provider

    provider = build_provider({"sandbox": {
        "provider": "local_docker", "local_docker_enabled": True,
        "image": "presencekit-sandbox-browser:latest",
    }})
    assert provider is not None
    assert provider._image == "presencekit-sandbox-browser:latest"
    fallback = build_provider({"sandbox": {
        "provider": "local_docker", "local_docker_enabled": True,
    }})
    assert fallback._image == "python:3.12-slim"


# ── 记录构造（走 append_audit 的真实脱敏入口） ─────────────────────────────

@pytest.fixture(autouse=True)
def _secret_registration_lifecycle():
    # 模拟生产时序：任务运行期密钥处于登记态，写入与读回脱敏都靠它；
    # 用例结束后统一清除，避免污染其他测试。
    yield
    from core.sensitive_redaction import clear_active_secrets

    clear_active_secrets("obs-suite")


def _make_record(task_id: str, *, status: str = "completed", steps: int = 0,
                 uid: str = UID, char_id: str = CHAR, **extra):
    from core.sensitive_redaction import register_active_secrets

    register_active_secrets("obs-suite", [SECRET_VALUE])
    record = {
        "task_id": task_id, "uid": uid, "char_id": char_id, "status": status,
        "created_at": time.time() - 60, "updated_at": time.time(),
        "goal_preview": f"整理数据并使用令牌 {SECRET_VALUE} 登录",
        "max_steps": 10,
        "audit": [],
        "result": None,
        "reported_at": time.time(),
    }
    record.update(extra)
    for index in range(steps):
        sandbox_store.append_audit(record, {
            "at": time.time(), "step": index + 1, "tool": f"tool_{index}",
            "ok": index % 2 == 0, "exit_code": 0 if index % 2 == 0 else 1,
            "duration_s": 0.25,
            "snippet": f"step output with token {SECRET_VALUE} inside",
        })
    sandbox_store.save_record(record)
    return record


# ── get_sandbox_task 分页脱敏 + list_sandbox_tasks ────────────────────────

def test_get_sandbox_task_paged_redacted_steps(sandbox):
    task_id = "a" * 32
    _make_record(task_id, steps=25, result={
        "steps_used": 25, "duration_s": 3.5, "summary": "done", "error_code": "",
        "artifacts": [], "quota_hits": {},
    })
    view = sandbox_tasks.get_sandbox_task(PRINCIPAL, task_id, collect_artifacts=False)
    assert view["goal_preview"].startswith("整理数据")
    assert SECRET_VALUE not in view["goal_preview"]
    assert view["max_steps"] == 10
    assert view["steps_used"] == 25
    assert view["steps_total"] == 25
    assert view["step_offset"] == 0
    assert len(view["steps"]) == 20
    first = view["steps"][0]
    assert first["tool"] == "tool_0" and first["at"] and first["duration_s"] == 0.25
    assert SECRET_VALUE not in first["snippet"]
    assert len(first["snippet"]) <= 400
    # audit_tail 兼容保留
    assert len(view["audit_tail"]) == 5
    assert set(view["audit_tail"][0]) == {"step", "tool", "ok", "exit_code"}
    page2 = sandbox_tasks.get_sandbox_task(
        PRINCIPAL, task_id, step_offset=20, step_limit=10, collect_artifacts=False)
    assert page2["step_offset"] == 20
    assert [s["step"] for s in page2["steps"]] == [21, 22, 23, 24, 25]


def test_list_sandbox_tasks_scope_and_status_filter(sandbox):
    _make_record("b" * 32, status="completed")
    _make_record("c" * 32, status="running")
    _make_record("d" * 32, status="running", uid="other-owner")
    listed = sandbox_tasks.list_sandbox_tasks(PRINCIPAL)
    assert listed["count"] == 2
    assert {t["task_id"] for t in listed["tasks"]} == {"b" * 32, "c" * 32}
    running = sandbox_tasks.list_sandbox_tasks(PRINCIPAL, status="running")
    assert [t["task_id"] for t in running["tasks"]] == ["c" * 32]
    entry = listed["tasks"][0]
    assert SECRET_VALUE not in entry["goal_preview"]
    assert entry["max_steps"] == 10 and "artifact_count" in entry


def test_live_status_hint_running_shows_progress(sandbox):
    _make_record("e" * 32, status="running", steps=3, reported_at=None)
    hint = sandbox_tasks.format_live_status_hint(UID, CHAR)
    assert "已执行 3/10 步" in hint
    assert "tool_2" in hint


# ── observability 两接口 ──────────────────────────────────────────────────

def _client(monkeypatch):
    monkeypatch.setattr("admin.auth.get_admin_secret", lambda: ADMIN_SECRET)
    from admin.admin_server import app
    return TestClient(app, raise_server_exceptions=False)


def _headers():
    return {"Authorization": f"Bearer {ADMIN_SECRET}"}


def test_observability_sandbox_tasks_list_auth_filter_redaction(sandbox, monkeypatch):
    _make_record("f" * 32, status="waiting_input", steps=2, waiting={
        "question": f"需要令牌 {SECRET_VALUE} 吗？", "need_credential": True,
        "credential_hint": "site login", "asked_at": time.time(),
        "messages": [{"role": "user", "content": f"frozen {SECRET_VALUE}"}],
        "session_id": "sess-xyz", "steps_used": 2,
    })
    _make_record("1" * 32, status="completed", result={
        "steps_used": 4, "duration_s": 1.0, "summary": "ok", "error_code": "",
        "artifacts": [], "quota_hits": {},
    })
    client = _client(monkeypatch)
    assert client.get("/observability/sandbox-tasks").status_code == 401
    resp = client.get("/observability/sandbox-tasks", headers=_headers())
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    waiting_item = next(i for i in body["items"] if i["status"] == "waiting_input")
    assert waiting_item["uid"] == UID and waiting_item["char_id"] == CHAR
    assert waiting_item["max_steps"] == 10
    assert waiting_item["last_tool"] == "tool_1"
    assert waiting_item["artifact_count"] == 0
    assert waiting_item["waiting_question"] and SECRET_VALUE not in waiting_item["waiting_question"]
    done_item = next(i for i in body["items"] if i["status"] == "completed")
    assert done_item["waiting_question"] == ""
    assert SECRET_VALUE not in json.dumps(body, ensure_ascii=False)
    filtered = client.get(
        "/observability/sandbox-tasks?status=completed", headers=_headers()).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["task_id"] == "1" * 32
    wrong_scope = client.get(
        "/observability/sandbox-tasks?uid=nobody", headers=_headers()).json()
    assert wrong_scope["total"] == 0


def test_observability_sandbox_task_detail(sandbox, monkeypatch):
    from core.tools import chat_artifacts

    raw = chat_artifacts.write_artifact(
        "report.md", "# hello", user_id=UID, char_id=CHAR)
    artifact_id = json.loads(raw)["id"]
    _make_record("2" * 32, status="waiting_input", steps=3, waiting={
        "question": "选哪种格式？", "need_credential": False,
        "credential_hint": "", "asked_at": 1700000000.0,
        "messages": [{"role": "user", "content": f"frozen {SECRET_VALUE}"}],
        "session_id": "sess-xyz", "steps_used": 3,
    }, result={
        "steps_used": 3, "duration_s": 2.0, "summary": f"used {SECRET_VALUE}",
        "error_code": "",
        "artifacts": [{"path": "report.md", "status": "ready", "size": 7,
                       "artifact_id": artifact_id, "filename": "report.md"}],
        "quota_hits": {},
    })
    client = _client(monkeypatch)
    assert client.get(f"/observability/sandbox-tasks/{'2' * 32}").status_code == 401
    resp = client.get(f"/observability/sandbox-tasks/{'2' * 32}", headers=_headers())
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["status"] == "waiting_input"
    assert detail["steps_used"] == 3 and detail["max_steps"] == 10
    assert len(detail["audit"]) == 3
    assert detail["audit"][0]["snippet"] and SECRET_VALUE not in detail["audit"][0]["snippet"]
    # waiting 只给问题元数据，绝不返回冻结 messages / session
    assert detail["waiting"]["question"] == "选哪种格式？"
    assert detail["waiting"]["asked_at"] == 1700000000.0
    assert "messages" not in detail["waiting"]
    assert "session_id" not in json.dumps(detail)
    assert SECRET_VALUE not in json.dumps(detail, ensure_ascii=False)
    assert detail["summary"] and SECRET_VALUE not in detail["summary"]
    artifact = detail["artifacts"][0]
    assert artifact["artifact_id"] == artifact_id
    assert artifact["filename"] == "report.md"
    assert artifact["download_url"] == f"/chat/artifacts/{artifact_id}"
    assert artifact["preview_url"] == f"/chat/artifacts/{artifact_id}/preview"
    assert client.get(
        f"/observability/sandbox-tasks/{'9' * 32}", headers=_headers()
    ).status_code == 404


# ── PR-B 管理面板「云沙盒任务看板」UI 资产 ───────────────────────────────
# 能抓住的回归：页面未注册/导航缺失 → 看板打不开；i18n 键集漂移 → 英文界面
# 漏词条；fragment 版本不一致 → 浏览器缓存旧页面；产物预览绕过鉴权 → 凭据
# 外链泄露面。

def _static_text(relative: str) -> str:
    return (Path(__file__).resolve().parent.parent / "admin" / "static" / relative).read_text(encoding="utf-8")


def test_sandbox_tasks_page_registered_in_shell_and_registry():
    index = _static_text("index.html")
    registry = _static_text("js/admin-page-registry.js")
    # V3.5 IA: sandbox-tasks is a workbench-group page. The shell only
    # carries module landings as data-page targets (the sidebar no longer
    # links per page with href="#page-..."); the page container stays in
    # the shell, the IA table owns the page -> group mapping, and the
    # entry card with the nav label sits on the workbench landing.
    assert 'data-page="module-workbench"' in index
    assert 'id="page-module-workbench"' in index
    assert 'id="page-sandbox-tasks" data-page-fragment="sandbox-tasks"' in index
    landing = _static_text("pages/module-workbench.html")
    assert 'data-i18n="nav.page.sandbox-tasks"' in landing
    assert 'data-action="goto"' in landing
    assert 'data-action-args=\'["sandbox-tasks"]\'' in landing
    ia_source = _static_text("js/admin-ia-data.js")
    ia = json.loads(ia_source[ia_source.index("{"):ia_source.rindex("}") + 1])
    assert ia["pages"]["sandbox-tasks"] == ["workbench", "nav.page.sandbox-tasks"]
    assert ia["groups"]["workbench"][2] == "module-workbench"
    assert "'sandbox-tasks': () => loadSandboxTasksPage()" in registry
    assert "'sandbox-tasks': {fragment: 'pages/sandbox-tasks.html'" in registry
    assert "'js/sandbox-tasks.js'" in registry
    assert "/static/js/sandbox-tasks.js?v=" in index


def test_sandbox_tasks_fragment_and_script_cover_board_behaviour():
    fragment = _static_text("pages/sandbox-tasks.html")
    script = _static_text("js/sandbox-tasks.js")
    for element_id in (
        "sandbox-tasks-status-filter", "sandbox-tasks-auto-refresh",
        "sandbox-tasks-table-body", "sandbox-tasks-detail-card",
        "sandbox-tasks-preview-modal",
    ):
        assert f'id="{element_id}"' in fragment
    assert 'data-change-action="sandboxTasksFilterChanged"' in fragment
    assert 'data-change-action="sandboxTasksAutoRefreshChanged"' in fragment
    assert "#page-model-routing" in fragment and "#page-vault" in fragment
    assert "api('GET', '/observability/sandbox-tasks'" in script
    assert "'/observability/sandbox-tasks/' + encodeURIComponent(taskId)" in script
    assert "5000" in script and "_sandboxTasksHasLiveTasks" in script
    # 产物字节必须走带鉴权 header 的 fetch → blob URL，禁止裸外链渲染
    assert "authHeaders()" in script and "URL.createObjectURL" in script
    assert "sandbox=" in fragment  # HTML 预览 iframe 带 CSP sandbox 属性


def test_sandbox_tasks_i18n_keys_bilingual_and_fragment_version_consistent():
    from tests.test_admin_i18n_assets import _dictionary_keys

    runtime = _static_text("i18n.js")
    zh = _dictionary_keys(runtime, "zh-CN")
    en = _dictionary_keys(runtime, "en")
    expected = {key for key in zh if key.startswith("sandbox_tasks.")}
    assert len(expected) >= 40
    assert expected <= en
    assert "nav.page.sandbox-tasks" in zh and "nav.page.sandbox-tasks" in en

    from admin_static_assets import assert_admin_fragment_version_consistent

    assert_admin_fragment_version_consistent()
    core = _static_text("js/core.js")
    version = core.split("ADMIN_UI_FRAGMENT_VERSION = '", 1)[1].split("'", 1)[0]
    index = _static_text("index.html")
    from admin_static_assets import assert_versioned_admin_asset
    assert_versioned_admin_asset("i18n.js", index)
    for asset in ("js/core.js", "js/admin-page-registry.js", "js/sandbox-tasks.js"):
        assert_versioned_admin_asset(asset, index)
