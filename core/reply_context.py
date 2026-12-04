"""
reply_context — 引用回复(reply_to)的结构化核验、Prompt 渲染与落盘 sidecar。

desktop / mobile / owner-turn 共用契约（请求不变）：
    reply_to: {text: str, ts: float, message_id?: str, focus_text?: str, segment_index?: int}

边界（2026-12-03 引用回复彻底解法第一步）：
- 请求与检索只消费纯净 user_text；引用内容不再拼进用户消息正文，
  不再随 message 污染 probe / 向量检索 / 落盘。
- 核验与渲染只发生在本模块：resolve_reply_context() 产出结构化上下文，
  render_reply_context() 的产物只供 prompt_builder 的独立层
  （12_turn_context / 9_history 拼接）使用；护栏文案绝不落盘到用户正文。
- 落盘只存 sidecar（reply_sidecar() 的形状）：
  {text, ts, message_id?, author?, verification_status}，分别写
  user_event.raw_payload_json["reply_to"]、short_term 条目的 reply_to
  字段、GET /chat-log 的 entry["reply_to"]。

三态：
- verified：台账查到、未 tombstone、非隔离来源 → 服务端权威作者/时间/
  原文（防客户端伪造：客户端自报的 text/ts 一律不采信）。
- unverified：台账查不到（如早于 event_store 的老 .md 历史、孤立来源），
  但客户端 text(+ts) 合法 → 降级使用客户端片段，明确标注未经核验。
- unavailable：确定已被 tombstone/撤回隐藏，或带 message_id 却无任何
  可用片段 → 仅 Prompt 独立层注入护栏，正文与 sidecar 都不含引用原文。

校验失败（无 message_id 且 text/ts 非法）一律静默降级为普通消息（返回
None），不抛异常——引用回复是体验增强，不应打断整轮对话。
"""

from __future__ import annotations

import math
import re
import time
from datetime import datetime

_MAX_TEXT_LEN = 200
# 允许的未来时间容差：抵消客户端/服务端小幅时钟偏差，不代表真的接受"未来消息"。
_FUTURE_TOLERANCE_SEC = 5.0

VERIFIED = "verified"
UNVERIFIED = "unverified"
UNAVAILABLE = "unavailable"
_STATUSES = frozenset({VERIFIED, UNVERIFIED, UNAVAILABLE})


def format_relative_time(ts: float, now: float | None = None) -> str:
    """把时间戳格式化为「今天 HH:MM」/「N 天前」/「M月D日」。

    按自然日边界判定（非按 24h 滚动窗口）：
    - 与 now 同一天 → 今天 HH:MM
    - 相差 1-6 个自然日 → N 天前
    - 相差 >=7 个自然日 → M月D日
    """
    if now is None:
        now = time.time()
    dt = datetime.fromtimestamp(ts)
    now_dt = datetime.fromtimestamp(now)
    delta_days = (now_dt.date() - dt.date()).days
    if delta_days <= 0:
        return f"今天 {dt.strftime('%H:%M')}"
    if delta_days <= 6:
        return f"{delta_days}天前"
    return f"{dt.month}月{dt.day}日"


def _valid_client_fragment(reply_to: dict, now: float | None) -> tuple[str, float] | None:
    """客户端自报片段的合法性校验（旧引用路径的原规则，不放宽）。"""
    text = reply_to.get("text")
    ts = reply_to.get("ts")
    if not isinstance(text, str) or not text.strip():
        return None
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return None
    ts = float(ts)
    if now is None:
        now = time.time()
    if not math.isfinite(ts) or ts < 0 or ts > now + _FUTURE_TOLERANCE_SEC:
        return None
    return text.strip()[:_MAX_TEXT_LEN], ts


