"""Yield the owner gate only for scoped read operations, retaining the request."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from core import conversation_control as control, conversation_execution as execution


@dataclass
class _Lease:
    lock: asyncio.Lock
    scope: object
    execution_id: str
    held: bool = True
    turn_id: str = ''
    before: set | None = None

    def history(self):
        from core.memory.short_term import load_for_prompt
        return load_for_prompt(self.scope.uid, char_id=self.scope.character_id)

    def check(self):
        execution.validate_query(self.scope, self.execution_id, self.turn_id)


_current = ContextVar('_owner_query_lease', default=None)

# Older first-party query definitions predate effect metadata. Unknown tools,
# third-party handlers and private or confirmation-gated actions stay serial.
_LEGACY_READS = frozenset({
    'web_search', 'weather', 'read_xiaohongshu', 'read_xiaohongshu_images',
    'read_xiaohongshu_author_posts', 'continue_xiaohongshu_comments',
    'search_documents', 'read_document', 'search_diary', 'read_diary',
    'read_life_records', 'read_message_context', 'query_activity_records',
    'search_memory_dossiers', 'read_memory_dossier', 'search_dossier_events',
})


def background_read(name, spec):
    from core.owner_chat.slim_dispatch import _read
    if spec.get('dangerous') or spec.get('private_context_flag'):
        return False
    if spec.get('effect'):
        return spec['effect'] == 'read'
    return name in _LEGACY_READS or _read(name, spec, single=True)


@asynccontextmanager
async def owner_gate(lock, scope, enabled):
    await lock.acquire()
    current = control.CURRENT.get()
    lease = _Lease(lock, *current) if enabled and current and current[0] == scope else None
    token = _current.set(lease)
    try:
        yield
    finally:
        _current.reset(token)
        if lease is None or lease.held:
            lock.release()


def _identity(m):
    return m.get('_turn_id'), m.get('role'), m.get('timestamp')


def reconcile_pretool(context):
    # fetch_context ran concurrently with the probe. Keep only the initial
    # history here; refresh_context places later messages after the question.
    lease = _current.get()
    if lease and lease.before is not None:
        context['history'] = [m for m in context.get('history', [])
                              if m.get('_turn_id') != lease.turn_id and _identity(m) in lease.before]


@asynccontextmanager
async def outside_gate(enabled):
    lease = _current.get()
    # Delegated reads can call the normal dispatcher recursively.
    if not enabled or lease is None or not lease.held:
        yield
        return
    if not lease.turn_id:
        lease.turn_id = execution.publish_query_input(lease.scope, lease.execution_id)
    else:
        lease.check()
    if lease.before is None:
        lease.before = {_identity(m) for m in lease.history()}
    lease.held = False
    lease.lock.release()
    try:
        yield
    except asyncio.CancelledError:
        # A stopped task may not release another turn's lock. An inner
        # wait_for deadline is recovered by resume_gate before closing.
        raise
    except BaseException:
        await resume_gate()
        raise
    else:
        await resume_gate()


async def resume_gate():
    lease = _current.get()
    if lease and not lease.held:
        await lease.lock.acquire()
        lease.held = True
        lease.check()


def refresh_context(messages):
    """Append actual roles only after the whole tool-call packet is closed."""
    lease = _current.get()
    if not lease or lease.before is None:
        return
    lease.check()
    fresh = [m for m in lease.history() if m.get('role') in ('user', 'assistant')
             and m.get('_turn_id') != lease.turn_id and _identity(m) not in lease.before]
    lease.before = None
    if fresh:
        messages.append({'role': 'system', 'content':
                         '以下是等待查询期间发生的对话。结合原问题、工具结果和最新意图回复，'
                         '不重复已回答的内容。用户已取消或更改要求时遵循最新要求，不继续旧操作。'})
        for m in fresh:
            messages.append({'role': m['role'], 'content': str(m['content'])})


def delivery_context(context):
    lease = _current.get()
    if lease and lease.turn_id:
        lease.check()
        return context.with_turn(lease.turn_id)
    return context
