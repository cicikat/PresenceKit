"""引用回复彻底解法第一步：三端「展示—存储—Prompt」边界回归。

覆盖：
- resolve_reply_context 三态（verified / unverified / unavailable）判定；
- render_reply_context 只出现在 prompt_builder 的独立层，12_user_message
  与 9_history 的 content 本身恒纯净；
- capture_turn 落盘纯净：short_term 正文、event_log .md 用户行、
  user_event.visible_text 均无护栏，sidecar 分存 short_term 条目与
  raw_payload_json，并写出 event_edges 的 reply_to 边；
- /chat-log：_parse_day legacy 三变体（+最早格式）剥离与 sidecar 还原，
  get_day 用 user_event.visible_text 投影并下发 entry["reply_to"]。
"""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
import pytest

from core.memory import event_store
from core.memory.scope import MemoryScope
from core.reply_context import (
    render_reply_context,
    resolve_reply_context,
    strip_legacy_reply_prefix,
)


def _seed_ledger(uid="u", char_id="c"):
    scope = MemoryScope.reality_scope(uid, char_id)
    event_store.append_event(scope, dict(
        event_id="t2:user", turn_id="t2", seq=0, occurred_at=1700000000.0,
        actor="user", kind="user_message", channel="desktop",
        source="user_chat", visible_text="被引用的原话"))
    return scope


# ── 三态判定 ─────────────────────────────────────────────────────────────

def test_verified_uses_server_text_not_client_forgery(sandbox):
    _seed_ledger()
    context = resolve_reply_context(
        {"message_id": "t2:user", "text": "伪造", "ts": 1}, user_id="u", char_id="c")
    assert context["verification_status"] == "verified"
    assert context["author"] == "user"
    assert context["text"] == "被引用的原话"
    assert context["ts"] == 1700000000.0


def test_unverified_when_anchor_missing_but_fragment_valid(sandbox):
    _seed_ledger()
    now = datetime(2026, 7, 19, 12, 0, 0).timestamp()
    ts = datetime(2026, 7, 19, 9, 0, 0).timestamp()
    context = resolve_reply_context(
        {"message_id": "old-md-era", "text": "老历史里的话", "ts": ts}, now,
        user_id="u", char_id="c")
    assert context["verification_status"] == "unverified"
    assert context["text"] == "老历史里的话"
    assert context["author"] is None


def test_unavailable_when_anchor_missing_and_no_fragment(sandbox):
    _seed_ledger()
    context = resolve_reply_context(
        {"message_id": "gone"}, user_id="u", char_id="c")
    assert context["verification_status"] == "unavailable"
    assert context["text"] == ""


def test_unavailable_when_tombstoned_even_with_fragment(sandbox):
    scope = _seed_ledger()
    event_store.tombstone_event(scope, "t2:user")
    now = datetime(2026, 7, 19, 12, 0, 0).timestamp()
    context = resolve_reply_context(
        {"message_id": "t2:user", "text": "客户端片段", "ts": now - 60}, now,
        user_id="u", char_id="c")
    # 已撤回的内容不得靠客户端片段复活。
    assert context["verification_status"] == "unavailable"
    assert context["text"] == ""


def test_render_three_states():
    verified = render_reply_context({
        "text": "原话", "ts": 1700000000.0, "message_id": "t2:user",
        "author": "assistant", "verification_status": "verified"})
    assert "作者=角色" in verified and "message_id=t2:user" in verified and "原话" in verified
    unverified = render_reply_context({
        "text": "片段", "verification_status": "unverified"})
    assert "未在台账核验" in unverified and "勿臆测其作者" in unverified and "片段" in unverified
    unavailable = render_reply_context({"text": "", "verification_status": "unavailable"})
    assert "不可核验" in unavailable and "请勿猜测" in unavailable


# ── Prompt 边界 ──────────────────────────────────────────────────────────

