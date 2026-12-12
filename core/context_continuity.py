"""Bounded Reality context, separate from dialogue and long-term memory.

Receipts acknowledge successful model evaluation, never upload or user delivery.
Source material is always re-read so deletion and permission changes take effect.
"""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import logging
import sqlite3
import time

from core.sandbox import get_paths
from core.prompt_language import language, choose

logger = logging.getLogger(__name__)
WINDOW = 24 * 3600
PENDING_WINDOW = 7 * WINDOW


class ReceiptText(str):
    """Internal string metadata, copied to a prompt layer and stripped at the API."""
    def __new__(cls, text, receipt):
        value = super().__new__(cls, text)
        value.continuity_receipt = receipt
        return value


def _owner(uid):
    from core.config_loader import get_config
    return bool(uid) and str(uid) == str(get_config().get('scheduler', {}).get('owner_id', ''))


@contextmanager
def _db(uid, char_id, write=False):
    path = get_paths().context_continuity_db(uid, char_id=char_id)
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path if write else path.resolve().as_uri() + '?mode=ro', uri=not write, timeout=.25 if write else 1.0)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS receipts(kind TEXT, id TEXT, revision TEXT, seen_at REAL, PRIMARY KEY(kind,id));
                CREATE TABLE IF NOT EXISTS results(id INTEGER PRIMARY KEY, tool TEXT, ts REAL, content TEXT, device TEXT, talk_sent INTEGER);
                CREATE TABLE IF NOT EXISTS pin_candidates(id TEXT PRIMARY KEY,tool TEXT,captured_at REAL,generated_at REAL,expires_at REAL,validity TEXT,content TEXT);
                CREATE TABLE IF NOT EXISTS result_pins(id TEXT PRIMARY KEY,remaining INTEGER,revision TEXT);
                CREATE TABLE IF NOT EXISTS pin_turns(turn_id TEXT PRIMARY KEY,ts REAL);
            ''')
            db.execute('BEGIN IMMEDIATE')
            columns = {row[1] for row in db.execute('PRAGMA table_info(results)')}
            if 'device' not in columns:
                db.execute('ALTER TABLE results ADD COLUMN device TEXT')
            if 'talk_sent' not in columns:
                db.execute('ALTER TABLE results ADD COLUMN talk_sent INTEGER')
            db.execute('DELETE FROM receipts WHERE seen_at<?', (time.time() - 30 * WINDOW,))
            db.execute('DELETE FROM results WHERE ts<?', (time.time() - WINDOW,))
            db.execute('DELETE FROM pin_candidates WHERE expires_at<?',(time.time(),))
            db.execute('DELETE FROM result_pins WHERE id NOT IN (SELECT id FROM pin_candidates)')
            db.execute('DELETE FROM pin_turns WHERE ts<?',(time.time()-30*WINDOW,))
        yield db
        if write:
            db.commit()
    except BaseException:
        if write:
            db.rollback()
        raise
    finally:
        db.close()


def _stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return 0


def _revision(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _clock_text(value):
    stamp = _stamp(value)
    if not stamp:
        return ''
    return datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M')


def _clip(value, limit):
    text = ' '.join(str(value or '').split())
    if not text:
        return ''
    return text[:limit] + ('…' if len(text) > limit else '')


def _material_summary(kind, row):
    """Readable excerpt with the stable ID accepted by its scoped read tool."""
    if language() == 'en':
        if kind == 'upload':
            lines = [_clip(row.get('filename'), 80) or 'Unnamed file']
            if row.get('document_id'):
                lines.append(f"document_id={row['document_id']}; use read_document for the original and read_document_notes for notes.")
            lines.extend(filter(None, (_clock_text(row.get('created_at')), _clip(row.get('summary'), 280))))
            overview = row.get('overview') or {}
            if overview.get('text'):
                lines.append(f"Saved overview ({overview.get('status')}; first {overview.get('covered_chars', 0)}/{row.get('total_chars', 0)} characters): " + _clip(overview['text'], 700))
            progress = row.get('progress') or {}
            if row.get('source') == 'upload_file':
                lines.append(f"Body supplied: {progress.get('provided_chars', 0)}/{row.get('total_chars', 0)} characters; next unread offset {progress.get('next_unread_offset', 0)}. Supplied does not mean understood. Use continue mode.")
            lines.append('Existing description or excerpts are available; reread with tools for details.')
        else:
            title = _clip(row.get('title'), 80) or 'Life record'
            category = _clip(row.get('category'), 40)
            lines = [f'{title} ({category})' if category else title]
            if row.get('id'):
                lines.append(f"record_id={row['id']}; reread with read_life_records.")
            lines.extend(filter(None, (_clock_text(row.get('updated_at') or row.get('occurred_on')), _clip(row.get('note') or row.get('recognition_description'), 280))))
            lines.append('User record; model descriptions are unconfirmed and user corrections take priority. Use life-record tools for the full content.')
        return '\n'.join(lines)
    if kind == 'upload':
        title = _clip(row.get('filename'), 80) or '未命名文件'
        when = _clock_text(row.get('created_at'))
        excerpt = _clip(row.get('summary'), 280)
        lines = [title]
        if row.get('document_id'):
            lines.append(f"document_id={row['document_id']}；用read_document回读原文，用read_document_notes读笔记。")
        if when:
            lines.append(when)
        if excerpt:
            lines.append(excerpt)
        overview = row.get('overview') or {}
        if overview.get('text'):
            lines.append(f"已保存文档概要（{overview.get('status')}，覆盖前 {overview.get('covered_chars', 0)}/{row.get('total_chars', 0)} 字符）：" + _clip(overview['text'], 700))
        progress = row.get('progress') or {}
        if row.get('source') == 'upload_file':
            lines.append(f"正文工具已提供 {progress.get('provided_chars', 0)}/{row.get('total_chars', 0)} 字符，下一未提供位置 {progress.get('next_unread_offset', 0)}；提供不等于理解，可用文档 continue 模式接续。")
        lines.append('已有描述/正文摘录；需要细节时用资料回读工具查看。')
        return '\n'.join(lines)
    title = _clip(row.get('title'), 80) or '生活记录'
    category = _clip(row.get('category'), 40)
    heading = f'{title}（{category}）' if category else title
    when = _clock_text(row.get('updated_at') or row.get('occurred_on'))
    excerpt = _clip(row.get('note') or row.get('recognition_description'), 280)
    lines = [heading]
    if row.get('id'):
        lines.append(f"record_id={row['id']}；用read_life_records回读。")
    if when:
        lines.append(when)
    if excerpt:
        lines.append(excerpt)
    lines.append('用户记录；模型描述未经确认，用户校正优先。需要完整内容时用生活记录工具查看。')
    return '\n'.join(lines)


def _sources(uid, char_id):
    from core import character_document_library as library, life_records
    from core.tool_runtime.policy import _is_tool_enabled
    from core.tool_dispatcher import get_tools_schema
    visible = {(schema.get('function') or schema).get('name') for schema in get_tools_schema(uid=uid, char_id=char_id)}
    rows = []
    if 'read_document' in visible and _is_tool_enabled('read_document'):
        for row in library.candidates(uid, char_id):
            stable = {key: row.get(key) for key in ('document_id', 'sha256', 'filename', 'source', 'created_at', 'summary')}
            rows.append(('upload', row['document_id'], _revision(stable), _stamp(row['created_at']),
                         _material_summary('upload', row)))
    cfg = life_records.settings()
    if cfg['enabled'] and cfg['character_readable'] and 'read_life_records' in visible and _is_tool_enabled('read_life_records'):
        for row in life_records.character_candidates(uid, char_id=char_id):
            rows.append(('life', row['id'], str(row['revision']), _stamp(row['updated_at']),
                         _material_summary('life', row)))
    return rows


def messages(uid, char_id, *, now=None):
    """Read-only projection; calling this never consumes a pending item."""
    if not _owner(uid) or not char_id:
        return []
    now = time.time() if now is None else now
    try:
        with _db(uid, char_id) as db:
            seen = {(r['kind'], r['id']): dict(r) for r in db.execute('SELECT * FROM receipts')} if db else {}
        pending, recent = [], []
        for kind, identity, revision, timestamp, summary in _sources(uid, char_id):
            if not timestamp or timestamp < now - PENDING_WINDOW:
                continue
            receipt = seen.get((kind, identity))
            unread = not receipt or receipt['revision'] != revision
            if not unread and receipt['seen_at'] < now - WINDOW:
                continue
            message = {
                'role': 'system', '_layer': '10.6_pending_material' if unread else '10.7_recent_material',
                '_drop_priority': 85,
                'content': (choose('用户发来的文件：\n', 'File sent by the user:\n') if kind == 'upload' else choose('用户生活记录：\n', 'User life record:\n')) + summary[:1500],
                '_continuity_receipt': {'uid': uid, 'char_id': char_id, 'kind': kind, 'id': identity, 'revision': revision},
            }
            if not unread:
                message.pop('_continuity_receipt')
                if kind == 'upload':
                    message['content'] = choose('你可以调用工具回放用户曾发给你的文件具体内容。', 'Use the available tools to reread files the user previously sent.')
                else:
                    message['content'] = summary[:1500]
            (pending if unread else recent).append((timestamp, message))
        selected = sorted(pending, key=lambda pair: pair[0])[:3] + sorted(recent, reverse=True, key=lambda pair: pair[0])[:1]
        from core.tool_result_pins import messages as pin_messages
        pins = pin_messages(uid,char_id)
        return [message for _, message in selected] + result_messages(uid, char_id, now=now) + pins
    except Exception:
        logger.warning('[context_continuity] projection unavailable', exc_info=True)
        return []


def acknowledge(messages):
    """Call only after a successful model response, including a silent response."""
    for message in messages:
        receipt = message.get('_continuity_receipt')
        if not isinstance(receipt, dict):
            continue
        try:
            if not _owner(receipt['uid']):
                continue
            if not any(kind == receipt['kind'] and identity == receipt['id'] and revision == receipt['revision']
                       for kind, identity, revision, _, _ in _sources(receipt['uid'], receipt['char_id'])):
                continue
            with _db(receipt['uid'], receipt['char_id'], True) as db:
                # A repeated old prompt must not roll back a newer read receipt.
                db.execute('INSERT INTO receipts VALUES(?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET revision=excluded.revision,seen_at=excluded.seen_at',
                           (receipt['kind'], receipt['id'], receipt['revision'], time.time()))
                db.execute('DELETE FROM receipts WHERE rowid NOT IN (SELECT rowid FROM receipts ORDER BY seen_at DESC LIMIT 5000)')
        except Exception:
            logger.warning('[context_continuity] receipt unavailable', exc_info=True)


def retain_result(uid, char_id, tool, result):
    """Keep only the existing model-visible output, never raw_data or private thought."""
    from core.config_loader import get_config
    from core.tool_dispatcher import _TOOL_REGISTRY
    from core.tools.tool_result import to_tool_result
    if not _owner(uid) or not char_id or not get_config().get('action_trace', {}).get('enabled', True):
        return
    info = _TOOL_REGISTRY.get(tool, {})
    if not info:
        return
    if tool in {'peek_screen_content', 'read_life_records'} or (info.get('trace_result') is False and tool != 'observe_user_screen'):
        return
    from core.tools.tool_result import summary_limit
    safe = to_tool_result(result, meta={"tool_name": tool}).safe_summary[:summary_limit(tool)]
    payload = None
    try:
        payload = json.loads(safe)
    except (ValueError, TypeError, AttributeError):
        payload = None
    if tool == 'observe_user_screen':
        if not isinstance(payload, dict) or payload.get('status') != 'ok':
            return
    device = payload.get('device') if isinstance(payload, dict) else None
    if device not in {'desktop', 'mobile'}:
        device = None
    try:
        with _db(uid, char_id, True) as db:
            db.execute('INSERT INTO results(tool,ts,content,device,talk_sent) VALUES(?,?,?,?,?)',
                       (tool, time.time(), safe, device, None))
            db.execute('DELETE FROM results WHERE id NOT IN (SELECT id FROM results ORDER BY id DESC LIMIT 12)')
    except Exception:
        logger.warning('[context_continuity] result unavailable', exc_info=True)


def mark_run_talk(uid, char_id, *, started_at, talk_sent):
    """Write talk_sent onto this autonomy run's retained tool results."""
    if not _owner(uid) or not char_id:
        return
    try:
        started = float(started_at or 0)
    except (TypeError, ValueError):
        return
    try:
        with _db(uid, char_id, True) as db:
            db.execute(
                'UPDATE results SET talk_sent=? WHERE ts>=? AND talk_sent IS NULL',
                (1 if talk_sent else 0, started),
            )
    except Exception:
        logger.warning('[context_continuity] talk mark unavailable', exc_info=True)


def _device_phrase(device, pronoun):
    if device == 'desktop':
        return f'在{pronoun}的电脑上'
    if device == 'mobile':
        return f'在{pronoun}的手机上'
    return ''


def _readable_content(tool, content):
    """只投影结果内容，不把工程元数据或调用参数带入跨轮提示。"""
    from core.tools.tool_result import summary_limit
    limit = summary_limit(tool, 1400)
    try:
        payload = json.loads(content)
    except (ValueError, TypeError):
        if content.lstrip().startswith(('{', '[')):
            return choose('已收到结果，结构不完整或已截断。不要猜测缺失内容或重复执行动作。',
                          'A result arrived but is incomplete or truncated. Do not guess or repeat actions.')
        return content[:limit]
    def readable(value):
        if isinstance(value, dict):
            return '；'.join(f'{key}：{readable(item)}' for key, item in value.items()
                             if key not in {'principal', 'origin', 'causation', 'revision', 'size',
                                            'grant_revision', 'operation', 'path', 'parameters',
                                            'arguments', 'raw_data', 'device', 'fingerprint',
                                            'request_id', 'uid', 'char_id', 'realm', 'ok', 'status'}
                             and item not in (None, ''))
        if isinstance(value, list):
            return '；'.join(readable(item) for item in value)
        return str(value)
    if not isinstance(payload, dict):
        return readable(payload)[:limit]
    if payload.get('ok') is False or payload.get('status') in {'error', 'failed'}:
        return (choose('失败：', 'Failed: ') + readable(payload.get('error') or payload.get('message') or choose('操作未完成', 'operation not completed')))[:limit]
    text = payload.get('观察') or payload.get('caption') or payload.get('safe_summary') or payload.get('summary')
    if not text:
        text = readable(payload)
    elif isinstance(text, (dict, list)):
        text = readable(text)
    if tool.startswith('self_') and isinstance(payload.get('result'), str) and payload['result'] in {'updated', 'created', 'deleted'}:
        text = {'updated': choose('文件已更新', 'File updated'), 'created': choose('文件已创建', 'File created'), 'deleted': choose('文件已删除', 'File deleted')}[payload['result']]
    return str(text or (choose('操作成功', 'Operation succeeded') if payload.get('ok') is True else choose('未提供结果内容', 'No result content provided')))[:limit]


def _tool_result_projection(row, pronoun):
    when = datetime.fromtimestamp(row['ts']).strftime('%H:%M')
    keys = set(row.keys())
    device = row['device'] if 'device' in keys else None
    talk_sent = row['talk_sent'] if 'talk_sent' in keys else None
    if language() == 'en':
        location = f' on the user {device}' if device else ''
        speech = 'spoke' if talk_sent not in (None, 0) else 'did not speak'
        return (f'{when} During an autonomous wake you used {row["tool"]}{location}: '
                f'{_readable_content(row["tool"], row["content"])}. You {speech}.')
    phrase = _device_phrase(device, pronoun)
    spoken = '有' if talk_sent not in (None, 0) else '无'
    location = f' {phrase}' if phrase else ''
    if row['tool'] == 'observe_user_screen':
        return (f'{when} 你被唤醒时看了一眼{pronoun}{"的电脑" if device == "desktop" else "的手机" if device == "mobile" else "的屏幕"}：'
                f'{_readable_content(row["tool"], row["content"])}。你{spoken}发言。')
    return (
        f'{when} 你被唤醒时调用的工具 {row["tool"]}{location}的结果：'
        f'{_readable_content(row["tool"], row["content"])}。你{spoken}发言。'
    )


def result_messages(uid, char_id, *, now=None):
    from core.config_loader import get_config
    from core.tool_runtime.policy import tool_enabled_for_character
    from core.memory.user_facts import get_user_pronoun
    from core.self_management.policy import tool_allowed
    if not _owner(uid) or not char_id:
        return []
    if not get_config().get('action_trace', {}).get('enabled', True):
        return []
    now = time.time() if now is None else now
    with _db(uid, char_id) as db:
        rows = list(db.execute('SELECT * FROM results WHERE ts>? ORDER BY id DESC LIMIT 3', (now - WINDOW,))) if db else []
    pronoun = get_user_pronoun(uid, char_id=char_id)
    result = []
    from core.tool_result_pins import view as pin_view, allowed as pin_allowed
    pinned={(r['tool'],r['content']) for r in pin_view(uid,char_id) if pin_allowed(uid,char_id,r['tool'])}
    for row in rows:
        if (row['tool'],row['content']) in pinned:
            continue
        if not tool_enabled_for_character(row['tool'], char_id) or not tool_allowed(uid, char_id, row['tool']):
            continue
        if row['tool'] == 'observe_user_screen':
            from core.perception.screen_observation import enabled
            if not enabled():
                continue
        result.append({'role': 'system', '_layer': '10.8_recent_tool_results', '_drop_priority': 85,
                       '_safe_receipt': (row['tool'], row['ts'], row['content'], None, None),
                       'content': _tool_result_projection(row, pronoun)})
    return result


def observability(uid, char_id):
    from core.tool_result_pins import view as pin_view
    pins=[{k:r[k] for k in ('id','tool','generated_at','expires_at','remaining')} for r in pin_view(uid,char_id)]
    with _db(uid, char_id) as db:
        receipts = [dict(r) for r in db.execute('SELECT kind,id,seen_at FROM receipts ORDER BY seen_at DESC LIMIT 50')] if db else []
        results = [dict(r) for r in db.execute('SELECT id,tool,ts,length(content) chars FROM results WHERE ts>? ORDER BY id DESC', (time.time() - WINDOW,))] if db else []
    projected = messages(uid, char_id)
    return {'pending_count': sum(m['_layer'] == '10.6_pending_material' for m in projected),
            'pending_count_is_bounded': True, 'receipts': receipts, 'tool_results': results,
            'tool_result_window_hours': 24, 'pending_window_days': 7,
            'read_means': 'successful_model_evaluation_not_user_delivery','pinned_results':pins}
