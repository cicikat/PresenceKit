"""Freeze the reviewed text projection and public values once per turn."""
from datetime import datetime, timezone

from core.dream import scene_variables, world_loader


class TurnTransforms:
    def __init__(self, state, character):
        self.warnings = []
        self.rules = []
        if state.get("dream_mode") != "sandbox":
            return
        options = world_loader.cast_options(state.get("frozen_world") or "")
        self.rules = options.get("transforms", [])
        if not self.rules:
            return
        from core.config_loader import get_user_display_name
        role = state.get("cast_performance") or {}
        effective = (state.get("session_spec") or {}).get("effective")
        isolated = effective["relationship"] != "reality" if effective else role.get("memory") is False
        char = getattr(character, "name", None) or "本场角色"
        if effective:
            if effective["identity"] in {"full", "npc"}:
                char = role.get("identity") or "本场角色"
            char = effective.get("role_name") or char
        elif isolated and role.get("id") != "immersive":
            char = "本场角色" if role.get("id") == "full" else "临时配角"
        values = (state.get("scene_ui") or {}).get("values", {})
        variables = {}
        for raw in options.get("variables", []):
            var = scene_variables.Variable.model_validate(raw)
            if var.visibility == "public" and var.id in values:
                variables[var.id] = var.display(values[var.id])
        self.names = dict(char=char, user="你" if isolated else get_user_display_name() or "你",
                          time=datetime.now(timezone.utc).strftime("%H:%M"), variables=variables)

    def project(self, text, stage):
        if not self.rules:
            return text
        from core.dream.world_transforms import apply
        result, warnings = apply(text, self.rules, stage, **self.names)
        self.warnings.extend(warnings)
        if not result.strip():
            self.warnings.append(dict(stage=stage, index=0, reason="invalid"))
            return text
        return result
