"""PK-12 closeout: durable boundaries, no real model or mail calls."""
from unittest.mock import AsyncMock, MagicMock

import pytest
from core.dream import closeout, dream_pipeline as p, dream_state as ds, dream_log, exit_observability as obs
from tests.fixtures.public_assets import TEST_CHAR_ID as CID

UID = "owner_closeout"
DID = "dream_closeout_139"


@pytest.fixture
def mocks(sandbox, monkeypatch):
    monkeypatch.setattr("core.config_loader.get_config", lambda: {"scheduler": {"owner_id": UID}})
    calls = {}
    for name, path in {
        "summary": "dream_summary.generate_summary",
        "afterglow": "dream_exit_afterglow.wire_afterglow_from_summary",
        "impression": "distill_impression.distill_impression",
        "invariants": "invariants.observe",
        "postcard": "postcard.generate_postcard",
    }.items():
        calls[name] = (MagicMock if name == "afterglow" else AsyncMock)(return_value=True)
        monkeypatch.setattr("core.dream." + path, calls[name])
    return calls


async def interrupted(monkeypatch):
    ds.write_state(UID, {"status": "DREAM_ACTIVE", "dream_mode": "sandbox", "dream_id": DID,
                         "char_id": CID, "frozen_world": "frozen_place"})
    dream_log.append_turn(UID, DID, "user", "fiction", char_id=CID)
    dream_log.append_turn(UID, DID, "assistant", "answer", char_id=CID)
    with monkeypatch.context() as m:
        m.setattr(p.asyncio, "create_task", lambda coro: coro.close())
        assert (await p.force_exit_dream(UID))["exited"]


def progress():
    return obs.get_record(DID, char_id=CID, delivery_kind=obs.DELIVERY_SCHEDULED_GREETING)["closeout"]


def test_startup_without_event_loop_does_not_start_recovery(monkeypatch):
    recover = AsyncMock()
    monkeypatch.setattr(closeout, "recover_pending", recover)
    assert closeout.start_recovery_task() is None
    recover.assert_not_called()


@pytest.mark.asyncio
async def test_startup_owns_one_recovery_until_completion(mocks, monkeypatch):
    await interrupted(monkeypatch)
    task = closeout.start_recovery_task()
    assert task is not None and task in closeout._startup_tasks
    assert closeout.start_recovery_task() is task
    assert await task
    assert task not in closeout._startup_tasks
    assert set(progress().values()) == {"done"}
    assert not await closeout.start_recovery_task()
    mocks["summary"].assert_awaited_once()
    mocks["postcard"].assert_awaited_once()


@pytest.mark.asyncio
async def test_restart_recovers_only_safe_pending_steps(mocks, monkeypatch):
    """Recover an interrupted close, retry only generation and avoid duplicate hidden effects."""
    await interrupted(monkeypatch)
    assert progress() == closeout.plan("sandbox")
    mocks["summary"].side_effect = [False, True]
    mocks["postcard"].side_effect = [RuntimeError(), True]
    mocks["impression"].side_effect = TimeoutError()
    assert await closeout.recover_pending()
    assert progress() == {"summary": "failed", "afterglow": "pending", "impression": "outcome_unknown",
                          "invariants": "done", "postcard": "failed"}
    assert await closeout.recover_pending()
    assert not await closeout.recover_pending()
    assert mocks["summary"].await_args.kwargs["exit_metadata"]["world_id"] == "frozen_place"
    assert mocks["impression"].await_args.kwargs["world_id"] == "frozen_place"
    assert mocks["impression"].await_count == mocks["afterglow"].call_count == mocks["invariants"].await_count == 1
    assert mocks["postcard"].await_count == 2
    assert progress()["impression"] == "outcome_unknown"
    assert progress()["afterglow"] == "done"


@pytest.mark.asyncio
async def test_resume_does_not_write_into_next_dream(mocks, monkeypatch):
    """A new dream opened during summary generation must not receive the old afterglow."""
    await interrupted(monkeypatch)

    async def enter_next(*args, **kwargs):
        ds.write_state(UID, {"status": "DREAM_ACTIVE", "dream_id": "new", "char_id": CID})
        return True

    mocks["summary"].side_effect = enter_next
    await closeout.recover_pending()
    mocks["afterglow"].assert_not_called()
    assert progress()["afterglow"] == "superseded"
    assert ds.read_state(UID)["dream_id"] == "new"
    assert not await closeout.recover_pending()


