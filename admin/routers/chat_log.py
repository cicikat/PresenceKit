"""聊天日志只读接口
GET /chat-log/dates      — 返回所有可用日期列表（倒序）
GET /chat-log/{date}     — 返回单日解析后的对话条目
owner_qq 由后端从 config 读取，接口路径不暴露 QQ 号。
"""

import json as _json
import logging
import re
import asyncio
import calendar
import sqlite3
import gzip
from datetime import date as CalendarDate, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException

from admin.auth import require_scopes
from core.config_loader import get_config
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope
from core.sandbox import get_paths, safe_user_id

router = APIRouter()
logger = logging.getLogger(__name__)

_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _parse_day(text: str) -> list[dict]:
    """
    把单日 MD 文本解析成 entry 列表。
    格式：
      ## HH:MM
      **用户**：...
      > turn_id:...
      **他**：...
      > emotion:... intensity:N turn_id:...
      ---
    返回 time/user/assistant，以及可信 assistant 尾部元数据中的可选 turn_id。
    能解析多少算多少；整体无法识别时返回空列表由调用方处理。
    """
    entries = []
    # 按 ## HH:MM 时间行切块。正文里的普通 Markdown 标题（## 标题）不是块界，
    # 不得把一条消息切碎（chat-ordering Phase B）。
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if re.match(r'^## \d{2}:\d{2}', line):
            if current:
                blocks.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append(current)

    for block in blocks:
        if not block:
            continue
        time_line = block[0]
        m = re.match(r'^## (\d{2}:\d{2})', time_line)
        if not m:
            continue
        time_str = m.group(1)

        user_lines: list[str] = []
        assistant_lines: list[str] = []
        state = "seek_user"
        turn_id = ""
        user_turn_id = ""
        trigger = ""

        for index, line in enumerate(block[1:], start=1):
            stripped = line.strip()
            # --- 只有作为块终止符（其后无非空行）时才结束本块；正文中的
            # 分隔线是消息内容，不得截断（chat-ordering Phase B）。
            if stripped == "---" and not any(item.strip() for item in block[index + 1:]):
                break
            # Only the writer's terminal assistant footer can identify a reply.
            # Quotes inside message bodies (even metadata-shaped quotes) are text.
            tail = ""
            tail_is_terminal = False
            if stripped.startswith("> "):
                for offset, item in enumerate(block[index + 1:], start=index + 1):
                    if item.strip():
                        tail = item.strip()
                        tail_is_terminal = not any(rest.strip() for rest in block[offset + 1:])
                        break
            assistant_meta = (
                state == "in_assistant"
                and re.fullmatch(r'> emotion:\S+ intensity:\d+(?: \S+:\S+)*', stripped)
                and tail == "---"
                and tail_is_terminal
            )
            user_meta = (
                state == "in_user"
                and re.fullmatch(r'> (?:speaker:user|turn_id:\S+)(?: \S+:\S+)*', stripped)
                and (re.match(r'^\*\*(?!用户\*\*)(.+?)\*\*[：:]', tail)
                     or (tail in ('', '---') and stripped.startswith('> speaker:user')))
            )
            if assistant_meta or user_meta:
                if assistant_meta:
                    fields = stripped[2:].split()
                    trigger = next((part.partition(':')[2] for part in fields if part.startswith('trigger:')), '')
                    ids = [part.partition(":")[2] for part in fields if part.startswith("turn_id:")]
                    speakers = [part for part in fields if part.startswith("speaker:")]
                    if len(ids) == 1 and speakers in ([], ["speaker:assistant"]):
                        turn_id = ids[0]
                if user_meta:
                    # Extract the user-side turn id as its own field: it is
                    # NOT the canonical entry turn_id (only the assistant
                    # footer is trusted for that), but unanswered/truncated
                    # blocks still need a stable grouping key (Phase B).
                    user_ids = [part.partition(':')[2] for part in stripped[2:].split()
                                if part.startswith('turn_id:')]
                    if len(user_ids) == 1:
                        user_turn_id = user_ids[0]
                    state = "seek_assistant"
                else:
                    state = "done"
                continue

            if state == "seek_user":
                if stripped.startswith("**用户**：") or stripped.startswith("**用户**:"):
                    content = re.sub(r'^\*\*用户\*\*[：:]', '', stripped)
                    user_lines.append(content)
                    state = "in_user"
                else:
                    char_match = re.match(r'^\*\*(.+?)\*\*[：:](.*)', stripped)
                    if char_match:
                        assistant_lines.append(char_match.group(2))
                        state = "in_assistant"
            elif state == "in_user":
                if stripped.startswith("**") and "**：" in stripped or "**:" in stripped:
                    # 可能是他行
                    char_match = re.match(r'^\*\*(.+?)\*\*[：:](.*)', stripped)
                    if char_match and char_match.group(1) != "用户":
                        assistant_lines.append(char_match.group(2))
                        state = "in_assistant"
                    else:
                        user_lines.append(stripped)
                else:
                    user_lines.append(stripped)
            elif state == "seek_assistant":
                char_match = re.match(r'^\*\*(.+?)\*\*[：:](.*)', stripped)
                if char_match and char_match.group(1) != "用户":
                    assistant_lines.append(char_match.group(2))
                    state = "in_assistant"
            elif state == "in_assistant":
                assistant_lines.append(stripped)

        user_text = "\n".join(user_lines).strip()
        assistant_text = "\n".join(assistant_lines).strip()

        if not user_text and not assistant_text:
            continue

        # Legacy 兜底：改版前引用前缀直接拼进用户正文落盘。读取投影时统一
        # 剥离三种旧脏前缀（及最早的「用户回复了你…」格式），并尽量还原
        # 为结构化 reply_to sidecar；正文中间的同形文字不动。
        from core.reply_context import strip_legacy_reply_prefix
        user_text, legacy_reply_to = strip_legacy_reply_prefix(user_text)

        entries.append({
            "time": time_str,
            "user": user_text,
            "assistant": assistant_text,
            **({"turn_id": turn_id} if turn_id else {}),
            **({"user_turn_id": user_turn_id} if user_turn_id and user_turn_id != turn_id else {}),
            **({"reply_to": legacy_reply_to} if legacy_reply_to else {}),
            **({'entry_kind': 'narration'} if trigger == 'action_trace' else {}),
        })

    return entries


