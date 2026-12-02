<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 470–634 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

## 多角色记忆隔离（P0 审计 2026-06-04）

### P0 不变量（已验收，所有测试绿）

以下为 P0 Final Gate 通过后的已落地契约：

| 不变量 | 验收来源 |
|---|---|
| `pipeline.context.fetch()` 所有读路径均透传 `active_character_id` 作为 `char_id` | T-01 / test_pipeline_read_scope.py |
| `pipeline.effects.capture_critical()` → `capture_turn()` 写 short_term + event_log 均使用 active char_id | T-02 / test_pipeline_write_scope.py |
| `slow_queue` payload 携带入队时的 char_id 快照；handler 透传至各 writer | T-03 / test_slow_queue_char_scope.py |
| `mood_state.update/get_current` 均通过 active char_id 隔离，path 不含 uid | T-04 / test_mood_state_char_scope.py |
| `impression_store` / `distill_impression` 读写均按 char_id 路由 | T-05 / test_impression_char_scope.py |
| `dream_pipeline` 入梦时冻结 `dream_state.char_id`；close/summary/impression/afterglow 均使用 session char_id，不读 active_character | T-05.5 / test_dream_session_char_scope.py |
| `hidden_state_store` / `afterglow_residue` / `integrate_afterglow_and_save` 均按 char_id 路由 | T-06 / test_hidden_state_char_scope.py |
| `_refresh_character_if_needed()` fail-loud：active_character 缺失/空/非法 → 抛 ValueError；character 保持原值；不写 short_term/event_log；不入队 slow_queue；不更新 mood | T-07 / test_active_character_fail_loud.py |
| 内容级隔离 A/B：yexuan 写入内容不出现在 character_b fetch_context 返回值，反之亦然 | P0 Final / test_memory_isolation_p0_final.py |
| 内容级隔离 C：yexuan afterglow 不污染 character_b hidden_state bucket | P0 Final / test_memory_isolation_p0_final.py |
| 内容级隔离 D：入梦 active=yexuan → 切 active=character_b → close → summary/impression 仍写 yexuan 桶 | P0 Final / test_memory_isolation_p0_final.py |

### P0 Final 审计调用点分类（2026-06-04，状态核对 2026-06-11）

| 调用点 | 文件 | 类别 | 说明 |
|---|---|---|---|
| `data_paths.py` 所有方法签名 `char_id: str = DEFAULT_CHAR_ID` | `core/data_paths.py` | **legacy/test 兼容层** | 签名默认值供旧代码 / 测试向后兼容；生产主链路调用方均显式传 char_id。`DEFAULT_CHAR_ID` 是 `_DEFAULT_CHAR_ID`（import 时冻结自 `character.default`）的公开导出别名——Brief 25 §3 P1 起，全仓其余 `char_id: str = "yexuan"` 默认参数已统一改为 `from core.data_paths import DEFAULT_CHAR_ID` + `char_id: str = DEFAULT_CHAR_ID`，不再各自硬编码字面量 |
| `_get_char_id_from_payload` fallback `"yexuan"` | `core/pipeline.py` / `core/memory/fixation_pipeline.py` | **DLQ 兼容层** | 仅在 DLQ 残留任务缺 char_id 时触发，WARN 日志可见，不静默 |
| `mood.py GET /state` fallback `"yexuan"` | `admin/routers/mood.py` | ~~admin/debug~~ **✅ 已修复 P1-0F.2** | `_active_char_id()` fail-loud，不再 fallback yexuan；无写路径 |
| `hidden_state_debug.py` 读 active_char_id | `admin/routers/hidden_state_debug.py` | **admin/debug，可接受** | fail-loud：active 空则 ValueError，不 fallback |
| `admin/routers/memory.py` `short_term.load/clear` | `admin/routers/memory.py` | ~~P1 TODO~~ **✅ 已修复 P1-0C** | `_resolve_char_id()` fail-loud：active 空则 503，char_id 非法则 422 |
| `admin/routers/users.py` `user_profile.load/save` | `admin/routers/users.py` | ~~P1 TODO~~ **✅ 已修复 P1-0E** | `_resolve_char_id()` fail-loud：active 空则 503，char_id 非法则 422 |
| `main.py` `_reply_with_tool_result` 读 short_term + user_profile | `main.py` | ~~P1 TODO~~ **✅ 已修复 P1-0A** | 使用 `frozen_scope.character_id`（N1 scope freeze）；fallback 到 `_active_character_id` |
| `core/garden/manager.py` `get_current()` 无 char_id | `core/garden/manager.py` | ~~P1 TODO~~ **✅ 已修复 P1-0F** | `get_current(char_id=char_id)` 显式传入 |

