"""Composable DataPaths accessor implementations; methods retain legacy contracts."""
from __future__ import annotations
import logging, os, re, shutil
from datetime import datetime
from pathlib import Path
from core.data_path_primitives import CharacterIdError, character_id_collision_key, safe_character_id, safe_user_id, checked_character_path as _checked_character_path
from core.test_data_guard import assert_production_identity_allowed
from core._data_paths_shared import _DEFAULT_CHAR_ID, _safe_authored_component, _USERDATA_ROOT, _BUNDLED_ROOT, _CONFIG_PATH, _LAYOUT_CHARACTER_INNER, _LAYOUT_REALITY, _LAYOUT_DREAM, DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

class DreamPathsAccessor:
        def dream_group_transition_audit(self, group_id: str) -> Path:
            """Append-only, non-semantic transition audit for one Dream Stage group."""
            return self.dream_group_dir(group_id=group_id) / "transition_audit.jsonl"
        def dreams_tmp_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "tmp")
        def dreams_archive_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "archive")
        def dreams_summaries_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "summaries")
        def dreams_impressions_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "impressions")
        def dreams_postcards_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "postcards")
        def dreams_exit_lifecycle_path(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Sanitized per-character lifecycle ledger for solo Dream after-exit talk."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "exit_lifecycle.json")
        def dreams_scenario_progress_audit_path(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Bounded, text-free Scenario progression audit ledger."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", safe_character_id(char_id), "scenario_progress_audit.json")
        def dreams_invariants_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "dreams", char_id, "invariants")
        def dream_state_path(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", char_id, "state", safe_user_id(user_id), "dream_state.json")
        def dream_rpg_session_path(self, user_id: str | int, dream_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """RPG session root; later briefs add event/dice/transcript ledgers beside it."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", safe_character_id(char_id), "rpg", safe_user_id(user_id), safe_user_id(dream_id), "session.json")
        def dream_rpg_archive_path(self, user_id: str | int, dream_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", safe_character_id(char_id), "rpg_archive", safe_user_id(user_id), safe_user_id(dream_id), "transcript.jsonl")
        def dream_rpg_archive_metadata_path(self, user_id: str | int, dream_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", safe_character_id(char_id), "rpg_archive", safe_user_id(user_id), safe_user_id(dream_id), "metadata.json")
        def dream_rpg_archive_owner_dir(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", safe_character_id(char_id), "rpg_archive", safe_user_id(user_id))
        def dream_settings_path(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", char_id, "settings", safe_user_id(user_id) + ".json")
        def dream_hud_state_path(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "dreams", char_id, "state", safe_user_id(user_id), "dream_hud_state.json")
        def coplay_state_path(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "coplay", char_id, "state", safe_user_id(user_id), "coplay_state.json")
        def coplay_games_root(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """data/runtime/coplay/{char_id}/games/{uid}/ — parent of all per-game dirs (Brief 42 listing)."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "coplay", char_id, "games", safe_user_id(user_id))
        def coplay_game_dir(self, user_id: str | int, game_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """data/runtime/coplay/{char_id}/games/{uid}/{game_id}/ — game_state.json + log.md (Brief 41/42).

            game_id can contain ':' (e.g. "steam:123", from core.coplay.watcher) which
            is illegal in a Windows path segment — sanitize before it ever reaches _p().
            """
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            safe_game_id = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(game_id)).strip(". ") or "unknown"
            return self.coplay_games_root(user_id, char_id=char_id) / safe_game_id
        def coplay_game_state_path(self, user_id: str | int, game_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self.coplay_game_dir(user_id, game_id, char_id=char_id) / "state.json"
        def coplay_afterglow_path(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Brief 42 — session 结束后的软提示残留（纯文本 TTL，不挂 hidden_state）。"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "coplay", char_id, "afterglow", f"{safe_user_id(user_id)}.json")
        def coplay_game_log_path(self, user_id: str | int, game_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self.coplay_game_dir(user_id, game_id, char_id=char_id) / "log.md"
        def dream_worlds_dir(self) -> Path:
            if self.mode == "test":
                return self._base / "dream_worlds"
            primary = self.user_dream_worlds_dir()
            return primary if primary.exists() else self.bundled_dream_seed_dir() / "worlds"
        def dream_world_read_dirs(self) -> tuple[Path, Path | None]:
            if self.mode == "test":
                return self._base / "dream_worlds", None
            return self.user_dream_worlds_dir(), self.bundled_dream_seed_dir() / "worlds"
        def dream_presets_dir(self) -> Path:
            if self.mode == "test":
                return self._base / "dream_presets"
            primary = self.user_dream_presets_dir()
            return primary if primary.exists() else self.bundled_dream_preset_seed_dir()
        def dream_preset_read_dirs(self) -> tuple[Path, Path | None]:
            if self.mode == "test":
                return self._base / "dream_presets", None
            return self.user_dream_presets_dir(), self.bundled_dream_preset_seed_dir()
        def dream_scenarios_dir(self) -> Path:
            """Backward-compatible alias for the canonical scenario write root."""
            if self.mode == "test":
                return self._base / "dream" / "scenarios"
            return self.user_dream_scenarios_dir()
        def dream_scenario_read_dirs(self) -> tuple[Path, None]:
            return self.dream_scenarios_dir(), None
        def default_dream_world_template_dir(self) -> Path:
            return self.bundled_dream_seed_dir() / "worlds" / "_default"
        def dream_prompt_layer_ablation(self) -> Path:
            """Runtime config: Dream-only prompt layer ablation switches."""
            return self._p("runtime", "dream_prompt_layer_ablation.json")
        def dream_group_dir(self, *, group_id: str) -> Path:
            """data/runtime/dreams/_stage/{group_id}/ — group dream root."""
            return self._p("runtime", "dreams", "_stage", safe_user_id(group_id))
        def dream_group_root_dir(self) -> Path:
            """data/runtime/dreams/_stage/ — scan root for cross-group owner lookups
            (get_reality_guard_status() checking "does this owner have any active
            group dream anywhere")."""
            return self._p("runtime", "dreams", "_stage")
        def dream_group_tmp_path(self, *, group_id: str) -> Path:
            """data/runtime/dreams/_stage/{group_id}/tmp/current_dream.jsonl —
            shared in-dream transcript (speaker-prefixed), never read by any loader."""
            return self.dream_group_dir(group_id=group_id) / "tmp" / "current_dream.jsonl"
        def dream_group_archive_dir(self, *, group_id: str) -> Path:
            """data/runtime/dreams/_stage/{group_id}/archive/ — dream_*.jsonl, replay-only."""
            return self.dream_group_dir(group_id=group_id) / "archive"
        def dream_group_state_path(self, *, group_id: str) -> Path:
            return self.dream_group_dir(group_id=group_id) / "state" / "dream_state.json"
        def dream_group_settings_path(self, *, group_id: str) -> Path:
            return self.dream_group_dir(group_id=group_id) / "settings.json"
        def dream_group_arbiter_trace(self, *, group_id: str) -> Path:
            """Append-only arbiter trace for a group dream round — mirrors
            stage_arbiter_trace() but lives under the isolated dream tree so a
            group dream's decision log never lands in the reality group dir."""
            return self.dream_group_dir(group_id=group_id) / "arbiter_trace.jsonl"
