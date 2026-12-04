"""Bounded failover scheduling loops and attempt-ledger delivery."""
from __future__ import annotations

def has_tool_results(messages: list[dict[str, Any]]) -> bool:
    """Detect completed actions before prompt/protocol conversion removes metadata."""
    return any(
        message.get("role") == "tool" or message.get("type") == "function_call_output"
        or message.get("_layer") == "autonomy_tool_result"
        or any(isinstance(block, dict) and block.get("type") == "tool_result"
               for block in (message.get("content") if isinstance(message.get("content"), list) else []))
        for message in messages
    )


def mark_shutdown() -> None:
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = True


def reset_shutdown() -> None:
    """Test helper; production shutdown is one-way."""
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = False


def is_shutting_down() -> bool:
    return _SHUTTING_DOWN


def category_timeout(call_category: str) -> float:
    return float(CATEGORY_TIMEOUTS.get(call_category, DEFAULT_CALL_TIMEOUT))


def total_wall(call_category: str) -> float:
    timeout = category_timeout(call_category)
    return float(TOTAL_WALL.get(call_category, timeout * 2.0))


def new_logical_call_id() -> str:
    return uuid.uuid4().hex


def _record_row(
    *,
    caller: str,
    purpose: str,
    provider: str,
    model: str,
    duration_ms: int,
    ok: bool,
    protocol: str = "",
    error_category: str = "",
    output_hint: str = "",
    logical_call_id: str = "",
    attempt_id: str = "",
    route_role: str = "",
    switch_reason: str = "",
    skip_reason: str = "",
    logical_final: bool = False,
    sdk_retry_policy: str = "",
    effective_preset: str = "",
    tool_history_present: bool = False,
) -> None:
    from core.api_call_log import append

    route = current_route()
    append(
        turn_id=route.turn_id if route else "",
        turn_step=route.steps if route else 0,
        effective_preset=effective_preset,
        tool_history_present=tool_history_present,
        breaker_open=skip_reason == "breaker_open",
        caller=caller,
        purpose=purpose,
        provider=provider,
        model=model,
        duration_ms=duration_ms,
        ok=ok,
        protocol=protocol,
        error_category=error_category,
        output_hint=output_hint,
        logical_call_id=logical_call_id,
        attempt_id=attempt_id,
        route_role=route_role,
        switch_reason=switch_reason,
        skip_reason=skip_reason,
        logical_final=logical_final,
        sdk_retry_policy=sdk_retry_policy,
    )


def _row_from_mc(
    mc: ModelClient | None,
    *,
    caller: str,
    purpose: str,
    duration_ms: int,
    ok: bool,
    logical_call_id: str,
    attempt_id: str,
    route_role: str,
    error_category: str = "",
    switch_reason: str = "",
    skip_reason: str = "",
    logical_final: bool = False,
    output_hint: str = "",
    failover: bool = False,
    tool_history_present: bool = False,
) -> None:
    _record_row(
        effective_preset=str(getattr(mc, "name", "") or ""),
        tool_history_present=tool_history_present,
        caller=caller,
        purpose=purpose,
        provider=str(getattr(mc, "provider_kind", "") or "unknown"),
        model=str(getattr(mc, "model", "") or "unknown"),
        duration_ms=duration_ms,
        ok=ok,
        protocol=str(getattr(mc, "api_protocol", "") or ""),
        error_category=error_category,
        output_hint=output_hint,
        logical_call_id=logical_call_id,
        attempt_id=attempt_id,
        route_role=route_role,
        switch_reason=switch_reason,
        skip_reason=skip_reason,
        logical_final=logical_final,
        sdk_retry_policy="zero" if failover or route_role == "fallback" or getattr(mc, 'api_protocol', '') == 'systemone' else "preset",
    )


