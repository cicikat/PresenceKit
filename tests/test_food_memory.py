import json
import time
from unittest.mock import AsyncMock

import pytest
from core import food_memory as food


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(food, 'get_config', lambda: {'food_memory': {'enabled': True}})


def job(message_id, text, ts=1000):
    return {'message_id': message_id, 'text': text, 'ts': ts}


def event(name, quote, kind='rating', value='like'):
    return {'name': name, 'quote': quote, 'kind': kind, 'value': value}


def test_explicit_overwrite_is_ordered_by_source_not_processing(sandbox):
    food.apply('u', 'c', job('new', '我不喜欢水饺', 2000), [event('水饺', '我不喜欢水饺', value='dislike')])
    food.apply('u', 'c', job('old', '我喜欢水饺', 1000), [event('水饺', '我喜欢水饺')])
    view = food.snapshot('u', 'c')
    assert view['items'][0]['evaluation'] == 'dislike'
    assert view['items'][0]['evaluation_source'] == 'new'
    assert food.snapshot('u', 'other')['items'] == []
    assert food.snapshot('other', 'c')['items'] == []


@pytest.mark.parametrize('quote', ['我想吃水饺', '我点了水饺', '朋友吃了水饺', '我没吃过水饺', '如果吃了水饺会怎样'])
def test_plans_third_party_and_negation_do_not_count(quote):
    assert food.validate(event('水饺', quote, 'ate'), quote) is None


def test_meal_counts_are_idempotent_and_conservative(sandbox):
    first = job('first', '午餐吃了水饺')
    ate = event('水饺', first['text'], 'ate')
    food.apply('u', 'c', first, [ate, ate])
    food.apply('u', 'c', first, [ate])
    food.apply('u', 'c', job('retell', '午餐吃了水饺', 1001), [event('水饺', '午餐吃了水饺', 'ate')])
    food.apply('u', 'c', job('dinner', '晚餐吃了水饺', 1002), [event('水饺', '晚餐吃了水饺', 'ate')])
    item = food.snapshot('u', 'c')['items'][0]
    assert item['recorded_eaten_count'] == 2
    assert item['evaluation'] == 'unknown'


def test_temporary_refusal_does_not_change_rating(sandbox):
    food.apply('u', 'c', job('a', '我喜欢水饺'), [event('水饺', '我喜欢水饺')])
    food.apply('u', 'c', job('b', '今天不想吃水饺', 2000), [event('水饺', '今天不想吃水饺', 'temporary')])
    item = food.snapshot('u', 'c')['items'][0]
    assert item['evaluation'] == 'like'
    assert item['temporary_refusal_at'] == 2000


def test_taste_is_explicit_and_projection_has_no_food_names(sandbox):
    assert food.validate(event('辣', '水饺太辣', 'taste', 'dislike'), '水饺太辣') is None
    text = '我不喜欢辣的，但我喜欢水饺'
    food.apply('u', 'c', job('a', text), [event('辣', text, 'taste', 'dislike')])
    summary = food.taste_summary('u', 'c')
    assert '不喜欢' in summary and '水饺' not in summary


def test_hallucinated_quote_cannot_write():
    assert food.validate(event('水饺', '我喜欢水饺'), '今天吃了米饭') is None


def test_evaluation_must_belong_to_same_clause():
    text = '我不喜欢米饭，但我喜欢水饺'
    assert food.validate(event('水饺', text, value='dislike'), text) is None
    assert food.validate(event('水饺', text, value='like'), text)['value'] == 'like'


def test_extraction_pipeline_retired_batch03(sandbox):
    """ABCD batch 03: the dedicated food extraction pipeline is gone.

    Replaces the former enqueue/process_pending/migrate-script tests:
    those covered the retired LLM extraction queue and its historical
    import script.  Migration now goes through
    core.memory.domain_migration (see test_memory_abcd_b03).
    """
    import importlib.util
    assert not hasattr(food, 'enqueue')
    assert not hasattr(food, 'process_pending')
    assert importlib.util.find_spec('scripts.migrate_food_memory') is None
    # read-only compatibility remains available for the legacy store
    assert food.snapshot('u', 'c')['items'] == []
    assert food.settings()['route'] is None


def test_food_facts_are_not_ambient_profile(sandbox):
    from core.memory.user_profile import select_for_prompt
    profile = {'important_facts': [{'text': '常点某种水饺', 'tag': 'pref.food', 'ts': time.time()}]}
    assert '水饺' not in select_for_prompt(profile, ['food'])['pref_text']


def test_habit_projection_is_independent_of_legacy_food_database(sandbox, monkeypatch):
    from core.memory.user_profile import select_for_prompt
    text = '日常饮食以外卖为主；习惯晚睡；喜欢某种水饺。'
    profile = {'important_facts': [{'text': text, 'tag': 'habit', 'ts': time.time()}]}
    def legacy_read(*args, **kwargs):
        raise AssertionError('profile must not read legacy food state')
    monkeypatch.setattr(food, 'known_food_names', legacy_read)
    monkeypatch.setattr(food, 'ambient_text', legacy_read)
    rendered = select_for_prompt(profile, {'habit'})['pref_text']
    assert text in rendered
    assert profile['important_facts'][0]['text'] == text


def test_ambient_food_projection_disabled_restores_original(monkeypatch):
    monkeypatch.setattr(food, 'get_config', lambda: {'food_memory': {'enabled': False}})
    assert food.ambient_text('喜欢水饺。', ('水饺',), dietary_topics=True) == '喜欢水饺。'


def test_admin_food_records_are_read_only(sandbox, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from admin import auth
    from admin.routers import food_memory as routes
    monkeypatch.setattr('admin.food_requests.food_owner_scope', lambda char_id: ('fixture-owner', char_id))
    monkeypatch.setattr(auth, 'resolve_token', lambda token: auth.TokenInfo('fixture', frozenset({token})))
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    assert client.get('/observability/food-memory?char_id=fixture', headers={'Authorization': 'Bearer state.read'}).status_code == 200
    for endpoint in ('correct', 'retry'):
        assert client.post('/settings/food-memory/' + endpoint + '?char_id=fixture', headers={'Authorization': 'Bearer admin'}, json={}).status_code == 404
