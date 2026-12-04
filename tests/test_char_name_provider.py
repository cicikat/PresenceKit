from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_THIRD_CHAR_ID
"""
tests/test_char_name_provider.py

Scoped name resolution and its actual QQ/media consumers.

Rules verified:
- Explicit char_id resolves through the character asset registry.
- Unknown explicit roles fail rather than borrowing the live role.
- QQ, media, notification and scheduler consumers retain their admitted identity.
"""

import pytest
from unittest.mock import patch


class TestExplicitCharNames:
    def test_explicit_char_id_resolves_card_without_pipeline(self):
        from core.character_name_provider import get_char_name

        with patch("core.character_loader.load") as mock_load:
            mock_load.return_value.name = "红茶"
            assert get_char_name(TEST_THIRD_CHAR_ID) == "红茶"
            mock_load.assert_called_once_with(TEST_THIRD_CHAR_ID)

    def test_explicit_unknown_char_id_does_not_fall_back_to_active(self):
        from core.character_name_provider import get_char_name

        with patch("core.character_loader.load", side_effect=ValueError("unknown character id")):
            with pytest.raises(ValueError, match="unknown character id"):
                get_char_name("ghost")


@pytest.mark.asyncio
async def test_qq_uses_each_delivery_scope_and_unscoped_delivery_stays_neutral(sandbox, monkeypatch):
    """Two owners/roles and a roleless message cannot borrow the live pipeline's name."""
    from channels.qq import QQChannel
    from core.character_loader import load
    from tests.fixtures.public_assets import TEST_PEER_CHAR_ID, install_public_character_cards
    install_public_character_cards(sandbox)
    monkeypatch.setattr('core.qq_service.outbound_mode', lambda: 'all')
    monkeypatch.setattr('core.qq_service.get_config', lambda: {'qq': {'enabled': True}})
    monkeypatch.setattr('core.pipeline_registry.get', lambda: (_ for _ in ()).throw(AssertionError('active-name lookup')))
    seen, sent = [], []
    def process(content, name):
        seen.append(name)
        return [content]
    async def send(target, segments, is_group):
        sent.append((target, segments))
    monkeypatch.setattr('core.response_processor.process', process)
    monkeypatch.setattr('core.output.text_output.send', send)
    channel = QQChannel('owner_one')
    await channel.send('one', 'owner_one', char_id=TEST_CHAR_ID)
    await channel.send('two', 'owner_two', char_id=TEST_PEER_CHAR_ID)
    await channel.send('neutral', 'owner_three')
    assert seen == [load(TEST_CHAR_ID).name, load(TEST_PEER_CHAR_ID).name, '']
    assert sent == [('owner_one', ['one']), ('owner_two', ['two']), ('owner_three', ['neutral'])]


@pytest.mark.asyncio
async def test_image_prompt_and_cache_are_scoped_by_user_and_character(sandbox, monkeypatch):
    """The same image under a new owner/role must not reuse another scope's vision result."""
    import io
    from PIL import Image
    from core import media_processor, config_loader, llm_client
    from core.character_loader import load
    from tests.fixtures.public_assets import TEST_PEER_CHAR_ID, install_public_character_cards
    install_public_character_cards(sandbox)
    monkeypatch.setattr(config_loader, 'get_config', lambda: {'image_recognition': {'mode': 'vision'}})
    monkeypatch.setattr('core.pipeline_registry.get', lambda: (_ for _ in ()).throw(AssertionError('active-name lookup')))
    prompts = []
    async def chat(messages, **kwargs):
        prompts.append(messages[0]['content'][-1]['text'])
        return f'description {len(prompts)}'
    monkeypatch.setattr(llm_client, 'chat', chat)
    image = io.BytesIO()
    Image.new('RGB', (2, 2), 'red').save(image, format='PNG')
    items = [(image.getvalue(), 'fixture.png')]
    first = await media_processor.ingest_image_bytes(items, uid='owner_one', char_id=TEST_CHAR_ID)
    assert await media_processor.ingest_image_bytes(items, uid='owner_one', char_id=TEST_CHAR_ID) == first
    second = await media_processor.ingest_image_bytes(items, uid='owner_two', char_id=TEST_CHAR_ID)
    third = await media_processor.ingest_image_bytes(items, uid='owner_two', char_id=TEST_PEER_CHAR_ID)
    neutral = await media_processor.ingest_image_bytes(items)
    assert [first, second, third, neutral] == [['description 1'], ['description 2'], ['description 3'], ['description 4']]
    assert load(TEST_CHAR_ID).name in prompts[0] and load(TEST_CHAR_ID).name in prompts[1]
    assert load(TEST_PEER_CHAR_ID).name in prompts[2]
    assert all(load(cid).name not in prompts[3] for cid in (TEST_CHAR_ID, TEST_PEER_CHAR_ID))


@pytest.mark.asyncio
async def test_notification_uses_trusted_invocation_role_for_each_owner(sandbox, monkeypatch):
    """A delayed tool call must derive its title from Invocation, never the live role."""
    from core.tool_runtime.invoker import Invocation, invoke
    from core.tool_dispatcher import _TOOL_REGISTRY
    from core.tools import devices_definitions
    from core.character_loader import load
    from tests.fixtures.public_assets import TEST_PEER_CHAR_ID, install_public_character_cards
    install_public_character_cards(sandbox)
    actions = []
    async def push(action):
        actions.append(action)
        return 'ok'
    async def notify(*args):
        pass
    monkeypatch.setattr(devices_definitions, '_push_desktop_action', push)
    monkeypatch.setattr('core.pipeline_registry.get', lambda: (_ for _ in ()).throw(AssertionError('active-name lookup')))
    spec = _TOOL_REGISTRY['desktop_notify']
    for uid, cid in (('owner_one', TEST_CHAR_ID), ('owner_two', TEST_PEER_CHAR_ID)):
        call = Invocation(func=spec['func'], tool_name='desktop_notify', tool_args={'message': uid},
                          user_id=uid, char_id=cid, origin='tool_loop', target_id=uid,
                          is_group=False, session_state=None, allowed_tool_names=None,
                          pin_reference_hashes=frozenset(), notify_status=notify, has_status_observer=False)
        result = await invoke(spec, call)
        assert uid in result
    assert [row['title'] for row in actions] == [load(TEST_CHAR_ID).name, load(TEST_PEER_CHAR_ID).name]
