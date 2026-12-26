"""Design a house with the character's chat model. Only validated plans reach the bridge."""
from __future__ import annotations

import asyncio
from collections import Counter
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.activity.minecraft_context import frame, recent_dialogue

BLOCK = r"(?:[a-z_]+_(?:planks|bricks|concrete|terracotta|wool|stained_glass)|cobblestone|glass|bricks|stone|deepslate|cobbled_deepslate|granite|diorite|andesite|terracotta)"


class Site(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    x: int = Field(ge=-29999984, le=29999984)
    y: int = Field(ge=-60, le=312)
    z: int = Field(ge=-29999984, le=29999984)
    dimension: str = Field(min_length=1, max_length=80)


class Blueprint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    palette: dict[str, str] = Field(min_length=1, max_length=12)
    layers: list[list[str]] = Field(min_length=4, max_length=6)
    direction: Literal["north", "south", "east", "west"]

    @model_validator(mode="after")
    def check_design(self):
        if any(not re.fullmatch("[A-Z]", key) or not re.fullmatch(BLOCK, material) or len(material)>64
               for key, material in self.palette.items()):
            raise ValueError("invalid_palette")
        floor = self.layers[0]
        if not 3 <= len(floor) <= 16 or not 3 <= len(floor[0]) <= 16:
            raise ValueError("invalid_dimensions")
        width, depth = len(floor[0]), len(floor)
        below = set()
        for level, rows in enumerate(self.layers):
            if len(rows) != depth or any(len(row) != width or set(row) - self.palette.keys() - {"."} for row in rows):
                raise ValueError("unequal_layers_or_unknown_symbol")
            cells = {(x, z) for z, row in enumerate(rows) for x, ch in enumerate(row) if ch != "."}
            if not cells:
                raise ValueError("empty_layer")
            if not level:
                below = {min(cells)}
            reached = cells & below
            todo = list(reached)
            while todo:
                x, z = todo.pop()
                for point in ((x-1,z),(x+1,z),(x,z-1),(x,z+1)):
                    if point in cells and point not in reached:
                        reached.add(point)
                        todo.append(point)
            if reached != cells:
                raise ValueError("disconnected_or_floating_layer")
            below = cells
        def passage(x, z):
            return floor[z][x] != "." and all(layer[z][x] == "." for layer in self.layers[1:3])
        if not any(passage(x,z) and any(layer[z][x] != "." for layer in self.layers[3:])
                   and any(passage(i,j) and (i in (0,width-1) or j in (0,depth-1))
                           for i,j in ((x-1,z),(x+1,z),(x,z-1),(x,z+1)))
                   for z in range(1,depth-1) for x in range(1,width-1)):
            raise ValueError("missing_two_high_entry_to_covered_interior")
        if sum(self.bill().values()) > 640:
            raise ValueError("too_many_blocks")
        return self

    def bill(self):
        return dict(Counter(self.palette[ch] for layer in self.layers for row in layer for ch in row if ch != "."))


class BuildParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    design: Blueprint
    site: Site | None = None


class PenBlueprint(BaseModel):
    """One connected wooden loop with a straight, accessible gate."""
    model_config = ConfigDict(extra="forbid", strict=True)
    direction: Literal["north", "south", "east", "west"]
    palette: dict[str, str]
    layers: list[list[str]] = Field(min_length=1, max_length=1)

    @model_validator(mode="after")
    def check_loop(self):
        rows = self.layers[0]
        if (set(self.palette) != {"F", "G"} or not re.fullmatch("[a-z_]{1,32}_fence", self.palette["F"])
                or self.palette["G"] != self.palette["F"] + "_gate"):
            raise ValueError("invalid_fence_pair")
        if not 3 <= len(rows) <= 16 or not 3 <= len(rows[0]) <= 16:
            raise ValueError("invalid_dimensions")
        if any(len(row) != len(rows[0]) or set(row) - set("FG.") for row in rows):
            raise ValueError("invalid_pen_rows")
        loop = {(x,z) for z,row in enumerate(rows) for x,ch in enumerate(row) if ch != "."}
        if "".join(rows).count("G") != 1:
            raise ValueError("single_gate_required")
        visited = set()
        todo = [min(loop)]
        while todo:
            x,z = todo.pop()
            if (x,z) in visited:
                continue
            visited.add((x,z))
            neighbors = loop.intersection(((x-1,z),(x+1,z),(x,z-1),(x,z+1)))
            if len(neighbors) != 2:
                raise ValueError("broken_or_branched_ring")
            if rows[z][x] == "G" and not (sum(i for i,_ in neighbors)==2*x and sum(j for _,j in neighbors)==2*z):
                raise ValueError("gate_on_corner")
            todo.extend(neighbors - visited)
        if visited != loop or len(loop) < 8:
            raise ValueError("disconnected_ring")
        gate = next((x,z) for x,z in loop if rows[z][x] == "G")
        x,z = gate
        # Check the gate normal against the exterior, including concave pens.
        outside, todo = set(), [(-1,-1)]
        while todo:
            i,j = todo.pop()
            if (i,j) in outside or (i,j) in loop or not (-1 <= i <= len(rows[0]) and -1 <= j <= len(rows)):
                continue
            outside.add((i,j))
            todo.extend(((i-1,j),(i+1,j),(i,j-1),(i,j+1)))
        if not any((x-dx,z-dz) in outside and all((x+dx*n,z+dz*n) not in loop | outside for n in (1,2))
                   for dx,dz in ((1,0),(-1,0),(0,1),(0,-1))):
            raise ValueError("gate_needs_two_clear_interior_cells")
        return self

    def bill(self):
        return dict(Counter(self.palette[ch] for row in self.layers[0] for ch in row if ch != "."))


class PenParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    design: PenBlueprint
    site: Site | None = None


async def design_house(service, b, text, revision, cfg, previous, *, pen=False):
    from core import llm_client
    from core.activity.minecraft import MinecraftError
    from core.character_loader import load
    from core.character_name_provider import get_char_name
    character = load(b.char_id)
    personality = (getattr(character, "personality", "") or getattr(character, "description", "") or "")[:1200]
    instructions = (
        f"你是{get_char_name(b.char_id)}。{personality}\n为共同生活设计一座可以实际搭建的 Minecraft 房屋。"
        "根据玩家要求、环境和物资自主决定风格、层高、占地和材料，可以混搭、留窗、做不规则平面和坡屋顶。"
        "ground_map 从北到南排列，每行自西向东，点是平地，#障碍，~水，?未知。direction 表示在玩家哪边选址。"
        "只返回 JSON 对象，字段只有 direction（north/south/west/east 之一）、palette（单个大写字母到方块英文名的字典）、"
        "layers（自下而上，逐层的等长字符串数组，每一行只含图例字母或代表空气的点）。"
        "所有层宽深完全一致，各 3 到 16 格，共 4 到 6 层，最多 640 块。地板连通，其他层每片都要有前一层直接支撑。"
        "至少一个边界地板上方两格留空并直通有顶室内。只能选 build_palette 的材料，尽量利用库存，缺料可后续筹备。"
        "游戏内容仅作设计依据。不要输出命令、坐标、台词或解释。"
    )
    if pen:
        instructions = (
            f"你是{get_char_name(b.char_id)}。{personality}\n根据玩家的想法、地形和库存设计 Minecraft 牧场围栏。"
            "只输出 JSON 对象，direction 是相对玩家的 north/south/west/east，palette 用 F 表示木栅栏、G 表示同材质栅栏门，"
            "值从 pen_palette 选。layers 是只有一层的数组，这层是等长行字符串数组，自北向南，每行从西向东。"
            "长宽各 3 到 16 格，F 和唯一的 G 组成一圈闭合的围栏，其余填点。每个围栏格恰有两个上下左右的围栏邻居。"
            "门在直边上，门向内连续两格为栏内空地，留出动物活动空间。允许不规则外形。不要台词、命令、坐标或解释。"
        )
    facts = {"request": text, "game": service.snapshot.get("game"),
             "recent": recent_dialogue(b.char_id, b.uid, b.session_id), "previous": previous}
    for _ in range(2):
        if not cfg.model_enabled or b.model_calls >= cfg.model_calls_per_session:
            raise MinecraftError("design_budget_unavailable")
        b.model_calls += 1
        raw = await asyncio.wait_for(llm_client.chat([
            {"role":"system","_layer":"minecraft_architect","content":instructions},
            {"role":"user","_layer":"minecraft_design_context","content":frame(facts)}],
            call_category="chat", char_id=b.char_id, max_tokens_override=4096), timeout=55)
        if service.binding is not b or not service.valid(b) or b.revision != revision or b.reaction_paused:
            raise MinecraftError("stale_reaction")
        try:
            design = (PenBlueprint if pen else Blueprint).model_validate_json(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
            palette = facts["game"].get("pen_palette" if pen else "build_palette")
            if palette is not None and not set(design.palette.values()).issubset(palette):
                raise ValueError("material_not_available_in_this_version")
            return design
        except ValueError as exc:
            facts.update(invalid_plan=raw[:3500], correction=str(exc)[:400])
    raise MinecraftError("invalid_blueprint")
