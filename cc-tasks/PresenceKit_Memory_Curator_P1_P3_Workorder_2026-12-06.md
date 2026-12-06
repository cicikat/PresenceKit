# PresenceKit 记忆体验优化工单（P1–P3）：生活事件账本、连续时间线与夜间反刍闭环

- 日期：2026-12-06
- 仓库：`cicikat/PresenceKit`
- 当前 `main` 基线：`fa891581e078b7595e27d6b0c824736d3ab9f4cc`（PR #159，已完成 P0）
- 关联诊断：主模型记忆自诊三条（碎屑少 / 时间感断裂 / 缺夜间反刍）+ 中模型整理者思路（收编既有组件，不另建平行系统）

---

## 0. 关键前提与环境边界（必读）

1. **生产运行环境在 VPS，本地 `data/` 为过时数据**
   - 严禁把本地工作区的 `data/` 或本地 `config.yaml` 当作线上真实状态。
   - 所有真实对话基线抽样、feature flag 启用、`consolidation` 模型档位调整、后台预算配置与效果验收，**均以 VPS 生产实例为准**；涉及生产数据写操作前必须在 VPS 备份并先走 dry-run。
2. **禁止另起第 N 套平行记忆体系**
   - 本工单直接收编并升级仓库既有设施，不新建第二套数据库、模型 Router 或调度循环：
     - 后台整理底座：`core/memory/consolidation_worker.py` + `core/scheduler/triggers/memory_consolidation.py` + `core/memory/dossiers.py`
     - 事件边提案：`core/scheduler/triggers/event_edge_proposer.py` + `core/memory/event_store.py`
     - 时效与统一事实：`core/memory/temporal_facts.py` + `core/memory/unified_facts.py`
     - 主动唤醒通道：`core/agent_runtime/self_wake.py`
3. **P0 已完成项（勿重复施工）**
   - `scripts/eval_memory_feel.py`：18 题离线体感探针计分板（当前 `14/18`，其中 `P0: 11/11`、`P1: 3/4`、`P2: 0/2`、`P3: 0/1`）。
   - `core/tools/event_tools.py`：`search_events` 已具备 SQL `LIKE` + `recall_seeds` + `vector_store` 三级 fail-open 检索与 `occurred_at_text`。
   - `core/memory/dossiers.py` / `core/memory/episodic_memory.py`：Dossier 覆盖时间已渲染 `YYYY-MM-DD(周X)`，跨天情景记忆保留 `(MM-DD)`。
   - `core/memory/temporal_query.py`：已支持 `"前几天"` / `"这几天"` / `"最近几天"` / `"近几天"`（近 7 天滚动窗）。
4. **开工前配置前置（VPS 侧拍板）**
   - 确认 VPS `config.yaml` 中后台整理类别 `consolidation`（或按需新拆的 `memory_curator` 子类别）从超低价小模型切换到中档模型（如 `gemini-3.7-flash` / `deepseek-v4.1-flash` 档位，具体 preset 由仓库主人在 VPS 配置选定）。

---

## 1. P1：生活事件账本（治“情绪切片多，生活碎屑少”）

### 1.1 现状根因
- `core/memory/fixation_episodic.py` 的 `reflect_to_episodic` 对 `emotion_peak == "neutral"` 且 `strength < 0.4` 的普通日常直接 `neutral skip` 丢弃。
- `core/memory/user_profile.py`（每 20 轮）、`core/scheduler/triggers/event_log_salvage.py`（27–29 天）和 `core/scheduler/triggers/storyline_weekly.py`（7 天）均明确排除“吃了什么 / 买了什么 / 临时状态”等一次性生活事件。
- `core/memory/mid_term.py` 的 `MAX_EVENTS = 20` 过小，高频闲聊一天内即把早些时候的碎屑挤出窗口。
- `core/memory/consolidation_worker.py` 当前默认 `enabled: False`，且 prompt 仅用于维护严谨的 Dossier（`evidence_only` 保守跳过日常小事）。

### 1.2 改造方案
1. **升级 `consolidation_worker` 为“增量 Digest + Dossier”双产出（或同通道分阶段）**
   - 触发条件：在现有夜间窗口外增加**增量阈值触发**（如距上次 digest 新增 >= 30 轮真实对话或 >= 50 条可见事件，且前台空闲 `idle_seconds` 满足），复用同一套 Task Manager / Work Session 幂等与预算封顶机制。
   - Digest 提取目标（低门槛、宁可低分收录不丢弃）：
     - 类别覆盖：`purchase`（消费选购）、`food_try`（饮食尝鲜）、`body_note`（身体局部感受/疲劳小事）、`outing_schedule`（出行/临时安排）、`preference_shift`（随口提到的偏好变化）、`small_commitment`（轻量约定/待跟进事项）。
     - 必填字段：`event_id`（派生记录 ID）、`occurred_at`（真实事件时间）、`category`、`summary`（客观第三人称短句）、`importance`（1–10 整数）、`confidence_status`（`confirmed` / `inferred`，遵循 `unified_facts` 规则，不得把推测写成事实）、`valid_until`（临时状态可选有效期）、`evidence_refs`（必须指回真实 `event_store` `event_id`，整理者对 `event_store` 只读）、`run_id`（支持按 `run_id` 整批撤销回滚）。
   - 存储位置（二选一，施工前定一处即可，禁止另建第三库）：
     - 方案 A：在 `dossiers.sqlite3`（`core/memory/dossiers.py`）新增 `life_events` 表，复用同一 `_visibility_guard`、tombstone 撤回级联与 `maintenance_runs` 审计；
     - 方案 B：写入 `character_self_db` 专用表并通过 `source_event_ids` 挂撤回校验。
     - **推荐方案 A**：直接复用 Dossier 既有的精确撤回、CAS 幂等与 `maintenance_runs` 回滚轨迹。
