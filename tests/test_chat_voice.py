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
