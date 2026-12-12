import asyncio
from datetime import datetime
import json

import pytest

from core.perception import ambient_state as ambient, phone_freshness as fresh


def test_only_actual_sample_renews_field_and_legacy_stays_historical():
    t = int(datetime(2026, 12, 12, 9).timestamp())
    state = fresh.merge(None, dict(observed_at=t, battery=15, charging=True), t)
    state = fresh.merge(state, dict(observed_at=t+1740, steps=123), t+1741)
    def parts(msg):
        return " ".join(fresh.prompt_parts(state, msg, lambda zh, en: zh, now=t+1800))
    assert "电量" not in parts("早安")
    assert "09:29" in parts("早安")
    assert "09:00" in parts("电量") and "非当前" in parts("电量") and "正在充电" not in parts("充电")
    assert "历史记录" in parts("电量")
    assert fresh.merge(state, dict(observed_at=t-1, battery=77), t+1800)["battery"] == 15
    assert fresh.merge(state, dict(observed_at=t, battery=77), t+86400) == state
    state = fresh.merge(state, dict(battery=33), t+1780)
    assert "上次收到于09:29" in parts("电量") and "09:00" in parts("电量")
    assert not fresh.prompt_parts(state, "电量", lambda zh, en: zh, now=t+86400)
    state.pop("samples")
    assert "电量" not in parts("电量")


@pytest.mark.parametrize("value", [False, "1", -1, 3000, float("inf"), float("nan")])
def test_bad_timestamp(value):
    with pytest.raises(ValueError):
        fresh.sample_time(value, 100)


def test_ambient_default_reads_fresh_sources_only(monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler":{"owner_id":"u"}})
    def snapshot(uid, char, device):
        return {key: {"status": "available" if key == "usage" else "stale"}
                for key in ambient._sources[device]}
    monkeypatch.setattr(ambient, "snapshot", snapshot)
    def read(uid="u", **kw):
        return json.loads(asyncio.run(ambient.read_tool(uid, "c", **kw)))
    assert read()["devices"] == {"phone": {"usage":{"status":"available"}}}
    assert read(device="phone") == snapshot("u", "c", "phone")
    assert read("other") == {"status":"unavailable"}
