"""
Prompt 组装 · 记忆与上下文层（原 core/prompt_builder.py 拆分，Phase 2）。

承载层 4（群聊/Stage）、层 5–6a（画像、事实、备忘、世界书、稳定模式）、
层 6b–6h（往事、情景、中期、日记、web 召回、storyline）与层 9
（短期历史投影、去同质、情景置顶）的组装。行为与拆分前逐字一致。
"""

from core.prompt_sections import (
    _dedupe_filler_prefix_history,
    _project_inner_diary_excerpt,
    _recent_openings,
    _split_inner_diary_layers,
)


def _pt(value: str) -> str:
    """经 prompt_builder 门面解析本地化函数，保住门面 ``_pt`` 的 monkeypatch 穿透。"""
    from core import prompt_builder as _facade

    return _facade._pt(value)


def _pc(zh: str, en: str) -> str:
    """经 prompt_builder 门面解析本地化选择函数（同 _pt 的穿透约定）。"""
    from core import prompt_builder as _facade

    return _facade._pc(zh, en)


def build_context_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    character = ctx.character
    user_message = ctx.user_message
    group_context = ctx.group_context
    tags = ctx.tags
    stage_transcript = ctx.stage_transcript
    stage_transcript_private = ctx.stage_transcript_private
    _tags = state.tags
    # 层 4：群聊上下文（仅群聊时注入，私聊时 group_context 为空列表）
    # 格式："[时间] 发言人：内容"，已按相关性过滤 + 末尾 N 条保底 + 时间升序
    if group_context:
        from core.memory.group_context import relevance_score as _gc_relevance
        from core.config_loader import get_config as _gc_get_config
        _cfg_mem = _gc_get_config().get("memory", {})
        _GC_KEEP_LATEST: int = int(_cfg_mem.get("group_context_keep_latest", 3))
        _GC_TOP_K: int = int(_cfg_mem.get("group_context_top_k", 5))
        _GC_MIN_SCORE: float = float(_cfg_mem.get("group_context_min_score", 0.3))

        _char_name: str = getattr(character, "name", "") or ""
        _gc_all = group_context  # already sorted ts-asc by get_recent()
        _gc_tail = _gc_all[-_GC_KEEP_LATEST:] if len(_gc_all) > _GC_KEEP_LATEST else _gc_all
        _gc_head = _gc_all[:-_GC_KEEP_LATEST] if len(_gc_all) > _GC_KEEP_LATEST else []

        _gc_scored = sorted(
            _gc_head,
            key=lambda m: _gc_relevance(m, query_text=user_message, tags=_tags, char_name=_char_name),
            reverse=True,
        )
        _gc_relevant = [
            m for m in _gc_scored
            if _gc_relevance(m, query_text=user_message, tags=_tags, char_name=_char_name) > _GC_MIN_SCORE
        ][:_GC_TOP_K]

        # 合并后按 ts 升序，保持时间顺序
        _gc_merged = {id(m): m for m in (_gc_relevant + list(_gc_tail))}
        _gc_chosen = sorted(_gc_merged.values(), key=lambda m: float(m.get("ts") or 0))

        ctx_lines = []
        for msg in _gc_chosen:
            sender = msg.get("sender_name", _pt('群友'))
            ts_label = msg.get("timestamp", "")
            content = msg.get("content", "")
            ctx_lines.append(f"[{ts_label}] {sender}：{content}" if ts_label else f"{sender}：{content}")

        messages.append({
            "role": "system",
            "content": (
                _pt('<群聊上下文>\n【群聊上下文（以下是群里与当前对话较相关的最近消息，已按相关性挑选、按时间排列，仅供理解语境，不是对你的直接提问；只在被 @ 或明显需要回应时才接话）】\n')
                + "\n".join(ctx_lines) + _pt('\n</群聊上下文>')
            ),
            "_layer": "4_group_context",
        })

    # ── Layer 4.2: shared Stage transcript / private exchange transcript ────
    # 私聊复用这一槽位时（Brief 106 §2）此前固定拼"群聊"头，角色把私下对话
    # 误读成群聊场合。层名 _layer 不变，只按 stage_transcript_private 换头。
    if stage_transcript:
        if stage_transcript_private:
            from core.config_loader import get_user_display_name

            _pe_user_name = get_user_display_name() or "TA"
            _stage_tag = _pt('私下对话')
            _stage_header = (_pt('【你们俩的私下对话（') + f'{_pe_user_name}' + _pt('不在场）】'))
        else:
            _stage_tag = _pt('群聊对话')
            _stage_header = _pt('【当前群聊共享对话】')
        messages.append({
            "role": "system",
            "content": f"<{_stage_tag}>\n{_stage_header}\n" + stage_transcript + f"\n</{_stage_tag}>",
            "_layer": "4.2_stage_transcript",
            "_drop_priority": 90,
        })