2. **接通写入检索与 Prompt 注入**
   - Digest 落库后同步写入 `vector_store`（`source="life_event"`），并在 `core/tools/event_tools.py`（`search_events`）与 `core/memory/reality_context.py` / `core/memory/working_recall.py` 增加轻量 `life_events` 检索与渲染预算（低分条目可查，高分/近期条目优先进上下文，不污染高强度情感 `episodic` 桶）。
   - `reflect_to_episodic` 保留高显著情绪情景定位（不降格成流水账），日常碎屑正式由 `life_events` 承接，或者在 `reflect_to_episodic` 丢弃 `neutral` 条目时确认已由增量 Digest 接盘。
3. **放宽 `mid_term` 缓冲容量**
   - 适当提高 `core/memory/mid_term.py` 的 `MAX_EVENTS`（如从 `20` 扩至 `60`），保证 12–72h 分层摘要带在高频聊天日也不会空窗。

### 1.3 P1 验收标准
- `scripts/eval_memory_feel.py` 中 `A3_daily_neutral_fixation` 转绿，且在包含 30+ 条高噪声日常闲聊的压力探针下，`A2 / A4 / A5` 仍稳定命中。
- 支持按 `run_id` 回滚该次 Digest 写入；源 `event_store` 事件被 tombstone 后，对应派生 `life_event` 自动不可见。
- 新增真实 VPS 脱敏抽样（5+ 条真实“买过/试过/身体小事”）通过离线回放验证命中率。

---

## 2. P2：连续现实时间线 + 事件串联（治“时间感断裂”）

### 2.1 现状根因
- `core/prompt_signal_layers.py` 中：`3.5_period` 仅在 `0 <= days <= 7`（经期内）且命中特定 tag 时注入；`3.6_watch` 仅注入最近 1 条睡眠记录且仅在命中体能/睡眠 tag 时注入。
- `core/scheduler/triggers/event_edge_proposer.py`（Brief 203）将关系边写进 `event_store.sqlite3` 的 `event_edge_proposals` 表，但设计上“never enters a prompt, recall, or fact-writing path”，`core/memory/event_query.py::related()` 只读 `event_edges` 表，导致 `possible_cause` / `follows_up` 线索完全断链。
- `core/memory/temporal_facts.py` 仅靠 3 条正则提取 `residence / employment / purchase`，一般状态变迁（如身体恢复、饮食/习惯切换）缺乏自动失效与 `superseded` 流转。

### 2.2 改造方案
1. **合成紧凑 `<近期现实时间线>` 视图（近 7 天，零每轮 LLM 开销）**
   - 夜间整理（或本地状态变更时）或只读组装层生成一个有界只读投影（建议 <= 350 字，按 `MM-DD(周X)` 倒序/正序排列）：
     - 近 7 天高权重 `life_events` + 活跃未完结 `episodic` 节点；
     - `health_state`（`core/memory/health_state.py`）：当前生理周期第 N 天（覆盖经前/经期窗口而不只限 0–7 天，脱敏提示即可）+ 近 3–5 天睡眠趋势摘要（如“近3天两次睡眠不足5h”）；
     - `user_hidden_state` 近期显著身体/压力趋势（仅读取已有可读信号，不暴露内部数值打分）。
   - 作为独立带 `_layer` 与 `_drop_priority` 的软时间线层注入 `core/prompt_memory_layers.py`，让“前几天腿没拉开 + 这几天睡不好 + 今天喊累”不用靠关键词撞库就能同屏关联。
2. **打通事件关系边（收编 `event_edge_proposer`）**
   - 不再单独保留只写不读的 `event_edge_proposer` 孤岛调用：由中模型整理者在 Digest / 夜间 pass 顺带输出高置信度 `follows_up / same_topic / possible_cause / contradicts` 关系边（附置信度与理由），经校验写入受控可用边表（或在 `event_query.related()` 中按阈值读取已核验的 `accepted` 提案边），供 `event_recall` 做有界 1 跳扩展。
