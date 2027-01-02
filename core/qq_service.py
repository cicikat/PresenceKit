"""Startup-owned QQ lifecycle and per-turn delivery revocation."""
import asyncio
import hashlib
import time
import logging
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps

from core.config_loader import get_config

_service = None
_reply_index = ContextVar('qq_reply_index', default=0)
_turn_generation = ContextVar('qq_turn_generation', default=None)
_reply_scope = ContextVar('qq_reply_scope', default=None)


def outbound_mode():
    mode = (get_config().get('qq') or {}).get('outbound_mode', 'reply_only')
    return mode if mode in {'reply_only', 'muted', 'all'} else 'muted'


@contextmanager
def reply_scope(target_id, is_group=False, *, recheck=None, source="", peer="", created=None, generation=None):
    # A shared revocable object prevents child tasks retaining a completed turn.
    parent = _reply_scope.get() or {}
    from core import qq_adapter
    scope = {'created': parent.get('created', created if created is not None else time.time()),
             'generation': parent.get('generation', generation or qq_adapter._generation),
             'source': source or parent.get('source', ''), 'peer': peer or parent.get('peer', ''),
             'recheck': recheck,
             'target': str(target_id), 'group': bool(is_group),
             'task': asyncio.current_task(), 'active': True}
    token = _reply_scope.set(scope)
    try:
        yield
    finally:
        scope['active'] = False
        _reply_scope.reset(token)


@contextmanager
def reply_part(index):
    token = _reply_index.set(index)
    try:
        yield
    finally:
        _reply_index.reset(token)


def part_key(body, action):
    kind = "forward" if "forward" in action else "text"
    if isinstance(body, list) and body and isinstance(body[0], dict):
        kind = body[0].get("type", kind)
    return f"{kind}:{_reply_index.get()}"


def reply_origin():
    scope = _reply_scope.get() or {}
    return scope.get("source", ""), scope.get("peer", ""), scope.get("created")


def message_delivery_allowed(target_id, is_group=False):
    if not delivery_allowed():
        return False
    mode = outbound_mode()
    scope = _reply_scope.get()
    if scope:
        from core import qq_adapter
        if scope["generation"] != qq_adapter._generation:
            return False
    # External turns remain target-bound even in broadcast mode. Revalidate
    # each segment after typing delays, including account and permission changes.
    if scope and scope['recheck'] is not None:
        if not scope['recheck']():
            return False
    elif mode == 'all' and not scope:
        return True
    return bool(mode in ('reply_only', 'all') and scope and scope['active']
                and scope['task'] is asyncio.current_task()
                and scope['target'] == str(target_id) and scope['group'] == bool(is_group))


def qq_reply_handler(handler):
    @wraps(handler)
    async def wrapped(message, *, ingress=None):
        if ingress is None or ingress.channel == 'qq':
            with reply_scope(message.get('group_id') or message.get('user_id'), bool(message.get('group_id')),
                             source=message.get('event_id', ''), peer=message.get('user_id', ''),
                             created=message.get('_qq_received'), generation=message.get('_qq_generation')):
                return await handler(message, ingress=ingress)
        return await handler(message, ingress=ingress)
    return wrapped


def create_reply_media_task(coro):
    """Grant only the chosen reply's TTS/sticker job a bounded media send scope."""
    parent = _reply_scope.get()
    if parent is None:
        return asyncio.create_task(coro)

    async def run():
        scope = {**parent, 'task': asyncio.current_task(), 'active': True}
        token = _reply_scope.set(scope)
        try:
            return await coro
        finally:
            scope['active'] = False
            _reply_scope.reset(token)

    return asyncio.create_task(run())


def connection_settings():
    cfg = get_config()
    qq = cfg.get('qq') or {}
    reason = ('disabled' if not qq.get('enabled', False) else
              'standalone-blocked' if cfg.get('standalone_mode', False) else
              'muted' if qq.get('outbound_mode', 'reply_only') == 'muted' else '')
    return reason, (qq.get('host', '127.0.0.1'), qq.get('port', 3001),
                    str((cfg.get('scheduler') or {}).get('owner_id') or ''),
                    qq.get('bridge', 'napcat'), qq.get('scheme', 'ws'), qq.get('path', '/'),
                    hashlib.sha256((qq.get('access_token') or '').encode()).digest(),
                    str(qq.get('expected_account') or ''))


def is_expected_disabled():
    return bool(connection_settings()[0])


def get_service():
    return _service


def operational_state():
    reason, _ = connection_settings()
    if _service is None:
        state = {'effective_state': reason or 'runtime_not_started', 'connected': False,
                 'runtime_started': False, 'last_error': ''}
    else:
        state = _service.snapshot()
    return {**state, 'outbound_mode': outbound_mode(),
            'broadcast_enabled': outbound_mode() == 'all'}


