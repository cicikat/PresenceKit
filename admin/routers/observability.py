from admin.character_dependencies import require_character_reader
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel
from admin.auth import require_scopes

router = APIRouter()


@router.get("/observability/memory-task-outbox", summary="读取记忆补偿队列计数（不含正文）")
async def memory_task_outbox_observability(_auth=Depends(require_scopes("state.read"))):
    from core.post_process.memory_outbox import snapshot
    return snapshot()


@router.get("/observability/dream-settings", summary="读取梦境设置归属脱敏状态（不含正文）")
async def dream_settings_observability(
    uid: str = "",
    char_id: str = "",
    _auth=Depends(require_scopes("state.read")),

    *, read_character=Depends(require_character_reader),
):
    from core.dream.dream_settings import observability_snapshot
    from core.config_loader import get_config
    from core.data_paths import DEFAULT_CHAR_ID

    owner = uid.strip() or str(get_config().get("scheduler", {}).get("owner_id", "") or "").strip()
    if not owner:
        raise HTTPException(status_code=422, detail="uid 未提供且 owner_id 未配置")
    selected = char_id
    if not selected:
        pl = read_character()
        selected = str((getattr(pl, "active_character_id", None) if pl else None) or DEFAULT_CHAR_ID)
    return observability_snapshot(owner, char_id=selected)


@router.get("/observability/memory-invalidations", summary="读取删除级联失效台账（只含 ID 与计数）")
async def memory_invalidations_observability(
    uid: str = Query(..., min_length=1, max_length=128),
    char_id: str = Query(..., min_length=1, max_length=128),
    limit: int = Query(50, ge=1, le=500),
    _auth=Depends(require_scopes("memory.read")),
):
    from core.memory.invalidation import read_ledger
    from core.memory.scope import MemoryScope

    try:
        scope = MemoryScope.reality_scope(uid, char_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail={"code": "invalid_scope"}) from None
    return {"scope": {"uid": uid, "char_id": char_id}, "items": read_ledger(scope, limit=limit)}


@router.get("/observability/session-scope", summary="读取固定会话 scope 脱敏状态")
async def session_scope_observability(
    limit: int = Query(100, ge=1, le=500),
    _auth=Depends(require_scopes("state.read")),
):
    from core.session_scope import observability_snapshot

    return observability_snapshot(limit=limit)


@router.get('/observability/mail-weekly', summary='读取当前周信到期与重试状态')
async def mail_weekly_state(_auth=Depends(require_scopes('state.read'))):
    import asyncio
    import time
    from core.config_loader import get_config
    from core.mail import weekly_contract
    from core.character_context import selected_character_id_or_none
    from core.owner_config import configured_owner_id
    from core.scheduler.triggers.letter_writer import _in_weekly_window
    cfg = get_config()
    mail = cfg.get('mail', {})
    uid, char_id = configured_owner_id(), selected_character_id_or_none()
    backend = mail.get("backend", "smtp")
    configured = all(bool(mail.get(key)) for key in ("smtp_host", "smtp_user", "smtp_password", "to_addr"))
    if backend == "gmail_api":
        from core.mail import gmail

        configured = bool(mail.get("to_addr") and gmail.allowed(uid, char_id, gmail.SEND))
    now = time.time()
    state = await asyncio.to_thread(weekly_contract.snapshot, uid, char_id, now=now) if uid and char_id else {}
    return {'enabled': bool(mail.get('enabled')), 'scheduler_enabled': bool(cfg.get('scheduler', {}).get('enabled')),
            'configured': configured, 'backend': backend,
            'scope_ready': bool(uid and char_id), 'in_weekly_window': _in_weekly_window(now),
            'delivery_path': 'scheduler_mail',
            'weekly': {k: v for k, v in state.items() if k != 'provider_message_id'},
            'admission_note': '到期仍需通过 QUIET、活跃窗口、DND 与角色主动开关；不保证固定星期发送'}


@router.get("/observability/chat-media", summary="读取聊天媒体引用与保留策略（不含正文）")
async def observability_chat_media(
    uid: str = "",
    char_id: str = "",
    _auth=Depends(require_scopes("state.read")),
):
    from core.chat_media import observability_snapshot

    return observability_snapshot(uid=uid, char_id=char_id)


