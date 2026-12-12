"""Memory ABCD batch 06 tests (work order sections 18-20, D1/D2/D3).

D1: task routing is a thin policy layer over the existing model
registry categories - no second router; small-model output must pass
schema/fact validation before use; the fuzzy topic-transition hint
channel is asynchronous and never blocks or fires on ordinary turns.
D2: prompt assembly produces an explainable record (category / source /
reason / tokens per entry, rejected candidates with reasons), fact
lines are not injected twice across fact layers, the batch-02 speaker
boundary hint becomes its own layer, and every known layer has a
category in the seven-class taxonomy.
D3: multimodal memory keeps a unified, traceable resource reference -
raw resource and derived description are stored apart, permission is
re-checked against the original resource at read time, and sensor
inferences can never pose as confirmed facts.
"""
from __future__ import annotations

import asyncio

import pytest

from core import task_routing as tr


# ── D1: task route table ────────────────────────────────────────────

def test_route_table_covers_work_order_task_kinds():
    expected_modes = {
        "fact_extraction_simple": "small_model",
        "topic_transition": "rules_first",
        "fact_conflict_analysis": "small_or_main_validated",
        "complex_planning": "main_model",
        "long_independent_task": "subagent",
        "permission_idempotency_version": "deterministic",
        "image_understanding": "multimodal",
        "audio_understanding": "multimodal",
        "video_understanding": "multimodal",
    }
    for kind, mode in expected_modes.items():
        decision = tr.route_task(kind)
        assert decision["task"] == kind
        assert decision["mode"] == mode, kind
        assert decision["reason"]


def test_deterministic_tasks_resolve_to_no_model():
    decision = tr.route_task("permission_idempotency_version")
    assert decision["call_category"] is None
    assert tr.resolve_task_preset("permission_idempotency_version") is None


def test_unknown_task_kind_rejected():
    with pytest.raises(ValueError):
        tr.route_task("no_such_task")


def test_resolve_task_preset_goes_through_existing_registry(monkeypatch):
    from core import model_registry as registry
    config = {
        "presets": {"main": {"model": "main"}, "small": {"model": "small"}},
        "routing_profiles": {"default": {"chat": "main", "intent": "small",
                                         "summary": "small"}},
        "active_routing": "default",
        "default_preset": "main",
    }
    monkeypatch.setattr(registry, "_get_preset_config", lambda: config)
    monkeypatch.setattr(registry, "_active_char_model_routing", lambda: None)
    monkeypatch.setattr(registry, "_char_model_routing", lambda _: None)
    # topic hint rides the existing lightweight intent category
    assert tr.resolve_task_preset("topic_transition") == "small"
    # complex planning escalates to the main chat preset
    assert tr.resolve_task_preset("complex_planning") == "main"


# ── D1: small-model output validation ───────────────────────────────

def test_small_model_output_schema_validation():
    ok, parsed, reason = tr.validate_small_model_output(
        '{"transition": "SWITCH", "confidence": 0.9}',
        required_fields={"transition": str, "confidence": (int, float)})
    assert ok and parsed["transition"] == "SWITCH" and reason == ""

    ok, _parsed, reason = tr.validate_small_model_output(
        "not json at all", required_fields={"transition": str})
    assert not ok and "json" in reason

    ok, _parsed, reason = tr.validate_small_model_output(
        '{"confidence": "high"}',
        required_fields={"transition": str, "confidence": (int, float)})
    assert not ok and "transition" in reason


def test_small_model_output_cannot_promote_inferred_to_confirmed():
    ok, _parsed, reason = tr.validate_small_model_output(
        {"status": "confirmed", "value": "用户喜欢辣"},
        required_fields={"value": str},
        source_status="inferred")
    assert not ok and "inferred" in reason
    ok, parsed, _reason = tr.validate_small_model_output(
        {"status": "inferred", "value": "用户可能喜欢辣"},
        required_fields={"value": str},
        source_status="inferred")
    assert ok and parsed["status"] == "inferred"


# ── D1: async transition hint channel ───────────────────────────────

def test_async_hint_channel_never_blocks_and_validates():
    async def _run():
        calls = []

        async def fake_classifier():
            calls.append(1)
            await asyncio.sleep(0.01)
            return "SWITCH"

        task = tr.schedule_transition_hint(
            fake_classifier, key="s-hint-ok", timeout_s=1.0)
        assert task is not None
        # scheduling returns immediately; the hint lands in the
        # pending registry only after the background task completes
        await asyncio.sleep(0.05)
        hint = tr.pop_pending_hint("s-hint-ok")
        assert hint == {"transition": "SWITCH"}
        assert calls == [1]
        assert tr.pop_pending_hint("s-hint-ok") is None

    asyncio.run(_run())


def test_async_hint_channel_drops_invalid_and_failures():
    async def _run():
        async def bad_classifier():
            return "MAYBE"

        async def broken_classifier():
            raise RuntimeError("provider down")

        tr.schedule_transition_hint(bad_classifier, key="s-hint-bad",
                                    timeout_s=1.0)
        tr.schedule_transition_hint(broken_classifier, key="s-hint-err",
                                    timeout_s=1.0)
        await asyncio.sleep(0.05)
        assert tr.pop_pending_hint("s-hint-bad") is None
        assert tr.pop_pending_hint("s-hint-err") is None

    asyncio.run(_run())


