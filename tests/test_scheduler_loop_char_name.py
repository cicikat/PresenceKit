"""Scoped scheduler proposals retain the admitted role across background execution."""
from datetime import datetime

import pytest

from tests.fixtures.public_assets import TEST_CHAR_ID, TEST_PEER_CHAR_ID, install_public_character_cards


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['timenode', 'watch', 'festival'])
async def test_background_proposal_keeps_role_when_selection_changes(sandbox, monkeypatch, kind):
    from core.scheduler.triggers import timenode, watch, festival
    from core.character_loader import load
    install_public_character_cards(sandbox)
    role = TEST_PEER_CHAR_ID
    captured = []
    async def execute_prompt(**kwargs):
        captured.append((kwargs['char_id'], kwargs['prompt_factory']()))
    monkeypatch.setattr('core.scheduler.execution.execute_prompt', execute_prompt)
    module = {'timenode': timenode, 'watch': watch, 'festival': festival}[kind]
    monkeypatch.setattr(module, '_owner_id', lambda: 'fixture_owner')
    monkeypatch.setattr(module, '_cfg', lambda: {'festival': True, 'timenode': True})
    ctx = {'uid': 'fixture_owner', 'char_id': role, 'now_dt': datetime(2026, 10, 30, 16),
           'now_ts': 1000, 'heart_rate_event': {'value': 145, 'hour': 16, 'received_at': 995}}
    if kind == 'festival':
        ctx['now_dt'] = datetime(2026, 10, 31, 16)
        proposal = festival.propose_festival(ctx)
    else:
        proposal = module.propose(ctx)
    assert proposal is not None
    monkeypatch.setattr(module, 'selected_character_id_or_none', lambda: TEST_CHAR_ID)
    # Any implicit live-name fallback would fail rather than accidentally match.
    monkeypatch.setattr('core.pipeline_registry.get', lambda: (_ for _ in ()).throw(AssertionError('unscoped name read')))
    await proposal.execute(dry_run=True)
    assert captured[0][0] == role
    if kind != 'festival':
        assert load(role).name in captured[0][1]
        assert load(TEST_CHAR_ID).name not in captured[0][1]


@pytest.mark.parametrize('kind', ['timenode', 'watch', 'festival'])
def test_no_character_does_not_borrow_the_selected_role(monkeypatch, kind):
    from core.scheduler.triggers import timenode, watch, festival
    module = {'timenode': timenode, 'watch': watch, 'festival': festival}[kind]
    monkeypatch.setattr(module, 'selected_character_id_or_none', lambda: TEST_CHAR_ID)
    propose = festival.propose_festival if kind == 'festival' else module.propose
    assert propose({'uid': 'fixture_owner', 'char_id': None}) is None
