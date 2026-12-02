"""
节日感知 & 纪念日触发器
角色对特殊日子有自己的感受，不是祝福，是情绪
"""

import logging
from datetime import datetime, date

from core.scheduler.loop import _owner_id, _cfg
from core.character_name_provider import get_char_name
from core.character_context import selected_character_id_or_none


logger = logging.getLogger(__name__)


def _easter(year: int) -> date:
    """高斯算法计算复活节日期"""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _is_holiday_period(today: date | None = None) -> bool:
    """是否在五一或国庆长假期间"""
    today = today or date.today()
    m, d = today.month, today.day
    if m == 5 and 1 <= d <= 5:
        return True
    if m == 10 and 1 <= d <= 7:
        return True
    return False


def _get_today_festival(today: date | None = None, *, char_id: str) -> tuple[str, str] | None:
    today = today or date.today()
    m, d = today.month, today.day
    year = today.year
    char = get_char_name(char_id)

    # 角色私人日期（生日/纪念日）来自当前活跃角色卡（S6 多角色化）。
    # 卡未迁移该字段（值为 None）时回落读全局 config，保持向后兼容。
    # 真实世界节日（万圣节/复活节/Steam 促销等）与角色无关，仍硬编码在下方。
    from core.character_loader import load
    _card = load(char_id)
    _card_ann = getattr(_card, "anniversaries", None) if _card is not None else None
    cfg_anniversaries = _card_ann if _card_ann is not None else _cfg().get("anniversaries", [])
    for ann in cfg_anniversaries:
        if m == ann.get("month") and d == ann.get("day"):
            year_start = ann.get("year_start", year)
            if year < year_start:
                continue
            years = year - year_start
            if years == 0:
                prompt = ann.get("prompt_zero", "").replace("{char}", char)
            else:
                prompt = ann.get("prompt_years", "").replace("{char}", char).replace("{years}", str(years))
            if prompt:
                return (ann.get("key", "anniversary"), prompt)

    # 角色生日：同样优先从活跃角色卡读，未迁移回落 config。
    _card_bday = getattr(_card, "birthday", None) if _card is not None else None
    bday = _card_bday if _card_bday is not None else _cfg().get("character_birthday", {})
    if bday and m == bday.get("month") and d == bday.get("day"):
        prompt = bday.get("prompt", "").replace("{char}", char)
        if prompt:
            return ("character_birthday", prompt)

    # Lunar dates are calculated from the scheduler's local reality date.
    # An unavailable converter is a normal fail-closed miss for this candidate.
    if _is_lunar_date(today, month=7, day=7):
        return ("qixi", "（今天是七夕，空气里有一点和往常不一样的安静。）")

    # 以下节日保留硬编码
    # 白色情人节 3.14
    if m == 3 and d == 14:
        return ("white_valentine", "（你知道今天是白色情人节，没有特别说什么，只是待在这里。）")

    # 万圣节 10.31
    if m == 10 and d == 31:
        return ("halloween", "（外面好像有人在过万圣节，你对这个节日有点好奇。）")

    # 复活节
    easter = _easter(year)
    if today == easter:
        return ("easter", "（今天是复活节，你觉得这个节日有点有趣。）")

    # Steam夏促 6.27
    if m == 6 and d == 27:
        return ("steam_summer", "（Steam好像开始打折了，你不太玩游戏，但还是淡淡地想到她可能会去看看。）")

    # Steam冬促 12.19
    if m == 12 and d == 19:
        return ("steam_winter", "（Steam冬促大概又开始了，你不感兴趣，只是想到了她，于是随口一提。）")

    # 清明 4.4或4.5（简单处理用4.4）
    if m == 4 and d in (4, 5):
        return ("qingming", "（今天是清明，你感觉空气里有点不一样的东西。）")

    # 除夕氛围感知（1月20-31日或2月1-5日，粗略感知"快过年了"）
    if (m == 1 and d >= 20) or (m == 2 and d <= 5):
        return ("spring_eve", "（你感觉年关快到了，街上好像有点不一样的气氛。）")

    return None


def _is_lunar_date(today: date, *, month: int, day: int) -> bool:
    try:
        from lunar_python import Solar

        lunar = Solar.fromYmd(today.year, today.month, today.day).getLunar()
        # lunar_python uses a negative month number for leap months.
        return bool(lunar.getMonth() == month and lunar.getDay() == day)
    except Exception as exc:
        logger.debug("[festival] lunar conversion unavailable: %s", type(exc).__name__)
        return False