@router.get("/observability/image-gen", summary="读取图像生成调用元数据")
async def observability_image_gen(
    limit: int = Query(50, ge=1, le=200),
    _auth=Depends(require_scopes("state.read")),
):
    from core.api_call_log import query as _query_log

    rows, by_provider = _query_log(caller="image_gen", limit=limit)
    by_model: dict[str, int] = {}
    for row in rows:
        key = str(row.get("model") or "unknown")
        by_model[key] = by_model.get(key, 0) + 1
    return {
        "count": len(rows),
        "by_model": by_model,
        "by_provider": by_provider,
        "items": [
            {
                "ts": row.get("ts"),
                "provider": row.get("provider"),
                "model": row.get("model"),
                "duration_ms": row.get("duration_ms"),
                "ok": row.get("ok"),
                "error_category": row.get("error_category") or "",
            }
            for row in rows
        ],
    }


@router.get("/observability/chat-artifacts", summary="读取聊天产物元数据（不含正文）")
async def observability_chat_artifacts(
    uid: str = "",
    char_id: str = "",
    limit: int = Query(50, ge=1, le=50),
    _auth=Depends(require_scopes("state.read")),
):
    from core.tools.chat_artifacts import observability_snapshot

    return observability_snapshot(uid=uid, char_id=char_id, limit=limit)


@router.get("/chat/turns/{turn_id}/reasoning", summary="按聊天回合读取模型已返回的思考")
async def chat_turn_reasoning(
    turn_id: str,
    x_presence_session: str | None = Header(None, alias="X-Presence-Session"),
    _auth=Depends(require_scopes("memory.read")),
):
    import asyncio
    from core.llm_reasoning_store import query_turn
    if not turn_id.strip() or len(turn_id) > 128:
        raise HTTPException(422, "无效的回合编号")
    from admin.session_requests import session_grant
    grant = session_grant(x_presence_session, getattr(_auth, "label", "legacy-admin"))
    try:
        from core.thinking import display_prefer_monologue
        entries = await asyncio.to_thread(
            query_turn, turn_id, prefer_monologue=display_prefer_monologue(),
            char_id=grant.char_id,
        )
    except Exception:
        raise HTTPException(503, "思考存储暂时不可读取") from None
    return {"turn_id": turn_id, "entries": entries, "available": bool(entries)}


@router.get("/observability/llm-reasoning", summary="列出已保存的模型思考（默认不返回正文）")
async def llm_reasoning_list(
    limit: int = Query(50, ge=1, le=100),
    before: int | None = Query(None, ge=1),
    model: str = "",
    _auth=Depends(require_scopes("admin")),
):
    import asyncio
    from core.llm_reasoning_store import query
    try:
        entries = await asyncio.to_thread(query, limit=limit, before=before, model=model)
    except Exception:
        raise HTTPException(status_code=503, detail="思考存储暂时不可读取") from None
    return {
        "enabled": True, "retention": "indefinite", "entries": entries,
        "next_before": entries[-1]["seq"] if len(entries) == limit else None,
    }


@router.get("/observability/llm-reasoning/{call_id}", summary="按调用编号读取模型返回的思考正文")
async def llm_reasoning_detail(call_id: str, _auth=Depends(require_scopes("admin"))):
    import asyncio
    from core.llm_reasoning_store import query
    try:
        entry = await asyncio.to_thread(query, call_id=call_id)
    except Exception:
        raise HTTPException(status_code=503, detail="思考存储暂时不可读取") from None
    if entry is None:
        raise HTTPException(status_code=404, detail="思考记录不存在")
    return entry


@router.get(
    "/observability/owner-turns",
    summary="读取脱敏 Owner Turn receipt 观测",
    description=(
        "只返回 caller/client/canonical ID、状态、时间和固定错误码；不返回正文、"
        "request hash、Prompt、工具数据、token 或路径。"
    ),
)
async def owner_turn_receipts(
    status: str = "",
    caller: str = "",
    created_after: float | None = Query(None, ge=0),
    created_before: float | None = Query(None, ge=0),
    limit: int = Query(25, ge=1, le=100),
    cursor: str = Query("", max_length=512),
    _auth=Depends(require_scopes("state.read")),
):
    if created_after is not None and created_before is not None and created_after > created_before:
        raise HTTPException(status_code=422, detail="created_after must not exceed created_before")
    from core import owner_turn_receipts as receipt_store
    from core.owner_turn_service import is_currently_inflight

    try:
        result = receipt_store.list_receipts(
            status=status or None,
            caller=caller or None,
            created_after=created_after,
            created_before=created_before,
            limit=limit,
            cursor=cursor or None,
            is_inflight=is_currently_inflight,
        )
        result["status_counts"] = receipt_store.summary(is_inflight=is_currently_inflight)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/observability/backup-service-state",
    summary="读取离线备份使用的服务状态判定（不暴露 PID 或路径）",
)
async def backup_service_state(_auth=Depends(require_scopes("state.read"))):
    from core.backup_state import service_state

    return {"service_state": service_state(Path.cwd()).value}


