"""Typed, invocation-local selectors. Resolving a selector never authorizes an operation."""
import re

from core import turn_evidence

KINDS = {"pin_id": "p", "result_id": "s", "task_id": "t", "sandbox_task_id": "t",
         "dossier_id": "d", "schedule_id": "a", "goal_id": "g", "space_id": "v",
         "item_id": "i", "artifact_id": "f", "document_id": "m", "event_id": "r"}
_HANDLE = re.compile(r"([pstdagvifmr])[A-Za-z0-9_-]{10}-\d+$")
_FIELD = re.compile(r"""(?<!\w)(?P<key>""" + "|".join(KINDS) +
                    r""")(["']?\s*[=：:]\s*["']?)([A-Za-z0-9_][A-Za-z0-9_.:/-]{1,255})""")
_OPAQUE = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|[0-9a-fA-F]{16,63})(?![0-9a-fA-F])")


def issue(refs, field, value):
    if not value or not isinstance(value, str) or refs.closed:
        return ""
    kind = KINDS.get(field, "x")
    if kind == "r":
        return value if value in refs.lookup else refs.issue([value])
    if value in refs.entities and refs.entities[value][0] == kind:
        return value
    pair = (kind, value)
    if pair not in refs.codes:
        name = f"{kind}{refs.nonce}-{len(refs.entities)+1}"
        refs.codes[pair] = name
        refs.entities[name] = pair
    return refs.codes[pair]


def project_identifiers(refs, text):
    def replace(match):
        field, sep, raw = match.groups()
        if raw in refs.entities or raw in refs.lookup:
            return match.group()
        return field + sep + issue(refs, field, raw)
    return _OPAQUE.sub(lambda m: issue(refs, "", m[0]), _FIELD.sub(replace, text))


def resolve_parameters(uid, char_id, args):
    """Only named identifier fields, never content, paths, hashes, call IDs or JSON bodies."""
    if not isinstance(args, dict) or not turn_evidence.presentation():
        return args
    refs = turn_evidence.current(uid, char_id)
    result = dict(args)
    for key in args.keys() & KINDS.keys():
        value = args[key]
        if key == "event_id" or not isinstance(value, str) or not _HANDLE.fullmatch(value):
            continue
        found = refs.entities.get(value) if refs and refs.pk21 else None
        if not found or found[0] != KINDS[key]:
            raise ValueError("reference_expired_or_wrong_type")
        result[key] = found[1]
    return result
