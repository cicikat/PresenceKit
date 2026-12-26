"""Write-ahead field/span changes in the private per-character metadata bucket."""
from collections import deque
import json
import time
import uuid

from core.character_self import SelfError
from core.memory import provenance_log, user_profile
from core.safe_write import safe_append_jsonl
from core.sensitive_redaction import redact_for_export

FIELDS = ("name", "location", "occupation", "pets", "interests")


def _journal(meta):
    path = meta / "memory_edits.jsonl"
    if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1):
        raise SelfError("edit_log_unavailable")
    return path


def prepare(meta, **change):
    path = _journal(meta)
    key = uuid.uuid4().hex
    if not safe_append_jsonl(path, dict(id=key, ts=time.time(), **change)):
        raise SelfError("edit_log_unavailable")
    return path, key


def finish(ticket):
    path, key = ticket
    if not safe_append_jsonl(path, {"applied": key}):
        raise SelfError("saved_but_log_unconfirmed")


def note_patch(meta, rel, revision, previous, content):
    try:
        old = previous.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SelfError("unsupported_file_type") from exc
    # Fragments lose their key names, so check both full documents first.
    hidden = redact_for_export(old) != old or redact_for_export(content) != content
    start = 0
    while start < min(len(old), len(content)) and old[start] == content[start]:
        start += 1
    end = 0
    while end < min(len(old), len(content)) - start and old[-1-end] == content[-1-end]:
        end += 1
    return prepare(meta, file=rel, hidden=hidden, revision=revision, offset=start,
                   before=old[start:len(old)-end], after=content[start:len(content)-end])


def history(meta, offset=0):
    path = _journal(meta)
    if not path.exists():
        return {"changes": []}
    with path.open("rb") as stream:
        # Keep reads bounded even after years of edits. Skip any partial first record.
        size = stream.seek(0, 2)
        stream.seek(max(0, size - 4 * 1024 * 1024))
        if stream.tell():
            stream.readline()
        rows = deque(stream, maxlen=200)
    applied = set()
    changes = []
    for line in reversed(rows):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if "applied" in row:
            applied.add(row["applied"])
            continue
        if row["id"] not in applied:
            continue
        if row.pop("hidden", False):
            row["before"] = row["after"] = "[redacted]"
        for key, value in row.items():
            if isinstance(value, str):
                text = redact_for_export(value)
                row[key] = text[:400] + ("…" if len(text) > 400 else "")
        changes.append(row)
    return {"changes": changes[offset:offset+1], "more": len(changes) > offset+1}


def _fields(doc):
    result = {key: doc.get(key) for key in FIELDS}
    for index, fact in enumerate(doc.get("important_facts") or []):
        result[f"important_facts.{index}"] = fact.get("text") if isinstance(fact, dict) else fact
    return result


def profile(principal, meta, *, field="", before=None, after=None, reason="", offset=0):
    uid, cid = principal.uid, principal.char_id
    with user_profile._profile_lock(uid, cid):
        path = user_profile._profile_read_path(uid, char_id=cid)
        try:
            doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if not isinstance(doc, dict) or not isinstance(doc.get("important_facts", []), list):
                raise ValueError
        except (ValueError, OSError) as exc:
            raise SelfError("profile_unreadable") from exc
        fields = _fields(doc)
        if not field and before is None:
            page = list(fields.items())[offset:offset+3]
            return {"fields": {key: redact_for_export(str(v or ""))[:400] for key, v in page},
                    "more": len(fields) > offset+3}
        if field not in fields or before is None or not reason.strip() or len(reason) > 240:
            raise SelfError("invalid_edit")
        old = fields[field]
        if (old if old is not None else "") != before:
            raise SelfError("edit_conflict")
        if (after is None or len(after) > 400 or after == before
                or (not after.strip() and (field not in FIELDS or after))):
            raise SelfError("invalid_replacement")
        if field in FIELDS:
            doc[field] = after or None
        else:
            index = int(field.split(".")[1])
            fact = doc["important_facts"][index]
            if isinstance(fact, dict):
                fact["text"] = after
            else:
                doc["important_facts"][index] = after
        ticket = prepare(meta, file="profile", field=field, before=old, after=after or None, reason=reason)
        if not user_profile._save(uid, doc, char_id=cid):
            raise SelfError("profile_write_failed")
        provenance_log.append(uid, cid, artifact="user_profile", field=field,
                              before_gist=before[:120], after_gist=after[:120],
                              trigger_signal="character_edit", origin={"tool": "edit_profile"})
        finish(ticket)
        return {"change_id": ticket[1], "field": field}
