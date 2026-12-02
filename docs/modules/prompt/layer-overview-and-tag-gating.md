<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 63–238 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## 叶层总览（原始构建顺序）

> 下表描述各叶层的来源与准入。最终 messages 顺序由上方来源区块统一整理，层编号不代表最终阅读顺序。

| 层标识 | 内容 | 触发条件 | 数据来源 |
|---|---|---|---|
| `0_jailbreak` | 破限预设 layer=0 | 文件存在且 enabled | stems（`jailbreaks/{stem}.json`，受 `enabled_jailbreaks` 控制）+ `get_paths().jailbreak_entries()`；production 主路径为 `userdata/characters/reality/`，按内容去重合并 |
| `1_system_prompt` | 角色存在性定义与角色卡规则 + 不确定时自己查屏幕/记忆/工具结果/{user_pronoun}资料的提醒；旧感知槽位清空 | always | 当前角色卡（由 `AssetRegistry` / character loader 解析） |
| `1.5_fact_boundary` | 简短来源边界：按自述/资料/工具各自时间理解；无屏幕快照不否定其他来源，桌宠形象归属于角色；电量/步数/餐食/行为须确认事件，不把过时信息当成当前 | always | 不复制桌面摘要，不宣称其他现实事实未知 |
| `2_char_desc` | 角色描述 + 性格 + 情境 | always | 角色卡 |
| `2.2_stage_presence` | 群聊在场成员与公开发言提醒 | reality Stage 角色生成时 | `core/stage/context.py` |
| `2_jailbreak` | 破限预设 layer=2 | 文件存在且 enabled | stems + `get_paths().jailbreak_entries()`，按内容去重合并 |
| `2.5_time` | 当前时间（年月日 时:分 星期X） | always | 实时生成 |
| `2.55_last_seen` | 用户上一条消息距现在的精确时间差（如"约3小时12分钟"） | 非静默时段 且 gap ≥ 6 小时 | `core/presence.py` → `get_gap_from_history()` + `format_gap_text()` |
| `2.56_relationship_span` | 相识日期事实：「你们第一次对话是在 YYYY-MM-DD（约 N 天前）。」仅此一句，不带评价（M5） | 仅当本轮命中 `query.relationship_longterm`（认识多久/怎么看我/我们的关系…）且能确定首次对话时间；平时不常驻 | `core/memory/relationship_span.py::first_interaction_info()`（账本 MIN(occurred_at) → event_log 最早日期 → episodic 最早，按天缓存）；`fetch_context` → `relationship_span_text` |
| `3_relation` | 与该用户的关系 + 称呼 | `user_relation.has_configured_relation(user_id)` 为真（有用户专属条目或 relations.yaml 的全局 default 段）；全新用户/relations.yaml 无该条目时整层不注入，不写硬编码兜底 stranger（Brief 97 §5） | `user_relation` |
| `4_group_context` | 群聊最近动态 | 群聊时 | `group_context.get_recent()` |
| `4.2_stage_transcript` | 带真实 speaker 标签的共享 Stage transcript | reality Stage 角色生成时 | `core/stage/context.py` |
| `3.5_period` | 生理期感知（第N天） | tagged（见下） | `health_state.get_period_info()`（uid-global） |
| `3.6_watch` | 最近一次睡眠数据（以角色第三人称旁白注入，无方括号标签） | tagged（见下） | `health_state.sleep_segments`（uid-global） |
| `3.7_sensor` | 手机传感器（步数/电量/位置/亮屏次数，以角色旁白注入，无方括号标签/时间戳/数据来源描述） | 当天有数据即注（无 tag 门控） | `health_state.phone_sensor_today`（uid-global） |
| `3.9_screen_awareness` | 设备上报摘要（前台类别、接收龄，不推断用户任务/注意力/内心；仅配置的 owner 可见）及近 5 分钟键鼠频率的定性短语（如「近几分钟在快速打字」「只是偶尔动一下鼠标」，不含裸数字）；不注入窗口标题或屏幕原文。桌面端不发 `edit_hint`，键鼠短语由后端内存短历史推导，仅在 idle<120s 且无 `edit_hint` 时出现；注入条件不变，不常驻） | 活动相关 tagged 快照 5 分钟内，或用户活跃且快照 3 分钟内 | `core.memory.realtime_state`（纯内存，重启清零；键鼠历史 <=600s 且 <=40 条，绝不落盘） |
| `5_profile` | 用户画像 core（名字/位置/职业/宠物；不含兴趣或自由文本） | 白名单且总长度 ≤360 字符 | `user_profile.select_for_prompt()` |
| `5_profile_pref` | 用户偏好/习惯类事实（pref.*/habit/health tag） | recency/tag 命中；最多 6 条且总长度 ≤360 字符 | `user_profile.select_for_prompt()` |
| `5.1_user_facts` | 跨角色全局用户事实（uid-only，与角色主观记忆无关，标题明确区分不是角色记忆） | `user_facts_text` 非空 | `core/memory/user_facts.py` → `format_for_prompt()` |
| `5.2_reminders` | 待办备忘录列表 | 有待办即注 | `get_reminders(uid, char_id=)` → Runtime scheduler 安全投影（256 E current）；legacy JSON 不回落 |
| `6i_self_agent_md` | 角色自己写的 `self/AGENT.md` 工作习惯 | 文件非空且未损坏；聊天/主动/副链复用同一 scoped 快照 | 256 D current；self-authored，低于系统安全/权限和用户指令；进入模型前脱敏；本轮冻结，修改下一轮生效；`_drop_priority=75` |
| `5.5_lore` | 世界书条目 | LoreEngine 命中时 | `lore_engine.match()` |
| `6a_user_identity` | 用户稳定行为模式 | `user_identity_text` 非空 | `core/memory/user_identity.py`，confidence >= 0.5 的维度 |
| `6b_event_search` | 相关往事（event_log 搜索结果） | 搜索结果非空；`fetch_context(recall_policy="none")` 时整层跳过（CC 任务 19 · C） | `event_log.search()` |
| `6c_episodic` | 情景记忆片段 | episodic_result 非空；`fetch_context(recall_policy="none")` 时整层跳过（CC 任务 19 · C） | `episodic_memory.retrieve_mixed()`（M4：recent/mid/long/repair 分桶，≤4 条；冲突条目连同修复结果渲染）+ `format_for_prompt()` |
| `6c_episodic_fallback` | 长期/修复点记忆兜底（M4：不再取近 7 天高强度） | episodic_result 为空且 fallback 非空；`recall_policy="none"` 时同样跳过；**S1：仅主动回忆（调度器 `fetch_context(query_free_fallback=True)`）才会跑，普通聊天默认不跑**。保留的意图型补位：`retrieve_mixed(long_term=True)` 的 `long_term_fill`（query 命中 `relationship_longterm`）、时间窗兜底（query 含时间意图） | `episodic_memory.retrieve_fallback()`；实际消息 `_layer` 仍写 `6c_episodic`，便于统一裁剪 |
| `mid_term` | 本轮历史未覆盖的补充对话概要，明确派生摘要可能有偏差 | mid_term_context 非空 | `mid_term.format_for_prompt(history=本轮所选历史)`；12h 存储过期；按 source_turn_id 去重，旧数据仅做精确文本重复过滤；occurred_at 排序、逐条完整日期时间，最多8条/1200字符 |
| `6d_diary_context` | 用户近期日记 | 有内容且命中 `emotion.down` / `emotion.indirect`；**新鲜度闸**：`diary_context.meta.json` 中 `latest_entry_date` 距今 >4 天（可配置 `diary.context_max_age_days`）或无 meta 时不注入；**低信息准入闸**：用户消息为 backchannel 时不注入 | `diary_context.load()` + `diary_context.load_meta()` |
| `6e_inner_diary_facts` | 他昨天的记录（事件层，取前200字）；摘录里的 `今日事件` 改成 `昨日事件` | 昨日日记文件存在且含事件层 | `data/runtime/characters/{char_id}/inner/diary/` |
| `6e_inner_diary_feeling` | 他昨天的心情（感受层，取前150字）；摘录里的 `今日感受` 改成 `昨日感受` | 昨日日记存在且命中 `emotion.down/indirect/deep` 或 `topic.relation`；**低信息准入闸**：`suppress_emotional_recall=True` 时跳过 | `data/runtime/characters/{char_id}/inner/diary/` |
| `web_recall` | X3 向量库语义召回的相关网络资料（外部事实，非记忆/经历，标注来源） | `web_recall_result` 非空（`vs.query_with_preview(sources=["web"], k=3)` 命中） | `core/pipeline.py` fetch_context X3 块 → `prompt_builder.build(web_recall_result=)` |
| `6f_dream_afterglow` | 梦境余韵详细层（只读，非现实事实）：0–2h 完整摘要/色调/意象；2–5h 模糊摘要/色调 | 5h 内存在有效 dream summary | `core/dream/dream_afterglow.load_afterglow()`；5h 后返回空并交接给软提示层 |
| `dream_afterglow_soft_hint` | 梦境余韵软提示（只读，非事实，TTL 8h，`may/可能` 限定语气，`neutral+空tags` 不注入） | 详细 afterglow 层为空，且 afterglow_residue.json 存在、TTL 未过期、tone≠neutral 或 tags 非空 | `core/prompt_builder._format_afterglow_soft_hint()` → `core/memory/user_hidden_state.read_afterglow_residue()` → `data/runtime/memory/{char_id}/{uid}/afterglow_residue.json`（S6 路径，详见 docs/memory.md §记忆层一览） |
| `6g_dream_impression` | 梦境印象回流（ambient，≤3条，非事实框定，他自述"我好像在梦里……"） | 有未过期印象时注入 | `core/dream/impression_loader.load_impression_text()` → `data/runtime/dreams/{char_id}/impressions/{uid}.json` |
| `6h_storyline` | 叙事弧回忆：弧线标题 + 最近≤3个节点摘要（≤300字），框定语"这是你记得的一段持续经历，不是此刻发生的事" | tagged：本轮 tag 与某条 active/dormant 弧线的 tags 有交集（取交集最多的一条）；backchannel 低信息轮不注入 | `core/memory/storyline.list_recallable_arcs()`（Brief 80 §4） |
| `coplay_context` | 陪玩模式游戏名 + 进度 + 最近3条动态 + 剧透压制硬约束（`<陪玩状态>`定界） | `CoplaySession.status == active` | `core/coplay/game_state.py::build_coplay_context_text()`，读 `core.coplay.session` + `game_state` + `observer.peek_moments()` |
| `coplay_residue_soft_hint` | "刚陪她打完《X》，还有点意犹未尽"体裁软提示 | session 收尾后 4h TTL 内，且非 active（与 `coplay_context` 互斥） | `core/coplay/afterglow.py::load_afterglow_text()`，fail-closed |
| `coplay_recall` | 聊天提到玩过的游戏名/别名时，回忆上次游玩摘要（`<陪玩回忆>`定界） | 命中 `game_state` 里任一已玩游戏的 `game_name`/`aliases` 子串，且非 active | `core/coplay/game_state.py::build_game_log_recall_text()` |
| `7_mes_example_item` | 对话示例（few-shot），前后各有 `<语气示例>` / `</语气示例>` 定界标签，明示"仅作风格参考，非真实对话" | always（有内容） | 角色卡 mes_example |
| `9_history` | 短期对话历史，前后各有 `<对话记录>` / `</对话记录>` 定界标签，明示"以下是真实发生的对话"；近场保留 + 远场加权择优；投影时跳过 `_source=="trigger_stub"` 防触发器名泄露 | always | `short_term.load_for_prompt()` |

