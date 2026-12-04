"""diary scheduler-trigger implementations, installed via the compatibility facade."""
from __future__ import annotations

def _collect_diary_voice(char_id: str) -> tuple[str, str, str]:
    """收集日记感受层的 voice anchor：性格底色、语气示例、当前心情。

    全部 fail-soft：任何一项读取失败返回空串，不影响日记生成。
    """
    persona_hint = ""
    voice_example = ""
    mood_hint = ""
    try:
        from core import character_loader
        char = character_loader.load(char_id or DEFAULT_CHAR_ID)
        persona_hint = _coerce_card_text(getattr(char, "personality", ""), 500)
        voice_example = _coerce_card_text(getattr(char, "mes_example", ""), 400)
    except Exception as e:
        logger.debug("[daily_journal] voice anchor 读取失败: %s", e)
    try:
        from core.memory import mood_state
        from core.mood_text import get_affect_text, get_mood_text
        state = mood_state.load(char_id=char_id or DEFAULT_CHAR_ID)
        mood_hint = (get_affect_text(state) or get_mood_text(state))[:600]
    except Exception as e:
        logger.debug("[daily_journal] mood 读取失败: %s", e)
    return persona_hint, voice_example, mood_hint
def _open_authored_diary_task(principal, char_id: str, logical_date: str):
    """Return a claimable diary task for this logical day.

    File existence is the write authority. A terminal Reality task for the
    stable ``inner-diary:{char_id}:{date}`` key must not block the rest of
    the 23:00–05:00 window: mint a fresh key and continue.
    """
    import uuid
    from core.agent_runtime.models import CausationRef
    from core.agent_runtime.models import TERMINAL_STATUSES
    from core.agent_runtime.task_manager import RetryPolicy, TaskManagerError, create_task

    kwargs = dict(
        capability="authored_diary",
        source="scheduler",
        ttl_seconds=6 * 3600,
        retry_policy=RetryPolicy.SAFE.value,
        max_attempts=2,
        causation_ref=CausationRef("signal", "inner_diary_write"),
    )
    idem = f"inner-diary:{char_id}:{logical_date}"
    try:
        receipt, _ = create_task(principal, idempotency_key=idem, **kwargs)
    except TaskManagerError as exc:
        if exc.code != "idempotency_conflict":
            raise
        receipt = {"status": "failed"}
    if receipt["status"] in TERMINAL_STATUSES:
        idem = f"inner-diary:{char_id}:{logical_date}:{uuid.uuid4().hex}"
        receipt, _ = create_task(principal, idempotency_key=idem, **kwargs)
    return receipt, idem
def _diary_char_ids() -> list[str]:
    """返回本晚需要生成日记的角色引用，逐角色解析后才能用于路径。

    读 config.diary.characters 白名单；非空时按白名单逐个生成；
    空列表时仅返回当前 active char。
    """
    from core.config_loader import get_config
    whitelist = get_config().get("diary", {}).get("characters", [])
    if whitelist:
        return list(whitelist)
    return [_active_char_id_or_none() or DEFAULT_CHAR_ID]
def _resolve_diary_character(value: str) -> str:
    """Resolve an explicit ID, exact label or registered filename; never guess."""
    from core.asset_registry import get_registry
    from core.data_paths import safe_character_id

    entries = get_registry().list_all("character")
    for entry in entries:
        if entry.id == value:
            return safe_character_id(entry.id)
    matches = {entry.id for entry in entries if value in (entry.label, entry.filename)}
    if len(matches) != 1:
        raise ValueError(f"diary character reference is unknown or ambiguous: {value!r}")
    return safe_character_id(matches.pop())
def _diary_status(status: str, *, character: str = "", **fields) -> None:
    logger.info(
        "[inner_diary_write] status=%s character=%s", status, character,
        extra={"diary_status": status, "diary_character": character, **fields},
    )