@router.get("/observability/api-calls", summary="读取外部 API 调用总账")
async def api_calls(caller: str = "", provider: str = "", limit: int = Query(100, ge=1, le=500), _auth=Depends(require_scopes("state.read"))):
    from core.api_call_log import query
    entries, grouped = query(caller=caller, provider=provider, limit=limit)
    return {"entries": entries, "count": len(entries), "by_provider": grouped}


@router.get("/observability/llm-failover", summary="读取文本模型失败兜底统计（不含正文）")
async def llm_failover_stats(
    window_hours: float = Query(24.0, ge=1.0, le=168.0),
    _auth=Depends(require_scopes("state.read")),
):
    from core.api_call_log import failover_stats
    return failover_stats(window_hours=window_hours)


@router.get("/observability/mail-executions", summary="读取脱敏邮件执行台账")
async def mail_executions(
    uid: str = "", char_id: str = "", execution_id: str = "",
    limit: int = Query(100, ge=1, le=500), _auth=Depends(require_scopes("state.read")),
):
    from core.mail.execution_ledger import query
    entries = query(uid=uid, char_id=char_id, execution_id=execution_id, limit=limit)
    return {"entries": entries, "count": len(entries)}


@router.get(
    "/observability/runtime-signals",
    summary="读取进程内聚合运行信号（不含正文、prompt、密钥、路径或用户标识）",
)
async def runtime_signals(_auth=Depends(require_scopes("state.read"))):
    from core.runtime_signal_observability import snapshot

    return snapshot()


@router.get(
    "/observability/agent-runtime-tasks",
    summary="读取 Agent Runtime Task Manager 脱敏生命周期观测",
    description=(
        "仅返回状态、时间、能力、来源和有界结果元数据；不返回正文、token、完整路径、"
        "lease secret、原始工具输出或用户标识。"
    ),
)
async def agent_runtime_tasks(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    task_id: str = Query("", max_length=64),
    status: str = Query("", max_length=32),
    capability: str = Query("", max_length=128),
    limit: int = Query(50, ge=1, le=200),
    _auth=Depends(require_scopes("state.read")),
):
    from core.agent_runtime.task_manager import TaskManagerError, observability_snapshot

    try:
        return observability_snapshot(
            uid=uid or None,
            char_id=char_id or None,
            task_id=task_id or None,
            status=status or None,
            capability=capability or None,
            limit=limit,
        )
    except TaskManagerError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc


@router.delete(
    "/observability/agent-runtime-tasks/{task_id}",
    summary="取消 Reality Agent Runtime task",
)
async def cancel_agent_runtime_task(
    task_id: str,
    uid: str = Query(..., min_length=1, max_length=128),
    char_id: str = Query(..., min_length=1, max_length=128),
    _auth=Depends(require_scopes("admin")),
):
    from core.agent_runtime.models import TaskPrincipal
    from core.agent_runtime.task_manager import TaskManagerError, request_cancel
    try:
        return request_cancel(TaskPrincipal.reality(uid, char_id), task_id, reason_code="admin_requested")
    except TaskManagerError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc


@router.get(
    "/observability/agent-runtime-workspace",
    summary="读取 workspace capability 脱敏状态",
)
async def agent_runtime_workspace(_auth=Depends(require_scopes("state.read"))):
    from core.agent_runtime.workspace import capability_snapshot
    return capability_snapshot()


@router.get(
    "/observability/backend-read",
    summary="读取 backend/external 只读与脱敏 effective 状态（不含正文）",
)
async def backend_read_observability(_auth=Depends(require_scopes("state.read"))):
    from core.tools.fs_browse import observability_snapshot
    return observability_snapshot()