def _apply_build_stubs(monkeypatch):
    from tests.fixtures.public_assets import TEST_CHAR_ID
    import core.prompt_builder as _pb
    import core.presence as _pres
    import core.author_note_rotator as _anr
    import core.config_loader as _cl

    monkeypatch.setattr(_pb, "_load_jailbreak", lambda layer=None, **kwargs: "")
    monkeypatch.setattr(_pb, "_load_style_hint", lambda *, char_id="": "")
    monkeypatch.setattr(_pb, "_format_afterglow_soft_hint", lambda uid, char_id=TEST_CHAR_ID: "")
    monkeypatch.setattr(_pres, "get_last_seen_text", lambda uid: "")
    monkeypatch.setattr(_anr, "get_current_note", lambda paths=None, char_id=None: "")
    monkeypatch.setattr(_cl, "get_config", lambda: {"chat": {}})


def _build(monkeypatch, **overrides):
    from core.character_loader import Character
    import core.prompt_builder as _pb

    kwargs = dict(
        character=Character(name="DemoUser"),
        user_id="u1",
        user_message="这就是我的正文",
        history=[],
        relation={"role": "friend"},
        profile={},
        group_context=[],
    )
    kwargs.update(overrides)
    return _pb.build(**kwargs)


def test_reply_render_lives_only_in_turn_context_layer(sandbox, monkeypatch):
    _apply_build_stubs(monkeypatch)
    context = {"text": "被引用的话", "ts": 1700000000.0, "message_id": "t2:user",
               "author": "user", "verification_status": "verified"}
    messages, _ = _build(monkeypatch, reply_context=context)
    turn_layers = [m for m in messages if m.get("_layer") == "12_turn_context"]
    assert len(turn_layers) == 1 and "被引用的话" in turn_layers[0]["content"]
    user_messages = [m for m in messages if m.get("_layer") == "12_user_message"]
    assert user_messages[0]["content"] == "这就是我的正文"


def test_history_reply_sidecar_rendered_at_projection_time(sandbox, monkeypatch):
    _apply_build_stubs(monkeypatch)
    history = [{
        "role": "user", "content": "纯净的历史正文",
        "reply_to": {"text": "更早的引用", "verification_status": "unverified"},
    }]
    messages, _ = _build(monkeypatch, history=history)
    history_user = [m for m in messages
                    if m.get("_layer") == "9_history" and m.get("role") == "user"]
    assert len(history_user) == 1
    assert "更早的引用" in history_user[0]["content"]
    assert history_user[0]["content"].endswith("纯净的历史正文")
    # 存储侧的 history 条目本身不被改写。
    assert history[0]["content"] == "纯净的历史正文"


# ── 落盘边界 ─────────────────────────────────────────────────────────────

def test_capture_turn_persists_clean_text_and_sidecar(sandbox):
    from core.memory import event_log, short_term
    from core.memory.event_query import get_event
    from core.memory.fixation_pipeline import capture_turn
    from core.write_envelope import stamp_user_chat

    _seed_ledger()  # 被引用事件须真实在账，reply_to 边才有端点可连
    sidecar = {"text": "被引用的原话", "ts": 1700000000.0, "message_id": "t2:user",
               "author": "user", "verification_status": "verified"}
    turn_id = capture_turn(
        "u", "这就是我的正文", "好的", turn_id="turn-reply-1",
        envelope=stamp_user_chat(), char_id="c", reply_context=sidecar)

    stored = short_term.load("u", char_id="c")
    user_entries = [m for m in stored if m.get("role") == "user"]
    assert user_entries[0]["content"] == "这就是我的正文"
    assert user_entries[0]["reply_to"] == sidecar

    scope = MemoryScope.reality_scope("u", "c")
    user_event = get_event(scope, "turn-reply-1:user", include_isolated=True)
    assert user_event["visible_text"] == "这就是我的正文"
    assert user_event["raw_text"] == "这就是我的正文"
    assert user_event["reply_to"] == sidecar

    day_text = event_log.get_recent_days("u", days=1, char_id="c")
    assert "**用户**：这就是我的正文" in day_text
    assert "用户引用回复" not in day_text and "不可核验" not in day_text

    # event_edges：本轮 user 事件 → 被引用事件的 reply_to 边已写出。
    import sqlite3
    from core.memory import event_store as _event_store
    with sqlite3.connect(_event_store._path(scope)) as db:
        rows = db.execute(
            "SELECT from_event_id, to_event_id FROM event_edges WHERE edge_type='reply_to'"
        ).fetchall()
    assert ("turn-reply-1:user", "t2:user") in rows
    assert turn_id == "turn-reply-1"


