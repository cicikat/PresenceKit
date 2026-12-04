from __future__ import annotations
import logging
from typing import Any
from core.prompt_language import text as _pt
logger = logging.getLogger(__name__)
_GENERIC_SCENARIO_RECOVERY_AFTER_STALL_TURNS = 2
def _format_relation(rel: dict[str, Any]) -> str:
    if not rel:
        return ""
    parts: list[str] = []
    if affection := rel.get("affection"):
        parts.append((_pt('好感度=') + f'{affection}'))
    if priority := rel.get("priority"):
        parts.append((_pt('关系优先级=') + f'{priority}'))
    if note := rel.get("note"):
        parts.append(str(note))
    return "；".join(parts)


def _format_scene_anchors(local_state: dict[str, Any]) -> str:
    parts: list[str] = []
    if scene := local_state.get("scene_state"):
        parts.append((_pt('当前场景：') + f'{scene}'))
    anchors = local_state.get("symbolic_anchors") or []
    if anchors:
        parts.append((_pt('象征锚点：') + f"{', '.join((str(a) for a in anchors))}"))
    return "；".join(parts)


def _format_character_dream_behavior(character: Any, dream_mode: str) -> str:
    """Return optional per-character Dream direction from ``presence_ext``.

    The shared Dream layers own rendering/isolation/protocol only. Personality
    policy belongs to the authored character card and can provide a common
    anchor plus one directive for the active mode. Malformed values are ignored
    so legacy and plain-text cards retain their existing behavior.
    """
    try:
        ext = getattr(character, "presence_ext", {}) or {}
        behavior = ext.get("dream_behavior") if isinstance(ext, dict) else None
        if not isinstance(behavior, dict):
            return ""
        parts: list[str] = []
        identity_anchor = behavior.get("identity_anchor")
        if isinstance(identity_anchor, str) and identity_anchor.strip():
            parts.append((_pt('角色卡梦境人格锚点：\n') + f'{identity_anchor.strip()}'))
        mode_key = "scenario_directive" if dream_mode == "scenario" else "sandbox_directive"
        mode_directive = behavior.get(mode_key)
        if isinstance(mode_directive, str) and mode_directive.strip():
            label = _pt('剧本模式') if dream_mode == "scenario" else _pt('自由梦境模式')
            parts.append((_pt('角色卡') + f'{label}' + _pt('指令：\n') + f'{mode_directive.strip()}'))
        return "\n\n".join(parts)
    except Exception:
        return ""


def _scenario_projection_metadata(
    scenario_core: dict[str, Any] | None,
    injection_mode: str,
) -> dict[str, Any]:
    if not isinstance(scenario_core, dict):
        return {}
    try:
        from core.dream.scenario_projection import scenario_projection_metadata

        return scenario_projection_metadata(scenario_core, injection_mode=injection_mode)
    except Exception:
        return {}


