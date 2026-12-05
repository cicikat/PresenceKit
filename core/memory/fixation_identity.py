"""
core/memory/fixation_identity.py — fixation 阶段 4：人格印象巩固与全局事实（拆分自 fixation_pipeline，行为不变）。
"""

import json
import math
import re
import time
from core.memory.scope import MemoryScope
from core.data_paths import DEFAULT_CHAR_ID
import logging

logger = logging.getLogger("core.memory.fixation_pipeline")


class _FacadeProxy:
    """惰性门面代理：fixation 家族内部互调一律经 fixation_pipeline 门面解析，
    保证 patch 在门面模块上的符号能穿透到每个子模块调用点（与 handler 转发同一契约）。"""

    def __getattr__(self, name):
        from core.memory import fixation_pipeline
        return getattr(fixation_pipeline, name)


_facade = _FacadeProxy()

from core.memory.fixation_state import (_episode_day, _get_scope_from_payload, _log_fixation, _refresh_fixation_from_evidence)


_COUNTER_EVIDENCE_HALFLIFE_DAYS = 30  # identity-1: counter_evidence_count 半衰期衰减（Brief 47）



_IDENTITY_SYSTEM_PROMPT = """\
你是一个客观分析器，负责归纳用户的稳定行为模式。
你不是任何角色，不要带角色立场。
你将看到一份"旧版印象"和一些"最近发生的事"，请基于这些，
输出 9 个维度的最新判断。

9 个维度：
- trust_pattern（信任建立模式）
- emotion_expression（情绪表达方式）
- help_seeking（求助风格）
- stress_response（压力反应模式）
- intimacy_comfort（亲密舒适度）
- sleep_pattern（作息模式）
- topic_preference（话题偏好）
- self_relation（自我关系）
- address_style（称呼习惯：她平时怎么称呼角色/自己，有没有固定的爱称、昵称、角色化称呼，如"主人"等）

规则：
1. 每个维度的 text 字段必须是第三人称"她"开头的短句，30-60 字，自然口语，不要心理学术语。
2. 严禁出现具体日期、时间戳、"上周""3 月 15 日"等时间锚点。可以用"经常""偶尔""有时"等频次词。
3. 如果某个维度没有新证据或证据不足以判断，沿用旧版本的 text 不动，last_updated 可以保留旧值。如果是全新维度从未判断过，text 留空字符串。
4. confidence 是你对此判断的把握度（0-1）。把握度低就写低，不要硬给高分。
5. evidence_episodes 是你得出这个结论所依据的"最近发生的事"的编号列表（如 [1, 3, 4]）。只列真正支持该判断的编号，不要编造；证据数量由系统按这些 episode 覆盖的不同日期自行计算，你不需要给数字。
6. 只把"跨多条 episode 反复出现"的特征写成模式。如果某个特征只在一两条 episode 里出现过，不要写成稳定人格，宁可留空或保持旧判断。
7. 用户的单次情绪爆发、玩笑、自嘲、角色扮演式表达，不得固化为稳定人格。判断标准不是"这次是不是认真的"（你无法判断），而是"这个特征是否反复出现"。只出现一次的，一律不固化。
8. 如果新证据与旧版印象冲突（比如旧版说"慢热"，但最近多次快速信任），不要直接推翻旧判断，而是：保留 text 但降低 confidence，并在返回的 counter_evidence_count 里反映冲突次数。让矛盾积累，而不是非黑即白地翻转。你报告的 counter_evidence_count 只需反映【本批新证据中】与旧判断冲突的次数，不需要累加历史——历史累积由系统负责。
9. 如果你判断旧版印象的某个维度已经明显不再成立（新证据反复与之相反），不要继续保留旧 text，直接基于新证据重写该维度的 text，并把 counter_evidence_count 报告为 0（视为建立了全新判断）。
10. 有明确时间弧线的过程性叙事（职业方向转变、一个项目的推进、一段持续的情绪历程）不属于这里，
   那是 storyline 层的职责——你只归纳跨情景反复出现、没有特定时间跨度的稳定属性（Brief 80）。

输出严格 JSON，结构：
{
  "trust_pattern": {"text": "...", "confidence": 0.7, "evidence_episodes": [1, 3, 4], "counter_evidence_count": 2},
  "emotion_expression": {...},
  ...,
  "address_style": {"text": "...", "confidence": 0.8, "evidence_count": 5, "counter_evidence_count": 0}
}

如果"最近发生的事"里包含跨角色客观事实（不属于上面 9 个维度、无论哪个角色在场
都成立的客观信息），额外输出一个可选的顶层字段 "global_facts"，值为数组，
每个元素 {"key": "...", "value": "..."}，key 只能从以下白名单中选择：
preferred_language / timezone / device_os / project_paths /
writing_style_preferences / stable_preferences / known_projects /
tool_usage_preferences
角色主观印象、关系、称呼习惯、情绪评价一律不属于 global_facts——那些是上面
9 个维度（尤其 address_style）的职责。没有可输出的客观事实时省略该字段或给
空数组。
不要输出 JSON 之外的文字。"""