单条用户消息超过 1000 字时，本轮生成仍用原文；写入短期历史时另存原文，历史原位置先放前 1000 字和“（已裁剪）”。发送后的 summary preset 异步生成概述；成功后历史投影在原位置显示概述及稳定的长消息序号。失败保留待处理状态，下次加载历史后重新尝试，期间仍只投影裁剪文本。序号可传给工具层的 `read_long_user_message` 按偏移查询原文。
| `9_anti_repeat` | 跨轮开头去同质：取最近 2–3 条 assistant 回复的起手（首 8 字），以软约束告知模型别用相同开头/句式；fail-open，无历史时不注入 | 有近期 assistant 回复时 | `_recent_openings()` 从 history 提取 |
| `9.5_episodic_top` | 最相关情景记忆1条（attention sweet spot） | episodic_result 非空，且首条来自 long / repair 桶（M4：来自 recent / mid 桶时跳过——recent 本来就在 history 里；桶标记 `context["episodic_top_bucket"]` 为空的旧调用方保持原行为） | 从已召回结果取第一条，不重复召回 |
| `10_tool_result` | 本轮工具执行结果（带生成时间与有效性） | 有工具调用结果时 | `tool_dispatcher.execute_structured()` 裸输出经 `core/tools/tool_result.py` 截断+定界框定后注入（`safe_summary`）；失败/结果不明明确不是完成事实 |
| `10.5_action_trace` | 历史工具动作参考：你最近做过的操作（不是本轮结果） | `action_trace_entries` 非空（`recent()` 过滤后仍有条目） | `core/memory/action_trace.py` → `recent()` + `format_trace_block()`；历史条目带时间并明确标为参考 |
| `10.6_hardware_jobs` | 当前硬件后台动作状态与系统计算的剩余时间 | 存在 `accepted`/`started` job | `core/hardware/jobs.py::format_prompt()`；只读系统状态，断线/失败/取消/过期任务不继续倒计时 |
| `10.6_pending_material` | 未读资料短摘要（文件名/标题、时间、摘录；无内部 id） | owner 私聊且有未读资料 | `core/context_continuity.py`；`_drop_priority=85` |
| `10.7_recent_material` | 已读上传的单句回放提示或生活记录历史（最多 1 条） | owner 私聊且 24h 内已读 | 同上 |
| `10.8_recent_tool_results` | 跨轮自主唤醒工具结果：HH:MM、工具名、设备（有则写）、结果、有/无发言 | owner 私聊且 24h 内有自主工具结果 | `context_continuity.result_messages()`；不套 `frame_tool_message` |
| `11_tool_grounding` | 本轮工具事实闸：明确要求调用时绑定“必须成功调用”，并在输出端拦截无成功调用的完成式断言 | pretool 关键词命中，或调用方显式传入 `tool_call_required=True` | `core/pretool_router.py` 识别意图 → `core/tool_grounding.py` 组装消息并在 `Pipeline.run_llm()` / tool loop 收尾校验 |
| `anti_collapse_hint` | 反坍缩提示（长度坍缩 + 分段坍缩合并，按触发维度拼装文案），per-uid 持久化倒计时 `hint_rounds` 轮（默认3），不可裁 | `anti_collapse.enabled` 且长度/分段任一维度倒计时未归零 | `core/memory/short_term.py::get_anti_collapse_hint()`（长度维度沿用 `detect_reply_length_collapse()`；分段维度由 `note_segment_collapse_signal()` 在 `capture_turn()` 落盘时写入） |
| `stream_collapse_hint` | ACT-2 · 流式路径反坍缩软降级：上一轮流式生成命中句首同质坍缩时的一次性纠偏提示，读到即消费清除（非持久化倒计时） | `core.memory.short_term.consume_stream_collapse_signal()` 返回非空前缀 | `core/pipeline.py::Pipeline._check_stream_collapse()`（流式完成后复用 `detect_reply_homogeneity_prefix()`）写入 `core.memory.short_term.note_stream_collapse_signal()` → `data/runtime/memory/{char_id}/{uid}/stream_collapse_signal.json` |
| `11_author_note` | 人设核心提醒 + 输出格式规则 + 风格补充 | always | 硬编码 + `author_note_rotator` + consistency_check |
| `11_jailbreak` | 破限预设 layer=11 | 文件存在且 enabled | stems + `characters/reality/jailbreak_entries.json`，按内容去重合并 |
| `11.5_post_history` | 酒馆卡「历史之后」约束层：`post_history_instructions` + `post_history_extra`（常驻 after 型世界书）；核心约束，永不被自动裁剪 | `character.post_history_instructions` 或 `post_history_extra` 非空时 | `core/character_loader.py` Character 字段（由 `scripts/import_st_card.py` 导入填入） |
| `11.7_pinned_facts` | 用户主动强调过、要求记住的高价值事实（如生日），与泛化画像分离；不可裁 | `profile["pinned_facts"]` 非空且未与 5_profile 内容重复 | `profile["pinned_facts"] = [{text, ts, source}]` |
| `12_time_hint` | 时间提示（`<时间提示>距上一条消息已过去约X</时间提示>`） | gap ≥ 10 分钟 | `core/presence.py` → `get_gap_from_history()` + `format_gap_text()` |
| `12_user_message` | 用户当前消息 | always | 用户输入 |