def _format_scenario_layer(
    scenario_core: dict[str, Any], *, injection_mode: str = "strict_stage"
) -> str:
    """
    Render the current scenario stage as a DS prompt block.

    Injects current-stage content plus actor-private truths with only the current
    stage's disclosure policy.  Future stage content and future disclosure rules
    remain unavailable to the model.

    Never injects: subsequent stages, stage-exit judgment, or auto-advance logic.
    Returns '' on any error (fail-closed).
    """
    if injection_mode == "full_script":
        try:
            from core.dream.scenario_loader import load_script
            from core.dream.scenario_projection import render_full_script

            script_id = str(scenario_core.get("script_id") or "")
            current_stage_id = str(scenario_core.get("current_stage_id") or "")
            if not script_id or not current_stage_id:
                return ""
            return render_full_script(load_script(script_id), current_stage_id)
        except Exception as exc:
            logger.warning("[dream_prompt] full scenario projection failed: %s", exc)
            return ""

    try:
        from core.dream.scenario_loader import load_script, get_stage
        script_id = scenario_core.get("script_id", "")
        stage_id = scenario_core.get("current_stage_id", "")
        if not script_id or not stage_id:
            return ""
        script = load_script(script_id)
        stage = get_stage(script, stage_id)
        if not stage:
            logger.warning("[dream_prompt] DS stage %r not found in script %r", stage_id, script_id)
            return ""
        parts: list[str] = [_pt('【本轮必须遵循】')]
        if scenario_core.get("ending_state") == "completed":
            parts.append(_pt('【剧本状态：所有阶段已完成 — Scenario Completed】'))
        parts.append((_pt('剧本：') + f"{script.get('title', script_id)}"))
        parts.append((_pt('当前阶段：') + f"{stage.get('name', stage_id)}"))
        if task := stage.get("dramatic_task", "").strip():
            parts.append((_pt('戏剧任务：\n') + f'{task}'))
        if pressure := stage.get("entry_pressure", "").strip():
            parts.append((_pt('入场压力：\n') + f'{pressure}'))
        parts.append(
            _pt('【本轮行动契约】\n保持当前阶段赋予角色的公开立场。不要把内在关心自动写成退让、放弃目标或解除限制。\n除非这一轮自然处于观察或停顿节点，否则回复必须包含至少一个会改变现场状态、信息、距离、资源或选择空间的具体角色行动；只有口头威胁、重复警告或气氛描写不算行动推进。\n行动不得越过本阶段的禁止事项，也不得替用户决定动作、感受或台词。')
        )

        private_truths = script.get("private_truths") or []
        for private_truth in private_truths:
            if not isinstance(private_truth, dict):
                continue
            truth = str(private_truth.get("truth") or "").strip()
            if not truth:
                continue
            disclosure = private_truth.get("disclosure") or {}
            rule = disclosure.get(stage_id) if isinstance(disclosure, dict) else None
            rule = rule if isinstance(rule, dict) else {}
            policy = rule.get("policy", "hidden")
            truth_parts = [
                _pt('【角色私下知道的真相】'),
                truth,
                _pt('这是你从本阶段开始前就知道的事实，不要把自己演成对此失忆或刚刚才发现。'),
                _pt('【当前阶段披露权限】'),
            ]
            if policy == "hint_only":
                truth_parts.append(_pt('只可通过下列线索含蓄表现；不得直接说出、确认或解释完整真相。'))
                hints = [
                    str(hint).strip()
                    for hint in (rule.get("allowed_hints") or [])
                    if str(hint).strip()
                ]
                if hints:
                    truth_parts.append(_pt('允许的线索：\n') + "\n".join(f"· {hint}" for hint in hints))
                else:
                    truth_parts.append(_pt('本阶段没有指定可用线索，按 hidden 处理，不主动暗示真相。'))
            elif policy == "reveal_allowed":
                truth_parts.append(_pt('本阶段允许在叙事自然到达时揭露真相，但不要为了说明设定而生硬抢跑。'))
            elif policy == "reveal_required":
                truth_parts.append(_pt('本阶段必须让真相在剧情中落地；通过角色行动或台词自然完成揭露。'))
            else:
                truth_parts.append(_pt('本阶段必须隐藏真相：你仍按知情者行动，但不得直接说出、确认或主动暗示。'))
            parts.append("\n".join(truth_parts))
        not_yet = stage.get("not_yet_allowed") or []
        if not_yet:
            parts.append(_pt('本阶段不允许：\n') + "\n".join(f"· {item}" for item in not_yet))

        # A blocked event is a one-turn recovery cue.  It is populated only
        # after whitelist normalization in dream_pipeline, so authored stage
        # text and the bounded blocked item are the only inputs here.
        blocked_events = [
            str(item).strip()
            for item in (scenario_core.get("last_blocked_events") or [])
            if str(item).strip()
        ]
        if scenario_core.get("recovery_pending") and blocked_events:
            task = str(stage.get("dramatic_task") or "").strip()
            recovery_parts = [
                _pt('【接住刚才的意图】'),
                _pt('先承接用户刚才想做的事，不指责、不打断沉浸感。'),
                _pt('本轮不要执行下面尚未允许的事项：\n')
                + "\n".join(f"· {item}" for item in blocked_events),
                _pt('用环境变化、角色动作、信息缺口或局部压力，把注意力自然带回当前戏剧任务。'),
            ]
            if task:
                recovery_parts.append((_pt('当前戏剧任务：\n') + f'{task}'))
            recovery_parts += [
                _pt('不要透露后续阶段，不要替用户决定动作或台词，也不要向用户解释这段提示。'),
            ]
            parts.append("\n".join(recovery_parts))

        # Drift pressure is based on consecutive stalled turns, not total
        # turns.  Only the current stage's pressure can be injected.
        dp = stage.get("drift_pressure")
        stall_turns = int(scenario_core.get("stall_turns", 0) or 0)
        if dp and isinstance(dp, dict):
            after_turns = dp.get("after_turns")
            instruction = (dp.get("instruction") or "").strip()
            if isinstance(after_turns, int) and instruction and stall_turns >= after_turns:
                parts.append((_pt('漂移压力 / Drift Pressure\n') + f'{instruction}'))
        elif stall_turns >= _GENERIC_SCENARIO_RECOVERY_AFTER_STALL_TURNS:
            task = str(stage.get("dramatic_task") or "").strip()
            if task:
                parts.append(
                    (_pt('轻量拉回\n当前阶段出现停滞。保持自然叙事，把注意力带回当前戏剧任务；不要创造剧本外事实，也不要透露后续阶段。\n') + f'{task}')
                )
        target = stage.get("arc")
        if scenario_core.get("_arc_mode") == "arc" and target:
            current = scenario_core.get("_tension_bucket", "low")
            rank = {"low": 0, "rising": 1, "high": 2, "critical": 3}
            if rank.get(current, 0) < rank.get(target, 0):
                parts.append(_pt('张力导演：收紧节奏，推进冲突或靠近。'))
            elif rank.get(current, 0) > rank.get(target, 0):
                parts.append(_pt('张力导演：放缓，给彼此喘息，退半步。'))
        # Hidden turn note: v2 uses short IDs only. The system strips this
        # note before the user sees the reply; legacy parsers remain compatible.
        exit_signs = [
            str(item).strip()
            for item in (stage.get("exit_signs") or [])
            if isinstance(item, str) and item.strip()
        ]
        blocked_items = [
            str(item).strip()
            for item in (stage.get("not_yet_allowed") or [])
            if isinstance(item, str) and item.strip()
        ]
        protocol_lines: list[str] = [
            "---",
            _pt('写完这一轮的自然回复后，再在末尾留一段给系统看的短 ID 备注。不要向用户解释这段备注：'),
            '<scenario_control>{"hit":["E1"],"blocked":[]}</scenario_control>',
            _pt('只使用当前阶段列出的 E* / B* 短 ID；不要提交 stage_id 或 next_stage。'),
            _pt('hit 是必填数组：本轮没有完成信号就写 []；blocked 可省略，或写本轮实际触及的 B*。'),
        ]
        if exit_signs:
            protocol_lines += [
                "",
                _pt('当前阶段完成信号（只回传实际完成的 E*）：'),
                "\n".join(f"  E{index} — {item}" for index, item in enumerate(exit_signs, 1)),
            ]
        else:
            protocol_lines.append(_pt('本阶段没有完成信号，hit 始终写 []。'))
        if blocked_items:
            protocol_lines += [
                "",
                _pt('当前阶段禁止事项（只回传本轮实际触及的 B*）：'),
                "\n".join(f"  B{index} — {item}" for index, item in enumerate(blocked_items, 1)),
            ]
        protocol_lines += [
            "",
            _pt('只写短 ID，不要照抄长文本；阶段切换由系统确定性判断。'),
        ]
        parts.append("\n".join(protocol_lines))
        return "\n\n".join(parts)
    except Exception as exc:
        logger.warning("[dream_prompt] _format_scenario_layer error: %s", exc)
        return ""


