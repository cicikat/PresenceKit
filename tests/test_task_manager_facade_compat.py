from __future__ import annotations

import pytest

from core.agent_runtime import task_lifecycle_common, task_manager


@pytest.mark.parametrize(
    "name",
    (
        "_NAME_RE",
        "_CODE_RE",
        "_TASK_ID_RE",
        "_DIGEST_RE",
        "_CAUSATION_KINDS",
        "_RESULT_KEYS",
    ),
)
def test_task_manager_facade_preserves_legacy_validation_constants(name):
    assert getattr(task_manager, name) is getattr(task_lifecycle_common, name)
