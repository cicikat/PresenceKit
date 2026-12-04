"""Focused facade compatibility checks for the P2-3 character-self split."""

from core import character_self as facade
from core import character_self_db as self_db
from core import character_self_revisions as revisions_impl
from core import character_self_fs as fs_impl
from core import character_self_guard as guard_impl
from core import character_self_tools as tools_impl
from core import self_tool_recipes as legacy_tools


def test_facade_reexports_stable_self_api_and_shared_lock_state():
    assert facade._LOCKS is guard_impl._LOCKS is fs_impl._LOCKS is revisions_impl._LOCKS
    assert facade._LOCKS_GUARD is guard_impl._LOCKS_GUARD is fs_impl._LOCKS_GUARD is revisions_impl._LOCKS_GUARD
    assert facade.SelfError is guard_impl.SelfError
    for name in (
        "load_grant", "set_grant", "list_self", "read_self", "create_self",
        "update_self", "move_self", "delete_self", "restore_self",
        "load_agent_md_snapshot", "append_self_text", "observability_snapshot",
    ):
        assert callable(getattr(facade, name))
    assert self_db.db_tables.__module__ == "core.character_self_db"
    assert callable(tools_impl.self_tool_run)
    assert tools_impl.self_tool_run.__module__ == tools_impl.__name__
    assert legacy_tools.RecipeError is tools_impl.RecipeError
    assert legacy_tools.self_tool_run.__globals__ is vars(legacy_tools)


def test_facade_functions_resolve_monkeypatched_globals(monkeypatch):
    assert facade._quota_limits.__globals__ is facade.__dict__
    assert facade.read_self.__globals__ is facade.__dict__
    sentinel = lambda *_args: None
    monkeypatch.setattr(facade, "_principal", sentinel)
    assert facade.read_self.__globals__["_principal"] is sentinel
