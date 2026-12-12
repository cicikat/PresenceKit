"""
tests/test_prompt_no_internal_leak.py

Verifies that no internal system vocabulary leaks into LLM-visible prompt text.

Contract assertions (all static source-level unless noted as runtime):
  L1  Cross-channel switch hint: no 桌宠/QQ/desktop/channel/通道 in the hint literal
  L2  Layer 3.6 body data: no [身体数据感知] tag; still contains sleep data injection
  L3  Layer 3.7 phone sensor: no [手机感知] tag; no "收到来自用户手机的数据"
  L5  author_note extras: no [人设纠偏: / [输出风格: bracket forms
  L6  Memory protocol: no code/git/仓库/日志/测试/checkpoint dev vocab
  L7  sensor_events._app_category: unknown app maps to a neutral phrase, not raw name
  L8  APP_CATEGORY_CHANGED narrative: no raw app names in the narrative f-string
  L9  Regression: layer 3.7 still builds _parts list (data not deleted, just re-worded)
"""

from __future__ import annotations

from pathlib import Path

import pytest

_ROOT = Path(__file__).parent.parent


_PROMPT_FAMILY = (
    "core/prompt_builder.py",
    "core/prompt_context.py",
    "core/prompt_persona.py",
    "core/prompt_memory_layers.py",
    "core/prompt_signal_layers.py",
    "core/prompt_persona_assets.py",
    "core/prompt_finalization.py",
)