### 已落地基础设施（P0 后补齐，2026-06-11 核对）

以下曾为 P1 TODO，当前已实现：

- **`MemoryScope` dataclass**（`core/memory/scope.py`）：frozen dataclass，字段 `uid / domain / character_id / world_id`；`__post_init__` fail-loud 校验；`to_payload` / `from_payload` 供慢队列序列化；`require_character_id()` 守卫函数。
- **path_resolver**（`core/memory/path_resolver.py`）：统一路径构造入口；`test_memory_direct_path_lint.py` 覆盖 `user_memory_root(...)` 直调门禁。
- **慢队列 scope payload**：`summarize_to_midterm` 及后续 handler 均在入队时携带 `char_id` 快照，handler 透传至写入层。
- **`user_facts` 全局域拆分**：跨角色通用事实（姓名、生日等）已归入 global scope，不再混在 per-char 的 `user_profile` 内。
- **`health_state` 全局域**：`data/runtime/memory/global/{uid}/health_state.json` 保存 uid-only 的睡眠、心率、手机传感与 `last_period_date`；后者仅接受 `YYYY-MM-DD`，旧 profile 值只作一次性兼容导入。
- **R3 CI 门禁**（2026-06-11）：`tests/test_r3_scope_lint.py` — core/ 不得新增 `char_id="yexuan"` 函数默认参数或裸 `data/` 路径构造；`tests/test_r3_memory_scope_cleanup_contract.py` — 迁移目标文件仍有违规时通过（文件清理后失败，提示移除 allowlist 条目）；admin/ 不得新增 char_id 默认参数。

### 残余工作（P0 范围外，2026-06-11 核对）

以下问题已知且已隔离，**不属于 P0 blocker**（不产生新串味存储写入）。编号保持原序以便 git blame 追溯。

1. ✅ **CI grep 门禁** — 已落地 `tests/test_r3_scope_lint.py`（R3-CI，2026-06-10）：core/ 不得新增 `char_id="yexuan"` 函数默认参数或裸 `data/` 路径构造；现有违规文件列入 allowlist（含原因注释）。`tests/test_r3_memory_scope_cleanup_contract.py`（R3-cleanup，2026-06-11）追踪 allowlist 清理进度并守卫 admin/ 不引入新违规。

2. ✅ **路径构造门禁** — 已落地 `tests/test_r3_scope_lint.py`（R3-CI，2026-06-10）：覆盖 `Path("data/...")` / `f"data/...` / `"data/" +` 三种模式；Dream scenario loader 已改走 userdata-first `DataPaths` 分层，不再需要裸 `data/` 路径豁免。

3. ✅ **`main.py._reply_with_tool_result` reader bypass** — 已修复（P1-0A）：优先使用 `frozen_scope.character_id`（N1 scope freeze），无 frozen_scope 时 fallback 到 `_active_character_id`；两条路径均显式传 char_id。

4. ✅ **`core/garden/manager.py` mood 读取** — 已修复（P1-0F）：`auto_water_tick()` / `force_water()` 均调用 `get_current(char_id=char_id)`，char_id 由调用方传入。

5. ✅ **`admin/routers/memory.py` char_id 兼容** — 已修复（P1-0C）：`_resolve_char_id()` helper：char_id=None 时读 active_prompt_assets，非法 char_id 返回 422，active 空返回 503；永不 fallback yexuan。

6. ✅ **`admin/routers/users.py` char_id 兼容** — 已修复（P1-0E）：同上，`_resolve_char_id()` fail-loud。

7. ✅ **`hidden_state_decay` 仅处理 active 角色** — 已修复（P1-0G）：`_check_hidden_state_decay()` 遍历 `get_registry().list_all("character")` 所有注册角色，不依赖 active_character。

8. ✅ **`user_facts` global 拆分** — 已完成（P1-4）：跨角色通用事实归入 global scope；`pipeline.fetch_context` / `build_prompt` 已注入。