@router.get(
    "/observability/character-self",
    summary="读取角色 self 空间配额、grant 与最近操作元数据（不含正文）",
)
async def character_self_observability(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    _auth=Depends(require_scopes("state.read")),
):
    from core.character_self import observability_snapshot
    return observability_snapshot(uid=uid or None, char_id=char_id or None)


@router.get(
    "/observability/character-file-autonomy",
    summary="读取角色文件与 Agent task 集中脱敏状态",
    description=(
        "集中返回 backend/external read、character self 与 Agent task 的 effective 元数据；"
        "不返回文件正文、任务目标、凭据或绝对路径。"
    ),
)
async def character_file_autonomy_observability(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    _auth=Depends(require_scopes("state.read")),

    *, read_character=Depends(require_character_reader),
):
    from core.agent_runtime.agent_tasks import capability_snapshot as agent_task_snapshot
    from core.character_self import observability_snapshot as self_snapshot
    from core.config_loader import get_config
    from core.data_paths import DEFAULT_CHAR_ID
    from core.tools.fs_browse import observability_snapshot as backend_snapshot

    owner = uid.strip() or str((get_config().get("scheduler") or {}).get("owner_id") or "").strip()
    selected = char_id
    if not selected:
        pipeline = read_character()
        selected = str(
            (getattr(pipeline, "active_character_id", None) if pipeline else None)
            or DEFAULT_CHAR_ID
        )
    backend = backend_snapshot()
    self_state = self_snapshot(uid=owner or None, char_id=selected if owner else None)
    return {
        "contract_version": "character-file-autonomy-observability.v1",
        "scope": {"uid_configured": bool(owner), "char_id": selected},
        "capabilities": {
            "backend_read": backend["backend_read"],
            "external_read": backend["external_read"],
            "character_self": self_state,
            "agent_tasks": agent_task_snapshot(),
        },
        "redaction": backend["redaction"],
        "note": "metadata only; no private content, credentials, or absolute paths",
    }


@router.get(
    "/observability/character-reminders",
    summary="读取角色提醒生命周期元数据（不含正文）",
    description=(
        "仅返回状态计数、revision、到期时间、重复种类和 legacy 迁移计数；"
        "不返回提醒正文、秘密或绝对路径。"
    ),
)
async def character_reminders_observability(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    _auth=Depends(require_scopes("state.read")),
):
    from core.agent_runtime.scheduler_capability import ScheduleError, observability_snapshot

    try:
        return observability_snapshot(uid=uid or None, char_id=char_id or None)
    except ScheduleError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc


@router.get(
    "/observability/agent-runtime-work-sessions",
    summary="读取同一角色 Agent Work Session（durable 副链）脱敏生命周期观测",
)
async def agent_runtime_work_sessions(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    limit: int = Query(100, ge=1, le=200),
    _auth=Depends(require_scopes("state.read")),
):
    from core.agent_runtime.work_sessions import WorkSessionError, observability_snapshot
    try:
        return observability_snapshot(uid=uid or None, char_id=char_id or None, limit=limit)
    except WorkSessionError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc


@router.get(
    "/observability/agent-runtime-processes",
    summary="读取受限进程 Runner 脱敏状态",
)
async def agent_runtime_processes(
    uid: str = Query("", max_length=128),
    char_id: str = Query("", max_length=128),
    limit: int = Query(50, ge=1, le=200),
    _auth=Depends(require_scopes("state.read")),
):
    from core.agent_runtime.process_runner import ProcessRunnerError, observability_snapshot
    try:
        return observability_snapshot(uid=uid or None, char_id=char_id or None, limit=limit)
    except (ProcessRunnerError, ValueError) as exc:
        code = getattr(exc, "code", "invalid_process_observability_query")
        raise HTTPException(status_code=422, detail={"code": code}) from exc


@router.get(
    "/observability/memory-event-ledger",
    summary="读取 Memory Event 账本双写健康度",
)
async def memory_event_ledger(_auth=Depends(require_scopes("state.read"))):
    from core.memory.event_store import observability_snapshot

    return observability_snapshot()


