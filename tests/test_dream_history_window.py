"""Bound D9 only: same system prefix, raw current input and unabridged archives."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core.dream import dream_log as log, dream_state as ds, dream_pipeline as pipeline
from core.character_session import CharacterSession
from tests.fixtures.public_assets import TEST_CHAR_ID as CHAR, install_public_character_cards


@pytest.mark.asyncio
async def test_long_dream_model_window_and_cursor_do_not_truncate_archive(sandbox, monkeypatch):
    """A long session reads its tail without resetting absolute turns or changing D0–3."""
    install_public_character_cards(sandbox)
    uid, did = "synthetic_owner", "dream_synthetic_long"
    card = SimpleNamespace(name="Role", gender="neutral", system_prompt="IDENTITY_SENTINEL",
                           description="", personality="", presence_ext={})
    fake = SimpleNamespace(character_state=CharacterSession(card, None, CHAR))
    monkeypatch.setattr("core.pipeline_registry.get", lambda: fake)
    monkeypatch.setattr(pipeline, "_load_presets_text", lambda *_: ("STATIC_PREFIX", "ok"))
    monkeypatch.setattr(pipeline, "_generate_summary_bg", AsyncMock())
    model = AsyncMock(return_value="a" * 500)
    monkeypatch.setattr("core.llm_client.chat", model)
    ds.write_state(uid, dict(status="DREAM_ACTIVE", dream_id=did, char_id=CHAR, dream_mode="sandbox"))
    for i in range(200):
        for role in ("user", "assistant"):
            assert log.append_turn(uid, did, role, str(i).zfill(3) + "光" * 497, char_id=CHAR)
    assert (await pipeline.dream_turn(uid, "u" * 500))["reply"]
    first = model.await_args.args[0]
    assert len(first) == 34
    assert first[1]["content"].startswith("184") and first[-2]["content"].startswith("199")
    assert sum(len(t["content"]) for t in first[1:-1]) == 16000
    assert first[-1] == {"role": "user", "content": "u" * 500}
    with monkeypatch.context() as patch:
        patch.setattr(log, "read_current", lambda *a, **k: pytest.fail("full reread"))
        assert (await pipeline.dream_turn(uid, "newest"))["reply"]
    second = model.await_args.args[0]
    assert second[1]["content"].startswith("185")
    assert second[-1]["content"] == "newest"
    assert "IDENTITY_SENTINEL" in first[0]["content"]
    assert first[0]["content"].split("# D4")[0] == second[0]["content"].split("# D4")[0]
    assert ds.read_state(uid)["dream_history_cursor"]["turns"] == 202
    assert (await pipeline.force_exit_dream(uid))["assistant_turns"] == 202
    archive = sandbox.dreams_archive_dir(char_id=CHAR) / f"dream_{did}.jsonl"
    assert len(archive.read_text(encoding="utf8").splitlines()) == 404
    assert "dream_history_cursor" not in ds.read_state(uid)


def test_history_keeps_short_turns_and_whole_rounds_only():
    """Never start a truncated D9 with an assistant whose user context was dropped."""
    pair = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    assert log.history_window(pair) == pair
    assert log.history_window(pair * 50) == pair * 24
    assert log.history_window([{"role": "user", "content": "x" * 20000}, pair[1]] + pair) == pair
