"""
Impression loader — the only reader of data/dreams/{char_id}/impressions/{uid}.json.

Provides formatted text for reality prompt layer 6g_dream_impression.

Injection strategy: force the latest exited dream for a precise number of
reality turns, then retrieve only impressions relevant to the current topic.
Framing: explicit <梦境印象> XML tag with non-reality note; renders plot + vivid_lines
when present (D2 细粒度 schema), falls back to impression_text-only for legacy entries.
"""

import logging
import re
from core.data_paths import DEFAULT_CHAR_ID

logger = logging.getLogger(__name__)

_MAX_INJECT = 3
_PLOT_TOKEN_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")
_COMMON_BIGRAMS = {"我们", "你们", "他们", "这个", "那个", "还是", "只是", "已经", "好像", "什么", "怎么",
                   "我好", "像在", "在梦", "梦里", "梦中", "上次", "记得", "今天", "昨天", "看见", "听见", "时候", "一起"}

# Brief 90 §2 (contract ②): Mirror entries reflect a hidden-state signal — recall
# must be more subdued than sandbox. Only fires when the current-turn tag set
# intersects this frozenset (same trigger vocabulary as the Dream D4.5 gate).
_MIRROR_RECALL_TAGS: frozenset[str] = frozenset({"body_intimate", "physical_closeness", "emotion.deep"})
_MIRROR_FRAMING_PREFIX = "梦里残留的模糊感觉，不是事实："


def _entry_mode(imp: dict) -> str:
    """Backward-compat rule (Brief 90 §1): entries without a mode field predate
    the mode tag and must be treated as sandbox — no data migration."""
    mode = imp.get("mode")
    return mode if mode in ("sandbox", "mirror") else "sandbox"


def _tag_note(char_name: str) -> str:
    name = char_name or "角色"
    return f"以下是{name}做过的梦，不是现实发生的事；可以像记得一个梦一样自然提起，但绝不可当作真实经历复述为事实"


def _lines(imp: dict):
    for line in imp.get("vivid_lines") or []:
        if isinstance(line, str) and line.strip():
            yield "旧印象（未核实）", line.strip()
        elif isinstance(line, dict) and line.get("role") in ("user", "assistant"):
            yield ("用户原话" if line["role"] == "user" else "角色原话"), str(line.get("text") or "")


def _render_entry(imp: dict) -> str:
    """Render a single impression entry into human-readable text."""
    parts: list[str] = []

    plot = (imp.get("plot") or "").strip()
    impression_text = (imp.get("impression_text") or "").strip()

    if _entry_mode(imp) != "mirror":
        if plot:
            parts.append("梦境概括：" + plot)
        parts.extend(f"{label}：「{line}」" for label, line in _lines(imp) if line)
    if impression_text:
        # Always include the first-person overview as the final line
        parts.append("印象：" + impression_text)
    elif not parts:
        return ""

    text = "\n".join(parts)
    if _entry_mode(imp) == "mirror":
        # Mirror entries only ever reach render via the tag-gated recall path
        # (forced rounds exclude mirror — see load_impression_text) so this
        # framing prefix is unconditional here.
        text = _MIRROR_FRAMING_PREFIX + text
    return text


def _relevance_score(imp: dict, user_text: str, tags: set[str]) -> int:
    query = user_text.casefold()
    query_tags = {str(tag).strip().casefold() for tag in tags if str(tag).strip()}
    score = 0
    for raw_tag in imp.get("emotional_tags") or []:
        tag = str(raw_tag).strip().casefold()
        if tag and (tag in query or tag in query_tags):
            score += 4

    if query and _entry_mode(imp) == "sandbox":
        fields = [imp.get("plot"), imp.get("impression_text"), *(line for _, line in _lines(imp))]
        text = "\n".join(str(field).casefold() for field in fields if field)
        for size, points in ((4, 6), (3, 3), (2, 1)):
            hits = {
                chunk[i:i + size] for chunk in _PLOT_TOKEN_RE.findall(query)
                for i in range(len(chunk) - size + 1)
                if chunk[i:i + size] in text
                and all(chunk[j:j + 2] not in _COMMON_BIGRAMS for j in range(i, i + size - 1))
            }
            if hits:
                return score + points * len(hits)
    return score


def load_impression_text(
    uid: str,
    *,
    char_id: str = DEFAULT_CHAR_ID,
    char_name: str = "",
    forced_rounds_left: int | None = None,
    latest_dream_id: str = "",
    user_text: str = "",
    tags: set[str] | None = None,
    recall_enabled: bool = True,
) -> str:
    """
    Return formatted impression block for 6g injection.
    Empty string when no active impressions exist.
    """
    try:
        from core.dream.impression_store import get_active_impressions

        active = get_active_impressions(uid, char_id=char_id)
        if not active:
            return ""

        if forced_rounds_left is None:
            selected = [imp for imp in active if _entry_mode(imp) == "sandbox"][:_MAX_INJECT]  # compatibility for direct legacy callers
        elif forced_rounds_left > 0:
            # Brief 90 §2 (contract ②): mirror entries never participate in the
            # forced 3-round exit injection — only sandbox exits get it.
            selected = [
                imp for imp in active
                if imp.get("dream_id") == latest_dream_id and _entry_mode(imp) == "sandbox"
            ][:1]
        elif recall_enabled:
            # Brief 90 §2 (contract ②): mirror recall requires the current-turn
            # tag set to intersect _MIRROR_RECALL_TAGS — no matching tag, no
            # recall at all, regardless of topic/plot relevance. A gate match
            # alone is sufficient to surface (score floor), since mirror plot
            # text is force-emptied at write time (§1) and would otherwise
            # never clear the topic-bigram scoring sandbox entries rely on.
            query_tags = {str(t).strip() for t in (tags or set()) if str(t).strip()}
            mirror_gate_open = bool(query_tags & _MIRROR_RECALL_TAGS)
            scored = []
            for imp in active:
                if _entry_mode(imp) == "mirror":
                    if not mirror_gate_open:
                        continue
                    score = max(1, _relevance_score(imp, user_text, tags or set()))
                else:
                    score = _relevance_score(imp, user_text, tags or set())
                scored.append((score, imp))
            floor = max(1, max((s for s, _ in scored), default=0) / 2)
            selected = [
                imp for score, imp in sorted(
                    scored,
                    key=lambda item: (item[0], item[1].get("ts", 0.0)),
                    reverse=True,
                )
                if score >= floor
            ][:_MAX_INJECT]
        else:
            selected = []

        rendered: list[str] = []
        for imp in selected:
            text = _render_entry(imp)
            if text and text not in rendered:
                rendered.append(text)

        if not rendered:
            return ""

        body = "\n\n".join(rendered)
        return f'<梦境印象 note="{_tag_note(char_name)}">\n{body}\n</梦境印象>'
    except Exception as e:
        logger.warning(f"[impression_loader] uid={uid}: {e}")
        return ""


def has_active_impressions(uid: str, *, char_id: str = DEFAULT_CHAR_ID) -> bool:
    """D2 隔离用：本轮是否存在活跃梦境印象（fail-closed 返回 False）。"""
    try:
        from core.dream.impression_store import get_active_impressions

        return bool(get_active_impressions(uid, char_id=char_id))
    except Exception:
        return False