@router.get(
    "/observability/chat-identity",
    summary="读取跨通道聊天身份覆盖率（不含正文）",
)
async def chat_identity_observability(_auth=Depends(require_scopes("state.read"))):
    from core.turn_sink import identity_observability

    return identity_observability()


@router.get(
    "/observability/memory-event-migration",
    summary="读取 Memory Event 历史迁移进度（不返回正文或本地路径）",
)
async def memory_event_migration(
    uid: str,
    char_id: str,
    _auth=Depends(require_scopes("state.read")),
):
    from core.asset_registry import get_registry
    from core.memory.event_migration import migration_status
    from core.memory.event_retirement import migration_retirement_draft
    from core.memory.scope import MemoryScope

    try:
        get_registry().resolve(char_id, "character")
        scope = MemoryScope.reality_scope(uid, char_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail={"code": "invalid_scope"}) from None
    status = migration_status(scope)
    return {
        "scope": {"uid": uid, "char_id": char_id, "realm": "reality"},
        **status,
        "retirement_draft": migration_retirement_draft(status),
    }


@router.get(
    "/observability/memory-event-edges",
    summary="读取 Memory Event 确定性关联边统计",
)
async def memory_event_edges(
    uid: str,
    char_id: str,
    _auth=Depends(require_scopes("state.read")),
):
    from core.memory.event_store import edge_observability_snapshot
    from core.memory.scope import MemoryScope

    return edge_observability_snapshot(MemoryScope.reality_scope(uid, char_id))


@router.get(
    "/observability/memory-event-edge-proposals",
    summary="读取 Memory Event 模型候选关联边统计",
)
async def memory_event_edge_proposals(
    uid: str,
    char_id: str,
    _auth=Depends(require_scopes("state.read")),
):
    from core.memory.event_store import edge_proposal_observability_snapshot, existing_ledger_health_code
    from core.memory.scope import MemoryScope
    from core.scheduler.triggers.event_edge_proposer import _config, _day_key, discovery_observability_snapshot
    from core.model_registry import resolve_category_info

    cfg = _config()
    scope = MemoryScope.reality_scope(uid, char_id)
    result = edge_proposal_observability_snapshot(
        scope, day_key=_day_key(),
        daily_call_limit=int(cfg["max_daily_calls"]),
        daily_token_limit=int(cfg["max_daily_tokens"]),
    )
    discovery = discovery_observability_snapshot()
    health = existing_ledger_health_code(scope)
    route = resolve_category_info("event_edge_proposer", char_id=char_id)
    route_effective = bool(route.get("effective_preset") and route.get("model"))
    enabled = bool(cfg["enabled"])
    if not enabled:
        effective_state = "disabled"
    elif not route_effective:
        effective_state = "blocked-by-route"
    elif health not in {"ok", "missing"}:
        effective_state = "blocked-by-schema"
    elif discovery.get("runs") and not discovery.get("eligible_scopes"):
        effective_state = "enabled-but-no-scope"
    elif result["runs"]:
        effective_state = "enabled-and-running"
    else:
        effective_state = "enabled-not-run"
    result.update({
        "desired_enabled": enabled,
        "effective_state": effective_state,
        "schema_health": health,
        "route_effective": route_effective,
        "route": route,
        "discovery": discovery,
        "has_run": bool(result["runs"]),
    })
    return result


