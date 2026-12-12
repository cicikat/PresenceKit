"""Session Working Memory —— 会话工作记忆协调机制（记忆 ABCD 工单批次 01，§2/A3）。

解决的问题：每轮检索过度依赖当前用户最后一句话，召回焦点随输入漂移。
本模块不是新的长期记忆数据库：它只保存当前会话的紧凑线程状态
（主题/目标/已确认决定/未完成问题/承诺/证据引用），不复制整段聊天、
不复制 Event Store 原始事件。长期事实仍归 user_facts/user_profile 等
既有模块；本模块只回答「当前在讨论什么、挂起了什么」。

组成：
- SessionWorkingState：按 owner_id + character_id + session_id
  （+可选 space_id）隔离的状态；active_thread 单主线 +
  suspended_threads 有上限 + closed_threads；带 version 做乐观并发
  控制，旧版本不得覆盖新版本，更新失败保留上一有效版本。
- 话题状态机 classify_transition：CONTINUE / SIDE_TURN / SWITCH /
  RESUME / BRANCH / CLOSE，判断优先级见工单 §2.2。纯规则实现，
  普通消息不产生任何额外 LLM 调用；模糊判断只记录待异步提示，
  不阻塞回复。
- 多通道召回 recall：Q1 当前消息 / Q2 引用上下文 / Q3 当前主线 /
  Q4 近期 2-3 轮 / Q5 未完成事项 / Q6 按任务筛选的用户事实 /
  Q7 长期记忆，各通道独立检索，加权 RRF 合并；权重配置化
  （config: session_working_memory.channel_weights），不写死。
- Thread Anchor：build_thread_anchor 只渲染 active thread 的短锚点，
  供 Prompt 在靠近当前消息处注入；suspended/closed 默认不注入。

持久化：WorkingMemoryStore 默认内存实现；给定 base_dir 时落 JSON
文件。生产路径由 default_store() 经 path_resolver 的
``session_working_memory`` artifact 解析（与 history / recall_trace
同根，复用现有 Session State 持久化布局），不新建数据库。

开关：config ``session_working_memory.enabled``（默认开）关闭后
reality_context 回退原召回路径；``anchor_enabled`` 单独关锚点注入。
管理面热更新见 admin/routers/settings_feature_flags.py 的
session_working_memory 开关。
"""
from __future__ import annotations

from contextlib import nullcontext
from core.scoped_file_lock import file_lock
import copy
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# ── 常量（上限均为防无限增长的硬顶，可经 config 覆盖条目见 settings） ──
MAX_SUSPENDED_THREADS = 8
MAX_CLOSED_THREADS = 8
MAX_LIST_ITEMS = 10
MAX_ITEM_CHARS = 120
MAX_TOPIC_CHARS = 80
MAX_SUMMARY_CHARS = 240
RECENT_WINDOW = 3          # Q4 近期通道只看最近 2-3 轮
REPLY_NEIGHBOR_LIMIT = 5   # Q2 以 message_id 为种子的邻近事件上限（§5.3）
RRF_K = 60

TRANSITIONS = ("CONTINUE", "SIDE_TURN", "SWITCH", "RESUME", "BRANCH", "CLOSE")

# 通道默认权重（§2.3）：Q1 最高，Q2 接近 Q1，Q3 提供连续性，
# Q4 只辅助，Q5 保留未完成事项，Q6/Q7 按相关性补充。可被 config 覆盖。
DEFAULT_CHANNEL_WEIGHTS: dict[str, float] = {
    "Q1_current": 1.0,
    "Q2_reply": 0.9,
    "Q3_thread": 0.7,
    "Q4_recent": 0.4,
    "Q5_open_items": 0.6,
    "Q6_user_facts": 0.5,
    "Q7_long_term": 0.5,
}
CHANNELS = tuple(DEFAULT_CHANNEL_WEIGHTS)

# 显式切换新主题时旧主线通道的降权系数（§2.3）：降权但不删除。
SWITCH_THREAD_WEIGHT_MULTIPLIER = 0.35

_CLOSE_CUES = ("话题结束", "先结束", "结束吧", "不用再提", "不聊这个了",
               "到此为止", "这个话题先放下吧")
_SWITCH_CUES = ("换个话题", "换一个话题", "聊点别的", "说点别的", "聊聊别的")
_RESUME_CUES = ("回到", "回到刚才", "接着刚才", "继续刚才", "刚才那个")
_BRANCH_CUES = ("子问题", "单独开个", "单独问个", "分支问题")
_CONTINUE_CUES = ("继续", "接着", "那怎么办", "真的吗", "这个呢", "然后呢",
                  "后来呢", "怎么办")


@dataclass
class MessageRecord:
    """带真实 message_id 的结构化消息（测试夹具与调用方共用形状）。"""
    message_id: str
    text: str
    ts: float = 0.0
    thread_hint: str | None = None


# ── 配置 ──────────────────────────────────────────────────────────────