def delivery_allowed():
    if is_expected_disabled():
        logging.getLogger(__name__).debug('QQ delivery skipped: expected disabled state')
        return False
    # Direct adapter users retain compatibility; startup always installs service.
    return _service is None or _service.accepts(_turn_generation.get())


class QQService:
    def __init__(self, handler, *, connector=None, character_state=None):
        from core import qq_adapter
        self.handler = handler
        self.character_state = character_state
        self.social_inbox = self.social = None
        self.external = self.social_mailbox = self.telegram_inbox = None
        self.external_retired = set()
        self.retired = set()
        self.social_error = ""
        self.connector = connector or qq_adapter.connect_and_listen
        self.running = False
        self.task = None
        self.signature = None
        self.generation = 0
        self.last_error = ''
        self.lock = asyncio.Lock()

    def accepts(self, generation=None):
        reason, signature = connection_settings()
        return (self.running and not reason and signature == self.signature
                and self.task is not None and not self.task.done()
                and (generation is None or generation == (self, self.generation)))

    def snapshot(self):
        from core import qq_adapter
        reason, _ = connection_settings()
        connected = self.accepts() and qq_adapter.is_connected()
        return {'effective_state': reason or ('runtime_not_started' if not self.running else
                                             'connected' if connected else 'connecting'),
                'connected': bool(connected), 'runtime_started': self.running,
                'last_error': self.last_error or qq_adapter.connection_state()['last_error'],
                'retry_delay': qq_adapter.connection_state()['retry_delay'],
                'connection_attempts': qq_adapter.connection_state()['attempts']}

    async def handle(self, message):
        generation = message.pop('_qq_runtime_generation', None)
        if generation is None or not self.accepts(generation):
            return
        token = _turn_generation.set(generation)
        try:
            await self.handler(message)
        finally:
            _turn_generation.reset(token)

    def active_character(self):
        if self.character_state:
            return self.character_state.current_character_id()
        from core.character_context import configured_character_id
        return configured_character_id()

    def refresh_social(self, *, force=False):
        from core import qq_adapter
        qq = get_config().get("qq") or {}
        if not qq.get("social") and not self.social:
            return
        from core.qq_social_runtime import Runtime, binding
        signature = binding(self) if self.accepts() and qq_adapter.is_connected() else None
        if not force and self.social and self.social.signature == signature:
            return
        if self.social:
            self.retired.update(self.social.stop())
            self.social = self.social_inbox = None
        self.retired = {task for task in self.retired if not task.done()}
        self.social_error = ""
        if signature:
            try:
                self.social = Runtime(self, signature)
                self.social_inbox = self.social.inbox
            except Exception as exc:
                self.social_error = type(exc).__name__
                logging.getLogger(__name__).warning("QQ social setup failed: %s", self.social_error)

    def route_social(self, raw):
        if not (get_config().get("qq") or {}).get("social") and not self.social:
            return False
        from core.qq_social_runtime import selected
        self.refresh_social()
        if self.social:
            return self.social.receive(raw)
        return selected(self, raw)

    async def close_social(self):
        if self.social:
            self.retired.update(self.social.stop())
            self.social = self.social_inbox = None
        if self.retired:
            await asyncio.gather(*self.retired, return_exceptions=True)
            self.retired.clear()

    async def _stop(self):
        self.generation += 1
        await self.close_social()
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        from core import qq_adapter
        await qq_adapter.disconnect()

    async def apply(self):
        async with self.lock:
            if self.running and self.character_state:
                from core.social_external import refresh
                refresh(self)
            reason, signature = connection_settings()
            desired = None if reason or not self.running else signature
            if desired == self.signature and (desired is None or self.task and not self.task.done()):
                self.refresh_social()
                return
            if self.task and self.task.done() and not self.task.cancelled():
                error = self.task.exception()
                self.last_error = type(error).__name__ if error else 'connection_closed'
            await self._stop()
            self.signature = desired
            if desired is None:
                return
            from core import message_queue, qq_adapter
            generation = (self, self.generation)

            async def receive(message):
                if self.accepts(generation):
                    await message_queue.enqueue({**message, '_qq_runtime_generation': generation})

            qq_adapter.on_message(receive)
            self.last_error = ''
            self.task = asyncio.create_task(self.connector(), name='qq-connection')

    async def run(self):
        from core import message_queue
        message_queue.set_handler(self.handle)
        self.running = True
        try:
            while True:
                await self.apply()
                await asyncio.sleep(1)
        finally:
            self.running = False
            async with self.lock:
                if self.external:
                    self.external.close()
                if self.external_retired:
                    await asyncio.gather(*self.external_retired, return_exceptions=True)
                await self._stop()
                self.signature = None


def install_service(handler, *, character_state=None):
    global _service
    _service = QQService(handler, character_state=character_state)
    return _service
