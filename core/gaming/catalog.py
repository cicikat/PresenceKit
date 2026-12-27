"""Static game contracts. Importing these values never starts a game or loads its implementation."""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, get_args


@dataclass(frozen=True)
class ActivityGame:
    label: str
    aliases: tuple[str, ...]
    echo: str
    start: str
    end: str
    reaction: str
    timeout: float
    docs: str
    idle: int
    lifetime: int


GameActivity = Literal["minecraft"]
ACTIVITIES = MappingProxyType({
    "minecraft": ActivityGame(
        label="Minecraft 共玩", aliases=("Minecraft", "MC", "我的世界"),
        echo="minecraft_echo", start="【MC游戏内发生的】", end="【MC游戏内结束】",
        reaction="minecraft_reaction", timeout=3.0,
        docs="docs/modules/activities/minecraft-activity.md", idle=60, lifetime=4 * 3600,
    ),
})
assert set(ACTIVITIES) == set(get_args(GameActivity))
REACTION_TIMEOUTS = MappingProxyType({game.reaction: game.timeout for game in ACTIVITIES.values()})
GAME_ECHOES = frozenset(game.echo for game in ACTIVITIES.values())