def session_working_memory_settings(config: dict | None = None) -> dict:
    """读 session_working_memory 配置段（fail-open，缺省即默认开）。"""
    cfg = config
    if cfg is None:
        try:
            from core.config_loader import get_config
            cfg = get_config() or {}
        except Exception:
            cfg = {}
    section = cfg.get("session_working_memory") or {}
    weights = dict(DEFAULT_CHANNEL_WEIGHTS)
    raw_weights = section.get("channel_weights") or {}
    if isinstance(raw_weights, dict):
        for name, value in raw_weights.items():
            if name in weights:
                try:
                    weights[name] = float(value)
                except (TypeError, ValueError):
                    pass
    return {
        "enabled": bool(section.get("enabled", True)),
        "anchor_enabled": bool(section.get("anchor_enabled", True)),
        "channel_weights": weights,
        "max_suspended_threads": int(section.get(
            "max_suspended_threads", MAX_SUSPENDED_THREADS) or MAX_SUSPENDED_THREADS),
    }


# ── 工具 ──────────────────────────────────────────────────────────────

def _clip(text: str, limit: int) -> str:
    text = str(text or "").strip()
    return text[:limit]


def _clip_list(items, limit: int = MAX_LIST_ITEMS) -> list[str]:
    out = []
    for item in items or []:
        value = _clip(item, MAX_ITEM_CHARS)
        if value and value not in out:
            out.append(value)
        if len(out) >= limit:
            break
    return out


def _scope_key(owner_id, character_id, session_id, space_id=None) -> str:
    return "\x1f".join([str(owner_id), str(character_id), str(session_id),
                        str(space_id or "")])


def _excerpt_ends(thread: dict) -> list:
    """Older writers can replace the summary without maintaining offsets."""
    length = len(thread.get("summary", ""))
    spans = thread.get("excerpt_ends")
    last = 0
    if isinstance(spans, list) and spans:
        for pair in spans:
            if not (isinstance(pair, list) and len(pair) == 2 and
                    type(pair[0]) is int and last < pair[0] <= length):
                break
            last = pair[0]
        else:
            if last == length:
                return spans
    return [[length, None]] if length else []


def _append_excerpt(thread: dict, message: MessageRecord, *, created: bool) -> None:
    """Keep offsets into the existing bounded summary; never store a second quote."""
    text = _clip(message.text, MAX_ITEM_CHARS)
    summary = thread.get("summary", "")
    if created:
        thread["topic_ts"] = message.ts
        if summary:
            thread["excerpt_ends"] = [[len(summary), message.ts]]
    if not text or text in summary:
        return
    ends = _excerpt_ends(thread)
    joined = f"{summary}；{text}" if summary else text
    cut = max(0, len(joined) - MAX_SUMMARY_CHARS)
    thread["summary"] = joined[cut:]
    thread["excerpt_ends"] = [[end - cut, ts] for end, ts in [*ends, [len(joined), message.ts]] if end > cut]


def _anchor_excerpts(thread: dict, covered, *, timed=False) -> list[str]:
    from core.reality_clock import evidence_time

    summary = thread.get("summary", "")
    topic = thread.get("topic", "")
    excluded = {str(c or "").strip() for c in covered}
    fields = [thread.get("goal"), *thread.get("decisions", []),
              *thread.get("open_questions", []), *thread.get("commitments", [])]
    excluded.update(fields)
    start, chunks, topics, stamps = 0, [], set(), {}
    # Older stores have no per-quote timestamps. last_active_at is NOT evidence.
    for end, ts in _excerpt_ends(thread):
        raw = summary[start:end]
        quote = raw.removeprefix("；") if start else raw
        start = end
        if not quote:
            continue
        topics.add(_extract_topic(quote))
        when = evidence_time(ts)
        stamp = when.strftime("%Y-%m-%d %H:%M" if timed else "%Y-%m-%d") if when else "日期不详"
        stamps[quote] = stamp
        if quote in excluded:
            continue
        if not chunks or chunks[-1][0] != stamp:
            chunks.append((stamp, []))
        chunks[-1][1].append(quote)
    lines = []
    if topic and topic not in topics and topic not in excluded:
        when = evidence_time(thread.get("topic_ts"))
        stamp = when.strftime("%Y-%m-%d %H:%M" if timed else "%Y-%m-%d") if when else "日期不详"
        lines.append(f"主题：[{stamp}]{topic}")
    if chunks:
        lines.append("话题摘录：" + "；".join(f"[{date}]{'；'.join(quotes)}" for date, quotes in chunks))
    for label, entries in (("目标", [thread.get("goal")]), ("已确认决定", thread.get("decisions", [])),
                           ("未完成问题", thread.get("open_questions", [])), ("待办承诺", thread.get("commitments", []))):
        if any(entries):
            lines.append(label + "：" + "；".join(f"[{stamps.get(item, '日期不详')}]{item}" for item in entries if item))
    return lines


