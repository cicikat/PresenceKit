"""One command stream per game connection."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Protocol


class Rejected(RuntimeError):
    pass


@dataclass(frozen=True)
class Scope:
    uid: str
    character: str
    game: str
    world: str
    session: str
    epoch: str


@dataclass(frozen=True)
class Observation:
    scope: Scope
    revision: int
    available: frozenset[str]
    facts: dict


@dataclass(frozen=True)
class Command:
    observation: Observation
    action: str
    params: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    expires_at: int = field(default_factory=lambda: int(time.time() * 1000) + 120000)


class Body(Protocol):
    async def connect(self, session: str, options: dict) -> tuple[str, dict]: ...
    async def poll(self, scope: Scope, options: dict) -> dict: ...
    async def execute(self, command: Command) -> dict: ...
    async def disconnect(self, scope: Scope) -> dict: ...


class Runtime:
    def __init__(self, scope: Scope, body: Body, skills: frozenset[str]):
        self.scope = scope
        self.body = body
        self.skills = skills
        self.current: Observation | None = None
        self.closed = False
        self.paused = False
        self.pending_stop = ""
        self._attempts: dict[str, int] = {}

    @classmethod
    async def connect(cls, *, uid, character, game, world, session, body, skills, options):
        epoch, initial = await body.connect(session, options)
        scope = Scope(uid, character, game, world, session, epoch)
        return cls(scope, body, skills), initial

    async def poll(self, **options):
        if self.closed:
            raise Rejected("stale_binding")
        snapshot = await self.body.poll(self.scope, options)
        if self.closed:
            raise Rejected("stale_binding")
        if self.pending_stop:
            for receipt in snapshot.get("receipts", []):
                if receipt.get("command_id") == self.pending_stop and receipt.get("status") == "succeeded":
                    self.pending_stop = ""
                    break
        return snapshot

    def observe(self, revision: int, scene, permissions, facts: dict) -> Observation:
        if self.closed or self.current and revision < self.current.revision:
            raise Rejected("stale_plan")
        allowed = self.skills.intersection(scene, permissions)
        self.current = Observation(self.scope, revision, allowed, facts)
        return self.current

    async def submit(self, command: Command, *, resume=False, pause=False) -> dict:
        view = command.observation
        if self.closed or view is not self.current or view.scope != self.scope:
            raise Rejected("stale_plan")
        now = time.time() * 1000
        if command.action not in view.available or not now < command.expires_at <= now + 120000:
            raise Rejected("unavailable_action")
        if command.id in self._attempts:
            raise Rejected("already_submitted")
        if len(self._attempts) >= 512:
            self._attempts = {k: t for k, t in self._attempts.items() if t > now}
            if len(self._attempts) >= 512 and not pause:
                raise Rejected("command_capacity")
        if pause:
            if command.action != "stop":
                raise Rejected("invalid_action")
            self.paused = True
            self.pending_stop = command.id
        elif self.paused and not resume and command.action not in {"say", "stop"}:
            raise Rejected("paused")
        if len(self._attempts) < 512:
            self._attempts[command.id] = command.expires_at
        result = await self.body.execute(command)
        if self.closed or view is not self.current or result.get("command_id") != command.id:
            raise Rejected("invalid_receipt")
        status = result.get("status")
        if status not in {"accepted", "running", "succeeded", "failed", "canceled", "outcome_unknown"}:
            raise Rejected("invalid_receipt")
        if pause and status == "succeeded":
            self.pending_stop = ""
        if resume and status in {"running", "succeeded"}:
            self.paused = False
            self.pending_stop = ""
        return result

    async def disconnect(self):
        self.closed = True
        self.current = None
        return await self.body.disconnect(self.scope)
