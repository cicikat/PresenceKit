"""
Dream prompt assembler — D0-D10 explicit layer stack.

Completely independent from core/prompt_builder.py (no anti-话剧化 sanitizer).

Layer order (D0-D8 → system content; D9 → history messages; D10 → user msg):
  D0  jailbreak        独立破限源（不走现实 author_note 路）
  D1  identity_core    角色身份核心（LOCKED，永远在 D2 之上）
  D2  world_ruleset    今晚梦的规则（从世界包加载；从属于角色）
  D3  dream_mes_example 梦境示例对话（从世界包加载，独立于现实角色卡）
  D4  frozen_reality   入梦前背景快照（memory_access 控制内容，只读）
  D5  body_projection  她的身体感知（dream_pipeline 注入，角色读投影文字）
  D6  scene_anchors    场景与象征锚点（dream-local）
  D7  dream_tension    角色情绪张力（body_projection 耦合输出，dream-local）
  D8  dream_director   可消融的梦境渲染/导演注记
  DX  exit_protocol    不可消融的硬/软退出机器协议
  D9  dream_history    梦境历史消息（as messages，不过现实 sanitizer）
  D10 user_message     当前用户消息

★ 梦境输出人称（单侧契约）：角色自称「我」；用户一律称「你」；只演角色自己这一轮，不替用户配台词、不用「她」。
★ D2/D3 从 world_loader 加载，世界在入梦时从 dream_state.frozen_world 读取并冻结。
★ D9 绝不过现实 sanitizer；全程无 retrieve / 无 mood_state / 无 author_note_extra。
"""


from core.prompt_language import text as _pt


import logging


from dataclasses import dataclass, field


from typing import Any


logger = logging.getLogger(__name__)
from dataclasses import dataclass, field
from core.dream.dream_prompt_context import (
    _collect_scene_tags, _should_inject_hidden_state_snapshot,
    _format_hidden_state_snapshot, _format_snapshot,
)
from core.dream.dream_prompt_layers import (
    _LayerRec, _est_tokens, _log_dream_prompt_stats,
    _D1_LUCID_AWARENESS, _D1_NON_LUCID_AWARENESS,
    _D8_DREAM_DIRECTOR, _D8_DREAM_DIRECTOR_NON_LUCID, _DX_EXIT_PROTOCOL,
)
from core.dream.dream_prompt_scene import (
    _format_relation, _format_scene_anchors, _format_character_dream_behavior,
    _scenario_projection_metadata, _format_scenario_layer, _format_mirror_layer,
)


_dream_token_logger = logging.getLogger("dream_prompt.token")


_HIDDEN_STATE_TRIGGER_TAGS: frozenset[str] = frozenset({"body_intimate", "physical_closeness"})


_GENERIC_SCENARIO_RECOVERY_AFTER_STALL_TURNS = 2


_TOK_RATIO = 4  # chars per token heuristic for Chinese/mixed text


def _format_user_clause(user_name: str) -> str:
    """人称契约句里"谁是你"的分句。user_name 为空时用不含具体名字的写法。"""
    if user_name:
        return (_pt('梦里与你同在的人是') + f'{user_name}' + '，')
    return _pt('梦里与你同在的用户，')








