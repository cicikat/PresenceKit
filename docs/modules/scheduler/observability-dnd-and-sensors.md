<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 1003–1175 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

## 主动触发 Prompt 可观测性（admin-panel-round6）

`_pipeline_send()`（scheduler 兼容触发）在调用 `build_prompt()` 前，通过
`core/observe/prompt_capture.py` 的 ContextVar `_capture_origin` 写入主动触发的元数据，
`capture()` 随即把这些信息写入快照。`desktop_wake` Path B 已不调用这条 pipeline；它的
signal、合并机会、run 和 disposition 由 autonomy 观测面记录：

| 字段 | 内容 |
|---|---|
| `origin.origin` | `"proactive"` |
| `origin.trigger_name` | 触发器名，如 `"random_message"` |
| `origin.seed_prompt` | 喂给 `build_prompt` 的用户位消息（第 12 层实际来源） |
| `origin.search_query` | 驱动 RAG/event 召回的锚点词（`fetch_context` 第二参数）；空字符串表示与 seed_prompt 相同 |
| `origin.recall_policy` | CC 任务 19 · C：`"none"` / `"anchored"` / `"seed"`，见下方「召回锚点治理」 |

`update_llm_output()` 同样在 `run_llm()` 返回后被调用，配对写入 LLM 回复文本。

### 召回锚点治理：recall_policy（CC 任务 19 · C，RC6 修复）

主动触发最容易"乱召回"的根源（RC6）：召回锚点不是真实用户输入，而是触发器的种子词。
`festival`/`timenode`/`daily_journal` 等此前用 `search_query="今天"`，`diary_reminder`/
`diary_share_reminder` 用 `"日记"`，而 `sensor_aware`/`presence_nag`/`dream_exit`/
`overflow` 等根本不传 `search_query`，直接用整段括号叙事 prompt 当检索词——宽泛词命中
一堆无关记忆，注入 prompt 后角色"胡乱召回然后说一大堆废话"。

`_pipeline_send()` / `execution.execute_prompt()` 均新增 `recall_policy` 参数
（默认 `"seed"`），一路传到 `pipeline.fetch_context(recall_policy=...)`：

| 档 | 行为 | 适用触发器 |
|---|---|---|
| `"none"`（主动触发默认取向） | `fetch_context` 完全跳过 `episodic_memory.retrieve`/`retrieve_fallback`、`event_log.search`、web_recall 三个检索层（含驱动它们的 embedding 计算），只保留 identity/mood/short_term/花园等状态层 | `random_message`、`weather_alert`、`sensor_aware`、`presence_nag`、`garden_bloom`/`garden_harvest_expired`/`garden_handle_*`/`garden_vase_wilted`、`festival`、`holiday_boost`、`timenode`、`daily_journal`、`morning_greeting`、`night_reminder`、`diary_reminder`、`diary_share_reminder` |
| `"anchored"` | 检索层照常开启，锚点是触发器自带的具体话题（话题 key、被选中记忆的原文），不是宽泛种子词 | `topic_followup`、`spontaneous_recall`、`birthday` 系列、`period_reminder`（`search_query="生理期"`） |
| `"seed"`（默认，兼容过渡） | 现状：锚点是 `search_query` 或 prompt 全文，检索层照常开启 | 未显式指定 recall_policy 的触发器（如 `reminders`、`overflow`、`dream_exit`、`letter_writer`、watch 系列） |

`daily_journal` 的特例：不再传 `search_query="今天"` 驱动语义检索，改为只依赖种子
prompt 里已经拼好的当日 `event_log` 原文（`log_hint`），`recall_policy="none"`。

在 **Prompt 层检视** 页查看主动轮次时，快照总览会明确标出 `search_query` 和
`recall_policy`；`recall_policy="none"` 的轮次里 `6b_event_search`/`6c_episodic`
层应为空。每个 `scored` 层的 `rag_query` 字段仍反映实际驱动检索的锚点（`"none"`
轮次里这些层不出现）。

### 管理面板入口

| 功能 | 页面 |
|---|---|
| 查看任意轮 prompt 层（含主动轮）| **Prompt 层检视** → 轮次选择器；主动轮有绿色「主动 · trigger_name」徽章 |
| 查看主动轮种子 prompt + search_query | 同上，总览卡展开「主动触发详情」面板 |
| 查看所有触发器最近一次真实快照 | **触发器目录** → `GET /observe/trigger-catalog` |

---

## 请勿打扰（DND）模块

文件：`core/scheduler/triggers/dnd.py`

**R2-D 完成：已接入 `main.py` owner 消息路径。**

