import asyncio
import json
import logging
from contextlib import ExitStack

from core import qzone_events, qq_service
from core.data_paths import safe_character_id
from core.sandbox import get_paths
from core.social_delivery import PublicView
from core.qq_social_runtime import Runtime

log = logging.getLogger(__name__)


def path(character):
    return get_paths().auth_dir() / "social" / (safe_character_id(character) + ".json")


def load(character):
    try:
        return json.loads(path(character).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def refresh(service):
    if not service.character_state:
        return
    char = service.active_character()
    cfg = qq_service.get_config()
    uid = str((cfg.get("scheduler") or {}).get("owner_id") or "")
    try:
        data = load(char) if char and uid else {}
    except (ValueError, OSError):
        data = {}
        log.warning("Social settings unavailable")
    enabled = any(data.get(kind, {}).get("enabled") for kind in ("gmail", "zone", "telegram"))
    qq = cfg.get("qq") or {}
    signature = (uid, char, json.dumps((qq.get("public_profiles") or {}).get(char)),
                 (qq.get("social") or {}).get(char, {}).get("revision"))
    if service.external and (not enabled or service.external.signature != signature):
        service.external.close()
    if enabled and not service.external:
        service.external = External(service, signature, data)
        service.external.start()
    elif enabled:
        service.external.configure(data)


class External:
    ask = Runtime.ask
    category = "external_social_"

    def __init__(self, service, signature, data):
        self.service, self.signature, self.data = service, signature, data
        self.uid, self.character = signature[:2]
        self.settings = (qq_service.get_config().get("qq", {}).get("social") or {}).get(self.character, {})
        self.profile = PublicView.for_character(service.character_state.context_snapshot().character, self.character)
        self.stack = ExitStack()
        self.tasks = {}
        self.status = {}
        self.telegram = self.zone = self.mail = None
        from core.social_correspondence import Directory
        self.directory = Directory(self)

    def current(self):
        return (self.service.running and self.service.external is self
                and self.service.active_character() == self.character
                and str((qq_service.get_config().get("scheduler") or {}).get("owner_id") or "") == self.uid)

    def start(self, kinds=("gmail", "zone", "telegram")):
        from core.social_correspondence import Correspondence, Space
        from core.social_telegram_runtime import listen
        for kind in kinds:
            cfg = self.data.get(kind, {})
            if not cfg.get("enabled"):
                continue
            try:
                if kind == "gmail":
                    self.mail = Correspondence(self, cfg)
                    self.service.social_mailbox = self.mail.box
                elif kind == "zone":
                    self.zone = Space(self, cfg)
                    self.stack.enter_context(qzone_events.selective(self.zone.feed))
                else:
                    self.tasks["poll"] = asyncio.create_task(listen(self, cfg), name="telegram-social-poll")
                self.status[kind] = "connecting" if kind == "telegram" else "ready"
            except Exception as exc:
                self.status[kind] = "setup_" + type(exc).__name__

    def configure(self, data, restart=()):
        changed = [k for k in ("gmail", "zone", "telegram") if k in restart or data.get(k) != self.data.get(k)]
        self.stop(changed)
        self.data = data
        self.start(changed)

    def stop(self, kinds):
        for name in (*kinds, *(("poll",) if "telegram" in kinds else ())):
            self.status.pop(name, None)
            task = self.tasks.pop(name, None)
            if task and not task.done():
                task.cancel()
                self.service.external_retired.add(task)
                task.add_done_callback(self.service.external_retired.discard)
        if "telegram" in kinds:
            if self.telegram:
                self.telegram.inbox.disconnect()
            self.telegram = self.service.telegram_inbox = None
        if "zone" in kinds:
            self.stack.close()
            self.zone = None
        if "gmail" in kinds:
            self.mail = self.service.social_mailbox = None

    def close(self):
        self.service.external = None
        self.stop(("gmail", "zone", "telegram"))

    def schedule(self, uid, char):
        from core.conversation_gate import locked_conversation_uids
        if (uid, char) != (self.uid, self.character) or not self.current() or uid in locked_conversation_uids():
            return
        for kind, handler in (("gmail", self.mail), ("zone", self.zone), ("telegram", self.telegram)):
            if handler and (kind not in self.tasks or self.tasks[kind].done()):
                self.tasks[kind] = asyncio.create_task(self.run(kind, handler), name="social-" + kind)

    async def run(self, kind, handler):
        try:
            state = await handler.cycle()
            if self.current() and self.tasks.get(kind) is asyncio.current_task():
                self.status[kind] = state or "ready"
        except Exception as exc:
            self.status[kind] = "activity_" + type(exc).__name__
            log.warning("External social %s: %s", kind, type(exc).__name__)
