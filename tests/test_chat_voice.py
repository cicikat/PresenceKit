"""Distinguish an authored example from a quoted user comment on both layouts."""
from types import SimpleNamespace
import pytest


@pytest.mark.parametrize("sample", [False, True])
@pytest.mark.parametrize("quote", [False, True])
def test_source_matrix(monkeypatch, sample, quote):
    from core.prompt_persona import build_mes_example_layer
    from core.prompt_history_projection import history_messages
    from core import chat_voice
    character = SimpleNamespace(name="Test", mes_example="{{char}}: amber" if sample else "")
    history = [{"role": "user", "content": "quoted moss" if quote else "hello"}]
    ctx = SimpleNamespace(character=character, voice_private=True, history=history)
    for new in (False, True):
        monkeypatch.setattr(chat_voice, "enabled", lambda key: new)
        state = SimpleNamespace(ctx=ctx, messages=[])
        build_mes_example_layer(state)
        assert any("amber" in m["content"] for m in state.messages) == sample
        assert any(m["role"] == "assistant" for m in state.messages) == (sample and not new)
        assert list(history_messages(history))[0]["content"] == history[0]["content"]


def test_no_implicit_chat_and_independent_answers():
    from core.model_registry import _category_choice
    from core.chat_voice import choice, validate, DecisionRequest
    assert _category_choice({"presets": {"a": {}}, "routing_profiles": {"p": {"chat": "a"}}},
                            "p", "voice_judge") == ("", "off")
    q = choice("pick", {"a": "A", "b": "B"})
    req = DecisionRequest("voice_judge", {}, dict.fromkeys("xyz", q))
    assert req.confidence_gate is None
    answers, states = validate(req, {"x": "a", "y": "skip", "z": "bad"},
        SimpleNamespace(probabilities={"x": {"a": .35, "b": .34, "skip": .31}}))
    assert answers == {"x": "a", "y": "skip"}
    assert states == {"x": "weak", "y": "skip", "z": "invalid"}


def test_segment_cas_and_visibility(tmp_path, monkeypatch):
    """Replays, replacing and clearing must never duplicate or resurrect feedback."""
    from core import chat_moods as m
    from contextlib import nullcontext
    scope = m.MemoryScope.reality_scope("owner", "test")
    monkeypatch.setattr(m.control, "_path", lambda s: tmp_path / s.character_id)
    monkeypatch.setattr(m, "enabled", lambda *a: True)
    monkeypatch.setattr(m.event_query, "read_session", lambda s: nullcontext())
    events = [dict(actor="assistant", channel="mobile", kind="assistant_message",
                   tombstoned=False, visible_text="a\nb\nc", event_id="t:assistant", truncated_fields=[])]
    monkeypatch.setattr(m.event_query, "recall_turn_events", lambda s, t: events)
    def rows():
        return m.snapshot(scope, ["t"])
    b = dict(turn="t", anchor=rows()[1]["anchor"], version=0, op="1", emoji="😢")
    with pytest.raises(m.control.ControlError):
        m.write(scope, dict(b, emoji="😂text"))
    with pytest.raises(m.control.ControlError):
        m.write(m.MemoryScope.reality_scope("owner", "other"), b)
    v, _ = m.write(scope, b)
    assert m.write(scope, b) == (v, False)
    assert [r["bonus"] for r in rows()] == [0, 1, 0]
    events[0]["tombstoned"] = True
    assert rows() == []
    events[0]["tombstoned"] = False
    for i, emoji in enumerate(m.PALETTE + [""]):
        v, _ = m.write(scope, dict(b, version=v, emoji=emoji, op=f"x{i}"))
        assert rows()[1]["bonus"] == int(bool(emoji))
    with pytest.raises(m.control.ControlError):
        m.write(scope, b)
    assert rows()[1]["emoji"] == ""


def test_real_ledger_projection(sandbox, monkeypatch):
    """A verified second paragraph appears only on the prompt copy, never in stored prose."""
    import time
    from core import chat_moods as m
    from core.memory import event_store
    monkeypatch.setattr(m, "enabled", lambda *a: True)
    scope = m.MemoryScope.reality_scope("owner_fixture", "character_fixture")
    text = "one\ntwo\nthree"
    assert event_store.append_event(scope, event_store.EventRecord(
        event_id="fixture:assistant", turn_id="fixture", occurred_at=time.time(),
        actor="assistant", channel="desktop", kind="assistant_message",
        raw_text=text, visible_text=text, memory_text=text)).ok
    row = m.snapshot(scope, ["fixture"])[1]
    m.write(scope, dict(turn="fixture", anchor=row["anchor"], emoji="😢", version=0, op="x"))
    ctx = SimpleNamespace(voice_private=True, user_id=scope.uid, char_id=scope.character_id)
    history = [dict(role="assistant", content=text, _turn_id="fixture")]
    assert "用户在第2段留下 😢" in m.annotate(ctx, history)[0]["content"]
    assert history[0]["content"] == text