def resolve_fallback_client(
    call_category: str,
    *,
    char_id: str | None,
    primary: ModelClient,
    explicit_preset: bool,
) -> tuple[ModelClient | None, str]:
    """Return (fallback_client, skip_reason). Empty skip_reason means usable."""
    if explicit_preset:
        return None, "explicit_preset"
    from core.model_registry import resolve_fallback_route

    info = resolve_fallback_route(
        call_category, char_id=char_id, primary_preset=primary.name,
    )
    if info.get("refused_reason"):
        return None, str(info["refused_reason"])
    name = str(info.get("preset") or "")
    if not name:
        return None, "not_configured"
    try:
        client = get_model_client(
            call_category, char_id=char_id, preset_name=name, failover=True,
        )
    except Exception as exc:
        logger.warning(
            "[llm_failover] fallback preset %r for %s refused: %s",
            name, call_category, type(exc).__name__,
        )
        return None, "invalid_config"
    if client.name == primary.name:
        return None, "same_as_primary"
    return client, ""


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


async def _invoke_prepare(prepare: PrepareFn, mc: ModelClient) -> PreparedAttempt:
    prepared = prepare(mc)
    if asyncio.iscoroutine(prepared):
        prepared = await prepared
    return prepared


async def execute_create(
    *,
    call_category: str,
    prepare: PrepareFn,
    caller: str,
    char_id: str | None = None,
    primary_mc: ModelClient | None = None,
    explicit_preset: bool = False,
    validate: ValidateFn | None = None,
    reset_breaker_on_http_success: bool = True,
    purpose: str | None = None,
) -> AttemptOutcome:
    """Retry inference only; tool dispatch and receipts remain owned by the loop."""
    from core.llm_protocol import create as create_protocol_response

    purpose = purpose or call_category
    logical_id = new_logical_call_id()
    deadline = time.monotonic() + total_wall(call_category)
    if primary_mc is None:
        primary_mc = get_model_client(call_category, char_id=char_id)
    original_mc = primary_mc
    fallback_mc, fallback_skip = resolve_fallback_client(
        call_category, char_id=char_id, primary=primary_mc, explicit_preset=explicit_preset,
    )
    route = current_route()
    if route is not None:
        primary_mc, fallback_mc, fallback_skip = route.freeze(
            primary_mc, fallback_mc, fallback_skip, call_category, char_id, explicit_preset)
        original_mc = primary_mc
        primary_mc = route.select(primary_mc, fallback_mc, call_category, char_id, explicit_preset)
    sticky = primary_mc is not original_mc
    if sticky:
        fallback_mc, fallback_skip = None, "turn_fallback_exhausted"
    recovery = getattr(primary_mc, "protocol_recovery", "off")
    tool_history = False

    async def _one(
        mc: ModelClient,
        *,
        role: str,
        attempt_id: str,
        switch_reason: str = "",
        logical_final: bool,
    ) -> AttemptOutcome:
        nonlocal tool_history
        started = time.perf_counter()
        failover = role == "fallback"
        remaining = _remaining(deadline)
        if remaining <= 0:
            outcome = AttemptOutcome(
                ok=False, mc=mc, role=role, preset=mc.name,
                skip_reason="budget_exhausted", logical_call_id=logical_id,
                attempt_id=attempt_id, error_category="budget_exhausted",
            )
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="budget_exhausted", error_category="budget_exhausted",
                logical_final=logical_final, failover=failover,
            )
            return outcome
        if _SHUTTING_DOWN:
            raise asyncio.CancelledError()

        # Prepare before the breaker so a skipped primary still establishes
        # whether the request contains completed (possibly mutating) actions.
        try:
            prepared = await _invoke_prepare(prepare, mc)
            tool_history = tool_history or prepared.has_tool_results or has_tool_results(prepared.messages)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            category, reason = classify_exception(exc)
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                error_category=category, output_hint=type(exc).__name__,
                logical_final=logical_final, failover=failover,
            )
            return AttemptOutcome(
                ok=False, error=exc, mc=mc, role=role, preset=mc.name,
                error_category=category, failover_reason=reason,
                duration_ms=duration_ms, logical_call_id=logical_id, attempt_id=attempt_id,
            )

        if role != "recovery" and not breaker_permits(mc.name, call_category):
            duration_ms = int((time.perf_counter() - started) * 1000)
            category = _breaker_skip_category(mc.name, call_category)
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="breaker_open", error_category=category,
                logical_final=logical_final, failover=failover,
            )
            return AttemptOutcome(
                ok=False, mc=mc, role=role, preset=mc.name,
                error=UpstreamQuotaExhausted() if category == UpstreamQuotaExhausted.code else None,
                skip_reason="breaker_open", error_category=category,
                duration_ms=duration_ms, logical_call_id=logical_id, attempt_id=attempt_id,
            )

        if prepared.refuse_reason:
            duration_ms = int((time.perf_counter() - started) * 1000)
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason=prepared.refuse_reason, error_category=prepared.refuse_reason,
                logical_final=logical_final, failover=failover,
            )
            return AttemptOutcome(
                ok=False, mc=mc, role=role, preset=mc.name,
                skip_reason=prepared.refuse_reason, error_category=prepared.refuse_reason,
                duration_ms=duration_ms, logical_call_id=logical_id, attempt_id=attempt_id,
            )

        gen_kwargs = dict(prepared.gen_kwargs)
        req_timeout = min(float(gen_kwargs.get("timeout") or category_timeout(call_category)), _remaining(deadline))
        if req_timeout <= 0:
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=int((time.perf_counter() - started) * 1000),
                ok=False, logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="budget_exhausted", error_category="budget_exhausted",
                logical_final=logical_final, failover=failover,
            )
            return AttemptOutcome(ok=False, mc=mc, role=role, preset=mc.name,
                                  skip_reason="budget_exhausted", error_category="budget_exhausted",
                                  logical_call_id=logical_id, attempt_id=attempt_id)
        gen_kwargs["timeout"] = req_timeout
        try:
            if getattr(mc, "api_protocol", "") == "systemone":
                from core.decision_contract import create as create_decision, SYSTEMONE_CATEGORIES
                if call_category not in SYSTEMONE_CATEGORIES or prepared.decision is None or prepared.tools:
                    raise ValueError("System One requires a typed decision, never chat or tools")
                request = create_decision(mc, prepared.decision, timeout=req_timeout)
            else:
                request = create_protocol_response(
                    mc, prepared.messages, tools=prepared.tools,
                    tool_choice=prepared.tool_choice, gen_kwargs=gen_kwargs,
                )
            value = await asyncio.wait_for(
                request,
                timeout=req_timeout,
            )
        except asyncio.CancelledError:
            duration_ms = int((time.perf_counter() - started) * 1000)
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="cancelled", error_category="cancelled",
                logical_final=logical_final, failover=failover, switch_reason=switch_reason,
            )
            raise
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            category, reason = classify_exception(exc)
            if category == "protocol_incompatible" and recovery != "off":
                reason = category
            breaker_record(mc.name, call_category, category, ok=False,
                           protocol_recovery=recovery != "off")
            _row_from_mc(
                mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                error_category=category, output_hint=type(exc).__name__,
                switch_reason=switch_reason, logical_final=logical_final, failover=failover,
            )
            return AttemptOutcome(
                ok=False, error=UpstreamQuotaExhausted() if category == UpstreamQuotaExhausted.code else exc,
                mc=mc, role=role, preset=mc.name,
                error_category=category, failover_reason=reason,
                duration_ms=duration_ms, logical_call_id=logical_id, attempt_id=attempt_id,
            )

        duration_ms = int((time.perf_counter() - started) * 1000)
        if validate is not None:
            try:
                validate(value)
            except Exception as exc:
                confirm_format_failure(mc.name, call_category)
                _row_from_mc(
                    mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                    logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                    error_category="response_format", output_hint=type(exc).__name__,
                    logical_final=logical_final, failover=failover,
                )
                return AttemptOutcome(
                    ok=False, error=exc, mc=mc, role=role, preset=mc.name,
                    error_category="response_format", duration_ms=duration_ms,
                    logical_call_id=logical_id, attempt_id=attempt_id, value=value,
                )
        if reset_breaker_on_http_success:
            confirm_business_success(mc.name, call_category)
        _row_from_mc(
            mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=True,
            logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
            switch_reason=switch_reason, logical_final=True, failover=failover,
        )
        return AttemptOutcome(
            ok=True, value=value, mc=mc, role=role, preset=mc.name,
            duration_ms=duration_ms, logical_call_id=logical_id, attempt_id=attempt_id,
            switched=role == "fallback", logical_ok=True,
        )

    primary_id = f"{logical_id}:p"
    primary_final = fallback_mc is None and recovery != "nonstream_then_fallback"
    primary = await _one(
        primary_mc, role="fallback" if sticky else "primary", attempt_id=primary_id,
        switch_reason=route.switch_reason if sticky else "", logical_final=primary_final,
    )
    if primary.ok:
        primary.logical_ok = True
        return primary
    if tool_history and primary.error_category == "protocol_incompatible":
        # A malformed/partially consumed generation cannot be safely recovered.
        # Transport failure of a new inference with completed receipts can.
        primary.skip_reason = "tool_history_protocol_incompatible"
        _row_from_mc(
            primary_mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=0, ok=False,
            logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
            route_role="primary", skip_reason=primary.skip_reason,
            error_category=primary.error_category, logical_final=True,
        )
        return primary
    if (primary.error_category == "protocol_incompatible" and recovery == "nonstream_then_fallback"
            and getattr(primary_mc, "force_stream", False)):
        nonstream_mc = copy.copy(primary_mc)
        nonstream_mc.force_stream = False
        recovered = await _one(nonstream_mc, role="recovery", attempt_id=f"{logical_id}:r",
                               switch_reason="protocol_incompatible", logical_final=fallback_mc is None)
        if recovered.ok:
            return recovered
        primary = recovered
    if primary.skip_reason == "breaker_open" and fallback_mc is not None:
        pass
    elif primary.failover_reason not in FAILOVER_ELIGIBLE and not (
        recovery != "off" and primary.failover_reason == "protocol_incompatible"
    ):
        if (fallback_mc is not None or not primary_final) and not primary.skip_reason:
            primary.skip_reason = "not_eligible"
            _row_from_mc(
                primary_mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                route_role="primary", skip_reason="not_eligible",
                error_category=primary.error_category or "not_eligible",
                logical_final=True,
            )
        return primary
    if fallback_mc is None:
        if not primary.skip_reason:
            primary.skip_reason = fallback_skip or "not_configured"
            # Annotate the already-written primary row cannot be rewritten;
            # emit a companion skip breadcrumb only when the primary row had
            # no skip_reason. Stats read skip_reason from any row of the logical call.
            _row_from_mc(
                primary_mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                route_role="primary", skip_reason=primary.skip_reason,
                error_category=primary.error_category or primary.skip_reason,
                logical_final=True,
            )
        return primary
    if _SHUTTING_DOWN:
        raise asyncio.CancelledError()
    if _remaining(deadline) <= 0:
        primary.skip_reason = "budget_exhausted"
        _row_from_mc(
            fallback_mc, tool_history_present=tool_history, caller=caller, purpose=purpose, duration_ms=0, ok=False,
            logical_call_id=logical_id, attempt_id=f"{logical_id}:f",
            route_role="fallback", skip_reason="budget_exhausted",
            error_category="budget_exhausted",
            switch_reason=primary.failover_reason or primary.skip_reason,
            logical_final=True, failover=True,
        )
        return primary

    fallback = await _one(
        fallback_mc,
        role="fallback",
        attempt_id=f"{logical_id}:f",
        switch_reason=primary.failover_reason or primary.skip_reason,
        logical_final=True,
    )
    fallback.switched = True
    fallback.logical_ok = fallback.ok
    fallback.failover_reason = primary.failover_reason or primary.skip_reason
    if route is not None:
        route.accept(original_mc, fallback, call_category, char_id)
    if not fallback.ok and (fallback.error is None or isinstance(primary.error, UpstreamQuotaExhausted)):
        if isinstance(primary.error, UpstreamQuotaExhausted) and fallback.error is not None:
            fallback.error = UpstreamQuotaExhausted(partial_text=getattr(fallback.error, "partial_text", ""))
        else:
            fallback.error = primary.error
    return fallback