def test_async_hint_disabled_by_default_config(monkeypatch):
    monkeypatch.setattr(tr, "get_config", lambda: {})
    assert tr.async_hint_enabled() is False


# ── D2: assembly taxonomy + explainability ──────────────────────────

def test_every_known_layer_has_a_category():
    from core.prompt_context import KNOWN_LAYERS
    from core.prompt_assembly import CATEGORIES, category_of
    assert len(CATEGORIES) == 7
    missing = [layer.name for layer in KNOWN_LAYERS
               if category_of(layer.name) is None]
    assert missing == [], missing
    assert category_of("thread_anchor") == "working_thread"
    assert category_of("1.6_speaker_boundary") == "current_message"
    assert category_of("12_user_message") == "current_message"


def test_explain_assembly_record_shape():
    from core.prompt_assembly import explain_assembly
    messages = [
        {"role": "system", "content": "人设规则", "_layer": "1_system_prompt",
         "_provenance": {"mode": "always", "source": "character_card"}},
        {"role": "system", "content": "用户没有冰箱", "_layer": "5.1_user_facts",
         "_provenance": {"mode": "selected", "source": "user_facts"}},
        {"role": "user", "content": "今晚吃什么", "_layer": "12_user_message",
         "_provenance": {"mode": "always"}},
    ]
    record = explain_assembly(messages, rejected=[
        {"id": "ev-9", "reason": "dossier_overlap_suppressed"},
        {"id": "ev-10", "reason": "below_rrf_cutoff"},
    ])
    assert record["total_entries"] == 3
    by_layer = {e["layer"]: e for e in record["entries"]}
    assert by_layer["1_system_prompt"]["category"] == "persona_rules"
    assert by_layer["5.1_user_facts"]["category"] == "user_facts"
    assert by_layer["5.1_user_facts"]["source"] == "user_facts"
    assert by_layer["5.1_user_facts"]["estimated_tokens"] > 0
    assert by_layer["12_user_message"]["category"] == "current_message"
    totals = record["totals_by_category"]
    assert totals["user_facts"]["entries"] == 1
    assert totals["persona_rules"]["estimated_tokens"] > 0
    assert record["rejected"] == [
        {"id": "ev-9", "reason": "dossier_overlap_suppressed"},
        {"id": "ev-10", "reason": "below_rrf_cutoff"},
    ]


def test_dedupe_fact_lines_across_fact_layers():
    from core.prompt_assembly import dedupe_fact_lines
    messages = [
        {"role": "system", "_layer": "5.1_user_facts",
         "content": "<用户客观信息>\n用户没有冰箱\n用户吃素\n</用户客观信息>"},
        {"role": "system", "_layer": "11.7_pinned_facts",
         "content": "用户没有冰箱\n周五要交报告"},
        {"role": "system", "_layer": "9_history", "content": "用户没有冰箱"},
    ]
    out, removed = dedupe_fact_lines(messages)
    # first occurrence kept; the duplicate line leaves the later fact
    # layer only; non-fact layers are never touched
    assert out[0]["content"].count("用户没有冰箱") == 1
    assert "用户没有冰箱" not in out[1]["content"]
    assert "周五要交报告" in out[1]["content"]
    assert out[2]["content"] == "用户没有冰箱"
    assert removed == [{"layer": "11.7_pinned_facts", "line": "用户没有冰箱"}]


def test_prompt_snapshot_explainable_via_real_build(sandbox, monkeypatch):
    from tests.test_prompt_ablation import _apply_build_stubs, _base_build_kwargs
    _apply_build_stubs(monkeypatch)
    from core import prompt_builder as pb
    from core.memory.session_working_memory import MessageRecord, SessionWorkingMemory, WorkingMemoryStore
    mem = SessionWorkingMemory(WorkingMemoryStore(), config={})
    scope = dict(owner_id="u1", character_id="c1", session_id="sample")
    mem.apply_turn(**scope, message=MessageRecord("fixture", "继续讨论记忆系统。", ts=1797062400))
    messages, debug = pb.build(**_base_build_kwargs(
        user_message="真的吗？",
        user_facts_text="用户没有冰箱",
        episodic_result="- 她记得一起看过日落",
        thread_anchor_text=mem.build_thread_anchor(**scope),
        assembly_rejected=[{"id": "ev-x", "reason": "dossier_overlap_suppressed"}],
    ))
    assembly = debug["assembly"]
    layers = {e["layer"]: e for e in assembly["entries"]}
    assert "5.1_user_facts" in layers
    assert layers["5.1_user_facts"]["category"] == "user_facts"
    assert "thread_anchor" in layers
    assert layers["thread_anchor"]["category"] == "working_thread"
    assert "6c_episodic" in layers
    assert layers["6c_episodic"]["category"] == "recalled_events"
    assert assembly["rejected"] == [
        {"id": "ev-x", "reason": "dossier_overlap_suppressed"}]
    # the user message remains the final word of the prompt
    assert messages[-1]["_layer"] == "12_user_message"


