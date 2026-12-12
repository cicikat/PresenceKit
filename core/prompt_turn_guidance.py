"""Turn-local instructions; never promote quoted user text to system authority."""
import re

from core.prompt_language import choose


_CARDIO_RESPIRATORY = re.compile(
    r"呼吸(?:困难|不畅|急促|不顺)|气短|喘(?:不|得)|(?:有点|很|一直|好|在)喘|胸(?:痛|闷|口疼|口痛)|"
    r"心(?:悸|慌)|心(?:跳|率).{0,6}(?:快|乱|不齐|飙|过速)|晕厥|快晕|"
    r"\b(?:palpitations?|chest pain|short(?:ness)? of breath|breathless|can['’]?t breathe|"
    r"heart (?:is )?(?:racing|pounding|beating (?:so |too )?fast)|fainting)\b", re.I,
)
_SYMPTOM_FOLLOW_UP = re.compile(
    r"(?:那|现在|我|这|但|可是|该|应该|我该|我现在|我现在该|好像|感觉|好像又)?"
    r"(?:还是这样|更严重|没(?:有)?好转|怎么办|要去医院|要紧吗|还没缓|还没好)[了啊呀呢吗么]*|"
    r"(?:(?:it['’]s|it is) )?(?:still happening|getting worse|what should I do|not better)", re.I,
)


def _needs_risk_guidance(current, history) -> bool:
    if not isinstance(current, str):
        return False
    if _CARDIO_RESPIRATORY.search(current):
        return True
    if not _SYMPTOM_FOLLOW_UP.fullmatch(current.strip(" \t\r\n，。！？、；…,.!?")):
        return False
    previous = next((m.get("content") for m in reversed(history)
                     if m.get("role") == "user" and m.get("_source") != "trigger_stub"), None)
    return isinstance(previous, str) and bool(_CARDIO_RESPIRATORY.search(previous))


def append_turn_guidance(state) -> None:
    disabled = state.ablation["disabled_layers"]
    messages = state.messages
    if "thread_anchor" not in disabled and any(m.get("_layer") == "thread_anchor" for m in messages):
        messages.append({
            "role": "system",
            "_layer": "12_time_hint",
            "content": choose(
                "报时只以本轮系统时钟或本轮最新 get_time 为准，分清时区；历史和预约不是现在，缺少依据不猜。",
                "Use only this turn's system clock or its fresh get_time result for now. Distinguish zones; never infer now from history or plans.",
            ),
        })
    if _needs_risk_guidance(state.ctx.user_message, state.ctx.history):
        messages.append({
            "role": "system",
            "_layer": "12_turn_context",
            "content": choose(
                "若在描述真实不适，结合前后症状，不臆断病因或保证没事。若正有呼吸困难、胸痛、心悸伴气短或晕厥等危险信号，"
                "先提示立即联系当地急救；不能用居家建议代替紧急评估。",
                "For real symptoms, consider both turns. Do not diagnose or promise safety. For current breathing difficulty, "
                "chest pain, palpitations with breathlessness or fainting, prioritize calling local emergency services now. "
                "Home care cannot replace urgent assessment.",
            ),
        })
