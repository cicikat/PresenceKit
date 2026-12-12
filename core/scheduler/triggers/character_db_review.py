"""Silent character self-database review in the existing scheduler."""


async def check_character_db_review(uid: str) -> None:
    from core.character_db_review import review_settings, run_review
    from core.config_loader import get_config
    from core.scheduler.loop import _is_ready, _mark

    if not uid:
        return
    cfg = get_config()
    roles = cfg.get("self_db_review")
    if not isinstance(roles, dict) or not any(review_settings(cid, config=cfg)["enabled"] for cid in roles):
        return

    if not _is_ready("character_db_review"):
        return
    _mark("character_db_review")

    from core.asset_registry import get_registry

    for character in get_registry().list_all("character"):
        if review_settings(character.id, config=cfg)["enabled"]:
            await run_review(uid, character.id)