def build_profile_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_id = ctx.user_id
    profile = ctx.profile
    user_identity_text = ctx.user_identity_text
    lore_entries = ctx.lore_entries
    reminders = ctx.reminders
    tags = ctx.tags
    char_id = ctx.char_id
    user_facts_text = ctx.user_facts_text
    fact_text = ctx.fact_text
    self_agent_md_snapshot = ctx.self_agent_md_snapshot
    user_pronoun = state.user_pronoun
    # 层 5：关于这个用户（用户画像）
    # 只注入有明确白名单的客观 core 字段；旧 stable/misc 自由文本在读取侧
    # 视为 archival，保留在磁盘但不再作为常驻 prompt。偏好/习惯保留 tag/新鲜度
    # 召回，同时有独立硬预算，避免 profile 层绕过全局裁剪器持续膨胀。
    from core.memory.user_profile import select_for_prompt

    # ABCD batch 03: the dedicated 5.2_food_tastes prompt layer is
    # retired.  Food preferences reach the prompt through the unified
    # fact channel (batch 01 Q6 / batch 02 unified_facts) after
    # migration, not through a domain-specific injection.
    _profile_selection = select_for_prompt(profile, tags)
    if _profile_selection["core_text"]:
        messages.append({
            "role": "system",
            "content": _profile_selection["core_text"],
            "_layer": "5_profile",
            "_budget_chars": _profile_selection["core_provenance"]["budget_chars"],
            "_provenance": _profile_selection["core_provenance"],
        })

    if _profile_selection["pref_text"]:
        messages.append({
            "role": "system",
            "content": _profile_selection["pref_text"],
            "_layer": "5_profile_pref",
            "_budget_chars": _profile_selection["pref_provenance"]["budget_chars"],
            "_budget_items": _profile_selection["pref_provenance"]["budget_items"],
            "_provenance": _profile_selection["pref_provenance"],
        })

    # 层 5.1：本角色拥有的用户信息（user_facts.py 与统一事实召回 fact_text，按 uid+char_id 隔离）
    _fact_parts = [part for part in (user_facts_text, fact_text) if part]
    if _fact_parts:
        _fact_msg = {
            "role": "system", "_layer": "5.1_user_facts",
            "content": _pt('<用户客观信息>\n【本角色了解到的用户信息】\n') + "\n".join(_fact_parts) + _pt('\n</用户客观信息>'),
        }
        if fact_text:
            _fact_msg["_typed_evidence"] = ctx.typed_evidence or []
            _fact_msg["_provenance"] = {"mode": "task_routed", "source": "unified_facts"}
        messages.append(_fact_msg)

    # 层 5.2：待办备忘录（让角色随时知道用户记了什么）
    if reminders:
        reminder_lines = [
            f"- [{_pt('提醒角色自己') if r.get('target') == 'self' else _pt('提醒用户')}] {r['content']}（{r['remind_at']}）" for r in reminders
        ]
        messages.append({
            "role": "system",
            "content": _pt('<待办备忘>\n【待办备忘录】\n') + "\n".join(reminder_lines) + _pt('\n</待办备忘>'),
            "_layer": "5.2_reminders",
        })

    # 层 6i：self-authored AGENT.md（角色自己写的工作习惯，不是仓库 AGENTS.md）
    # 低于系统安全/权限和用户指令。本轮冻结快照；修改从下一轮生效。
    # 文件内引用不递归加载。空/缺失不注入；损坏可观测降级且不进正文。
    from core.character_self import format_agent_md_layer as _format_agent_md_layer
    _agent_md_msg = _format_agent_md_layer(self_agent_md_snapshot)
    if _agent_md_msg is not None:
        messages.append({
            "role": _agent_md_msg.get("role") or "system",
            "content": _agent_md_msg.get("content") or "",
            "_layer": "6i_self_agent_md",
            "_drop_priority": 75,
            "_budget_chars": _agent_md_msg.get("_budget_chars"),
            "_provenance": _agent_md_msg.get("_provenance") or {
                "source": "character_self_agent_md",
                "self_authored": True,
            },
        })

    # 层 5.5：世界书条目（LoreEngine 命中时注入，放在记忆层之前）
    # 世界观背景信息先于角色个人记忆，让记忆有世界观基础
    if lore_entries:
        lore_text = "\n\n".join(lore_entries)
        messages.append({
            "role": "system",
            "content": (_pt('<世界书>\n【世界书】\n') + f'{lore_text}' + _pt('\n</世界书>')),
            "_layer": "5.5_lore",
            "_drop_priority": 80,
        })

    # 层 6a：用户稳定行为模式（user_identity，不可裁，与 5_profile 同级）
    if user_identity_text:
        _identity_block = (
            (_pt('关于') + f'{user_pronoun}' + _pt('的长期观察（优先级低于当前对话，如有冲突以当下为准）：\n'))
            + user_identity_text
        )
        messages.append({
            "role": "system",
            "content": _identity_block,
            "_layer": "6a_user_identity",
        })


