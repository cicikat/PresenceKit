"""工单 E：错误码棘轮门禁。

新代码再发明未登记错误码时本测试必须变红。扫描范围与边界（不假装全覆盖）：

- 用 AST 扫生产代码（core/、admin/、channels/、scripts/、main.py；排除
  tests/ 与 core/errors 本身）里的四类结构化报错发射点：
  PresenceKitError(...) 首参字面量、ErrorInfo(...) 首参 code 字面量、
  error_code= 关键字字面量、{"error_code": 字面量} 字典项。
- 扫到的每个码经 core/errors 别名表归一后必须在 REGISTRY 里。
- 既有长尾违规只许被 tests/error_gate_baseline.json 收容（文件:码 清单）：
  现状违规必须是基线子集，且基线每条必须仍真实存在——基线过期同样变红，
  逼着随迁移缩小。基线只收容门禁设立时已存在的违规；新代码的违规不许
  靠加基线过关，必须改走注册表。
- 不在范围：纯字符串 HTTPException detail、MediaIngestError 等模块自有
  异常的内部码、f-string 拼出来的动态码——这些无法可靠静态识别，本门禁
  不声称覆盖，靠各自模块的映射表（如 media_processor 的登记码映射）约束。
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

from core.errors.registry import REGISTRY, canonical_code

BACKEND_ROOT = Path(__file__).resolve().parent.parent
BASELINE_PATH = Path(__file__).resolve().parent / "error_gate_baseline.json"
SCAN_DIRS = ("core", "admin", "channels", "scripts")
SCAN_FILES = ("main.py",)


def _iter_production_files():
    for name in SCAN_DIRS:
        base = BACKEND_ROOT / name
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if (BACKEND_ROOT / "core" / "errors") in path.parents:
                continue
            yield path
    for name in SCAN_FILES:
        path = BACKEND_ROOT / name
        if path.exists():
            yield path


def _literal_str(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def scan_emission_points() -> list[tuple[str, int, str]]:
    """Return [(relative_file, line, raw_code)] for every literal emission point."""
    points: list[tuple[str, int, str]] = []
    for path in _iter_production_files():
        rel = str(path.relative_to(BACKEND_ROOT))
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name in ("PresenceKitError", "ErrorInfo") and node.args:
                    code = _literal_str(node.args[0])
                    if code:
                        points.append((rel, node.lineno, code))
                for keyword in node.keywords:
                    if keyword.arg == "error_code":
                        code = _literal_str(keyword.value)
                        if code:
                            points.append((rel, node.lineno, code))
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "error_code":
                        code = _literal_str(value)
                        if code:
                            points.append((rel, getattr(value, "lineno", node.lineno), code))
    return points


def _violations() -> tuple[list[tuple[str, int, str]], set[str]]:
    points = scan_emission_points()
    bad = [(f, line, c) for (f, line, c) in points if canonical_code(c) not in REGISTRY]
    return bad, {f"{f}:{c}" for (f, _line, c) in bad}


def test_no_unregistered_error_codes_outside_baseline():
    bad, bad_keys = _violations()
    baseline = set(json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["entries"])
    new_violations = sorted(
        f"{f}:{line}:{c}" for (f, line, c) in bad if f"{f}:{c}" not in baseline
    )
    assert not new_violations, (
        "未登记错误码（先在 core/errors/registry.py 登记或改用已有码，"
        "不许靠加基线过关）：\n" + "\n".join(new_violations)
    )


def test_error_gate_baseline_has_no_stale_entries():
    _bad, bad_keys = _violations()
    baseline = set(json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["entries"])
    stale = sorted(baseline - bad_keys)
    assert not stale, (
        "基线条目已不存在于代码中，请从 error_gate_baseline.json 删除"
        "（棘轮只许缩小）：\n" + "\n".join(stale)
    )
