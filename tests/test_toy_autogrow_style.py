"""Legacy queue entries are accepted but cannot ask a model or write notes."""
import pytest


@pytest.mark.asyncio
async def test_old_worker_consumes_without_model_or_writer(sandbox, monkeypatch, caplog):
    from core.post_process import handlers, slow_queue
    from tests.fixtures.public_assets import TEST_CHAR_ID

    monkeypatch.setattr(slow_queue, "_handlers", {})
    handlers.register_slow_handlers(read_character=lambda: None, write_author_note=lambda: None)
    requests = []
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"toy_autogrow": {"enabled": True}})
    monkeypatch.setattr("core.model_registry.get_model_client", lambda category: requests.append(category))
    monkeypatch.setattr("core.character_self.append_self_text", lambda *a, **k: requests.append("write"))
    await slow_queue._process_item({"task_type": "toy_autogrow", "payload": {
        "uid": "fixture", "char_id": TEST_CHAR_ID, "user_content": "private-sentinel", "reply": "ok",
    }})
    assert not requests
    assert "private-sentinel" not in caplog.text
    assert "toy_autogrow" in slow_queue._handlers
