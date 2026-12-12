"""
channels/mobile - mobile polling channel.

The mobile client reads its durable queue through /mobile/poll, independently
of the desktop WebSocket. Unified turn fanout can enqueue for an offline phone
when the mobile channel and durable mirror are enabled.
"""

import asyncio
import json
import logging
import time
from uuid import uuid4

from channels.base import BaseChannel
from channels.relay_publisher import schedule_signal_publish
from core.mobile_delivery_trace import mark
from core.sandbox import get_paths
from core.safe_write import safe_write_json

logger = logging.getLogger(__name__)

_queue_condition = asyncio.Condition()
_ACTIVE_TTL_SECONDS = 120
# Safety valve for unacked relay messages. Ack remains the normal deletion path.
_QUEUE_MAX_ITEMS = 500
_QUEUE_MAX_AGE_SECONDS = 24 * 60 * 60


def _is_tts_available() -> bool:
    """Whether a client may request audio without putting audio in the queue."""
    try:
        from core.config_loader import get_config
        from core.output.voice_adapter import get_provider_status

        cfg = get_config().get("tts", {})
        return bool(cfg.get("enabled", False) and get_provider_status(cfg).get("ready", False))
    except Exception:
        # Queue delivery must never depend on optional TTS configuration.
        logger.debug("[mobile_channel] could not determine TTS availability", exc_info=True)
        return False


