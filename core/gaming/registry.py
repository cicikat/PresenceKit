from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Callable
from functools import lru_cache


@dataclass(frozen=True)
class Game:
    skills: frozenset[str]
    propose: Callable | None = None
    deliver: Callable | None = None
    recall: Callable | None = None


def _propose(*args):
    from core.activity.minecraft_proactive import propose
    return propose(*args)


def _deliver(*args):
    from core.activity.minecraft_proactive import deliver
    return deliver(*args)


def _recall(*args):
    from core.activity.minecraft_recall import bind
    return bind(*args)


def _minecraft():
    from core.activity.minecraft_companion import SURVIVAL
    return Game(frozenset({"follow", "stop", "return", "pickup", "retrieve_chest",
                           "defend", "say", "collect_iron", "approach", "accompany",
                           "protect", "build_house", *SURVIVAL}), _propose, _deliver, _recall)


@lru_cache(maxsize=1)
def games():
    return {"minecraft": _minecraft(), "stardew-companion": Game(frozenset())}


def delivery(source):
    game = games().get(source)
    return game.deliver if game else None


def propose(uid, char_id, state):
    for game in games().values():
        if game.propose:
            game.propose(uid, char_id, state)


@contextmanager
def bind_recall(uid, char_id):
    with ExitStack() as stack:
        for game in games().values():
            if game.recall:
                stack.enter_context(game.recall(uid, char_id))
        yield
