"""Tool execution orchestration over policy, validation, invocation and outcome."""

from core.tool_runtime import idempotency
from core.tool_runtime import outcome
from core.tool_runtime import policy
from core.tool_runtime import preflight

from core.tool_runtime.contracts import VersionConflictError
from core.tool_runtime.policy import _EXECUTE_ALLOWED_ORIGINS
from core.tool_runtime.registry import _TOOL_REGISTRY
from core.tool_runtime.outcome import _execution_outcome
from core.tool_runtime.outcome import _log_execute_failure_context
from core.tool_runtime.validation import _schema_errors
import asyncio
import time as _time
import inspect
import logging
logger = logging.getLogger("core.tool_dispatcher")


from core.conversation_stats import attributed as _stats_attributed
from core.tool_runtime.outcome import ToolExecutionOutcome
@_stats_attributed
async def _execute_structured_impl(
    tool_name: str,
    tool_args: dict,
    user_id: str,
    target_id: str,
    is_group: bool,
    session_state,
    *,
    origin: str,
    char_id: str,
    bypass_read_log: bool = False,
    tool_status_observer=None,
    allowed_tool_names: frozenset[str] | None = None,
    pin_reference_hashes: frozenset[str] = frozenset(),
) -> ToolExecutionOutcome:
    """
    执行工具，返回 ToolExecutionOutcome。

    origin 必填，不在白名单则 fail-closed：status=tool_failed（result / confirmation_request
    均为 None）+ 记 warning。
    白名单：user_live（Path A 用户发起）/ assistant_loop（Path C tool loop 自主多步调用，
    Brief 28）/ assistant_loop_relay（Path C
    尾部花括号二次调用兜底，Brief 120——与 assistant_loop 区分开，是为了让 action_trace /
    error.log 里能分清一次工具执行到底来自模型的原生结构化 tool_calls，还是来自
    {true:...} 标记走的中转解析；此前两者共用同一个 origin，出故障时完全没法从落痕
    或日志反推是哪条路径触发的）。
    漏传 → TypeError，杜绝静默绕过。
    char_id: 当前活跃角色桶 id，用于 persist=True 工具的已读指纹检查和 short_term 回写。
    bypass_read_log: 本轮用户消息命中显式重读短语时由调用方传 True（Brief 82 · 决策 7），
    放行 persist 工具的已读指纹拦截，但指纹仍照常记录/刷新。
    """
    if origin not in _EXECUTE_ALLOWED_ORIGINS:
        logger.warning(
            "[tool_dispatcher.execute] 拒绝执行: origin=%r 不在白名单, tool=%s",
            origin, tool_name,
        )
        # 闸门拒绝不落痕迹——这不是角色做过的事（Brief 27 · 2.2）。
        return _execution_outcome("tool_failed")

    # B4：出口把无 properties 的 object 参数降级成了 JSON 字符串，这里还原（dict 原样通过）。
    _spec = _TOOL_REGISTRY.get(tool_name)
    restriction = policy.turn_restriction.get()
    if restriction is not None and restriction(tool_name):
        return _execution_outcome("tool_failed", "本轮已读取受限资料，不能执行该操作。")
    if isinstance(_spec, dict) and isinstance(tool_args, dict):
        from core.llm_protocol import coerce_tool_args
        tool_args = coerce_tool_args(_spec.get("parameters"), tool_args)

    scope = policy.InvocationScope(user_id, char_id, origin, is_group)
    # Batch 04 · B2：确定性 Preflight（可用性/版本/幂等/写后验证/单工具超时）。
    # 开关关闭时整段回到本批次前的行为；开启时也只解释规格声明的钩子，
    # 不替模型决定业务逻辑、不放宽任何既有闸门。
    _preflight_on = preflight.preflight_enabled()
    _idem_key: str | None = None
    _trace_started = _time.perf_counter()
    _trace_truncated = False
    _trace_failure_reason = ""

    def _trace(status: str, digest_source=None) -> None:
        if outcome.private_receipt(tool_name):
            return  # Private tools have content-free dispatcher receipts.
        try:
            from core.memory import action_trace
            trace_kwargs = {}
            if outcome.scoped_event_tool(tool_name):
                trace_kwargs = {
                    "scope": {"uid": user_id, "char_id": char_id, "realm": "reality"},
                    "truncated": _trace_truncated,
                    "failure_reason": _trace_failure_reason or (status if status != "ok" else ""),
                    "duration_ms": int(max(0.0, (_time.perf_counter() - _trace_started) * 1000)),
                }
            action_trace.record(
                user_id, char_id,
                tool=tool_name, origin=origin, status=status,
                args_digest=action_trace.build_args_digest(tool_name, tool_args),
                result_digest=action_trace.build_result_digest(tool_name, tool_name if outcome.scoped_event_tool(tool_name) else digest_source),
                echo_event_log=bool(_TOOL_REGISTRY.get(tool_name, {}).get("echo_event_log", True)),
                **trace_kwargs,
            )
        except Exception as _at_err:
            logger.debug("[tool_dispatcher] action_trace record error: %s", _at_err)

    denial = policy.early_admission(tool_name, tool_args, _spec or {}, scope, _trace)
    if denial is not None:
        return denial

    async def _notify_status(kind: str, *, attempt: int = 1) -> None:
        """UI-only hook; it runs after dispatcher gates and never affects execution."""
        if tool_status_observer is None:
            return
        try:
            value = tool_status_observer(
                kind,
                attempt=attempt,
                ui_label=str(tool_info.get("ui_label") or "工具"),
            )
            if inspect.isawaitable(value):
                await value
        except Exception:
            logger.warning(
                "[tool_dispatcher] tool status observer failed: tool=%s kind=%s",
                tool_name,
                kind,
                exc_info=True,
            )

    if tool_name not in _TOOL_REGISTRY:
        from difflib import get_close_matches
        if allowed_tool_names is None:
            from core.tool_runtime.exposure import get_tools_schema
            pool = {(item.get('function') or item)['name'] for item in
                    get_tools_schema(uid=user_id, char_id=char_id, autonomy=origin == 'autonomy_loop')
                    if not is_group or _TOOL_REGISTRY.get((item.get('function') or item)['name'], {}).get('allow_in_group') is not False}
        else:
            pool = allowed_tool_names
        failed = outcome.failure_outcome('unknown_tool', '不存在该名称的工具，请核对当前提供的工具定义。',
                                         suggestions=get_close_matches(tool_name, sorted(pool), n=3), status='tool_unknown')
        _trace('failed', failed.result)
        return failed

    if allowed_tool_names is not None and tool_name not in allowed_tool_names:
        return outcome.failure_outcome('tool_not_allowed', '这项能力不在本次调用范围内。', status='tool_failed')

    tool_info = _TOOL_REGISTRY[tool_name]
    pre_invoke = tool_info.get("pre_invoke")
    if callable(pre_invoke):
        try:
            redirect = pre_invoke(tool_args, scope, allowed_tool_names)
        except Exception:
            logger.warning("[tool_dispatcher.execute] pre-invoke hook failed: tool=%s", tool_name, exc_info=True)
            return _execution_outcome("tool_failed", tool_info.get("admission_denial_message"))
        if isinstance(redirect, ToolExecutionOutcome):
            return redirect
        if redirect:
            target_name = redirect.get("tool_name")
            target_args = redirect.get("tool_args", {})
            if not isinstance(target_name, str) or not isinstance(target_args, dict):
                return _execution_outcome("tool_failed", tool_info.get("admission_denial_message"))
            return await _execute_structured_impl(
                target_name, target_args, user_id, target_id, is_group, session_state,
                origin=origin, char_id=char_id, bypass_read_log=bypass_read_log,
                tool_status_observer=tool_status_observer, allowed_tool_names=allowed_tool_names,
                pin_reference_hashes=pin_reference_hashes,
            )

    if _preflight_on:
        denial = await preflight.check_availability(tool_name, tool_info, scope)
        if denial is not None:
            _trace("failed", denial.result)
            return denial

    denial = policy.execution_admission(tool_name, tool_args, tool_info, scope, _trace)
    if denial is not None:
        return denial

    # Keep the prelude truthful: an observer is not told the tool is queued
    # until its basic local argument shape has been checked as well.
    if not isinstance(tool_args, dict):
        _msg = "工具参数格式不正确"
        _trace("failed", _msg)
        return _execution_outcome("arguments_invalid", _msg)
    denial = policy.parameter_principal_admission(tool_name, tool_args, tool_info, scope, _trace)
    if denial is not None:
        return denial

    _schema = tool_info.get("parameters") or {}
    _required = _schema.get("required") if isinstance(_schema, dict) else None
    if isinstance(_required, list):
        _missing = [key for key in _required if isinstance(key, str) and key not in tool_args]
        if _missing:
            _msg = f"工具参数不完整：缺少{', '.join(_missing[:3])}；请按提供的 schema 补齐。"
            _trace("failed", _msg)
            return outcome.failure_outcome('missing_parameters', _msg, missing_parameters=_missing)

    _schema_validation_errors = _schema_errors(tool_args, _schema)
    if _schema_validation_errors:
        _msg = f"工具参数格式不正确：{'；'.join(_schema_validation_errors[:3])}"
        _trace("failed", _msg)
        return outcome.failure_outcome('arguments_invalid', _msg)

    denial = policy.permission_admission(tool_name, tool_args, tool_info, scope, _trace)
    if denial is not None:
        return denial

    # ── Preflight：版本前置检查 + 写操作重复提交拦截 ─────────────────────────
    # 放在全部准入/参数/权限闸门之后：拿首次回执的人必须先通过同样的闸门，
    # 幂等拦截不构成任何权限绕行。
    if _preflight_on:
        denial = await preflight.check_version(tool_name, tool_info, tool_args, scope)
        if denial is not None:
            _trace("failed", denial.result)
            return denial
        _idem_key = preflight.derive_idempotency_key(tool_name, tool_info, tool_args)
        if _idem_key:
            _prior = idempotency.claim(user_id, char_id, tool_name, _idem_key)
            if _prior is not None:
                _trace("ok", _prior.result)
                return idempotency.duplicate_receipt(_prior)

    # ── persist 工具：指纹去重检查 ────────────────────────────────────────────
    _is_persist = bool(tool_info.get("persist", False))
    _fingerprint: str | None = None
    if _is_persist:
        try:
            from core.memory.tool_read_log import build_fingerprint, is_recently_read
            _fingerprint = build_fingerprint(tool_name, tool_args)
            if _fingerprint and is_recently_read(user_id, char_id, _fingerprint, bypass=bypass_read_log):
                logger.info(
                    "[tool_dispatcher] persist 工具已读，跳过: tool=%s fp=%s",
                    tool_name, _fingerprint,
                )
                _skip = "（刚读过这个，这次跳过）"
                _trace("ok", _skip)
                return _execution_outcome("tool_executed", _skip)
        except Exception as _fp_err:
            logger.debug("[tool_dispatcher] fingerprint check error: %s", _fp_err)

    # 执行工具
    try:
        func = tool_info["func"]
        # All local policy/permission/confirmation gates have passed. This is
        # "handling it", not a claim that a remote service or device started.
        await _notify_status("queued")
        from core.conversation_stats import record
        record("tool_call", uid=user_id, char_id=char_id)
        from core.tool_runtime.invoker import Invocation, invoke
        _invocation = Invocation(
            func=func, tool_name=tool_name, tool_args=tool_args,
            user_id=user_id, char_id=char_id, origin=origin,
            target_id=target_id, is_group=is_group, session_state=session_state,
            allowed_tool_names=allowed_tool_names, pin_reference_hashes=pin_reference_hashes,
            notify_status=_notify_status, has_status_observer=tool_status_observer is not None,
        )
        _timeout_s = preflight.configured_timeout_s(tool_info) if _preflight_on else None
        if _timeout_s is None:
            result = await invoke(tool_info, _invocation)
        else:
            try:
                result = await asyncio.wait_for(invoke(tool_info, _invocation), timeout=_timeout_s)
            except (asyncio.TimeoutError, TimeoutError):
                if policy.is_side_effect_tool(tool_name):
                    # 写操作被取消时真实状态不可知，不能按普通失败诱导重试提交。
                    _trace("outcome_unknown", tool_name)
                    await _notify_status("outcome_unknown")
                    return _execution_outcome(
                        "outcome_unknown",
                        "工具执行超时，结果无法确认；请先核实实际状态，不要直接重试提交。",
                    )
                raise
        # Tool implementations may return a ToolResult.  Keep raw_data inside
        # that object: all outward-facing execution paths consume only its
        # safe_summary, never the dataclass repr or its raw payload.
        from core.tools.tool_result import DispatchedSummary, ToolResult, to_tool_result
        tool_result = to_tool_result(result, meta={"tool_name": tool_name})
        safe_summary = tool_result.safe_summary
        _trace_truncated = bool((tool_result.meta or {}).get("truncated"))
        _trace_failure_reason = str((tool_result.meta or {}).get("failure_reason") or "")[:128]
        disposition = outcome.classify_result(tool_name, result, tool_result)
        if disposition is not None:
            if disposition.trace_status:
                _trace(disposition.trace_status, safe_summary)
            if disposition.observer_status:
                await _notify_status(disposition.observer_status)
            if disposition.status in {"tool_failed", "outcome_unknown"}:
                # E0-03: keep the producer's stable failure code/reason from
                # ToolResult.meta instead of a generic _execution_outcome.
                preserved = outcome.tool_result_failure(
                    tool_result, default_status=disposition.status)
                if preserved is not None:
                    return preserved
            return _execution_outcome(disposition.status, safe_summary)
        # E0-03: a ToolResult reporting failure must not be mistaken for
        # success just because it carries a safe_summary.
        preserved_failure = outcome.tool_result_failure(tool_result)
        if preserved_failure is not None:
            _trace("failed" if preserved_failure.status != "outcome_unknown" else "outcome_unknown",
                   safe_summary)
            await _notify_status(
                "failed" if preserved_failure.status != "outcome_unknown" else "outcome_unknown")
            return preserved_failure
        # ── 部分成功 + 写后验证（Batch 04 · B2）──────────────────────────────
        # 部分成功不得按全量成功记账（不落 persist 指纹、不进成功回执）；
        # 声称成功但读回验证未确认落库的，按未生效如实回执，禁止伪装成功。
        if str((tool_result.meta or {}).get("execution_status") or "") == "partial_success":
            _trace("failed", safe_summary)
            await _notify_status("failed")
            return ToolExecutionOutcome(
                status="partial_success", result=safe_summary,
                failure_code="partial_success",
                failure_reason="操作只完成了一部分，未完成部分不得当作已完成。",
            )
        if _preflight_on:
            _verdict = await preflight.verify_write(tool_name, tool_info, tool_args, result, scope)
            if _verdict == "not_verified":
                _trace("failed", safe_summary)
                await _notify_status("failed")
                return ToolExecutionOutcome(
                    status="tool_failed",
                    result=f"工具声称已完成，但执行后验证未确认结果已落库，本次按未生效处理。工具原返回：{safe_summary}",
                    failure_code="write_not_verified",
                    failure_reason="执行后读回验证未确认结果已落库。",
                )
            if _verdict == "unknown":
                _trace("outcome_unknown", safe_summary)
                await _notify_status("outcome_unknown")
                return _execution_outcome("outcome_unknown", safe_summary)
        logger.info(
            "[tool_dispatcher] 工具执行完成: tool=%s result_len=%d safe_len=%d",
            tool_name,
            len(tool_result.raw_data),
            len(safe_summary),
        )

        # ── persist 工具：执行成功后记录指纹 + 回写 short_term ───────────────
        if _is_persist and _fingerprint:
            try:
                from core.memory.tool_read_log import record_read, format_read_memo
                record_read(user_id, char_id, _fingerprint)
                memo = format_read_memo(tool_name, tool_args)
                if memo and _TOOL_REGISTRY.get(tool_name, {}).get("write_short_term", True):
                    from core.memory.short_term import append as _st_append, _sanitize_assistant_message
                    sanitized = _sanitize_assistant_message(memo, uid=user_id)
                    _st_append(user_id, "assistant", sanitized, char_id=char_id)
            except Exception as _rec_err:
                logger.warning("[tool_dispatcher] persist record error: %s", _rec_err)

        execution_status = str((tool_result.meta or {}).get("execution_status") or "")
        if execution_status == "outcome_unknown":
            _trace("outcome_unknown", tool_name if outcome.scoped_event_tool(tool_name) else safe_summary)
            await _notify_status("outcome_unknown")
            return outcome.tool_result_failure(tool_result) or _execution_outcome("outcome_unknown", safe_summary)
        if origin == 'autonomy_loop' and not tool_info.get("turn_only"):
            from core.context_continuity import retain_result
            retain_result(user_id, char_id, tool_name, tool_result)
        _trace("ok", tool_name if outcome.scoped_event_tool(tool_name) else safe_summary)
        await _notify_status("finished")
        outward = f"工具已执行：{tool_name}，结果：{safe_summary}"
        if not tool_info.get("turn_only") and not is_group and origin in {'user_live','assistant_loop','assistant_loop_relay','autonomy_loop'}:
            try:
                from core.tool_result_pins import retain as retain_pin_candidate
                _result_id=retain_pin_candidate(user_id,char_id,tool_name,tool_result)
                if _result_id:
                    # Keep the real candidate ID ahead of bounded result text so
                    # downstream prompt clipping cannot remove the pin handle.
                    outward = (
                        f'工具已执行：{tool_name}，result_id={_result_id}'
                        f'（需要后续多轮复用时可调用 pin_tool_result，rounds=1..10）\n结果：{safe_summary}'
                    )
            except Exception:
                logger.warning('[tool_result_pins] candidate unavailable', exc_info=True)
        outward = DispatchedSummary.wrap(outward, tool_name, tool_result)
        _final_outcome = _execution_outcome("tool_executed", outward)
        if _preflight_on and _idem_key:
            idempotency.record(user_id, char_id, tool_name, _idem_key, _final_outcome)
        return _final_outcome
    except TypeError as e:
        outcome.log_execution_error(tool_name, origin, e)
        _log_execute_failure_context(tool_name, tool_args, origin)
        fallback = outcome.failure_hint(tool_name, e, char_id) or 'TypeError：工具内部处理参数失败；请核对 schema，仍失败时说明执行受阻。'
        _trace("failed", fallback)
        await _notify_status("failed")
        return outcome.failure_outcome('tool_failed', fallback)
    except VersionConflictError as e:
        # Batch 04 · B2：工具在写入时发现数据已被并发变更——结构化版本冲突，
        # 不落入通用 tool_failed 兜底（否则模型分不清该重读还是该放弃）。
        outcome.log_execution_error(tool_name, origin, e)
        _log_execute_failure_context(tool_name, tool_args, origin)
        _trace("failed", "version_conflict")
        await _notify_status("failed")
        return outcome.failure_outcome(
            'version_conflict',
            e.reason or '数据版本已变更，本次提交未生效；请重新读取最新状态后再试。',
            status='tool_failed',
        )
    except Exception as e:
        unknown_exceptions = tool_info.get("outcome_unknown_exceptions", ())
        if isinstance(unknown_exceptions, type):
            unknown_exceptions = (unknown_exceptions,)
        if isinstance(unknown_exceptions, tuple) and unknown_exceptions and isinstance(e, unknown_exceptions):
            result_text = e.safe_summary()
            logger.warning("[tool_dispatcher.execute] MCP 动作结果不明: tool=%s", tool_name)
            _trace("outcome_unknown", result_text)
            await _notify_status("outcome_unknown")
            return _execution_outcome("outcome_unknown", result_text)
        outcome.log_execution_error(tool_name, origin, e)
        _log_execute_failure_context(tool_name, tool_args, origin)
        server_reason = outcome.failure_hint(tool_name, e, char_id)
        if server_reason:
            # Brief 122：服务器业务层明确说了缺什么/为什么拒绝（如"command 参数
            # 必填"），把原话给模型而不是套通用兜底——模型大概率能在下一步自己
            # 带上缺的参数重试，尤其是在 120 号的工具循环里。
            result_text = f"工具调用未成功：{server_reason}"
            _trace("failed", result_text)
            await _notify_status("failed")
            return outcome.failure_outcome('tool_failed', result_text)
        fallback = f'{type(e).__name__}：工具内部执行失败，本次没有可确认的结果。'
        _trace("failed", fallback)
        await _notify_status("failed")
        return outcome.failure_outcome('timeout' if isinstance(e, (asyncio.TimeoutError, TimeoutError)) else 'tool_failed', fallback,
                                       status='tool_failed')
