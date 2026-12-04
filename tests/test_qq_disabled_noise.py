"""Disabled QQ must do no I/O; outages must back off and stop after revocation."""
import logging
from unittest.mock import AsyncMock

import pytest

from core import qq_adapter, qq_service


@pytest.fixture(autouse=True)
def connection_observations(monkeypatch):
    monkeypatch.setattr(qq_adapter, '_connection_state', {'last_error': '', 'retry_delay': 0, 'attempts': 0})


@pytest.mark.asyncio
@pytest.mark.parametrize('disabled', ['switch', 'standalone', 'muted'])
async def test_disabled_outputs_are_silent_even_without_supervisor(disabled, monkeypatch, caplog):
    cfg = {'qq': {'enabled': disabled != 'switch', 'outbound_mode': 'muted' if disabled == 'muted' else 'all'},
           'standalone_mode': disabled == 'standalone'}
    monkeypatch.setattr(qq_service, 'get_config', lambda: cfg)
    monkeypatch.setattr(qq_service, '_service', None)
    monkeypatch.setattr(qq_adapter, '_ws', None)
    with caplog.at_level(logging.DEBUG):
        await qq_adapter.send_message('10001', 'fixture')
        await qq_adapter.send_record('10001', 'base64://AA==')
        await qq_adapter.send_image('10001', 'missing-fixture.png')
        assert await qq_adapter.ws_call('get_status') is None
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.asyncio
async def test_reconnect_backoff_and_disable_during_wait(monkeypatch):
    cfg = {'qq': {'enabled': True, 'outbound_mode': 'all'}}
    monkeypatch.setattr(qq_service, 'get_config', lambda: cfg)
    monkeypatch.setattr(qq_adapter, '_load_blacklist', lambda: None)
    delays, attempts = [], []
    class Session:
        async def __aenter__(self):
            attempts.append(True)
            raise qq_adapter.aiohttp.ServerDisconnectedError('fixture outage')
        async def __aexit__(self, *args):
            pass
    monkeypatch.setattr(qq_adapter.aiohttp, 'ClientSession', lambda **kwargs: Session())
    async def wait(delay, signature):
        delays.append(delay)
        if len(delays) == 4:
            cfg['qq']['enabled'] = False
            return False
        return True
    monkeypatch.setattr(qq_adapter, '_wait_for_reconnect', wait, raising=False)
    await qq_adapter.connect_and_listen()
    assert delays == [5, 15, 30, 60]
    assert len(attempts) == 4


@pytest.mark.asyncio
async def test_disabled_generated_media_skips_conversion_and_lookup(monkeypatch):
    from core.output import image_delivery, voice_adapter, text_output
    monkeypatch.setattr(qq_service, 'get_config', lambda: {'qq': {'enabled': False}})
    monkeypatch.setattr(qq_adapter, 'send_message', AsyncMock(side_effect=AssertionError('disabled delivery')))
    monkeypatch.setattr(qq_adapter, 'send_image', AsyncMock(side_effect=AssertionError('disabled delivery')))
    monkeypatch.setattr(qq_adapter, 'send_record', AsyncMock(side_effect=AssertionError('disabled delivery')))
    await text_output.send('10001', ['fixture'])
    await image_delivery.send_turn_images([{'kind': 'image', 'id': 'missing'}], '10001')
    await voice_adapter.send_voice('10001', b'invalid wav')
