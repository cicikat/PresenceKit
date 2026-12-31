"""Identity projections. A relation nickname is never an authorization."""
import json
from dataclasses import dataclass, field

from core.social_channels import Channels, actor_key
from core.social_inbox import Room


@dataclass(frozen=True)
class Candidate:
    room: Room
    seq: int
    special: bool
    generation: int
    binding: str | None = field(repr=False)


@dataclass(frozen=True)
class NamePeriod:
    name: str
    start: int
    until: int | None


class Identities:
    def __init__(self, channels: Channels, *, onebot_account=None, telegram=None):
        self.api = channels
        # Supplied only by the verified connection, never by a sender.
        self.onebot_account = onebot_account
        self.telegram = telegram

    def _binding(self, room):
        if room.platform == "telegram" and self.telegram and self.telegram.channels is self.api:
            return self.telegram.owner(room)
        if room.platform != "onebot" or room.account != self.onebot_account:
            return None
        from core.config_loader import get_config
        uid = str((get_config().get("scheduler") or {}).get("owner_id") or "").strip()
        return actor_key(room, uid) if uid.isascii() and uid.isdecimal() and not uid.startswith("0") else None

    def candidate(self, room, seq):
        binding = self._binding(room)
        with self.api.box.transaction() as db:
            row = self.api._get(db, room, seq)
            if (not row or row["echo"] or row["automatic"] or row["first_seq"] != seq
                    or db.execute("SELECT cleared FROM receipts WHERE seq=?", (seq,)).fetchone()[0]):
                return None
            return Candidate(room, seq, bool(binding and row["actor"] == binding), row["generation"], binding)

    def current(self, candidate):
        return self.candidate(candidate.room, candidate.seq) == candidate

    def person(self, room, seq):
        """Resolve from actual exposure, never allocate a profile on receipt."""
        with self.api.box.transaction() as db:
            row = self.api._get(db, room, seq)
            if not row or not row["actor"] or row["contact"] == "none":
                return None
            actor = row["actor"]
            linked = db.execute("SELECT person FROM links WHERE actor=?", (actor,)).fetchone()
            return linked[0] if linked else actor

    def names(self, room, actor):
        """Half-open local sequence intervals, reconstructed from visible originals."""
        periods = []
        with self.api.box.transaction() as db:
            ids = db.execute("""SELECT seq FROM encounters JOIN receipts USING(seq)
                           WHERE room=? AND actor=? AND opened IS NOT NULL ORDER BY seq""",
                             (room.key, actor)).fetchall()
            for seq, in ids:
                row = self.api._get(db, room, seq)
                if not row:
                    continue
                name = json.loads(row["meta"])["name"]
                if not name or (periods and periods[-1].name == name):
                    continue
                if periods:
                    last = periods.pop()
                    periods.append(NamePeriod(last.name, last.start, seq))
                periods.append(NamePeriod(name, seq, None))
        return periods

    def address(self, room, seq, *, approved=None):
        """Manual private relation names require explicit source-to-room clearance."""
        evidence = self.api.evidence(room, seq)
        if not evidence:
            return None
        actor = evidence[0]
        if (approved == (room, actor) and room.platform == "onebot"
                and self.onebot_account == room.account and not json.loads(actor)[3]):
            from core.user_relation import get_relation
            name = get_relation(json.loads(actor)[4], char_id=room.character).get("nickname")
            if name:
                return name
        aliases = [value for kind, value in self.api.visible(room, actor) if kind == "name"]
        if aliases:
            return aliases[-1]
        names = self.names(room, actor)
        return names[-1].name if names else None