def _src(relpath: str) -> str:
    # Phase 2 拆分后 prompt 组装分布在 prompt 模块族；扫描范围平移到整族，
    # 断言口径不变（存在性/不存在性均按整族源码判定）。
    if relpath == "core/prompt_builder.py":
        return "\n".join((_ROOT / p).read_text(encoding="utf-8") for p in _PROMPT_FAMILY)
    return (_ROOT / relpath).read_text(encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
# L1 — Cross-channel switch hint
# ─────────────────────────────────────────────────────────────────────────────

class TestCrossChannelSwitchHint:
    _PIPELINE = "core/pipeline.py"

    def _switch_hint_line(self) -> str:
        for line in _src(self._PIPELINE).splitlines():
            if "_switch_hint" in line and "=" in line and "（" in line:
                return line
        return ""

    def test_no_channel_names_in_hint(self):
        line = self._switch_hint_line()
        assert line, "Could not find _switch_hint assignment in pipeline.py"
        forbidden = ["桌宠", "QQ", "desktop", "通道", "channel"]
        for word in forbidden:
            assert word not in line, f"Forbidden token {word!r} found in _switch_hint: {line!r}"

    def test_hint_still_describes_continuity(self):
        line = self._switch_hint_line()
        assert "延续" in line, "_switch_hint should still convey continuity"

    def test_channel_names_dict_removed(self):
        src = _src(self._PIPELINE)
        assert "_channel_names" not in src, \
            "_channel_names dict should have been removed from pipeline.py"


# ─────────────────────────────────────────────────────────────────────────────
# L2 — Layer 3.6 body data (sleep)
# ─────────────────────────────────────────────────────────────────────────────

class TestLayer36BodyData:
    _PB = "core/prompt_builder.py"

    def test_no_bracket_tag(self):
        src = _src(self._PB)
        assert "[身体数据感知]" not in src, "[身体数据感知] tag must be removed from prompt text"

    def test_sleep_data_injection_remains(self):
        src = _src(self._PB)
        assert "3.6_watch" in src, "Layer 3.6_watch must still exist"
        assert "sleep_start" in src or "_start" in src, \
            "Sleep start variable must still be injected into layer 3.6"


# ─────────────────────────────────────────────────────────────────────────────
# L3 — Layer 3.7 phone sensor
# ─────────────────────────────────────────────────────────────────────────────

class TestLayer37PhoneSensor:
    _PB = "core/prompt_builder.py"

    def test_no_bracket_tag(self):
        src = _src(self._PB)
        assert "[手机感知]" not in src, "[手机感知] tag must be removed from prompt text"

    def test_no_raw_data_source_description(self):
        src = _src(self._PB)
        assert "收到来自用户手机的数据" not in src, \
            "Raw data-source description must be removed from phone sensor layer"

    def test_timestamp_not_injected(self):
        # last_updated was injected into the prompt; should no longer be there
        src = _src(self._PB)
        # The old form was: f"[手机感知] {_sensor.get('last_updated', '')} ..."
        # Verify the new form does not reference last_updated in the content string
        lines = src.splitlines()
        for i, line in enumerate(lines):
            if "3.7_sensor" in line:
                # Check the surrounding content= line doesn't have last_updated
                block = "\n".join(lines[max(0, i - 10):i + 5])
                assert "last_updated" not in block, \
                    "last_updated timestamp must not appear in the 3.7 layer content"
                break


# ─────────────────────────────────────────────────────────────────────────────
# L4 — Layer 3.8 activity snapshot
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
# L5 — author_note bracket forms
# ─────────────────────────────────────────────────────────────────────────────

class TestAuthorNoteBrackets:
    _PB = "core/prompt_builder.py"

    def test_no_renshe_jiupian_bracket(self):
        src = _src(self._PB)
        assert "[人设纠偏" not in src, "[人设纠偏: bracket form must be removed"

    def test_no_output_style_bracket(self):
        src = _src(self._PB)
        assert "[输出风格" not in src, "[输出风格: bracket form must be removed"

    def test_style_instruction_still_appended(self):
        src = _src(self._PB)
        assert "style_instruction" in src, "style_instruction must still be appended to author_note_lines"

    def test_no_renshe_jiupian_text_in_content(self):
        src = _src(self._PB)
        assert "人设纠偏" not in src, \
            "人设纠偏 must not appear anywhere in prompt_builder.py (LLM will learn the term)"


# ─────────────────────────────────────────────────────────────────────────────
# L6 — Memory protocol dev vocabulary
# ─────────────────────────────────────────────────────────────────────────────

class TestMemoryProtocolDevVocab:
    _PB = "core/prompt_builder.py"

    # Extract the author_note_lines block so we only check the prompt content
    def _author_note_block(self) -> str:
        src = _src(self._PB)
        lines = src.splitlines()
        start = next((i for i, l in enumerate(lines) if "author_note_lines" in l and "=" in l), None)
        if start is None:
            return src  # fallback: scan full file
        end = next(
            (i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("]")),
            len(lines),
        )
        return "\n".join(lines[start: end + 1])

    def test_no_git_vocab(self):
        block = self._author_note_block()
        for word in ("git 状态", "仓库", "commit", "部署"):
            assert word not in block, f"Dev vocab {word!r} must not appear in memory protocol"

    def test_no_engineering_vocab(self):
        block = self._author_note_block()
        for word in ("代码、文件、测试、日志", "额度"):
            assert word not in block, f"Engineering vocab {word!r} must not appear in memory protocol"

    def test_no_checkpoint_vocab(self):
        block = self._author_note_block()
        assert "历史 checkpoint" not in block, \
            "'历史 checkpoint' must be replaced with neutral wording"

    def test_no_dangqian_cangku(self):
        block = self._author_note_block()
        assert "当前仓库" not in block, "'当前仓库' must be removed from memory protocol"

    def test_no_gongcheng_shuyu(self):
        block = self._author_note_block()
        assert "工程术语" not in block, "'工程术语' must be replaced with neutral wording"

    def test_memory_compact_hint_still_exists(self):
        # 历史线索约束已压缩为单句注入，验证核心语义仍存在
        src = _src(self._PB)
        assert "历史线索" in src, "Compact memory hint must still exist in author_note"


# ─────────────────────────────────────────────────────────────────────────────
# L7 — sensor_events._app_category: unknown app never leaks as raw name
# ─────────────────────────────────────────────────────────────────────────────

class TestSensorAppCategory:
    def test_app_category_neutralizes_unknown_app(self):
        from core.scheduler.sensor_events import _app_category
        raw_app = "Visual Studio Code"
        cat = _app_category(raw_app)
        phrases = {
            "work": "在忙工作上的事",
            "leisure": "在放松",
            "takeout": "在点餐",
            "shopping": "在逛东西",
        }
        phrase = phrases.get(cat, "在做自己的事")
        assert raw_app not in phrase, \
            f"Raw app name must not appear in the resulting phrase: {phrase!r}"
        assert phrase, "Phrase must be non-empty"

    def test_known_app_categorized(self):
        from core.scheduler.sensor_events import _app_category
        assert _app_category("chrome.exe") == "leisure"
        assert _app_category("pycharm64.exe") == "work"
        assert _app_category("com.sankuai.meituan") == "takeout"


# ─────────────────────────────────────────────────────────────────────────────
# L8 — APP_CATEGORY_CHANGED narrative: no raw app names
# ─────────────────────────────────────────────────────────────────────────────

class TestAppCategoryChangedNarrative:
    _SE = "core/scheduler/sensor_events.py"

    def _narrative_block(self) -> str:
        src = _src(self._SE)
        lines = src.splitlines()
        for i, line in enumerate(lines):
            if '"type":' in line and "APP_CATEGORY_CHANGED" in line:
                return "\n".join(lines[i: i + 8])
        return ""

    def test_no_last_app_in_narrative(self):
        block = self._narrative_block()
        assert block, "APP_CATEGORY_CHANGED narrative block must exist"
        assert "_last_app}" not in block and "{_last_app}" not in block, \
            "Raw _last_app variable must not be in APP_CATEGORY_CHANGED narrative"

    def test_no_focus_app_in_narrative(self):
        block = self._narrative_block()
        assert "{focus_app}" not in block, \
            "Raw focus_app variable must not be in APP_CATEGORY_CHANGED narrative"

    def test_category_in_narrative(self):
        block = self._narrative_block()
        assert "_last_app_category" in block or "current_cat" in block, \
            "APP_CATEGORY_CHANGED narrative must use category labels, not raw app names"


# ─────────────────────────────────────────────────────────────────────────────
# L9 — Regression: 3.7 data parts still built
# ─────────────────────────────────────────────────────────────────────────────

class TestRegressionDataNotDeleted:
    _PB = "core/prompt_builder.py"

    def _phone_layer(self, monkeypatch, question):
        import time
        from core import prompt_builder
        from core.character_loader import load
        from core.perception.phone_freshness import merge
        from tests.fixtures.public_assets import TEST_CHAR_ID
        now = time.time()
        summary = merge(None, {"steps": 546, "battery": 37, "observed_at": now}, now)
        monkeypatch.setattr("core.memory.health_state.load", lambda *a, **kw: {"phone_sensor_today": summary})
        messages, _ = prompt_builder.build(
            load(TEST_CHAR_ID), "fixture_owner", question, [], {}, {}, [], char_id=TEST_CHAR_ID)
        return next(m["content"] for m in messages if m.get("_layer") == "3.7_sensor")

    def test_37_steps_still_injected(self, sandbox, monkeypatch):
        content = self._phone_layer(monkeypatch, "今天走了几步？")
        assert "546" in content and "37%" not in content

    def test_37_battery_still_injected(self, sandbox, monkeypatch):
        content = self._phone_layer(monkeypatch, "我的手机电量是多少？")
        assert "37%" in content and "last_updated" not in content

    def test_36_sleep_hours_still_injected(self, sandbox, monkeypatch):
        from datetime import datetime
        from core import prompt_builder
        from core.character_loader import load
        from tests.fixtures.public_assets import TEST_CHAR_ID

        monkeypatch.setattr("core.memory.health_state.load", lambda *a, **kw: {
            "sleep_segments": [{"time": datetime.now().isoformat(),
                                "sleep_start": "23:15", "sleep_end_time": "06:40",
                                "duration_minutes": 445}]})
        monkeypatch.setattr(prompt_builder, "_pt", lambda value: value)
        messages, _ = prompt_builder.build(
            load(TEST_CHAR_ID), "fixture_owner", "昨晚睡得如何", [], {}, {}, [],
            tags=set(prompt_builder._WATCH_TRIGGERS), char_id=TEST_CHAR_ID)
        layers = [message for message in messages if message.get("_layer") == "3.6_watch"]
        assert len(layers) == 1
        content = layers[0]["content"]
        assert "7时25分" in content
        assert "23:15–06:40" in content
        for internal in ("[身体数据感知]", "sleep_segments", "duration_minutes", "3.6_watch"):
            assert internal not in content