# ── legacy 剥离与还原 ────────────────────────────────────────────────────

def test_strip_legacy_verified_prefix():
    ts = datetime(2026, 7, 19, 9, 0, 0).timestamp()
    iso = datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
    dirty = f"用户引用回复：作者=角色，时间={iso}，message_id=t9:assistant，原文「那句话」：我的正文"
    clean, sidecar = strip_legacy_reply_prefix(dirty)
    assert clean == "我的正文"
    assert sidecar["verification_status"] == "verified"
    assert sidecar["author"] == "assistant"
    assert sidecar["message_id"] == "t9:assistant"
    assert sidecar["text"] == "那句话"
    assert sidecar["ts"] == ts


def test_legacy_prefix_without_id_and_multiline_quote():
    dirty = '用户引用回复：作者=角色，时间=2026-12-03T08:15:56+08:00，原文「第一段\n第二段「引号」\n第三段」：我的正文'
    clean, sidecar = strip_legacy_reply_prefix(dirty)
    assert clean == '我的正文'
    assert sidecar['text'] == '第一段\n第二段「引号」\n第三段'
    assert 'message_id' not in sidecar


def test_short_term_load_projects_legacy_user_reply_without_rewriting_file(sandbox):
    from core.memory import short_term
    dirty = '用户引用回复：作者=角色，时间=2026-12-03T08:15:56+08:00，message_id=old:assistant，原文「旧回复」：纯净正文'
    path = short_term._history_path('owner', char_id='char')
    path.parent.mkdir(parents=True, exist_ok=True)
    original = json.dumps([{'role': 'user', 'content': dirty}], ensure_ascii=False).encode('utf-8')
    path.write_bytes(original)
    loaded = short_term.load('owner', char_id='char')
    assert loaded[0]['content'] == '纯净正文'
    assert loaded[0]['reply_to']['message_id'] == 'old:assistant'
    assert path.read_bytes() == original


@pytest.mark.asyncio
async def test_stopped_day_projects_legacy_reply_into_sidecar(sandbox, monkeypatch):
    from tests.fixtures.session_grants import issue
    from admin.routers import chat_log
    from core import conversation_execution as execution
    grant = issue(monkeypatch, owner='owner', char='char', label='fixture')
    dirty = '用户引用回复：作者=角色，时间=2026-12-03T08:15:56+08:00，message_id=old:assistant，原文「旧回复」：中止正文'
    execution.stop_request(grant.memory_scope, label=grant.token_label, request_id='legacy_stopped')
    async def forbidden():
        pytest.fail('pre-canceled request must not execute')
    await execution.execute(grant=grant, request_id='legacy_stopped', payload={'message': dirty}, executor=forbidden)
    result = await chat_log.get_day(datetime.now().strftime('%Y-%m-%d'), x_presence_session=grant.session_id,
                                    auth=SimpleNamespace(label='fixture'))
    row = next(item for item in result['entries'] if item.get('request_id') == 'legacy_stopped')
    assert row['user'] == '中止正文'
    assert row['reply_to']['text'] == '旧回复'


def test_strip_legacy_unverified_prefix():
    ts = datetime(2026, 7, 19, 9, 0, 0).timestamp()
    iso = datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
    dirty = f"用户引用回复：旧引用无稳定锚点，作者未经核验，客户端时间={iso}，原文「旧话」：正文"
    clean, sidecar = strip_legacy_reply_prefix(dirty)
    assert clean == "正文"
    assert sidecar["verification_status"] == "unverified"
    assert sidecar["text"] == "旧话" and sidecar["ts"] == ts
    assert "author" not in sidecar