def _new_thread(*, topic, goal="", summary="", decisions=None,
                open_questions=None, commitments=None, evidence_refs=None,
                parent_thread_id=None, parent_topic=None) -> dict:
    now = time.time()
    thread = {
        "thread_id": "th-" + uuid.uuid4().hex[:12],
        "topic": _clip(topic, MAX_TOPIC_CHARS) or "新话题",
        "summary": _clip(summary, MAX_SUMMARY_CHARS),
        "goal": _clip(goal, MAX_SUMMARY_CHARS),
        "decisions": _clip_list(decisions),
        "open_questions": _clip_list(open_questions),
        "commitments": _clip_list(commitments),
        "evidence_refs": _clip_list(evidence_refs, limit=20),
        "status": "active",
        "last_active_at": now,
    }
    if parent_thread_id:
        thread["parent_thread_id"] = parent_thread_id
        thread["parent_topic"] = parent_topic or ""
    return thread


def _empty_state(owner_id, character_id, session_id, space_id=None) -> dict:
    return {
        "owner_id": str(owner_id),
        "character_id": str(character_id),
        "session_id": str(session_id),
        "space_id": str(space_id or ""),
        "active_thread": None,
        "suspended_threads": [],
        "closed_threads": [],
        "message_thread_index": {},
        "version": 0,
        "updated_at": time.time(),
    }


def _normalize_thread(thread, *, status: str) -> dict:
    """旧落盘线程可能缺字段：按 _new_thread 的字段集补默认值，不改已有值。"""
    if not isinstance(thread, dict):
        return thread
    out = dict(thread)
    out.setdefault("thread_id", "th-" + uuid.uuid4().hex[:12])
    out.setdefault("topic", "")
    out.setdefault("summary", "")
    out.setdefault("goal", "")
    out.setdefault("decisions", [])
    out.setdefault("open_questions", [])
    out.setdefault("commitments", [])
    out.setdefault("evidence_refs", [])
    out.setdefault("status", status)
    out.setdefault("last_active_at", 0)
    return out


def _normalize_state(state: dict, *, owner_id, character_id, session_id,
                     space_id=None) -> dict:
    """旧落盘状态兼容（批次 07 兼容维度②）：缺失字段按空状态补齐。

    只补缺、不覆盖：已有值（含 version）原样保留，CAS 口径不变；
    保证 apply_turn / open_thread / anchor 对无 thread 字段的旧会话
    不抛 KeyError，协调层不必靠 fetch 层 fail-open 静默失效。
    """
    base = _empty_state(owner_id, character_id, session_id, space_id)
    out = dict(state)
    for key, default in base.items():
        out.setdefault(key, default)
    if isinstance(out.get("active_thread"), dict):
        out["active_thread"] = _normalize_thread(out["active_thread"],
                                                  status="active")
    for field, status in (("suspended_threads", "suspended"),
                          ("closed_threads", "closed")):
        rows = out.get(field)
        if isinstance(rows, list):
            out[field] = [
                _normalize_thread(t, status=status)
                if isinstance(t, dict) else t for t in rows]
    if not isinstance(out.get("message_thread_index"), dict):
        out["message_thread_index"] = {}
    return out


def _overlap_len(a: str, b: str) -> int:
    """a 与 b 的最长公共子串长度（话题连续性的廉价规则信号）。"""
    if not a or not b:
        return 0
    best = 0
    for i in range(len(a)):
        for j in range(len(b)):
            k = 0
            while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                k += 1
            if k > best:
                best = k
    return best


def _extract_topic(text: str) -> str:
    cleaned = str(text or "")
    for cue in _SWITCH_CUES + _RESUME_CUES + _BRANCH_CUES:
        cleaned = cleaned.replace(cue, " ")
    cleaned = re.sub(r"[，,。.!！?？：:；;、\s]+", " ", cleaned).strip()
    cleaned = re.sub(r"^(聊聊|说说|聊|说|我们|我想|想)\s*", "", cleaned).strip()
    return _clip(cleaned, 24) or "新话题"


# ── 话题状态机（§2.2，纯规则，零 LLM） ───────────────────────────────