def build_recall_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_message = ctx.user_message
    relation = ctx.relation
    event_search_result = ctx.event_search_result
    diary_context = ctx.diary_context
    episodic_result = ctx.episodic_result
    episodic_fallback_result = ctx.episodic_fallback_result
    memory_dossier_context = ctx.memory_dossier_context
    mid_term_context = ctx.mid_term_context
    char_id = ctx.char_id
    suppress_emotional_recall = ctx.suppress_emotional_recall
    web_recall_result = ctx.web_recall_result
    web_recall_hits = ctx.web_recall_hits
    _tags = state.tags
    user_pronoun = state.user_pronoun
    # 层 6b：相关往事（来自 event_log.search() 的摘要，无结果时跳过）
    # TODO: event_log.search() 当前返回拼接字符串，无分数字段；
    #       等 search() 改为返回 (text, score) 后，接入 score < 0.5 不注入的阈值逻辑
    # 6b：相关往事。search() 内部已过滤 score < 0.5 的低相关结果，此处直接注入。
    if event_search_result:
        messages.append({
            "role": "system",
            "content": (_pt('<相关往事>\n【相关往事】\n') + f'{event_search_result}' + _pt('\n</相关往事>')),
            "_layer": "6b_event_search",
            "_typed_evidence": ctx.typed_evidence or [],
            "_drop_priority": 30,
            "_provenance": {
                "mode": "scored",
                "rag_query": user_message[:200],
            },
        })

    if ctx.character_reference_notes:
        from core.character_reference_notes import reference_layer

        messages.append(reference_layer(ctx.character_reference_notes))

    if memory_dossier_context:
        messages.append({
            "role": "system",
            "content": (
                (_pt('<主题记忆档案>\n【当前有效理解】\n') + f'{memory_dossier_context}' + _pt('\n其中标为未整理的新证据只能与旧理解并列参考，不代表已经核对或形成新结论。需要具体事件时使用档案工具有界细查。\n</主题记忆档案>'))
            ),
            "_layer": "6b_memory_dossiers",
            "_drop_priority": 65,
            "_provenance": {"mode": "derived_with_live_delta", "rag_query": user_message[:200]},
        })

    # 层 6c：情景记忆（角色视角的情节片段）
    if episodic_result:
        messages.append({
            "role": "system",
            "content": (_pt('<情景记忆>\n【你记得的片段】\n') + f'{episodic_result}' + _pt('\n</情景记忆>')),
            "_layer": "6c_episodic",
            "_typed_evidence": ctx.typed_evidence or [],
            "_drop_priority": 70,
            "_provenance": {
                "mode": "scored",
                "rag_query": user_message[:200],
            },
        })
    elif episodic_fallback_result:
        # tag 未命中时兜底：注入近期高强度记忆，标注是自己想起来的
        # _report_layer 与 _layer 有意不同：_layer 保持 "6c_episodic" 以复用同一条
        # 消融/裁剪规则；_report_layer 用于 layers_activated 观测，区分"命中检索"
        # 与"兜底注入"——run_eval/memeval 的 layers_absent 断言依赖这个区分。
        messages.append({
            "role": "system",
            "content": (_pt('<情景记忆>\n【你最近印象深的事】\n') + f'{episodic_fallback_result}' + _pt('\n</情景记忆>')),
            "_layer": "6c_episodic",
            "_report_layer": "6c_episodic_fallback",
            "_typed_evidence": ctx.typed_evidence or [],
            "_drop_priority": 70,
            "_provenance": {
                "mode": "scored",
                "rag_query": "(fallback: long/repair high-strength, query-independent)",
            },
        })

    # 层 mid_term：过去 12 小时事件压缩视图（介于 episodic 和 diary 之间）
    # format_for_prompt() 已渲染好，空时跳过整个 section
    if mid_term_context:
        messages.append({
            "role": "system",
            "content": (_pt('<近12小时摘要>\n【补充对话概要】派生摘要可能有偏差，不是原话；以用户当前说明和对话原文为准。\n') + f'{mid_term_context}' + _pt('\n</近12小时摘要>')),
            "_layer": "mid_term",
            "_drop_priority": 40,
        })

    # 层 6d：日记上下文（独立存储，不参与检索，单独注入）
    _diary_triggers = {"emotion.down", "emotion.indirect"}
    if diary_context and (_tags & _diary_triggers):
        messages.append({
            "role": "system",
            "content": (_pt('<近期日记>\n【') + f'{user_pronoun}' + _pt('的近期日记】\n') + f'{diary_context}' + _pt('\n</近期日记>')),
            "_layer": "6d_diary_context",
            "_drop_priority": 50,
            "_provenance": {
                "mode": "tagged",
                "triggers_checked": sorted(_diary_triggers),
                "matched_tags": sorted(_tags & _diary_triggers),
            },
        })

    # 层 6e：角色昨天的日记（事件层必注入，感受层按情绪tag条件注入）
    try:
        from pathlib import Path
        from datetime import date, timedelta
        yesterday = (date.today() - timedelta(days=1)).strftime("%Y-%m-%d")
        from core.sandbox import get_paths
        _new_diary = get_paths().yexuan_inner_diary(char_id=char_id)
        _diary_dir = _new_diary if _new_diary.is_dir() else get_paths()._p("yexuan_inner", "diary")
        inner_diary = _diary_dir / f"{yesterday}.md"
        if inner_diary.exists():
            diary_text = inner_diary.read_text(encoding="utf-8").strip()
            if diary_text:
                # 拆分事件层和感受层；文件仍用「今日*」，注入时改成昨日投影
                _facts_part, _feeling_part = _split_inner_diary_layers(diary_text)
                _facts_excerpt = _project_inner_diary_excerpt(_facts_part, 200)
                _feeling_excerpt = _project_inner_diary_excerpt(_feeling_part, 150)

                # 事件层：必注入（取前200字）
                if _facts_excerpt:
                    messages.append({
                        "role": "system",
                        "content": (_pt('<昨日记录>\n【你昨天的记录（原文摘录）】\n') + f'{_facts_excerpt}' + _pt('\n</昨日记录>')),
                        "_layer": "6e_inner_diary",
                        "_drop_priority": 60,
                    })

                # 感受层：只在情绪相关tag时注入（取前150字）
                _feeling_triggers = {"emotion.down", "emotion.indirect", "emotion.deep", "topic.relation"}
                if _feeling_excerpt and (_tags & _feeling_triggers) and not suppress_emotional_recall:
                    messages.append({
                        "role": "system",
                        "content": (_pt('<昨日心情>\n【你昨天的心情（原文摘录）】\n') + f'{_feeling_excerpt}' + _pt('\n</昨日心情>')),
                        "_layer": "6e_inner_diary",
                        "_drop_priority": 60,
                        "_provenance": {
                            "mode": "tagged",
                            "triggers_checked": sorted(_feeling_triggers),
                            "matched_tags": sorted(_tags & _feeling_triggers),
                        },
                    })
    except Exception:
        pass

    # 层 web_recall（X3）：角色查过的相关网络资料（外部事实，非记忆/经历）
    # 标注来源，提示 LLM 这是外部信息，不应固化为自身记忆。最先裁剪（优先级 35）。
    if web_recall_result:
        messages.append({
            "role": "system",
            "content": (
                (_pt('<查到的资料>\n【你之前查到的相关网络资料（外部事实，不是你的记忆或亲身经历，注明来源）】\n') + f'{web_recall_result}' + _pt('\n</查到的资料>'))
            ),
            "_layer": "web_recall",
            "_drop_priority": 35,
            "_provenance": {
                "mode": "scored",
                "rag_query": user_message[:200],
                "source": "vector_store:web",
                "hits": web_recall_hits or [],
            },
        })


