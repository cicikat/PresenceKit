"""今日动向人话摘要（桌面 v5 Phase 3A-3）。

选择：**新增 ``GET /moments/today`` 独立端点**，不扩展现有 flow 投影。
理由：后端目前没有面向桌面的 flow HTTP 投影端点（桌面 SubFlow 消费的是
状态/事件类接口），新端点可以冻结一份小而明确的契约（kind/at/title/summary），
不污染既有接口形状；桌面 Phase 0.3 后续按本契约切换即可。

只汇总真实事件，来源全部是已有落盘真值：
- 今日日记（``yexuan_inner_diary/{date}.md`` 存在且当日修改）
- 今日新建/更新的 ``chat_artifacts`` 产物（索引 created_at/updated_at）
- 今日新建/更新的创作空间（studio_spaces 存储 updated_at）

今日无动态返回空列表，不编造。
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

from core.sandbox import get_paths
from core.studio_spaces import _require_scope, spaces_updated_between
from core.tools import chat_artifacts


def _day_bounds(now: datetime) -> tuple[float, float]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp(), start.timestamp() + 24 * 3600


def _diary_moment(char_id: str, date_str: str, start_ts: float, end_ts: float) -> dict | None:
    path: Path = get_paths().yexuan_inner_diary(char_id=char_id) / f"{date_str}.md"
    if not path.exists():
        return None
    try:
        mtime = path.stat().st_mtime
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if not (start_ts <= mtime < end_ts):
        return None
    title = ""
    for line in content.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            title = stripped[:40]
            break
    return {
        "kind": "diary",
        "at": mtime,
        "title": title or "今天的日记",
        "summary": f"写下了 {date_str} 的日记",
        "ref": date_str,
    }


def list_today_moments(*, user_id: str, char_id: str, now: datetime | None = None) -> dict[str, Any]:
    uid, cid = _require_scope(user_id, char_id)
    now = now or datetime.now().astimezone()
    start_ts, end_ts = _day_bounds(now)
    date_str = now.strftime("%Y-%m-%d")
    moments: list[dict[str, Any]] = []

    diary = _diary_moment(cid, date_str, start_ts, end_ts)
    if diary is not None:
        moments.append(diary)

    for record in chat_artifacts.list_owner_visible_records(uid=uid, char_id=cid, limit=50):
        created = float(record.get("created_at") or 0)
        updated = float(record.get("updated_at") or created)
        stamp = max(created, updated)
        if start_ts <= stamp < end_ts:
            moments.append({
                "kind": "artifact",
                "at": stamp,
                "title": str(record.get("filename") or ""),
                "summary": "完成了一件新作品" if updated == created else "更新了一件作品",
                "ref": str(record.get("id") or ""),
            })

    for space in spaces_updated_between(
        user_id=uid, char_id=cid, start_ts=start_ts, end_ts=end_ts,
    ):
        created = float(space.get("created_at") or 0)
        updated = float(space.get("updated_at") or created)
        moments.append({
            "kind": "space",
            "at": max(created, updated),
            "title": str(space.get("name") or ""),
            "summary": "新建了创作空间" if updated == created else "更新了创作空间",
            "ref": str(space.get("id") or ""),
        })

    moments.sort(key=lambda m: m["at"], reverse=True)
    for moment in moments:
        moment["at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(moment["at"]))
    return {"date": date_str, "moments": moments}