def resolve_reply_context(
    reply_to: dict | None,
    now: float | None = None,
    *,
    user_id=None,
    char_id=None,
) -> dict | None:
    """把请求 reply_to 核验为结构化引用上下文；无引用/完全非法返回 None。

    返回内部上下文 dict：{text, ts, message_id, author, verification_status,
    datetime}。落盘/下发前用 reply_sidecar() 收敛为契约形状。
    """
    if not isinstance(reply_to, dict):
        return None
    message_id = reply_to.get("message_id")
    if not isinstance(message_id, str) or not message_id.strip():
        message_id = None
    else:
        message_id = message_id.strip()

    if message_id and user_id is not None and char_id is not None:
        from core.memory.scope import MemoryScope

        scope = MemoryScope.reality_scope(str(user_id), char_id)
        event = None
        try:
            from core.tools.message_context import get_message_event, message_item

            event = get_message_event(scope, message_id)
        except Exception:
            event = None
        if event is not None and event.get("tombstoned"):
            # 确定已撤回：客户端片段也不得复活它。
            return {
                "text": "",
                "ts": None,
                "message_id": message_id,
                "author": None,
                "verification_status": UNAVAILABLE,
                "datetime": None,
            }
        if event is not None:
            item = message_item(event)
            raw_visible_text = str(event.get('visible_text') or event.get('memory_text') or '')
            full_text = raw_visible_text
            # verified_focus 必须对齐客户端真实展示气泡：用仅剥离渲染标签的
            # 展示态原文校验，含长括号动作的原文也不得被脱敏文本顶替；
            # _source_text_hash 则继续用脱敏文本，与 short_term 存储口径一致。
            visible_for_focus = raw_visible_text
            if item['author'] == 'assistant':
                from core.memory.short_term import _sanitize_assistant_message
                from core.response_processor import strip_render_tags
                visible_for_focus = strip_render_tags(raw_visible_text)
                full_text = strip_render_tags(_sanitize_assistant_message(raw_visible_text, uid=str(user_id)))
            from core.reply_focus import verified_focus, text_fingerprint
            return {
                "text": str(item["text"])[:_MAX_TEXT_LEN],
                "ts": float(item["timestamp"]),
                "message_id": str(item["message_id"]),
                "author": "user" if item["author"] == "user" else "assistant",
                "verification_status": VERIFIED,
                "datetime": str(item["datetime"]),
                '_source_turn_id': item['turn_id'],
                '_source_text_hash': text_fingerprint(full_text),
                **verified_focus(visible_for_focus, reply_to),
            }
        # 区分「确定已撤回」与「只是查不到」：原始事件存在且 tombstone →
        # unavailable，客户端片段也不得复活它；其余（不存在/隔离来源/
        # 非消息类）落入未核验降级。
        try:
            from core.memory import event_query

            raw = event_query.get_event(scope, message_id, include_isolated=True)
        except Exception:
            raw = None
        if raw is not None and raw.get("tombstoned"):
            return {
                "text": "",
                "ts": None,
                "message_id": message_id,
                "author": None,
                "verification_status": UNAVAILABLE,
                "datetime": None,
            }

    fragment = _valid_client_fragment(reply_to, now)
    if fragment is not None:
        text, ts = fragment
        return {
            "text": text,
            "ts": ts,
            "message_id": message_id,
            "author": None,
            "verification_status": UNVERIFIED,
            "datetime": None,
        }
    if message_id:
        # 声称引用了某条消息，却既核验不到、也无合法片段可用。
        return {
            "text": "",
            "ts": None,
            "message_id": message_id,
            "author": None,
            "verification_status": UNAVAILABLE,
            "datetime": None,
        }
    return None


def normalize_reply_sidecar(value) -> dict | None:
    """校验/收敛一个 sidecar 形状的 dict（存储读回、history 条目、下发前）。

    只接受契约字段；形状不对返回 None。
    """
    if not isinstance(value, dict):
        return None
    status = value.get("verification_status")
    if status not in _STATUSES:
        return None
    text = value.get("text")
    if not isinstance(text, str):
        text = ""
    sidecar: dict = {"text": text[:_MAX_TEXT_LEN]}
    ts = value.get("ts")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and math.isfinite(float(ts)):
        sidecar["ts"] = float(ts)
    message_id = value.get("message_id")
    if isinstance(message_id, str) and message_id:
        sidecar["message_id"] = message_id
    author = value.get("author")
    if author in ("user", "assistant"):
        sidecar["author"] = author
    sidecar["verification_status"] = status
    if status == VERIFIED:
        focus = value.get('focus_text')
        if isinstance(focus, str) and focus.strip():
            sidecar['focus_text'] = focus.strip()[:_MAX_TEXT_LEN]
            index = value.get('segment_index')
            if isinstance(index, int) and not isinstance(index, bool) and index >= 0:
                sidecar['segment_index'] = index
    return sidecar


def reply_sidecar(context: dict | None) -> dict | None:
    """把 resolve 的内部上下文（或已存 sidecar）收敛为落盘/下发契约形状。"""
    if not context:
        return None
    return normalize_reply_sidecar(context)


