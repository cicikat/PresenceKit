"""Distinguish an authored example from a quoted user comment on both layouts."""
from types import SimpleNamespace
import pytest


@pytest.mark.parametrize("sample", [False, True])
@pytest.mark.parametrize("quote", [False, True])
def test_source_matrix(monkeypatch, sample, quote):
    from core.prompt_persona import build_mes_example_layer
    from core.prompt_history_projection import history_messages
    from core import chat_voice
    character = SimpleNamespace(name="Test", mes_example="{{char}}: amber" if sample else "")
    history = [{"role": "user", "content": "quoted moss" if quote else "hello"}]
    ctx = SimpleNamespace(character=character, voice_private=True, history=history)
    for new in (False, True):
        monkeypatch.setattr(chat_voice, "enabled", lambda key: new)
        state = SimpleNamespace(ctx=ctx, messages=[])
        build_mes_example_layer(state)
        assert any("amber" in m["content"] for m in state.messages) == sample
        assert any(m["role"] == "assistant" for m in state.messages) == (sample and not new)
        assert list(history_messages(history))[0]["content"] == history[0]["content"]


def test_no_implicit_chat_and_independent_answers():
    from core.model_registry import _category_choice
    from core.chat_voice import choice, validate, DecisionRequest
    assert _category_choice({"presets": {"a": {}}, "routing_profiles": {"p": {"chat": "a"}}},
                            "p", "voice_judge") == ("", "off")
    q = choice("pick", {"a": "A", "b": "B"})
    req = DecisionRequest("voice_judge", {}, dict.fromkeys("xyz", q))
    assert req.confidence_gate is None
    answers, states = validate(req, {"x": "a", "y": "skip", "z": "bad"},
        SimpleNamespace(probabilities={"x": {"a": .35, "b": .34, "skip": .31}}))
    assert answers == {"x": "a", "y": "skip"}
    assert states == {"x": "weak", "y": "skip", "z": "invalid"}


def test_segment_cas_and_visibility(tmp_path, monkeypatch):
    """Replays, replacing and clearing must never duplicate or resurrect feedback."""
    from core import chat_moods as m
    from contextlib import nullcontext
    scope = m.MemoryScope.reality_scope("owner", "test")
    monkeypatch.setattr(m.control, "_path", lambda s: tmp_path / s.character_id)
    monkeypatch.setattr(m, "enabled", lambda *a: True)
    monkeypatch.setattr(m.event_query, "read_session", lambda s: nullcontext())
    events = [dict(actor="assistant", channel="mobile", kind="assistant_message",
                   tombstoned=False, visible_text="a\nb\nc", event_id="t:assistant", truncated_fields=[])]
    monkeypatch.setattr(m.event_query, "recall_turn_events", lambda s, t: events)
    def rows():
        return m.snapshot(scope, ["t"])
    b = dict(turn="t", anchor=rows()[1]["anchor"], version=0, op="1", emoji="😢")
    with pytest.raises(m.control.ControlError):
        m.write(scope, dict(b, emoji="😂text"))
    with pytest.raises(m.control.ControlError):
        m.write(m.MemoryScope.reality_scope("owner", "other"), b)
    v, _ = m.write(scope, b)
    assert m.write(scope, b) == (v, False)
    assert [r["bonus"] for r in rows()] == [0, 1, 0]
    events[0]["tombstoned"] = True
    assert rows() == []
    events[0]["tombstoned"] = False
    for i, emoji in enumerate(m.PALETTE + [""]):
        v, _ = m.write(scope, dict(b, version=v, emoji=emoji, op=f"x{i}"))
        assert rows()[1]["bonus"] == int(bool(emoji))
    with pytest.raises(m.control.ControlError):
        m.write(scope, b)
    assert rows()[1]["emoji"] == ""


def test_real_ledger_projection(sandbox, monkeypatch):
    """A verified second paragraph appears only on the prompt copy, never in stored prose."""
    import time
    from core import chat_moods as m
    from core.memory import event_store
    monkeypatch.setattr(m, "enabled", lambda *a: True)
    scope = m.MemoryScope.reality_scope("owner_fixture", "character_fixture")
    text = "one\ntwo\nthree"
    assert event_store.append_event(scope, event_store.EventRecord(
        event_id="fixture:assistant", turn_id="fixture", occurred_at=time.time(),
        actor="assistant", channel="desktop", kind="assistant_message",
        raw_text=text, visible_text=text, memory_text=text)).ok
    row = m.snapshot(scope, ["fixture"])[1]
    m.write(scope, dict(turn="fixture", anchor=row["anchor"], emoji="😢", version=0, op="x"))
    ctx = SimpleNamespace(voice_private=True, user_id=scope.uid, char_id=scope.character_id)
    history = [dict(role="assistant", content=text, _turn_id="fixture")]
    assert "用户在第2段留下 😢" in m.annotate(ctx, history)[0]["content"]
    assert history[0]["content"] == text


