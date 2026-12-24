"""Owner-only tool display events; arguments and results never leave this boundary."""
from contextvars import ContextVar
from functools import wraps
import json
import time
from uuid import uuid4

_chain = ContextVar('tool_display_chain', default=None)
_call = ContextVar('tool_display_call', default=None)
_owner_turn = ContextVar('tool_display_owner_turn', default=None)


def associate_owner_turn(function):
    """Link only calls actually executed inside this owner request."""
    @wraps(function)
    async def wrapped(*args, **kwargs):
        scope = {'active': True, 'events': [], 'request_id': kwargs.get('request_id') or ''}
        token = _owner_turn.set(scope)
        try:
            result = await function(*args, **kwargs)
            turn_id = result.get('turn_id') if isinstance(result, dict) else None
            if turn_id:
                from core.memory.action_trace import link_display_turn
                try:
                    from core.agent_runtime.chat_tasks import bind_turn
                    bind_turn(scope, turn_id)
                    link_display_turn(scope['events'], turn_id, scope['request_id'])
                except Exception:
                    pass  # Display association cannot fail an accepted chat.
            return result
        finally:
            scope['active'] = False
            _owner_turn.reset(token)
    return wrapped


def display_chain(function):
    @wraps(function)
    async def wrapped(*args, **kwargs):
        token = _chain.set(uuid4().hex)
        try:
            return await function(*args, **kwargs)
        finally:
            _chain.reset(token)
    return wrapped


def has_dispatched():
    scope = _owner_turn.get()
    return bool(scope and scope.get("active") and scope.get("tasks"))


def current_call():
    return _call.get()


# Reserved tool-call keys: the executing model may attach a one-line,
# human-facing summary of what this specific call is for. The keys are
# display metadata, never tool arguments: they are stripped here, before
# any execution path, and surfaced on the activity event as ``summary``.
_RESERVED_ARG_KEYS = ('purpose', 'summary')
_SUMMARY_MAX_CHARS = 200


def extract_summary(tool_args):
    """Split reserved display keys off tool_args.

    Returns (clean_args, summary). clean_args is a copy without the
    reserved keys (the caller's dict is never mutated); summary is ''
    when neither key carries usable text.
    """
    if not isinstance(tool_args, dict) or not any(key in tool_args for key in _RESERVED_ARG_KEYS):
        return tool_args, ''
    clean = {key: value for key, value in tool_args.items() if key not in _RESERVED_ARG_KEYS}
    from core.helper_prose import violations_in_prose

    summary = ''
    for key in _RESERVED_ARG_KEYS:
        raw = tool_args.get(key)
        if isinstance(raw, str) and raw.strip():
            candidate = raw.strip()[:_SUMMARY_MAX_CHARS]
            if not violations_in_prose(candidate):
                summary = candidate
                break
    return clean, summary



def _private_artifact_summary(tool_name, args, uid, char_id):
    if not isinstance(args, dict):
        return False
    if tool_name == "space_update" and "view" in args:
        return True
    if tool_name == "write_artifact":
        return args.get("private_draft") is True
    if tool_name in {"read_artifact", "update_artifact"}:
        artifact_id = args.get("artifact_id")
    elif tool_name in {"space_add_item", "space_update_item"}:
        data = args.get("data")
        if isinstance(data, dict) and data.get("kind") == "html_artifact":
            artifact_id = data.get("artifact_id")
        elif args.get("type") == "artifact_ref" or tool_name == "space_update_item":
            artifact_id = args.get("ref")
        else:
            return False
    else:
        return False
    if not isinstance(artifact_id, str) or not artifact_id:
        return False
    from core.tools.chat_artifacts import get_artifact_record

    try:
        record = get_artifact_record(artifact_id, uid=uid, char_id=char_id)
        return bool(record and record.get("private_draft") is True)
    except (ValueError, OSError, TypeError):
        return True


async def execute_visible(function, tool_name, tool_args, user_id, target_id,
                          is_group, session_state, **kwargs):
    from core.session_scope import mark_request_side_effects_started
    mark_request_side_effects_started()
    tool_args, summary = extract_summary(tool_args)
    # Keep group, admin and Dream execution out of the single-owner transcript.
    from core.config_loader import get_config
    owner = str(get_config().get('scheduler', {}).get('owner_id') or '')
    origin = kwargs['origin']
    if is_group or str(user_id) != owner or origin not in {
        'user_live', 'assistant_loop', 'assistant_loop_relay', 'autonomy_loop',
        'autonomy_self_management', 'assistant_self_management',
    }:
        return await function(tool_name, tool_args, user_id, target_id, is_group, session_state, **kwargs)
    event = {
        'type': 'tool_activity', 'event_id': uuid4().hex,
        'chain_id': _chain.get() or uuid4().hex,
        'char_id': kwargs['char_id'], 'source': 'reality',
        'tool_name': tool_name[:128], 'status': 'running', 'ts': time.time(),
        'origin': 'autonomy' if origin.startswith('autonomy') else 'chat',
    }
    from core.tools.dream_recall import NAMES, blocks
    if summary and tool_name not in NAMES and not blocks(tool_name) and not _private_artifact_summary(tool_name, tool_args, user_id, kwargs['char_id']):
        event['summary'] = summary
    token = _call.set(event)
    owner_turn = _owner_turn.get()
    if owner_turn and owner_turn['active']:
        owner_turn['events'].append((str(user_id), kwargs['char_id'], event['event_id']))
        if owner_turn['request_id']:
            event['request_id'] = owner_turn['request_id']
    async def publish():
        try:
            from channels.desktop_ws import _send_json
            await _send_json(dict(event))
        except Exception:
            pass  # Display cannot change tool execution.
    from core.agent_runtime.chat_tasks import eligible
    if not eligible(event):
        await publish()
    try:
        outcome = await function(tool_name, tool_args, user_id, target_id, is_group, session_state, **kwargs)
        event['status'] = ('pending_confirmation' if outcome.confirmation_request else
                           'success' if outcome.status == 'tool_executed' else
                           'unknown' if outcome.status == 'outcome_unknown' else 'error')
        if tool_name.startswith('device_file_') and outcome.status == 'tool_executed':
            try:
                result = json.loads(outcome.result)
            except (TypeError, ValueError):
                result = {}
            if isinstance(result, dict) and result.get('task_status') in {
                'queued', 'running', 'paused', 'waiting_user',
            }:
                event['status'] = 'running'
        return outcome
    except BaseException:
        event['status'] = 'unknown'
        raise
    finally:
        try:
            if event.get('task_id') and owner_turn:
                owner_turn.setdefault('tasks', []).append((str(user_id), kwargs['char_id'], event['task_id']))
            else:
                from core.memory.action_trace import finalize_display
                finalize_display(str(user_id), kwargs['char_id'], event)
                await publish()
        except Exception:
            pass
        _call.reset(token)
