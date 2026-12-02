# 回合后处理（core/post_process）

> 文档重构二期补写（2026-12-02，CONTENT-PLAN M2）。本篇说明一轮对话在「发送」前后如何落盘与做慢后处理。入口在 `core/turn_sink.py` 的 `record_assistant_turn`：它只 await 关键落盘，fanout 完成后用 `asyncio.create_task` 调度慢段（Brief 37 原则：非回复生成必需的 LLM/网络调用不得堵在 send 之前）。

## 两段式结构

### 关键段（send 前，毫秒级本地落盘）

`core/post_process/turn_effects.py` 的 `TurnEffects.capture_critical(...)`：

- 只做本地落盘（capture_turn），不 await 任何 LLM/网络往返；expression / appraisal / avatar / profile / slow_queue 全部不在此段。
- 在 `uid_lock` 内执行；消费主链冻结的 `frozen_scope`（传入则跳过重新解析 scope）。
- 来源隔离标记在此换算：web 召回（web_echo）、coplay 演出（coplay_echo）由调用方透传，梦境印象回流（dream_echo）在本地只读重判（`_detect_dream_echo`，不消费 forced_impression_rounds_left 计数），三者一起写成 event_log 的 source 标记，堵住 event_log_salvage 抢救链绕过固化隔离的通路。
- event_log 的 emotion 在此段只标 "neutral"，真实情绪等慢段异步跑完才落 mood_state。
- 返回值原样传给慢段（`critical_result`）。

### 慢段（send 后异步）

慢段（post_process_slow / `run_deferred_effects` 一侧）承担：情绪检测与 mood 更新、内在事件评价（只进独立状态投影，不回填 event_log 的 emotion 标注、也不作事实记忆证据）、画像更新、avatar 指令推送（`_maybe_push_avatar_directive`，5 秒冷却）、TTS 发送（`_send_tts`）等。慢段的处理项经慢队列分发（见下）。

## 慢队列与外发账本

- `core/post_process/slow_queue.py`：进程内慢任务队列。`register_handler(task_type, fn)` 注册、`enqueue()` 入队、`start_worker()` / `worker()` 消费；失败任务写死信队列（`_write_dlq`）；提供 `queue_size()`、`worker_alive()`、`current_task_type()` 观测与 `drain()` / `shutdown()` 生命周期。
- `core/post_process/handlers.py`：`register_slow_handlers(...)` 注册内置慢处理项，如一致性检查（`_handler_consistency_check`）、用户画像更新（`_handler_user_profile_update`）、trait 追踪更新（`_handler_trait_tracker_update`）；处理项从 payload 解析 MemoryScope。
- `core/post_process/memory_outbox.py`：记忆外发的持久账本（SQLite 连接）：`put(task_type, payload)` 入账、`claim()` / `attempt(key)` / `finish(key, succeeded)` 领取与结算、`recover()` 启动恢复、`record_turn_stage()` / `record_index_ready()` 记阶段与索引就绪、`snapshot()` 观测。它保证慢段没跑完就进程退出时，记忆任务不丢、可恢复重放。
- `core/post_process/toy_autogrow.py`：toy 自生长（角色自主写 self 笔记）的慢处理项 `handler_toy_autogrow`，走本队列而非探针；带冷却与状态文件，配置键 `toy_autogrow:`。

## 与相邻模块的边界

- 谁调用：`core/turn_sink.py::record_assistant_turn` 是唯一收口（主链 delivery 与各通道都经它），不要绕过 turn_sink 直接调 capture_critical。
- 记忆固化本体（mid_term / episodic / identity 的 handler 链）在 `core/memory/fixation_pipeline.py`，慢段负责调度与隔离标记，固化规则见 memory 包。
- 主链四阶段见本包 `owner-chat-main-chain.md`；turn sink 的设计见本包 `assistant-turn-sink.md`。

## 依据（代码出处）

- `core/post_process/turn_effects.py`（`TurnEffects.capture_critical`、`_detect_dream_echo`、`_maybe_push_avatar_directive`、`_send_tts`）
- `core/post_process/slow_queue.py`（`register_handler` / `enqueue` / `worker` / `_write_dlq` / `drain` / `shutdown`）
- `core/post_process/handlers.py`（`register_slow_handlers` 及三个内置 handler）
- `core/post_process/memory_outbox.py`（`put` / `claim` / `finish` / `recover` / `record_turn_stage` / `snapshot`）
- `core/post_process/toy_autogrow.py`（`handler_toy_autogrow`）
- `core/turn_sink.py`（`record_assistant_turn` 的两段调度与 Brief 37 注释）
