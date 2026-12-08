"""工单 01 回归：花园跨角色上下文隔离。

合成夹具：角色 A = fixture_character（唯一哨兵），角色 B = fixture_peer（新卡）。
覆盖真实入口：
1. 工具：回合在 A 创建（execute_structured(char_id=A)），执行前 active 切到 B，
   浇水结果与写入仍只归 A，B 花园不得被触碰。
2. 调度：A 的开花事件入队后切 B，propose_garden_bloom 不得为 B 产生提案；
   仍以 A 为当前角色时提案存在，且 execute 显式把 char_id=A 传给 execute_prompt。
3. 调度：A 的每日采后事件（gift）同理不得被 B 消费。
4. 事件无 char_id（legacy 进程级事件）不得被任何角色消费。
5. overflow get_shareable_event：B 无收获时不得读到 A 的哨兵开花事件
   （经 manager.get_shareable_event 的角色路径核对）。
"""

import json
import time
from unittest.mock import patch

import pytest

from tests.fixtures.public_assets import (
    TEST_CHAR_ID,
    TEST_PEER_CHAR_ID,
    install_public_character_cards,
)

CHAR_A = TEST_CHAR_ID
CHAR_B = TEST_PEER_CHAR_ID
SENTINEL_FLOWER = "哨兵花甲"


def _write_active(sandbox, char_id: str) -> None:
    p = sandbox.active_prompt_assets()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"active_character": char_id, "enabled_lorebooks": [], "enabled_jailbreaks": []}),
        encoding="utf-8",
    )


def _garden_growth(sandbox, char_id: str) -> dict:
    path = sandbox.garden(char_id=char_id) / "plants.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v.get("growth", 0) for k, v in data.get("slots", {}).items()}


# ── 1. 工具执行中切卡：Invocation 固定 char_id 不被 active 覆盖 ──────────────

@pytest.mark.asyncio
async def test_water_garden_tool_stays_on_turn_character_after_switch(sandbox):
    install_public_character_cards(sandbox)
    # 情绪引擎是外部边界：A 的心情 → calm 槽，B 的心情 → yandere 槽
    moods = {CHAR_A: "neutral", CHAR_B: "yandere"}
    # 回合属于 A，但工具真正执行时 active 已切到 B
    _write_active(sandbox, CHAR_B)

    from core import tool_dispatcher

    with patch(
        "core.memory.mood_state.get_inner_current",
        side_effect=lambda *, char_id: moods[char_id],
    ):
        outcome = await tool_dispatcher.execute_structured(
            "water_garden", {}, "owner", "owner", False, None,
            origin="assistant_loop", char_id=CHAR_A,
        )

    assert outcome.status == "tool_executed", f"water_garden failed: {outcome}"
    growth_a = _garden_growth(sandbox, CHAR_A)
    growth_b = _garden_growth(sandbox, CHAR_B)
    assert growth_a.get("calm", 0) > 0, f"A garden must be watered, got {growth_a}"
    assert all(v == 0 for v in growth_b.values()), f"B garden must stay untouched, got {growth_b}"


# ── 2. 调度开花事件：产生于 A，不得被 B 消费；execute 绑定 A ────────────────

@pytest.mark.asyncio
async def test_bloom_event_from_a_not_proposed_for_b(sandbox):
    install_public_character_cards(sandbox)
    from core.scheduler.triggers import garden_water as gw

    gw._LAST_BLOOM_EVENTS.clear()
    _write_active(sandbox, CHAR_A)
    bloom = {"type": "bloom", "flower_id": "sentinel_a", "name": SENTINEL_FLOWER}
    with (
        patch.object(gw, "_is_ready", return_value=True),
        patch.object(gw, "_mark"),
        patch.object(gw.garden_manager, "auto_water_tick", return_value={"ok": True, "events": [bloom]}),
    ):
        await gw._check_garden_water()

    # 切到 B 后，A 的事件不得产生以 B 身份发言的提案
    _write_active(sandbox, CHAR_B)
    assert gw.propose_garden_bloom({"now_ts": time.time(), "char_id": CHAR_B}) is None

    # 仍以 A 为当前角色：提案存在，且执行时显式绑定 char_id=A
    proposal = gw.propose_garden_bloom({"now_ts": time.time(), "char_id": CHAR_A})
    assert proposal is not None
    assert proposal.char_id == CHAR_A

    captured = {}

    async def _fake_execute_prompt(**kwargs):
        captured.update(kwargs)
        from core.scheduler.execution import ExecuteResult
        return ExecuteResult(trigger_name="garden_bloom", would_send_prompt="x", dry_run=False, sent=True)

    with patch("core.scheduler.execution.execute_prompt", side_effect=_fake_execute_prompt):
        await proposal.execute(dry_run=False)
    assert captured.get("char_id") == CHAR_A
    gw._LAST_BLOOM_EVENTS.clear()


# ── 3. 每日采后 gift 事件：产生于 A，不得被 B 消费 ───────────────────────────

@pytest.mark.asyncio
async def test_daily_gift_event_from_a_not_proposed_for_b(sandbox):
    install_public_character_cards(sandbox)
    from core.scheduler.triggers import garden_daily as gd

    gd._LAST_DAILY_EVENTS.clear()
    _write_active(sandbox, CHAR_A)
    gift = {
        "type": "harvest_handle", "handle_action": "gift",
        "flower_id": "sentinel_a", "name": SENTINEL_FLOWER, "language": "哨兵花语",
    }
    with (
        patch.object(gd, "_is_ready", return_value=True),
        patch.object(gd, "_mark"),
        patch.object(gd.garden_manager, "daily_check", return_value=[gift]),
    ):
        await gd._check_garden_daily()

    _write_active(sandbox, CHAR_B)
    assert gd.propose_garden_handle_gift({"now_ts": time.time(), "char_id": CHAR_B}) is None

    proposal = gd.propose_garden_handle_gift({"now_ts": time.time(), "char_id": CHAR_A})
    assert proposal is not None
    assert proposal.char_id == CHAR_A
    gd._LAST_DAILY_EVENTS.clear()


# ── 4. 无 char_id 的 legacy 事件不得被消费 ───────────────────────────────────

def test_legacy_event_without_char_id_is_not_proposed(sandbox):
    install_public_character_cards(sandbox)
    from core.scheduler.triggers import garden_water as gw

    gw._LAST_BLOOM_EVENTS.clear()
    gw._LAST_BLOOM_EVENTS.append(
        {"type": "bloom", "flower_id": "legacy", "name": SENTINEL_FLOWER, "received_at": time.time()}
    )
    _write_active(sandbox, CHAR_A)
    assert gw.propose_garden_bloom({"now_ts": time.time(), "char_id": CHAR_A}) is None
    gw._LAST_BLOOM_EVENTS.clear()


# ── 5. get_shareable_event 按角色读取：B 看不到 A 的哨兵收获 ────────────────

def test_shareable_event_scoped_to_character(sandbox):
    from core.garden import manager as garden_manager

    storage_dir = sandbox.garden(char_id=CHAR_A)
    storage_dir.mkdir(parents=True, exist_ok=True)
    (storage_dir / "storage.json").write_text(
        json.dumps({
            "harvest": [{
                "flower_id": "daisy", "status": "fresh", "bloomed_at": time.time(),
            }],
            "vase": [], "history": [],
        }),
        encoding="utf-8",
    )
    assert garden_manager.get_shareable_event(char_id=CHAR_A) is not None
    assert garden_manager.get_shareable_event(char_id=CHAR_B) is None
