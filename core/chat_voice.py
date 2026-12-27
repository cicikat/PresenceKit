"""Private reality conversation features. Off unless explicitly enabled."""


def enabled(key="enabled"):
    from core.config_loader import get_config
    flags = get_config().get("chat_voice") or {}
    return isinstance(flags, dict) and flags.get("enabled") is True and flags.get(key) is True