def classify_transition(*, message_text: str, reply_message_id: str | None = None,
                        reply_thread_id: str | None = None,
                        active_thread: dict | None = None,
                        suspended_threads: list | None = None,
                        recent_texts: list | None = None) -> str:
    """判断本轮与现有线程的关系。优先级：

    1. 有效 reply_context / 被引用 message_id 指向的线程；
    2. 明确用户指令（结束/切换/恢复/分支）；
    3. 与 active thread 的语义/实体连续性（子串重叠 + 承接词）；
    4. 最近 2-3 轮辅助（recent_texts 只参与连续性判定，不单独改判）；
    5. 无法确定时保持原主线（有 active 时 SIDE_TURN，无 active 时 CONTINUE）。
    """
    text = str(message_text or "")
    suspended = suspended_threads or []

    # 1) 引用优先：指向 suspended → RESUME；指向 active → CONTINUE
    if reply_thread_id:
        if active_thread and reply_thread_id == active_thread.get("thread_id"):
            return "CONTINUE"
        if any(t.get("thread_id") == reply_thread_id for t in suspended):
            return "RESUME"
        # 引用指向未知线程但确有引用目标：以引用为准恢复语境
        if reply_message_id:
            return "RESUME"

    # 2) 明确指令
    if any(cue in text for cue in _CLOSE_CUES):
        return "CLOSE"
    if any(cue in text for cue in _RESUME_CUES):
        # 恢复必须能指到某个挂起线程（指名或证据重叠），否则是延续当前主线
        for thread in suspended:
            if _overlap_len(text, str(thread.get("topic") or "")) >= 2:
                return "RESUME"
        if "刚才那个" in text or "继续刚才" in text:
            return "CONTINUE" if active_thread else "RESUME"
        if suspended and ("回到" in text or "接着刚才" in text):
            return "RESUME"
    if any(cue in text for cue in _BRANCH_CUES) and active_thread:
        return "BRANCH"
    if any(cue in text for cue in _SWITCH_CUES):
        return "SWITCH"

    # 3) 与 active thread 的连续性
    if active_thread:
        anchor_text = " ".join([
            str(active_thread.get("topic") or ""),
            str(active_thread.get("summary") or ""),
            str(active_thread.get("goal") or ""),
        ])
        if _overlap_len(text, anchor_text) >= 2:
            return "CONTINUE"
        if any(cue in text for cue in _CONTINUE_CUES):
            return "CONTINUE"
        # 4) 最近窗口里出现过主线词，也算承接
        for recent in (recent_texts or [])[-RECENT_WINDOW:]:
            if _overlap_len(str(recent), anchor_text) >= 2 and \
                    _overlap_len(text, str(recent)) >= 2:
                return "CONTINUE"
        # 5) 不确定：不覆盖主线
        return "SIDE_TURN"
    return "CONTINUE"


# ── 召回闸门（§5.2：有效引用/线程承接时不得被 low-information 跳过） ──

def should_skip_recall(text: str, *, has_reply_context: bool,
                       has_active_thread: bool, has_open_items: bool,
                       recall_policy: str = "seed") -> tuple[bool, str]:
    """委托 core.recall_gate.should_skip_recall（闸门逻辑的唯一实现）。"""
    from core.recall_gate import should_skip_recall as _gate
    return _gate(text, has_reply_context=has_reply_context,
                 has_active_thread=has_active_thread,
                 has_open_items=has_open_items,
                 recall_policy=recall_policy)


# ── 标签合并（§5.4：当前消息 > 引用 > active thread） ─────────────────

def get_merged_tags(*, current_text: str, reply_text: str = "",
                    thread_topic: str = "", thread_summary: str = ""):
    """合并三路标签并记录每个标签的来源；当前消息优先级最高。

    委托 core.tag_rules.get_merged_tags（标签合并的唯一实现）。
    """
    from core.tag_rules import get_merged_tags as _merged
    return _merged(current_text, reply_text=reply_text,
                   thread_topic=thread_topic, thread_summary=thread_summary)


# ── RRF 融合（§2.3：各通道独立检索后合并，权重配置化） ──────────────

def fuse_channels(channel_ids: dict[str, list[str]], *,
                  weights: dict[str, float] | None = None,
                  multipliers: dict[str, float] | None = None,
                  limit: int = 12) -> list[dict]:
    weights = {**DEFAULT_CHANNEL_WEIGHTS, **(weights or {})}
    multipliers = multipliers or {}
    scores = {}
    provenance = {}
    for channel, ids in (channel_ids or {}).items():
        weight = float(weights.get(channel, 0.3)) * float(multipliers.get(channel, 1.0))
        source_type = ("fact" if channel in {"Q6_user_facts", "Q6_facts"}
                       else "episode" if channel == "Q7_long_term" else "event")
        seen = set()
        for item_id in ids or []:
            if not item_id:
                continue
            key = (source_type, str(item_id))
            if key in seen:
                continue
            seen.add(key)
            # Only distinct hits take a rank within a channel. Other channels still vote.
            scores[key] = scores.get(key, 0.0) + weight / (RRF_K + len(seen))
            provenance.setdefault(key, []).append(channel)
    fused = [{"id": key[1], "source_id": key[1], "source_type": key[0],
              "rrf_score": round(score, 6), "channels": provenance[key],
              "visibility": "pending_hydration"}
             for key, score in scores.items()]
    fused.sort(key=lambda c: (-c["rrf_score"], c["source_type"], c["source_id"]))
    for rank, candidate in enumerate(fused, 1):
        candidate.update(rank=rank, score=candidate["rrf_score"],
                         channel=candidate["channels"][0], source_refs=[])
    return fused[:limit]


# ── 存储 ──────────────────────────────────────────────────────────────

