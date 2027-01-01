"""Device handoff uses the committed cursor, never the uncommitted append tail."""
from __future__ import annotations

import json

from core.dream import dream_log, session_control
from core.sandbox import safe_user_id


def visible_pairs(rows):
    """Project ordered pairs with a shared budget. Keep both speakers in a long last turn."""
    remaining = 6000
    messages = []
    for user, assistant in reversed(dream_log._rounds(rows)[-6:]):
        prompt = user["content"]
        reply = assistant.get("display_content") or assistant["content"]
        if not isinstance(reply, str) or not prompt or not reply:
            break
        if len(prompt) + len(reply) > remaining:
            if messages:
                break
            reply = reply[-max(3000, remaining - len(prompt)):]
            prompt = prompt[-(remaining - len(reply)):]
        messages[:0] = [{"role": "user", "content": prompt}, {"role": "assistant", "content": reply}]
        remaining -= len(prompt) + len(reply)
    return messages


def committed(uid, state):
    cursor = state.get("dream_history_cursor")
    if not isinstance(cursor, dict) or cursor.get("id") != state["dream_id"]:
        return []
    if isinstance(cursor.get("visible"), list):
        return visible_pairs(cursor["visible"][-12:])
    # Pre-v1 sessions may have a committed byte offset but no projection.
    size = cursor.get("size")
    if type(size) is not int or size <= 0:
        return []
    records = []
    try:
        path = dream_log._tmp_path(uid, char_id=state["char_id"])
        if path.is_symlink() or path.stat().st_size < size:
            return []
        with path.open("rb") as stream:
            start = max(0, size - 192 * 1024)
            stream.seek(start)
            lines = stream.read(size - start).split(b"\n")
        for line in lines[int(start > 0):-1]:
            try:
                row = json.loads(line)
                records.append(row if isinstance(row, dict) and row.get("dream_id") == state["dream_id"] else None)
            except (ValueError, UnicodeError):
                records.append(None)
    except OSError:
        return []
    return visible_pairs(records)


def project(uid, state, selected, read_character):
    if (state.get("status") != "DREAM_ACTIVE" or not state.get("dream_id")
            or state.get("dream_mode") not in ("sandbox", "mirror", "scenario")
            or state.get("char_id") != selected or state.get("user_id") != safe_user_id(uid)
            or not callable(read_character) or getattr(read_character(), "active_character_id", None) != selected):
        return {}
    lease = session_control.DreamLease.bind(uid, state)
    messages = committed(uid, state)
    if not lease.current(session_control.bind_view(read_character)) or read_character().active_character_id != selected:
        return {}
    opening = state.get("opening_message")
    if opening and len(messages) < 12:
        room = 6000 - sum(len(row["content"]) for row in messages)
        if room > 0:
            messages.insert(0, {"role": "assistant", "opening": True, "msg_id": opening["msg_id"],
                                "content": (opening.get("display_content") or opening["content"])[:room]})
    home = state.get("long_home_id")
    return {**({"long_home_id": home} if home and not state.get("branch_from") else {}),
            "handoff": {"version": 1, "revision": lease.version, "messages": messages}}


def check_revision(state, body):
    if "expected_revision" not in body:
        return
    revision = body["expected_revision"]
    if (type(revision) is not int or revision < 0 or not isinstance(body.get("dream_id"), str)
            or not body["dream_id"] or "choice" in body or "pace" in body):
        raise session_control.DreamSessionError(422, "invalid_dream_revision")
    # A player may have pressed send against the pre-opening revision.
    # Only the single intervening opening commit may be crossed.
    just_opened = (not state.get("dream_history_cursor")
                   and (state.get("opening_message") or {}).get("entry_revision") == revision
                   and state.get("state_version") == revision + 1)
    if (state.get("status") != "DREAM_ACTIVE" or body["dream_id"] != state.get("dream_id")
            or state.get("dream_mode") not in ("sandbox", "mirror", "scenario")
            or (revision != state.get("state_version") and not just_opened)):
        raise session_control.DreamSessionError(409, "dream_revision_conflict")