def _decay_counter_evidence(old_identity: dict, now: float) -> tuple[dict, list[dict]]:
    """
    identity-1：counter_evidence_count 只增不减会被历史反证永久压死某维度，
    这里在每次 consolidate 时按 last_conflict_at 做半衰期衰减再参与判断（Brief 47）。
    last_conflict_at 缺失（旧数据）视为兼容层，不猜、不衰减。
    返回 (衰减后的 identity 副本, 实际发生变化的维度列表[{key, before, after}])。
    """
    decayed = dict(old_identity or {})
    events: list[dict] = []
    for key, dim in (old_identity or {}).items():
        if not isinstance(dim, dict):
            continue
        last_conflict_at = dim.get("last_conflict_at")
        cev = dim.get("counter_evidence_count", 0)
        if not last_conflict_at or not cev:
            continue
        days = max(0.0, (now - last_conflict_at) / 86400)
        new_cev = math.floor(cev * (0.5 ** (days / _COUNTER_EVIDENCE_HALFLIFE_DAYS)))
        if new_cev == cev:
            continue
        new_dim = dict(dim)
        if new_cev < 1:
            new_dim["counter_evidence_count"] = 0
            new_dim["last_conflict_at"] = None
        else:
            new_dim["counter_evidence_count"] = new_cev
        decayed[key] = new_dim
        events.append({
            "key": key,
            "before": cev,
            "after": new_dim["counter_evidence_count"],
        })
    return decayed, events




