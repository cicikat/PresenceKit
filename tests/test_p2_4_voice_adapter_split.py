"""P2-4 voice adapter façade and module-size regression coverage."""
import inspect
from pathlib import Path

import pytest

from core.output import voice_adapter


@pytest.mark.asyncio
async def test_voice_adapter_facade_keeps_public_calls_and_patch_seams(monkeypatch):
    """Legacy imports/signatures and module-level patches still drive synthesis."""
    assert list(inspect.signature(voice_adapter.synthesize).parameters) == [
        "text", "emotion", "char_id", "raise_node_error"
    ]
    assert list(inspect.signature(voice_adapter.split_gsv_segments).parameters) == ["text", "cfg"]
    assert voice_adapter.OpenAICompatibleProvider is not None

    class FakeProvider:
        async def synthesize(self, text, emotion, cfg):
            assert (text, emotion) == ("hello", "gentle")
            assert cfg == {"base_url": "https://tts.example"}
            return b"audio"

    monkeypatch.setattr(voice_adapter, "clean_tts_text", lambda text: text)
    monkeypatch.setattr(voice_adapter, "resolve_tts_config", lambda char_id=None: {})
    monkeypatch.setattr(voice_adapter, "get_provider_config", lambda cfg: ("openai_compatible", {"base_url": "https://tts.example"}))
    monkeypatch.setitem(voice_adapter._PROVIDERS, "openai_compatible", FakeProvider())
    monkeypatch.setattr("core.inference_resources.reserve", lambda endpoint: _reserve_context())
    monkeypatch.setattr("core.model_network.is_loopback_url", lambda endpoint: False)
    assert await voice_adapter.synthesize("hello", "gentle") == b"audio"


def _reserve_context():
    """Minimal synchronous resource slot context used only at the facade boundary."""
    from contextlib import contextmanager

    class Slot:
        group = None

        async def run(self, awaitable, on_cancel=None):
            return await awaitable

    @contextmanager
    def reserved():
        yield Slot()

    return reserved()


def test_voice_adapter_facade_is_below_split_size_ceiling():
    source = Path(voice_adapter.__file__).read_text(encoding="utf-8")
    assert len(source.splitlines()) <= 550
    from core.output.voice import delivery, provider_config, provider_status, gsv_paths, gsv_node_provider, text
    assert callable(voice_adapter.get_provider_config)
    assert callable(voice_adapter.get_provider_status)
    assert callable(voice_adapter.resolve_tts_config)
    assert callable(voice_adapter.send_voice)
    assert callable(voice_adapter.clean_tts_text)
    assert delivery.send_voice is voice_adapter.send_voice
    assert provider_config.selected_gsv_models is voice_adapter.selected_gsv_models
    assert gsv_paths._resolve_audio_path is not voice_adapter._resolve_audio_path
    assert callable(provider_status.get_provider_status)
    assert callable(gsv_node_provider._synthesize_gsv_node)
    assert callable(text.clean_tts_text)
    assert max(len(path.read_text(encoding="utf-8").splitlines()) for path in Path("core/output/voice").glob("*.py")) <= 550
    assert voice_adapter.split_gsv_segments("你好。", {}) == [("你好。", "中文")]
