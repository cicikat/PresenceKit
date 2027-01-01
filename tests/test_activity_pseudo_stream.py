"""Dream streams live prose while the HTTP response commits the final reply."""
from unittest.mock import AsyncMock

import pytest

from tests.test_dream_lifecycle_boundary import CHAR, enter, rig


@pytest.mark.asyncio
async def test_dream_chat_streams_before_final_with_same_msg_id(rig, monkeypatch):
    from channels import ui_push

    start, delta, end = AsyncMock(), AsyncMock(), AsyncMock()

    async def stream(*args, **kwargs):
        yield "梦里的风"
        delta.assert_awaited_once()
        yield "很轻。"

    monkeypatch.setattr("core.llm_client.chat_stream", stream)
    monkeypatch.setattr(ui_push, "any_connected", lambda: True)
    monkeypatch.setattr(ui_push, "push_stream_start", start)
    monkeypatch.setattr(ui_push, "push_stream_delta", delta)
    monkeypatch.setattr(ui_push, "push_stream_end", end)

    async with rig.client as client:
        did = await enter(client)
        response = await client.post("/dream/chat", json={"message": "你好", "dream_id": did})
        assert response.status_code == 200, response.text
        result = response.json()

    assert result["reply"] == "梦里的风很轻。"
    msg_id = result["msg_id"]
    assert msg_id
    start.assert_awaited_once_with(msg_id, char_id=CHAR, domain="dream")
    assert [call.args for call in delta.await_args_list] == [(msg_id, "梦里的风"), (msg_id, "很轻。")]
    end.assert_awaited_once_with(msg_id)
    rig.push.assert_not_awaited()


@pytest.mark.asyncio
async def test_dream_chat_no_msg_id_when_reply_empty(rig, monkeypatch):
    from channels import ui_push

    start = AsyncMock()
    monkeypatch.setattr(ui_push, "push_stream_start", start)
    monkeypatch.setattr(ui_push, "any_connected", lambda: False)
    rig.model.return_value = ""
    async with rig.client as client:
        did = await enter(client)
        response = await client.post("/dream/chat", json={"message": "你好", "dream_id": did})
        assert response.status_code == 200, response.text
        result = response.json()

    assert result["reply"] == ""
    assert "msg_id" not in result
    start.assert_not_awaited()
    rig.push.assert_not_awaited()
