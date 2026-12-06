"""统一用户事实契约与检索接口（批次 02，工单 §4 / A2）。

user_profile / user_facts / user_identity / temporal_facts 各自存着
用户事实的不同切片，字段语义不一。本模块不合并物理表，而是建立
统一契约（FactRecord 字段集）+ 适配层：把四个来源投影成同一种
事实记录，并提供统一的写入闸门、冲突裁决与按任务筛选的检索。

契约字段（工单 §4）：fact_id / subject / predicate / value / scope /
source_message_ids / source_type / confidence / status /
effective_from / effective_to / last_verified_at / supersedes_fact_id /
sensitivity，另加 category（事实类别）与 char_id（角色隔离）。

写入规则：推断不得冒充明确陈述（source_type=inferred 只能落
inferred 状态）；新旧冲突保留历史与来源，旧事实转 superseded、
不静默删除；临时事实必须带 effective_to 或复核策略（status 流转
在 adjudicate 中按 now 判定 expired）。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Iterable

STATUSES = frozenset(
    {"confirmed", "inferred", "pending", "superseded", "expired", "rejected"})
CATEGORIES = frozenset({
    "identity", "reality_environment", "preference", "dynamic_state",
    "project_state", "relationship", "dietary_constraint", "inventory",
    "identity_trait",
    "health", "habit", "stable", "music_preference", "media_preference", "unclassified",
})

# 任务类别 → 允许读入的事实类别（§4 Prompt 读取规则：按任务筛选，
# 禁止全部事实每轮注入；未登记的任务不默认放行任何类别）。
TASK_CATEGORY_MAP: dict[str, frozenset[str]] = {
    "food": frozenset({"dietary_constraint", "reality_environment",
                       "inventory", "preference"}),
    "code": frozenset({"project_state", "reality_environment", "preference"}),
    "schedule": frozenset({"dynamic_state", "reality_environment",
                           "preference"}),
    "relationship": frozenset({"relationship", "preference", "identity"}),
    "health": frozenset({"health", "habit", "reality_environment"}),
}

_USER_FACTS_CATEGORY = {
    "timezone": "reality_environment",
    "device_os": "reality_environment",
    "project_paths": "project_state",
    "known_projects": "project_state",
    "stable_preferences": "preference",
    "writing_style_preferences": "preference",
    "tool_usage_preferences": "preference",
    "preferred_language": "preference",
    "pronoun": "identity",
}

_TEMPORAL_STATUS_MAP = {
    "valid": "confirmed", "pending": "pending",
    "superseded": "superseded", "expired": "expired",
}


def _fact_id(subject: str, predicate: str, value: Any,
             source_message_ids: Iterable[str]) -> str:
    raw = json.dumps([subject, predicate, value, sorted(source_message_ids)],
                     ensure_ascii=False, sort_keys=True)
    return "fact:" + hashlib.sha256(raw.encode()).hexdigest()[:20]


def normalize_fact(*, subject: str, predicate: str, value: Any,
                   category: str = "preference", status: str = "pending",
                   scope: str = "user", source_message_ids=None,
                   source_type: str = "user_statement", confidence: float = 1.0,
                   effective_from: float | None = None,
                   effective_to: float | None = None,
                   last_verified_at: float | None = None,
                   supersedes_fact_id: str | None = None,
                   sensitivity: str = "normal", char_id: str = "",
                   fact_id: str | None = None) -> dict[str, Any]:
    """按统一契约构造一条事实记录；非法状态/类别直接抛错，不静默收。"""
    if status not in STATUSES:
        raise ValueError(f"invalid fact status: {status!r}")
    if category not in CATEGORIES:
        raise ValueError(f"invalid fact category: {category!r}")
    if source_type == "inferred" and status == "confirmed":
        raise ValueError("inferred facts must not pose as confirmed")
    ids = [str(x) for x in (source_message_ids or []) if str(x)]
    return {
        "fact_id": fact_id or _fact_id(subject, predicate, value, ids),
        "subject": str(subject), "predicate": str(predicate), "value": value,
        "scope": str(scope), "source_message_ids": ids,
        "source_type": str(source_type), "confidence": float(confidence),
        "status": status,
        "effective_from": effective_from, "effective_to": effective_to,
        "last_verified_at": last_verified_at,
        "supersedes_fact_id": supersedes_fact_id,
        "sensitivity": str(sensitivity), "category": category,
        "char_id": str(char_id or ""),
    }


def gate_write(turn: dict, *, subject: str, predicate: str, value: Any,
               source_message_id: str | None = None,
               source_type: str = "user_statement") -> dict[str, Any]:
    """事实写入闸门（配合 turn_interpretation 的解释结构）。

    返回 {allowed, status, reason}：只有用户本人当前事实断言可落
    confirmed；引用/转述/假设/第三方主语一律拒绝并给出原因；推断
    来源允许写入但状态降为 inferred，永不冒充 confirmed。
    """
    from core.memory.turn_interpretation import extractable_assertions
    if not isinstance(turn, dict):
        return {"allowed": False, "status": "rejected", "reason": "no_turn"}
    if turn.get("subject_hint") == "third_party" or subject != "user":
        return {"allowed": False, "status": "rejected",
                "reason": "subject_not_user"}
    if not extractable_assertions(turn):
        return {"allowed": False, "status": "rejected",
                "reason": "not_asserted"}
    if source_type not in {"user_statement", "user_confirmation", "structured_trusted", "inferred"}:
        return {"allowed": False, "status": "rejected", "reason": "untrusted_source"}
    if source_type == "inferred":
        return {"allowed": True, "status": "inferred", "reason": "inferred_source"}
    return {"allowed": True, "status": "confirmed", "reason": "user_asserted"}


def adjudicate(facts: list[dict], *, now: float | None = None) -> list[dict]:
    """冲突裁决：同 (subject, char_id, predicate) 只保留一条 current。

    - effective_to 已过 → expired（动态事实不作当前事实）
    - 多条 confirmed 并存 → effective_from（缺省按 last_verified_at/
      0）最新者胜出，其余转 superseded，胜出者 supersedes_fact_id
      指向被替代者；历史记录全部保留，不删除
    - rejected / inferred 不参与 confirmed 的胜负
    返回新列表（不改入参）。
    """
    now = time.time() if now is None else now
    rows = [dict(f) for f in facts]
    for row in rows:
        if row.get("status") in ("superseded", "rejected"):
            continue
        eto = row.get("effective_to")
        if eto is not None and float(eto) <= now:
            row["status"] = "expired"
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        if row.get("status") == "confirmed":
            key = (row.get("subject"), row.get("char_id", ""),
                   row.get("predicate"))
            groups.setdefault(key, []).append(row)
    for group in groups.values():
        if len(group) < 2:
            continue
        def _rank(f):
            return (f.get("effective_from") or f.get("last_verified_at") or 0,
                    f["fact_id"])
        winner = max(group, key=_rank)
        for row in group:
            if row is not winner:
                row["status"] = "superseded"
        losers = [r for r in group if r is not winner]
        if losers:
            winner["supersedes_fact_id"] = max(losers, key=_rank)["fact_id"]
    return rows


def current_facts(facts: list[dict], *, now: float | None = None) -> list[dict]:
    """当前有效事实：裁决后仍为 confirmed / inferred 的记录。"""
    now = time.time() if now is None else now
    return [f for f in adjudicate(facts, now=now)
            if f.get("status") in ("confirmed", "inferred")
            and (f.get("effective_from") is None or float(f["effective_from"]) <= now)]


_FOOD_RELEVANT_HEALTH_RE = re.compile(
    r"(饮食|忌口|禁食|吃|喝|食物|食材|海鲜|花生|坚果|牛奶|乳糖|麸质|小麦|鸡蛋|大豆|"
    r"虾|蟹|贝|酒精|饮酒|咖啡|辣|辛辣|油腻|生冷|高糖|低糖|低盐|素食|食谱|餐|"
    r"食物过敏|对.{1,8}过敏|过敏体质|"
    r"food|diet|dietary|eat|drink|lactose|gluten|peanut|nut|seafood|shellfish|vegan|vegetarian)",
    re.IGNORECASE,
)


def _is_food_relevant_health_fact(fact: dict[str, Any]) -> bool:
    if fact.get("category") != "health":
        return False
    haystack = " ".join(
        str(part or "")
        for part in (fact.get("subject"), fact.get("predicate"), fact.get("value"))
    )
    return bool(_FOOD_RELEVANT_HEALTH_RE.search(haystack))


def select_for_task(facts: list[dict], task_category: str | None,
                    *, now: float | None = None) -> list[dict]:
    """按任务类别筛选当前事实；未登记任务返回空，绝不全量放行。"""
    task = str(task_category or "")
    allowed = TASK_CATEGORY_MAP.get(task)
    if not allowed:
        return []
    return [
        f for f in current_facts(facts, now=now)
        if (
            f.get("category") in allowed
            or (task == "food" and _is_food_relevant_health_fact(f))
        )
        and not (task != "food" and (
            f.get("tag") == "pref.food" or f.get("source_module") == "food_memory"
            or str(f.get("subject", "")).startswith("food:")))
    ]


class FactLedger:
    """统一契约的内存账本：写入经裁决，历史只转状态不删除。

    供写入侧在落既有存储前做契约校验与冲突裁决，也作为适配层
    投影结果的统一容器。本类不落盘、不新建数据库。
    """

    def __init__(self, facts: Iterable[dict] | None = None):
        self._facts: list[dict] = [dict(f) for f in (facts or [])]

    def add(self, **kwargs) -> dict:
        fact = normalize_fact(**kwargs)
        self._facts.append(fact)
        # 状态流转以全部记录的最大 effective_from 为时间锚，避免用
        # 「现在」误杀尚未生效的未来事实；current() 再按 now 过滤。
        anchor = max(
            [f.get("effective_from") or 0 for f in self._facts] + [0])
        self._facts = adjudicate(self._facts, now=anchor)
        return next(f for f in self._facts if f["fact_id"] == fact["fact_id"])

    def all(self) -> list[dict]:
        return [dict(f) for f in self._facts]

    def current(self, *, now: float | None = None) -> list[dict]:
        return current_facts(self._facts, now=now)


# ── 适配层：既有四个来源 → 统一契约（只读投影，不迁移物理表）──────

def adapt_user_facts_dict(facts: dict, *, uid: str, char_id: str) -> list[dict]:
    """user_facts.load_user_facts 的 dict → FactRecord 列表。"""
    out: list[dict] = []
    for key, value in (facts or {}).items():
        if value is None or value == "" or value == []:
            continue
        out.append(normalize_fact(
            subject="user", predicate=str(key), value=value,
            category=_USER_FACTS_CATEGORY.get(str(key), "preference"),
            status="confirmed", source_type="legacy_user_facts",
            confidence=0.9, char_id=char_id,
            fact_id=f"uf:{uid}:{char_id}:{key}"))
    return out


def adapt_temporal_claims(claims: Iterable[dict], *,
                          char_id: str = "") -> list[dict]:
    """temporal_facts 的 claim 记录 → FactRecord 列表。"""
    out: list[dict] = []
    for row in claims or []:
        if not isinstance(row, dict) or not row.get("topic"):
            continue
        out.append(normalize_fact(
            subject="user", predicate=f"temporal.{row['topic']}",
            value=row.get("value"), category="dynamic_state",
            status=_TEMPORAL_STATUS_MAP.get(str(row.get("status")), "pending"),
            source_message_ids=[row["source_id"]] if row.get("source_id") else [],
            source_type="temporal_claim", confidence=0.95,
            effective_from=row.get("valid_from"),
            effective_to=row.get("valid_to"),
            last_verified_at=row.get("recorded_at"),
            supersedes_fact_id=None, char_id=char_id,
            fact_id=f"tf:{row.get('id')}"))
    return out


def adapt_profile_dict(profile: dict, *, uid: str, char_id: str) -> list[dict]:
    """user_profile 的标量字段与 important_facts → FactRecord 列表。"""
    out: list[dict] = []
    for key, category in (("name", "identity"), ("location", "reality_environment"),
                          ("occupation", "project_state")):
        value = (profile or {}).get(key)
        if isinstance(value, str) and value.strip() and "未知" not in value:
            out.append(normalize_fact(
                subject="user", predicate=f"profile.{key}", value=value,
                category=category, status="confirmed",
                source_type="legacy_profile", confidence=0.85,
                char_id=char_id, fact_id=f"up:{uid}:{char_id}:{key}"))
    for idx, raw in enumerate((profile or {}).get("important_facts") or []):
        text = raw.get("text") if isinstance(raw, dict) else raw
        if isinstance(text, str) and text.strip():
            raw = raw if isinstance(raw, dict) else {}
            tag = str(raw.get("tag") or "misc")
            category = {"pref.food": "dietary_constraint", "status.project": "project_state",
                        "health": "health", "habit": "habit", "stable": "stable",
                        "pref.music": "music_preference", "pref.media": "media_preference"}.get(tag, "unclassified")
            status = raw.get("status", "confirmed") if category != "unclassified" else "pending"
            source_type = raw.get("source_type", "legacy_profile")
            if source_type == "inferred" and status == "confirmed":
                status = "inferred"
            if raw.get("subject", "user") != "user" or raw.get("assertion_status", "fact") in {"quoted", "hypothetical"}:
                status = "pending"
            fact = normalize_fact(
                subject=raw.get("subject", "user"), predicate=f"profile.important_facts.{idx}",
                value=text, category=category, status=status,
                source_type=source_type, confidence=raw.get("confidence", 0.8),
                source_message_ids=raw.get("source_message_ids") or [],
                sensitivity=raw.get("sensitivity", "normal"),
                effective_from=raw.get("effective_from"), effective_to=raw.get("effective_to"),
                last_verified_at=raw.get("last_verified_at"),
                supersedes_fact_id=raw.get("supersedes_fact_id") or raw.get("supersedes"),
                char_id=char_id,
                fact_id=f"up:{uid}:{char_id}:important:{idx}")
            fact.update(tag=tag, source_module=raw.get("source_module", "user_profile"),
                        source_record_id=str(raw.get("source_record_id") or idx))
            out.append(fact)
    return out


def adapt_identity_dict(identity: dict, *, uid: str, char_id: str) -> list[dict]:
    """user_identity 的行为维度 → inferred 事实（推导来源，如实标注）。"""
    out: list[dict] = []
    for key, row in (identity or {}).items():
        if not isinstance(row, dict) or not row.get("text"):
            continue
        out.append(normalize_fact(
            subject="user", predicate=f"identity.{key}", value=row["text"],
            category="identity_trait", status="inferred",
            source_type="inferred", confidence=float(row.get("confidence") or 0.5),
            last_verified_at=row.get("last_updated"), char_id=char_id,
            fact_id=f"ui:{uid}:{char_id}:{key}"))
    return out


def _read_migrated_facts(uid: str, char_id: str) -> list[dict]:
    """Read confirmed migrated facts directly from character_self_db."""
    from core.sandbox import get_paths
    if not get_paths().character_self_db(uid, char_id=char_id).exists():
        return []
    from core import character_self_db as self_db
    rows: list[dict] = []
    offset = 0
    while True:
        result = json.loads(self_db.db_query(
            "migrated_facts", None, None, 50, offset,
            _lossless=True, user_id=uid, char_id=char_id,
        ))
        if not result.get("ok"):
            if result.get("code") == "table_not_found":
                return []
            raise RuntimeError(f"query migrated_facts: {result.get('code')}")
        batch = result.get("rows") or []
        rows.extend(batch)
        if len(batch) < 50:
            break
        offset += 50
    facts: list[dict] = []
    for row in rows:
        try:
            value = json.loads(row.get("value_text") or "null")
        except ValueError:
            value = row.get("value_text")
        if isinstance(value, dict) and isinstance(value.get("_fact_record"), dict):
            facts.append({
                **value["_fact_record"],
                "source_module": row.get("source_module"),
                "source_record_id": row.get("source_record_id"),
                "source_ref": row.get("source_ref"),
            })
            continue
        facts.append({
            "fact_id": row.get("fact_id"),
            "subject": row.get("subject"),
            "predicate": (
                "relationship_fact:" + str(row.get("source_record_id"))
                if row.get("predicate") == "relationship_fact"
                and row.get("source_module") == "relationship_facts"
                else row.get("predicate")
            ),
            "value": value,
            "status": row.get("status"),
            "category": row.get("category"),
            "sensitivity": row.get("sensitivity"),
            "source_module": row.get("source_module"),
            "source_record_id": row.get("source_record_id"),
            "source_ref": row.get("source_ref"),
            "char_id": char_id,
            "source_type": "legacy_migration",
            "confidence": 1.0,
            "source_message_ids": [row["source_ref"]] if row.get("source_ref") else [],
            "effective_from": row.get("migrated_at"),
            "effective_to": None,
        })
    return facts


def retrieve_facts(uid: str, *, char_id: str,
                   task_category: str | None = None,
                   now: float | None = None) -> list[dict]:
    """统一检索入口：汇合四个来源的投影 → 裁决 → 按任务筛选。

    任何来源读取失败只跳过该来源（fail-open），不阻塞回复链路。
    task_category 为空时返回全部当前事实（供观测/调试），Prompt
    注入侧必须传任务类别走 select 口径。
    """
    facts: list[dict] = []
    try:
        from core.memory import user_facts
        facts += adapt_user_facts_dict(
            user_facts.load_user_facts(uid, char_id=char_id),
            uid=uid, char_id=char_id)
    except Exception:
        pass
    try:
        from core.memory import user_profile
        profile = user_profile.load(uid, char_id=char_id)
        facts += adapt_profile_dict(profile, uid=uid, char_id=char_id)
        facts += adapt_temporal_claims(profile.get("temporal_facts") or [],
                                       char_id=char_id)
    except Exception:
        pass
    # user_identity.load 是 async（带 uid_lock），同步检索入口不强拉；
    # 身份维度由 adapt_identity_dict 提供投影，需要的异步调用方自行汇合。
    try:
        import yaml as _yaml
        from core.memory import user_identity as _ui
        _path = _ui._identity_read_file(uid, char_id=char_id)
        if _path.exists():
            _raw = _yaml.safe_load(_path.read_text(encoding="utf-8")) or {}
            if isinstance(_raw, dict):
                facts += adapt_identity_dict(_raw, uid=uid, char_id=char_id)
    except Exception:
        pass
    try:
        facts += _read_migrated_facts(uid, char_id)
    except Exception:
        pass
    # Exact projections coalesce while retaining the authoritative later row.
    unique = {}
    for fact in facts:
        key = (fact.get("subject"), fact.get("predicate"), json.dumps(fact.get("value"), sort_keys=True, ensure_ascii=False))
        unique[key] = fact
    facts = list(unique.values())
    if task_category is None:
        return current_facts(facts, now=now)
    return select_for_task(facts, task_category, now=now)


def retrieve_fact_ids(uid: str, *, char_id: str,
                      task_category: str | None = None,
                      now: float | None = None) -> list[str]:
    """给多通道召回 Q6 用的 ID 级候选（批次 01 遗留补齐）。"""
    return [f["fact_id"] for f in retrieve_facts(
        uid, char_id=char_id, task_category=task_category, now=now)]
