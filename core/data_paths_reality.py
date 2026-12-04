"""Composable DataPaths accessor implementations; methods retain legacy contracts."""
from __future__ import annotations
import logging, os, re, shutil
from datetime import datetime
from pathlib import Path
from core.data_path_primitives import CharacterIdError, character_id_collision_key, safe_character_id, safe_user_id, checked_character_path as _checked_character_path
from core.test_data_guard import assert_production_identity_allowed
from core._data_paths_shared import _DEFAULT_CHAR_ID, _safe_authored_component, _USERDATA_ROOT, _BUNDLED_ROOT, _CONFIG_PATH, _LAYOUT_CHARACTER_INNER, _LAYOUT_REALITY, _LAYOUT_DREAM, DEFAULT_CHAR_ID, _facade_setting
logger = logging.getLogger(__name__)

class RealityPathsAccessor:
        def root_dir(self) -> Path:
            """沙盒数据根目录（生产模式 data/，测试模式 data/test_sandbox/{session}/）。
            供需要判断"是否落在沙盒内"的调用方使用（如 fs_browse 的隐式 deny 判断），
            不作为业务写入路径的起点——业务路径一律走本类其他具名方法。
            """
            return self._base
        def test_data_archive_root(self) -> Path:
            """Archive root for confirmed test-only runtime remnants."""
            return self._p("_archive", "test_data")
        def layout_version(self) -> Path:
            """data/layout_version.json — v1 installation/data compatibility baseline."""
            return self._p("layout_version.json")
        def channel_queue(self) -> Path:
            return self._p("runtime", "channel_queue.json")
        def mobile_push_devices(self) -> Path:
            return self._p("runtime", "mobile_push_devices.json")
        def mobile_queue(self) -> Path:
            return self._p("runtime", "mobile_queue.json")
        def mobile_queue_seq(self) -> Path:
            return self._p("runtime", "mobile_queue_seq")
        def agent_actions(self) -> Path:
            return self._p("runtime", "agent_actions.json")
        def phone_control_tasks(self) -> Path:
            """data/runtime/phone_control_tasks.json — 手机自动化任务 session 状态

            (task_id -> {step, created_at, status})，供 /phone_control/step 做步数上限/超时判定。
            """
            return self._p("runtime", "phone_control_tasks.json")
        def error_log(self) -> Path:
            return self._p("logs", "error.log")
        def runtime_warning_log(self) -> Path:
            """Daily-rotated WARNING+ JSONL; writers append dated siblings, not this stem."""
            return self._p("logs", "runtime_warnings.jsonl")
        def scheduler_cooldowns(self) -> Path:
            return self._p("scheduler_cooldowns.json")
        def scheduler_user_state(self) -> Path:
            return self._p("runtime", "scheduler_user_state.json")
        def service_state(self) -> Path:
            """Lifecycle-owned PID marker used only for fail-closed offline backups."""
            return self._p("runtime", "service_state.json")
        def proactive_ledger(self) -> Path:
            return self._p("runtime", "proactive_ledger.json")
        def autonomy_state(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Durable internal-autonomy state, isolated per character and owner."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "autonomy", safe_character_id(char_id), safe_user_id(user_id), "state.json")
        def qzone_inbox(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Bounded QZone source baselines and receipt fingerprints, no text."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "qzone", safe_character_id(char_id), safe_user_id(user_id), "inbox.json")
        def agent_runtime_reality_root(self) -> Path:
            """Reality Task Manager root; Dream uses a separate future root."""
            return self._p("runtime", "agent_runtime", "reality")
        def agent_runtime_task_state(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p(
                "runtime", "agent_runtime", "reality", "tasks",
                safe_character_id(char_id), safe_user_id(user_id), "state.json",
            )
        def agent_runtime_work_session_state(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Durable same-character Reality work-session records, separate from Task state."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p(
                "runtime", "agent_runtime", "reality", "work_sessions",
                safe_character_id(char_id), safe_user_id(user_id), "state.json",
            )
        def agent_runtime_work_sessions_root(self) -> Path:
            """Root used only to enumerate redacted Reality work-session state."""
            return self._p("runtime", "agent_runtime", "reality", "work_sessions")
        def memory_consolidation_runtime_state(self) -> Path:
            """Global persisted budgets/fairness for the memory consolidation worker."""
            return self._p("runtime", "agent_runtime", "reality", "memory_consolidation", "state.json")
        def agent_runtime_agent_task_payload(
            self, user_id: str | int, task_id: str, *, char_id: str = _DEFAULT_CHAR_ID
        ) -> Path:
            """Private bounded inputs/results for one executable Agent task."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            safe_task_id = safe_user_id(task_id)
            return self._p(
                "runtime", "agent_runtime", "reality", "agent_tasks",
                safe_character_id(char_id), safe_user_id(user_id), f"{safe_task_id}.json",
            )
        def agent_runtime_agent_tasks_root(self) -> Path:
            """Root used for private Agent-task payload lifecycle maintenance."""
            return self._p("runtime", "agent_runtime", "reality", "agent_tasks")
        def agent_runtime_browser_profiles_root(self) -> Path:
            """Private per-task browser profiles; never exposed to receipts."""
            return self._p("runtime", "agent_runtime", "reality", "browser_profiles")
        def agent_runtime_workspace_versions_dir(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Private version snapshots for the controlled Reality workspace."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p(
                "runtime", "agent_runtime", "reality", "workspace_versions",
                safe_character_id(char_id), safe_user_id(user_id),
            )
        def agent_runtime_schedules_root(self) -> Path:
            """Root of Reality scheduler-capability payloads (uid then char file)."""
            return self._p("runtime", "agent_runtime", "reality", "schedules")
        def agent_runtime_schedule_state(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Durable schedule payload for one Reality owner+character."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p(
                "runtime", "agent_runtime", "reality", "schedules",
                safe_user_id(user_id), f"{safe_character_id(char_id)}.json",
            )
        def legacy_reminder_owner_record(self) -> Path:
            """Frozen historical owner for uid-only leftover reminder JSON."""
            return self._p("runtime", "agent_runtime", "reality", "legacy_reminder_owner.json")
        def legacy_reminder_migration_report(self) -> Path:
            """Latest dry-run/apply report for legacy reminder JSON; never prompt-loaded."""
            return self._p("runtime", "agent_runtime", "reality", "legacy_reminder_migration_report.json")
        def self_management_state(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Character-scoped Self Capability state; never shares autonomy state."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "self_management", safe_character_id(char_id), safe_user_id(user_id), "state.json")
        def self_management_audit(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Append-only, capability-only audit trail for one character and owner."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "self_management", safe_character_id(char_id), safe_user_id(user_id), "audit.jsonl")
        def tool_audit(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID, day: str) -> Path:
            """Daily append-only tool execution receipts for one owner and character."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            if len(day) != 10 or day[4] != "-" or day[7] != "-" or not day.replace("-", "").isdigit():
                raise ValueError("invalid tool audit day")
            return self._p("runtime", "tool_audit", safe_character_id(char_id), safe_user_id(user_id), f"{day}.jsonl")
        def character_self_root(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Reality owner+char user-content bucket for the character's self files."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "self", safe_character_id(char_id), safe_user_id(user_id))
        def character_self_meta_root(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """System revision/trash/quota for one self bucket; not writable via self tools."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "self_meta", safe_character_id(char_id), safe_user_id(user_id))
        def character_intentions(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Private Reality intention index, outside the character's file tool root."""
            char_id = safe_character_id(char_id)
            return self.character_self_meta_root(user_id, char_id=char_id) / "intentions.json"
        def character_self_db(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """SQLite file of the character's structured self library (T2).

            Deliberately a sibling of, not inside, ``character_self_root`` so the
            text-file ``self_*`` tools can never read or overwrite it.
            """
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "self_db", safe_character_id(char_id), safe_user_id(user_id), "self.db")
        def character_self_audit(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Append-only self-file operation audit; never prompt-loaded."""
            char_id = safe_character_id(char_id)
            return self.character_self_meta_root(user_id, char_id=char_id) / "audit.jsonl"
        def legacy_toy_owner_record(self) -> Path:
            """Frozen historical owner of the shared very_formal_project archive."""
            return self._p("runtime", "self_meta", "legacy_toy_owner.json")
        def legacy_toy_migration_report(self) -> Path:
            """Latest dry-run/apply report for the shared toy archive; never prompt-loaded."""
            return self._p("runtime", "self_meta", "legacy_toy_migration_report.json")
        def wake_delivery_ledger(self, user_id: str | int) -> Path:
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("wake_delivery", f"{safe_user_id(user_id)}.json")
        def wake_bridge_root(self) -> Path:
            """Root for Wake Bridge source checkpoints; callers must still scope children."""
            return self._p("runtime", "wake_bridge")
        def wake_bridge_state(self, user_id: str | int, *, char_id: str, provider: str) -> Path:
            """Persistent external-stimulus dedupe/cursor state, scoped by char, owner and provider."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return (
                self.wake_bridge_root() / safe_character_id(char_id) / safe_user_id(user_id)
                / f"{safe_user_id(provider)}.json"
            )
        def character_growth(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            # legacy/dead registered artifact（core/memory/path_resolver.py LEGACY_ARTIFACTS）；
            # get_growth 工具与 character_growth.py 模块已随 Brief 35 删除，本方法只为
            # path_resolver 的 legacy 兼容解析与一次性迁移脚本（scripts/migrate_data_v1.py）保留。
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "character_growth")
        def diary_context(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "diary_context")
        def episodic_memory(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "episodic_memory")
        def memory_index(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "memory_index")
        def event_log(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "event_log")
        def group_context(self, *, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.runtime_character_dir(char_id=safe_character_id(char_id)) / "group_context"
        def legacy_group_context(self) -> Path:
            return self._p("group_context")
        def yexuan_inner_diary(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "diary")
        def character_inner_diary(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Canonical per-character authored diary path."""
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", safe_character_id(char_id), "inner", "diary")
        def history(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "history")
        def profiles(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "profiles")
        def reminders(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "reminders")
        def diary_fallback(self, *, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.runtime_character_dir(char_id=safe_character_id(char_id)) / "user_diary"
        def character_document_root(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            """Private searchable material, isolated by the Reality uid and character."""
            char_id = safe_character_id(char_id)
            assert_production_identity_allowed(user_id, mode=self.mode)
            return self._p("runtime", "character_library", safe_character_id(char_id), safe_user_id(user_id))
        def character_document_index(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self.character_document_root(user_id, char_id=char_id) / "index.json"
        def character_document_stats(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self.character_document_root(user_id, char_id=char_id) / "stats.json"
        def context_continuity_db(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self.character_document_root(user_id, char_id=char_id) / "context_continuity.sqlite3"
        def character_document_blob_dir(self, user_id: str | int, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self.character_document_root(user_id, char_id=char_id) / "blobs"
        def pending_perception_dir(self) -> Path:
            p = self._p("runtime", "pending_perception")
            p.mkdir(parents=True, exist_ok=True)
            return p
        def visual_trace_log(self) -> Path:
            """Brief 56 shadow-only VLM observation trace (never stores images)."""
            return self._p("runtime", "perception", "visual_trace.jsonl")
        def event_context_trace(self) -> Path:
            """Content-free Brief 217 EventContext propagation trace."""
            return self._p("runtime", "observability", "event_context.jsonl")
        def api_call_log(self) -> Path:
            """Fail-open external API observability ledger, rotated by the writer."""
            return self._p("runtime", "observability", "api_calls.jsonl")
        def conversation_stats_db(self) -> Path:
            """Numeric calendar activity, independent of expiring forensic logs."""
            return self._p("runtime", "observability", "conversation_stats.sqlite3")
        def llm_reasoning_db(self) -> Path:
            """Private archive of reasoning explicitly returned by model APIs."""
            return self._p("runtime", "observability", "llm_reasoning.sqlite3")
        def ime_drafts_db(self) -> Path:
            return self._p("runtime", "integrations", "ime_drafts.sqlite3")
        def life_records_db(self, *, char_id: str | None = None) -> Path:
            if char_id is not None:
                char_id = safe_character_id(char_id)
            if char_id is None:
                from core.prompt_asset_selection import active_character
                char_id = active_character()
            return self.runtime_character_dir(char_id=safe_character_id(char_id)) / "life_records" / "records.sqlite3"
        def legacy_life_records_db(self) -> Path:
            """Unassigned old records, available only for explicit migration."""
            return self._p("runtime", "life_records", "records.sqlite3")
        def finance_db(self) -> Path:
            """Owner ledger, shared across characters; protected by backup inventory."""
            return self._p("runtime", "finance", "ledger.sqlite3")
        def food_memory_db(self) -> Path:
            return self._p("runtime", "food_memory", "records.sqlite3")
        def quote_notebook_db(self) -> Path:
            return self._p('runtime', 'quote_notebook', 'records.sqlite3')
        def mail_execution_log(self) -> Path:
            """Sanitized forensic outcomes for scheduler-driven character letters."""
            return self._p("runtime", "observability", "mail_executions.jsonl")
        def letter_weekly_state(self) -> Path:
            return self._p("runtime", "mail", "letter_weekly_state.json")
        def llm_debug_request_log(self) -> Path:
            """Explicit opt-in LLM request snapshots; contains sensitive prompt content."""
            return self._p("runtime", "observability", "llm_debug_requests.jsonl")
        def spend_ledger(self) -> Path:
            """Brief 57 append-only spending mandate ledger."""
            return self._p("runtime", "spend", "ledger.jsonl")
        def interest_state(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "interest_state.json")
        def growth_works_dir(self, interest_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            safe_interest_id = safe_user_id(interest_id)
            return self._p("runtime", "characters", char_id, "works", safe_interest_id)
        def growth_note(self, interest_id: str, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            safe_interest_id = safe_user_id(interest_id)
            return self._p("runtime", "characters", char_id, "notes", f"{safe_interest_id}.md")
        def activity_snapshot(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "activity_snapshot.json")
        def presence(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "presence.json")
        def inbox_dir(self) -> Path:
            p = self._p("inbox")
            p.mkdir(parents=True, exist_ok=True)
            return p
        def image_cache_dir(self) -> Path:
            p = self._p("cache", "image_cache")
            p.mkdir(parents=True, exist_ok=True)
            return p
        def mood_state(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "mood_state.json")
        def activity_pool(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            primary = self.user_authored_character_dir(char_id=char_id) / "activity_pool.yaml"
            bundled = self.bundled_default_character_dir() / "activity_pool.yaml"
            return bundled if char_id == "default" and not primary.exists() and bundled.exists() else primary
        def activity_state(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "activity_state.json")
        def observations(self, *, char_id: str) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "inner", "observations.jsonl")
        def mid_term(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("chars", char_id, "mid_term")
        def garden(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            return self._p("runtime", "characters", char_id, "garden")
        def author_notes_pool(self, *, char_id: str = _DEFAULT_CHAR_ID) -> Path:
            char_id = safe_character_id(char_id)
            primary = self.user_authored_character_dir(char_id=char_id) / "author_notes.json"
            bundled = self.bundled_default_character_dir() / "author_notes.json"
            return bundled if char_id == "default" and not primary.exists() and bundled.exists() else primary
        def _bundled_seed(self, name: str) -> Path:
            return self.bundled_reality_seed_dir() / name
        def _seed_if_missing(self, runtime_path: Path, seed_name: str) -> Path:
            """Seed missing runtime state from bundled public assets, then return it."""
            if not runtime_path.exists():
                src = self._bundled_seed(seed_name)
                if src.exists():
                    runtime_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, runtime_path)
                    logger.info(f"[sandbox] seeded {runtime_path} from {src}")
                else:
                    logger.warning(f"[sandbox] defaults seed not found: {src}")
            return runtime_path
        def _reality_p(self, filename: str) -> Path:
            if self.mode == "test":
                return self._base / "reality" / filename
            return self.user_reality_dir() / filename
        def authored_migration_journal(self) -> Path:
            """Protected installation migration provenance and completion state."""
            return self._p("runtime", "migrations", "authored-root.json")
        def active_prompt_assets(self) -> Path:
            """Runtime config: data/runtime/active_prompt_assets.json

            First-run init: if the file doesn't exist, reads config.yaml character.default
            (via absolute _CONFIG_PATH) to seed active_character.
            Raises RuntimeError if character.default is not configured.

            Runtime reads: returns path directly; callers validate active_character content.
            No silent fallback to any hardcoded character id.
            """
            import json as _json
            p = self._p("runtime", "active_prompt_assets.json")
            if not p.exists():
                import yaml as _yaml
                try:
                    cfg = _yaml.safe_load(_facade_setting("_CONFIG_PATH", _CONFIG_PATH).read_text(encoding="utf-8")) or {}
                except (FileNotFoundError, OSError, _yaml.YAMLError):
                    cfg = {}
                raw_default = cfg.get("character", {}).get("default") or ""
                if not raw_default:
                    raise RuntimeError(
                        "[data_paths] active_prompt_assets.json 不存在，"
                        "且 config.yaml character.default 未配置，无法初始化 active_character。"
                        "请在 config.yaml 中设置 character.default，或手动创建 active_prompt_assets.json。"
                    )
                # Strip .json extension if config.default is a legacy filename
                exact = self.user_character_cards_dir() / f"{safe_character_id(raw_default)}.json"
                char_id = raw_default[:-5] if raw_default.endswith(".json") and not exact.is_file() else raw_default
                char_id = safe_character_id(char_id)
                p.parent.mkdir(parents=True, exist_ok=True)
                default = {
                    "active_character": char_id,
                    "enabled_lorebooks": [],
                    "enabled_jailbreaks": [],
                }
                p.write_text(_json.dumps(default, ensure_ascii=False, indent=2), encoding="utf-8")
                logger.info(
                    f"[data_paths] 首次初始化 active_prompt_assets.json "
                    f"(active_character={char_id!r} from config.default): {p}"
                )
            return p