def _format_mirror_layer(mirror_core: dict[str, Any]) -> str:
    """Render mirror_core as a DM prompt block.

    Contract:
      - No float values emitted.
      - No exact numeric percentages.
      - No uid, timestamp, weight, baseline, update_source.
      - No psychological diagnosis.
      - No "你潜意识里..." / "用户心理" language.
      - Returns '' on any error (fail-closed).
    """
    try:
        buckets = mirror_core.get("snapshot_buckets") or {}
        hints = mirror_core.get("symbolic_hints") or []

        if not buckets:
            return ""

        _BUCKET_LABELS: dict[str, str] = {
            "low": _pt('低'),
            "medium": _pt('中'),
            "high": _pt('高'),
            "unknown": _pt('未知'),
        }
        _PRESENCE_LABELS: dict[str, str] = {
            "none": _pt('无'),
            "light": _pt('淡'),
            "present": _pt('有'),
        }

        lines: list[str] = [
            _pt('这是梦境的隐喻材料，不是诊断结论。'),
            _pt('请把这些倾向转化为环境、距离、重复意象、靠近/退后节奏。'),
            _pt('不要直接分析用户心理。不要明说数值。'),
            "",
            _pt('当前倾向：'),
        ]

        _BUCKET_NAMES: list[tuple[str, str]] = [
            ("sensitivity_bucket", _pt('感知敏锐度')),
            ("closeness_need_bucket", _pt('靠近需求')),
            ("embodied_ease_bucket", _pt('身体放松度')),
        ]
        for key, label in _BUCKET_NAMES:
            val = buckets.get(key, "unknown")
            lines.append(f"  {label}：{_BUCKET_LABELS.get(val, val)}")

        presence = buckets.get("association_presence", "")
        if presence in _PRESENCE_LABELS:
            lines.append((_pt('  重复意象倾向：') + f'{_PRESENCE_LABELS[presence]}'))

        if hints:
            lines.append("")
            for hint in hints:
                lines.append(f"· {hint}")

        return "\n".join(lines)
    except Exception:
        return ""