Dream scenario 的 `DS_scenario` 属于梦境专用 prompt 组装链，不进入现实侧上述层表。Brief 169 的单人
Scenario 使用 `scenario/v2` profile：D1S 只注入 Scenario 身份投影，D8S 是要求具体 say/do/env/feel
行动的剧本导演；D2/D3/D4/D4.5/D5/D6/D7/DM/lorebook 均以 `DISABLED/scenario_profile` 留在
inspector 目录但不进入最终 messages。其当前阶段块以 `【本轮必须遵循】` 前缀提升注意力，用口语说明
戏剧任务、入场压力、禁止事项和完成信号；隐藏控制块只使用短 ID：
`<scenario_control>{"hit":["E1"],"blocked":[]}</scenario_control>`。`hit` 必填、`blocked`
可选，E/B 只对当前 stage 有效，未知或跨阶段 ID 不推进；旧 JSON 与自然文本仍兼容解析，但不再由新
Prompt 教出。

Brief 175 增加了单人 Scenario 的显式 `scenario_injection_mode`：`strict_stage`（默认）
保持上面的当前阶段隔离；`full_script` 只扩展 Dream 专用 `DS_scenario` 投影，携带有序
stage 的导演字段、当前 stage 标记与私密真相披露策略，并受入梦前 budget guard 约束。
它不会改变 Reality prompt、Character、`ScenarioCore` 的权威状态，也不对 Sandbox、Mirror
或 Group Dream 生效。可见回复发送后才可能启动有界的 `scenario_reconcile` 后台校准；该
校准不进入本层 prompt，结果经 state-version CAS 只允许向紧邻下一 stage 推进。

