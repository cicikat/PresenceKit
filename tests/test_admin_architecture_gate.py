"""Phase D static frontend AST architecture & anti-drift gate tests."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
GATE_SCRIPT = ROOT / "tests" / "admin_architecture_gate.cjs"
ACORN_PATH = ROOT / ".tmp" / "browser" / "node_modules"


def _node_env() -> dict[str, str]:
    env = dict(os.environ)
    if ACORN_PATH.is_dir():
        existing = env.get("NODE_PATH", "")
        env["NODE_PATH"] = f"{ACORN_PATH}{os.pathsep}{existing}" if existing else str(ACORN_PATH)
    return env


def _require_node_and_acorn() -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for admin_architecture_gate")
    probe = subprocess.run(
        [node, "-e", "require('acorn')"],
        cwd=ROOT,
        env=_node_env(),
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip("acorn npm package is required for admin_architecture_gate")
    return node


def _run_gate(node: str, static_root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [node, str(GATE_SCRIPT), "--root", str(static_root)],
        cwd=ROOT,
        env=_node_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _copy_static_fixture(tmp_path: Path) -> Path:
    fixture = tmp_path / "static"
    shutil.copytree(ROOT / "admin" / "static", fixture)
    return fixture


def test_real_admin_static_passes_architecture_gate():
    node = _require_node_and_acorn()
    res = _run_gate(node, ROOT / "admin" / "static")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS: admin_architecture_gate" in res.stdout


def test_architecture_gate_rejects_admin_inline_and_inline_handlers(tmp_path: Path):
    node = _require_node_and_acorn()
    fixture = _copy_static_fixture(tmp_path)

    status_html = fixture / "pages" / "status.html"
    status_html.write_text(
        status_html.read_text(encoding="utf-8") + '\n<div class="admin-inline-999" onclick="evil()">x</div>\n',
        encoding="utf-8",
    )
    res = _run_gate(node, fixture)
    assert res.returncode != 0
    assert "admin-inline-*" in res.stderr
    assert "Forbidden inline event attribute" in res.stderr


def test_architecture_gate_rejects_window_business_exports_and_line_bloat(tmp_path: Path):
    node = _require_node_and_acorn()
    fixture = _copy_static_fixture(tmp_path)

    target_js = fixture / "js" / "observe-runtime.js"
    bloat = "\n".join(f"// bloat {i}" for i in range(520))
    target_js.write_text(
        target_js.read_text(encoding="utf-8") + f"\nwindow.leakedAction = () => {{}};\n{bloat}\n",
        encoding="utf-8",
    )
    res = _run_gate(node, fixture)
    assert res.returncode != 0
    assert "window.leakedAction" in res.stderr
    assert "exceeds line cap" in res.stderr


def test_architecture_gate_rejects_cross_page_dom_coupling_and_inner_html_growth(tmp_path: Path):
    node = _require_node_and_acorn()
    fixture = _copy_static_fixture(tmp_path)

    target_js = fixture / "js" / "mcp.js"
    target_js.write_text(
        target_js.read_text(encoding="utf-8")
        + "\nfunction leak() { const x = document.getElementById('dream-ops-archives'); if (x) x.innerHTML = 'y'; }\n",
        encoding="utf-8",
    )
    res = _run_gate(node, fixture)
    assert res.returncode != 0
    assert "Cross-page DOM ID coupling" in res.stderr
    assert "innerHTML assignment debt grew" in res.stderr
