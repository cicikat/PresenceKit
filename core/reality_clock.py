"""Shared presentation clock for Reality chat and get_time (not scheduling)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.prompt_language import choose


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def current_time() -> str:
    from core.config_loader import get_config

    chat = get_config().get("chat")
    configured = chat.get("timezone") if isinstance(chat, dict) else None
    name = configured.strip() if isinstance(configured, str) else ""
    now = _utc_now()
    source = choose("服务器本地", "server local")
    if not name or name.lower() == "local":
        now = now.astimezone()
    else:
        try:
            fixed = re.fullmatch(r"UTC([+-])([01][0-9]|2[0-3]):([0-5][0-9])", name)
            if fixed:
                offset = timedelta(hours=int(fixed[2]), minutes=int(fixed[3]))
                zone = timezone(offset if fixed[1] == "+" else -offset)
                source = choose("指定偏移", "configured offset")
            elif name == "UTC":
                zone = timezone.utc
                source = choose("指定时区", "configured zone")
            else:
                zone = ZoneInfo(name)
                source = name
            now = now.astimezone(zone)
        except (ValueError, OSError, ZoneInfoNotFoundError):
            now = now.astimezone()
            source = choose("时区不可用，服务器本地", "zone unavailable; server local")
    offset = now.strftime("%z")
    stamp = choose(now.strftime("%Y年%m月%d日 %H:%M 星期") + "一二三四五六日"[now.weekday()],
                   now.strftime("%Y-%m-%d %H:%M ") + ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[now.weekday()])
    return f"{stamp} ({source}, UTC{offset[:3]}:{offset[3:]})"
