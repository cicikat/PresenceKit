"""Compatibility sink for queued work from before the auto-writer retired."""


async def handler_toy_autogrow(payload: dict) -> None:
    # Discard even if the installation still has enabled=true. Never log the turn.
    return None