def build_storyline_layer(state) -> None:
    ctx = state.ctx
    messages = state.messages
    user_id = ctx.user_id
    user_message = ctx.user_message
    tags = ctx.tags
    char_id = ctx.char_id
    _tags = state.tags
    # 层 6h：storyline 叙事弧（mode=tagged，relevance 门控，非常态注入，Brief 80 §4）。
    # identity 回答"他是个什么样的人"，storyline 回答"他在经历什么弧线"——只在本轮话题
    # 触及某条弧线时召回那一条，同 dream 印象/watch/growth_self 的 tagged 惯例，不逐轮刷。
    # backchannel 低信息轮跳过（同 diary 闸的 recall_gate 用法）。
    # _drop_priority=65：介于 mid_term(40) 与 episodic(70) 之间——叙事质量高于中期压缩，
    # 但低于精筛情景记忆。
    try:
        from core.recall_gate import is_low_information as _storyline_low_info
        if not _storyline_low_info(user_message):
            from core.memory import storyline as _storyline_store
            _recallable_arcs = _storyline_store.list_recallable_arcs(user_id, char_id=char_id)
            _best_arc = None
            _best_overlap: set[str] = set()
            for _arc in _recallable_arcs:
                _overlap = _tags & set(_arc.get("tags") or [])
                if _overlap and len(_overlap) > len(_best_overlap):
                    _best_arc, _best_overlap = _arc, _overlap
            if _best_arc is not None:
                _recent_nodes = _best_arc["nodes"][-3:]
                _node_text = "；".join(n["summary"] for n in _recent_nodes)
                _arc_text = f"《{_best_arc['title']}》：{_node_text}"[:300]
                messages.append({
                    "role": "system",
                    "content": (
                        (_pt('（这是你记得的一段持续经历，不是此刻发生的事：') + f'{_arc_text}' + '）')
                    ),
                    "_layer": "6h_storyline",
                    "_drop_priority": 65,
                    "_provenance": {
                        "mode": "tagged",
                        "triggers_checked": sorted(_best_arc.get("tags") or []),
                        "matched_tags": sorted(_best_overlap),
                    },
                })
    except Exception:
        pass


