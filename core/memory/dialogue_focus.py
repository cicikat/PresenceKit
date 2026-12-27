"""Select original utterances by local overlap. Never infer or persist relationships."""
import re
import unicodedata
from collections import Counter

from core.text_match import ngram_tokens

# Shared question wording is poor evidence for selecting one of several subjects.
_QUESTION = re.compile(
    r"多少钱|多少|在哪[里儿]?|怎么样|怎么|什么|哪个|几个|几位|是谁的|是谁|谁|"
    r"还记得|记不记得|你觉得|之前|刚才|到底|那个|这个|是不是|来着|一下|"
    r"\b(?:how much|where|when|who|what|which|the|was|is|did|does|and|for)\b", re.I)
_PARTICLES = re.compile(r"[的了吗呢啊呀吧嘛？?，,。！!\s]+")
_GENERIC = {"套餐", "价格", "费用", "时间", "地址", "位置", "东西", "那家", "这家"}


def _normal(text):
    return unicodedata.normalize("NFKC", text).casefold() if isinstance(text, str) else ""


def query_terms(text):
    normalized = _normal(text)[-512:]
    parts = _PARTICLES.split(_QUESTION.sub(" ", normalized))
    return ngram_tokens(" ".join(parts)) - _GENERIC


def current_question(rows):
    return next((m.get("content") for m in reversed(rows)
                 if m.get("_layer") == "12_user_message" and m.get("role") == "user"), "")


def matches(terms, text):
    if not terms:
        return set()
    value = _normal(text)
    if len(terms) < 32:
        return {t for t in terms if t in value}
    return terms.intersection(ngram_tokens(value))


def turn_scores(groups, question):
    """Prefer distinctive, longer overlaps. Count a repeated name only once per turn."""
    terms = query_terms(question)
    if not terms:
        return {}
    hits, frequency = {}, Counter()
    for i, group in enumerate(groups):
        found = {}
        for row in group:
            weight = 1.1 if row.get("role") == "user" else 1.0
            for term in matches(terms, row.get("content")):
                found[term] = max(found.get(term, 0), weight)
        if found:
            hits[i] = found
            frequency.update(found.keys())
    scores = {i: sum((len(t) - 1) ** 2 * found[t] / frequency[t] for t in sorted(found))
              for i, found in hits.items()}
    # A correction often omits the subject. Preserve the adjacent source turn
    # and correction in chronological order without assigning either a new subject.
    from core.memory.turn_interpretation import interpret_turn
    for i, score in list(scores.items()):
        if i + 1 >= len(groups) or i + 1 in hits:
            continue
        following = next((row.get("content") for row in groups[i+1] if row.get("role") == "user"), "")
        if following and interpret_turn(following).get("speech_act") == "correction":
            scores[i+1] = score * 0.99
    return scores
