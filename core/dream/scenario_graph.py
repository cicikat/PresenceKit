"""Versioned acyclic stage graphs. Authors define exits, the actor reports local hits."""
from graphlib import TopologicalSorter


def validate(script, ids):
    stages = script["stages"]
    if "graph_version" not in script:
        if any("edges" in stage for stage in stages):
            raise ValueError("edges require graph_version 1")
        return
    if type(script["graph_version"]) is not int or script["graph_version"] != 1:
        raise ValueError("unsupported scenario graph version")
    if len(stages) > 128:
        raise ValueError("too many graph stages")
    links = {}
    for stage in stages:
        edges = stage.get("edges")
        signs = stage.get("exit_signs") or []
        clue = stage.get("clue", "")
        if (not isinstance(edges, list) or len(edges) > 32 or not signs or len(signs) > 99
                or len({s.strip() for s in signs}) != len(signs)):
            raise ValueError(f"节点 {stage['id']} invalid edges or completion signals")
        if (not isinstance(clue, str) or len(clue) > 300 or set("<>") & set(clue)
                or any(t["truth"].strip() in clue for t in script.get("private_truths", []))):
            raise ValueError(f"节点 {stage['id']} invalid graph clue")
        links[stage["id"]] = set()
        allowed = {f"E{i}" for i in range(1, len(signs) + 1)}
        for edge in edges:
            if not isinstance(edge, dict) or edge.keys() - {"to", "on_hit", "priority", "requires", "until"}:
                raise ValueError(f"节点 {stage['id']} invalid graph edge")
            needs = edge.get("requires", [])
            if (not isinstance(edge.get("to"), str) or edge["to"] not in ids
                    or not isinstance(edge.get("on_hit"), str) or edge["on_hit"] not in allowed
                    or type(edge.get("priority", 0)) is not int or abs(edge.get("priority", 0)) > 10000
                    or type(edge.get("until", 1)) is not int or not 1 <= edge.get("until", 1) <= 10000
                    or not isinstance(needs, list) or len(needs) > len(ids)
                    or any(not isinstance(key, str) or key not in ids for key in needs)):
                raise ValueError(f"节点 {stage['id']} invalid graph destination, signal, condition or deadline")
            links[stage["id"]].add(edge["to"])
    # CycleError is a ValueError, handled by the normal draft and entry validators.
    order = reversed(list(TopologicalSorter(links).static_order()))
    reached = {stages[0]["id"]}
    for key in order:
        if key not in reached:
            raise ValueError(f"节点 {key} unreachable graph stage")
        reached.update(links[key])


def _available(edges, visited, turns):
    return [edge for edge in edges if ("until" not in edge or turns < edge["until"])
            and all(key in visited for key in edge.get("requires", []))]


def target(stage, core, hits):
    eligible = (edge for edge in _available(stage["edges"], core.visited, core.stage_turns)
                if edge["on_hit"] in hits)
    return max(eligible, key=lambda edge: edge.get("priority", 0), default={}).get("to")


def projection(script, core):
    visited = set(core.get("visited", []))
    clues = {s["id"]: s["clue"] for s in script["stages"] if s.get("clue") and s["id"] in visited}
    stage = next(s for s in script["stages"] if s["id"] == core["current_stage_id"])
    hint = ""
    if stage["edges"] and not _available(stage["edges"], visited, core.get("stage_turns", 0)):
        hint = "本幕已无可用出口，仍可自由交谈或退出后重新选择路线。"
    elif core.get("advance_blocked_reason") == "no_graph_exit":
        hint = "当前出口已过期或缺少前置线索，请尝试其他行动。"
    return {"version": 1, "clues": [clues[key] for key in core.get("visited", []) if key in clues],
            "hint": hint}
