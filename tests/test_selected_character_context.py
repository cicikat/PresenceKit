"""The migrated selection reader must not silently select a config fallback."""
from types import SimpleNamespace
import json

import pytest

from core.character_context import selected_character_id_or_none


@pytest.mark.parametrize("contents,expected", [
    (None, None), (b"not-json", None), (b"{}", None),
    (b'{"active_character":"selected-char"}', "selected-char"),
    (json.dumps({"active_character": "角色测试"}).encode(), "角色测试"),
])
def test_selected_character_reads_only_selected_assets(sandbox, monkeypatch, contents, expected):
    monkeypatch.setattr("core.character_context.get_config", lambda: {"character": {"default": "fallback-char"}})
    path = sandbox.active_prompt_assets()
    path.parent.mkdir(parents=True, exist_ok=True)
    if contents is not None:
        path.write_bytes(contents)
    else:
        path.unlink(missing_ok=True)
        # Model an unavailable file after path resolution. DataPaths itself
        # legitimately seeds a selection on first access, before this reader.
        monkeypatch.setattr("core.character_context._get_paths", lambda: SimpleNamespace(active_prompt_assets=lambda: path))
    assert selected_character_id_or_none() == expected


@pytest.mark.parametrize("invalid", ["  ", 17, "  selected-char  ", "../x"])
def test_invalid_selected_identity_is_not_trimmed_or_replaced(sandbox, invalid):
    """A malformed selection must fail before fallback, writes or generation."""
    from core.data_paths import CharacterIdError
    path = sandbox.active_prompt_assets()
    payload = json.dumps({"active_character": invalid}).encode()
    path.write_bytes(payload)
    with pytest.raises(CharacterIdError) as exc:
        selected_character_id_or_none()
    assert exc.value.code == "invalid_character_id"
    assert path.read_bytes() == payload