9. **旧 uid-only 数据迁移**（R3-followup）— 旧 `data/history/{uid}.json`、`data/event_log/{uid}/` 等 legacy 文件未自动迁移至 `data/runtime/memory/{char_id}/{uid}/`。干跑脚本见 `scripts/migrate_uid_only_memory_dry_run.py`；实际迁移待定。event_log 旧树的读取资格已按冻结历史默认角色收口，不等于已完成物理迁移，也不授权删除旧日志。

10. ✅ **`dream_state` 物理路径 v1** — `_LAYOUT_DREAM="v1"` 已走 `runtime/dreams/{char_id}/state/...`，legacy 兼容期完成。

11. ✅ **`ShortTermMemory` 类方法默认值** — 已修复（Brief 25 §3 P1）：`ShortTermMemory.load/clear/append/get_history` 及模块级同名函数改为 `char_id: str = DEFAULT_CHAR_ID`（`core/data_paths.DEFAULT_CHAR_ID`），不再硬编码 `"yexuan"`；`test_r3_scope_lint.py` CHAR_ID_DEFAULT_ALLOWLIST 已相应清空（仅剩 `core/data_paths.py` 与 `core/dream/dream_pipeline.py` 的 `enter_dream()` 功能性网关）。

12. **轮级 scope freeze 尚未统一**（R3-followup）— `fetch_context / build_prompt / post_process` 各自接收独立 `char_id` 参数，未在轮入口处构造单一 `MemoryScope` 贯穿全程。极短窗口期内 active_character 切换时各步骤 char_id 可能不一致。建议：在 `Pipeline._run_turn()` 顶端一次性构造 `MemoryScope.reality_scope(uid, active_char_id)` 并向下传递。

> **最近核对**：2026-06-11。第 1–8、10 项已全部落地；第 9、11、12 项为已知 followup，不影响 P0 隔离结论。
> **2026-07-06 更新**：第 11 项已随 Brief 25 §3 P1 落地（`DEFAULT_CHAR_ID` 全仓迁移），CHAR_ID_DEFAULT_ALLOWLIST 从 ~25 个文件缩到仅 `core/data_paths.py` + `core/dream/dream_pipeline.py`。

### `user_facts` 写入者（2026-07-18，Brief 89）

`update_user_facts(uid, patch)` 是唯一落盘入口（带 ALLOWED/DENIED 名单），但调用方
曾经只有 admin 手写（`admin/routers/users.py` 的 `PATCH /{user_id}/pronoun`）——
宪章有 `user_facts` 席位，主链零自动写入者。Brief 89 给两个既有 LLM 固化点加了
可选输出段分流（不新增 LLM 调用）：

- **`consolidate_to_identity`**（`core/memory/fixation_pipeline.py`）：identity
  合成 prompt 增加可选顶层字段 `global_facts: [{key, value}]`，与 9 维校验分开
  解析（该段格式错误不影响 identity 主产物）。
- **`event_log_salvage`**（`core/scheduler/triggers/event_log_salvage.py`）：抢救
  prompt 输出改为 `{"important_facts_ops": [...], "global_facts": [...]}`，
  `global_facts` 段同样可选、独立解析。

两处均通过共享入口 `user_facts.apply_global_facts_patch(uid, char_id, items,
trigger_signal=)` 落盘：每次 run ≤3 条（超出截断）、同值跳过（不留 provenance
噪音）、写入走 `update_user_facts`（`rejected_keys` 非空时 `logger.warning`，
观测 prompt 侧排除是否漏）、成功写入的 key 各记一条
`provenance_log.append(artifact="user_facts", field=<key>, ...)`——`user_facts`
是 global scope 无 char_id，provenance 落 uid 维度，`char_id` 取发起固化/抢救
的角色。观测端点：`GET /{user_id}/facts`（`admin/routers/users.py`，只读，返回
完整 facts）。

---

## Reality 输出 Scrub 契约（R6-B，2026-06-10）

> **核心规则：任何写入 short_term / event_log 的现实 assistant 文本必须经过 `scrub_reality_output_text`。**
> 权威 scrub 点是 `capture_turn`（`core/memory/fixation_pipeline.py`）；上游预清洗（main.py、turn_sink）是 defense-in-depth。