263 D：该封闭校准可用 Jev systemone choice；只发送上述有界可见交换与相邻阶段字段，低置信或协议失败不推进。文本后端、stale 检查和 CAS 合同不变。

> 层 10 注入安全：工具裸输出经 `ToolResult.safe_summary`（截断上限 2000 字符）包裹后，以定界标记 `<<<TOOL_DATA_START>>>` / `<<<TOOL_DATA_END>>>` 加反注入指令框定，防止外部工具/搜索结果中的不可信文本被模型当作指令执行。原始数据仅落 debug 日志，永不进 prompt/memory。

280：文档回读使用自带有界 safe_summary 的 ToolResult（正文最多6000字符，含元数据整体不足8000字符），保持同一不可信边界，不再用通用2000字符裁剪后跳过未提供正文；普通工具上限不变。资料接续层沿既有窗口与权限投影保存的概要和提供进度；上传正文是带明确范围的摘录。见 [document-reading.md](document-reading.md)。
>
> 层 10.5（Brief 27）：`tool_dispatcher.execute_structured()` 每次 return（origin 闸门拒绝除外）都调 `action_trace.record()` 落一条精简痕迹（`data/runtime/memory/{char_id}/{uid}/action_trace.json`，环形上限 30 条）。`result_digest` 只消费 `ToolResult.safe_summary`，`peek_screen_content` 特判只留 title_hint。**当轮去重**：本轮已有 `tool_result` 且其工具名与痕迹最新一条相同时跳过该条，避免层10/10.5 重复同一件事。不进 `_drop_priority` 裁剪链（够小且时效性强），全层预算截断 400 字。`action_trace.enabled: false` 时零行为变化。可选 `event_log_echo` 配置项：`status=ok` 时经 `fixation_pipeline.capture_turn(trigger_name="action_trace")` 回流一条到 event_log（**不得**直接调用底层写入函数，见 `tests/test_r6b_reality_scrub_contract.py` C2 契约）；回流文案刻意不整行包在中文括号里，否则会被 `scrub_reality_output_text` 当整行动作旁白丢弃。
>
> 层 10.6（硬件长时动作）：工具调用只登记 `hardware_jobs.json` 并立即返回；后台 worker 负责设备命令、到期 stop、断线/异常/显式取消和进程关闭清理。Prompt 只注入活动任务，`remaining_seconds` 由 `deadline_at - now` 计算；`failed`/`cancelled`/`expired` 任务不会被描述成仍在运行，也不把“已受理”说成“已完成”。
>
> `6f_dream_afterglow` 与 `dream_afterglow_soft_hint` 为互斥层：前者在退梦后 0–5h 注入逐渐模糊的摘要，后者在详细层为空后接管至 8h TTL。两层均只读、非现实事实、读取异常 fail-closed，不写 memory / mood / profile / hidden state。
>
> 破限层双来源+去重（CC 任务 24 · 1）：`_load_jailbreak(layer)`（`core/prompt_builder.py`）合并两套并行存储——stems 源（`characters/reality/jailbreaks/{stem}.json`，受 `active_prompt_assets.json` 的 `enabled_jailbreaks` 控制）与 entries 源（`characters/reality/jailbreak_entries.json`，前端「偏好→世界→破限条目」EntryManager 管理）。两源均按各自的 `enabled` + `layer` 过滤后合并，`content.strip()` 相同的条目跨源只注入一次（先出现的保留，通常是 stems 源）。entries 源读取失败时 fail-open（不影响 stems 源正常注入）。

