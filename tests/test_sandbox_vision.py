"""PR-C 回归：沙盒截图 + 看图闭环与主脑 inspect_image。

覆盖：sandbox_render_screenshot 的参数校验、受控脚本与参数文件投递
（固定命令串、零 shell 拼接）、容器内本地 HTTP 托管逻辑存在、
缺 Playwright 时 sandbox_browser_unavailable、sandbox_inspect_image
拉字节调用 VLM 且绝不写入 chat_artifacts、主脑 inspect_image 按
artifact_id 取图。
"""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from core.agent_runtime.sandbox_contracts import SandboxQuota, SandboxTaskRequest
from core.agent_runtime.sandbox_provider import ExecResult, SandboxProviderError
from core.agent_runtime.sandbox_worker import (
    SCREENSHOT_SCRIPT,
    SandboxWorkerRunner,
    build_screenshot_params,
    parse_screenshot_result,
)


def _png_bytes() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


def _turn(*calls):
    return SimpleNamespace(content="", tool_calls=list(calls), assistant_message=None)


def _call(call_id, name, **arguments):
    return {"id": call_id, "name": name, "arguments": arguments}


class _ScriptedLLM:
    def __init__(self, turns):
        self._turns = list(turns)
        self.calls: list[list[dict]] = []

    async def __call__(self, messages, tools, *, call_category="chat"):
        self.calls.append([dict(m) for m in messages])
        if self._turns:
            return self._turns.pop(0)
        return SimpleNamespace(content="done", tool_calls=[], assistant_message=None)


class _FakeProvider:
    """In-memory provider double: records file writes and exec commands."""

    kind = "fake"

    def __init__(self, exec_result: ExecResult, files: dict[str, bytes] | None = None):
        self._exec_result = exec_result
        self._files = files or {}
        self.writes: dict[str, str] = {}
        self.commands: list[str] = []

    async def create_session(self, quota):
        return "session-1"

    async def destroy_session(self, session_id):
        return None

    async def set_session_env(self, session_id, env):
        return None

    async def exec_command(self, session_id, command, *, timeout_s=None):
        self.commands.append(command)
        return self._exec_result

    async def read_file(self, session_id, path):
        raise SandboxProviderError("sandbox_file_not_found")

    async def write_file(self, session_id, path, content):
        self.writes[path] = content

    async def list_files(self, session_id, path=""):
        return []

    async def pull_artifact(self, session_id, remote_path, quota):
        from core.agent_runtime.sandbox_provider import (
            validate_artifact_pull,
            validate_remote_path,
        )
        rel = validate_remote_path(remote_path)
        if rel not in self._files:
            raise SandboxProviderError("sandbox_file_not_found")
        data = self._files[rel]
        validate_artifact_pull(rel, len(data), quota)
        return rel, data

    async def healthcheck(self):
        return True


def _request():
    return SandboxTaskRequest(
        task_id="b" * 32,
        uid="sandbox-owner",
        char_id="sandbox-character",
        goal="render page.html, inspect the screenshot, then submit",
        quota=SandboxQuota(cmd_timeout_s=5),
    )


def _tool_payloads(llm: _ScriptedLLM) -> list[dict]:
    payloads = []
    for call in llm.calls:
        for message in call:
            if message.get("role") == "tool":
                payloads.append(json.loads(message["content"]))
    return payloads


# --- 参数校验与脚本生成 --------------------------------------------------------

def test_screenshot_params_validation():
    params = build_screenshot_params("pages/page.html")
    assert params["is_url"] is False and params["target"] == "pages/page.html"
    assert (params["width"], params["height"]) == (1440, 900)
    url = build_screenshot_params("https://example.com/x", viewport="mobile", wait_ms=99999)
    assert url["is_url"] is True and (url["width"], url["height"]) == (390, 844)
    assert url["wait_ms"] == 5000
    with pytest.raises(SandboxProviderError):
        build_screenshot_params("../escape.html")
    with pytest.raises(SandboxProviderError):
        build_screenshot_params("notes.txt")
    with pytest.raises(SandboxProviderError):
        build_screenshot_params("page.html", output_path="shot.bmp")


