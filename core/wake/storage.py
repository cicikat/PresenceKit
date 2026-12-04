from __future__ import annotations
from typing import Any, Mapping
from core.wake._shared import *

def safe_write_json(*args, **kwargs):
    import core.wake_bridge as facade
    return facade.safe_write_json(*args, **kwargs)

class StorageMixin:
    async def _receive(self, stimulus: ExternalStimulus) -> bool:
        scope = _Scope(stimulus.uid, stimulus.char_id, stimulus.provider)
        async with _state_lock:
            state = self._load_state_sync(scope)
            events = state["events"]
            # P0's legacy receipt hashes remain deduplicated after migration, even
            # though their pre-inbox disposition cannot be reconstructed.
            if stimulus.stable_event_key in events or stimulus.stable_event_key in state["legacy_receipts"]:
                return False
            now = time.time()
            events[stimulus.stable_event_key] = {
                "provider": stimulus.provider,
                "external_id": stimulus.external_id,
                "stable_event_key": stimulus.stable_event_key,
                "received_at": now,
                "occurred_at": stimulus.occurred_at,
                "title": stimulus.title,
                "content_excerpt": stimulus.content_excerpt,
                "canonical_url": stimulus.canonical_url,
                "author_label": stimulus.author_label,
                "raw_hash": stimulus.raw_hash,
                "status": PENDING,
                "attempts": 0,
                "last_attempt_at": 0.0,
                "next_attempt_at": now,
                "last_disposition": "received",
                "expires_at": now + INBOX_TTL_SECONDS,
            }
            state["last_seen_at"] = now
            self._save_state_sync(scope, state)
            return True

    async def _receive_garden_hint(self, hint: GardenWakeHint) -> str:
        scope = _Scope(hint.uid, hint.char_id, GARDEN_PROVIDER)
        async with _state_lock:
            state = self._load_state_sync(scope)
            now = time.time()
            self._recover_and_expire(state, now)
            key = hint.stable_event_key
            existing = state["events"].get(key)
            if existing and existing.get("kind") == "garden_hint" and existing.get("status") in {PENDING, PROCESSING}:
                # A Garden wake says that the level may still be true.  Do not
                # reset retries, TTL, or in-flight lease; merely remember the
                # latest observation and avoid an additional model wake.
                existing["last_seen_at"] = now
                self._save_state_sync(scope, state)
                return "coalesced"

            cooldown_until = float(existing.get("cooldown_until") or 0) if isinstance(existing, Mapping) else 0.0
            state["events"][key] = {
                "kind": "garden_hint",
                "provider": GARDEN_PROVIDER,
                "reason": hint.reason,
                "time_sensitive_external_turn": hint.time_sensitive_external_turn,
                "stable_event_key": key,
                "received_at": now,
                "source_received_at": hint.received_at,
                "last_seen_at": now,
                "message": hint.message,
                "status": PENDING,
                "attempts": 0,
                "last_attempt_at": 0.0,
                "next_attempt_at": max(now, cooldown_until),
                "last_disposition": "received",
                "expires_at": now + GARDEN_HINT_TTL_SECONDS,
                "cooldown_until": cooldown_until,
            }
            state["last_seen_at"] = now
            self._save_state_sync(scope, state)
            return PENDING

    async def _claim(self, scope: _Scope, *, preferred_key: str = "") -> tuple[str, dict[str, Any], str] | None:
        now = time.time()
        async with _state_lock:
            state = self._load_state_sync(scope)
            self._recover_and_expire(state, now)
            candidates = [
                (key, record) for key, record in state["events"].items()
                if record.get("status") == PENDING
                and float(record.get("next_attempt_at") or 0) <= now
                and float(record.get("expires_at") or 0) > now
            ]
            if preferred_key:
                candidates = [(key, record) for key, record in candidates if key == preferred_key]
            if not candidates:
                self._save_state_sync(scope, state)
                return None
            record_key, record = min(candidates, key=lambda item: (float(item[1].get("received_at") or 0), item[0]))
            token = uuid.uuid4().hex
            record["status"] = PROCESSING
            record["attempts"] = int(record.get("attempts") or 0) + 1
            record["last_attempt_at"] = now
            record["processing_started_at"] = now
            record["lease_until"] = now + PROCESSING_LEASE_SECONDS
            record["claim_token"] = token
            record["last_disposition"] = "processing"
            self._save_state_sync(scope, state)
            return record_key, dict(record), token

    async def _prepare_scope(self, scope: _Scope, now: float) -> float | None:
        async with _state_lock:
            state = self._load_state_sync(scope)
            changed = self._recover_and_expire(state, now)
            candidates = [
                float(record.get("next_attempt_at") or 0) for record in state["events"].values()
                if record.get("status") == PENDING
                and float(record.get("expires_at") or 0) > now
                and float(record.get("next_attempt_at") or 0) <= now
            ]
            if changed:
                self._save_state_sync(scope, state)
            return min(candidates) if candidates else None

    async def _settle(self, scope: _Scope, key: str, token: str, *, status: str, disposition: str) -> None:
        async with _state_lock:
            state = self._load_state_sync(scope)
            record = state["events"].get(key)
            if not record or record.get("status") != PROCESSING or record.get("claim_token") != token:
                return
            now = time.time()
            record["status"] = status
            record["last_disposition"] = disposition
            record.pop("claim_token", None)
            record.pop("lease_until", None)
            if status == CONSUMED:
                state["last_success_at"] = now
                state["consecutive_failures"] = 0
                if record.get("kind") == "garden_hint":
                    record["cooldown_until"] = now + GARDEN_HINT_COOLDOWN_SECONDS
            self._save_state_sync(scope, state)

    async def _settle_pending(self, scope: _Scope, key: str, token: str, disposition: str) -> None:
        async with _state_lock:
            state = self._load_state_sync(scope)
            record = state["events"].get(key)
            if not record or record.get("status") != PROCESSING or record.get("claim_token") != token:
                return
            now = time.time()
            record["status"] = PENDING
            record["last_disposition"] = disposition
            record["next_attempt_at"] = now + _retry_delay(disposition, int(record.get("attempts") or 1))
            record.pop("claim_token", None)
            record.pop("lease_until", None)
            state["last_error_at"] = now if disposition == "temporary_execution_error" else state.get("last_error_at")
            if disposition == "temporary_execution_error":
                state["consecutive_failures"] = int(state.get("consecutive_failures") or 0) + 1
            self._save_state_sync(scope, state)

    async def _load_state(self, scope: _Scope) -> dict[str, Any]:
        async with _state_lock:
            return self._load_state_sync(scope)

    async def _record_poll_success(self, scope: _Scope, cursor: str | None) -> None:
        async with _state_lock:
            state = self._load_state_sync(scope)
            state["last_cursor"] = _clean_text(cursor or "", 512)
            state["last_source_success_at"] = time.time()
            self._save_state_sync(scope, state)

    async def _record_poll_error(self, scope: _Scope) -> None:
        try:
            async with _state_lock:
                state = self._load_state_sync(scope)
                state["last_error_at"] = time.time()
                state["consecutive_failures"] = int(state.get("consecutive_failures") or 0) + 1
                self._save_state_sync(scope, state)
        except Exception:
            logger.exception("[wake_bridge] unable to record source failure provider=%s", scope.provider)

    async def _list_scopes(self) -> list[_Scope]:
        root = get_paths().wake_bridge_root()
        if not root.exists():
            return []
        scopes: list[_Scope] = []
        for path in root.glob("*/*/*.json"):
            try:
                scopes.append(_Scope(uid=path.parent.name, char_id=path.parent.parent.name, provider=path.stem))
            except Exception:
                logger.warning("[wake_bridge] skipping malformed inbox path %s", path)
        return scopes

    def _scope_currently_allowed(self, scope: _Scope) -> bool:
        try:
            self._validate_scope_values(scope.uid, scope.char_id)
            return True
        except ValueError:
            return False

    @staticmethod
    def _recover_and_expire(state: dict[str, Any], now: float) -> bool:
        changed = False
        for record in state["events"].values():
            status = record.get("status")
            if status == PROCESSING and float(record.get("lease_until") or 0) <= now:
                record["status"] = PENDING
                record["last_disposition"] = "processing_lease_expired"
                record["next_attempt_at"] = now
                record.pop("claim_token", None)
                record.pop("lease_until", None)
                changed = True
            if record.get("status") in {PENDING, PROCESSING} and float(record.get("expires_at") or 0) <= now:
                record["status"] = EXPIRED
                record["last_disposition"] = "ttl_expired"
                record.pop("claim_token", None)
                record.pop("lease_until", None)
                changed = True
        return changed

    def _validate_scope(self, stimulus: ExternalStimulus) -> None:
        if stimulus.source != "forum" or stimulus.trust != "low_trust":
            raise ValueError("external source and trust are fixed by Wake Bridge")
        self._validate_scope_values(stimulus.uid, stimulus.char_id)

    @staticmethod
    def _validate_scope_values(uid: str, char_id: str) -> None:
        uid = safe_user_id(uid)
        char_id = safe_character_id(char_id)
        from core.config_loader import get_config
        from core.character_context import selected_character_id_or_none

        owner_uid = str(get_config().get("scheduler", {}).get("owner_id") or "").strip()
        active_char_id = selected_character_id_or_none()
        if not owner_uid or uid != owner_uid:
            raise ValueError("uid is outside configured owner scope")
        if not active_char_id or char_id != active_char_id:
            raise ValueError("char_id is outside active character scope")

    @staticmethod
    def _load_state_sync(scope: _Scope) -> dict[str, Any]:
        path = get_paths().wake_bridge_state(scope.uid, char_id=scope.char_id, provider=scope.provider)
        if not path.exists():
            return _new_state()
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("wake bridge state must be an object")
        raw.setdefault("schema_version", 2)
        raw.setdefault("last_cursor", "")
        raw.setdefault("events", {})
        raw.setdefault("consecutive_failures", 0)
        raw.setdefault("legacy_receipts", [])
        # P0 stored only receipt hashes. Preserve them as receipt dedupe but never
        # pretend they are recoverable inbox items.
        if not raw["legacy_receipts"] and isinstance(raw.get("recent_dedupe"), list):
            raw["legacy_receipts"] = [str(item) for item in raw["recent_dedupe"] if isinstance(item, str)]
        raw["legacy_receipts"] = [str(item) for item in raw["legacy_receipts"] if isinstance(item, str)]
        raw["events"] = raw["events"] if isinstance(raw["events"], dict) else {}
        return raw

    @staticmethod
    def _save_state_sync(scope: _Scope, state: Mapping[str, Any]) -> None:
        path = get_paths().wake_bridge_state(scope.uid, char_id=scope.char_id, provider=scope.provider)
        if not safe_write_json(path, dict(state)):
            raise OSError("wake bridge state atomic write failed")
