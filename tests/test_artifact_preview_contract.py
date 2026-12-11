"""Preview contract across chat payload, library and canvas."""
import json

import pytest

from core import studio_library, studio_spaces
from core.artifact_preview import preview_descriptor
from core.tools import chat_artifacts
from tests.fixtures.public_assets import TEST_CHAR_ID

SCOPE = {"user_id": "preview_contract", "char_id": TEST_CHAR_ID}


@pytest.mark.parametrize(("filename", "kind"), [
    ("panel.HTML", "html"), ("file.md", "markdown"), ("code.js", "text"),
    ("movie.webp", "image"), ("page.pdf", "pdf"), ("figure.glb", "model"),
    ("generic.zip", "download"), ("vector.svg", "download"),
])
def test_descriptor_is_additive_hint(filename, kind):
    assert preview_descriptor(filename) == {"version": 1, "kind": kind}
    assert chat_artifacts.public_payload({"filename": filename})["preview_v1"]["kind"] == kind


def test_artifact_ref_metadata_is_canonical_but_does_not_return_bytes(sandbox):
    chat_artifacts.begin_turn_collection()
    try:
        doc = json.loads(chat_artifacts.write_artifact("scene.html", "<p>PRIVATE-BODY</p>", **SCOPE))
    finally:
        (chat_card,) = chat_artifacts.drain_turn_artifacts()
    space = studio_spaces.create_space(name="Preview", **SCOPE)
    studio_spaces.add_item(
        space["id"], item_type="artifact_ref", ref=doc["id"], **SCOPE,
        data={"filename": "stale.pdf", "mime": "application/pdf", "download_url": "ignored",
              "previewable": False, "custom": "preserved"},
    )
    detail = studio_spaces.get_space(space["id"], **SCOPE)
    card = detail["items"][0]["data"]
    library_card = studio_library.list_library(**SCOPE)[0]
    for key in ("filename", "mime", "size", "previewable", "preview_v1"):
        assert card[key] == library_card[key] == chat_card[key]
    assert card["custom"] == "preserved"
    assert "download_url" not in card
    assert "PRIVATE-BODY" not in json.dumps(detail)
    with pytest.raises(studio_spaces.SpaceError):
        studio_spaces.get_space(space["id"], user_id="different_owner", char_id=TEST_CHAR_ID)


def test_space_cursor_counts_codepoints_and_tail_is_exact(sandbox):
    space = studio_spaces.create_space(name="Preview", **SCOPE)
    head = "\U0001f431" * studio_spaces.MAX_SPACE_FILE_READ_CHARS
    tail = "</body>TAIL"
    item = studio_spaces.create_file_item(
        space["id"], filename="long.html", content=head + tail, **SCOPE,
    )
    first = studio_spaces.read_file_item(space["id"], item["id"], **SCOPE)
    assert first["truncated"] and first["content"] == head
    assert first["next_offset"] == len(head)
    last = studio_spaces.read_file_item(space["id"], item["id"], offset=first["next_offset"], **SCOPE)
    assert not last["truncated"] and last["next_offset"] is None
    assert first["content"] + last["content"] == head + tail
    assert last["item"]["data"]["preview_v1"]["kind"] == "html"


def test_self_cursor_never_leaves_filtered_read_policy(monkeypatch):
    from core import character_self

    calls = []

    def read_filtered(**kw):
        calls.append(kw)
        return {"ok": True, "content": "filtered" if not kw["offset"] else "tail",
                "truncated": not kw["offset"], "size": 18, "revision": 2}

    monkeypatch.setattr(character_self, "read_self", read_filtered)
    first = studio_library.read_self_item("summary.md", **SCOPE)
    last = studio_library.read_self_item("summary.md", offset=first["next_offset"], **SCOPE)
    assert first["next_offset"] == len("filtered") and last["next_offset"] is None
    assert first["content"] + last["content"] == "filteredtail"
    assert [c["origin"] for c in calls] == ["studio", "studio"]
    assert calls[1] == {**SCOPE, "path": "summary.md", "offset": 8, "origin": "studio"}
