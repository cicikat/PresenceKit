"""Choices grounded in inventory, previous receipts and the current scene."""
import re

GRANTS = {"lure":"allow_farming", "place_station":"allow_placement", "inspect_chest":"allow_storage",
          "deposit":"allow_storage", "withdraw":"allow_storage", "give":"allow_giving",
          "cook":"allow_cooking", "bake_bread":"allow_cooking", "till":"allow_farming",
          "plant":"allow_farming", "harvest":"allow_farming", "feed":"allow_farming", "breed":"allow_farming"}
FOOD = {"beef", "porkchop", "chicken", "rabbit", "mutton", "cod", "salmon", "potato"}
SEEDS = {"wheat_seeds", "beetroot_seeds", "carrot", "potato"}
FEED = {"cow":{"wheat"}, "sheep":{"wheat"}, "pig":{"carrot","potato","beetroot"},
        "chicken":{"wheat_seeds","beetroot_seeds","melon_seeds","pumpkin_seeds"}}


def validate(action, params):
    required = {
        "breed":{"item","entity_id","partner_id"}, "lure":{"item","entity_id"},
        "place_station":{"item"}, "cook":{"item"}, "plant":{"item"}, "feed":{"item","entity_id"},
        "deposit":{"item","count"}, "withdraw":{"item","count"}, "give":{"item","count"},
    }.get(action, set())
    if action in ("inspect_chest", "deposit", "withdraw") and "box" in params:
        if not isinstance(params["box"], str) or not re.fullmatch("b[0-9a-f]{12}", params["box"]):
            raise ValueError("invalid_box")
        required = required | {"box"}
    if set(params) != required:
        raise ValueError("invalid_fields")
    if "item" in params and (not isinstance(params["item"], str) or not re.fullmatch("[a-z0-9_]{1,64}", params["item"])):
        raise ValueError("invalid_item")
    if "count" in params and (type(params["count"]) is not int or not 1 <= params["count"] <= 64):
        raise ValueError("invalid_count")
    if any(type(params[k]) is not int for k in ("entity_id","partner_id") if k in params):
        raise ValueError("invalid_target")


def options(game):
    stock = {}
    for item in game.get("inventory") or []:
        stock[item["name"]] = stock.get(item["name"], 0) + item["count"]
    blocks = {b["name"] for b in game.get("nearby_blocks", [])}
    for item in sorted(stock.keys() & {"chest","crafting_table","furnace"}):
        yield "place_station", {"item":item}
    chests = game.get("chests", [])
    for chest in chests:
        # Bind even a single choice to the observed box. The nearest chest can
        # change between the model call and the live preflight.
        target = {"box": chest["box"]}
        yield "inspect_chest", target
        for action, items in (("withdraw", chest["contents"]), ("deposit", stock)):
            for item, n in sorted(items.items()):
                for count in sorted({1, min(n,64)}):
                    yield action, {"item":item, "count":count, **target}
    if game.get("owner_visible"):
        for item, n in sorted(stock.items()):
            for count in sorted({1, min(n,64)}):
                yield "give", {"item":item, "count":count}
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
    animals = game.get("animals", [])
    pairs = set()
    for index, animal in enumerate(animals):
        for item in sorted(stock.keys() & FEED.get(animal["name"],set())):
            yield "feed", {"item":item, "entity_id":animal["id"]}
            pen = game.get("pen") or {}
            if pen.get("status") == "succeeded" and (pen.get("site") or {}).get("dimension") == game.get("dimension"):
                yield "lure", {"item":item, "entity_id":animal["id"]}
            if stock[item] < 2 or animal.get("baby") or animal["id"] in pairs:
                continue
            for partner in animals[index+1:]:
                if partner["name"] != animal["name"] or partner.get("baby") or partner["id"] in pairs:
                    continue
                if sum((animal[k]-partner[k])**2 for k in ("x","y","z")) <= 8**2:
                    yield "breed", {"item":item, "entity_id":animal["id"], "partner_id":partner["id"]}
                    pairs.update((animal["id"],partner["id"]))
                    break
