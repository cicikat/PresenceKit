"""tests/test_scheduler_owner_config.py — Brief 95 §1：owner_id/owner_birthday 校验与状态视图"""
import asyncio

import pytest
from fastapi import HTTPException

from admin.routers import scheduler
from core.owner_config import owner_status


@pytest.fixture
def saved(monkeypatch):
    saved = {}
    # Updating a scheduler field must not clear the independent display name.
    monkeypatch.setattr(scheduler, "read_config_file", lambda path: {"user": {"display_name": "fixture"}})
    monkeypatch.setattr(scheduler, "write_config_file", lambda path, data: saved.update(data))
    monkeypatch.setattr(scheduler, "reload_config", lambda: None)
    return saved


@pytest.mark.parametrize("value,expected", [("  owner-a  ", "owner-a"), (17, "17"), ("", "")])
def test_configured_owner_reader_preserves_runtime_id(monkeypatch, value, expected):
    """Moving ownership must preserve whitespace trimming and numeric owner IDs."""
    from core.owner_config import configured_owner_id
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": value}})
    assert configured_owner_id() == expected


def test_put_owner_id_rejects_illegal_chars(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(scheduler.put_sched_config({"owner_id": "张三@qq"}, auth=None))
    assert exc.value.status_code == 422
    assert not saved


def test_put_owner_id_accepts_qq_number_and_strips_whitespace(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {})
    result = asyncio.run(scheduler.put_sched_config({"owner_id": " 123456789 "}, auth=None))
    assert saved["user"]["display_name"] == "fixture"
    assert saved["scheduler"]["owner_id"] == "123456789"
    assert result["config"]["owner_id"] == "123456789"


def test_put_owner_id_allows_clearing_to_empty(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {"owner_id": "123"})
    asyncio.run(scheduler.put_sched_config({"owner_id": ""}, auth=None))
    assert saved["user"]["display_name"] == "fixture"
    assert saved["scheduler"]["owner_id"] == ""


def test_put_owner_birthday_rejects_bad_format(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(scheduler.put_sched_config({"owner_birthday": "MM-DD"}, auth=None))
    assert exc.value.status_code == 422
    assert not saved


def test_put_owner_birthday_rejects_impossible_date(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(scheduler.put_sched_config({"owner_birthday": "02-30"}, auth=None))
    assert exc.value.status_code == 422
    assert not saved


def test_put_max_daily_proactive_persists_and_rejects_out_of_range(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {"max_daily_proactive": 8})
    result = asyncio.run(scheduler.put_sched_config({"max_daily_proactive": 16}, auth=None))
    assert saved["user"]["display_name"] == "fixture"
    assert saved["scheduler"]["max_daily_proactive"] == 16
    assert result["config"]["max_daily_proactive"] == 16
    with pytest.raises(HTTPException) as exc:
        asyncio.run(scheduler.put_sched_config({"max_daily_proactive": 0}, auth=None))
    assert exc.value.status_code == 422
    assert saved["scheduler"]["max_daily_proactive"] == 16


def test_put_owner_birthday_accepts_valid_mm_dd(monkeypatch, saved):
    monkeypatch.setattr(scheduler, "_sched_cfg", lambda: {})
    asyncio.run(scheduler.put_sched_config({"owner_birthday": "04-24"}, auth=None))
    assert saved["user"]["display_name"] == "fixture"
    assert saved["scheduler"]["owner_birthday"] == "04-24"


def test_owner_status_reports_unconfigured_when_missing():
    status = owner_status({"scheduler": {}})
    assert status["configured"] is False
    assert status["owner_birthday_set"] is False


def test_owner_status_reports_configured_and_masks_invalid_birthday():
    status = owner_status({"scheduler": {"owner_id": "123456", "owner_birthday": "MM-DD"}})
    assert status["configured"] is True
    assert status["owner_id"] == "123456"
    assert status["owner_birthday"] == ""
    assert status["owner_birthday_set"] is False


def test_owner_status_illegal_owner_id_is_not_configured():
    status = owner_status({"scheduler": {"owner_id": "张三"}})
    assert status["configured"] is False