参见上方 [DND 主入口（R2-D）](#dnd-主入口r2-d) 章节。

`is_dnd(uid)` 已在 `gating._decide()` 的 DND filter 中使用（R2-B 起）；
`detect_and_set(uid, content)` 已在 `main.py::handle_message()` 的 owner block 调用（R2-D）。
`loop.py` 不直接调用 `is_dnd`（DND 决策属于 gating 层，不属于执行层）。

---

## sensor_aware 信号适配器

sensor 实时状态感知触发器，是"他主动开口"链路的最终出口。

| 项 | 值 |
|---|---|
| 配置位置 | `scheduler.sensor_aware.enabled` |
| tick 间隔 | `scheduler.sensor_aware.tick_interval_seconds`（默认 30） |
| 默认状态 | 代码默认 **disabled**（`loop.py` 缺省 `False`）；`config.example.yaml` 为 `enabled: true`，实际部署已确认为 `true`。新部署若未沿用 example 才需手动开启 |
| 启用方式 | `config.yaml` 设置 `enabled: true`，重启服务 |
| 全局发言冷却 | 先由 `proactive_ledger.can_send("sensor_aware")` 做只读闸门；信号入队另有 15 分钟 dedupe bucket。真正送达后由 autonomy `talk_gate.send()` 记账 `record_send("autonomy")` |
| 所在文件 | `core/scheduler/triggers/sensor_aware.py` |

### 行为级别

| 级别 | score 阈值 | 历史 action 意图 | 当前 signal-first 行为 |
|---|---|---|---|
| `passive_speak` | ≥ 35 | 无 action | `behavior_id` 仅作为 signal evidence，最终由 autonomy 决定是否 talk |
| `soft_hint` | ≥ 50 | `pet_emote` | 当前不自动执行 action；只保留候选 evidence |
| `attention_grab` | ≥ 65 | `notify` | 当前不自动执行 action；只保留候选 evidence |
| `direct_act` | ≥ 80 | `execute` | 当前不自动执行 action；恢复需另立 autonomy payload/协议设计 |

### A3/B 纳管：ProactiveLedger + DND + signal-first

当前 `handle_tick()` 在入队前执行 `proactive_ledger.can_send("sensor_aware")`
和 `is_dnd(uid)` 检查；通过后只调用 `emit_trigger_signal()` 入队，不直接调用 LLM、turn sink
或 channel。信号以 `sensor_aware:<15-minute-bucket>` 做去重，后续由 autonomy runner 合并
opportunity，并仅在显式 `talk_owner` 成功时进入 `talk_gate.send()` → `record_assistant_turn()`。

真正送达后由 `talk_gate.send()` 调用 `proactive_ledger.record_send("autonomy", ...)`，因此
其他主动触发器看到的是统一 autonomy 记账。旧的 8 分钟私有 `sensor_events` 冷却、
`mark_proactive_sent()`、`_pipeline_send(output_mode="return")`、`build_action_packet()` 和
`record_assistant_turn(SENSOR)` 已删除，不能写成当前生产链路。

### 触发链路

```
scheduler._check_sensor_aware()         ← loop.py 每 60s 检查一次（受 tick_interval_seconds 门控）
  → sensor_events.tick()               ← 返回本 tick 候选事件列表
  → sensor_judge.judge(event)          ← 客观评分，附 intent_tier
  → BehaviorPlanner.plan(event, score) ← 硬代码行为决策，score < 35 → 丢弃
  → proactive_ledger.can_send() + is_dnd()  ← 被拦则不入队
  → emit_trigger_signal()              ← 15 分钟 bucket 去重后写入 autonomy signal store
  → autonomy runner 合并 opportunity / bounded context
  → 显式 talk_owner → talk_gate.send()
  → record_assistant_turn(source=TRIGGER, trigger_name="autonomy")
                                      ← 写记忆 + 按 autonomy fanout 推送
  → proactive_ledger.record_send("autonomy")
```

当前 signal-first 路径只携带 `behavior_id` 等候选证据，不构造或执行桌宠 action；
行为 action 若要恢复，需要单独的 autonomy payload/协议设计，不能恢复已删除的直发。

### 与 chat router 的联动

`POST /desktop/chat` 或 `POST /mobile/chat` 成功处理后调用 `sensor_events.notify_chat_happened()`，重置 `SILENT_TOGETHER` 和 `LONG_FOCUS` 的冷却窗口，避免"人刚聊完立刻被问候"。

### 审计接口

每次 `handle_tick()` 执行完毕（无论走哪条路径），都会向模块级 ring buffer 写入一条决策快照。Buffer 上限 50 条，纯内存，重启清零。

**接口**：`GET /scheduler/sensor_aware/audit`

| 参数 | 说明 |
|---|---|
| `n` | 返回条数，默认 50，最大 50 |
| Authorization | Bearer token（同其他管理接口） |

**响应结构**：

```json
{
  "count": 3,
  "entries": [
    {
      "tick_at": 1747900000.0,
      "candidates": [{"type": "LONG_FOCUS", "narrative": "...", ...}],
      "picked_event": {"type": "LONG_FOCUS", ...},
      "judge_input_prompt": "[SYSTEM]\n...\n\n[USER]\n...",
      "judge_output_raw": "{\"score\": 72, \"reason\": \"专注时间较长\"}",
      "judge_score": 72,
      "judge_reason": "专注时间较长",
      "tier": "medium",
      "candidate_behavior": {"level": "soft_hint", "behavior_id": "focus_acknowledged", ...},
      "signal_queued": true,
      "final_stage": "signal_queued",
      "cooldown_remaining_seconds": null
    }
  ]
}
```

字段拿不到时为 `null`，结构始终完整（不省略 key）。
`judge_input_prompt` / `judge_output_raw` 是 sensor 审计快照的正式排障字段，
由 `sensor_judge.judge()` 直接写入，不是 prompt 输入。内部 `_audit_*` 别名已删。
`pipeline_send_prompt` / `pipeline_send_reply` / `action_packet` /
`cooldown_remaining_seconds` 在直发删除后恒为 `null`，键仍保留以免拆审计契约。

```
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8000/scheduler/sensor_aware/audit?n=5"
```

**实现位置**：`core/scheduler/triggers/sensor_aware_audit.py`（ring buffer） + `admin/routers/scheduler.py`（路由）。

---