@router.get("/dates", summary="获取聊天日志日期列表")
async def list_dates(
    char_id: str | None = None,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    auth=Depends(require_scopes("memory.read")),
):
    from admin.session_requests import session_grant
    grant = session_grant(x_presence_session, getattr(auth, "label", "legacy-admin"))
    if char_id is not None and char_id != grant.char_id:
        raise HTTPException(status_code=403, detail="character_not_authorized")
    resolved = grant.char_id
    from core.memory import event_log as _event_log

    dates = list(_event_log.list_days(grant.owner_id, char_id=resolved))
    from core.memory.action_trace import recent
    from datetime import datetime
    dates.extend(datetime.fromtimestamp(row['display_activity']['ts']).strftime('%Y-%m-%d')
                 for row in recent(grant.owner_id, resolved, max_items=30, window_hours=24 * 36500)
                 if isinstance(row.get('display_activity'), dict))
    from core.conversation_execution import stopped_turns
    dates.extend(datetime.fromtimestamp(row['created_at']).strftime('%Y-%m-%d')
                 for row in stopped_turns(grant.memory_scope))
    try:
        from core import conversation_control as _control
        dates.extend(datetime.fromtimestamp(item['ts']).strftime('%Y-%m-%d')
                     for item in _control.tool_displays(grant.memory_scope) if item.get('ts'))
    except Exception:
        pass
    dates = sorted(set(dates), reverse=True)
    return {"dates": dates, "count": len(dates)}


