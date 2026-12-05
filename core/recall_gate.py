import re

# 硬名单：整句仅由这些构成时视为 backchannel。保守起步，宁漏勿误伤。
_BACKCHANNEL = {
    "嗯", "嗯嗯", "嗯嗯嗯", "嗯哼", "唔", "哦", "噢", "哦哦", "噢噢",
    "好", "好的", "好吧", "好滴", "行", "成", "ok", "okk", "okok",
    "在", "在的", "哈", "哈哈", "哈哈哈", "嘿", "诶", "唉",
    "咪", "喵", "知道了", "晓得了", "收到", "懂了", "嗯呐",
}
# 允许单字符重复成 backchannel 的字符集（嗯嗯嗯/哈哈哈/喵喵喵）
_REPEAT_CHARS = set("嗯哦噢唔哈喵咪诶唉嘿啊")


def should_skip_recall(text: str, *, has_reply_context: bool = False,
                       has_active_thread: bool = False,
                       has_open_items: bool = False,
                       recall_policy: str = "seed") -> tuple[bool, str]:
    """本轮是否跳过主召回（批次 01 / 工单 §5.2）。

    low-information 只在「无引用、无主线承接、无未完成事项」时才跳过：
    短句追问（「真的吗？」「这个呢」）若带有效 reply_context、当前有
    active thread 或线程里有未完成事项，必须照常召回。recall_policy
    ="none" 是调用方显式策略，优先级最高，任何情况下都跳过。
    返回 (是否跳过, 原因) 供 recall trace 诊断落盘。
    """
    if recall_policy == "none":
        return True, "policy_none"
    if has_reply_context:
        return False, "reply_context_present"
    if has_active_thread:
        return False, "active_thread_present"
    if has_open_items:
        return False, "open_items_present"
    if is_low_information(text or ""):
        return True, "low_information"
    return False, "information_sufficient"


def is_low_information(text: str) -> bool:
    """整句去标点/空白/emoji 后，若全是 backchannel 或单字符重复，则视为低信息轮。"""
    if not text:
        return True
    s = re.sub(r"[\s\W_]+", "", text, flags=re.UNICODE)
    if not s:
        return True
    if s in _BACKCHANNEL:
        return True
    if len(set(s)) == 1 and s[0] in _REPEAT_CHARS:
        return True
    return False
