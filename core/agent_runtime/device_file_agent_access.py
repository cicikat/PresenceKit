"""Fail-closed feature and owner scope checks for device file access."""
from core import config_loader
from core.agent_runtime.computer_use import owner_scope

def enabled() -> bool:
    return (config_loader.get_config().get("device_file_agent") or {}).get("enabled") is True

def allowed(uid, char_id, *, enabled_check=None, scope_check=None) -> bool:
    is_enabled = enabled if enabled_check is None else enabled_check
    is_owner = owner_scope if scope_check is None else scope_check
    return is_enabled() and is_owner(uid, char_id)