def test_screenshot_script_hosts_locally_and_collects_metrics():
    # 相对文件必须经容器内 127.0.0.1 随机端口 http.server 托管打开
    assert "SimpleHTTPRequestHandler" in SCREENSHOT_SCRIPT
    assert "127.0.0.1" in SCREENSHOT_SCRIPT and "server_address[1]" in SCREENSHOT_SCRIPT
    assert "console" in SCREENSHOT_SCRIPT and "pageerror" in SCREENSHOT_SCRIPT
    assert "horizontal_overflow" in SCREENSHOT_SCRIPT
    assert "sandbox_browser_unavailable" in SCREENSHOT_SCRIPT
    payload = parse_screenshot_result(
        "noise\nPK_SCREENSHOT_RESULT:{\"ok\": true, \"scroll_width\": 10}\n")
    assert payload == {"ok": True, "scroll_width": 10}
    assert parse_screenshot_result("no marker here") is None


# --- render_screenshot 执行路径 -------------------------------------------------

async def test_render_screenshot_success_delivers_script_and_params():
    marker = "PK_SCREENSHOT_RESULT:" + json.dumps({
        "ok": True, "output_path": "screenshot.png",
        "console_errors": ["boom"], "page_errors": [],
        "scroll_width": 1600, "client_width": 1440,
        "scroll_height": 2000, "horizontal_overflow": True,
    })
    provider = _FakeProvider(ExecResult(exit_code=0, stdout=marker))
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_render_screenshot", target="page.html")),
        _turn(_call("c2", "sandbox_submit_result", summary="shot taken", artifacts=[])),
    ])
    runner = SandboxWorkerRunner(provider, chat_turn=llm)
    outcome = await runner.run(_request())
    assert outcome.result.status == "completed"
    # 脚本与参数以文件投递，exec 命令是固定串（无参数拼接）
    assert provider.writes[".pk_render_screenshot.py"] == SCREENSHOT_SCRIPT
    params = json.loads(provider.writes[".pk_render_screenshot_params.json"])
    assert params["target"] == "page.html" and params["is_url"] is False
    assert provider.commands == ["python3 .pk_render_screenshot.py .pk_render_screenshot_params.json"]
    payload = _tool_payloads(llm)[0]
    assert payload["horizontal_overflow"] is True
    assert payload["console_errors"] == ["boom"]
    assert payload["scroll_width"] == 1600


async def test_render_screenshot_missing_playwright_returns_unavailable():
    marker = "PK_SCREENSHOT_RESULT:" + json.dumps(
        {"ok": False, "error": "sandbox_browser_unavailable"})
    provider = _FakeProvider(ExecResult(exit_code=3, stdout=marker))
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_render_screenshot", target="page.html")),
        _turn(_call("c2", "sandbox_submit_result", summary="no browser", artifacts=[])),
    ])
    runner = SandboxWorkerRunner(provider, chat_turn=llm)
    outcome = await runner.run(_request())
    payload = _tool_payloads(llm)[0]
    assert payload == {"error": "sandbox_browser_unavailable"}
    assert outcome.audit[0]["ok"] is False


async def test_render_screenshot_stderr_playwright_missing_also_unavailable():
    provider = _FakeProvider(ExecResult(
        exit_code=1, stdout="", stderr="ModuleNotFoundError: No module named 'playwright'"))
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_render_screenshot", target="page.html")),
        _turn(_call("c2", "sandbox_submit_result", summary="no browser", artifacts=[])),
    ])
    runner = SandboxWorkerRunner(provider, chat_turn=llm)
    await runner.run(_request())
    assert _tool_payloads(llm)[0] == {"error": "sandbox_browser_unavailable"}


# --- inspect_image（沙盒端） ------------------------------------------------------