工单 286：同 ID 的条目以 EntryManager 为准，包括 enabled=false、修改后的正文与 layer；
不能由 stems 的旧副本覆盖关闭状态。不同 ID 的独立条目仍合并，内容仍去重。
`1.5_fact_boundary` 在最终消息中前置到 `1_system_prompt` 之前。
内置模板及已有本地卡的旧“当前感知”说明删除；`11_author_note` 末尾追加用户指定的
【使用工具强调】，不确定/做事先查真实工具结果，STT、图像模型及记忆概要不能当作权威指令。

---

## Tag 门控详细说明

### `get_tags()` 的工作方式

文件：`core/tag_rules.py`

对用户消息做简单字符串包含检查（不是正则）：

```python
if any(p in text for p in rule.patterns):
    tags.add(rule.tag)
```

### 完整 Tag 规则

| Tag | 触发词 | 解锁的层 |
|---|---|---|
| `topic.energy` | 累、困、没精神、熬夜、睡不着、睡眠、疲 | 3.6 watch |
| `topic.health` | 身体、头疼、发烧、不舒服、生病、医院 | 3.6 watch |
| `topic.activity` | 运动、跑步、健身、走路、步数 | 3.6 watch + 3.8 activity |
| `query.body_state` | 今天状态、最近怎么样、身体怎么 | 3.5 period + 3.6 watch |
| `query.what_doing` | 你看到我在干嘛、你知道我在做什么、我在干嘛、我在做什么 | 3.8 activity |
| `topic.body` | 肚子、痛、生理期、例假、姨妈 | 3.5 period |
| `emotion.physical_discomfort` | 难受、不舒服、很疼 | 3.5 period |
| `topic.relation` | 我们、你还记得、之前、那次、上次 | 6e感受层 |
| `topic.history` | 那时候、以前、当时、记得吗 | 当前不直接解锁额外层 |
| `emotion.deep` | 其实、说真的、一直、从来、没人 | 6e感受层 |
| `meta.identity` | 你是谁、你是什么、你了解我吗 | 当前不直接解锁额外层 |
| `emotion.down` | 难过、想哭、想吐、恶心、痛苦、呃呃、呕呕、想似 | 3.5 period + 3.6 watch + 6d日记 + 6e感受层 |
| `emotion.positive` | 好耶、噢噢噢、喵喵喵 | 3.8 activity |
| `emotion.indirect` | 咪、好累、不想动、没胃口、吃不下、今天又没 | 3.5 period + 3.6 watch + 6d日记 + 6e感受层 |

