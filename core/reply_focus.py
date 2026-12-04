"""Server-owned bubble focus and conservative recent-history identity matching."""
import hashlib


def _normalized(value):
    return ''.join(value.split())


def text_fingerprint(value):
    return hashlib.sha256(_normalized(value).encode('utf-8')).hexdigest()


def _slice(text, focus):
    indexed = [(i, c) for i, c in enumerate(text) if not c.isspace()]
    needle = _normalized(focus)
    if not needle:
        return None
    at = ''.join(c for _, c in indexed).find(needle)
    if at < 0:
        return None
    return text[indexed[at][0]:indexed[at + len(needle) - 1][0] + 1][:200]


def verified_focus(full_text, request):
    from core.response_processor import split_reply_bubbles
    parts = split_reply_bubbles(full_text)
    index = request.get('segment_index')
    valid_index = isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(parts)
    focus = request.get('focus_text')
    if isinstance(focus, str) and focus.strip():
        focus = focus.strip()[:200]
        if valid_index:
            authoritative = _slice(parts[index], focus)
            if authoritative is not None:
                return {'focus_text': authoritative, 'segment_index': index}
        for actual_index, part in enumerate(parts):
            authoritative = _slice(part, focus)
            if authoritative is not None:
                return {'focus_text': authoritative, 'segment_index': actual_index}
        authoritative = _slice(full_text, focus)
        return {'focus_text': authoritative} if authoritative else {}
    if valid_index and 'focus_text' not in request:
        return {'focus_text': parts[index][:200], 'segment_index': index}
    return {}


def in_recent_history(context, history):
    if not context or context.get('verification_status') != 'verified':
        return False
    message_id = context.get('message_id', '')
    turn_id = context.get('_source_turn_id')
    if not turn_id and isinstance(message_id, str) and message_id.endswith((':assistant', ':user')):
        turn_id = message_id.rsplit(':', 1)[0]
    for item in history:
        if item.get('_source') == 'trigger_stub' or item.get('role') not in {'user', 'assistant'}:
            continue
        if item.get('role') != context.get('author'):
            continue
        if turn_id and (item.get('_turn_id') or item.get('turn_id')) == turn_id:
            return True
        if message_id and (item.get('message_id') or item.get('event_id')) == message_id:
            return True
        if context.get('_source_text_hash') == text_fingerprint(item.get('content', '')):
            return True
    return False