async def test_sandbox_inspect_image_calls_vlm_without_writing_artifacts(monkeypatch):
    from core import vision_inspect
    from core.tools import chat_artifacts

    seen = {}

    async def _fake_inspect(data, filename, question="", mode="general",
                            char_id=None, caller="vision_inspect"):
        seen.update(data=data, filename=filename, question=question, mode=mode, caller=caller)
        return "布局基本对齐，右侧有横向溢出。"

    monkeypatch.setattr(vision_inspect, "inspect_image_bytes", _fake_inspect)
    for writer in ("write_artifact", "store_generated_image", "update_artifact"):
        monkeypatch.setattr(
            chat_artifacts, writer,
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("sandbox_inspect_image must not write chat_artifacts")))

    provider = _FakeProvider(
        ExecResult(exit_code=0), files={"screenshot.png": _png_bytes()})
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_inspect_image", path="screenshot.png",
                    question="有没有溢出?")),
        _turn(_call("c2", "sandbox_submit_result", summary="inspected", artifacts=[])),
    ])
    runner = SandboxWorkerRunner(provider, chat_turn=llm)
    outcome = await runner.run(_request())
    assert outcome.result.status == "completed"
    assert seen["data"] == _png_bytes() and seen["filename"] == "screenshot.png"
    assert seen["mode"] == "layout_review"  # 沙盒端默认 layout_review
    assert seen["caller"] == "sandbox_inspect_image"
    payload = _tool_payloads(llm)[0]
    assert "横向溢出" in payload["observation"]
    assert payload["content_trust"] == "untrusted_visual_observation"
    # 中间截图没有被当作产物收集
    assert outcome.artifact_bytes == {}


async def test_sandbox_inspect_image_route_unavailable_is_tool_error(monkeypatch):
    from core import vision_inspect

    async def _raise(data, filename, **kwargs):
        raise vision_inspect.VisionInspectError("vision_route_unavailable")

    monkeypatch.setattr(vision_inspect, "inspect_image_bytes", _raise)
    provider = _FakeProvider(
        ExecResult(exit_code=0), files={"screenshot.png": _png_bytes()})
    llm = _ScriptedLLM([
        _turn(_call("c1", "sandbox_inspect_image", path="screenshot.png")),
        _turn(_call("c2", "sandbox_submit_result", summary="cannot see", artifacts=[])),
    ])
    runner = SandboxWorkerRunner(provider, chat_turn=llm)
    await runner.run(_request())
    payload = _tool_payloads(llm)[0]
    assert payload["error"] == "vision_route_unavailable"


# --- inspect_image（主脑端） -------------------------------------------------------

async def test_main_inspect_image_reads_artifact_bytes(tmp_path, monkeypatch):
    from core import vision_inspect
    from core.tools import chat_artifacts
    from core.tools.life_media_definitions import _inspect_image_wrapper

    image_file = tmp_path / "shot.png"
    image_file.write_bytes(_png_bytes())
    record = {"id": "c" * 32, "uid": "owner-1", "char_id": "char-1",
              "filename": "shot.png"}
    monkeypatch.setattr(
        chat_artifacts, "get_artifact_record",
        lambda artifact_id, *, uid, char_id: record if artifact_id == "c" * 32 else None)
    monkeypatch.setattr(
        chat_artifacts, "artifact_file_path", lambda rec: image_file)

    seen = {}

    async def _fake_inspect(data, filename, question="", mode="general",
                            char_id=None, caller="vision_inspect"):
        seen.update(data=data, filename=filename, mode=mode, caller=caller)
        return "页面截图观察完成。"

    monkeypatch.setattr(vision_inspect, "inspect_image_bytes", _fake_inspect)
    result = await _inspect_image_wrapper(
        artifact_id="c" * 32, mode="layout_review",
        user_id="owner-1", char_id="char-1")
    assert "页面截图观察完成" in result
    assert "不可信观测数据" in result
    assert seen["data"] == _png_bytes() and seen["filename"] == "shot.png"
    assert seen["mode"] == "layout_review" and seen["caller"] == "inspect_image"

    missing = await _inspect_image_wrapper(
        artifact_id="d" * 32, user_id="owner-1", char_id="char-1")
    assert "找不到" in missing
    neither = await _inspect_image_wrapper(user_id="owner-1", char_id="char-1")
    assert "二选一" in neither or "提供" in neither