3. **扩展状态有效期与失效对账**
   - 扩充 `core/memory/temporal_facts.py` / `unified_facts.py` 与 `life_events` 的 `valid_from / valid_until / superseded_by` 接点：整理者发现新状态推翻旧状态（如“左腿已恢复”“不再喝冰美式”）时，自动为旧条目写 `valid_until` / `superseded_by`，保留历史但退出当前有效视图。

### 2.3 P2 验收标准
- `scripts/eval_memory_feel.py` 中 `E2_health_period_and_fatigue_timeline` 与 `E3_cross_day_event_edge_recall` 转绿（`P2: 2/2`）。
- `<近期现实时间线>` 遵守 prompt 预算裁剪、角色/用户隔离与 source 隔离（禁止 `dream_echo / web / coplay` 污染）。
- `tests/test_ar02_dependency_directions.py`、`tests/memeval/test_memeval.py` 与现有失效撤回测试全绿。

---

## 3. P3：夜间反刍与主动线索闭环（治“被动检索多，主动反刍少”）

### 3.1 现状根因
- 夜间 `core/scheduler/triggers/memory_janitor.py` 仅做零 LLM 去重和向量重建；`consolidation_worker.py` 默认关闭且不产出“待关心线索”。
- 主模型虽然拥有 `self_*` / `pin_self_wakeup` 等工具，但缺乏“系统夜间先帮你过一遍今天，并把 1–3 件值得惦记的小事摆在桌面上”的自动化反刍机制。

### 3.2 改造方案
1. **夜间反刍 Pass（复用 `consolidation_worker` 夜间窗口，例如本地 03:00 或长空闲）**
   - 读取过去 7 天的 `life_events`、活跃 Dossier、未完结主线、`health_state` 趋势，做三件事：
     - 跨天聚类与矛盾对账（触发 P2 的 `superseded` / 关系边）；
     - 碎屑提升（反复出现的同类碎屑汇总成稳定偏好或 Dossier understanding 更新）；
     - **生成 `rumination_cues`（最多 2–3 条）**：每条必须带 `cue_id`、`text`（<= 80 字）、`trigger_hint`（适用语境）、`evidence_refs`、`expires_at`（默认 48–72h 自动作废）与 `consumed_at`（提起一次或过期即退出，防止反复唠叨）。
2. **两级温和消费通道（绝不做硬发广告式骚扰）**
   - **默认通道：对话内软提示层**（类似 `core/prompt_signal_layers.py` 中 `dream_afterglow_soft_hint`）：低预算、可裁剪注入当前未消费且未过期的 `rumination_cues`，角色可在用户自然聊到近况或寒暄时顺口带出；一旦模型在回复中明显回应或超过轮次/时间上限即标记 `consumed` / 降权。
   - **强条件通道：写回既有 `self_wake`**（`core/agent_runtime/self_wake.py`）：仅当线索符合明确时间节点、到期承诺或连续多日身体异常等高优先级规则（受配置开关与频控保护，默认严格限额，且必须先在 VPS 小流量灰度验收）时，才登记为可控的 `self_wake` 唤醒项，由既有 `self_wake` 静默与主动频控闸门统一决定是否开口。
3. **观测、开关与成本封顶**
   - 管理面接入 feature flags 与只读观测视图（复用现有 `/observability/*` 或 `memory_consolidation` 路由）：展示每日调用次数、token 消耗、最近 run_id、生成的 `life_events` / `rumination_cues` 数量与失败退避状态；支持一键关停或按 `run_id` 回滚。

### 3.3 P3 验收标准
- `scripts/eval_memory_feel.py` 中 `B4_proactive_followup_cue` 转绿（整体 `18/18`）。
- 线索带硬过期（`expires_at`）与消费去重，重复对话不刷屏；夜间任务失败只记 trace 并退避重试，绝不阻塞前台对话。
- VPS 上线后，用真实近两周对话抽样复测体感探针集，确认“碎屑记得住、时间串得起、夜里有反刍”达到主人和角色的体感预期。

---

## 4. 施工纪律与交付约定

1. **分期独立提交与验收**：P1、P2、P3 分别立分支/PR 独立测试与合并；每完成一期必须重跑 `python scripts/eval_memory_feel.py`、`pytest tests/memeval/test_memeval.py`、`pytest tests/test_ar02_dependency_directions.py`、`pytest tests/test_no_hardcoded_character.py`、`pytest tests/test_r3_scope_lint.py` 及改动域单测。
2. **禁止污染与越权**：整理者对 `event_store` 严格只读；`web / dream_echo / coplay` 来源内容禁止进入 `life_events` 与 `rumination_cues`；不得在代码或文档里硬编码具体角色名/用户名、密钥或本机绝对路径。
3. **VPS 上线前手动复核**：所有新开关默认关闭或安全低预算，合并到 `main` 后需在 VPS 侧按需启用对应开关与中档 `consolidation` 模型路由，并核对首周调用成本与日志。
