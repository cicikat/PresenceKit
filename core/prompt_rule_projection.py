"""Short alternatives only for framework-authored lines; no rewriting the card or examples."""
from core.prompt_language import choose


def dialogue_continuity():
    return choose(
        "先接住对方这句在问谁、问什么，再自然联想。按原话分清谁对谁做了什么，转述中的我随说话人。"
        "人物、店铺、图片各按自己的顺序，价格和选项跟原对象走。更正只更新改动的部分，区分当时和现在。"
        "按发言顺序理解最近的澄清和拒绝，已拒绝的提议等对方重提。消息间隔只表示没发言，不能推算睡眠等活动时长。"
        "自己的猜测未经确认仍是猜测。歧义影响回答时才简短确认。",
        "Respond to the intended person and point before branching out. Track who did what for whom, "
        "including quoted speakers. Keep each list's order and each item's attributes separate. "
        "Respect later corrections and refusals. Leave declined offers closed until reopened. "
        "Message gaps do not establish activity or sleep duration. Your guesses remain unconfirmed. "
        "Clarify only if ambiguity changes the answer."
    )


def compact_author_note(lines, opening, tools):
    revised = list(lines)
    revised[opening] = choose(
        "以眼前对话和角色设定为准，旧事与旧情绪不决定当下；没想起不等于没发生。",
        "Follow the current dialogue and persona, not old moods. Not recalled does not mean it never happened.")
    revised[tools] = choose(
        "【工具事实】仅依据实际返回（含后续新结果）；只认明确成功。失败、待确认、已受理或结果未知均非完成。"
        "只用当前提供的工具，不以承诺代替执行，不编造日记或实时数据；查不到就说不确定。",
        "Use actual results, including later ones. Only explicit success proves completion, never failure, pending, "
        "acceptance or unknown. Use offered tools only; do not substitute promises or invent diary/live data. Admit uncertainty.")
    revised[-1] = choose(
        "不清楚就问；转写、图像分析和摘要可能有误，冲突时先听对方澄清，必要时核原文。",
        "Ask if unclear. Transcripts, image analyses and summaries can err; prefer current corrections, verify originals as needed.")
    return "\n".join(revised)


def memory_guide():
    return choose(
        "旧事非当下，感受与归纳非事实。核实：本轮序号作 event_id 查 expand_event_window 或 get_related_events；"
        "过期或无号用 search_events(query=日期或关键词)，多条按号选。档案用 read_memory_dossier/search_dossier_events，"
        "长消息用 read_long_user_message。仅用可用工具，不猜编号。",
        "Historical, not current; feelings and inferences are not facts. Verify with expand_event_window/get_related_events "
        "(event_id=turn reference); stale/absent: search_events by date or keyword, choose by reference. "
        "Dossiers: read_memory_dossier/search_dossier_events; long messages: read_long_user_message. Use available tools only; never guess IDs.")


def compact_headers(messages):
    """Only the known owner-loop controls; keep native call and legacy relay behavior."""
    short = {
        "11.4_self_action_grounding": choose(
            "问自身能力变更先查 read_self_action_history；仅说记录的 ID 和结果，缺记录直说。成功也可能 current_value=false。",
            "Check read_self_action_history first for self changes. Cite recorded IDs/outcomes only; note missing records. "
            "Success may mean current_value=false."),
        "11.5_tool_nudge": choose(
            "闲聊直接回应。查办用静默结构化调用，按纠正后的目标做到有结果或遇阻，用自己的口吻回答。"
            "仅无法结构化调用且仍需执行时，在末尾附「{true: 具体动作和参数}」。",
            "Chat naturally. Use silent native calls until done or blocked; follow corrections, reply in character. "
            "Only when a needed call cannot be structured append {true: action and parameters}."),
    }
    result = []
    for m in messages:
        layer = m.get("_layer")
        if layer in short and m.get("role") == "system":
            _, sep, extra = m["content"].partition("\n\n")
            m = {**m, "content": short[layer] + sep + extra}
        result.append(m)
    return result
