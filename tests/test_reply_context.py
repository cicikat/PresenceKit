"""core.reply_context 单测（引用回复结构化核验 + Prompt 渲染 + sidecar）。

迁移说明（2026-12-03 引用回复彻底解法第一步）：旧契约把前缀字符串拼进
用户正文（build_reply_prefix / apply_reply_prefix），本文件原断言全部针对
该字符串形状。新契约下同一批语义改由 resolve_reply_context 的三态结构
化上下文 + render_reply_context 的 Prompt 层渲染承载，逐条对应迁移，
校验规则（text/ts 合法性、200 字截断、未来时间容差）一条未放宽。
"""

from datetime import datetime

from core.reply_context import (
    format_relative_time,
    render_reply_context,
    reply_sidecar,
    resolve_reply_context,
)


class TestFormatRelativeTime:
    def test_today(self):
        now = datetime(2026, 7, 19, 15, 0, 0).timestamp()
        ts = datetime(2026, 7, 19, 9, 30, 0).timestamp()
        assert format_relative_time(ts, now) == "今天 09:30"

    def test_one_to_six_days_ago(self):
        now = datetime(2026, 7, 19, 12, 0, 0).timestamp()
        ts = datetime(2026, 7, 16, 12, 0, 0).timestamp()
        assert format_relative_time(ts, now) == "3天前"

    def test_seven_days_or_more_uses_date(self):
        now = datetime(2026, 7, 19, 12, 0, 0).timestamp()
        ts = datetime(2026, 7, 12, 8, 0, 0).timestamp()  # 恰好 7 天前，边界值
        assert format_relative_time(ts, now) == "7月12日"


class TestResolveUnverified:
    """无 message_id 的客户端片段：旧「作者未经核验」前缀 → unverified 态。"""

    def test_valid_reply_to_resolves_unverified(self):
        now = datetime(2026, 7, 19, 12, 0, 0).timestamp()
        ts = datetime(2026, 7, 19, 9, 0, 0).timestamp()
        context = resolve_reply_context({"text": "早上好呀", "ts": ts}, now)
        assert context is not None
        assert context["verification_status"] == "unverified"
        assert context["text"] == "早上好呀"
        assert context["ts"] == ts
        # 渲染层明确标注未经核验（对应旧前缀的「作者未经核验」语义）。
        rendered = render_reply_context(context)
        assert "未在台账核验" in rendered and "早上好呀" in rendered

    def test_missing_reply_to(self):
        assert resolve_reply_context(None) is None

    def test_non_dict_reply_to(self):
        assert resolve_reply_context("not a dict") is None

    def test_empty_text_downgrades(self):
        assert resolve_reply_context({"text": "  ", "ts": time_now()}) is None

    def test_missing_text_downgrades(self):
        assert resolve_reply_context({"ts": time_now()}) is None

    def test_negative_ts_downgrades(self):
        assert resolve_reply_context({"text": "hi", "ts": -5}) is None

    def test_future_ts_downgrades(self):
        now = time_now()
        assert resolve_reply_context({"text": "hi", "ts": now + 3600}, now) is None

    def test_non_numeric_ts_downgrades(self):
        assert resolve_reply_context({"text": "hi", "ts": "not-a-number"}) is None

    def test_bool_ts_downgrades(self):
        # isinstance(True, int) is True in Python; must be explicitly excluded.
        assert resolve_reply_context({"text": "hi", "ts": True}) is None

    def test_long_text_is_truncated(self):
        now = time_now()
        context = resolve_reply_context({"text": "a" * 500, "ts": now - 10}, now)
        assert context is not None
        # 引用片段截断到恰好 200 字（与旧前缀契约一致）。
        assert len(context["text"]) == 200


class TestSidecarShape:
    def test_unverified_sidecar_omits_author(self):
        now = time_now()
        context = resolve_reply_context({"text": "嗨", "ts": now - 5}, now)
        sidecar = reply_sidecar(context)
        assert sidecar == {
            "text": "嗨",
            "ts": now - 5,
            "verification_status": "unverified",
        }

    def test_none_context_has_no_sidecar(self):
        assert reply_sidecar(None) is None
        assert render_reply_context(None) == ""


def time_now() -> float:
    import time

    return time.time()
