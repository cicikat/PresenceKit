"""Authored imports cannot write retired or public asset roots."""

import pytest


def test_import_default_is_userdata_and_explicit_legacy_output_is_rejected(tmp_path):
    from scripts.import_st_card import resolve_output_path

    assert resolve_output_path(char_id="new_card", explicit_out=None, repo_root=tmp_path) == (
        tmp_path / "userdata" / "characters" / "cards" / "new_card.json"
    )
    with pytest.raises(ValueError, match="legacy/public"):
        resolve_output_path(
            char_id="new_card",
            explicit_out=str(tmp_path / "characters" / "new_card.json"),
            repo_root=tmp_path,
        )