def build_history_layers(state) -> None:
    ctx = state.ctx
    messages = state.messages
    history = ctx.history
    episodic_result = ctx.episodic_result
    episodic_top_bucket = ctx.episodic_top_bucket
    stage_transcript = ctx.stage_transcript
    stage_transcript_private = ctx.stage_transcript_private
    user_name = state.user_name
    user_pronoun = state.user_pronoun
    _s2_prefix = state.s2_prefix
    # 层 9：短期对话历史（最近 N 轮实际对话）
    # Brief 106 §4：group Stage 场景下本层与层 4.2 群聊共享 transcript 相邻注入，
    # 裸 user/assistant 轮次若不显式声明"这是私聊、不是这场群聊"，取证（真实
    # prompt 抓取）显示两段都长得像"对话记录"，容易被读成同一场对话的延续。
    # 仅在真正的多人 Stage（非私下往来）且历史非空时换用这句，避免给普通单聊/
    # 私下往来既有措辞添乱——私下往来的 history 恒为空（lightweight_context）。
    _history_note = (_pt('以下是与') + f'{user_pronoun}' + _pt('真实发生的对话'))
    if history and stage_transcript and not stage_transcript_private:
        from core.config_loader import get_user_display_name

        _stage_user_name = user_name
        _history_note = (_pt('以下是你和') + f'{_stage_user_name}' + _pt('的私聊历史，不是这场群聊里发生的内容'))
    messages.append({
        "role": "system",
        "content": (_pt('<对话记录 note="') + f'{_history_note}' + '">'),
        "_layer": "9_history",
    })

    # 历史投影去同质（问题7 (a)）：仅当命中前缀属于填充词白名单时才改投影副本，
    # 非填充词前缀（如"现在，"）不做投影改写，只走层11软提示。
    _history_for_prompt = history
    if _s2_prefix:
        try:
            from core.memory.short_term import is_filler_prefix as _is_filler_prefix
            if _is_filler_prefix(_s2_prefix):
                _history_for_prompt = _dedupe_filler_prefix_history(history, _s2_prefix)
        except Exception:
            _history_for_prompt = history

    from core.reality_clock import chat_time, evidence_time
    _day = chat_time().date()
    for _hm in _history_for_prompt:
        # 防御性：trigger_stub（系统触发锚点，含内部 trigger_name 明文）绝不投影进 prompt。
        # 主过滤在 short_term.load_for_prompt，此处为第二道闸，挡住其他历史来源。
        if _hm.get("_source") == "trigger_stub":
            continue
        # short_term 持久化 speaker_id/timestamp/turn_id；当前单聊 prompt 只投影
        # OpenAI 标准字段。Stage 会在 P2 用独立 transcript renderer 展示发言人。
        # _raw_content（若有）只供 pipeline 侧输出校验重试复原原始文本，同为内部字段一并投影。
        _hm_content = _hm.get("content", "")
        # 历史轮次的引用以结构化 sidecar 随 short_term 条目保存，渲染时才
        # 拼成文本投影；content 本身恒为纯净正文，不落任何引用护栏。
        if _hm.get("role", "user") == "user" and isinstance(_hm.get("reply_to"), dict):
            try:
                from core.reply_context import render_reply_context as _render_history_reply
                from core.reply_focus import in_recent_history
                _reply_rendered = _render_history_reply(_hm['reply_to'],
                    in_recent_history=in_recent_history(_hm['reply_to'], _history_for_prompt))
                if _reply_rendered:
                    _hm_content = _reply_rendered + "\n" + _hm_content
            except Exception:
                pass
        # Mark day boundaries in the projection only. No turn-by-turn time boilerplate.
        moment = evidence_time(_hm.get("timestamp"))
        if moment and moment.date() != _day:
            _day = moment.date()
            _hm_content = f"[{_day}] " + _hm_content
        _hm_out = {"role": _hm.get("role", "user"), "content": _hm_content, "_layer": "9_history"}
        if "_raw_content" in _hm:
            _hm_out["_raw_content"] = _hm["_raw_content"]
        if _hm.get('_turn_id'):
            _hm_out['_turn_id'] = _hm['_turn_id']
        messages.append(_hm_out)
    messages.append({
        "role": "system",
        "content": _pt('</对话记录>'),
        "_layer": "9_history",
    })

    # 层 9_anti_repeat：跨轮开头去同质（fail-open，只读软约束，drop_priority=15 低优先可裁）
    # 取最近 2–3 条 assistant 回复的起手，告知模型避免复读相同开头，对症「连着好几句『现在，』」
    try:
        _ar_ops = _recent_openings(history)
        if _ar_ops:
            messages.append({
                "role": "system",
                "content": (
                    _pt('<避免复读>\n你最近几句的开头分别是：')
                    + "、".join(f"「{o}…」" for o in _ar_ops)
                    + _pt('。自然接话，不套同样的开头。若在追问或补充，只接新增信息、纠错或推进下一步，别换个说法重讲整套解释、建议和安慰。用户要求复述时照办，关键事实、安全提示和工具结果不能省。\n</避免复读>')
                ),
                "_layer": "9_anti_repeat",
                "_drop_priority": 15,
            })
    except Exception:
        pass

    # 层 9.5：最相关情景记忆（1条，挪到 history 之后获得 recency 红利）
    # 从已召回的 episodic_result 原始列表里取第一条，不重复召回
    # M4：首条来自 recent/mid 桶时跳过——recent 本来就在 history 里，再置顶一遍等于重复注入；
    # 桶标记为空（旧调用方）保持原行为。
    if episodic_result and episodic_top_bucket in ("", "long", "repair"):
        _lines = [l for l in episodic_result.splitlines() if l.startswith("- ")]
        if _lines:
            _top_memory = _lines[0]  # 第一条是最高分
            messages.append({
                "role": "system",
                "content": (_pt('（此刻你脑海里浮现的记忆片段：') + f"{_top_memory.lstrip('- ')}" + '）'),
                "_layer": "9.5_episodic_top",
            })
