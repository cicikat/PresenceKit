from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


def test_scheduler_split_modules_import_in_fresh_interpreter():
    code = "\n".join((
        "import core.agent_runtime.scheduler_store",
        "import core.agent_runtime.scheduler_crud",
        "import core.agent_runtime.scheduler_projection",
        "import core.agent_runtime.scheduler_capability",
    ))
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_scheduler_crud_resolves_facade_helper_patch_at_call_time(monkeypatch):
    from core.agent_runtime import scheduler_capability, scheduler_crud
    from core.agent_runtime.models import TaskPrincipal

    def reject(_principal):
        raise RuntimeError("facade helper patch reached")

    monkeypatch.setattr(scheduler_capability, "_require_principal", reject)
    principal = TaskPrincipal.reality("scheduler-boundary-owner", "scheduler-boundary-role")

    with pytest.raises(RuntimeError, match="facade helper patch reached"):
        scheduler_crud.create_schedule(principal, content="", due_at=0)
