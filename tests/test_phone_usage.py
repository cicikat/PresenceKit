"""PK-14 through mobile HTTP grants, real discovery, execution and consent barriers."""
import asyncio
from collections import OrderedDict
from types import SimpleNamespace

import pytest

from tests.test_phone_ambient_autonomy import phone
from core.perception import phone_usage as usage, phone_ambient
from core import tool_dispatcher as dispatcher
from core.autonomy import store
from core.tool_discovery import ToolDiscovery

URL = "/sensor/phone-usage"
OWNER, CHAR = "fixture-owner", "fixture-character"


@pytest.fixture
def device(phone, monkeypatch):
    monkeypatch.setattr(usage, "find_by_hash", phone_ambient.find_by_hash)
    monkeypatch.setattr(usage, "_leases", OrderedDict())
    monkeypatch.setattr(usage, "_owner", lambda: OWNER)
    monkeypatch.setattr("core.character_name_provider.get_char_name", lambda *a, **kw: "Fixture")
    def send(method="get", expected=200, headers=None, **body):
        response = phone.client.request(method, URL, headers=headers or phone.headers, json=body or None)
        assert response.status_code == expected, response.text
        return response.json()
    def configure(**overrides):
        policy = dict(read=True, history=False, proactive=False, level="category", muted=False)
        policy.update(overrides)
        return send("patch", revision=send()["revision"], policy=policy)["revision"]
    def post(seq, expected=200, **kw):
        return send("post", expected, revision=send()["revision"], sequence=seq, **kw)
    return SimpleNamespace(send=send, configure=configure, post=post, clock=phone.clock,
                           phone=phone, now=lambda:int(phone.clock[0]))


def recent(d, **updates):
    return {"observed_at":d.now(), "status":"available", "category":"reading",
            "continuous_seconds":2150, "transition":"background", **updates}


def tools():
    return dispatcher.get_tools_schema(categories=["life"], uid=OWNER, char_id=CHAR,
                                       only_names=frozenset({"read_phone_usage"}))


def execute(args, **options):
    return asyncio.run(dispatcher.execute_structured("read_phone_usage", args, OWNER, OWNER,
        options.pop("is_group", False), object(),
        char_id=CHAR, origin="assistant_loop", **options))


def test_consent_exposure_read_and_barrier(device):
    d = device
    assert "read_phone_usage" in dispatcher._TOOL_REGISTRY
    assert d.send()["status"] == "disabled"
    assert not tools()
    assert execute({}).status == "tool_failed"
    revision = d.configure()
    assert tools()[0]["function"]["parameters"]["properties"]["period"]["enum"] == ["recent"]
    catalog = ToolDiscovery(tools(), dispatcher._TOOL_REGISTRY)
    assert catalog.schemas()[0]["function"]["name"] == "load_tools_life"
    assert catalog.load("load_tools_life", {})[1]
    assert catalog.schemas()[0]["function"]["name"] == "read_phone_usage"
    d.post(1, recent=recent(d))
    result = execute({"period":"recent"})
    assert result.status == "tool_executed" and "2150" in result.result
    assert "result_id" not in result.result
    assert execute({}, is_group=True).status == "tool_failed"
    assert execute({"user_id":"another"}).status == "tool_failed"
    assert execute({"period":"month"}).status == "tool_failed"
    assert not usage.can_read(OWNER, "other") and not usage.can_read("other", CHAR)
    d.post(2, paused=True)
    assert "paused" in execute({}).result
    d.post(1, 409, recent=recent(d))
    d.configure(read=False)
    d.send("post", 409, revision=revision, sequence=3, recent=recent(d))
    assert not tools()
    assert execute({}).status == "tool_failed"


def test_private_transport_and_expiry(device):
    d = device
    d.configure()
    d.post(1, 403, recent=recent(d, alias="Reader"))
    result = d.post(1, 422, recent=recent(d, packageName="private.package"))
    assert "private.package" not in str(result)
    d.post(1, 422, recent=recent(d, observed_at=d.now()-61))
    d.post(1, 422, recent=recent(d, observed_at=d.now()+10))
    d.post(1, recent=recent(d))
    d.clock[0] += 61
    assert d.send()["status"] == "stale" and "2150" not in execute({}).result
    d.post(2, recent=recent(d, status="screen_off"))
    assert "2150" not in execute({}).result
    d.phone.active.remove("synthetic-mobile")
    assert not tools()


def test_no_broader_token_or_cross_device_session(device):
    for other in ("synthetic-other", "synthetic-desktop", "synthetic-admin"):
        device.send(expected=403, headers={**device.phone.headers, "Authorization":"Bearer "+other})


def test_history_needs_separate_read(device):
    d = device
    hist = dict(observed_at=d.now(), start_at=d.now()-8000, timezone="UTC", period_days=3,
                covered_days=1, interactive_seconds=4200, sessions=13, mixed_timezone=False,
                top=[dict(category="reading", seconds=900)])
    d.configure()
    d.post(1, 403, recent=recent(d), week=hist)
    d.configure(history=True)
    d.post(1, 422, recent=recent(d), week={**hist, "covered_days":5})
    d.post(1, recent=recent(d), month=hist, week=hist)
    for period in ("month","week"):
        assert "4200" in execute({"period":period}).result
    d.configure(level="totals")
    d.post(1, 403, recent=recent(d))
    assert "4200" not in execute({"period":"week"}).result
    d.configure(level="alias")
    d.post(1, 422, recent=recent(d, alias="bad\nname"))
    d.post(1, recent=recent(d, alias="Reader"))
    assert "Reader" in execute({}).result


def test_superseded_session_cannot_restore_cleared_snapshot(device):
    from core.session_scope import create_session
    d = device
    revision = d.configure()
    d.post(1, recent=recent(d))
    d.clock[0] += 10
    grant = create_session(token_label="synthetic-mobile", char_id=CHAR)
    headers = {**d.phone.headers, "X-Presence-Session": grant.session_id}
    d.send("post", headers=headers, revision=revision, sequence=2, recent=recent(d))
    d.send("post", headers=headers, revision=revision, sequence=3, paused=True)
    d.post(4, 409, recent=recent(d))
    assert "paused" in execute({}).result


def test_private_results_do_not_enter_diagnostics_or_memory(device):
    from core import llm_client
    from core.observe import prompt_capture
    from core.owner_chat.tool_loop_steps import private_context_fields
    private = private_context_fields(dispatcher._TOOL_REGISTRY, "read_phone_usage")
    messages = [{"role":"tool", "content":"private-alias", **private}]
    assert llm_client._private_gmail_context(messages)
    prompt_capture.capture("private-phone-test", messages, {})
    assert "private-alias" not in str(prompt_capture.get_snapshots("private-phone-test"))
    spec = dispatcher._TOOL_REGISTRY["read_phone_usage"]
    assert spec["private_receipt"] and not spec["trace_result"] and not spec["echo_event_log"]
