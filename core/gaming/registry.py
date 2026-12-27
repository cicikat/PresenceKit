"""Explicit built-in worker wiring. Reading history never needs live game capabilities."""
from dataclasses import dataclass
from functools import cached_property, lru_cache
from typing import Callable

from core.gaming import minecraft
from core.gaming.recall import bind as bind_recall

__all__ = ["Game", "games", "bind_recall", "install_workers", "delivery", "propose",
           "attach_proposal", "detach_proposal"]


@dataclass(frozen=True)
class Game:
    capabilities: Callable[[], frozenset[str]] = frozenset
    deliver: Callable | None = None
    install: Callable | None = None

    @cached_property
    def skills(self):
        return self.capabilities()


@lru_cache(maxsize=1)
def games():
    return {
        "minecraft": Game(minecraft.skills, deliver=minecraft.deliver, install=minecraft.install),
        "stardew-companion": Game(),
    }


def install_workers():
    for key, game in games().items():
        if game.install:
            yield key, game.install()


def delivery(source):
    game = games().get(source)
    return game.deliver if game else None


# The supervisor owns one live session per game. A stale close must not
# deregister a newer connection. Queued deliveries still use the static gate.
_proposals: dict[str, tuple[str, Callable]] = {}


def attach_proposal(game, session, callback):
    if not session or not games()[game].deliver:
        raise ValueError("game_session_required")
    _proposals[game] = (session, callback)


def detach_proposal(game, session):
    current = _proposals.get(game)
    if current and current[0] == session:
        del _proposals[game]


def propose(uid, char_id, state):
    for _, callback in tuple(_proposals.values()):
        callback(uid, char_id, state)