def _iso_from_ts(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).astimezone().isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def render_reply_context(context: dict | None, *, in_recent_history: bool = False) -> str:
    """把结构化引用上下文渲染为 Prompt 独立层文本（只进 prompt，绝不落盘）。

    接受 resolve_reply_context() 的内部上下文或 reply_sidecar() 形状。
    """
    sidecar = normalize_reply_sidecar(context)
    if sidecar is None and isinstance(context, dict):
        # 内部上下文带 datetime 等额外字段时 normalize 已足够；此处仅兜底。
        return ""
    if sidecar is None:
        return ""
    status = sidecar["verification_status"]
    if status == VERIFIED:
        focus = sidecar.get('focus_text')
        message_id = sidecar.get('message_id', '')
        read_hint = f'如需完整上下文，可调用 read_message_context(message_id="{message_id}") 或 expand_event_window 回读原文。' if message_id else ''
        if focus and in_recent_history:
            return f'用户针对已在当前对话历史中的回复（message_id={message_id}）重点回应这一句：「{focus}」'
        if focus:
            return (f'用户引用了更早一条回复（时间={_iso_from_ts(sidecar.get("ts"))}，message_id={message_id}），'
                    f'重点回应其中这句：「{focus}」（原条短预览「{sidecar["text"]}」）。{read_hint}')
        author = "用户" if sidecar.get("author") == "user" else "角色"
        when = ""
        if isinstance(context, dict) and isinstance(context.get("datetime"), str) and context["datetime"]:
            when = context["datetime"]
        elif sidecar.get("ts") is not None:
            when = _iso_from_ts(sidecar["ts"])
        head = f"用户引用回复：作者={author}"
        if when:
            head += f"，时间={when}"
        if sidecar.get("message_id"):
            head += f"，message_id={sidecar['message_id']}"
        return head + f"，原文「{sidecar['text']}」" + (read_hint if not in_recent_history else '')
    if status == UNVERIFIED:
        return (
            "用户引用了一段消息，但此引用未在台账核验，仅为用户提供的片段；"
            "请勿臆测其作者、时间或额外上下文。引用原文「"
            + sidecar["text"]
            + "」"
        )
    return (
        "用户引用的消息锚点不可核验（可能已被撤回、裁剪或不属于当前对话），"
        "请勿猜测作者、时间或上下文，也不要假装看到了被引用的内容。"
    )


# ── legacy 脏前缀剥离（/chat-log 兜底解析专用）────────────────────────────
# 本模块改版前，前缀直接拼进用户正文落盘；已写进历史 .md / 旧 user_event
# visible_text 的存量数据靠这里在读取投影时剥离，并尽量还原为 sidecar。

_LEGACY_VERIFIED_RE = re.compile(
    r"^用户引用回复：作者=(用户|角色)，时间=([^，\n]+)(?:，message_id=([^，\n]+))?，原文「([\s\S]*?)」："
)
_LEGACY_UNVERIFIED_RE = re.compile(
    r"^用户引用回复：旧引用无稳定锚点，作者未经核验，客户端时间=([^，\n]+)，原文「([\s\S]*?)」："
)
_LEGACY_UNAVAILABLE_RE = re.compile(
    r"^用户引用的消息锚点不可核验（[^）]*），请勿猜测作者、时间或上下文："
)
_LEGACY_OLDEST_RE = re.compile(
    r"^用户回复了你(?:今天 \d{2}:\d{2}|\d+天前|\d+月\d+日)发送的这条消息「([\s\S]*?)」："
)


def _epoch_from_iso(value: str) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, TypeError):
        return None


def strip_legacy_reply_prefix(user_text: str) -> tuple[str, dict | None]:
    """剥离一条旧脏前缀，返回 (纯净正文, 还原出的 sidecar 或 None)。

    只剥消息最开头的一条已知前缀；正文中间出现的同形文字是用户原话，不动。
    不可核验变体当年没有保存引用原文，还原为 text="" 的 unavailable。
    """
    if not isinstance(user_text, str) or not user_text:
        return user_text, None
    match = _LEGACY_VERIFIED_RE.match(user_text)
    if match:
        sidecar: dict = {
            "text": match.group(4)[:_MAX_TEXT_LEN],
            "author": "user" if match.group(1) == "用户" else "assistant",
            "verification_status": VERIFIED,
        }
        if match.group(3):
            sidecar['message_id'] = match.group(3)
        ts = _epoch_from_iso(match.group(2))
        if ts is not None:
            sidecar["ts"] = ts
        return user_text[match.end():], normalize_reply_sidecar(sidecar)
    match = _LEGACY_UNVERIFIED_RE.match(user_text)
    if match:
        sidecar = {
            "text": match.group(2)[:_MAX_TEXT_LEN],
            "verification_status": UNVERIFIED,
        }
        ts = _epoch_from_iso(match.group(1))
        if ts is not None:
            sidecar["ts"] = ts
        return user_text[match.end():], normalize_reply_sidecar(sidecar)
    match = _LEGACY_UNAVAILABLE_RE.match(user_text)
    if match:
        return user_text[match.end():], {
            "text": "",
            "verification_status": UNAVAILABLE,
        }
    match = _LEGACY_OLDEST_RE.match(user_text)
    if match:
        return user_text[match.end():], {
            "text": match.group(1)[:_MAX_TEXT_LEN],
            "verification_status": UNVERIFIED,
        }
    return user_text, None