class MobileChannel(BaseChannel):
    def __init__(self):
        self._active = False
        self._last_seen = 0.0

    @property
    def name(self) -> str:
        return "mobile"

    @property
    def is_active(self) -> bool:
        from core.client_channels import enabled
        if not enabled(self.name):
            return False
        if not self._active:
            return False
        return time.time() - self._last_seen <= _ACTIVE_TTL_SECONDS

    def set_active(self, active: bool) -> None:
        # touch()/poll() 会在每次移动端轮询时调用本方法，是典型的"轮询完成"
        # 高频路径；只在 active 状态真正发生转换时打 INFO，电平（重复同值）降
        # DEBUG（Brief 54-C：记边沿，不记电平）。
        changed = self._active != active
        self._active = active
        if active:
            self._last_seen = time.time()
        if changed:
            logger.info(f"[mobile_channel] active={active}")
        else:
            logger.debug(f"[mobile_channel] active={active}（无变化）")

    def touch(self) -> None:
        self.set_active(True)

    async def send(
        self,
        content: str,
        user_id: str,
        behavior: dict | None = None,
        msg_id: str | None = None,
        *,
        char_id: str | None = None,
        sticker: dict | None = None,
        artifacts: list[dict] | None = None,
        display_text: str | None = None,
        request_id: str | None = None,
        proactive_push: bool = False,
    ) -> None:
        """Persist an enabled channel's message, raising on persistence failure."""
        from core.client_channels import enabled
        if not enabled(self.name):
            return
        await self._write_to_queue(
            content,
            user_id,
            behavior=behavior,
            msg_id=msg_id,
            char_id=char_id,
            sticker=sticker,
            artifacts=artifacts,
            display_text=display_text,
            request_id=request_id,
            proactive_push=proactive_push,
        )

    async def send_with_behavior(
        self,
        content: str,
        user_id: str,
        behavior: dict,
        msg_id: str | None = None,
        *,
        char_id: str | None = None,
        sticker: dict | None = None,
        proactive_push: bool = False,
    ) -> None:
        from core.client_channels import enabled
        if not enabled(self.name):
            return
        await self._write_to_queue(
            content,
            user_id,
            behavior=behavior,
            msg_id=msg_id,
            char_id=char_id,
            sticker=sticker,
            proactive_push=proactive_push,
        )

    async def poll(
        self,
        after: int | None = None,
        limit: int = 20,
        wait_seconds: float = 0,
    ) -> list[dict]:
        self.touch()
        after = int(after) if after is not None else None
        limit = max(1, min(int(limit), 50))
        wait_seconds = max(0.0, min(float(wait_seconds), 60.0))
        deadline = time.monotonic() + wait_seconds

        async with _queue_condition:
            while True:
                messages = self._read_from_queue(after=after, limit=limit)
                if messages:
                    for item in messages:
                        mark(str(item.get('id') or ''), 'poll_finished')
                    return messages

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []

                try:
                    await asyncio.wait_for(_queue_condition.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    return []

    async def enqueue_event(
        self,
        event_type: str,
        payload: dict,
        *,
        user_id: str = "",
        char_id: str = "",
    ) -> None:
        """Persist a non-message event item into the same durable poll queue.

        Reuses the message queue's seq/prune/persistence machinery (and its
        relay socket publish), so /mobile/poll consumers see the event with
        its ``type`` marker; the payload must be metadata only.
        """
        async with _queue_condition:
            paths = get_paths()
            q_file = paths.mobile_queue()
            q_file.parent.mkdir(parents=True, exist_ok=True)
            queue = self._load_queue()
            seq = self._next_seq(queue)
            if not safe_write_json(paths.mobile_queue_seq(), {"next_seq": seq + 1}):
                raise OSError("mobile sequence persistence failed")
            event_id = uuid4().hex
            item = {
                "id": event_id,
                "turn_id": event_id,
                "seq": seq,
                "type": str(event_type),
                "content": "",
                "user_id": str(user_id),
                "char_id": str(char_id),
                "timestamp": time.time(),
                str(event_type): dict(payload),
            }
            queue.append(item)
            queue = self._prune_queue(queue)
            if not safe_write_json(q_file, queue):
                raise OSError("mobile queue persistence failed")
            _queue_condition.notify_all()
        try:
            schedule_signal_publish(item)
        except Exception:
            logger.warning("[mobile_channel] event persisted but relay scheduling failed", exc_info=True)

    async def push_message(self, seq: int, message_id: str, owner: str, char_id: str) -> dict | None:
        async with _queue_condition:
            return next((
                item for item in self._load_queue()
                if item.get("seq") == seq and item.get("id") == message_id
                and item.get("user_id") == owner and item.get("char_id") == char_id
            ), None)

    async def ack(self, up_to_seq: int) -> int:
        up_to_seq = int(up_to_seq)
        async with _queue_condition:
            queue = self._load_queue()
            remaining = [
                item for item in queue
                if int(item.get("seq", 0)) > up_to_seq
            ]
            from core.autonomy.store import acknowledge_mobile_deliveries
            acknowledged_scopes = {}
            for item in queue:
                if int(item.get("seq",0)) <= up_to_seq:
                    scope=(str(item.get("user_id") or ""),str(item.get("char_id") or ""))
                    acknowledged_scopes.setdefault(scope,set()).add(str(item.get("id") or ""))
            for (uid,char_id), message_ids in acknowledged_scopes.items():
                if not acknowledge_mobile_deliveries(uid,char_id,message_ids):
                    raise OSError("mobile acknowledgement receipt persistence failed")
            if remaining != queue:
                if not safe_write_json(get_paths().mobile_queue(), remaining):
                    raise OSError("mobile acknowledgement persistence failed")
            for item in queue:
                if int(item.get('seq', 0)) <= up_to_seq:
                    mark(str(item.get('id') or ''), 'acked')
        from core.agent_runtime import commitments
        for (uid, char_id), message_ids in acknowledged_scopes.items():
            if commitments.eligible(uid, char_id):
                await commitments.observe(commitments.accept, uid, char_id, message_ids, "mobile_inbox_ack")
        return len(remaining)

    async def _write_to_queue(
        self,
        content: str,
        user_id: str,
        behavior: dict | None = None,
        msg_id: str | None = None,
        *,
        char_id: str | None = None,
        sticker: dict | None = None,
        artifacts: list[dict] | None = None,
        display_text: str | None = None,
        request_id: str | None = None,
        proactive_push: bool = False,
    ) -> None:
        item = None
        try:
            async with _queue_condition:
                paths = get_paths()
                q_file = paths.mobile_queue()
                q_file.parent.mkdir(parents=True, exist_ok=True)
                queue = self._load_queue()
                seq = self._next_seq(queue)
                if not safe_write_json(paths.mobile_queue_seq(), {"next_seq": seq + 1}):
                    raise OSError("mobile sequence persistence failed")
                canonical_id = (msg_id or "").strip() or uuid4().hex
                item = {
                    "id": canonical_id,
                    "turn_id": canonical_id,
                    "seq": seq,
                    "content": content,
                    "user_id": str(user_id),
                    "timestamp": time.time(),
                }
                if behavior:
                    item["behavior"] = behavior
                if char_id is not None:
                    item["char_id"] = char_id
                if sticker is not None:
                    item["sticker"] = sticker
                if artifacts:
                    item["artifacts"] = artifacts
                if display_text is not None:
                    item["display_text"] = display_text
                if request_id is not None:
                    item["request_id"] = request_id
                # The marker is deliberately tiny: audio stays out of the
                # durable polling queue and is synthesized only if the mobile
                # client elected to play it.
                if content.strip():
                    item["voice_available"] = _is_tts_available()
                queue.append(item)
                queue = self._prune_queue(queue)
                if not safe_write_json(q_file, queue):
                    raise OSError("mobile queue persistence failed")
                mark(canonical_id, 'queued')
                _queue_condition.notify_all()
        except Exception as e:
            logger.warning(f"[mobile_channel] write queue failed: {e}")
            raise

        # Persistence is the send boundary; optional wake-up cannot undo it.
        if proactive_push:
            from channels.fcm_publisher import schedule

            try:
                if schedule(item):
                    return
            except Exception:
                mark(item["id"], "fcm_send_failed", outcome="registry_error")
                return
        try:
            schedule_signal_publish(item)
        except Exception:
            logger.warning("[mobile_channel] queue persisted but relay scheduling failed", exc_info=True)

    def _read_from_queue(self, after: int | None, limit: int) -> list[dict]:
        queue = self._load_queue()
        from core.conversation_recovery import hidden
        from core.memory.scope import MemoryScope
        queue = [item for item in queue if not (item.get("user_id") and item.get("char_id") and
                 hidden(MemoryScope.reality_scope(str(item["user_id"]), str(item["char_id"])), item.get("turn_id") or item.get("id")))]
        if after is None:
            return queue[:limit]
        return [item for item in queue if int(item["seq"]) > after][:limit]

    def _load_queue(self) -> list[dict]:
        q_file = get_paths().mobile_queue()
        if not q_file.exists():
            return []
        try:
            queue = json.loads(q_file.read_text(encoding="utf-8"))
            if not isinstance(queue, list):
                queue = []
        except Exception:
            logger.warning("[mobile_channel] read queue failed; reset")
            queue = []

        valid_queue = [item for item in queue if isinstance(item, dict)]
        had_invalid_items = len(valid_queue) != len(queue)
        queue, changed = self._ensure_sequences(valid_queue)
        changed = changed or had_invalid_items
        pruned = self._prune_queue(queue)
        if changed or pruned != queue:
            safe_write_json(q_file, pruned)
        return pruned

    def _ensure_sequences(self, queue: list[dict]) -> tuple[list[dict], bool]:
        next_seq = self._next_seq(queue)
        seen: set[int] = set()
        changed = False

        for item in queue:
            seq = item.get("seq")
            if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1 or seq in seen:
                item["seq"] = next_seq
                next_seq += 1
                changed = True
            seen.add(item["seq"])

        queue.sort(key=lambda item: int(item["seq"]))
        stored_next = self._read_stored_next_seq()
        required_next = max((int(item["seq"]) for item in queue), default=0) + 1
        if stored_next < required_next or changed:
            safe_write_json(
                get_paths().mobile_queue_seq(),
                {"next_seq": max(next_seq, required_next)},
            )
        return queue, changed

    def _next_seq(self, queue: list[dict]) -> int:
        max_queue_seq = max(
            (
                int(item["seq"])
                for item in queue
                if isinstance(item.get("seq"), int)
                and not isinstance(item.get("seq"), bool)
                and item["seq"] > 0
            ),
            default=0,
        )
        return max(self._read_stored_next_seq(), max_queue_seq + 1)

    def _read_stored_next_seq(self) -> int:
        seq_file = get_paths().mobile_queue_seq()
        if not seq_file.exists():
            return 1
        try:
            raw = json.loads(seq_file.read_text(encoding="utf-8"))
            value = raw.get("next_seq") if isinstance(raw, dict) else raw
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                return value
        except Exception:
            logger.warning("[mobile_channel] read queue seq failed; recover from queue")
        return 1

    @staticmethod
    def _prune_queue(queue: list[dict]) -> list[dict]:
        cutoff = time.time() - _QUEUE_MAX_AGE_SECONDS
        retained = [
            item for item in queue
            if not isinstance(item.get("timestamp"), (int, float))
            or item["timestamp"] >= cutoff
        ]
        return retained[-_QUEUE_MAX_ITEMS:]
