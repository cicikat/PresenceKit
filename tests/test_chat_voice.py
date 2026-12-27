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
