"""
关系事实表（动态世界书）

每个用户的 relationship_facts.yaml 存放关系事实条目，格式:
  - keywords: ["主人", "叫你"]
    content: "..."
    status: confirmed     # pending | confirmed | archived
    confidence: 0.8
    source: "event_log:主人×176/68天"
    first_seen: "2026-05-21"
    last_seen: "2026-06-20"
    hit_count: 176
    insertion_order: 60

注入规则: 只有 status=confirmed 的条目参与 5.5_lore 注入。
pending 只在 admin 面板可见；archived 归档不注入。

写入路径: data/runtime/memory/{char_id}/{uid}/relationship_facts.yaml
（通过 path_resolver 解析，符合 S6 布局规范）

ABCD batch 03: the address suggester (dedicated scanner / term
statistics) is retired.  This module is now the read-only legacy
store plus the admin-managed confirmed-facts read path; confirmed
entries migrate to the unified fact contract via
``core.memory.domain_migration`` and pending/archived entries go to
the migration archive (never into prompts).
"""

import logging
import yaml

from core.error_handler import log_error
from core.memory.path_resolver import resolve_path
from core.memory.scope import MemoryScope, require_character_id
from core.safe_write import safe_write_text

logger = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────────

def _facts_path(uid: str, *, char_id: str):
    require_character_id(char_id)
    scope = MemoryScope.reality_scope(uid, char_id)
    return resolve_path(scope, "relationship_facts")


# ── 核心存取 ──────────────────────────────────────────────────────────────────

def load(uid: str, *, char_id: str) -> list[dict]:
    from core.memory.domain_cutover import snapshot
    current = snapshot(uid, char_id, "relationship_facts")
    return current if current is not None else load_legacy(uid, char_id=char_id)


def load_legacy(uid: str, *, char_id: str) -> list[dict]:
    """加载全部事实条目（含 pending/confirmed/archived）"""
    p = _facts_path(uid, char_id=char_id)
    if not p.exists():
        return []
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or []
        return data if isinstance(data, list) else []
    except Exception as e:
        log_error("relationship_facts.load", e)
        return []


def save(uid: str, facts: list[dict], *, char_id: str) -> bool:
    """原子写入事实列表"""
    from core.memory import domain_cutover as dc
    if dc.active(uid, char_id):
        dc.save_snapshot(uid, char_id, "relationship_facts", facts)
        from core.memory.provenance_log import append
        append(str(uid), char_id, artifact="unified_facts", trigger_signal="relationship_admin_update")
        return True
    p = _facts_path(uid, char_id=char_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = yaml.dump(
            facts,
            allow_unicode=True,
            default_flow_style=False,
            sort_keys=False,
            indent=2,
        )
        return safe_write_text(p, text)
    except Exception as e:
        log_error("relationship_facts.save", e)
        return False


# ── 注入侧（复用 LoreEngine 原生 enabled 闸门）───────────────────────────────
# 施工单 07 §0.2：实际闸门用 enabled:true/false，status 只作语义注解。
# load_entries() → _normalize_entry() 已原生跳过 enabled:false 条目，
# 无需在此层额外过滤 status，直接复用现成机制。

def match(
    uid: str,
    user_message: str,
    history: list[dict] | None = None,
    *,
    char_id: str,
) -> list[str]:
    """
    匹配关系事实，返回命中的 content 列表（按 insertion_order 升序）。
    闸门：enabled:true 的条目才被注入；建议器写 enabled:false，confirm 后才开。
    接口与 lore_engine.match() 相同，直接拼入 lore_entries。
    """
    facts = load(uid, char_id=char_id)
    if not facts:
        return []

    from core.lore_engine import LoreEngine
    engine = LoreEngine()
    # load_entries 内部调用 _normalize_entry，原生跳过 enabled:false
    engine.load_entries(facts)
    if not engine.entries:
        return []

    return engine.match(user_message, history)