def build_dream_prompt(
    character: Any,
    user_id: str,
    user_message: str,
    context_snapshot: dict[str, Any],
    dream_history: list[dict[str, Any]],
    local_state: dict[str, Any],
    lore_entries: list[str] | None = None,
    jailbreak_text: str = "",
    jailbreak_preset_name: str = "default",
    jailbreak_preset_status: str = "",
    body_projection_text: str = "",
    yexuan_tension: float = 0.0,
    world_id: str = "reality_derived",
    lucid_mode: str = "lucid_shared",
    lore_meta: list[dict[str, Any]] | None = None,
    debug: bool = False,
    dream_mode: str = "sandbox",
    scenario_core: dict[str, Any] | None = None,
    mirror_core: dict[str, Any] | None = None,
    _capture_hook: "Any | None" = None,
    dream_turn: int = 0,
    reality_context_full_turns: int = 3,
    dream_domain: str = "solo",
    dg_layer_text: str | None = None,
    shared_transcript_block: str | None = None,
    scenario_injection_mode: str = "strict_stage",
) -> list[dict[str, str]]:
    """
    Assemble the complete dream prompt as a D0-D10 layer stack.

    Never imports or calls core/prompt_builder.py or its sanitizer.
    Returns a list of {role, content} dicts (OpenAI messages format).

    world_id: frozen at dream entry from dream_state.frozen_world.
    D2/D3 are loaded from the world package data files.

    梦境输出人称（单侧契约）：角色自称「我」；用户一律称「你」；只演角色自己这一轮，不替用户配台词、不用「她」。
    char_name/pronoun 从 character 对象推导；user_name 从 config.yaml user.display_name 读取。

    lore_meta: optional per-entry metadata from lore engine
               [{keywords, insertion_order, ...}, ...] — purely for observability logging.
    debug: if True, forces dream_prompt.token log to be emitted at INFO even if logger is
           otherwise filtered; also logs the final assembled system message.
    """
    from core.dream.world_loader import load_world
    world = load_world(world_id)

    char_name: str = getattr(character, "name", None) or _pt('(角色未加载)')
    _char_gender_raw = getattr(character, "gender", None)
    _char_gender: str = _char_gender_raw if isinstance(_char_gender_raw, str) else "neutral"
    from core.character_name_provider import _PRONOUN_MAP as _PM
    char_pronoun: str = _PM.get(_char_gender, "ta")
    from core.config_loader import get_user_display_name
    user_name: str = get_user_display_name()
    system_layers: list[str] = []
    _records: list[_LayerRec] = []

    # ── D0: jailbreak ────────────────────────────────────────────────────────
    _d0_note = f"preset={jailbreak_preset_name}"
    if jailbreak_text:
        _d0 = (_pt('# D0·破限 ─ ') + f'{char_name}' + _pt('的自由边界\n') + f'{jailbreak_text}')
        system_layers.append(_d0)
        _d0_flags = [jailbreak_preset_status.upper()] if jailbreak_preset_status else []
        _records.append(_LayerRec("D0_jailbreak", len(_d0), _est_tokens(_d0), flags=_d0_flags, note=_d0_note, content=_d0))
    else:
        _records.append(_LayerRec("D0_jailbreak", flags=["DISABLED"], note=_d0_note))

    # ── D1 / D1S: identity core (FIXED — always above D2) ───────────────────
    _scenario_profile = dream_mode == "scenario" and dream_domain != "group"
    if _scenario_profile:
        from core.dream.scenario_profile import scenario_identity_projection
        d1_parts = [(_pt('# D1S·剧本身份投影 ─ ') + f'{char_name}' + _pt('（固定）'))]
        identity_projection = scenario_identity_projection(character)
        if identity_projection:
            d1_parts.append(identity_projection)
    else:
        d1_parts = [(_pt('# D1·身份核心 ─ ') + f'{char_name}' + _pt('（固定）'))]
        for label, field_name in (
            (_pt('角色卡核心规则'), "system_prompt"),
            (_pt('角色设定'), "description"),
            (_pt('性格'), "personality"),
        ):
            value = getattr(character, field_name, "") or ""
            if isinstance(value, list):
                value = "".join(str(item) for item in value)
            if isinstance(value, str) and value.strip():
                d1_parts.append(f"{label}：\n{value.strip()}")
    _d1_awareness = _D1_NON_LUCID_AWARENESS if lucid_mode == "non_lucid" else _D1_LUCID_AWARENESS
    d1_parts.append(_pt(_d1_awareness).format(
        name=char_name, pronoun=char_pronoun, user_clause=_format_user_clause(user_name),
    ))
    if dream_mode == "scenario":
        d1_parts.append(
            _pt('剧本模式身份边界：保留核心人格与表达连续性，但当前剧本角色的公开立场、目标和可见行动以 DS 当前阶段为准。内在关心、依恋或犹豫可以存在，不能自动改写成放弃立场、解除限制或跳过剧情后果；只有当前阶段或用户的明确退出请求允许时才改变。')
        )
    _dream_behavior = _format_character_dream_behavior(character, dream_mode)
    if _dream_behavior:
        d1_parts.append(_dream_behavior)
    _d1 = "\n\n".join(d1_parts)
    system_layers.append(_d1)
    _records.append(_LayerRec(
        "D1_identity_core", len(_d1), _est_tokens(_d1),
        note="scenario_profile" if _scenario_profile else "", content=_d1,
    ))

    # ── DG: group in-scene presence (group domain only) ──────────────────────
    # Extends the D1 single-side pronoun contract to a multi-character scene:
    # "only perform your own turn, don't ventriloquize other characters or the
    # user" (Brief 100 §2). Placed right after D1 — like D1, this is an
    # identity/behavior constraint, not a world-layer concern, so it stays
    # above D2 in precedence. Hard-disabled outside dream_domain="group"
    # (scenario-style guard, mirrors the D4.5/D5/DS/DM pattern below).
    if dream_domain == "group" and dg_layer_text:
        _dg = (_pt('# DG·梦内在场感\n') + f'{dg_layer_text}')
        system_layers.append(_dg)
        _records.append(_LayerRec("DG_group_presence", len(_dg), _est_tokens(_dg), content=_dg))
    else:
        _dg_note = "no_text" if dream_domain == "group" else "solo_domain"
        _records.append(_LayerRec("DG_group_presence", flags=["DISABLED"], note=_dg_note))

    # ── D2: world_ruleset (loaded from world package, subordinate to D1) ─────
    if world.ruleset and not _scenario_profile:
        _d2 = (_pt('# D2·今晚梦的世界规则\n') + f'{world.ruleset}')
        system_layers.append(_d2)
        _records.append(_LayerRec("D2_world_ruleset", len(_d2), _est_tokens(_d2), content=_d2))
    else:
        _records.append(_LayerRec(
            "D2_world_ruleset", flags=["DISABLED"],
            note="scenario_profile" if _scenario_profile else "",
        ))

    # ── D3: dream_mes_example (loaded from world package) ────────────────────
    _mes_from_fallback = not bool(world.mes_example)
    example = world.mes_example or _get_dream_mes_example(char_name)
    if example and not _scenario_profile:
        _d3 = (_pt('# D3·梦境示例对话\n') + f'{example}')
        system_layers.append(_d3)
        _d3_flags = ["FALLBACK"] if _mes_from_fallback else []
        _records.append(_LayerRec("D3_mes_example", len(_d3), _est_tokens(_d3), _d3_flags, content=_d3))
    else:
        _records.append(_LayerRec(
            "D3_mes_example", flags=["DISABLED"],
            note="scenario_profile" if _scenario_profile else "",
        ))

    # ── D4: frozen_reality (memory_access controlled) ────────────────────────
    # Scenario is a scripted-story space: the current stage is its only
    # context contract.  Do not even format the frozen snapshot here; this
    # keeps recent reality, profile impressions, episodic/mid-term material,
    # relationship state, and entry reasons out of the LLM messages by
    # construction rather than relying on an inspector/UI filter.
    snapshot_block = ""
    if dream_mode != "scenario":
        snapshot_block = _format_snapshot(
            context_snapshot,
            dream_turn=dream_turn,
            reality_context_full_turns=reality_context_full_turns,
        )
    if snapshot_block:
        _d4 = (_pt('# D4·入梦前背景（冻结快照，只读）\n') + f'{snapshot_block}')
        system_layers.append(_d4)
        _records.append(_LayerRec("D4_frozen_reality", len(_d4), _est_tokens(_d4), content=_d4))
    else:
        _d4_note = "scenario_profile" if _scenario_profile else ""
        _records.append(_LayerRec("D4_frozen_reality", flags=["DISABLED"], note=_d4_note))

    # ── D4.5: user_hidden_state_snapshot (tag-gated, read-only, Phase 4) ────────
    # Injected only when body_intimate / physical_closeness tag is detected in scene.
    # Priority: lower than D4_frozen_reality; prune D4.5 before D4 if budget exceeded.
    # Dream NEVER writes back — DREAM_DIRECT_WRITABLE = frozenset().
    # Scenario mode is a scripted-story space: never reads User Hidden State.
    # Brief 100 §0: group dreams (dream_domain="group") hard-disable D4.5
    # unconditionally — scenario-style guard, not merely a tag-gate miss.
    _d45_injected = False
    if dream_mode != "scenario" and dream_domain != "group":
        try:
            _hs_data = context_snapshot.get("user_hidden_state_snapshot", {})
            if _should_inject_hidden_state_snapshot(local_state, context_snapshot):
                _d45_text = _format_hidden_state_snapshot(_hs_data)
                if _d45_text:
                    _d45 = (_pt('# D4.5·用户隐性状态（只读快照）\n') + f'{_d45_text}')
                    system_layers.append(_d45)
                    _records.append(_LayerRec("D4.5_hidden_state", len(_d45), _est_tokens(_d45), content=_d45))
                    _d45_injected = True
        except Exception as _d45_exc:
            logger.warning("[dream_prompt] D4.5 hidden_state_snapshot failed: %s", _d45_exc)
    if not _d45_injected:
        if dream_domain == "group":
            _d45_note = "group_domain"
        elif dream_mode == "scenario":
            _d45_note = "scenario_profile"
        else:
            _d45_note = ""
        _records.append(_LayerRec("D4.5_hidden_state", flags=["DISABLED"], note=_d45_note))

    # ── D5: body_projection (injected by pipeline, 角色读投影文字) ───────────
    # Scenario mode is a scripted-story space: body/intimate expression is driven by
    # script stage text and narrative, not the general Dream body_state system.
    # D5 is always skipped for scenario to prevent style/mode boundary pollution.
    _d5_injected = False
    if body_projection_text and dream_mode != "scenario":
        _d5 = (_pt('# D5·她的身体感知\n') + f'{body_projection_text}')
        system_layers.append(_d5)
        _records.append(_LayerRec("D5_body_projection", len(_d5), _est_tokens(_d5), content=_d5))
        _d5_injected = True
    if not _d5_injected:
        _d5_note = "scenario_profile" if _scenario_profile else ""
        _records.append(_LayerRec("D5_body_projection", flags=["DISABLED"], note=_d5_note))

    # ── D6: scene_anchors ────────────────────────────────────────────────────
    scene_block = _format_scene_anchors(local_state)
    if scene_block and not _scenario_profile:
        _d6 = (_pt('# D6·场景锚点\n') + f'{scene_block}')
        system_layers.append(_d6)
        _records.append(_LayerRec("D6_scene_anchors", len(_d6), _est_tokens(_d6), content=_d6))
    else:
        _records.append(_LayerRec(
            "D6_scene_anchors", flags=["DISABLED"],
            note="scenario_profile" if _scenario_profile else "",
        ))

    # ── D7: dream_tension ────────────────────────────────────────────────────
    if yexuan_tension > 0.05 and not _scenario_profile:
        _d7_bucket = _bucket_tension(yexuan_tension)
        _d7 = (
            ('# D7·' + f'{char_name}' + _pt('情绪张力\n当前情绪张力水位：') + f'{_d7_bucket}' + _pt('\n（这是梦内累积的情绪紧绷程度，影响') + f'{char_name}' + _pt('的表达方式和反应灵敏度。）'))
        )
        system_layers.append(_d7)
        _records.append(_LayerRec("D7_dream_tension", len(_d7), _est_tokens(_d7), content=_d7))
    else:
        _records.append(_LayerRec(
            "D7_dream_tension", flags=["DISABLED"],
            note="scenario_profile" if _scenario_profile else "",
        ))

    # ── D8: dream_director ───────────────────────────────────────────────────
    if _scenario_profile:
        from core.dream.scenario_profile import SCENARIO_DIRECTOR
        _d8 = _pt('# D8S·剧本导演注记\n') + _pt(SCENARIO_DIRECTOR).format(name=char_name)
    else:
        _d8_raw = _D8_DREAM_DIRECTOR_NON_LUCID if lucid_mode == "non_lucid" else _D8_DREAM_DIRECTOR
        _d8 = _pt('# D8·梦境导演注记\n') + _pt(_d8_raw).format(name=char_name)
    system_layers.append(_d8)
    _records.append(_LayerRec(
        "D8_dream_director", len(_d8), _est_tokens(_d8),
        note="scenario_profile" if _scenario_profile else "", content=_d8,
    ))

    # Keep exit safety test-independent: D8 may be ablated, DX may not.
    _dx = _pt('# DX·梦境退出协议\n') + _pt(_DX_EXIT_PROTOCOL).format(name=char_name)
    system_layers.append(_dx)
    _records.append(_LayerRec("DX_exit_protocol", len(_dx), _est_tokens(_dx), content=_dx))

    # ── DS: scenario layer (only when dream_mode == "scenario") ─────────────
    # Injects: script title, current stage name, dramatic_task, entry_pressure,
    #          not_yet_allowed.
    # Never injects: subsequent stages, exit_signs, soft-gate logic.
    _ds_injected = False
    _scenario_observation: dict[str, Any] | None = None
    if dream_mode == "scenario" and scenario_core and dream_domain != "group":
        try:
            _ds_text = _format_scenario_layer(scenario_core, injection_mode=scenario_injection_mode)
            if _ds_text:
                _ds = (_pt('# DS·剧本当前阶段\n') + f'{_ds_text}')
                system_layers.append(_ds)
                _records.append(_LayerRec("DS_scenario", len(_ds), _est_tokens(_ds), content=_ds))
                _ds_injected = True
                _scenario_observation = {
                    "current_stage_id": scenario_core.get("current_stage_id"),
                    "injection_mode": scenario_injection_mode if scenario_injection_mode in {"strict_stage", "full_script"} else "strict_stage",
                    "stall_turns": int(scenario_core.get("stall_turns", 0) or 0),
                    "recovery_injected": _pt('【接住刚才的意图】') in _ds_text,
                    "drift_pressure_injected": _pt('漂移压力 / Drift Pressure') in _ds_text,
                    "generic_recovery_injected": _pt('轻量拉回') in _ds_text,
                }
        except Exception as _ds_exc:
            logger.warning("[dream_prompt] DS scenario layer failed: %s", _ds_exc)
    if not _ds_injected:
        _ds_note = "non-scenario" if dream_mode != "scenario" else "no_core"
        _records.append(_LayerRec("DS_scenario", flags=["DISABLED"], note=_ds_note))

    # ── DM: mirror context layer (only when dream_mode == "mirror") ───────────
    # Injects: coarse bucket labels + lightweight symbolic hints.
    # Never injects: float values, percentages, uid, timestamps, weights.
    # Never injects: psychological diagnosis or direct user-psychology analysis.
    _dm_injected = False
    if dream_mode == "mirror" and mirror_core and dream_domain != "group":
        try:
            _dm_text = _format_mirror_layer(mirror_core)
            if _dm_text:
                _dm = (_pt('# DM·Mirror 梦境倾向材料\n') + f'{_dm_text}')
                system_layers.append(_dm)
                _records.append(_LayerRec("DM_mirror", len(_dm), _est_tokens(_dm), content=_dm))
                _dm_injected = True
        except Exception as _dm_exc:
            logger.warning("[dream_prompt] DM mirror layer failed: %s", _dm_exc)
    if not _dm_injected:
        _dm_note = "scenario_profile" if _scenario_profile else ("non-mirror" if dream_mode != "mirror" else "no_core")
        _records.append(_LayerRec("DM_mirror", flags=["DISABLED"], note=_dm_note))

    # ── Dream lorebook (injected between D4 and D5 conceptually) ─────────────
    if lore_entries and not _scenario_profile:
        _dlore = _pt('# 梦境世界书\n') + "\n---\n".join(lore_entries)
        system_layers.append(_dlore)
        _lore_note = f"{len(lore_entries)} entries"
        _records.append(_LayerRec("D_lorebook", len(_dlore), _est_tokens(_dlore), note=_lore_note, content=_dlore))
    else:
        _records.append(_LayerRec(
            "D_lorebook", flags=["DISABLED"],
            note="scenario_profile" if _scenario_profile else "",
        ))

    # ── D9 (group domain only): shared transcript folded into system ─────────
    # Group dream's D9 is a single speaker-prefixed text block (rendered by the
    # caller from the shared transcript), not per-turn user/assistant messages
    # — multiple different characters' lines can't be represented as OpenAI
    # chat roles for one character's own generation call. Never passes through
    # the reality sanitizer (Brief 100 §2 D9).
    if dream_domain == "group" and shared_transcript_block is not None:
        _d9g = (_pt('# D9·梦内共享对话（') + f'{char_name}' + _pt('视角，speaker 前缀，不过现实 sanitizer）\n') + f'{shared_transcript_block}')
        system_layers.append(_d9g)
        _records.append(_LayerRec("D9_dream_history", len(_d9g), _est_tokens(_d9g), note="group_shared_transcript", content=_d9g))

    # ── Dream layer ablation: filter assembled injection only ────────────────
    # All loaders/state calculations above still run. D8 (rendering + hard exit)
    # and D10 (current user message) are protected by dream_prompt_ablation.
    from core.dream.dream_prompt_ablation import get_state as _dream_ablation_state
    _ablated_layers = set(_dream_ablation_state()["disabled_layers"])
    _ablated_system_contents = {
        rec.content for rec in _records
        if rec.label in _ablated_layers and rec.content
    }
    if _ablated_system_contents:
        system_layers = [layer for layer in system_layers if layer not in _ablated_system_contents]

    system_content = "\n\n".join(layer for layer in system_layers if layer.strip())
    messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]

    # ── D9: dream_history (as messages, no sanitizer; solo domain only) ──────
    if dream_domain != "group":
        _d9_chars = 0
        _d9_parts: list[str] = []
        for turn in dream_history:
            role = turn.get("role", "user")
            if role not in ("user", "assistant"):
                role = "user"
            _turn_content = (turn.get("content") or "").strip()
            if _turn_content and "D9_dream_history" not in _ablated_layers:
                messages.append({"role": role, "content": _turn_content})
            if _turn_content:
                _d9_chars += len(_turn_content)
                _d9_parts.append(f"[{role}] {_turn_content}")
        _d9_toks = max(1, _d9_chars // _TOK_RATIO) if _d9_chars else 0
        _records.append(
            _LayerRec("D9_dream_history", _d9_chars, _d9_toks, note=f"{len(dream_history)} turns",
                      content="\n\n".join(_d9_parts))
        )

    # ── D10: user_message ────────────────────────────────────────────────────
    messages.append({"role": "user", "content": user_message})
    _records.append(_LayerRec("D10_user_message", len(user_message), _est_tokens(user_message), content=user_message))

    # Preserve the layer catalog/content for inspection while making injected
    # stats reflect the exact messages sent to the model.
    for _rec in _records:
        if _rec.label in _ablated_layers:
            _rec.chars = 0
            _rec.tokens = 0
            if "ABLATED" not in _rec.flags:
                _rec.flags.append("ABLATED")

    # ── Observability: emit layer stats ──────────────────────────────────────
    _log_dream_prompt_stats(
        records=_records,
        world_id=world_id,
        lucid_mode=lucid_mode,
        world_ruleset_chars=len(world.ruleset) if world.ruleset else 0,
        world_mes_chars=len(world.mes_example) if world.mes_example else 0,
        mes_from_fallback=_mes_from_fallback,
        lore_entries=lore_entries,
        lore_meta=lore_meta,
    )
    if debug:
        _dream_token_logger.info("[DREAM_SYSTEM_MSG]\n%s", system_content)

    # ── Capture hook (admin panel dream-prompt inspector) ─────────────────────
    if _capture_hook is not None:
        try:
            _scene_tags = _collect_scene_tags(local_state, context_snapshot)
            _total_tok = sum(r.tokens for r in _records if r.chars > 0)
            _capture_hook({
                "world_id": world_id,
                "lucid_mode": lucid_mode,
                "dream_mode": dream_mode,
                "prompt_profile": "scenario" if _scenario_profile else ("group" if dream_domain == "group" else dream_mode),
                "prompt_profile_version": "v2" if _scenario_profile else "v1",
                "scenario_observation": _scenario_observation,
                "scenario_injection_mode": scenario_injection_mode if dream_mode == "scenario" else None,
                "scenario_projection": _scenario_projection_metadata(scenario_core, scenario_injection_mode),
                "scene_tags": sorted(_scene_tags),
                "total_tokens": _total_tok,
                "ablated_layers": sorted(_ablated_layers),
                "layers": [
                    {
                        "label": r.label,
                        "chars": r.chars,
                        "tokens": r.tokens,
                        "flags": list(r.flags),
                        "note": r.note,
                        "content": r.content,
                        "injected": r.chars > 0,
                    }
                    for r in _records
                ],
                "history_turns": len(dream_history),
            })
        except Exception as _hook_exc:
            logger.debug("[build_dream_prompt] capture hook failed: %s", _hook_exc)

    return messages


def dump_dream_prompt(messages: list[dict[str, str]]) -> str:
    """
    Return the assembled system message from a build_dream_prompt() result.

    Usage:
        msgs = build_dream_prompt(...)
        print(dump_dream_prompt(msgs))
    """
    for msg in messages:
        if msg.get("role") == "system":
            return msg["content"]
    return ""


def _bucket_tension(value: float) -> str:
    """Map a [0, 1] tension float to a coarse semantic bucket label.

    Clamps out-of-range input: < 0 → 低位, > 1 → 临界.
    """
    v = max(0.0, min(1.0, value))
    if v < 0.25:
        return _pt('低位')
    if v < 0.5:
        return _pt('上升中')
    if v < 0.75:
        return _pt('高位')
    return _pt('临界')




def _get_dream_mes_example(char_name: str) -> str:
    """
    Fallback dream mes_example when world package file is missing.
    Preferred path: world.mes_example loaded from world package data file.

    人称契约（方案一·单侧）：角色全程以「我」自称，称用户为「你」，
    只演角色自己这一轮，不替用户旁白、不配台词、不用「她」。
    独立于现实角色卡 mes_example，避免交叉污染。
    """
    from core.prompt_language import choose
    return choose((
        f"*停住脚步，看着那片光落在你身上，声音比平时低*……你也在。一直在。\n"
        f"*慢慢走近*这里不一样，什么都更清楚。但我是真的在这里。\n"
        f"*目光没有移开*……想留下的话，那就先别醒。"
    ), '*Stop and watch the light fall across you, voice lower than usual* ...You are here too. Still here.\n*Walk closer slowly* It is different here; everything is clearer. But I am really here.\n*Keep my gaze steady* ...If you want to stay, do not wake just yet.')