class WorkingMemoryStore:
    """会话工作状态存储：内存 + 可选 JSON 文件持久化（每 scope 一文件）。

    save 以 expected_version 做 CAS：当前版本不符直接拒绝，旧版本
    不能覆盖新版本。所有读写深拷贝，调用方改返回值不污染存储。
    """

    def __init__(self, base_dir: str | Path | None = None):
        self._base_dir = Path(base_dir) if base_dir else None
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _path_for(self, key: str) -> Path | None:
        if self._base_dir is None:
            return None
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
        return self._base_dir / f"session_working_{digest}.json"

    def load(self, key: str) -> dict | None:
        with self._lock, (file_lock(self._path_for(key).with_suffix(".lock"))
                         if self._base_dir else nullcontext()):
            if self._base_dir is None and key in self._data:
                return copy.deepcopy(self._data[key])
            path = self._path_for(key)
            if path is not None and path.exists():
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(state, dict):
                        self._data[key] = state
                        return copy.deepcopy(state)
                except Exception as exc:
                    logger.warning("[working_memory] load failed key=%s: %s", key, exc)
            return None

    def save(self, key: str, state: dict, *, expected_version: int) -> bool:
        with self._lock, (file_lock(self._path_for(key).with_suffix(".lock"))
                         if self._base_dir else nullcontext()):
            current = self._data.get(key) if self._base_dir is None else None
            if current is None:
                path = self._path_for(key)
                if path is not None and path.exists():
                    try:
                        loaded = json.loads(path.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            current = loaded
                            self._data[key] = loaded
                    except Exception:
                        logger.warning("[working_memory] invalid persisted version; write refused")
                        return False
            current_version = int((current or {}).get("version", 0))
            if current_version != int(expected_version):
                return False
            new_state = copy.deepcopy(state)
            new_state["version"] = current_version + 1
            new_state["updated_at"] = time.time()
            path = self._path_for(key)
            if path is not None:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
                    tmp.write_text(json.dumps(new_state, ensure_ascii=False),
                                   encoding="utf-8")
                    tmp.replace(path)
                except Exception as exc:
                    logger.warning("[working_memory] persist failed: %s", exc)
                    return False
            self._data[key] = new_state
            return True


_default_store: WorkingMemoryStore | None = None


def default_store() -> WorkingMemoryStore:
    """生产默认存储：经 path_resolver 解析到既有 user_memory_root 布局。

    解析失败（测试/沙箱未初始化）时退回纯内存存储，fail-open 不阻塞回复。
    """
    global _default_store
    if _default_store is None:
        _default_store = WorkingMemoryStore()
    return _default_store


def store_for_scope(scope) -> WorkingMemoryStore:
    """按 MemoryScope 解析持久化目录（session_working_memory artifact）。"""
    try:
        from core.memory.path_resolver import resolve_path
        path = resolve_path(scope, "session_working_memory")
        return WorkingMemoryStore(base_dir=path.parent)
    except Exception:
        return default_store()


# ── 主协调器 ──────────────────────────────────────────────────────────

class SessionWorkingMemory:
    def __init__(self, store: WorkingMemoryStore | None = None,
                 config: dict | None = None):
        self._store = store or default_store()
        self._settings = session_working_memory_settings(config)

    # -- 状态读写 ------------------------------------------------------

    def load_state(self, *, owner_id, character_id, session_id,
                   space_id=None) -> dict:
        key = _scope_key(owner_id, character_id, session_id, space_id)
        state = self._store.load(key)
        if state is None:
            return _empty_state(owner_id, character_id, session_id, space_id)
        return _normalize_state(state, owner_id=owner_id,
                                character_id=character_id,
                                session_id=session_id, space_id=space_id)

    def save_state(self, state: dict, *, expected_version: int) -> bool:
        key = _scope_key(state["owner_id"], state["character_id"],
                         state["session_id"], state.get("space_id"))
        return self._store.save(key, state, expected_version=expected_version)

    def open_thread(self, *, owner_id, character_id, session_id, topic,
                    goal="", summary="", decisions=None, open_questions=None,
                    commitments=None, evidence_refs=None, space_id=None, _retries=4) -> dict:
        state = self.load_state(owner_id=owner_id, character_id=character_id,
                                session_id=session_id, space_id=space_id)
        version = int(state["version"])
        active = state.get("active_thread")
        if active and active.get("topic") != topic:
            self._suspend(state, active)
        thread = _new_thread(topic=topic, goal=goal, summary=summary,
                             decisions=decisions, open_questions=open_questions,
                             commitments=commitments,
                             evidence_refs=evidence_refs)
        state["active_thread"] = thread
        for ref in thread["evidence_refs"]:
            state["message_thread_index"][ref] = thread["thread_id"]
        if not self.save_state(state, expected_version=version):
            if _retries <= 0:
                raise RuntimeError("working_memory_version_conflict")
            return self.open_thread(owner_id=owner_id, character_id=character_id,
                session_id=session_id, topic=topic, goal=goal, summary=summary,
                decisions=decisions, open_questions=open_questions, commitments=commitments,
                evidence_refs=evidence_refs, space_id=space_id, _retries=_retries - 1)
        return self.load_state(owner_id=owner_id, character_id=character_id,
                               session_id=session_id, space_id=space_id)

    # -- 内部状态迁移 ---------------------------------------------------

    def _suspend(self, state: dict, thread: dict) -> None:
        thread = copy.deepcopy(thread)
        thread["status"] = "suspended"
        suspended = [t for t in state["suspended_threads"]
                     if t.get("thread_id") != thread["thread_id"]]
        suspended.append(thread)
        cap = int(self._settings.get("max_suspended_threads",
                                     MAX_SUSPENDED_THREADS))
        state["suspended_threads"] = suspended[-cap:] if cap > 0 else []

    def _close(self, state: dict, thread: dict) -> None:
        thread = copy.deepcopy(thread)
        thread["status"] = "closed"
        closed = [t for t in state["closed_threads"]
                  if t.get("thread_id") != thread["thread_id"]]
        closed.append(thread)
        state["closed_threads"] = closed[-MAX_CLOSED_THREADS:]

    def _resolve_reply_thread(self, state: dict,
                              reply_context: dict | None) -> str | None:
        if not reply_context:
            return None
        message_id = reply_context.get("message_id")
        if not message_id:
            return None
        index = state.get("message_thread_index") or {}
        if message_id in index:
            return index[message_id]
        for thread in [state.get("active_thread")] + \
                list(state.get("suspended_threads") or []) + \
                list(state.get("closed_threads") or []):
            if thread and message_id in (thread.get("evidence_refs") or []):
                return thread.get("thread_id")
        return None

    def _find_resume_target(self, state: dict, text: str) -> dict | None:
        candidates = list(state.get("suspended_threads") or []) + \
            list(state.get("closed_threads") or [])
        best, best_overlap = None, 1
        for thread in candidates:
            overlap = _overlap_len(text, str(thread.get("topic") or ""))
            if overlap > best_overlap:
                best, best_overlap = thread, overlap
        return best

    # -- 每轮主入口 ------------------------------------------------------

    def apply_turn(self, *, owner_id, character_id, session_id,
                   message: MessageRecord, reply_context: dict | None = None,
                   recent: list[MessageRecord] | None = None,
                   space_id=None, llm_classifier=None,
                   _force_save_failure: bool = False, _retries: int = 4) -> dict:
        """处理一轮用户消息：判状态迁移、更新线程状态、返回诊断。

        llm_classifier 只在规则无法判定时被「记录为待异步提示」，本函数
        绝不同步调用它——普通消息额外 LLM 调用恒为 0（§2.2）。
        _force_save_failure 仅供测试验证「更新失败保留上一有效版本」。
        """
        state = self.load_state(owner_id=owner_id, character_id=character_id,
                                session_id=session_id, space_id=space_id)
        version_before = int(state["version"])
        if message.message_id and message.message_id in state.get("message_thread_index", {}):
            return {"transition": "CONTINUE", "state": state,
                    "diagnostics": {"duplicate_evidence": True}, "update_failed": False}
        new_state = copy.deepcopy(state)
        active = new_state.get("active_thread")
        suspended = list(new_state.get("suspended_threads") or [])

        reply_thread_id = self._resolve_reply_thread(new_state, reply_context)
        if message.thread_hint:
            reply_thread_id = reply_thread_id or message.thread_hint
        transition = classify_transition(
            message_text=message.text,
            reply_message_id=(reply_context or {}).get("message_id"),
            reply_thread_id=reply_thread_id,
            active_thread=active,
            suspended_threads=suspended + list(new_state.get("closed_threads") or []),
            recent_texts=[r.text for r in (recent or [])],
        )

        uncertain = transition == "SIDE_TURN" and active is not None
        diagnostics = {
            "transition": transition,
            "active_thread_id": (active or {}).get("thread_id"),
            "reply_thread_id": reply_thread_id,
            "version_before": version_before,
            "extra_llm_calls": 0,
            "llm_hint_deferred": bool(uncertain and llm_classifier is not None),
        }

        if transition == "CONTINUE":
            if active is None:
                new_state["active_thread"] = _new_thread(
                    topic=_extract_topic(message.text),
                    summary=_clip(message.text, MAX_SUMMARY_CHARS),
                    evidence_refs=[message.message_id])
            else:
                active["last_active_at"] = time.time()
                if message.message_id and \
                        message.message_id not in active["evidence_refs"]:
                    active["evidence_refs"] = _clip_list(
                        active["evidence_refs"] + [message.message_id], limit=20)
        elif transition == "SIDE_TURN":
            pass  # 主线不动：临时插话不覆盖 active thread（§2.2 优先级 5）
        elif transition == "SWITCH":
            if active:
                self._suspend(new_state, active)
            new_state["active_thread"] = _new_thread(
                topic=_extract_topic(message.text),
                summary=_clip(message.text, MAX_SUMMARY_CHARS),
                evidence_refs=[message.message_id])
        elif transition == "RESUME":
            target = None
            if reply_thread_id:
                for thread in suspended + list(new_state.get("closed_threads") or []):
                    if thread.get("thread_id") == reply_thread_id:
                        target = thread
                        break
                if target is None and active and \
                        active.get("thread_id") == reply_thread_id:
                    target = active
            if target is None:
                target = self._find_resume_target(new_state, message.text)
            if target is not None and target is not active:
                if active:
                    self._suspend(new_state, active)
                new_state["suspended_threads"] = [
                    t for t in new_state["suspended_threads"]
                    if t.get("thread_id") != target["thread_id"]]
                new_state["closed_threads"] = [
                    t for t in new_state["closed_threads"]
                    if t.get("thread_id") != target["thread_id"]]
                target = copy.deepcopy(target)
                target["status"] = "active"
                target["last_active_at"] = time.time()
                if message.message_id not in target["evidence_refs"]:
                    target["evidence_refs"] = _clip_list(
                        target["evidence_refs"] + [message.message_id], limit=20)
                new_state["active_thread"] = target
            elif target is None and active is None:
                new_state["active_thread"] = _new_thread(
                    topic=_extract_topic(message.text),
                    evidence_refs=[message.message_id])
        elif transition == "BRANCH":
            parent = active
            branch_topic = _extract_topic(message.text)
            if parent:
                self._suspend(new_state, parent)
            new_state["active_thread"] = _new_thread(
                topic=branch_topic,
                summary=_clip(
                    f"由主线「{(parent or {}).get('topic', '')}」分出的子问题："
                    f"{message.text}", MAX_SUMMARY_CHARS),
                evidence_refs=[message.message_id],
                parent_thread_id=(parent or {}).get("thread_id"),
                parent_topic=(parent or {}).get("topic"))
        elif transition == "CLOSE":
            if active:
                self._close(new_state, active)
            new_state["active_thread"] = None

        resulting = new_state.get("active_thread")
        if resulting and transition in {"CONTINUE", "RESUME", "BRANCH", "SWITCH"}:
            text = _clip(message.text, MAX_ITEM_CHARS)
            _append_excerpt(resulting, message, created=transition in {"BRANCH", "SWITCH"} or
                            (transition == "CONTINUE" and active is None))
            if re.search(r"决定|确定|就用|改为|取消|撤销", text):
                resulting["decisions"] = _clip_list(resulting.get("decisions", []) + [text])
            if re.search(r"待办|还没|尚未|[？?]", text):
                resulting["open_questions"] = _clip_list(resulting.get("open_questions", []) + [text])
            if re.search(r"接下来|计划|目标|进度", text):
                resulting["goal"] = text
            if re.search(r"答应|承诺|我会|记得要", text):
                resulting["commitments"] = _clip_list(resulting.get("commitments", []) + [text])
        if resulting and message.message_id and transition != "SIDE_TURN":
            new_state["message_thread_index"][message.message_id] = \
                resulting["thread_id"]

        if _force_save_failure:
            saved = False
        else:
            saved = self.save_state(new_state, expected_version=version_before)
        if not saved and not _force_save_failure and _retries > 0:
            return self.apply_turn(owner_id=owner_id, character_id=character_id,
                session_id=session_id, message=message, reply_context=reply_context,
                recent=recent, space_id=space_id, llm_classifier=llm_classifier,
                _retries=_retries - 1)
        if not saved:
            diagnostics["version_after"] = version_before
            return {"transition": transition, "state": state,
                    "diagnostics": diagnostics, "update_failed": True}
        final = self.load_state(owner_id=owner_id, character_id=character_id,
                                session_id=session_id, space_id=space_id)
        diagnostics["version_after"] = int(final["version"])
        diagnostics["active_thread_id"] = (final.get("active_thread") or {}).get(
            "thread_id")
        return {"transition": transition, "state": final,
                "diagnostics": diagnostics, "update_failed": False}

    # -- Thread Anchor（§2.4/§2.5） --------------------------------------

    def build_thread_anchor(self, *, owner_id, character_id, session_id,
                            space_id=None, covered=()) -> str:
        """只渲染 active thread 的短锚点；suspended/closed 默认不注入。"""
        if not self._settings.get("anchor_enabled", True):
            return ""
        state = self.load_state(owner_id=owner_id, character_id=character_id,
                                session_id=session_id, space_id=space_id)
        thread = state.get("active_thread")
        if not thread:
            return ""
        from core.memory.prompt_sources import Projection
        lines = _anchor_excerpts(thread, covered)
        state = [line for line in lines if not line.startswith("话题摘录：")]
        # Topic auto-derived from a quote is not independent evidence. Keep only
        # the bounded topic, not the quote or its inferred date.
        if not any(line.startswith("主题：") for line in state) and thread.get("topic"):
            state.append("主题：" + _clip(thread["topic"], MAX_TOPIC_CHARS))
        timed = [line for line in _anchor_excerpts(thread, covered, timed=True)
                 if not line.startswith("话题摘录：")]
        if not any(line.startswith("主题：") for line in timed) and thread.get("topic"):
            from core.reality_clock import evidence_time
            when = evidence_time(thread.get("topic_ts"))
            stamp = when.strftime("%Y-%m-%d %H:%M") if when else "无日期"
            timed.append(f"主题：[{stamp}]" + _clip(thread["topic"], MAX_TOPIC_CHARS))
        return Projection("\n".join(lines), state, timed)

    # -- 多通道召回（§2.3） ----------------------------------------------

    def recall(self, *, owner_id, character_id, session_id,
               message: MessageRecord, reply_context: dict | None = None,
               recent: list[MessageRecord] | None = None,
               searcher=None, transition: str | None = None,
               user_facts: list | None = None,
               long_term_ids: list | None = None,
               dossier_covered_ids: list | None = None,
               space_id=None, limit: int = 12) -> dict:
        """七通道独立检索 + 加权 RRF 合并。

        searcher(channel, query_text, *, scope_key, limit) -> list[id]：
        由调用方按通道接既有检索（event_recall / vector_store / facts）。
        本函数不把七通道拼成一个长字符串做一次检索；每通道独立调用。
        dossier_covered_ids 只抑制被 Dossier 明确覆盖的候选（overlap
        语义的最小实现，§2.6 诊断含抑制原因），不全局清空其他候选。
        """
        state = self.load_state(owner_id=owner_id, character_id=character_id,
                                session_id=session_id, space_id=space_id)
        active = state.get("active_thread") or {}
        scope_key = _scope_key(owner_id, character_id, session_id, space_id)
        weights = self._settings["channel_weights"]
        recent = list(recent or [])[-RECENT_WINDOW:]

        def run(channel, query):
            if searcher is None or not query:
                return []
            try:
                return list(searcher(channel, query, scope_key=scope_key,
                                     limit=limit) or [])
            except Exception as exc:
                logger.debug("[working_memory] channel %s failed: %s", channel, exc)
                return []

        channel_ids: dict[str, list[str]] = {}
        channel_ids["Q1_current"] = run("Q1_current", message.text)

        q2_ids: list[str] = []
        if reply_context and reply_context.get("message_id"):
            q2_ids = run("Q2_reply", str(reply_context["message_id"]))
        channel_ids["Q2_reply"] = list(dict.fromkeys(q2_ids))[:REPLY_NEIGHBOR_LIMIT + 1]

        q3_ids = list(active.get("evidence_refs") or [])
        q3_ids += run("Q3_thread", " ".join([
            str(active.get("topic") or ""), str(active.get("summary") or "")]))
        channel_ids["Q3_thread"] = list(dict.fromkeys(q3_ids))

        channel_ids["Q4_recent"] = run(
            "Q4_recent", " ".join(r.text for r in recent))

        q5_query = " ".join(list(active.get("open_questions") or []) +
                            list(active.get("commitments") or []))
        q5_ids = list(active.get("evidence_refs") or []) if q5_query else []
        q5_ids += run("Q5_open_items", q5_query)
        channel_ids["Q5_open_items"] = list(dict.fromkeys(q5_ids))

        q6_ids: list[str] = []
        for fact in user_facts or []:
            if isinstance(fact, dict):
                if fact.get("id"):
                    q6_ids.append(str(fact["id"]))
            elif fact:
                q6_ids.append(str(fact))
        channel_ids["Q6_user_facts"] = q6_ids

        q7_ids = list(long_term_ids or [])
        q7_ids += run("Q7_long_term", message.text)
        channel_ids["Q7_long_term"] = list(dict.fromkeys(q7_ids))

        multipliers: dict[str, float] = {}
        if transition == "SWITCH":
            multipliers["Q3_thread"] = SWITCH_THREAD_WEIGHT_MULTIPLIER
            multipliers["Q5_open_items"] = SWITCH_THREAD_WEIGHT_MULTIPLIER

        fused = fuse_channels(channel_ids, weights=weights,
                              multipliers=multipliers, limit=sum(map(len, channel_ids.values())))
        reply_anchor = str((reply_context or {}).get("message_id") or "")
        fused.sort(key=lambda candidate: not (
            candidate["source_type"] == "event" and candidate["source_id"] == reply_anchor
            and reply_anchor in q2_ids))
        covered = set(dossier_covered_ids or [])
        candidates, suppressed = [], []
        for cand in fused:
            cand["scope"] = {"uid": str(owner_id), "char_id": str(character_id),
                             "space_id": str(space_id or "")}
            if cand["source_type"] == "event" and cand["id"] in covered and cand["id"] != reply_anchor:
                suppressed.append({"id": cand["id"],
                                   "reason": "dossier_overlap_covered"})
            else:
                candidates.append(cand)
        candidates = candidates[:limit]

        diagnostics = {
            "active_thread_id": active.get("thread_id"),
            "transition": transition,
            "channels": {
                name: {"ids": ids, "weight": weights.get(name),
                       "weight_multiplier": multipliers.get(name, 1.0)}
                for name, ids in channel_ids.items()
            },
            "selected_ids": [c["id"] for c in candidates],
            "suppressed": suppressed,
            "extra_llm_calls": 0,
            "state_version": int(state["version"]),
        }
        return {"candidates": candidates, "diagnostics": diagnostics}
