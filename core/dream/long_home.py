"""Versioned seaside homes. No single-session archive owns this state."""
from contextlib import closing, contextmanager
import hashlib
import re
import secrets
import sqlite3
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.dream import world_cast
from core.sandbox import get_paths

_JOBS = ("灯塔看守人", "海藻研究员", "旧书店店主", "木船修理师")
_HOUSES = ("码头木屋", "山坡白房")
_ITEMS = ("木桌", "藤椅", "书柜")
_WEATHER = ("晴朗", "薄雾", "小雨", "海风和煦")
_PLANS = ("清早去鱼市", "午后修船", "傍晚拜访邻居")
_OPENINGS = ["晨光照进窗台，邻居送来了花种。", "潮水退了，门边搁着一封信。"]
_ACTIONS = {"plant", "move", "furnish", "visit", "advance", "pause", "resume", "daily", "freeze"}


class Conflict(ValueError):
    """Refresh before editing a stale, paused or unavailable instance."""


class Home(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Literal[1] = 1
    id: str = Field(pattern=r"^home_[a-f0-9]{32}$")
    world: str = Field(pattern=r"^cast_[a-f0-9]{24}$")
    idea: str = Field(min_length=1, max_length=120)
    job: int = Field(ge=0, lt=len(_JOBS))
    revision: int = Field(default=1, ge=1)
    day: int = Field(default=1, ge=1)
    moved: bool = False
    placed: int = Field(default=0, ge=0, le=len(_ITEMS))
    seeded: int = Field(default=0, ge=0)
    neighbor: int = Field(default=0, ge=0)
    paused: bool = False
    offline: Literal["pause", "daily"] = "pause"
    settled: int = Field(ge=0)

    @field_validator("idea")
    @classmethod
    def plain(cls, value):
        if not value.isprintable() or set("{}") & set(value):
            raise ValueError("expected a single sentence")
        return world_cast._plain(value)

    def view(self):
        growth = self.day - self.seeded
        plant = ("已播种", "发芽", "开花")[min(2, growth)] if self.seeded else "空地"
        return dict(version=1, id=self.id, revision=self.revision, world=self.world,
                    idea=self.idea, identity=_JOBS[self.job], day=self.day,
                    house=_HOUSES[int(self.moved)], furniture=list(_ITEMS[:self.placed]),
                    plant=plant, neighbor=self.neighbor, weather=_WEATHER[(self.day-1) % len(_WEATHER)],
                    schedule=_PLANS[(self.day-1) % len(_PLANS)], paused=self.paused,
                    offline=self.offline, openings=list(_OPENINGS))


def _path(uid, char_id):
    owner = hashlib.sha256(str(uid).encode()).hexdigest()
    folder = get_paths().dreams_archive_dir(char_id=char_id).parent / "homes"
    path = folder / (owner + ".sqlite")
    for item in (folder, path, *(path.with_name(path.name + s) for s in ("-wal", "-shm", "-journal"))):
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise ValueError("unsafe home store")
    return path


@contextmanager
def _store(uid, char_id, *, write=False):
    path = _path(uid, char_id)
    try:
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
        target = path if write else path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(target, uri=not write, timeout=3)) as db, db:
            if write:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE IF NOT EXISTS homes (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            yield db
    except (sqlite3.Error, OSError) as exc:
        raise Conflict("home storage unavailable") from exc


def _load(db, key, revision=None):
    if not isinstance(key, str) or not re.fullmatch(r"home_[a-f0-9]{32}", key):
        raise ValueError("invalid home id")
    row = db.execute("SELECT payload FROM homes WHERE id=?", (key,)).fetchone()
    if not row:
        raise Conflict("home not found")
    home = Home.model_validate_json(row[0])
    if home.id != key or (revision is not None and home.revision != revision):
        raise Conflict("stale home")
    return home


def _save(db, home):
    home.revision += 1
    db.execute("UPDATE homes SET payload=? WHERE id=?", (home.model_dump_json(), home.id))


def catalogue(uid, char_id):
    if not _path(uid, char_id).exists():
        return []
    with _store(uid, char_id) as db:
        return [Home.model_validate_json(row[0]).view() for row in
                db.execute("SELECT payload FROM homes ORDER BY rowid DESC")]


def _create(db, data):
    request = data.get("request_id")
    if (set(data) != {"action", "request_id", "idea"} or not isinstance(request, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", request)):
        raise ValueError("invalid creation request")
    key = "home_" + hashlib.sha256(request.encode()).hexdigest()[:32]
    prior = db.execute("SELECT payload FROM homes WHERE id=?", (key,)).fetchone()
    if prior:
        home = Home.model_validate_json(prior[0])
        if not isinstance(data["idea"], str) or home.idea != data["idea"].strip():
            raise Conflict("request already used")
        return home
    plan = world_cast.Cast(label="海边的家", capabilities=[], entries=[
        world_cast.Fragment(ref="0"*64 + ":0", kind="world", keys=[], constant=True, order=0,
                            text="海边小镇，木屋旁有花圃。时间和家中物件以本场记录为准。")])
    revision = world_cast._digest(plan.model_dump(exclude_defaults=True))
    home = Home(id=key, idea=data["idea"], job=secrets.randbelow(len(_JOBS)),
                settled=int(time.time()), world="cast_" + revision[:24])
    world_cast.publish(plan, confirm=revision)
    db.execute("INSERT INTO homes VALUES (?,?)", (home.id, home.model_dump_json()))
    return home


def _change(home, action):
    if home.paused and action not in {"resume", "daily", "freeze"}:
        raise Conflict("home paused")
    if action == "plant" and not home.seeded:
        home.seeded = home.day
    elif action == "move":
        home.moved = not home.moved
    elif action == "furnish" and home.placed < len(_ITEMS):
        home.placed += 1
    elif action == "visit":
        home.neighbor += 1
    elif action == "advance":
        home.day += 1
        home.settled = int(time.time())
    elif action == "pause" or (action == "resume" and home.paused):
        home.paused = action == "pause"
        home.settled = int(time.time())
    elif action in {"daily", "freeze"}:
        home.offline = "daily" if action == "daily" else "pause"
        home.settled = int(time.time())
    else:
        raise Conflict("action not available")


def act(uid, char_id, data):
    if not isinstance(data, dict) or not isinstance(data.get("action"), str):
        raise ValueError("invalid command")
    action = data["action"]
    with _store(uid, char_id, write=True) as db:
        if action == "create":
            return _create(db, data).view()
        if (action not in _ACTIONS or set(data) != {"action", "id", "revision"}
                or type(data["revision"]) is not int):
            raise ValueError("invalid command")
        home = _load(db, data["id"], data["revision"])
        _change(home, action)
        _save(db, home)
        return home.view()


def enter(uid, char_id, cast, *, preview=False):
    ref = cast.get("home")
    if (not isinstance(ref, dict) or set(ref) != {"id", "revision", "opening"}
            or type(ref["revision"]) is not int or type(ref["opening"]) is not int
            or ref["opening"] not in (0, 1)):
        raise ValueError("invalid home selection")
    with _store(uid, char_id, write=not preview) as db:
        home = _load(db, ref["id"], ref["revision"])
        base = dict(world=home.world, traits=[], opening="")
        if cast != dict(base, home=ref) or home.paused:
            raise Conflict("home unavailable")
        if not preview and home.offline == "daily":
            now = int(time.time())
            days = (now - home.settled) // 86400
            if days > 0:
                home.day += min(7, days)
                home.settled = now - (now - home.settled) % 86400
                _save(db, home)
        return base, home.id, _OPENINGS[ref["opening"]]


def describe(uid, char_id, home_id):
    with _store(uid, char_id) as db:
        view = _load(db, home_id).view()
    return (f"海边的家 · {view['idea']}。本场身份：{view['identity']}。"
            f"第{view['day']}天，{view['weather']}，住在{view['house']}。"
            f"家具：{'、'.join(view['furniture']) or '暂无'}。花圃：{view['plant']}。"
            f"邻居来往 {view['neighbor']} 次。日程：{view['schedule']}。"
            + ("世界时间已暂停。" if view["paused"] else ""))