@pytest.mark.asyncio
async def test_postcard_proposer_and_delivery_use_same_due_set(sandbox, monkeypatch):
    """Unscheduled, failed and uncertain mail cannot compete for the daily trigger."""
    from core.dream import postcard
    from core.scheduler.triggers import dream_postcards
    rows = [{"generation_status": "generation_failed", "delivery_status": "not_scheduled"},
            {"scheduled_date": "2020-01-01", "delivery_status": "outcome_unknown"},
            {"scheduled_date": "2020-01-01", "delivery_status": "sent"}]
    monkeypatch.setattr(postcard, "_load_schedule", lambda *_: rows)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr("core.mail.mail_sender.send_letter", send)
    monkeypatch.setattr("core.mail.mail_sender.send_letter_detailed", send)
    assert not dream_postcards.propose({"char_id": CID})
    assert await postcard.deliver_due_postcards(char_id=CID) == 0
    send.assert_not_called()
    rows.append({"scheduled_date": "2020-01-01", "delivery_status": "scheduled"})
    assert dream_postcards.propose({"char_id": CID}) is not None


@pytest.mark.asyncio
async def test_interrupted_delivery_is_not_sent_twice(sandbox, monkeypatch):
    """A restart after handing off to the mail adapter must find an uncertain claim."""
    from core.dream import postcard
    from core.scheduler.triggers import dream_postcards
    assert postcard._save_schedule(CID, [{"dream_id": DID, "uid": UID, "letter_text": "test",
                                         "scheduled_date": "2020-01-01", "delivery_status": "scheduled"}])
    send = AsyncMock(side_effect=TimeoutError())
    monkeypatch.setattr("core.mail.mail_sender.send_letter", send)
    monkeypatch.setattr("core.mail.mail_sender.send_letter_detailed", send)
    with pytest.raises(TimeoutError):
        await postcard.deliver_due_postcards(char_id=CID)
    assert postcard._load_schedule(CID)[0]["delivery_status"] == "outcome_unknown"
    assert dream_postcards.propose({"char_id": CID}) is None
    assert await postcard.deliver_due_postcards(char_id=CID) == 0
    send.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("code,kind,ambiguous", [
    ("smtp_timeout", "SMTPTimeoutError", True),
    ("smtp_unknown_error", "ServerDisconnected", True),
    ("smtp_unknown_error", "", False),
    ("smtp_auth_error", "SMTPAuthenticationError", False),
])
async def test_smtp_no_blind_retry_after_ambiguous_receipt(sandbox, monkeypatch, code, kind, ambiguous):
    """The real mail adapter returns a failure receipt even when the server may have accepted mail."""
    from core.dream import postcard
    from core.mail.mail_sender import MailSendResult
    from core.scheduler.triggers import dream_postcards

    monkeypatch.setattr("core.config_loader.get_config", lambda: {"mail": {"backend": "smtp"}})
    assert postcard._save_schedule(CID, [{"dream_id": DID, "uid": UID, "letter_text": "test",
                                         "scheduled_date": "2020-01-01", "delivery_status": "scheduled"}])
    send = AsyncMock(return_value=MailSendResult(False, code, kind))
    monkeypatch.setattr("core.mail.mail_sender.send_letter_detailed", send)
    assert await postcard.deliver_due_postcards(char_id=CID) == 0
    row = postcard._load_schedule(CID)[0]
    assert row["delivery_status"] == ("outcome_unknown" if ambiguous else "smtp_failed")
    assert bool(dream_postcards.propose({"char_id": CID})) is not ambiguous
    if ambiguous:
        assert await postcard.deliver_due_postcards(char_id=CID) == 0
    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_impression_or_observation_is_not_logged_as_done(sandbox, monkeypatch):
    """Handle the real helpers' fail-open behavior without reporting failed effects as complete."""
    from core.dream import invariants, distill_impression
    await interrupted(monkeypatch)
    monkeypatch.setattr("core.llm_client.chat", AsyncMock(side_effect=RuntimeError("synthetic")))
    assert await invariants.observe(UID, DID, world_id="fixture", char_id=CID) is False
    assert await distill_impression.distill_impression(UID, DID, "soft", char_id=CID) is False
