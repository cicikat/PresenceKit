"""Full-call prompt capture (附带工单 C): a snapshot must carry the whole
call — every message verbatim, the tool-definition JSON in full, per-step
records and a reconciled total — not a parameter summary.

Catches: tools JSON or loop steps silently dropped from the snapshot, and
the _replace re-capture path wiping call detail recorded earlier in the turn.
"""
from core.observe import prompt_capture


def _messages():
    return [
        {"role": "system", "_layer": "1_system_prompt", "content": "人设" * 100},
        {"role": "system", "_layer": "6b_memory", "content": "记忆层全文" * 50},
        {"role": "user", "_layer": "12_user", "content": "你好"},
    ]


def _tools():
    return [{
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "现在几点（全文，不得摘要）",
            "parameters": {"type": "object", "properties": {}},
        },
    }]


def test_budget_and_capture_agree_at_fifty_thousand_estimated_tokens():
    """A 50k-token prompt fits exactly. The next character can only evict optional data."""
    from core.prompt_budget import apply_budget
    for extra in (0, 1):
        messages = [
            {"role": "system", "_layer": "optional", "_drop_priority": 1, "content": "x" * (84998 + extra)},
            {"role": "system", "_layer": "12_turn_context", "content": "图"},
            {"role": "user", "_layer": "12_user_message", "content": "?"},
        ]
        budget = apply_budget(messages)
        assert budget.removed_layers == (["optional"] if extra else [])
        assert [m["content"] for m in budget.messages[-2:]] == ["图", "?"]
        prompt_capture.capture("u-boundary", budget.messages, {"removed_layers": budget.removed_layers})
        snap = prompt_capture.get_snapshots("u-boundary")[-1]
        assert snap["pruning_triggered"] is bool(extra)
        assert snap["budget_tokens"]["hard"] == 50000


def test_capture_stores_tools_in_full_and_totals_reconcile():
    prompt_capture._rings.clear()
    tools = _tools()
    prompt_capture.capture("u-full", _messages(), {"tools": tools})
    snap = prompt_capture.get_snapshots("u-full")[-1]
    # Tool JSON stored verbatim — the panel renders from this, so any
    # summarising here would re-create the "fake full view" the order bans.
    assert snap["tools"] == tools
    assert snap["tools_chars"] > 0
    totals = snap["totals"]
    assert totals["tools_chars"] == snap["tools_chars"]
    assert totals["messages_chars"] == snap["char_estimate"]
    assert totals["total_est_tokens"] == snap["estimated_tokens"] + snap["tools_est_tokens"]
    # Memory layer content is stored in full too (display is not editing).
    memory_layer = next(l for l in snap["layers"] if l["layer"] == "6b_memory")
    assert memory_layer["content"] == "记忆层全文" * 50


def test_record_call_detail_appends_steps_and_updates_tools():
    prompt_capture._rings.clear()
    prompt_capture.capture("u-steps", _messages(), {})
    prompt_capture.record_call_detail(
        "u-steps", tools=_tools(),
        steps=[{"kind": "slim_dispatch", "packet": {"command": "查时间"}}],
    )
    prompt_capture.record_call_detail(
        "u-steps", steps=[{"kind": "legacy_loop_result", "outcome": "natural"}],
    )
    snap = prompt_capture.get_snapshots("u-steps")[-1]
    assert [s["kind"] for s in snap["call_steps"]] == ["slim_dispatch", "legacy_loop_result"]
    assert snap["call_steps"][0]["packet"]["command"] == "查时间"
    assert snap["tools"] and snap["totals"]["tools_chars"] == snap["tools_chars"]


def test_replace_recapture_preserves_call_detail():
    prompt_capture._rings.clear()
    messages = _messages()
    prompt_capture.capture("u-replace", messages, {})
    prompt_capture.record_call_detail(
        "u-replace", tools=_tools(), steps=[{"kind": "legacy_loop_surface"}],
    )
    # capture_injected_messages path: same list object re-captured.
    prompt_capture.capture_injected_messages(messages, messages)
    snap = prompt_capture.get_snapshots("u-replace")[-1]
    assert snap["tools"], "re-capture wiped the recorded tool JSON"
    assert snap["call_steps"], "re-capture wiped the recorded steps"