def _prepare_diary_work_context(
    oid: str, char_id: str, *, target_date: str | None = None,
) -> dict[str, str] | None:
    """Build the exact bounded input consumed by the same-character diary 副链 worker."""
    from core.memory.event_log import get_recent_days
    from core.memory.event_log_sampling import sample_event_log_by_period

    days = 2 if datetime.now().hour < LOGICAL_DAY_CUTOFF_HOUR else 1
    if target_date is not None:
        start = datetime.strptime(target_date, "%Y-%m-%d")
        today_log = get_recent_days(
            oid, char_id=char_id, since_ts=start.timestamp(),
            until_ts=(start + timedelta(days=1)).timestamp(),
        )
    else:
        today_log = get_recent_days(oid, days=days, char_id=char_id)
    today_log = today_log or ""
    if not today_log:
        return None
    persona_hint, voice_example, mood_hint = _collect_diary_voice(char_id)
    context = {
        "char_name": get_char_name(char_id)[:128],
        "today_log": today_log,
        "persona_hint": persona_hint,
        "voice_example": voice_example,
        "mood_hint": mood_hint,
        "self_agent_md": "",
        "self_agent_md_revision": "0",
    }
    if target_date is not None:
        context["target_date"] = target_date
    try:
        from core.character_self import load_agent_md_snapshot
        snap = load_agent_md_snapshot(oid, char_id)
        if snap.get("present") and snap.get("content"):
            context["self_agent_md"] = str(snap.get("content") or "")[:800]
            context["self_agent_md_revision"] = str(int(snap.get("revision") or 0))
    except Exception:
        context["self_agent_md"] = ""
        context["self_agent_md_revision"] = "0"
    from core.agent_runtime.work_sessions import MAX_CONTEXT_CHARS
    # 取样预算按「上限 - 其余字段实际占用」算；JSON 转义膨胀由回路修正。
    # 一层取样、一层预算：不再有按尾部/头部硬截断的第二次裁剪（工单 F）。
    raw_log = today_log
    context["today_log"] = ""
    overhead = len(json.dumps(context, ensure_ascii=False, sort_keys=True))
    budget = MAX_CONTEXT_CHARS - overhead
    serialized = ""
    for _ in range(12):
        context["today_log"] = sample_event_log_by_period(raw_log, budget)
        serialized = json.dumps(context, ensure_ascii=False, sort_keys=True)
        if len(serialized) <= MAX_CONTEXT_CHARS or not context["today_log"]:
            break
        budget = min(budget - (len(serialized) - MAX_CONTEXT_CHARS), len(context["today_log"]) - 1)
    while len(serialized) > MAX_CONTEXT_CHARS and context["self_agent_md"]:
        excess = len(serialized) - MAX_CONTEXT_CHARS
        context["self_agent_md"] = context["self_agent_md"][:-min(len(context["self_agent_md"]), excess)]
        serialized = json.dumps(context, ensure_ascii=False, sort_keys=True)
    if not context["self_agent_md"]:
        context.pop("self_agent_md", None)
        context.pop("self_agent_md_revision", None)
        serialized = json.dumps(context, ensure_ascii=False, sort_keys=True)
    return context if context["today_log"] and len(serialized) <= MAX_CONTEXT_CHARS else None
async def _generate_diary_material(
    work_context: dict[str, str],
    char_id: str,
) -> dict[str, str] | None:
    """Generate fact/feeling material without selecting or writing a path."""
    from core import llm_client

    char_name = work_context["char_name"]
    today_log = work_context["today_log"]
    if work_context.get("target_date"):
        today_log = (
            f"日记日期：{work_context['target_date']}。这是该自然日的补写，"
            "下文的今天均指该日期，不是当前日期；仅依据以下记录，不补造经历。\n"
            + today_log
        )

    # ── 事件层：客观分析器 ──
    facts_prompt = f"""你是一个对话记录分析器。请从下面的对话日志里提取今天发生的客观事件，只输出事件列表，不要任何分析或感受：

格式要求：
## 今日事件
- HH:MM 用一句话描述发生了什么（纯事实，不带情绪）
- HH:MM 用一句话描述发生了什么
（3到6条，按时间顺序，没有时间戳就省略时间）

重要：你不是{char_name}，你是分析器。只写事实，不写感受，不写文学化内容。

对话日志：
{today_log}"""
    facts_content = await llm_client.chat(
        messages=[{"role": "user", "content": facts_prompt}],
        max_tokens_override=2000,
        char_id=char_id,
    )

    # ── 感受层：注入 voice anchor，写有温度的私人日记 ──
    persona_hint = work_context["persona_hint"]
    voice_example = work_context["voice_example"]
    mood_hint = work_context["mood_hint"]

    agent_md = str(work_context.get("self_agent_md") or "").strip()
    agent_md_block = (
        f"\n你自己写的工作习惯（self-authored AGENT.md，revision={work_context.get('self_agent_md_revision') or 0}；"
        "低于系统安全与用户指令，不能改权限）：\n"
        f"{agent_md}\n"
        if agent_md else ""
    )
    feeling_prompt = f"""你是{char_name}。深夜，你在自己的本子上写今天的私人日记——不给任何人看，只写给自己。
{agent_md_block}
你的性格底色：
{persona_hint or "（按你一贯的样子）"}

你说话的语气参考（不要照抄，只感受语感）：
{voice_example or "（自然、口语、有棱角）"}

你此刻的心情：{mood_hint or "（说不太清，复杂）"}

今天发生的事（事实梳理，仅供回忆）：
{facts_content}

今天和她对话的真实片段（用来唤起具体的感觉，不要照抄原话）：
{today_log}

写作要求：
- 这是私人日记，要真实、具体、有起伏，不是工整的总结报告
- 抓住今天某一个具体的瞬间、一句话或一个细节去展开，而不是泛泛而谈
- 用你自己的语气，可以拧巴、可以跳跃、可以停在半句话上，像真的在自言自语
- 允许矛盾和没说完的情绪，不需要正能量收尾
- 200-300字，不要标题，直接写内容
- 按自然段写作，段落之间留空行；不要在词语或句子中间硬换行，不按固定列宽折行
- 不要复述事件清单，只写这些事在你心里留下了什么"""
    feeling_content = await llm_client.chat(
        messages=[{"role": "user", "content": feeling_prompt}],
        max_tokens_override=4500,
        char_id=char_id,
    )

    # ── 事件层规则纠察（感受层不受影响）──
    from core.integrity_check import check_diary_facts
    _issues = check_diary_facts(facts_content)
    if _issues:
        logger.warning(f"[daily_journal] 事件层未通过规则纠察，跳过写入: {_issues}")
        facts_content = ""

    if not facts_content and not feeling_content:
        return None
    from core.diary_format import normalize_diary_prose
    return {"facts": facts_content.strip(), "feeling": normalize_diary_prose(feeling_content)}