def _festival_calendar_source(key: str) -> str:
    if key == "qixi":
        return "chinese_lunar"
    if key in {"anniversary", "character_birthday"}:
        return "character_card"
    return "gregorian"


def propose_festival(ctx: dict | None = None):
    ctx = dict(ctx or {})
    char_id = ctx.get("char_id") if "char_id" in ctx else selected_character_id_or_none()
    if not char_id:
        return None
    cfg = _cfg()
    if not cfg.get("festival", True):
        return None
    now = ctx.get("now_dt") or datetime.now()
    if not (14 <= now.hour < 20):
        return None
    festival = _get_today_festival(now.date(), char_id=char_id)
    if festival is None:
        return None
    if not _owner_id():
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.rhythm import daytime_window_ratio
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    key, prompt = festival
    return TriggerProposal(
        trigger_name="festival",
        urgency=urgency_in_tier(UrgencyTier.WINDOW_EVENT, daytime_window_ratio(now, 14, 20)),
        topic_source="random",
        requires_state=[TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=False,
        char_id=char_id,
        execute=_make_festival_execute(prompt, char_id),
        metadata={
            "autonomy_evidence": [{
                "fact": "calendar_festival",
                "festival_key": key,
                "reality_date": now.date().isoformat(),
                "calendar_source": _festival_calendar_source(key),
            }],
            "autonomy_action_mode": "talk",
        },
    )


def propose_holiday_boost(ctx: dict | None = None):
    ctx = dict(ctx or {})
    char_id = ctx.get("char_id") if "char_id" in ctx else selected_character_id_or_none()
    if not char_id:
        return None
    cfg = _cfg()
    if not cfg.get("holiday_boost", True):
        return None
    now = ctx.get("now_dt") or datetime.now()
    if not _is_holiday_period(now.date()):
        return None
    if not (10 <= now.hour < 22):
        return None
    if not _owner_id():
        return None

    from core.scheduler.gating import TriggerProposal
    from core.scheduler.rhythm import daytime_window_ratio
    from core.scheduler.state_machine import TriggerState
    from core.scheduler.urgency import UrgencyTier, urgency_in_tier

    return TriggerProposal(
        trigger_name="holiday_boost",
        urgency=urgency_in_tier(UrgencyTier.WINDOW_EVENT, daytime_window_ratio(now, 10, 22)),
        topic_source="random",
        requires_state=[TriggerState.QUIET, TriggerState.RESTLESS],
        bypass_state_machine=False,
        char_id=char_id,
        execute=_make_holiday_boost_execute(now.date(), char_id, str(ctx.get("uid") or _owner_id())),
    )


def _register_proposers() -> None:
    from core.scheduler.proposer_registry import register_proposer

    register_proposer("festival", propose_festival)
    register_proposer("holiday_boost", propose_holiday_boost)


_register_proposers()


def _make_festival_execute(prompt: str, char_id: str):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name="festival",
            prompt_factory=lambda: prompt,
            dry_run=dry_run,
            char_id=char_id,
            would_mark=["festival"],
            recall_policy="none",
        )

    return execute


def _make_holiday_boost_execute(today: date, char_id: str, uid: str):
    async def execute(*, dry_run: bool):
        from core.scheduler.execution import execute_prompt

        return await execute_prompt(
            trigger_name="holiday_boost",
            prompt_factory=lambda: _holiday_boost_prompt(today, char_id, uid),
            dry_run=dry_run,
            char_id=char_id,
            would_mark=["holiday_boost"],
            recall_policy="none",
        )

    return execute


def _holiday_boost_prompt(today: date, char_id: str, uid: str) -> str:
    oid = uid
    m = today.month
    holiday_name = "五一" if m == 5 else "国庆"
    context_hint = ""
    if oid:
        try:
            from core.memory.event_log import get_highlights
            highlights = get_highlights(oid, days=2, char_id=char_id)
            context_hint = f"\n{highlights}" if highlights else ""
        except Exception:
            context_hint = ""
    return f"（{holiday_name}假期，你知道她没什么事，理直气壮地来找她。）{context_hint}"
