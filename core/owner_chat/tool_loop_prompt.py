"""Turn-local tool directions, evidence and voice. No execution or permission changes."""
import json

from core.prompt_language import text as _pt
from core.tool_grounding import grounding_message, required_from_messages


def without_loop_instructions(messages):
    """Drop stale directions on re-entry and when the closing model has no tools."""
    return [m for m in messages if m.get("_layer") not in {"11.5_tool_nudge", "11.6_tool_discovery"}]


def _voice_reanchor(char_id: str) -> str:
    """Brief 28 · tool loop 收尾锚定：工具轮之后主生成容易滑进"报告腔"，
    用这条静态 system 提示把声音收回角色本身。char_name 走 get_char_name()，
    禁字面角色名（硬性规则8）。"""
    from core.character_name_provider import get_char_name
    char_name = get_char_name(char_id)
    return (
        f"工具用完了。接下来只以{char_name}的声音回复，"
        "把查到的东西揉进你自己的话里，不要报告腔、不要罗列。"
    )


def nudge_enabled(cfg):
    """Legacy text is a truthy switch, not an operator-supplied instruction."""
    return bool(cfg.get("nudge_hint", True))


def nudge_text(mcp_opaque_params_note=""):
    return (
        _pt('闲聊直接回应。需要查询或办事时，用结构化调用做到有结果或遇到阻碍；对方纠正时按新目标继续。调用在系统内部静默完成，不是说给对方听的台词。用自己的口吻回应实际结果。仅在无法结构化调用时，才在末尾附「{true: 具体动作和参数}」；不需要再调用工具时什么都不加。')
        + ("\n\n" + mcp_opaque_params_note if mcp_opaque_params_note else "")
    )


def prepare_loop_messages(messages, *, loop_context, uid, char_id, discovery, image_hint,
                          media_refs, tool_call_required, required_tool_names,
                          self_management_context, tool_names, cfg, mcp_opaque_params_note):
    loop_msgs = without_loop_instructions(messages)
    context_layers = {
        message.get("_layer") for message in loop_context["messages"] if message.get("_layer")
    }
    if context_layers:
        loop_msgs = [message for message in loop_msgs if message.get("_layer") not in context_layers]
    for context_message in loop_context["messages"]:
        placement = context_message.get("_loop_placement")
        message = {key: value for key, value in context_message.items() if key != "_loop_placement"}
        if placement == "prepend":
            loop_msgs.insert(0, message)
        elif placement != "after_nudge":
            loop_msgs.insert(max(0, len(loop_msgs) - 1), message)
    from core.tool_audit import is_recap_request, query as query_tool_audit
    latest_user_text = next((item.get("content") for item in reversed(messages)
                             if item.get("role") == "user" and isinstance(item.get("content"), str)), "")
    if is_recap_request(latest_user_text):
        from core.self_management.store import query_audit
        tool_receipts = query_tool_audit(uid, char_id, time_range="7d", limit=30)
        self_receipts = query_audit(uid, char_id, time_range="7d")[:20]
        recap = json.dumps({"tool_calls": tool_receipts, "self_changes": self_receipts}, ensure_ascii=False)
        loop_msgs.insert(0, {"role": "system", "_layer": "11.4_tool_audit_grounding", "content": (
            "Recorded actions for this owner and character follow. Use these receipts before claiming what you did. "
            "The list is bounded; if a specific action is absent, say the available audit does not show it. "
            "Do not invent capability names, outcomes, or parameters. " + recap[:6000]
        )})
    hints = [discovery.guidance()] if discovery.groups.keys() - discovery.loaded else []
    if image_hint:
        hints.append(image_hint)
    if hints:
        loop_msgs.insert(0, {"role": "system", "_layer": "11.6_tool_discovery",
                             "content": "\n".join(hints)})
    image_refs = [
        ref for ref in (media_refs or [])
        if isinstance(ref, dict) and ref.get("kind") == "image" and ref.get("sha256")
    ]
    if image_refs:
        loop_msgs.insert(0, {"role": "system", "content": (
            _pt('本轮收到的图片可再次读取。需要更仔细查看时调用 reread_image；若本轮提供了固定角色形象参考图的工具，可根据对话判断图片是否用于今后生成自己的形象，合适时用下列指纹固定。不要猜测或编造指纹：\n') + "\n".join(
                f"- {ref.get('filename', 'image')}: {ref['sha256']}" for ref in image_refs[-8:]
            )
        ), "_layer": "11.3_image_references"})
    if tool_call_required and not required_from_messages(loop_msgs):
        _grounding = grounding_message(
            required=True,
            tool_names=required_tool_names,
        )
        if _grounding:
            loop_msgs.insert(max(0, len(loop_msgs) - 1), _grounding)
    if self_management_context is not None:
        loop_msgs.insert(0, {"role": "system", "content": (_pt('可自主管理的功能状态：') + f'{json.dumps(self_management_context, ensure_ascii=False)}' + _pt('。需要时先加载self_management，再用manage_self_capability调整这些ID；携带当前revision和新的action_id，执行后读取有效状态确认结果。冻结、未授权或不在清单中的开关不能自行开启。')), "_layer": "11.4_self_management"})
    if "read_self_action_history" in tool_names:
        loop_msgs.insert(0, {"role": "system", "content": (
            "When asked what Self Capability changes you made or which failed, read_self_action_history first. "
            "State only recorded capability IDs and outcomes; if the audit has no matching entry, say so. "
            "A successful operation can leave current_value=false."
        ), "_layer": "11.4_self_action_grounding"})
    # 工具意愿软提示（Brief 29 · 5，Brief 28 补丁；Brief 120 补充尾部花括号约定，
    # Brief 122 补充"调用过程本身不入台词"）：利用 recency 位置，插在用户消息
    # 之前；只在 loop 首步注入一次，不进 short_term history（loop_msgs 本就是
    # 一次性副本）。
    #
    # Brief 249：builder 的工具事实规则适用于后续每一步实际返回结果；
    # 不再用整轮“无工具结果”的禁令，再依赖本软提示提供例外。
    # nudge 只负责调用意愿/relay 表达，不授予能力，也不构成完成证据。
    #
    # Brief 122：用户说"去调用工具玩一下"这类话时，模型容易把"调用工具"本身
    # 当成一个可以叙述的动作——尤其 roleplay 风格本来就鼓励把动作写进（）——
    # 于是把工具名/参数/调用格式当台词或动作描写念出来，而不是真的走结构化
    # tool_calls。工具的 description/参数说明是写给"决策该不该调、传什么参数"
    # 用的内部资料，不是要转述给对方的台词，必须显式划清。
    if nudge_enabled(cfg) and loop_msgs:
        loop_msgs.insert(len(loop_msgs) - 1, {
            "role": "system",
            "content": nudge_text(mcp_opaque_params_note),
            "_layer": "11.5_tool_nudge",
        })
    for context_message in loop_context["messages"]:
        if context_message.get("_loop_placement") == "after_nudge":
            message = {key: value for key, value in context_message.items() if key != "_loop_placement"}
            loop_msgs.insert(max(0, len(loop_msgs) - 1), message)

    return loop_msgs
