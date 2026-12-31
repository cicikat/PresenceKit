"""QQ reply admission, before media processing or conversation side effects."""
from core.config_loader import get_config


def route(user_id, group_id=None):
    """Classify once from a single live config snapshot. None means denied."""
    if not user_id or not str(user_id).strip() or str(user_id) in ("0", "None"):
        return None
    cfg = get_config()
    qq = cfg.get("qq") or {}
    if group_id is not None:
        if group_id and str(group_id).strip() and str(group_id) not in ("0", "None"):
            return "group" if qq.get("group_enabled") is True else None
        return None
    owner = str((cfg.get("scheduler") or {}).get("owner_id") or "").strip()
    if owner and str(user_id) == owner:
        return "owner"
    return "guest" if qq.get("allow_other_users") is True else None


def allowed(user_id: str, group_id=None) -> bool:
    return route(user_id, group_id) is not None