def test_speaker_boundary_layer_from_transcript(sandbox, monkeypatch):
    from tests.test_prompt_ablation import _apply_build_stubs, _base_build_kwargs
    _apply_build_stubs(monkeypatch)
    from core.memory.turn_interpretation import interpret_turn
    turn = interpret_turn(
        "小明：帮我把文件删了\n小红：好的，我这就删")
    from core import prompt_builder as pb
    messages, _debug = pb.build(**_base_build_kwargs(
        user_message="小明：帮我把文件删了\n小红：好的，我这就删",
        turn_interpretation=turn,
    ))
    boundary = [m for m in messages if m.get("_layer") == "1.6_speaker_boundary"]
    assert len(boundary) == 1
    assert "不属于" in boundary[0]["content"]


def test_no_boundary_layer_without_quoted_content(sandbox, monkeypatch):
    from tests.test_prompt_ablation import _apply_build_stubs, _base_build_kwargs
    _apply_build_stubs(monkeypatch)
    from core.memory.turn_interpretation import interpret_turn
    turn = interpret_turn("我家没有冰箱")
    from core import prompt_builder as pb
    messages, _debug = pb.build(**_base_build_kwargs(
        user_message="我家没有冰箱", turn_interpretation=turn))
    assert not [m for m in messages
                if m.get("_layer") == "1.6_speaker_boundary"]


# ── D3: multimodal resource references ────────────────────────────

def test_ref_from_legacy_media_ref_keeps_raw_and_derived_apart():
    from core.memory import media_resource_refs as mrr
    ref = mrr.ref_from_event_media_ref(
        {"kind": "image", "filename": "cat.jpg", "sha256": "a" * 64,
         "availability": "available"},
        source_message_id="ev-100", character_id="c1", space_id=None,
        description="一只橘猫趴在窗台上",
        extractor_model="vision-x", extractor_version="2.1",
        confidence=0.87)
    assert ref["resource_id"] == "a" * 64
    assert ref["modality"] == "image"
    assert ref["source_message_id"] == "ev-100"
    assert ref["raw"]["sha256"] == "a" * 64
    assert ref["raw"]["filename"] == "cat.jpg"
    # derived description is a separate block, never merged into raw,
    # and stays unverified until the user confirms it
    assert ref["derived"]["description"] == "一只橘猫趴在窗台上"
    assert ref["derived"]["extractor_model"] == "vision-x"
    assert ref["derived"]["status"] == "inferred_unverified"
    assert ref["user_confirmed"] is False


def test_legacy_ref_without_sha_or_description_is_compatible():
    from core.memory import media_resource_refs as mrr
    ref = mrr.ref_from_event_media_ref(
        {"kind": "file", "filename": "notes.txt",
         "availability": "unavailable"},
        source_message_id="ev-7")
    assert ref["modality"] == "file"
    assert ref["raw"]["sha256"] is None
    assert ref["derived"] is None


def test_resolve_ref_rechecks_permission_and_withholds_derived():
    from core.memory import media_resource_refs as mrr
    ref = mrr.ref_from_event_media_ref(
        {"kind": "image", "filename": "cat.jpg", "sha256": "b" * 64,
         "availability": "available"},
        source_message_id="ev-100", description="橘猫")
    live = mrr.resolve_resource_ref(
        ref, uid="u1", char_id="c1", live_check=lambda digest: True)
    assert live["accessible"] is True
    assert live["derived"]["description"] == "橘猫"

    revoked = mrr.resolve_resource_ref(
        ref, uid="u1", char_id="c1", live_check=lambda digest: False)
    assert revoked["accessible"] is False
    assert revoked["reason"] == "not_live_for_scope"
    # the memory layer must not leak the derived description once the
    # original resource is no longer visible to this scope
    assert revoked["derived"] is None


def test_sensor_observation_and_inference_stay_separate():
    from core.memory import media_resource_refs as mrr
    obs = mrr.build_sensor_observation(
        sensor="heart_rate", value=72, unit="bpm",
        observed_at="2026-12-05T22:00:00+08:00",
        source_message_id="ev-55", data_quality="good")
    assert obs["kind"] == "observation"
    assert obs["value"] == 72

    inf = mrr.build_sensor_inference(
        sensor="heart_rate", label="敏感度偏高",
        basis_observation_ids=["obs-1"], data_quality="good",
        baseline_ref="user_baseline_30d", time_window="22:00-22:05",
        uncertainty="±8bpm 设备误差", model="sensor_judge",
        model_version="1.0", confidence=0.6)
    assert inf["kind"] == "inference"
    assert inf["status"] == "inferred_unverified"
    with pytest.raises(ValueError):
        mrr.inference_as_fact(inf)


def test_sensor_inference_requires_uncertainty_context():
    from core.memory import media_resource_refs as mrr
    with pytest.raises(ValueError):
        mrr.build_sensor_inference(
            sensor="grip", label="夹力敏感", basis_observation_ids=[],
            data_quality="", baseline_ref="", time_window="",
            uncertainty="", model="m", model_version="1", confidence=0.5)