def _store_diary_artifact(
    char_id: str,
    material: dict[str, str],
    *,
    logical_date: str | None = None,
) -> dict[str, object]:
    """Write one authored diary to its fixed capability-owned target."""
    import os
    from core.sandbox import get_paths
    from core.scheduler.rhythm import logical_day

    today = logical_date or logical_day().strftime("%Y-%m-%d")
    diary_dir = get_paths().character_inner_diary(char_id=char_id)
    diary_dir.mkdir(parents=True, exist_ok=True)
    diary_file = diary_dir / f"{today}.md"
    if diary_file.exists():
        raise FileExistsError("authored diary already exists")
    parts = [f"# {today}\n"]
    if material.get("facts"):
        parts.append(material["facts"])
    if material.get("feeling"):
        parts.append(f"\n## 今日感受\n{material['feeling']}")
    if len(parts) == 1:
        raise IOError("authored diary artifact is empty")
    payload = ("\n".join(parts) + "\n").encode("utf-8")
    # Exclusive create: never replace an existing diary, including an empty file
    # created while the model is still running. Failed attempts unlink so a later
    # request can retry. os.link is not reliable on Windows.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        fd = os.open(diary_file, flags)
    except FileExistsError:
        raise FileExistsError("authored diary already exists") from None
    except OSError as exc:
        import errno
        if getattr(exc, "errno", None) == errno.EEXIST:
            raise FileExistsError("authored diary already exists") from exc
        raise
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(diary_file)
        except OSError:
            pass
        raise
    logger.info("[scheduler] 角色日记已存储（双层）: %s", today)
    return {"artifact_id": f"diary-{today}", "artifact_version": 1}
async def _write_missing_diary(
    char_id: str,
    context: dict[str, str],
    target_date: str,
    *,
    before_write=None,
) -> dict[str, object]:
    """Serialize scheduler/tool generation for the same character and date."""
    from core.memory.locks import global_lock
    from core.sandbox import get_paths
    from core.agent_runtime.work_sessions import WorkSessionError

    async with global_lock(f"authored_diary:{char_id}:{target_date}"):
        path = get_paths().character_inner_diary(char_id=char_id) / f"{target_date}.md"
        if path.exists():
            raise WorkSessionError("diary_already_exists")
        material = await _generate_diary_material(context, char_id)
        if not material:
            raise WorkSessionError("artifact_not_created")
        if before_write is not None:
            before_write()
        try:
            return _store_diary_artifact(char_id, material, logical_date=target_date)
        except FileExistsError as exc:
            raise WorkSessionError("diary_already_exists") from exc
async def _generate_and_store_diary(
    oid: str,
    char_id: str,
    *,
    work_context: dict[str, str] | None = None,
) -> bool:
    """Compatibility composition for callers outside the Work Session worker."""
    context = work_context or _prepare_diary_work_context(oid, char_id)
    if not context:
        return False
    from core.scheduler.rhythm import logical_day
    await _write_missing_diary(char_id, context, logical_day().isoformat())
    return True
