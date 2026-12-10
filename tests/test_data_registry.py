"""
自检测试：DataPaths 所有公开路径方法必须在 data_registry.REGISTRY 中有条目。
新增 DataPaths 方法忘记登记时此测试 fail，阻止静默遗漏。
"""

import inspect

import pytest

from core.sandbox import DataPaths
from core.data_registry import (
    REGISTRY,
    PathMeta,
    Durability,
    Domain,
    Scope,
    GitPolicy,
)

_VALID_DURABILITY = {"canonical", "derived", "runtime", "forensic", "archive", "authored"}
_VALID_DOMAIN     = {"reality", "dream", "shared", "character_inner"}
_VALID_SCOPE      = {"global", "per_char", "per_user", "per_char_user", "per_group"}
_VALID_GIT_POLICY = {"track", "ignore", "seed", "ignore-but-authored"}

# cleanup() 是沙盒清理动词，不返回 Path，故排除
_NON_PATH_METHODS = {"cleanup"}


def _path_method_names() -> list[str]:
    return sorted(
        name
        for name, member in inspect.getmembers(DataPaths, predicate=inspect.isfunction)
        if not name.startswith("_") and name not in _NON_PATH_METHODS
    )


def test_no_unregistered_datapaths_methods():
    """DataPaths 中每个公开路径方法都必须在 REGISTRY 中有条目。"""
    methods = _path_method_names()
    assert methods, "inspect 找不到任何 DataPaths 公开方法，检查 _path_method_names 逻辑"

    missing = [m for m in methods if m not in REGISTRY]
    if missing:
        pytest.fail(
            "以下 DataPaths 方法未在 core/data_registry.REGISTRY 中登记，请补充条目：\n"
            + "\n".join(f"  - {m}" for m in missing)
        )


def test_no_orphan_registry_entries():
    """REGISTRY 中不应存在已删除的 DataPaths 方法（防止僵尸条目）。"""
    methods = set(_path_method_names())
    orphans = [k for k in REGISTRY if k not in methods]
    if orphans:
        pytest.fail(
            "REGISTRY 中存在 DataPaths 已不包含的孤立条目，请删除：\n"
            + "\n".join(f"  - {k}" for k in orphans)
        )


def test_registry_entries_exist_on_real_datapaths_instance(tmp_path):
    """REGISTRY 每个键都必须在真实 DataPaths 实例上存在且可调用。

    回归来源：工单 D（c8d62792）删 finance_db 时连带删除五个仍登记在
    REGISTRY 的方法，类级 inspect 测试在施工批次中未被跑到，删除直接
    上线并使 letter_writer 每 tick 报 AttributeError。本测试走真实实例
    入口（与生产 get_paths() 同一类），任一登记方法被删即 fail。
    """
    paths = DataPaths(mode="test", test_session_id="registry-existence",
                      project_root=tmp_path)
    missing = [k for k in REGISTRY if not callable(getattr(paths, k, None))]
    assert not missing, (
        "REGISTRY 登记的方法在真实 DataPaths 实例上不存在："
        + ", ".join(sorted(missing))
    )


# 工单 D 误删后恢复的五个方法：方法名 -> 期望的路径尾部（runtime 起）
_RESTORED_METHOD_SUFFIXES = {
    "food_memory_db": ("runtime", "food_memory", "records.sqlite3"),
    "quote_notebook_db": ("runtime", "quote_notebook", "records.sqlite3"),
    "mail_execution_log": ("runtime", "observability", "mail_executions.jsonl"),
    "letter_weekly_state": ("runtime", "mail", "letter_weekly_state.json"),
    "llm_debug_request_log": ("runtime", "observability", "llm_debug_requests.jsonl"),
}


@pytest.mark.parametrize("method", sorted(_RESTORED_METHOD_SUFFIXES))
def test_restored_datapaths_methods_return_expected_paths(tmp_path, method):
    """恢复的五个方法必须在真实实例上可调用并返回原路径。

    同时断言同批应删的 finance_db 没有被带回。
    """
    from pathlib import Path

    paths = DataPaths(mode="test", test_session_id="registry-restored",
                      project_root=tmp_path)
    result = getattr(paths, method)()
    assert isinstance(result, Path), f"{method} 应返回 Path，实际 {type(result)}"
    assert result.parts[-3:] == _RESTORED_METHOD_SUFFIXES[method], (
        f"{method} 路径尾部不符：{result}"
    )
    assert not hasattr(paths, "finance_db"), "finance_db 已按工单 D 删除，不得恢复"


@pytest.mark.parametrize("method", _path_method_names())
def test_registry_entry_fields_valid(method):
    """每条注册表条目的四个属性值必须在允许集合内。"""
    entry = REGISTRY.get(method)
    assert entry is not None, f"REGISTRY 缺少 {method} 条目"
    assert isinstance(entry, PathMeta), f"REGISTRY[{method!r}] 不是 PathMeta 实例"
    assert entry.durability in _VALID_DURABILITY, (
        f"REGISTRY[{method!r}].durability={entry.durability!r} 不合法"
    )
    assert entry.domain in _VALID_DOMAIN, (
        f"REGISTRY[{method!r}].domain={entry.domain!r} 不合法"
    )
    assert entry.scope in _VALID_SCOPE, (
        f"REGISTRY[{method!r}].scope={entry.scope!r} 不合法"
    )
    assert entry.git_policy in _VALID_GIT_POLICY, (
        f"REGISTRY[{method!r}].git_policy={entry.git_policy!r} 不合法"
    )
