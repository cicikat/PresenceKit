"""Composable DataPaths accessor implementations; methods retain legacy contracts."""
from __future__ import annotations
import logging, os, re, shutil
from datetime import datetime
from pathlib import Path
from core.data_path_primitives import CharacterIdError, character_id_collision_key, safe_character_id, safe_user_id, checked_character_path as _checked_character_path
from core.test_data_guard import assert_production_identity_allowed
from core._data_paths_shared import _DEFAULT_CHAR_ID, _safe_authored_component, _USERDATA_ROOT, _BUNDLED_ROOT, _CONFIG_PATH, _LAYOUT_CHARACTER_INNER, _LAYOUT_REALITY, _LAYOUT_DREAM, DEFAULT_CHAR_ID
logger = logging.getLogger(__name__)

class RealityExtraPathsAccessor:
        def lorebooks_dir(self) -> Path:
            if self.mode == "test":
                return self._base / "reality" / "lorebooks"
            return self.user_reality_dir() / "lorebooks"
        def lorebook_read_dirs(self) -> tuple[Path, None]:
            return self.lorebooks_dir(), None
        def jailbreaks_dir(self) -> Path:
            if self.mode == "test":
                return self._base / "reality" / "jailbreaks"
            return self.user_reality_dir() / "jailbreaks"
        def jailbreak_read_dirs(self) -> tuple[Path, None]:
            return self.jailbreaks_dir(), None
        def jailbreak_entries(self, *, char_id: str | None = None) -> Path:
            """Owned authored file; missing data is empty, never another role's file."""
            if char_id is not None:
                char_id = safe_character_id(char_id)
            return self.reality_jailbreak_write_path(char_id=char_id)
        def lorebook(self, *, char_id: str | None = None) -> Path:
            """Owned authored file; missing data is empty, never another role's file."""
            if char_id is not None:
                char_id = safe_character_id(char_id)
            return self.reality_lorebook_write_path(char_id=char_id)
        def relations(self) -> Path:
            return self._seed_if_missing(self._p("relations.yaml"), "relations.yaml")
        def character_user_relations(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", safe_character_id(char_id), "user_relations.yaml")
        def legacy_user_facts(self, user_id: str | int) -> Path:
            """Unassigned historical facts; only explicit offline migration reads this."""
            return self._p("runtime", "memory", "global", safe_user_id(user_id), "user_facts.json")
        def legacy_health_state(self, user_id: str | int) -> Path:
            """Unassigned shared historical health evidence; migration only."""
            return self._p("runtime", "memory", "global", safe_user_id(user_id), "health_state.json")
        def legacy_prompt_entries(self, artifact: str) -> Path:
            """Unassigned historical combined prompt file, for explicit migration."""
            if artifact not in {"lorebook", "jailbreak_entries"}:
                raise ValueError("unsupported prompt artifact")
            return self._reality_p("lorebook.yaml" if artifact == "lorebook" else "jailbreak_entries.json")
        def blacklist(self) -> Path:
            return self._seed_if_missing(self._p("blacklist.yaml"), "blacklist.yaml")
        def yexuan_traits(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            primary = self.user_authored_character_dir(char_id=char_id) / "traits.yaml"
            bundled = self.bundled_default_character_dir() / "traits.yaml"
            return bundled if char_id == "default" and not primary.exists() and bundled.exists() else primary
        def jailbreak_presets_dir(self) -> Path:
            return self.user_reality_dir() / "jailbreak_presets"
        def author_note_state(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "author_note_state.json")
        def trait_state(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "trait_state.json")
        def dead_letter_queue(self) -> Path:
            return self._p("logs", "dead_letter_queue")
        def memory_task_outbox(self) -> Path:
            return self._p("runtime", "memory_tasks.sqlite3")
        def fixation_state_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "fixation_state")
        def fixation_log(self) -> Path:
            return self._p("logs", "fixation.jsonl")
        def trigger_state_log(self) -> Path:
            return self._p("logs", "trigger_state.jsonl")
        def gating_shadow_log(self) -> Path:
            return self._p("logs", "gating_shadow.jsonl")
        def execute_dryrun_log(self) -> Path:
            return self._p("logs", "execute_dryrun.jsonl")
        def debug_llm_output_dir(self) -> Path:
            return self._p("debug", "llm_output")
        def user_identity_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "user_identity")
        def user_memory_root(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """S6: per-user memory 根目录: data/runtime/memory/{char_id}/{uid}/
            写入前调用方负责 .mkdir(parents=True, exist_ok=True)。"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "memory", char_id, safe_user_id(user_id))
        def letter_samples_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            return self.user_authored_character_dir(char_id=char_id) / "letter_samples"
        def letter_samples_read_dirs(self, *, char_id: str = _DEFAULT_CHAR_ID) -> tuple[Path, None]:
            return self.letter_samples_dir(char_id=char_id), None
        def letter_knowledge_dir(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            return self.user_authored_character_dir(char_id=char_id) / "knowledge"
        def letter_knowledge_read_dirs(self, *, char_id: str = _DEFAULT_CHAR_ID) -> tuple[Path, None]:
            return self.letter_knowledge_dir(char_id=char_id), None
        def stream_collapse_signal(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """ACT-2：流式路径反坍缩一次性降级信号，下一轮 build_prompt 读到后立即消费清除。"""
            char_id = safe_character_id(char_id)
            return self.user_memory_root(user_id, char_id=char_id) / "stream_collapse_signal.json"
        def conversation_control(self, user_id: str | int, *, char_id: str) -> Path:
            """Durable execution metadata and recoverable chat mutations (private state)."""
            char_id = safe_character_id(char_id)
            return self.user_memory_root(user_id, char_id=char_id) / "conversation_control.sqlite3"
        def event_store(self, user_id: str | int, *, char_id: str) -> Path:
            """Memory Event evidence ledger for one explicit character/user scope."""
            char_id = safe_character_id(char_id)
            return self.user_memory_root(user_id, char_id=char_id) / "event_store.sqlite3"
        def sent_letters(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """已发送信件归档: data/runtime/memory/{char_id}/{uid}/sent_letters.json"""
            char_id = safe_character_id(char_id)
            return self.user_memory_root(user_id, char_id=char_id) / "sent_letters.json"
        def memory_char_root(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """S6: per-char memory 根目录: data/runtime/memory/{char_id}/
            用于 v1 模式下枚举所有用户（各 uid 是其直接子目录）。"""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "memory", char_id)
        def character_cleanup_archive_dir(self) -> Path:
            """Recoverable character removal transactions, never runtime inputs."""
            return self._p("archive", "character_cleanup")
        def character_cleanup_runtime_roots(self, *, char_id: str) -> dict[str, Path]:
            """Explicit character-only cleanup allowlist; no user-global or group roots."""
            char_id = safe_character_id(char_id)
            component = safe_character_id(char_id)
            roots = {name: self._p("runtime", name, component) for name in (
                "memory", "characters", "dreams", "self", "self_meta", "character_library",
                "autonomy", "qzone", "self_management", "tool_audit", "self_db", "coplay", "chat_artifacts", "wake_bridge",
            )}
            for name in ("tasks", "work_sessions", "agent_tasks", "browser_profiles", "workspace_versions"):
                roots[f"agent_{name}"] = self._p("runtime", "agent_runtime", "reality", name, component)
            roots["reading"] = self._p("runtime", "activity", "reading", component)
            roots["legacy_runtime"] = self._p("chars", component)
            if component != "reading":
                roots["activity"] = self._p("runtime", "activity", component)
            roots["drinking"] = self._p("runtime", "drinking", f"{component}.json")
            roots["relation_presence"] = self._p("runtime", "relations", "_presence", f"{component}.json")
            return roots
        def _memory_character_ids(self) -> list[str]:
            """Return safe character directory names for metadata-only cross-character lookup."""
            root = self._p("runtime", "memory")
            try:
                children = root.iterdir()
            except OSError:
                return []
            result: list[str] = []
            for child in children:
                if not child.is_dir():
                    continue
                try:
                    result.append(safe_character_id(child.name))
                except ValueError:
                    continue
            return sorted(set(result))
        def runtime_character_dir(self, *, char_id: str) -> Path:
            """Per-character runtime override dir: data/runtime/characters/{char_id}/
            Used for runtime-uploaded assets (e.g. avatar overrides)."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id)
        def character_image_reference(self, user_id: str | int, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self.runtime_character_dir(char_id=char_id) / "image_references" / f"{safe_user_id(user_id)}.jpg"
        def chat_artifacts_dir(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Chat-facing product files: data/runtime/chat_artifacts/{char_id}/{uid}/"""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "chat_artifacts", char_id, safe_user_id(user_id))
        def drinking_state(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "drinking", safe_character_id(char_id) + ".json")
        def chat_artifacts_index(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self.chat_artifacts_dir(user_id, char_id=char_id) / "index.json"
        def chat_artifact_lookup_root(self) -> Path:
            return self._p("runtime", "chat_artifacts", "_lookup")
        def chat_artifact_lookup(self, artifact_id: str) -> Path:
            return self.chat_artifact_lookup_root() / f"{safe_user_id(artifact_id)}.json"
        def auth_dir(self) -> Path:
            """data/runtime/auth/ — token registry + audit log directory."""
            return self._p("runtime", "auth")
        def auth_tokens_file(self) -> Path:
            """data/runtime/auth/tokens.yaml — token registry (label/hash/scopes)."""
            return self.auth_dir() / "tokens.yaml"
        def auth_audit_log(self) -> Path:
            """data/runtime/auth/audit.jsonl — token lifecycle + auth failure audit trail."""
            return self.auth_dir() / "audit.jsonl"
        def owner_turn_receipt(self, *, caller_label: str, receipt_key: str) -> Path:
            """Persistent metadata-only idempotency receipt for one owner turn."""
            return self._p(
                "runtime", "owner_turn", "receipts", safe_user_id(caller_label),
                f"{safe_user_id(receipt_key)}.json",
            )
        def owner_turn_receipts_root(self) -> Path:
            return self._p("runtime", "owner_turn", "receipts")
        def companion_root(self) -> Path:
            """Metadata-only state for the external companion ingress."""
            return self._p("runtime", "companion")
        def companion_receipt(self, *, caller_label: str, receipt_key: str) -> Path:
            """One opaque companion idempotency receipt; never a content store."""
            return self._p(
                "runtime", "companion", "receipts", safe_user_id(caller_label),
                f"{safe_user_id(receipt_key)}.json",
            )
        def companion_receipts_root(self) -> Path:
            return self._p("runtime", "companion", "receipts")
        def companion_session(self, *, caller_label: str) -> Path:
            return self._p(
                "runtime", "companion", "sessions", f"{safe_user_id(caller_label)}.json",
            )
        def companion_stats(self) -> Path:
            return self._p("runtime", "companion", "stats.json")
        def diary_mirror_root(self, *, owner_id: str | int, char_id: str | None = None) -> Path:
            """Private server-side mirror of client-owned dated diary entries."""
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.runtime_character_dir(char_id=safe_character_id(char_id)) / "diary_mirror" / safe_user_id(owner_id)
        def diary_mirror_manifest(self, *, owner_id: str | int, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            return self.diary_mirror_root(owner_id=owner_id, char_id=char_id) / "manifest.json"
        def diary_mirror_status(self, *, owner_id: str | int, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            return self.diary_mirror_root(owner_id=owner_id, char_id=char_id) / "status.json"
        def diary_mirror_entry(self, *, owner_id: str | int, logical_date: str, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            return self.diary_mirror_root(owner_id=owner_id, char_id=char_id) / "entries" / f"{logical_date}.md"
        def web_autosearch_state(self) -> Path:
            """data/runtime/web_autosearch_state.json — rate-limit state for autonomous web search (X3)."""
            return self._p("runtime", "web_autosearch_state.json")
        def prompt_layer_ablation(self) -> Path:
            """Runtime config: data/runtime/prompt_layer_ablation.json — layer ablation switches (CC 任务 23)."""
            return self._p("runtime", "prompt_layer_ablation.json")
        def hardware_jobs(self) -> Path:
            """Persistent hardware actuator jobs and their terminal outcomes."""
            return self._p("runtime", "hardware_jobs.json")
        def very_formal_project_dir(self) -> Path:
            """data/very_formal_project/ — frozen historical shared toy archive."""
            return self._p("very_formal_project")
        def stage_group_dir(self, *, group_id: str) -> Path:
            """data/runtime/groups/{group_id}/ — shared Stage session state."""
            return self._p("runtime", "groups", safe_user_id(group_id))
        def stage_meta(self, *, group_id: str) -> Path:
            return self.stage_group_dir(group_id=group_id) / "meta.json"
        def stage_transcript(self, *, group_id: str) -> Path:
            return self.stage_group_dir(group_id=group_id) / "transcript.json"
        def stage_arbiter_trace(self, *, group_id: str) -> Path:
            """Append-only Stage arbiter decision trace for one group."""
            return self.stage_group_dir(group_id=group_id) / "arbiter_trace.jsonl"
        def char_relation(self, *, char_a: str, char_b: str) -> Path:
            """Global bilateral Stage relation, keyed by the canonical character pair."""
            first, second = sorted((safe_character_id(char_a), safe_character_id(char_b)))
            if first == second:
                raise ValueError("character relation requires two distinct characters")
            return self._p("runtime", "relations", f"{first}__{second}.json")
        def private_exchange_dir(self) -> Path:
            """data/runtime/groups/_private/ — root for private exchange transcripts.

            Deliberately siblings `stage_group_dir()`'s parent but under a `_private`
            segment so `GET /group/list`'s `*/meta.json` glob never sees these pairs —
            private exchanges have no Stage meta.json, only a rolling transcript.
            """
            return self._p("runtime", "groups", "_private")
        def private_exchange_transcript(self, *, char_a: str, char_b: str) -> Path:
            """data/runtime/groups/_private/{char_a}__{char_b}/transcript.jsonl"""
            first, second = sorted((safe_character_id(char_a), safe_character_id(char_b)))
            if first == second:
                raise ValueError("private exchange requires two distinct characters")
            return self.private_exchange_dir() / f"{first}__{second}" / "transcript.jsonl"
        def private_exchange_presence(self, *, char_id: str) -> Path:
            """data/runtime/relations/_presence/{char_id}.json — 12h TTL 'just talked
            to X' historical stamp; not a current activity source."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "relations", "_presence", f"{safe_character_id(char_id)}.json")
        def private_exchange_budget_state(self) -> Path:
            """data/runtime/private_exchange_state.json — daily session-count budget
            (logical_day + count), reset by rhythm.logical_day()."""
            return self._p("runtime", "private_exchange_state.json")
        def reading_char_root(self, *, char_id: str) -> Path:
            """data/runtime/activity/reading/{char_id}/  — enumerate all uid subdirs."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "activity", "reading", char_id)
        def reading_sessions_root(self, *, char_id: str, uid: str) -> Path:
            """data/runtime/activity/reading/{char_id}/{uid}/"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(uid, mode=self.mode)
            return self._p("runtime", "activity", "reading", char_id, safe_user_id(uid))
        def reading_session_dir(self, *, char_id: str, uid: str, session_id: str) -> Path:
            """data/runtime/activity/reading/{char_id}/{uid}/{session_id}/"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(uid, session_id, mode=self.mode)
            return self._p(
                "runtime", "activity", "reading",
                char_id, safe_user_id(uid), safe_user_id(session_id),
            )
        def reading_library_root(self) -> Path:
            """data/library/  — shared book library root."""
            return self._p("library")
        def reading_library_books_dir(self) -> Path:
            """data/library/books/  — user-placed PDF files."""
            return self._p("library", "books")
        def reading_library_insights_dir(self, *, book_id: str) -> Path:
            """data/library/insights/{book_id}/  — Yexuan's reading insights per book."""
            return self._p("library", "insights", safe_user_id(book_id))
        def reading_library_manifest(self) -> Path:
            """data/library/manifest.json — book metadata registry (id, title, category, filename)."""
            return self._p("library", "manifest.json")
        def activity_char_root(self, *, char_id: str) -> Path:
            """data/runtime/activity/{char_id}/  — enumerate uid subdirs."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "activity", char_id)
        def activity_sessions_root(self, *, char_id: str, uid: str, activity_type: str) -> Path:
            """data/runtime/activity/{char_id}/{uid}/{activity_type}/"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(uid, mode=self.mode)
            return self._p("runtime", "activity", char_id, safe_user_id(uid), activity_type)
        def activity_session_dir(self, *, char_id: str, uid: str, activity_type: str, session_id: str) -> Path:
            """data/runtime/activity/{char_id}/{uid}/{activity_type}/{session_id}/"""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(uid, session_id, mode=self.mode)
            return self._p(
                "runtime", "activity",
                char_id, safe_user_id(uid), activity_type, safe_user_id(session_id),
            )
        def listening_root(self, user_id: str | int) -> Path:
            """Owner listening ledger root: data/runtime/listening/{uid}/."""
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "listening", safe_user_id(user_id))
        def music_library_db(self, user_id: str | int) -> Path:
            """Canonical track catalog for one owner. Same title does not merge rows."""
            return self.listening_root(user_id) / "library.sqlite3"
        def listening_session(self, user_id: str | int) -> Path:
            """Current playback session snapshot; restart must query the host."""
            return self.listening_root(user_id) / "session.json"
        def listening_history_db(self, user_id: str | int) -> Path:
            """Idempotent playback occurrence ledger used to rebuild stats."""
            return self.listening_root(user_id) / "history.sqlite3"
        def listening_stats_db(self, user_id: str | int) -> Path:
            """Derived listen counters; rebuild from history, never from wall-clock."""
            return self.listening_root(user_id) / "stats.sqlite3"
        def music_audio_blob_dir(self, user_id: str | int) -> Path:
            """Controlled user-provided audio blobs; not a generic path/URL proxy."""
            return self.listening_root(user_id) / "audio"
        def character_track_notes(
            self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID,
        ) -> Path:
            """Subjective per-character song notes, isolated from listen counts."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p(
                "runtime", "characters", char_id, "listening",
                safe_user_id(user_id), "track_notes.sqlite3",
            )
        def audio_analysis_cache_dir(self) -> Path:
            """Derived acoustic summaries keyed by content hash + analysis version."""
            return self._p("cache", "audio_analysis")
        def stt_model_dir(self) -> Path:
            """Downloaded local STT model weights (sherpa-onnx), one subdirectory per model id.

            Re-downloadable and SHA-256 verified, so ``derived``; never committed.
            """
            return self._p("cache", "stt_models")
        def cleanup(self):
            if self.mode != "test":
                raise RuntimeError("只有 test 模式才能执行 cleanup()")
            sandbox_dir = self.root_dir()
            if sandbox_dir.exists():
                shutil.rmtree(sandbox_dir)
                logger.info(f"[sandbox] 已清理沙盒目录: {sandbox_dir}")
            else:
                logger.info(f"[sandbox] 沙盒目录不存在，无需清理: {sandbox_dir}")
