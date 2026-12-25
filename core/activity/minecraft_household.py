"""Choices grounded in inventory, previous receipts and the current scene."""
import re

GRANTS = {"place_station":"allow_placement", "inspect_chest":"allow_storage",
          "deposit":"allow_storage", "withdraw":"allow_storage", "give":"allow_giving",
          "cook":"allow_cooking", "bake_bread":"allow_cooking", "till":"allow_farming",
          "plant":"allow_farming", "harvest":"allow_farming", "feed":"allow_farming"}
FOOD = {"beef", "porkchop", "chicken", "rabbit", "mutton", "cod", "salmon", "potato"}
SEEDS = {"wheat_seeds", "beetroot_seeds", "carrot", "potato"}
FEED = {"cow":{"wheat"}, "sheep":{"wheat"}, "pig":{"carrot","potato","beetroot"},
        "chicken":{"wheat_seeds","beetroot_seeds","melon_seeds","pumpkin_seeds"}}


def validate(action, params):
    required = {
        "place_station":{"item"}, "cook":{"item"}, "plant":{"item"}, "feed":{"item","entity_id"},
        "deposit":{"item","count"}, "withdraw":{"item","count"}, "give":{"item","count"},
    }.get(action, set())
    if set(params) != required:
        raise ValueError("invalid_fields")
    if "item" in params and (not isinstance(params["item"], str) or not re.fullmatch("[a-z0-9_]{1,64}", params["item"])):
        raise ValueError("invalid_item")
    if "count" in params and (type(params["count"]) is not int or not 1 <= params["count"] <= 64):
        raise ValueError("invalid_count")
    if "entity_id" in params and type(params["entity_id"]) is not int:
        raise ValueError("invalid_target")


def options(game):
    stock = {}
    for item in game.get("inventory") or []:
        stock[item["name"]] = stock.get(item["name"], 0) + item["count"]
    blocks = {b["name"] for b in game.get("nearby_blocks", [])}
    for item in sorted(stock.keys() & {"chest","crafting_table","furnace"}):
        yield "place_station", {"item":item}
    chest = game.get("storage")
    if chest:
        yield "inspect_chest", {}
    for action, items in (("deposit", stock if chest else {}), ("give", stock if game.get("owner_visible") else {}),
                          ("withdraw", (chest or {}).get("contents", {}))):
        for item, n in sorted(items.items()):
            for count in sorted({1, min(n,64)}):
                yield action, {"item":item, "count":count}
    if "furnace" in blocks:
        for item in sorted(stock.keys() & FOOD):
            yield "cook", {"item":item}
    if stock.get("wheat",0) >= 3 and "crafting_table" in blocks:
        yield "bake_bread", {}
    if any(k.endswith("_hoe") for k in stock):
        yield "till", {}
    if "farmland" in blocks:
        for item in sorted(stock.keys() & SEEDS):
            yield "plant", {"item":item}
    if any(b["name"] in {"wheat","carrots","potatoes","beetroots"} and
           str(b.get("age")) == ("3" if b["name"]=="beetroots" else "7") for b in game.get("nearby_blocks", [])):
        yield "harvest", {}
    for animal in game.get("animals", []):
        for item in sorted(stock.keys() & FEED.get(animal["name"],set())):
            yield "feed", {"item":item, "entity_id":animal["id"]}