@pytest.mark.asyncio
async def test_character_selects_middle_without_scoring(monkeypatch, sandbox):
    """A single closed packet can address the joke without swallowing the last answer."""
    import time
    from core import voice_followup as f, character_loader
    from core.memory import event_store
    scope = f.MemoryScope.reality_scope("owner_fixture", "character_fixture")
    for n in range(3):
        for side in ("user", "assistant"):
            tid = f"t{n}"
            assert event_store.append_event(scope, event_store.EventRecord(
                event_id=tid+":"+side, turn_id=tid, occurred_at=time.time(), actor=side,
                channel="mobile", kind=side+"_message", raw_text=tid, visible_text=tid, memory_text=tid)).ok
    monkeypatch.setattr(f.voice, "enabled", lambda *a: True)
    monkeypatch.setattr(f.moods, "enabled", lambda *a: True)
    monkeypatch.setattr(character_loader, "_active_character_id", lambda: scope.character_id)
    monkeypatch.setattr(character_loader, "load", lambda cid: SimpleNamespace(personality=""))
    async def evaluate(cid, state, questions, consume):
        assert questions["target"].criteria["m2"] == "m2"
        await consume(dict(want="yes", target="m2", face="e2"), dict.fromkeys(questions,"valid"))
    monkeypatch.setattr(f.voice, "evaluate", evaluate)
    stamp = time.monotonic()
    f._latest[scope] = stamp
    await f.run(scope, "t2", None, stamp)
    rows = f.recent(scope, "t2")
    assert [(r["turn"], r["side"], r["bonus"]) for r in rows if r["emoji"]] == [("t1","user",0)]
    assert rows[-1]["text"] == "t2"
    with pytest.raises(f.moods.control.ControlError):
        f.moods.write(scope, dict(turn="t1", anchor=rows[2]["anchor"], version=1, op="fake", emoji="😂"))