@router.get("/stats/calendar", summary="对话热力图与每日用量")
async def calendar_stats(
    period: Literal["day", "week", "month", "year"] = "month",
    date: CalendarDate | None = None,
    start: CalendarDate | None = None,
    end: CalendarDate | None = None,
    char_id: str | None = None,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    auth=Depends(require_scopes("memory.read", "state.read")),
):
    """自然日数据；周从周一开始。显式起止日期最多 366 天，含首尾。"""
    from core.conversation_stats import query
    from admin.session_requests import session_grant
    grant = session_grant(x_presence_session, getattr(auth, "label", "legacy-admin"))
    if char_id is not None and char_id != grant.char_id:
        raise HTTPException(status_code=403, detail="character_not_authorized")
    resolved = grant.char_id
    owner = grant.owner_id
    if not owner:
        raise HTTPException(503, "owner_id not configured")
    # Unscoped legacy directories cannot prove which character owns a turn.
    log_dir = resolve_path(MemoryScope.reality_scope(safe_user_id(owner), resolved), "event_log")
    anchor = date or CalendarDate.today()
    if (start is None) != (end is None):
        raise HTTPException(422, "start and end must be supplied together")
    if start is None:
        if period == "day":
            start = end = anchor
        elif period == "week":
            start = anchor - timedelta(days=anchor.weekday())
            end = start + timedelta(days=6)
        elif period == "month":
            start = anchor.replace(day=1)
            end = anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
        else:
            start, end = anchor.replace(month=1, day=1), anchor.replace(month=12, day=31)
    if end < start or (end - start).days > 365 or start.year < 1970 or end == CalendarDate.max:
        raise HTTPException(422, "range must contain 1 to 366 days")

    def read():
        result = query(start, end, uid=owner, char_id=resolved)
        for item in result["days"]:
            item.setdefault("chat_rounds_source", "counter")
            if item["coverage"] != "complete":
                path = log_dir / (item["date"] + ".md")
                archive = path.with_suffix(".md.gz")
                text = path.read_text(encoding="utf-8") if path.exists() else ""
                if archive.exists():
                    with gzip.open(archive, "rt", encoding="utf-8") as source:
                        archived_text = source.read()
                    if text:
                        from core.memory.event_log import _merge_day_texts
                        text = _merge_day_texts(text, archived_text)
                    else:
                        text = archived_text
                if text:
                    entries = _parse_day(text)
                    pairs = [entry for entry in entries if entry["user"] and entry["assistant"]
                             and entry.get("entry_kind") != "narration"]
                    count = len({entry["turn_id"] for entry in pairs if entry.get("turn_id")})
                    count += sum(not entry.get("turn_id") for entry in pairs)
                    item["chat_rounds"] = max(item["chat_rounds"] or 0, count)
                    item["chat_rounds_source"] = "retained_chat_log_partial"
            if item["date"] > CalendarDate.today().isoformat():
                item["coverage"] = "future"
                for key in ("chat_rounds", "tool_calls", "image_views", "input_tokens", "output_tokens", "total_tokens"):
                    item[key] = None
        return result
    try:
        result = await asyncio.to_thread(read)
    except (OSError, EOFError, sqlite3.Error):
        raise HTTPException(503, "conversation statistics unavailable") from None
    result.update(start=start.isoformat(), end=end.isoformat(), char_id=resolved,
                  period=period, week_starts_on="monday", schema_version=1)
    result["totals"] = {key: sum(item[key] or 0 for item in result["days"])
                        for key in ("chat_rounds", "tool_calls", "image_views", "input_tokens", "output_tokens", "total_tokens", "usage_missing_calls")}
    result["totals_partial"] = any(item["coverage"] in {"partial", "unavailable"}
                                    or item["usage_missing_calls"] for item in result["days"])
    return result