async def _synthesize_identity(
    uid: str,
    old_identity: dict,
    new_episodes: list[dict],
    user_profile_data: dict,
    llm_client,
    *,
    char_id: str = DEFAULT_CHAR_ID,
) -> tuple[dict, list] | None:
    """
    输入旧 identity + 待固化 episodic 列表，调 LLM 输出新 identity dict。
    计算最终 confidence（含反例惩罚），不做文件 IO。
    LLM 输出格式错误返回 None，由调用方降级处理。
    返回 (identity_result, global_facts_items)：global_facts_items 是可选
    输出段 [{key, value}]（Brief 89），解析失败或缺失时为 []，不影响
    identity_result 的严格校验（该段在校验前从 candidate 中摘除）。
    """
    from core.memory.user_identity import IDENTITY_DIMENSIONS
    from core.llm_output_validator import record_failure as _rf

    # 格式化旧 identity
    if old_identity:
        old_lines = []
        for key, label in IDENTITY_DIMENSIONS:
            dim = old_identity.get(key)
            if dim and dim.get("text"):
                conf = dim.get("confidence", 0.0)
                old_lines.append(f"- {label}：{dim['text']}（把握度 {conf:.2f}）")
        old_identity_formatted = "\n".join(old_lines) or "（无旧版印象，请基于新证据初次归纳）"
    else:
        old_identity_formatted = "（无旧版印象，请基于新证据初次归纳）"

    # 格式化 episodes（M3）：只给「用户明确说过的」user_said + 日期，不给 char_reading / narrative_summary
    # （角色的解读不能当事实证据）。低置信语音转写的 episode 不参与证据；旧 episode 没有 user_said 时退回 raw_facts。
    eligible = [
        ep for ep in new_episodes
        if not ep.get("voice_low_confidence") and not _facade._is_low_conf_voice(ep)
    ]
    from core.memory.turn_interpretation import interpret_turn, extractable_assertions
    attributed = []
    for ep in eligible:
        statements = ep.get("user_said") or ep.get("raw_facts") or []
        if isinstance(statements, str):
            statements = [statements]
        own = [assertion for statement in statements
               for assertion in extractable_assertions(interpret_turn(str(statement)))]
        attributed.append({**ep, "user_said": own})
    eligible = attributed
    eligible = [ep for ep in eligible if ep["user_said"]]
    if not eligible:
        return {}, []
    day_by_idx: dict[int, str] = {}
    episodes_lines = []
    for idx, ep in enumerate(eligible, 1):
        said = ep.get("user_said") or ep.get("raw_facts") or []
        said_text = "；".join(str(x) for x in said if x) or "（无）"
        day_by_idx[idx] = _facade._episode_day(ep)
        episodes_lines.append(f"[{idx}] {day_by_idx[idx]}：{said_text}")
    episodes_formatted = "\n".join(episodes_lines)

    # 格式化 user profile
    profile_lines = [
        f"- {k}: {v}"
        for k, v in user_profile_data.items()
        if isinstance(v, str) and v
    ]
    user_profile_formatted = "\n".join(profile_lines) if profile_lines else "（暂无基本信息）"

    user_content = (
        f"旧版印象：\n{old_identity_formatted}\n\n"
        f"用户基本事实（仅供参考，这些不是行为模式）：\n{user_profile_formatted}\n\n"
        f"最近发生的事（共 {len(eligible)} 条，均为用户明确说过的内容，带编号和日期）：\n{episodes_formatted}"
    )

    _fail_key = f"consolidate_to_identity_{uid}"
    _last_raw = ""
    data = None
    global_facts_items: list = []

    for attempt in range(3):
        suffix = "" if attempt == 0 else "\n\n上次输出格式不符，请严格只输出 JSON，不要有任何其他文字。"
        _last_raw = await llm_client.chat(
            [
                {"role": "system", "content": _IDENTITY_SYSTEM_PROMPT},
                {"role": "user", "content": user_content + suffix},
            ],
            max_tokens_override=2000,
            call_category="consolidation",
            char_id=char_id,
        )
        _last_raw = (_last_raw or "").strip()
        try:
            cleaned = re.sub(r"```json|```", "", _last_raw).strip()
            candidate = json.loads(cleaned)
            if isinstance(candidate, dict) and candidate:
                # global_facts 是可选分流段，摘除后再校验剩余 9 维结构，
                # 该段格式错误不得影响主产物解析（Brief 89）
                _gf_raw = candidate.pop("global_facts", None)
                if all(
                    isinstance(v, dict) and {"text", "confidence"} <= v.keys()
                    and ("evidence_episodes" in v or "evidence_count" in v)
                    for v in candidate.values()
                ):
                    data = candidate
                    global_facts_items = _gf_raw if isinstance(_gf_raw, list) else []
                    break
        except Exception:
            pass

    if data is None:
        _rf(_fail_key, (_last_raw or "")[:500], uid)
        return None

    now = time.time()
    result = {}
    for key, _ in IDENTITY_DIMENSIONS:
        dim_raw = data.get(key)
        if dim_raw is None:
            if key in old_identity:
                result[key] = old_identity[key]
            continue

        raw_conf = max(0.0, min(1.0, float(dim_raw.get("confidence", 0.5))))
        new_conflict = max(0, int(dim_raw.get("counter_evidence_count", 0)))

        old_dim = old_identity.get(key) or {}
        # M3：证据数由代码按所引 episode 覆盖的不同自然日数计算（同一天多条只算 1），不再采信模型自报；
        # 沿用旧 text 时与旧 evidence_days 取并集（累计跨日），重写 text 则重新计数。
        refs = dim_raw.get("evidence_episodes")
        cited_days = {
            day_by_idx[i] for i in (refs if isinstance(refs, list) else [])
            if isinstance(i, int) and i in day_by_idx
        }
        same_text = str(dim_raw.get("text", "")) == old_dim.get("text", "")
        base_days = (
            {d for d in (old_dim.get("evidence_days") or []) if isinstance(d, str)} if same_text else set()
        )
        all_days = base_days | cited_days
        ev = len(all_days)
        if not cited_days:
            try:
                claimed = max(0, int(dim_raw.get("evidence_count", 0)))
            except (TypeError, ValueError):
                claimed = 0
            ev = max(ev, min(claimed, len(set(day_by_idx.values()))))
        old_cev = old_dim.get("counter_evidence_count", 0)
        # LLM 重写了 text → 新判断，counter 归零重新计数；沿用旧 text → 累积历史冲突
        if str(dim_raw.get("text", "")) != old_dim.get("text", ""):
            cev = new_conflict
        else:
            cev = old_cev + new_conflict

        evidence_factor = ev / (ev + cev * 2) if (ev + cev) > 0 else 0.0
        maturity_factor = min(ev / 10, 1.0)
        final_conf = round(raw_conf * evidence_factor * maturity_factor, 4)

        if new_conflict > 0:
            last_conflict_at = now
        else:
            last_conflict_at = old_dim.get("last_conflict_at", 0.0)

        result[key] = {
            "text": str(dim_raw.get("text", "")),
            "confidence": final_conf,
            "evidence_count": ev,
            "evidence_days": sorted(all_days)[-120:],
            "counter_evidence_count": cev,
            "last_updated": now,
            "last_conflict_at": last_conflict_at,
        }

    return result, global_facts_items




