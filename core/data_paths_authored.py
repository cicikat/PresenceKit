"""Composable DataPaths accessor implementations; methods retain legacy contracts."""
from __future__ import annotations
import logging, os, re, shutil
from datetime import datetime
from pathlib import Path
from core.data_path_primitives import CharacterIdError, character_id_collision_key, safe_character_id, safe_user_id, checked_character_path as _checked_character_path
from core.test_data_guard import assert_production_identity_allowed
from core._data_paths_shared import _DEFAULT_CHAR_ID, _safe_authored_component, _USERDATA_ROOT, _BUNDLED_ROOT, _CONFIG_PATH, _LAYOUT_CHARACTER_INNER, _LAYOUT_REALITY, _LAYOUT_DREAM, DEFAULT_CHAR_ID, _facade_setting
logger = logging.getLogger(__name__)

class AuthoredPathsAccessor:
        def userdata_root(self) -> Path:
            return self._project_path(_facade_setting("_USERDATA_ROOT", _USERDATA_ROOT))
        def bundled_root(self) -> Path:
            """Root for release-owned public assets shipped with the program."""
            return self._project_path(_facade_setting("_BUNDLED_ROOT", _BUNDLED_ROOT))
        def bundled_default_character_dir(self) -> Path:
            return self.bundled_root() / "characters" / "default"
        def bundled_default_character_card(self) -> Path:
            return self.bundled_default_character_dir() / "card.json"
        def bundled_reality_seed_dir(self) -> Path:
            return self.bundled_root() / "seeds" / "reality"
        def bundled_dream_seed_dir(self) -> Path:
            return self.bundled_root() / "seeds" / "dream"
        def bundled_dream_preset_seed_dir(self) -> Path:
            return self.bundled_dream_seed_dir() / "presets"
        def bundled_templates_dir(self) -> Path:
            return self.bundled_root() / "templates"
        def bundled_examples_dir(self) -> Path:
            return self.bundled_root() / "examples"
        def user_stickers_dir(self) -> Path:
            return self.userdata_root() / "assets" / "stickers"
        def stickers_dir(self) -> Path:
            return self.user_stickers_dir()
        def sticker_packs_root(self) -> Path:
            """角色专属表情包池根目录（角色资产路由：presence_ext.sticker_pack）。

            每个 pack 是 sticker_packs_root()/<pack_name>/<emotion>/ 的子目录，结构与
            通用池 stickers_dir()/<emotion>/ 一致；某个情绪在专属包里没有图片时，
            core/output/sticker.py 会回落读通用池，专属包不需要覆盖全部六种情绪。
            """
            return self.userdata_root() / "assets" / "stickers_packs"
        def sticker_pack_dir(self, pack_name: str) -> Path:
            return self.sticker_packs_root() / pack_name
        def user_character_voice_dir(self, *, char_id: str) -> Path:
            """Canonical authored voice assets for one character.

            Readers and writers use this canonical root. Historical assets are
            imported only by the explicit offline migration tool.
            """
            char_id = safe_character_id(char_id)
            return self.user_authored_character_dir(char_id=char_id) / "voice"
        def character_voice_dirs(self, *, char_id: str) -> tuple[Path, None]:
            return self.user_character_voice_dir(char_id=char_id), None
        def user_live2d_root(self) -> Path:
            """Canonical authored Live2D package root (backend-only in v1)."""
            return self.userdata_root() / "assets" / "live2d"
        def user_model3d_root(self) -> Path:
            """Canonical authored 3D package root (backend-only in v1)."""
            return self.userdata_root() / "assets" / "model3d"
        def user_character_cards_dir(self) -> Path:
            return self.userdata_root() / "characters" / "cards"
        def character_card_write_path(self, char_id: str) -> Path:
            """Canonical writer target for a JSON character card.

            This is intentionally separate from ``character_card_dirs()``: callers
            reading a public bundled seed must never reuse that path for writes.
            Character cards are authored assets rather than runtime state, so tests
            isolate this relative root by changing into ``tmp_path``.
            """
            char_id = safe_character_id(char_id)
            safe_id = safe_character_id(char_id)
            return _checked_character_path(self.user_character_cards_dir(), f"{safe_id}.json")
        def character_card_write_file(self, filename: str) -> Path:
            """Canonical writer target for a validated card filename (.json/.txt/.md)."""
            name = Path(filename)
            if name.name != filename or name.suffix.lower() not in {".json", ".txt", ".md"}:
                raise ValueError(f"unsafe character card filename: {filename!r}")
            safe_character_id(name.stem)
            return _checked_character_path(self.user_character_cards_dir(), name.name)
        def character_card_dirs(self) -> tuple[Path, Path]:
            return self.user_character_cards_dir(), self.bundled_default_character_dir()
        def user_authored_character_dir(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return _checked_character_path(self.userdata_root() / "characters" / "authored", safe_character_id(char_id))
        def authored_character_dirs(self, *, char_id: str) -> tuple[Path, None]:
            return self.user_authored_character_dir(char_id=char_id), None
        def user_reality_dir(self) -> Path:
            return self.userdata_root() / "characters" / "reality"
        def reality_lorebook_write_path(self, *, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.user_authored_character_dir(char_id=safe_character_id(char_id)) / "lorebook.yaml"
        def reality_jailbreak_write_path(self, *, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.user_authored_character_dir(char_id=safe_character_id(char_id)) / "jailbreak_entries.json"
        def reality_lorebook_write_dir(self) -> Path:
            """Canonical writer root for modular Reality lorebooks."""
            if self.mode == "test":
                return self._base / "reality" / "lorebooks"
            return self.user_reality_dir() / "lorebooks"
        def reality_jailbreak_write_dir(self) -> Path:
            """Canonical writer root for modular Reality jailbreaks."""
            if self.mode == "test":
                return self._base / "reality" / "jailbreaks"
            return self.user_reality_dir() / "jailbreaks"
        def user_dream_worlds_dir(self) -> Path:
            return self.userdata_root() / "characters" / "dream" / "worlds"
        def dream_world_write_dir(self, world_id: str) -> Path:
            """Canonical writer target for one Dream world package."""
            safe_id = _safe_authored_component(world_id)
            if self.mode == "test":
                return self._base / "dream_worlds" / safe_id
            return self.user_dream_worlds_dir() / safe_id
        def user_dream_presets_dir(self) -> Path:
            return self.userdata_root() / "characters" / "dream" / "presets"
        def dream_preset_write_path(self, preset_id: str) -> Path:
            """Canonical writer target for one Dream preset."""
            safe_id = _safe_authored_component(preset_id)
            if self.mode == "test":
                return self._base / "dream_presets" / f"{safe_id}.md"
            return self.user_dream_presets_dir() / f"{safe_id}.md"
        def user_dream_scenarios_dir(self) -> Path:
            """Canonical private authored root for Dream scenario scripts."""
            return self.userdata_root() / "characters" / "dream" / "scenarios"
        def dream_scenario_write_path(self, script_id: str) -> Path:
            """Canonical writer target for one Dream scenario script."""
            safe_id = _safe_authored_component(script_id)
            if self.mode == "test":
                return self._base / "dream" / "scenarios" / f"{safe_id}.yaml"
            return self.user_dream_scenarios_dir() / f"{safe_id}.yaml"
