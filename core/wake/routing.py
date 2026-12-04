"""Source polling and scheduler tick routing for Wake Bridge."""
from __future__ import annotations

from core.wake._shared import *


async def poll_source(self, source: ForumSource, *, uid: str, char_id: str) -> list[WakeBridgeResult]:
    """Persist every source receipt before committing the provider cursor."""
    provider = _clean_provider(source.provider)
    scope = _Scope(uid, char_id, provider)
    try:
        self._validate_scope_values(uid, char_id)
        state = await self._load_state(scope)
        events, next_cursor = await source.fetch_since(state.get("last_cursor") or None)
    except Exception:
        logger.exception("[wake_bridge] source poll failed provider=%s", provider)
        await self._record_poll_error(scope)
        return [WakeBridgeResult(status="source_error", provider=provider, reason="source fetch failed")]

    results: list[WakeBridgeResult] = []
    receipt_ok = True
    for raw in events:
        if isinstance(raw, ExternalStimulus):
            item = replace(raw, provider=provider, uid=uid, char_id=char_id)
            result = await self.submit(item, attempt_immediately=False)
        elif isinstance(raw, Mapping):
            item = dict(raw)
            item.update({"provider": provider, "uid": uid, "char_id": char_id})
            result = await self.submit_mapping(item, attempt_immediately=False)
        else:
            result = WakeBridgeResult(status="malformed", provider=provider, reason="source returned non-object event")
        results.append(result)
        if result.status in {"malformed", "source_error"}:
            receipt_ok = False

    if receipt_ok:
        try:
            await self._record_poll_success(scope, next_cursor)
        except Exception:
            # Receipts are durable; leave the candidate cursor untouched so a
            # later poll can safely observe duplicates and commit the same cursor.
            logger.exception("[wake_bridge] cursor commit failed provider=%s", provider)
            return results + [WakeBridgeResult(status="source_error", provider=provider, reason="cursor commit failed")]
    else:
        await self._record_poll_error(scope)

    # Polling is allowed one normal attempt, never a provider-sized burst.
    if receipt_ok and events:
        await self._drain_scope(scope)
    return results


async def drain_due(self, *, max_items: int = DEFAULT_DRAIN_LIMIT) -> list[WakeBridgeResult]:
    """Run at most one eligible event per provider/uid/char scope per tick."""
    now = time.time()
    scopes = await self._list_scopes()
    eligible: list[tuple[float, _Scope]] = []
    for scope in scopes:
        if not self._scope_currently_allowed(scope):
            continue
        try:
            earliest = await self._prepare_scope(scope, now)
        except Exception:
            logger.exception("[wake_bridge] unable to prepare inbox scope provider=%s", scope.provider)
            continue
        if earliest is not None:
            eligible.append((earliest, scope))
    results: list[WakeBridgeResult] = []
    for _, scope in sorted(
        eligible,
        key=lambda item: (item[0], item[1].provider, item[1].uid, item[1].char_id),
    )[:max(0, max_items)]:
        results.append(await self._drain_scope(scope))
    return results
