import json

import pytest

from core.tool_runtime.invoker import Invocation
from core.tools import memory_definitions


def _invocation(*, name, func, char_id, tool_args=None):
    return Invocation(
        func=func,
        tool_name=name,
        tool_args=tool_args or {},
        user_id="memory-invocation-user",
        char_id=char_id,
        origin="user_live",
        target_id="memory-invocation-user",
        is_group=False,
        session_state=None,
        allowed_tool_names=None,
        pin_reference_hashes=frozenset(),
        notify_status=lambda _status: None,
        has_status_observer=False,
    )


@pytest.mark.asyncio
async def test_read_watch_invoker_uses_frozen_invocation_char_id(sandbox, monkeypatch):
    char_id = "loaded-watch-role"
    observed = {}
    monkeypatch.setattr(
        memory_definitions,
        "_require_memory_read_scope",
        lambda user_id, scoped_char_id: observed.update(scope=(user_id, scoped_char_id)),
    )

    def read_watch_for_user(user_id, query="", *, char_id=None):
        observed["reader"] = (user_id, char_id, query)
        return f"{char_id}:{query}"

    monkeypatch.setattr("core.tools.watch_tool.read_watch_for_user", read_watch_for_user)
    call = _invocation(
        name="read_watch",
        func=memory_definitions._read_watch_wrapper,
        char_id=char_id,
        tool_args={"query": "heart rate"},
    )

    result = await memory_definitions._invoke_read_watch(call)

    assert result == f"{char_id}:heart rate"
    assert observed["scope"] == (call.user_id, char_id)
    assert observed["reader"] == (call.user_id, char_id, "heart rate")


@pytest.mark.asyncio
async def test_hds_invoker_uses_frozen_invocation_char_id(sandbox, monkeypatch):
    char_id = "loaded-hds-role"
    scope_checks = []
    monkeypatch.setattr(
        memory_definitions,
        "_require_memory_read_scope",
        lambda user_id, scoped_char_id: scope_checks.append((user_id, scoped_char_id)),
    )
    monkeypatch.setattr(
        "core.hds_local.read_status",
        lambda user_id, *, char_id: {"user_id": user_id, "char_id": char_id},
    )
    call = _invocation(
        name="read_hds_heart_rate",
        func=memory_definitions._read_hds_heart_rate_wrapper,
        char_id=char_id,
    )

    result = json.loads(await memory_definitions._invoke_read_hds_heart_rate(call))

    assert scope_checks == [(call.user_id, char_id)]
    assert result == {"user_id": call.user_id, "char_id": char_id}