async def execute_stream(
    *,
    call_category: str,
    prepare: PrepareFn,
    caller: str,
    char_id: str | None = None,
    primary_mc: ModelClient | None = None,
    explicit_preset: bool = False,
    purpose: str | None = None,
) -> AsyncIterator[str]:
    """Yield text deltas; switch only before any user-visible text is yielded."""
    from core.llm_protocol import stream_text

    purpose = purpose or call_category
    logical_id = new_logical_call_id()
    deadline = time.monotonic() + total_wall(call_category)
    if primary_mc is None:
        primary_mc = get_model_client(call_category, char_id=char_id)
    fallback_mc, fallback_skip = resolve_fallback_client(
        call_category, char_id=char_id, primary=primary_mc, explicit_preset=explicit_preset,
    )

    original_mc = primary_mc
    route = current_route()
    if route is not None:
        primary_mc, fallback_mc, fallback_skip = route.freeze(
            primary_mc, fallback_mc, fallback_skip, call_category, char_id, explicit_preset)
        original_mc = primary_mc
        primary_mc = route.select(primary_mc, fallback_mc, call_category, char_id, explicit_preset)
    sticky = primary_mc is not original_mc
    if sticky:
        fallback_mc, fallback_skip = None, "turn_fallback_exhausted"

    async def _stream_one(mc: ModelClient, *, role: str, switch_reason: str = "") -> AsyncIterator[str]:
        started = time.perf_counter()
        failover = role == "fallback"
        attempt_id = f"{logical_id}:{'f' if failover else 'p'}"
        remaining = _remaining(deadline)
        if remaining <= 0:
            _row_from_mc(
                mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="budget_exhausted", error_category="budget_exhausted",
                logical_final=role == "fallback" or fallback_mc is None, failover=failover,
            )
            raise FailoverSkip("budget_exhausted")
        if _SHUTTING_DOWN:
            raise asyncio.CancelledError()
        if not breaker_permits(mc.name, call_category):
            category = _breaker_skip_category(mc.name, call_category)
            _row_from_mc(
                mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="breaker_open", error_category=category,
                logical_final=role == "fallback" or fallback_mc is None, failover=failover,
            )
            raise FailoverSkip("breaker_open", category=category)
        prepared = await _invoke_prepare(prepare, mc)
        if prepared.refuse_reason:
            _row_from_mc(
                mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason=prepared.refuse_reason, error_category=prepared.refuse_reason,
                logical_final=role == "fallback" or fallback_mc is None, failover=failover,
            )
            raise FailoverSkip(prepared.refuse_reason)
        gen_kwargs = dict(prepared.gen_kwargs)
        gen_kwargs["timeout"] = min(float(gen_kwargs.get("timeout") or category_timeout(call_category)), remaining)
        emitted = False
        try:
            async for piece in stream_text(mc, prepared.messages, gen_kwargs=gen_kwargs):
                if piece:
                    emitted = True
                yield piece
        except asyncio.CancelledError:
            duration_ms = int((time.perf_counter() - started) * 1000)
            _row_from_mc(
                mc, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                skip_reason="cancelled", error_category="cancelled",
                logical_final=True, failover=failover, switch_reason=switch_reason,
            )
            raise
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            category, reason = classify_exception(exc)
            breaker_record(mc.name, call_category, category, ok=False)
            _row_from_mc(
                mc, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=False,
                logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
                error_category=category, output_hint=type(exc).__name__,
                switch_reason=switch_reason,
                logical_final=emitted or fallback_mc is None or role == "fallback",
                failover=failover,
            )
            error = (UpstreamQuotaExhausted(partial_text=getattr(exc, "partial_text", ""))
                     if category == UpstreamQuotaExhausted.code else exc)
            wrapped = StreamAttemptError(error, category=category, reason=reason, emitted=emitted, mc=mc)
            raise wrapped from exc
        duration_ms = int((time.perf_counter() - started) * 1000)
        confirm_business_success(mc.name, call_category)
        _row_from_mc(
            mc, caller=caller, purpose=purpose, duration_ms=duration_ms, ok=True,
            logical_call_id=logical_id, attempt_id=attempt_id, route_role=role,
            switch_reason=switch_reason, logical_final=True, failover=failover,
        )

    switch_reason = ""
    quota_rejected = False
    try:
        async for piece in _stream_one(
            primary_mc, role="fallback" if sticky else "primary",
            switch_reason=route.switch_reason if sticky else "",
        ):
            yield piece
        return
    except StreamAttemptError as err:
        if err.emitted or err.reason not in FAILOVER_ELIGIBLE or fallback_mc is None:
            if fallback_mc is None and not err.emitted:
                _row_from_mc(
                    primary_mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                    logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                    route_role="primary", skip_reason=fallback_skip or "not_configured",
                    error_category=err.category, logical_final=True,
                )
            elif err.emitted and fallback_mc is not None:
                _row_from_mc(
                    primary_mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                    logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                    route_role="primary", skip_reason="stream_already_emitted",
                    error_category=err.category, logical_final=True,
                )
            elif fallback_mc is not None and err.reason not in FAILOVER_ELIGIBLE:
                _row_from_mc(
                    primary_mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                    logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                    route_role="primary", skip_reason="not_eligible",
                    error_category=err.category, logical_final=True,
                )
            raise err.original from None
        switch_reason = err.reason or "primary_failed"
        quota_rejected = err.category == UpstreamQuotaExhausted.code
    except FailoverSkip as skip:
        # Only an open primary breaker may skip straight to a configured fallback.
        # Budget, cancel, and capability refusals are not transport failures.
        if skip.reason == "breaker_open" and fallback_mc is not None:
            switch_reason = skip.reason
            quota_rejected = skip.category == UpstreamQuotaExhausted.code
        else:
            if fallback_mc is not None and skip.reason not in {"breaker_open", "cancelled"}:
                _row_from_mc(
                    primary_mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
                    logical_call_id=logical_id, attempt_id=f"{logical_id}:skip",
                    route_role="primary", skip_reason=skip.reason or "not_eligible",
                    error_category=skip.reason or "not_eligible", logical_final=True,
                )
            if skip.category == UpstreamQuotaExhausted.code:
                raise UpstreamQuotaExhausted() from None
            raise

    if fallback_mc is None:
        return
    if _remaining(deadline) <= 0:
        _row_from_mc(
            fallback_mc, caller=caller, purpose=purpose, duration_ms=0, ok=False,
            logical_call_id=logical_id, attempt_id=f"{logical_id}:f",
            route_role="fallback", skip_reason="budget_exhausted",
            error_category="budget_exhausted", logical_final=True, failover=True,
        )
        if quota_rejected:
            raise UpstreamQuotaExhausted()
        raise FailoverSkip("budget_exhausted")
    try:
        async for piece in _stream_one(
            fallback_mc,
            role="fallback",
            switch_reason=switch_reason or "primary_failed",
        ):
            yield piece
    except FailoverSkip as skip:
        if quota_rejected or skip.category == UpstreamQuotaExhausted.code:
            raise UpstreamQuotaExhausted() from None
        raise
    except StreamAttemptError as err:
        if quota_rejected or err.category == UpstreamQuotaExhausted.code:
            raise UpstreamQuotaExhausted(partial_text=getattr(err.original, "partial_text", "")) from None
        raise
    if route is not None:
        route.accept(original_mc, AttemptOutcome(ok=True, mc=fallback_mc, role="fallback",
                     failover_reason=switch_reason), call_category, char_id)


class StreamAttemptError(Exception):
    def __init__(
        self,
        original: BaseException,
        *,
        category: str,
        reason: str,
        emitted: bool,
        mc: ModelClient,
    ) -> None:
        super().__init__(str(original))
        self.original = original
        self.category = category
        self.reason = reason
        self.emitted = emitted
        self.mc = mc