async def consolidate_to_identity(uid: str, llm_client, *, char_id: str = DEFAULT_CHAR_ID, episode_ids: list[str] | None = None) -> bool:
    """
    读取待固化 episodic，调 _synthesize_identity 生成新 identity，
    写入 user_identity.yaml，标记 episodic consolidated_at，重置 fixation_state。
    幂等：consolidated_at 已写的 episodic 不再参与。
    """
    from core.memory import locks
    from core.memory import user_identity as _ui
    from core.memory import user_profile as _up
    from core.memory.episodic_memory import load_unconsolidated, _load_memories, _save_memories
    from core.llm_output_validator import record_failure

    _ts_start = time.time()
    _fail_key = f"consolidate_to_identity_{uid}"

    # 读旧 identity、待处理 episodic、user profile（各自管理自身锁）
    old_identity = await _ui.load(uid, char_id=char_id)
    new_episodes = load_unconsolidated(uid, char_id=char_id)
    from core.memory.source_policy import role_source_allowed
    new_episodes = [ep for ep in new_episodes if role_source_allowed(ep.get("source")) and not ep.get("invalidated")]
    if episode_ids is not None:
        new_episodes = [ep for ep in new_episodes if ep.get("id") in episode_ids]
    user_profile_data = _up.load(uid, char_id=char_id)
    from core.memory import user_facts as _uf
    user_facts_snapshot = _uf.load_user_facts(uid,char_id=char_id)

    if not new_episodes:
        if episode_ids is not None:
            async with locks.uid_lock(uid):
                _facade._refresh_fixation_from_evidence(uid,char_id,_load_memories(uid,char_id=char_id))
        _facade._log_fixation("consolidate_to_identity", uid, {}, "ok", "no unconsolidated episodes")
        return True

    from core.post_process import memory_outbox
    recovery_key = memory_outbox.put("consolidate_to_identity", {
        "uid":uid,"char_id":char_id,"scope":MemoryScope.reality_scope(uid,char_id).to_payload(),
        "episode_ids":sorted(episode_ids if episode_ids is not None else [str(ep["id"]) for ep in new_episodes if ep.get("id")])})
    plan = memory_outbox.payload_for(recovery_key).get("identity_plan")

    # identity-1: counter_evidence_count 半衰期衰减，衰减后的版本参与 LLM 合成判断（Brief 47）
    decayed_identity, decay_events = _facade._decay_counter_evidence(old_identity, time.time())

    # LLM 合成（锁外）
    _synth = (plan["new_identity"], plan["global_facts_items"]) if plan else await _facade._synthesize_identity(
        uid,
        decayed_identity,
        new_episodes,
        user_profile_data,
        llm_client,
        char_id=char_id,
    )

    if _synth is None:
        record_failure(_fail_key, "synthesis returned None", uid)
        _facade._log_fixation("consolidate_to_identity", uid, {}, "error", "LLM 合成失败")
        raise RuntimeError(f"consolidate_to_identity LLM 合成失败: uid={uid}")

    new_identity, global_facts_items = _synth
    if plan:
        decayed_identity, decay_events = plan["decayed_identity"], plan["decay_events"]
    else:
        plan = {"old_identity":old_identity,"new_identity":new_identity,
            "decayed_identity":decayed_identity,"decay_events":decay_events,
            "global_facts_items":global_facts_items,"profile":user_profile_data,
            "user_facts":user_facts_snapshot}
        memory_outbox.checkpoint(recovery_key,"identity_plan",plan)

    _trigger_signal = "; ".join(
        (ep.get("narrative_summary") or ep.get("summary") or "")[:40]
        for ep in new_episodes[:3]
    )

    # 非空 → 写 identity；空 dict 但有衰减 → 仍写回衰减结果；都没有 → 跳过写入，仍标记 episodes
    if new_identity or decay_events:
        to_save = {**decayed_identity, **new_identity}
        if old_identity != _ui.normalize_identity(to_save):
            if old_identity != plan["old_identity"]:
                raise RuntimeError("identity_changed_during_recovery")
            ok = await _ui.save(uid, to_save, char_id=char_id, expected_current=old_identity)
        else:
            ok = True
        if not ok:
            _facade._log_fixation("consolidate_to_identity", uid, {}, "error", "identity 写入失败")
            raise RuntimeError(f"consolidate_to_identity identity 写入失败: uid={uid}")

        # Provenance: record each dimension whose text changed
        from core.memory.provenance_log import append as _prov_append
        for _key, _new_dim in new_identity.items():
            _old_dim = plan["old_identity"].get(_key) or {}
            _old_text = _old_dim.get("text", "")
            _new_text = _new_dim.get("text", "")
            if _new_text != _old_text:
                _prov_append(
                    uid, char_id,
                    artifact="identity",
                    field=_key,
                    before_gist=_old_text[:120],
                    after_gist=_new_text[:120],
                    trigger_signal=_trigger_signal,
                )
        for _ev in decay_events:
            _prov_append(
                uid, char_id,
                artifact="identity",
                field=_ev["key"],
                before_gist=str(_ev["before"]),
                after_gist=str(_ev["after"]),
                trigger_signal="counter_decay",
            )
    else:
        _facade._log_fixation("consolidate_to_identity", uid, {}, "ok", "no dimension updated")

    # global_facts 分流（Brief 89）：与 identity 主产物是否变更无关，独立落盘；
    # 内部完全防御，坏/空段零动作，不影响上面已完成的主产物写入
    if global_facts_items:
        if _up.load(uid,char_id=char_id) != plan["profile"]:
            raise RuntimeError("profile_changed_during_recovery")
        _uf.apply_global_facts_patch_checked(
            uid, char_id, global_facts_items, expected_current=plan["user_facts"],trigger_signal=_trigger_signal,
        )

    # 标记 episodes + 重置 fixation_state（uid_lock 内原子操作）
    now = time.time()
    snapshot_ids = {ep.get("id") for ep in new_episodes}

    async with locks.uid_lock(uid):
        all_episodes = _load_memories(uid, char_id=char_id)
        for ep in all_episodes:
            if ep.get("id") in snapshot_ids and ep.get("consolidated_at") is None:
                ep["consolidated_at"] = now
        _save_memories(uid, all_episodes, char_id=char_id)
        persisted = _load_memories(uid, char_id=char_id)
        if any(ep.get("id") in snapshot_ids and ep.get("consolidated_at") is None for ep in persisted):
            raise RuntimeError("identity_evidence_commit_incomplete")

        _facade._refresh_fixation_from_evidence(uid,char_id,persisted)

    ep_count = len(snapshot_ids)
    duration_ms = int((time.time() - _ts_start) * 1000)
    _facade._log_fixation("consolidate_to_identity", uid, {
        "ep_count": ep_count,
        "duration_ms": duration_ms,
    }, "ok")
    logger.info(f"[fixation] consolidate_to_identity 完成: uid={uid} ep_count={ep_count}")
    memory_outbox.finish(recovery_key,succeeded=True)
    return True




async def handler_consolidate_to_identity(payload: dict) -> None:
    from core import llm_client
    scope = _facade._get_scope_from_payload(payload, "handler_consolidate_to_identity")
    await _facade.consolidate_to_identity(uid=scope.uid, llm_client=llm_client, char_id=scope.character_id,
        **({"episode_ids":payload["episode_ids"]} if "episode_ids" in payload else {}))