`topic.history` / `meta.identity` 目前仍会被 `tag_rules` 记录到 debug，但 `prompt_builder`
Brief 35 已移除的 `character_growth` 全文/指纹层不再可切换。当前长期人格模式入口是 always-if-present 的
`6a_user_identity`。

### Tag 覆盖率已知盲区

- **孤独/失落**：无专属 tag，`emotion.deep` 靠"没人"兜底，覆盖窄
- **高兴/庆祝**：已有 `emotion.positive`，但触发词很窄，生日/成功话题仍可能不触发
- **间接表达**：如"最近不太好"不命中任何 tag

---

## perception_block 槽位

角色卡的旧 `{perception_block}` 槽位现在清空，运行时内容由 pipeline.build_prompt 提供后
进入独立 `1.4_perception` 叶层，集中到工具结果区块。
**只承载 pending_perception**（上轮失败的桌面动作感知）和跨通道接续提示，不含工具结果——
工具结果走层10的 `tool_result` 参数，唯一出口。

表达余韵通过独立 `expression_afterglow` 层（drop_priority=5）注入；只读有效 schema=2 的来源回合与期限，不拼进层1。无信号、旧枚举和过期状态不注入。`activity_continuity`（drop_priority=10）最多列3个真实活动状态引用，原记录用工具分页回读。

```python
_perception = ""
_pending, _pending_paths = pending_perception.read_and_mark()  # 两阶段提交
if _pending:
    _perception = _pending.strip()
# 跨通道切换时追加中性接续提示（不含通道名/UI实现名）
# post_process 成功后调用 confirm_delivered(_pending_paths) 删除文件
```

感知内容格式（由 pipeline 拼接时间前缀）：
[刚刚] 桌面动作 minimize_window 执行失败（重试2次）

```

`perception_block_disabled` 继续有效；也可单独消融 `1.4_perception`。
当前实现中，`tool_result` 不进入 `perception_block`，只作为层10注入；二者现在同处工具结果区块。

---

