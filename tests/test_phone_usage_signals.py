"""PK-14: anonymous candidate, never a permission grant to read the phone."""
import pytest

from tests.test_phone_usage import device, phone, recent, tools, OWNER, CHAR
from core.autonomy import store
from core.perception import phone_ambient
from core import conversation_activity


def queued():
    return [r["signal"] for r in store.load(OWNER, CHAR)["pending_signals"]]


def stable(device, seq=1, **kw):
    d = device
    sample = recent(d, **kw)
    d.post(seq, recent=sample)
    d.clock[0] += 24
    d.post(seq+1, recent=sample)


@pytest.fixture
def active(device, monkeypatch):
    monkeypatch.setattr(conversation_activity, "_last_user_message_time", 0)
    device.configure(proactive=True, read=False)
    return device


@pytest.mark.parametrize("stop", ["pause", "change", "revoked", "stale", "screen_off", "chat", "muted"])
def test_anonymous_edge_rechecked_before_sending(active, stop):
    d = active
    assert not tools()
    sample = recent(d)
    d.post(1, recent=sample)
    assert not queued()
    d.clock[0] += 25
    d.post(2, recent=sample)
    signals = queued()
    assert len(signals) == 1 and signals[0]["suggested_action"] == "silent"
    assert "reading" not in str(signals[0]["evidence"]) and d.phone.grant.session_id not in str(signals)
    assert not {"alias", "previous_alias", "category", "previous_category"} & signals[0]["evidence"][0].keys()
    assert phone_ambient.source_active(OWNER, CHAR, signals)
    if stop == "pause":
        d.post(3, paused=True)
    elif stop == "change":
        d.post(3, recent=recent(d, continuous_seconds=5))
    elif stop == "revoked":
        d.phone.active.remove("synthetic-mobile")
    elif stop == "stale":
        d.clock[0] += 36
    elif stop == "chat":
        conversation_activity.mark_user_active()
    elif stop == "muted":
        d.configure(proactive=True, read=False, muted=True)
    elif stop == "screen_off":
        d.post(3, recent=recent(d, status="screen_off"))
    assert not phone_ambient.source_active(OWNER, CHAR, signals)


def test_budget_survives_renewal_and_muting(active):
    d = active
    stable(d)
    assert len(queued()) == 1
    d.clock[0] += 120
    d.configure(proactive=True, read=False)
    stable(d, 3)
    assert len(queued()) == 1
    d.clock[0] += 3700
    stable(d, 5, switches_5m=7, continuous_seconds=130)
    assert len(queued()) == 2
    d.clock[0] += 3700
    stable(d, 7)
    assert len(queued()) == 2


def test_muted_and_activity_without_proactive_grant(active):
    d = active
    d.configure(proactive=True, muted=True)
    stable(d)
    assert not queued()
    d.configure(read=True, proactive=False)
    stable(d)
    assert not queued()
