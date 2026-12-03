"""Calibration and first-night capacity estimation for reconciliation."""
from __future__ import annotations


def _rate_band(samples: list[dict[str, Any]], *, remaining_tokens: int,
               daily_token_budget: int, daily_call_budget: int,
               daily_wall_seconds: int) -> dict[str, Any]:
    calls = len(samples)
    budget_unset = daily_token_budget <= 0 or daily_call_budget <= 0 or daily_wall_seconds <= 0
    remaining = max(0, int(remaining_tokens))
    headroom = 1.0 / ((1.0 - HEADROOM_RATE) * (1.0 - HEADROOM_FAIL) * (1.0 - HEADROOM_FOREGROUND))
    empty = {
        "sample_calls": 0,
        "mean_wall_seconds": 0.0,
        "mean_input_tokens": 0,
        "mean_output_tokens": 0,
        "retry_rate": 0.0,
        "measured_tokens_per_second": 0.0,
        "admitted_tokens_per_second": 0.0,
        "headroom": {
            "rate_limit": HEADROOM_RATE,
            "failure": HEADROOM_FAIL,
            "foreground": HEADROOM_FOREGROUND,
            "combined": round(headroom, 4),
        },
        "remaining_tokens": remaining,
        "estimated_seconds": None,
        "daily_token_budget": int(daily_token_budget),
        "daily_call_budget": int(daily_call_budget),
        "daily_wall_seconds": int(daily_wall_seconds),
        "budget_unset": budget_unset,
        "unlimited_run_allowed": False,
        "binding_limit": "no_sample" if not calls else ("budget_unset" if budget_unset else "admitted_rate"),
        "notes": "Expected hours use measured tokens/latency plus quota, failure and foreground headroom; record counts are not a rate.",
    }
    if not calls:
        return empty
    latencies = [float(item.get("wall_seconds") or 0) for item in samples]
    input_tokens = [int(item.get("input_tokens") or 0) for item in samples]
    output_tokens = [int(item.get("output_tokens") or 0) for item in samples]
    retries = sum(int(item.get("retries") or 0) for item in samples)
    mean_latency = sum(latencies) / calls
    mean_input = sum(input_tokens) / calls
    mean_output = sum(output_tokens) / calls
    retry_rate = retries / max(1, calls + retries)
    tokens_per_call = max(1.0, mean_input + mean_output)
    seconds_per_call = max(0.001, mean_latency) * (1.0 + retry_rate)
    measured_tokens_per_second = tokens_per_call / seconds_per_call
    admitted_tokens_per_second = measured_tokens_per_second / headroom
    estimated_seconds = remaining / admitted_tokens_per_second if admitted_tokens_per_second else None
    empty.update({
        "sample_calls": calls,
        "mean_wall_seconds": round(mean_latency, 4),
        "mean_input_tokens": int(round(mean_input)),
        "mean_output_tokens": int(round(mean_output)),
        "retry_rate": round(retry_rate, 4),
        "measured_tokens_per_second": round(measured_tokens_per_second, 4),
        "admitted_tokens_per_second": round(admitted_tokens_per_second, 4),
        "estimated_seconds": None if estimated_seconds is None else round(estimated_seconds, 2),
        "binding_limit": "budget_unset" if budget_unset else "admitted_rate",
    })
    return empty