| 路径 | 分类 | 处理 |
|---|---|---|
| QQ / desktop / mobile 用户可见输出 | REALITY_VISIBLE | 只用 `strip_render_tags`；**保留**动作描写 |
| short_term / event_log / mid_term / episodic | REALITY_MEMORY | `scrub_reality_output_text`（由 `capture_turn` 权威执行） |
| Dream 模式输出 | DREAM_VISIBLE | 不经过任何 reality scrub |

**不变量（由 `tests/test_r6b_reality_scrub_contract.py` 守卫）：**
- `short_term.append` / `event_log.append` 在 production 代码中只从 `capture_turn` 调用
- Dream 文件不导入 `reality_output_scrubber`
- `scrub_reality_output_text` 幂等（双重 scrub 安全）
- `turn_sink._fanout` 只用 `strip_render_tags`，不用 reality scrub

详见 [docs/modules/conversation/assistant-turn-sink.md](assistant-turn-sink.md) §十。

---

## 注入层顺序（P1 骨架，prompt_builder.py）

| 层号 | 名称 | mode | 说明 |
|---|---|---|---|
| 1 | system_prompt | always | 角色系统提示 |
| 1.5 | fact_boundary | always | 事实边界声明 |
| 2 | char_desc / jailbreak | always | 角色描述 + 破限层2 |
| 2.5 | time | always | 当前时间 |
| 2.55 | last_seen | cond | 上次消息间隔（≥6h） |
| 2.6 | activity | cond | 角色此刻活动 |
| 3 | relation | always | 与该用户关系 |
| **3.5** | **period** | **tagged** | 生理期感知（`topic.body`等）；一行 |
| **3.6** | **watch** | **tagged** | 睡眠摘要（`topic.health`等）；一行 |
| **3.7** | **sensor** | **fresh** | 手机传感器今日摘要；一行 |
| **3.8** | **activity** | **tagged** | 桌宠活动快照（`query.what_doing`等）；一行 |
| **3.9** | **screen_awareness** | **tagged/fresh** | 桌面实时感知；一行；drop_priority=25 |
| 4 | group_context | cond | 群聊上下文 |
| 4.2 | stage_transcript | cond | 共享舞台对话；drop_priority=90 |
| 5 | profile | cond | 用户画像 core（白名单客观字段；360 字符硬预算） |
| 5_profile_pref | profile_pref | cond | 偏好/习惯类事实（pref.\*/habit/health tag）；recency/tag 命中、最多 6 条且 360 字符 |
| 5.1 | user_facts | cond | 跨角色客观信息 |
| 5.2 | reminders | cond | 待办备忘 |
| 5.5 | lore | cond | 世界书；drop_priority=80 |
| 6a | user_identity | cond | 用户稳定行为模式 |
| 6b | event_search | cond | 相关往事；drop_priority=30 |
| 6c | episodic | cond | 情景记忆；drop_priority=70 |
| mid_term | mid_term | cond | 中期记忆；drop_priority=40 |
| 6d | diary_context | cond | 用户日记摘要；drop_priority=50 |
| 6e | inner_diary | cond | 角色内心独白；drop_priority=60 |
| 6f | dream_afterglow | cond | 梦境余韵详情 |
| 6g | dream_impression | cond | 梦境印象 |
| 7 | mes_example | cond | 对话示例 |
| 8 | perception | cond | 感知块 |
| 9 | history | always | 短期对话历史 |
| 10 | tool_result | cond | 工具结果 |
| 11 | author_note + jailbreak | always | 作者注释 + 破限层11 |
| 11.5 | post_history | cond | 角色卡 post-history 约束 |
| **11.7** | **pinned_facts** | **cond** | **用户特意强调的高价值事实（不可裁，无 drop_priority）** |
| 12 | time_hint + user_message | always | 时间提示 + 用户消息 |

> 层 3.5–3.9 归拢于层 3 之后、层 4 之前（P1 骨架，2026-06-26）。
> 层 11.7 schema：`profile["pinned_facts"] = [{text, ts, source}]`，`source ∈ {"manual","auto"}`；写入接口待 G3/观察链补。
> Brief 248 已删除 system 正文的全文称呼替换。框架模板明确主体；记忆、日记、用户资料与 authored 内容保留原文，不推断用户性别。规则见 `docs/archive/prompt/prompt-unification-audit.md`。

