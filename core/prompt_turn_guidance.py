"""Turn-local instructions; never promote quoted user text to system authority."""
from core.prompt_language import choose


def append_turn_guidance(state) -> None:
    disabled = state.ablation["disabled_layers"]
    messages = state.messages
    if "thread_anchor" not in disabled and any(m.get("_layer") == "thread_anchor" for m in messages):
        messages.append({
            "role": "system",
            "_layer": "12_time_hint",
            "content": choose(
                "报时只以本轮系统时钟或最新 get_time 为准，分清时区；历史和预约不是现在，缺少依据不猜。",
                "Use only this turn's system clock or latest get_time for now. Distinguish zones; never infer now from history or plans.",
            ),
        })