async def calibrate_side_chain(
    scope: MemoryScope,
    *,
    sample_size: int = 3,
    preset: str = "便宜小模型grok-see",
    chat=None,
    now: float | None = None,
) -> dict[str, Any]:
    """Run an isolated same-character side-chain sample; never a production first-night."""
    sample_size = min(8, max(1, int(sample_size)))
    generated_at = float(time.time() if now is None else now)
    inventory = build_inventory(scope.uid, scope.character_id, now=generated_at)
    from core.memory import consolidation_worker, dossiers
    cfg = consolidation_worker.config()
    events = dossiers.maintenance_candidates(scope, limit=sample_size, max_chars=int(cfg["max_input_chars"]))
    related = dossiers.related_dossiers_for_sources(scope, events) if events else []
    identity, identity_revision = consolidation_worker._identity_context(scope.character_id)
    current = [{**item, "summary": str(item.get("summary") or "")[:320]}
               for item in dossiers.search(scope, "", limit=20)]
    flags = _event_priority_flags(scope)
    for event in events:
        event["priority_class"] = _priority_for_item(
            "event", str(event["source_id"]), event.get("ingested_at") or event.get("occurred_at"),
            generated_at - FIRST_NIGHT_WINDOW_SECONDS, flags,
        )
    samples: list[dict[str, Any]] = []
    quality = _inspect_quality([], events, related)
    if events:
        prompt = consolidation_worker._prompt(identity, current, events, related)
        input_tokens = _estimate_tokens(prompt)
        raw = ""
        retries = 0
        operations: list[dict[str, Any]] = []
        error = ""
        started = time.monotonic()
        caller = chat
        if caller is None:
            from core import llm_client
            async def caller(messages, **kwargs):
                return await llm_client.chat(
                    messages, max_tokens_override=int(cfg["max_tokens_per_call"]),
                    call_category="consolidation", char_id=scope.character_id,
                    preset_name=preset,
                )
        for attempt in range(2):
            try:
                raw = await caller(consolidation_worker._request_messages(prompt))
                operations = consolidation_worker._parse(raw)
                error = ""
                break
            except Exception as exc:
                retries += 1
                error = type(exc).__name__[:64]
                raw = ""
                operations = []
        wall_seconds = time.monotonic() - started
        output_tokens = _estimate_tokens(str(raw or ""))
        quality = _inspect_quality(operations, events, related)
        samples.append({
            "wall_seconds": round(wall_seconds, 4),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "retries": retries,
            "error": error,
            "operations": len(operations),
            "applied": False,
        })
    rate = _rate_band(
        samples,
        remaining_tokens=int(inventory.get("estimated_tokens") or 0),
        daily_token_budget=int(cfg["daily_token_budget"]),
        daily_call_budget=int(cfg["daily_call_budget"]),
        daily_wall_seconds=int(cfg["daily_wall_seconds"]),
    )
    freeze = None
    state = read_state(scope)
    if not isinstance((state.get("manifest") or {}), dict) or not (state.get("manifest") or {}).get("manifest_revision"):
        create_manifest(scope, now=generated_at)
        state = read_state(scope)
    try:
        freeze = freeze_manifest(scope, manifest_revision=str((state.get("manifest") or {}).get("manifest_revision") or "") or None)
    except ValueError:
        freeze = {"frozen": False, "reason": "manifest_revision_mismatch"}
    report = {
        "schema_version": CALIBRATION_SCHEMA,
        "isolated": True,
        "production_first_night": False,
        "preset": str(preset)[:128],
        "identity_revision": identity_revision,
        "sample_size": len(events),
        "model_calls": 1 if events else 0,
        "samples": samples,
        "quality": quality,
        "rate_band": rate,
        "first_night_range": None if freeze is None else freeze.get("first_night_range"),
        "frozen": bool((freeze or {}).get("frozen")),
        "inventory_revision": inventory.get("inventory_revision"),
        "note": "Calibration records redacted latency/token/retry facts only; it does not admit production first-night.",
    }
    state = read_state(scope)
    state["last_calibration"] = {
        "schema_version": CALIBRATION_SCHEMA,
        "isolated": True,
        "production_first_night": False,
        "preset": report["preset"],
        "sample_size": report["sample_size"],
        "model_calls": report["model_calls"],
        "mean_wall_seconds": rate["mean_wall_seconds"],
        "mean_input_tokens": rate["mean_input_tokens"],
        "mean_output_tokens": rate["mean_output_tokens"],
        "retry_rate": rate["retry_rate"],
        "admitted_tokens_per_second": rate["admitted_tokens_per_second"],
        "budget_unset": rate["budget_unset"],
        "unlimited_run_allowed": False,
        "quality_hits": quality["hits"],
        "frozen": report["frozen"],
        "first_night_cutoff": None if freeze is None else (freeze.get("first_night_range") or {}).get("first_night_cutoff"),
        "updated_at": generated_at,
    }
    if not safe_write_json(_state_path(scope), state, keep_bak=True):
        raise OSError("history_reconciliation_state_write_failed")
    return report