def test_strip_legacy_unavailable_prefix():
    dirty = "用户引用的消息锚点不可核验（可能已裁剪或不属于当前对话），请勿猜测作者、时间或上下文：正文"
    clean, sidecar = strip_legacy_reply_prefix(dirty)
    assert clean == "正文"
    # 不可核验变体当年未保存原文：如实还原为无原文的 unavailable。
    assert sidecar == {"text": "", "verification_status": "unavailable"}


def test_strip_legacy_oldest_prefix():
    dirty = "用户回复了你今天 09:30发送的这条消息「最早的话」：正文"
    clean, sidecar = strip_legacy_reply_prefix(dirty)
    assert clean == "正文"
    assert sidecar["verification_status"] == "unverified"
    assert sidecar["text"] == "最早的话"


def test_strip_leaves_body_mentions_untouched():
    text = "我转述一下：用户引用回复：作者=用户，时间=x，message_id=y，原文「z」：这是正文的一部分"
    clean, sidecar = strip_legacy_reply_prefix(text)
    assert clean == text and sidecar is None


# ── /chat-log 投影 ───────────────────────────────────────────────────────

def test_parse_day_strips_legacy_prefix_into_sidecar():
    from admin.routers import chat_log

    # _parse_day 以 **用户**： 行作为正文起点；把脏前缀放在正文行内验证剥离。
    text = (
        "## 09:31\n"
        "**用户**：用户引用的消息锚点不可核验（可能已裁剪或不属于当前对话），请勿猜测作者、时间或上下文：接着说\n"
        "> speaker:user turn_id:u1\n"
        "**Companion**：好\n"
        "> emotion:neutral intensity:0 speaker:assistant turn_id:t1\n"
        "---\n"
    )
    rows = chat_log._parse_day(text)
    assert rows[0]["user"] == "接着说"
    assert rows[0]["reply_to"] == {"text": "", "verification_status": "unavailable"}


def test_get_day_projects_user_visible_text_and_sidecar(sandbox, monkeypatch):
    from tests.fixtures.session_grants import issue
    from admin.routers import chat_log
    from core.memory import event_log as event_log_module

    grant = issue(monkeypatch, owner="owner", char="char", label="fixture")
    base = datetime(2026, 10, 7, 12, 0, 0).timestamp()
    event_log_module.append("owner", "user", ".md 里的旧正文", turn_id="turn-x",
                            char_id="char", occurred_at=base)
    event_log_module.append("owner", "assistant", "回答", turn_id="turn-x",
                            char_id="char", occurred_at=base)
    scope = MemoryScope.reality_scope("owner", "char")
    sidecar = {"text": "被引用的原话", "ts": 1700000000.0, "message_id": "t2:user",
               "author": "user", "verification_status": "verified"}
    event_store.append_event(scope, dict(
        event_id="turn-x:user", turn_id="turn-x", seq=0, occurred_at=1700000100.0,
        actor="user", kind="user_message", channel="desktop", source="user_chat",
        raw_text="台账里的纯净正文", visible_text="台账里的纯净正文",
        raw_payload_json={"role": "user", "reply_to": sidecar}))
    event_store.append_event(scope, dict(
        event_id="turn-x:assistant", turn_id="turn-x", seq=1, occurred_at=1700000101.0,
        actor="assistant", kind="assistant_message", channel="desktop", source="user_chat",
        visible_text="回答"))
    rows = asyncio.run(chat_log.get_day(
        "2026-10-07", x_presence_session=grant.session_id,
        auth=SimpleNamespace(label="fixture")))["entries"]
    entry = next(row for row in rows if row.get("turn_id") == "turn-x")
    assert entry["user"] == "台账里的纯净正文"
    assert entry["reply_to"] == sidecar
    assert json.dumps(entry, ensure_ascii=False)  # 可序列化下发