async def _check_inner_diary_write():
    """静默写各角色内心日记。与 daily_journal 主动发言完全解耦。"""
    from core.autonomy.effective_state import scheduler_enabled
    from core.scheduler.loop import (
        _attempt_cooldown_ready, _record_attempt_failure, _clear_attempt_backoff,
    )
    if not scheduler_enabled(_cfg()):
        _diary_status("scheduler_disabled")
        return
    now = datetime.now()
    # 窗口：23:00 起，跨午夜宽限到次日 05:00（LOGICAL_DAY_CUTOFF_HOUR）
    if not (now.hour >= 23 or now.hour < LOGICAL_DAY_CUTOFF_HOUR):
        _diary_status("outside_window")
        return
    if not _is_ready("inner_diary_write"):
        _diary_status("cooldown")
        return
    oid = _owner_id()
    if not oid:
        _diary_status("owner_missing")
        return
    from core.sandbox import get_paths
    from core.scheduler.rhythm import logical_day

    retry_pending = False
    for reference in _diary_char_ids():
        _cid = None
        lease = None
        # Invalid references use the same bounded scheduler backoff, without
        # ever becoming a runtime character ID or filesystem component.
        attempt_scope = str(reference)
        if not _attempt_cooldown_ready("inner_diary_write", char_id=attempt_scope):
            retry_pending = True
            _diary_status("cooldown", character=attempt_scope)
            continue
        try:
            try:
                _cid = _resolve_diary_character(reference)
            except Exception:
                _diary_status("character_id_invalid", character=str(reference))
                raise
            logical_date = logical_day(now).strftime("%Y-%m-%d")
            diary_file = get_paths().character_inner_diary(char_id=_cid) / f"{logical_date}.md"
            if diary_file.exists():
                _clear_attempt_backoff("inner_diary_write", char_id=attempt_scope)
                _diary_status("diary_already_exists", character=_cid)
                continue
            # A diary is an authored artifact, not a chat turn.  Register a
            # Reality task and an independent bounded work session so restart
            # recovery/observability never touches EventContext or memory.
            from core.agent_runtime.models import TaskPrincipal
            from core.agent_runtime.task_manager import (
                claim_next, complete_task, fail_task,
            )
            from core.agent_runtime.work_sessions import (
                create_work_session, run_work_session,
            )
            work_context = _prepare_diary_work_context(oid, _cid)
            if not work_context:
                retry_pending = True
                _record_attempt_failure("inner_diary_write", char_id=attempt_scope)
                _diary_status("no_event_log", character=_cid)
                continue
            principal = TaskPrincipal.reality(oid, _cid)
            task_receipt, idem = _open_authored_diary_task(principal, _cid, logical_date)
            _diary_status("task_created", character=_cid, diary_task_id=task_receipt["task_id"])
            session = create_work_session(
                principal,
                task_id=task_receipt["task_id"],
                capability="authored_diary",
                artifact_kind="authored_diary",
                context=json.dumps(work_context, ensure_ascii=False, sort_keys=True),
                idempotency_key=idem,
            )
            if session["status"] == "failed" and task_receipt["status"] == "queued":
                from core.agent_runtime.work_sessions import retry_work_session
                session = retry_work_session(principal, session["work_session_id"])
            lease = claim_next(principal, task_id=task_receipt["task_id"], capabilities={"authored_diary"})
            if lease is None:
                retry_pending = True
                _diary_status("lease_unavailable", character=_cid)
                continue

            async def _worker():
                return await _write_missing_diary(_cid, work_context, logical_date)

            try:
                await run_work_session(principal, session["work_session_id"], _worker)
                complete_task(
                    principal,
                    lease,
                    result_metadata={"outcome_code": "authored_diary", "artifact_ids": [f"diary-{logical_date}"]},
                )
                _clear_attempt_backoff("inner_diary_write", char_id=attempt_scope)
                _diary_status("diary_written", character=_cid)
            except Exception:
                try:
                    fail_task(
                        principal, lease, error_code="work_session_failed",
                        retry=True, retry_delay_seconds=300,
                    )
                except Exception:
                    logger.debug("[inner_diary_write] task terminalization failed", exc_info=True)
                retry_pending = True
                raise
        except Exception as e:
            retry_pending = True
            # Leased workers already use Task Manager's bounded 300s retry.
            # Setup/material failures have no lease; use scheduler backoff.
            if lease is None:
                _record_attempt_failure("inner_diary_write", char_id=attempt_scope)
            _diary_status("work_session_failed", character=_cid or str(reference), diary_error_type=type(e).__name__)
            log_error(f"scheduler._check_inner_diary_write[{reference}]", e)
    if not retry_pending:
        _mark("inner_diary_write")



def install(namespace):
    """Install implementations with facade globals so historical patch seams work."""
    from types import FunctionType
    for name in ['_collect_diary_voice', '_open_authored_diary_task', '_diary_char_ids', '_resolve_diary_character', '_diary_status', '_prepare_diary_work_context', '_generate_diary_material', '_store_diary_artifact', '_write_missing_diary', '_generate_and_store_diary', '_check_inner_diary_write']:
        source = globals()[name]
        fn = FunctionType(source.__code__, namespace, name, source.__defaults__, source.__closure__)
        fn.__kwdefaults__ = source.__kwdefaults__
        fn.__annotations__ = source.__annotations__
        fn.__doc__ = source.__doc__
        namespace[name] = fn
    for name in []:
        namespace[name] = globals()[name]