@router.get(
    "/observability/memory-event-shadow-recall",
    summary="读取 Memory Event shadow recall 灰度指标",
    description=(
        "只返回 shadow recall 的状态、计数、字符/token 预算、重叠率、"
        "scope 拒绝、截断和超时原因；不会返回查询正文或事件证据。"
        "retirement_draft 是待批准的退场分母/阈值快照，used_as_gate 恒为 false。"
    ),
)
async def memory_event_shadow_recall(
    uid: str,
    char_id: str,
    date: str = "",
    limit: int = Query(20, ge=1, le=100),
    _auth=Depends(require_scopes("state.read")),
):
    import json
    from datetime import datetime, timedelta
    from core.memory.path_resolver import resolve_path
    from core.memory.scope import MemoryScope

    scope = MemoryScope.reality_scope(uid, char_id)
    try:
        read_limit = min(100, max(1, int(limit)))
    except (TypeError, ValueError):
        read_limit = 20

    today = datetime.now().date()
    if date:
        try:
            candidate_dates = [datetime.strptime(date, "%Y-%m-%d").date()]
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid_date") from None
    else:
        # A disabled trace is written on ordinary turns, so look for the most
        # recent real run instead of treating today's audit file as proof of work.
        candidate_dates = [today - timedelta(days=offset) for offset in range(31)]

    def _read_records(day) -> list[dict]:
        trace_file = resolve_path(scope, "recall_trace") / f"{day.isoformat()}.jsonl"
        if not trace_file.exists():
            return []
        result: list[dict] = []
        try:
            lines = trace_file.read_text(encoding="utf-8").splitlines()
            for line in reversed(lines):
                try:
                    item = json.loads(line)
                except Exception:
                    continue
                shadow = item.get("event_shadow_recall")
                if not isinstance(shadow, dict) or str(shadow.get("status") or "") == "disabled":
                    continue
                result.append({
                    key: shadow.get(key)
                    for key in (
                        "status", "enabled", "seed_order", "comparison_mode", "recall_algorithm",
                        "expand_count", "related_count", "candidate_count", "chars",
                        "tokens", "old_chars", "old_tokens", "overlap_rate",
                        "event_overlap_rate", "turn_overlap_rate", "event_overlap_count",
                        "turn_overlap_count", "event_coverage", "old_result_count",
                        "old_mapped_count", "old_unmapped_count", "old_mapped_event_count",
                        "new_mapped_count", "new_unmapped_count", "new_event_count",
                        "new_turn_count", "extra_event_count", "omitted_event_count",
                        "comparison_scope_rejections",
                        "scope_rejections", "truncation_reason", "timeout_reason",
                        "withdrawn_event_count",
                        "lexical_index_ready", "indexed_event_count",
                        "semantic_status", "derived_rejections",
                        "trace_ids_truncated",
                        "elapsed_ms", "timeout_ms", "sqlite_timeout_ms",
                    )
                })
                if len(result) >= read_limit:
                    break
        except Exception:
            return []
        result.reverse()
        return result

    records: list[dict] = []
    records_by_day: dict[str, list[dict]] = {}
    selected_date = candidate_dates[0]
    for candidate_date in candidate_dates:
        candidate_records = _read_records(candidate_date)
        if candidate_records:
            records_by_day[candidate_date.isoformat()] = candidate_records
            if not records:
                records = candidate_records
                selected_date = candidate_date
        if date:
            break
    date_str = selected_date.isoformat()
    status_counts: dict[str, int] = {}
    for item in records:
        status = str(item.get("status") or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
    from core.memory.event_retirement import shadow_retirement_draft
    from core.memory.event_shadow_recall import config as shadow_config, enabled_for
    from core.memory.event_store import existing_ledger_health_code

    cfg = shadow_config()
    scope_enabled = enabled_for(uid, char_id, cfg)
    any_rollout = bool(cfg.get("enabled") or cfg.get("uids") or cfg.get("char_ids"))
    health = existing_ledger_health_code(scope)
    if not any_rollout:
        effective_state = "disabled"
    elif not scope_enabled:
        effective_state = "enabled-but-no-scope"
    elif health not in {"ok", "missing"}:
        effective_state = "blocked-by-schema"
    elif records:
        effective_state = "enabled-and-running"
    else:
        effective_state = "enabled-not-run"
    completed = status_counts.get("ok", 0)
    coverage_values = [float(item.get("event_coverage") or 0.0) for item in records]
    return {
        "uid": uid,
        "char_id": char_id,
        "date": date_str,
        "records": records,
        "count": len(records),
        "status_counts": status_counts,
        "desired": {
            "enabled": bool(cfg.get("enabled", False)),
            "uids": sorted(str(value) for value in (cfg.get("uids") or [])),
            "char_ids": sorted(str(value) for value in (cfg.get("char_ids") or [])),
        },
        "scope_enabled": scope_enabled,
        "effective_state": effective_state,
        "schema_health": health,
        "has_run": bool(records),
        "summary": {
            "calls": len(records),
            "completed": completed,
            "timeouts": status_counts.get("timeout", 0),
            "busy": status_counts.get("busy", 0),
            "cancelled": status_counts.get("cancelled", 0),
            "rejected": sum(int(item.get("scope_rejections") or 0) for item in records),
            "mapped_events": sum(int(item.get("new_mapped_count") or 0) for item in records),
            "mapped_turns": sum(int(item.get("new_turn_count") or 0) for item in records),
            "unmapped_old": sum(int(item.get("old_unmapped_count") or 0) for item in records),
            "unmapped_new": sum(int(item.get("new_unmapped_count") or 0) for item in records),
            "average_coverage": round(sum(coverage_values) / len(coverage_values), 4) if coverage_values else None,
        },
        "latest_date": date_str if records else "",
        "retirement_draft": shadow_retirement_draft(
            records_by_day,
            effective_state=effective_state,
            schema_health=health,
            scope_enabled=scope_enabled,
        ),
    }


@router.get(
    "/observability/llm-debug-requests",
    summary="读取 LLM 请求调试快照（高敏感）",
    description="仅当 llm_debug_requests.enabled 为真时才会产生快照；内容含 prompt 与工具 schema。",
)
async def llm_debug_requests(
    purpose: str = "",
    limit: int = Query(20, ge=1, le=100),
    _auth=Depends(require_scopes("admin")),
):
    from core.llm_debug_requests import query

    entries = query(purpose=purpose, limit=limit)
    return {"entries": entries, "count": len(entries)}


@router.delete(
    "/observability/llm-debug-requests",
    summary="清空 LLM 请求调试快照（高敏感）",
)
async def clear_llm_debug_requests(_auth=Depends(require_scopes("admin"))):
    from core.llm_debug_requests import clear

    return {"message": "LLM 请求调试快照已清空", "removed_files": clear()}


@router.get(
    "/observability/tool-traces",
    summary="列出有工具执行痕迹的 uid（只读）",
)
async def tool_trace_uids(
    char_id: str = "",
    _auth=Depends(require_scopes("memory.read")),
):
    from admin import observation_scope
    from core.memory import action_trace

    resolved_char_id = observation_scope.resolve_observation_character_id(char_id)
    return {"char_id": resolved_char_id, "uids": action_trace.list_uids(resolved_char_id)}


@router.get(
    "/observability/tool-traces/{uid}",
    summary="读取统一工具执行痕迹（只读）",
    description=(
        "按工具 category 读取 action_trace 的安全摘要；每条含 execution_path（Path A/Path C/autonomy）"
        "与 provider（builtin/MCP），永不返回工具原始结果或未白名单参数。"
    ),
)
async def tool_traces(
    uid: str,
    category: str = "",
    limit: int = Query(30, ge=1, le=30),
    char_id: str = "",
    _auth=Depends(require_scopes("memory.read")),
):
    from admin import observation_scope
    from core.memory import action_trace

    resolved_char_id = observation_scope.resolve_observation_character_id(char_id)
    entries = action_trace.query(uid, resolved_char_id, category=category, limit=limit)
    all_entries = action_trace.query(uid, resolved_char_id, limit=30)
    categories: dict[str, int] = {}
    for entry in all_entries:
        name = str(entry.get("category") or "unknown")
        categories[name] = categories.get(name, 0) + 1
    return {
        "uid": uid,
        "char_id": resolved_char_id,
        "category": category or None,
        "entries": entries,
        "count": len(entries),
        "categories": categories,
    }


@router.get("/observability/tool-audit/{uid}", summary="读取持久工具执行审计（只读）")
async def tool_audit(
    uid: str,
    char_id: str = "",
    time_range: str = Query("24h", pattern="^(24h|7d|30d)$"),
    tool: str = "",
    status: str = "",
    limit: int = Query(50, ge=1, le=100),
    _auth=Depends(require_scopes("memory.read")),
):
    from admin import observation_scope
    from core.tool_audit import query

    resolved_char_id = observation_scope.resolve_observation_character_id(char_id)
    return {"uid": uid, "char_id": resolved_char_id,
            "entries": query(uid, resolved_char_id, time_range=time_range,
                             tool=tool, status=status, limit=limit)}


@router.get("/observability/perceive-events", summary="读取 reality stimulus 审计记录")
async def perceive_events(
    source: str = "",
    gate_result: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    _auth=Depends(require_scopes("state.read")),
):
    from core.perceive_event_audit import query

    entries, total = query(
        source=source,
        gate_result=gate_result,
        offset=offset,
        limit=limit,
    )
    return {
        "entries": entries,
        "count": len(entries),
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/observability/event-context", summary="读取 EventContext 身份链旁路观测")
async def event_context_observability(_auth=Depends(require_scopes("state.read"))):
    from core.event_context_observer import snapshot
    return snapshot()


@router.get(
    "/observability/resource-completeness",
    summary="资源完整性/功能状态检查：哪个开关没开、哪个功能缺素材、哪个还没做（2026-07-25）",
)
async def resource_completeness(_auth=Depends(require_scopes("state.read"))):
    from core.resource_completeness import run_all_checks
    return run_all_checks()


@router.get(
    "/observability/api-contract-check",
    summary="后端↔前端 desktop action 契约检查：扫两边 type 字符串取差集（2026-07-25）",
)
async def api_contract_check(_auth=Depends(require_scopes("state.read"))):
    from core.api_contract_check import run_check
    return run_check()


@router.get(
    "/observability/character-permissions",
    summary="角色权限：桌面与手机工具暴露面、权限设置和身份固化状态",
)
async def character_permissions(
    char_id: str,
    uid: str = "",
    _auth=Depends(require_scopes("state.read")),
):
    from core.character_permissions import get_tool_category_status, get_identity_consolidation_status
    result = get_tool_category_status(char_id)
    if uid:
        result["identity_consolidation"] = get_identity_consolidation_status(uid, char_id)
    return result


class _PermissionTestRequest(BaseModel):
    link: str
    char_id: str
    uid: str


@router.post(
    "/observability/character-permissions/test",
    summary="测试一条角色权限链路是否真的通（2026-07-25，见 core/character_permissions.py 关于哪些链路真实执行）",
)
async def character_permissions_test(
    body: _PermissionTestRequest,
    _auth=Depends(require_scopes("state.read")),
):
    from core.character_permissions import run_permission_test
    return await run_permission_test(body.link, uid=body.uid, char_id=body.char_id)


@router.get("/observability/drinking", summary="角色酒意与自然衰减")
async def drinking_state(_auth=Depends(require_scopes("state.read"))):
    from core.character_context import selected_character_id_or_none
    from core.tools.drinking import snapshot
    char_id = selected_character_id_or_none()
    return snapshot(char_id) if char_id else {"enabled": False, "effective": False, "blocking_reason": "no_character"}


@router.get(
    "/observability/state-packet",
    summary="读取 StatePacket 影子模式记录与聚合",
    description=(
        "只返回每轮各 prompt 层的来源、authority、字符数、reason 与 item id；"
        "不含任何记忆正文。aggregate 给出最近 N 轮 query_free_layers / "
        "duplicate_event_ids / untraced_sources 的出现频次。"
    ),
)
async def state_packet(
    uid: str,
    char_id: str,
    date: str = "",
    limit: int = Query(20, ge=1, le=200),
    _auth=Depends(require_scopes("state.read")),
):
    import json
    from datetime import datetime, timedelta
    from core.state_composer import packet_dir

    if date:
        try:
            days = [datetime.strptime(date, "%Y-%m-%d").date()]
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid_date") from None
    else:
        today = datetime.now().date()
        days = [today - timedelta(days=offset) for offset in range(8)]

    directory = packet_dir(uid, char_id)
    records: list[dict] = []
    for day in days:
        path = directory / f"{day.isoformat()}.jsonl"
        if not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for line in reversed(lines):
            try:
                records.append(json.loads(line))
            except Exception:
                continue
            if len(records) >= limit:
                break
        if len(records) >= limit:
            break
    records.reverse()

    query_free: dict[str, int] = {}
    untraced: dict[str, int] = {}
    duplicates = 0
    for rec in records:
        for name in rec.get("query_free_layers") or []:
            query_free[name] = query_free.get(name, 0) + 1
        for name in rec.get("untraced_sources") or []:
            untraced[name] = untraced.get(name, 0) + 1
        duplicates += int(rec.get("duplicate_event_ids") or 0)
    return {
        "uid": uid,
        "char_id": char_id,
        "count": len(records),
        "records": records,
        "aggregate": {
            "turns": len(records),
            "query_free_layers": query_free,
            "untraced_sources": untraced,
            "duplicate_event_ids_total": duplicates,
            "turns_with_duplicates": sum(
                1 for r in records if int(r.get("duplicate_event_ids") or 0) > 0
            ),
        },
    }