def test_stance_revision_and_withdrawal(sandbox, monkeypatch):
    """Never convert a price estimate into a fact, and drop a missing source."""
    from core import voice_stance as s
    scope = s.moods.MemoryScope.reality_scope("owner_fixture","character_fixture")
    monkeypatch.setattr(s.voice, "enabled", lambda *a: True)
    rows = [dict(turn=str(i//2), index=0, anchor=str(i), side=side) for i,side in
            enumerate(["user","assistant","user","assistant"])]
    history = [dict(_turn_id=r["turn"], role=r["side"], content="fixture") for r in rows]
    ctx = SimpleNamespace(voice_private=True, user_id=scope.uid, char_id=scope.character_id)
    monkeypatch.setattr(s.moods,"targets",lambda scope, turns: rows)
    ans = dict(object="m0",stance="m1",kind="guess",interest="open",update="add")
    s.save(scope,rows,ans,dict.fromkeys(ans,"valid"))
    assert "暂时推测" in str(s.annotate(ctx, history)[0])
    ans.update(object="m2",stance="m3",previous="m1",update="revise")
    s.save(scope,rows,ans,dict.fromkeys(ans,"valid"))
    assert "修正" in str(s.annotate(ctx, history)[0])
    rows.clear()
    assert s.annotate(ctx, history) == (history, [])


def test_feedback_needs_independent_turns_and_live_versions(monkeypatch, sandbox):
    """Same-topic duplicates never amplify one turn. Clearing removes the ranking immediately."""
    from core import voice_preference as p
    monkeypatch.setattr(p, "counts", p.counts.copy())
    from contextlib import nullcontext
    scope = p.moods.MemoryScope.reality_scope("owner_fixture", "character_fixture")
    ctx = SimpleNamespace(user_id=scope.uid, char_id=scope.character_id, character=SimpleNamespace(name="Test"))
    monkeypatch.setattr(p.voice, "enabled", lambda *a: True)
    monkeypatch.setattr(p.moods, "enabled", lambda *a: True)
    monkeypatch.setattr(p.moods.event_query, "read_session", lambda s: nullcontext())
    monkeypatch.setattr(p.moods.event_query, "recall_turn_events", lambda s,t: [
        dict(actor="assistant",channel="mobile",kind="assistant_message",tombstoned=False,
             visible_text="synthetic",event_id=t+":assistant",truncated_fields=[])])
    raw = "{{char}}: A<START>{{char}}: B"
    key = list(p.groups(raw, "Test"))[1]
    for tid in ("a","b"):
        row = p.moods.snapshot(scope,[tid])[0]
        body = dict(turn=tid,anchor=row["anchor"],emoji="😢",version=0,op=tid)
        v,_ = p.moods.write(scope,body)
        assert p.record(scope,p.moods.snapshot(scope,[tid])[0],key)
        assert p.ranked(ctx,raw,set())[0][1] == ("A" if tid=="a" else "B")
    other = SimpleNamespace(user_id="another_fixture", char_id=scope.character_id, character=ctx.character)
    assert p.ranked(other,raw,set())[0][1] == "A"
    assert p.ranked(ctx,raw,{"B"}) == [["assistant", "A"]]
    stale = p.moods.snapshot(scope, ["b"])[0]
    p.moods.write(scope,dict(body,version=v,emoji="",op="clear"))
    assert not p.record(scope,stale,key)
    assert p.ranked(ctx,raw,set())[0][1] == "A"
    p.moods.write(scope,dict(body,version=p.moods.snapshot(scope,["b"])[0]["version"],emoji="😂",op="new"))
    fresh = p.moods.snapshot(scope, ["b"])[0]
    assert p.record(scope,fresh,key)
    assert p.ranked(ctx,raw,set())[0][1] == "B"
    original = p.moods.event_query.recall_turn_events
    monkeypatch.setattr(p.moods.event_query, "recall_turn_events", lambda s,t: original(s,t) if t!="c"
                        else [dict(original(s,t)[0], actor="user",kind="user_message",event_id="c:user")])
    assert p.correct(scope,p.moods.snapshot(scope,["c"])[0])
    assert not p.record(scope,fresh,key)
    assert p.moods.snapshot(scope,["b"])[0]["bonus"] == 1
    assert p.ranked(ctx,raw,set())[0][1] == "A"


@pytest.mark.asyncio
async def test_async_feedback_classification(sandbox, monkeypatch):
    """Only strong style evidence reorders the prompt. Topic and weak answers retain the bonus."""
    from core import character_loader, voice_preference as p, llm_failover, model_registry
    from core.memory import event_store
    from core.prompt_persona import build_mes_example_layer
    import json
    import time

    card = SimpleNamespace(name="Eval", mes_example="{{char}}: first<START>{{char}}: second")
    scope = p.moods.MemoryScope.reality_scope("owner_fixture", "character_fixture")
    ctx = SimpleNamespace(character=card, user_id=scope.uid, char_id=scope.character_id,
                          history=[], voice_private=True)
    client = SimpleNamespace(api_protocol="chat_completions", model="offline")
    monkeypatch.setattr(character_loader, "load", lambda cid: card)
    monkeypatch.setattr(model_registry, "get_model_client", lambda *a, **kw: client)
    monkeypatch.setattr(p.moods, "enabled", lambda *a: True)
    monkeypatch.setattr(p.voice, "enabled", lambda *a: True)
    monkeypatch.setattr(p.voice, "_recent", p.voice._recent.copy())
    monkeypatch.setattr(p, "counts", p.counts.copy())

    async def answer(**kwargs):
        text = json.dumps(dict(why=why, style="s1"))
        return SimpleNamespace(ok=True, value=SimpleNamespace(raw_response=native, assistant_text=text))
    monkeypatch.setattr(llm_failover, "execute_create", answer)
    for i, why in enumerate(["style", "topic", "style", "style"]):
        native = None
        if i == 2:
            native = p.voice.DecisionResult(model="offline", confidences={}, values={"why":"style", "style":"s1"},
                probabilities={"why":{"style":.8,"topic":.1,"event":.1,"skip":0},
                               "style":{"s1":.49,"s0":.48,"skip":.03}}, usage={})
        tid = str(i)
        assert event_store.append_event(scope, event_store.EventRecord(
            event_id=tid+":assistant", turn_id=tid, occurred_at=time.time(), actor="assistant",
            channel="desktop", kind="assistant_message", raw_text="same", visible_text="same", memory_text="same")).ok
        row = p.moods.snapshot(scope, [tid])[0]
        body = dict(turn=tid, anchor=row["anchor"], emoji="😢", version=0, op="op"+tid)
        rev, _ = p.moods.write(scope, body)
        await p.learn(scope, body, rev)
        assert p.moods.snapshot(scope, [tid])[0]["bonus"] == 1
        state = SimpleNamespace(ctx=ctx, messages=[])
        build_mes_example_layer(state)
        prompt = state.messages[0]["content"]
        assert (prompt.index("second") < prompt.index("first")) == (i == 3)
