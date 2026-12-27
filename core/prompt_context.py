"""
Prompt 构建的只读输入 DTO、层注册表与组装状态。

原 core/prompt_builder.py 拆分（三大巨型模块拆分工单 Phase 2）：
build() 的 40+ 散落参数按语义收拢为 PromptContext；层注册表
KNOWN_LAYERS、结果类型 PromptBuildResult 与组装期可变状态
PromptAssembly 落在这里。本模块只定义数据结构，不组装任何消息。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, NamedTuple

from core.data_paths import DEFAULT_CHAR_ID

if TYPE_CHECKING:
    from core.character_loader import Character

class PromptLayer(NamedTuple):
    """一个已注册 prompt 层条目；NamedTuple 与历史 (层名, 说明) tuple 完全等价。"""

    name: str
    description: str

# ─────────────────────────────────────────────────────────────────────────────
# 层级消融开关（CC 任务 23 · B6）：覆盖全部 build() 中出现的 _layer 字面量。
# perception_block_disabled 仍兼容；运行时内容现在走独立叶层。
#
# 原位于 prompt_builder.py 文件末尾（避免与按 src.find('"layer_name"') 定位
# messages.append() 代码块的测试发生字符串误命中）；Phase 2 拆分后随注册表
# 迁入本模块，条目顺序与文案逐字不变。
# ─────────────────────────────────────────────────────────────────────────────
KNOWN_LAYERS: list[PromptLayer] = [
    PromptLayer('0_jailbreak', '破限预设 layer=0'),
    PromptLayer('1_system_prompt', '角色存在性定义与角色卡规则 + 不确定时自己查的提醒（不可消融）'),
    PromptLayer('1.4_perception', '待确认动作结果与跨通道接续（原感知槽位）'),
    PromptLayer('1.5_fact_boundary', '现实信息事实边界句（含过时生活数据确认）'),
    PromptLayer('1.6_speaker_boundary', '说话人边界提示（本轮含引用/转述时才注入，批次 06 收口）'),
    PromptLayer('2_char_desc', '角色描述 + 性格 + 情境'),
    PromptLayer('2.2_stage_presence', '群聊在场成员提醒'),
    PromptLayer('2_jailbreak', '破限预设 layer=2'),
    PromptLayer('2.5_time', '当前时间'),
    PromptLayer('2.55_last_seen', '上次说话时间差'),
    PromptLayer('2.56_relationship_span', '相识日期事实（仅长期/关系层问题）'),
    PromptLayer('3_relation', '与该用户的关系'),
    PromptLayer('3.5_period', '生理期感知（tagged）'),
    PromptLayer('3.6_watch', 'watch 睡眠数据摘要（tagged）'),
    PromptLayer('3.7_sensor', '手机传感器摘要'),
    PromptLayer('3.75_heart_rate', '手表实时心率（HDS，30秒新鲜度且许可读取）'),
    PromptLayer('3.8_activity', '桌宠屏幕活动快照（tagged）'),
    PromptLayer('3.9_screen_awareness', '桌面实时感知摘要'),
    PromptLayer('4_group_context', '群聊上下文'),
    PromptLayer('4.2_stage_transcript', 'Stage 共享对话 transcript'),
    PromptLayer('5_profile', '用户画像'),
    PromptLayer('5_profile_pref', '用户偏好/习惯类事实'),
    PromptLayer('5.1_user_facts', '本角色用户信息'),
    PromptLayer('5.2_reminders', '待办备忘录'),
    PromptLayer('6i_self_agent_md', '角色自己写的 self/AGENT.md 工作习惯（self-authored，低于系统安全与用户指令）'),
    PromptLayer('5.5_lore', '世界书条目'),
    PromptLayer('6a_user_identity', '用户稳定行为模式'),
    PromptLayer('6b_event_search', '相关往事（event_log 语义搜索）'),
    PromptLayer('6b_life_events', '生活事件账本（日常碎屑与轻量约定）'),
    PromptLayer('6b_reality_timeline', '近期现实时间线（近7天健康/状态/事件紧凑视图）'),
    PromptLayer('6i_character_reference_notes', 'Character-owned keyword reference notes'),
    PromptLayer('6b_memory_dossiers', '角色主题记忆档案（当前理解 + 未整理新证据）'),
    PromptLayer('6c_episodic', '情景记忆片段（含 fallback，两者共用此层名）'),
    PromptLayer('mid_term', '过去 12 小时事件压缩视图'),
    PromptLayer('6d_diary_context', '用户近期日记（tagged）'),
    PromptLayer('6e_inner_diary', '角色昨天的日记（事件层 + 感受层）'),
    PromptLayer('web_recall', '向量库 X3 web 资料召回'),
    PromptLayer('6f_dream_afterglow', '梦境余韵详细层'),
    PromptLayer('dream_afterglow_soft_hint', '梦境余韵软提示'),
    PromptLayer('6g_dream_impression', '梦境印象回流'),
    PromptLayer('6h_rumination_cues', '夜间反刍软挂念提示（可选轻量跟进）'),
    PromptLayer('coplay_context', '陪玩模式 active 时的游戏进度/动态 + 剧透压制约束'),
    PromptLayer('coplay_residue_soft_hint', '陪玩结束后 4 小时内的软提示'),
    PromptLayer('coplay_recall', '聊天提到玩过的游戏时回忆上次游玩摘要'),
    PromptLayer('7_mes_example_item', '对话示例（few-shot）'),
    PromptLayer('9_history', '短期对话历史（关闭将严重改变行为）'),
    PromptLayer('9_anti_repeat', '跨轮开头去同质软约束'),
    PromptLayer('9.5_episodic_top', '最相关情景记忆置顶一条'),
    PromptLayer('10_tool_result', '本轮工具执行结果'),
    PromptLayer('10.5_action_trace', '工具动作痕迹：你最近做过的操作（跨轮回忆，不进裁剪链）'),
    PromptLayer('10.6_hardware_jobs', '当前硬件后台动作状态与系统计算的剩余时间'),
    PromptLayer('11_tool_grounding', '本轮明确工具意图的事实闸（不可消融）'),
    PromptLayer('anti_collapse_hint', '反坍缩提示：长度/分段维度合并，各自持久化倒计时 hint_rounds 轮'),
    PromptLayer('stream_collapse_hint', '流式路径反坍缩软降级提示（ACT-2）：上一轮命中一次性信号，读到即消费清除'),
    PromptLayer('11_author_note', "Author's Note 人设核心提醒"),
    PromptLayer('11_jailbreak', '破限预设 layer=11'),
    PromptLayer('11.5_post_history', '酒馆卡历史之后约束层'),
    PromptLayer('11.7_pinned_facts', '用户特意提过要记住的事'),
    PromptLayer('12_time_hint', '时间提示（gap≥10分钟）'),
    PromptLayer('10.6_pending_material', '待评估的用户上传资料'),
    PromptLayer('10.7_recent_material', '近期已读资料接续'),
    PromptLayer('10.8_recent_tool_results', '主动工具历史结果'),
    PromptLayer('10.9_pinned_tool_results', '临时驻留工具结果'),
    PromptLayer('12_turn_context', '本轮结构化上下文：引用回复核验渲染与媒体/上传/ASR 等非用户正文上下文（只在本层，绝不落盘为用户正文）'),
    PromptLayer('12_user_message', '用户当前消息（不可消融）'),
]

@dataclass(frozen=True)
class PromptContext:
    """build() 的全部输入，按语义分段；字段名/默认值与原 build() 签名一一对应。

    角色设定: character / char_id
    会话与历史: user_id / user_message / history / group_context /
        stage_presence / stage_transcript / stage_transcript_private /
        continuity_messages / current_time
    关系与画像: relation / profile / user_identity_text / user_facts_text /
        fact_text / relationship_span_text
    记忆召回: event_search_result / episodic_result / episodic_fallback_result /
        episodic_top_bucket / memory_dossier_context / mid_term_context /
        diary_context / lore_entries / web_recall_result / web_recall_hits
    状态、感知与活动: perception_block / reminders / tags /
        suppress_emotional_recall / dream_impression_text /
        action_trace_entries / hardware_jobs_text / self_agent_md_snapshot
    陪玩: coplay_context_text / coplay_residue_text / coplay_recall_text
    工具结果与输出控制: tool_result / tool_result_status /
        tool_result_generated_at / tool_call_required / required_tool_names /
        author_note_extra
    """

    character: Character
    user_id: str
    user_message: str
    history: list[dict]
    relation: dict
    profile: dict
    group_context: list[dict]
    user_identity_text: str = ""
    event_search_result: str = ""
    lore_entries: list[str] | None = None
    character_reference_notes: list[str] | None = None
    tool_result: str | None = None
    perception_block: str = ""
    author_note_extra: str = ""
    current_time: str = ""
    reminders: list | None = None
    diary_context: str = ""
    episodic_result: str = ""
    episodic_fallback_result: str = ""
    episodic_top_bucket: str = ""
    relationship_span_text: str = ""
    memory_dossier_context: str = ""
    mid_term_context: str = ""
    # 批次 01：Session Working Memory 的 Thread Anchor 文本（§2.4），
    # 由 reality_context 产出、pipeline 透传，空串 = 不注入。
    thread_anchor_text: str = ""
    reading_continuation: str = ""
    tags: set[str] | None = None
    dream_impression_text: str = ""
    voice_private: bool = False
    char_id: str = DEFAULT_CHAR_ID
    user_facts_text: str = ""
    fact_text: str = ""
    stage_presence: str = ""
    stage_transcript: str = ""
    stage_transcript_private: bool = False
    suppress_emotional_recall: bool = False
    web_recall_result: str = ""
    web_recall_hits: list | None = None
    action_trace_entries: list[dict] | None = None
    coplay_context_text: str = ""
    coplay_residue_text: str = ""
    coplay_recall_text: str = ""
    tool_result_status: str | None = None
    tool_result_generated_at: float | None = None
    tool_call_required: bool = False
    required_tool_names: list[str] | set[str] | tuple[str, ...] = ()
    hardware_jobs_text: str = ""
    continuity_messages: list[dict] | None = None
    self_agent_md_snapshot: dict | None = None
    reply_context: dict | None = None
    turn_context_texts: list[str] | tuple[str, ...] | None = None
    # 批次 06：Turn Interpretation 与未入选候选，只进组装记录不进 prompt。
    turn_interpretation: dict | None = None
    assembly_rejected: list | None = None
    typed_evidence: list | None = None
    curator_context: dict | None = None

@dataclass(frozen=True)
class PromptBuildResult:
    """build_from_context() 的结构化结果；可像 (messages, debug_info) 一样解包。"""

    messages: list[dict]
    debug_info: dict

    def __iter__(self):
        yield self.messages
        yield self.debug_info

@dataclass
class PromptAssembly:
    """组装期可变状态：各层 builder 共享的草稿与预计算结果。

    load_jailbreak / load_style_hint / format_realtime_awareness /
    format_afterglow_soft_hint 在 build() 入口从 core.prompt_builder
    门面模块全局解析后注入——测试对门面的 monkeypatch 因此继续穿透
    到拆分后的各层 builder，不静默失效。
    """

    ctx: PromptContext
    messages: list[dict] = field(default_factory=list)
    tags: set[str] = field(default_factory=set)
    user_name: str = ""
    user_pronoun: str = ""
    ablation: dict = field(default_factory=dict)
    msg_gap_secs: float | None = None
    s2_prefix: str | None = None
    realtime_awareness: str = ""
    load_jailbreak: Callable[..., str] = lambda *a, **k: ""
    load_style_hint: Callable[..., str] = lambda *a, **k: ""
    format_realtime_awareness: Callable[..., str] = lambda *a, **k: ""
    format_afterglow_soft_hint: Callable[..., str] = lambda *a, **k: ""