@router.get("/{date}", summary="获取单日聊天日志")
async def get_day(
    date: str,
    char_id: str | None = None,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    auth=Depends(require_scopes("memory.read")),
):
    if not _DATE_RE.match(date):
        raise HTTPException(status_code=422, detail="date format must be YYYY-MM-DD")
    from admin.session_requests import session_grant
    grant = session_grant(x_presence_session, getattr(auth, "label", "legacy-admin"))
    if char_id is not None and char_id != grant.char_id:
        raise HTTPException(status_code=403, detail="character_not_authorized")
    resolved = grant.char_id
    from core.memory import event_log as _event_log

    owner = grant.owner_id
    new_dir = _event_log._event_log_read_dir(owner, char_id=resolved)
    old_dir = _event_log._legacy_read_dir_if_eligible(owner, resolved)
    text = _event_log._read_day_union(new_dir, old_dir, date)
    from core.conversation_recovery import filter_log
    text = filter_log(grant.memory_scope, text)
    entries = _parse_day(text)
    day_found = (new_dir / f"{date}.md").exists() or (
        old_dir is not None and (old_dir / f"{date}.md").exists()
    )
    # Recover tool receipts from the durable display index (Phase B), merged
    # with the bounded action trace. The trace is a 30-entry Prompt ring; the
    # conversation_control tool_display table is never ring-evicted, so older
    # chains survive. Older action echoes remain narration; no inferred
    # success or chain IDs.
    from core.memory.action_trace import recent
    from datetime import datetime
    scope = MemoryScope.reality_scope(grant.owner_id, resolved)
    activities = [row['display_activity'] for row in recent(grant.owner_id, resolved, max_items=30, window_hours=24 * 36500)
                  if isinstance(row.get('display_activity'), dict)
                  and datetime.fromtimestamp(row['display_activity']['ts']).strftime('%Y-%m-%d') == date]
    try:
        from core import conversation_control as _control
        persisted = [item for item in _control.tool_displays(scope)
                     if item.get('ts') and datetime.fromtimestamp(item['ts']).strftime('%Y-%m-%d') == date]
    except Exception:
        persisted = []
    if persisted:
        by_event = {item['event_id']: item for item in activities}
        for item in persisted:
            existing = by_event.get(item['event_id'])
            if existing is None:
                activities.append(item)
            else:
                for key in ('turn_id', 'request_id', 'chain_id', 'origin', 'tool_name', 'status', 'summary', 'ts'):
                    if item.get(key):
                        existing[key] = item[key]
        activities.sort(key=lambda item: item.get('ts') or 0)
    # Deleted turns are fenced by the recovery visibility table — the same
    # hidden source filter_log (above) and stopped_turns() already use.
    # Durable tool_display rows are never ring-evicted, so without this
    # filter a deleted turn's tool cards would survive as orphans after
    # its user/assistant bubbles were hidden (GPT review, PR #103).
    from core.conversation_recovery import hidden_ids
    hidden = hidden_ids(grant.memory_scope)
    if hidden:
        activities = [item for item in activities if item.get('turn_id') not in hidden]
    activity_ids = {item['event_id'] for item in activities}
    from core.conversation_execution import stopped_turns
    stopped_for_day = [row for row in stopped_turns(grant.memory_scope)
                       if datetime.fromtimestamp(row['created_at']).strftime('%Y-%m-%d') == date]
    if not day_found and not activities and not stopped_for_day:
        raise HTTPException(status_code=404, detail="log not found")
    entries = [entry for entry in entries if not (entry.get('entry_kind') == 'narration' and entry.get('turn_id') in activity_ids)]
    entries.extend({'time': datetime.fromtimestamp(item['ts']).strftime('%H:%M'), 'ts': item['ts'],
                    'user': '', 'assistant': '', 'tool_activity': item} for item in activities)
    # Display-only projection from the canonical ledger; never replace memory text.
    # Missing/older ledgers retain the legacy plain-text history.
    from core.memory.event_query import get_event, EventQueryError
    from core.session_scope import completed_requests_for_turns
    requests = completed_requests_for_turns(owner_id=grant.owner_id, char_id=resolved)
    # Authoritative durable projection (Phase A): desktop requests never pass
    # through session_scope, but their executions row binds turn_id at
    # completion, so /chat-log no longer depends on mobile_realtime for them.
    try:
        from core import conversation_control as _control
        requests.update(_control.turn_request_map(scope))
    except Exception:
        logger.debug("[chat_log] turn_request_map 读取失败", exc_info=True)
    for activity in activities:
        if activity.get('turn_id') and activity.get('request_id'):
            requests[activity['turn_id']] = activity['request_id']

    def _project_media_refs(event: dict | None) -> list[dict]:
        if not event or event.get("tombstoned"):
            return []
        return [
            {
                key: value
                for key, value in ref.items()
                if key in ("kind", "filename", "sha256", "availability") and value
            }
            for ref in (event.get("media_refs") or [])
            if isinstance(ref, dict)
        ]

    for entry in entries:
        if not entry.get("turn_id"):
            continue
        turn_id = entry["turn_id"]
        assistant_event = None
        user_event = None
        try:
            assistant_event = get_event(scope, turn_id + ":assistant", include_isolated=True)
        except EventQueryError:
            assistant_event = None
        try:
            user_event = get_event(scope, turn_id + ":user", include_isolated=True)
        except EventQueryError:
            user_event = None
        if assistant_event and not assistant_event.get('tombstoned'):
            occurred_at = assistant_event.get('occurred_at')
            if isinstance(occurred_at, (int, float)) and occurred_at > 0:
                entry['ts'] = occurred_at
        if user_event and not user_event.get('tombstoned'):
            occurred_at = user_event.get('occurred_at')
            if isinstance(occurred_at, (int, float)) and occurred_at > 0:
                entry['user_ts'] = occurred_at
            # 用户侧与 assistant 对称的权威投影：visible_text 覆盖 .md 正文，
            # 结构化 reply_to sidecar 随 entry 下发。旧 user_event 的
            # visible_text 可能仍带改版前拼入的脏前缀，投影时同样剥离；
            # 已存 sidecar 优先于从脏前缀还原出的结果。
            if user_event.get("visible_text"):
                from core.reply_context import (
                    normalize_reply_sidecar,
                    strip_legacy_reply_prefix,
                )
                clean_user, parsed_reply_to = strip_legacy_reply_prefix(
                    user_event["visible_text"])
                entry["user"] = clean_user
                stored_reply_to = normalize_reply_sidecar(user_event.get("reply_to"))
                projected_reply_to = stored_reply_to or parsed_reply_to
                if projected_reply_to:
                    entry["reply_to"] = projected_reply_to
        if turn_id in requests:
            entry['request_id'] = requests[turn_id]
        if (
            entry.get("assistant")
            and assistant_event
            and not assistant_event.get("tombstoned")
            and assistant_event.get("visible_text")
        ):
            from core.response_processor import inline_display_text, strip_render_tags
            visible = inline_display_text(assistant_event["visible_text"])
            entry["assistant"] = strip_render_tags(visible)
            entry["assistant_display_text"] = visible
        media_refs = _project_media_refs(user_event) or _project_media_refs(assistant_event)
        if media_refs:
            entry["media_refs"] = media_refs
    # R2 retains display/identity metadata beyond the short-lived request cache.
    # Existing date discovery and day-by-day lazy loading remain authoritative.
    from core.mobile_realtime import finals_for_turns
    projected = finals_for_turns(scope, [e["turn_id"] for e in entries if e.get("turn_id")])
    for entry in entries:
        final = projected.get(entry.get("turn_id"))
        if final:
            entry.update(assistant=final["content"], assistant_display_text=final["display_text"],
                         msg_id=final["msg_id"], request_id=final["request_id"], artifacts=final["artifacts"])
    from core.conversation_execution import stopped_turns
    from datetime import datetime
    committed = {e.get('turn_id') for e in entries if 'tool_activity' not in e}
    pending = stopped_turns(grant.memory_scope)
    if pending:
        from core.conversation_control import snapshot
        current = snapshot(grant.memory_scope)
        states = {e['turn_id']: e['state'] for e in current['executions'] + current['recent_terminal'] + current['recent_results']}
    for stopped in pending:
        if stopped['turn_id'] in committed:
            continue
        at = datetime.fromtimestamp(stopped['created_at'])
        if at.strftime('%Y-%m-%d') == date:
            from core.reply_context import strip_legacy_reply_prefix
            stopped_user, stopped_reply = strip_legacy_reply_prefix(stopped['user_text'])
            entries.append({'time': at.strftime('%H:%M'), 'ts': stopped['created_at'],
                            'turn_id': stopped['turn_id'], 'request_id': stopped['request_id'],
                            'user': stopped_user, 'assistant': stopped['assistant_text'],
                            **({'reply_to': stopped_reply} if stopped_reply else {}),
                            'state': states.get(stopped['turn_id'], 'stopped' if stopped['turn_id'].startswith('stopped_')
                                                 else 'incomplete'), 'incomplete': True,
                            'media_refs': _json.loads(stopped['media_refs'])})
    # Turn-level grouping + strictly monotonic ordering (Phase B).
    # The old (minute, has_ts, ts) key reversed same-minute order: a no-ts
    # early turn sorted after every ts-bearing later turn. Anchors now carry
    # forward in natural (file/append) order, so a missing ts can never make
    # an early entry overtake a later one. Tools carrying a turn_id are bound
    # to their turn's anchor and sit immediately before the turn's combined
    # user+assistant record (whose ts is the reply completion time); unbound
    # (autonomy) tools stand at their own timestamp between turns.
    for index, entry in enumerate(entries):
        entry['_seq'] = index

    def _minute_epoch(entry):
        try:
            return datetime.strptime(f"{date} {entry['time'][:5]}", '%Y-%m-%d %H:%M').timestamp()
        except (ValueError, TypeError):
            return 0.0

    last_anchor = None
    for entry in entries:
        base = entry.get('user_ts') or entry.get('ts')
        if isinstance(base, (int, float)) and base > 0:
            entry['_anchor'] = float(base)
            last_anchor = float(base)
        elif last_anchor is not None:
            # Inherit the previous anchor, but never below the entry's own
            # minute: a no-ts 10:05 turn must not be pulled back to a 10:00
            # anchor and leapfrog a 10:02 autonomy/stopped entry (GPT
            # review, PR #103). The floored anchor is itself monotonic, so
            # it becomes the carry-forward anchor for what follows.
            entry['_anchor'] = max(last_anchor, _minute_epoch(entry))
            last_anchor = entry['_anchor']
        else:
            entry['_anchor'] = _minute_epoch(entry)
            last_anchor = entry['_anchor']
    turn_anchors = {entry['turn_id']: entry['_anchor'] for entry in entries
                    if entry.get('turn_id') and 'tool_activity' not in entry}
    # user_turn_id stays a separate read-only grouping key (never promoted
    # to the canonical turn_id): tools bound to an unanswered turn's lineage
    # id still anchor to that turn instead of floating at their own ts.
    for entry in entries:
        if entry.get('user_turn_id') and 'tool_activity' not in entry:
            turn_anchors.setdefault(entry['user_turn_id'], entry['_anchor'])

    def order(entry):
        if 'tool_activity' in entry:
            activity = entry['tool_activity']
            anchor = turn_anchors.get(activity.get('turn_id'), entry['_anchor'])
            return (anchor, 1, entry.get('ts') or 0, entry['_seq'])
        return (entry['_anchor'], 2, 0, entry['_seq'])

    entries.sort(key=order)
    for entry in entries:
        entry.pop('_seq', None)
        entry.pop('_anchor', None)
    raw_fallback = len(entries) == 0 and bool(text.strip())
    try:
        from core.tools.chat_artifacts import artifacts_for_turns
        linked = artifacts_for_turns(
            [e["turn_id"] for e in entries if e.get("turn_id")],
            uid=grant.owner_id, char_id=resolved, credential=grant.token_label,
        )
        for entry in entries:
            if entry.get("turn_id") in linked:
                entry["artifacts"] = linked[entry["turn_id"]]
    except Exception:
        logger.debug("[chat_log] artifacts 关联读取失败", exc_info=True)

    return {
        "date": date,
        "entries": entries,
        "raw_fallback": raw_fallback,
    }
