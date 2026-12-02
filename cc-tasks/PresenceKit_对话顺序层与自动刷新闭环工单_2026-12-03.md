# PresenceKit：对话顺序层与自动刷新闭环工单

日期：2026-12-03  
涉及仓库：`Emerald-presence`（后端主仓）、`Emerald-client`（桌面端）、`Emerald-mobile`（手机端，按三面闭环对齐）  
基线：
- `Emerald-presence`：`5c712c3`
- `Emerald-client`：`30fb98c`
状态：待执行（按 Phase A → B → C → D 顺序推进；本工单优先级高于后端 `prompt_builder.py` / `fixation_pipeline.py` / `settings_llm.py` 大模块拆分）

---

## 0. 问题背景与已定位根因

当前桌面端（及共享同套控制面/历史接口的手机端）存在 3 个反复出现的交互故障：
1. 发送消息后，用户气泡立刻在界面消失/掉出视野；
2. 工具调用卡片与对话气泡顺序错乱，甚至上一轮的工具链在后续刷新后排到最底部；
3. 同分钟或连续发送场景下，部分对话轮次顺序颠倒、交错。

经跨仓排查，根本原因并非单点 UI 抖动，而是**后端重构引入 `conversation_control` 实时同步后，高频触发了原本脆弱的「多源拼装历史 + 无因果归组 + 分桶硬拼合并」链路**：

1. **刷新触发过度（`conversation_control` ↔ `ConversationControls`）**
   - 后端 `core/conversation_control.py` 的 `admit()` / `transition()` 及 `core/conversation_execution.py` 的 `started()` / `begin_commit()` / `execute()` 会对每一次 `queued → running → committing → completed` 状态迁移写入 `mutations`、递增 `revision` 并广播 WS `conversation_changed`。
   - 桌面端 `ConversationControls.tsx`（及手机端 `conversation_control.dart`）每 2s 轮询 `GET /conversation/state` 并监听 `conversation_changed` 与 `focus`，只要 `revision` 变化就无条件执行全量历史重拉 `init(true)`（`controlRereadDates.current = true`），导致**每轮正常对话都会连续触发 3～4 次整页重拉**。
2. **桌面端 `request_id` 投影断链 & Markdown 解析脆弱**
   - 桌面端带 `X-Presence-Chat-Request`（`rid`）的请求走 `admin/routers/chat.py` → `_execute_desktop_request()`（`owner_turn_service.py`），不经过 `session_scope.run_session_request()`；但 `admin/routers/chat_log.py` 的 `completed_requests_for_turns()` 只扫描 `session_scope._REQUESTS`，导致桌面请求仅靠 `mobile_realtime.finals_for_turns()` 补回 `request_id`。
   - `chat_log.py` 的 `_parse_day()` 按行切块，遇到消息内独立 `---` 会提前 `break`、遇到 `## ` 会切块，且仅从 `assistant_meta` 提取 `turn_id`（忽略 `user_meta`）。
3. **后端工具无轮次归组 + 30 条环形淘汰 + 同分钟排序反转（`chat_log.py` / `action_trace.py`）**
   - `core/tool_activity.py` 的 `link_display_turn` 已把 `turn_id` 写入 `display_activity`，但 `chat_log.py` 仍把 `tool_activity` 当作独立条目按工具**开始时间** `ts` 混排，而对话轮次用的是**回复完成时间** `assistant_event['occurred_at']`，导致工具天然排在用户提问前面或跨分钟脱离本轮。
   - `core/memory/action_trace.py` 上限 `_MAX_ENTRIES = 30`，超过 30 次后旧工具从 `action_trace.json` 淘汰、不再出现在 `/chat-log/{date}` 返回中。
   - `chat_log.py` 的 `order(entry)` 使用 `(minute, 0 if ts > 0 else 1, ts)`，同分钟内「有 `ts`（`0`）」永远排在「无 `ts`（`1`）」之前，直接导致同分钟内无 `ts` 的早轮次被倒排到有 `ts` 的晚轮次之后。
4. **前端重建全量 DOM + 无条件尾部塞入 `localMessages`/`liveReplies`（`ChatPanel.tsx`）**
   - `entriesToMsgs()` 每次刷新都给全部历史消息重新生成随机 `newId()`，导致 React 全量卸载重挂 DOM；同时 `cur <= prev` 时自动滚底逻辑不触发，新气泡极易掉出视口。
   - `init(true)` 把所有本地待决消息与工具链收进 `localMessages`，凡在 `/chat-log` 中找不到的（如已被 30 条淘汰的旧工具、跨天工具）全部 `merged.push(pending)` **直接追加到最底部**；WS `channel_message` / `message_stream_start` 不带 `turn_id`，导致无 `turnId` 的助手回复滞留在 `liveReplies` 中并被统一拼在 `[...merged, ...liveReplies]` 末尾，造成上一轮回复压到下一轮用户气泡下面。

---

## 1. 核心设计原则与顺序层不变量

本工单所有改动必须满足以下 4 条硬不变量：

1. **刷新信号分离**：控制状态流转（`queued` / `running` / `committing`）**不得**触发前端整页历史重建；仅当发生真实历史内容变化（删除、恢复、停止落盘、跨端/主动新增已提交轮次）时，才触发增量同步或历史刷新。
2. **因果归组优先于裸时间戳**：同一 `turn_id` 内的展示顺序固定为 `user → tool_activity(按执行顺序) → assistant`，禁止仅因 `tool.ts < assistant.occurred_at` 而把工具排到用户提问之前，也禁止因跨分钟把一轮拆散。
3. **无 `ts` 记录不可逆序反超**：同一时间窗口内，补全或缺失精确时间戳的历史条目必须保留原始顺序，严禁再用 `(has_ts 0/1)` 把早期条目甩到晚期条目后面。
4. **前端原位对账与稳定身份**：历史消息必须使用确定性稳定 `id`；本地未落盘消息、流式气泡、工具链只能按 `turn_id` / `request_id` / 发射序原位对账与插位，禁止把未命中 `chat-log` 的旧工具或无 `turnId` 气泡无条件 `push` 到列表末尾。

---

## 2. 分阶段执行计划

### Phase A：控制面刷新信号分层 + 前后端身份闭环（后端）

> **目标**：先止住正常发消息时的无效高频整页刷新，并补全桌面端 `turn_id` / `request_id` 关联键。

1. **在 `core/conversation_control.py` 拆分 `history_revision` 与 `revision`**
   - 保持 `revision` 字段向后兼容（继续涵盖所有 `mutations`）；
   - 新增 `history_revision`（或按 mutation `kind` 归类，仅在 `turn_deleted`、`turn_restored`、`turn_committed`、`turn_stopped` / 真实影响可见历史列表的变更时递增，不在 `queued` / `running` / `committing` 时递增）；
   - `snapshot()` 返回 `history_revision`，WS `conversation_changed` 同步携带 `history_revision` 与触发 `kind`（保持 body-free，只传轻量变更提示）。
   - 同时确认 `mutations()` 可供前端按需拉取自上次游标后的变更类型，做精确增量决策。

2. **补全桌面端 `request_id` 在 `/chat-log/{date}` 的权威回填**
   - 排查 `admin/routers/chat.py`（`_execute_desktop_request`）与 `core/conversation_control.py` / `core/owner_turn_receipts.py`；
   - 在 `executions`（或 `turn_request_links` / 持久化收据映射）中，当 `completed` 绑定 `turn_id` 时同步可供 `chat_log.py` 查询的 `turn_id → request_id` 投影，使桌面端带 `X-Presence-Chat-Request` 的请求不再依赖 `mobile_realtime` 开关也能稳定返回 `request_id`。

3. **WS 实时消息补全 `turn_id`（`channels/desktop_ws.py` & `core/owner_chat/delivery.py`）**
   - `delivery.py` 在 `record_assistant_turn()` 落盘拿到 `turn_result.turn_id` 后，推送 `channel_message` 与 `message_segments` 时显式透传 `turn_id`（`push_message` / `push_segments` 增加可选 `turn_id` 字段），包括主动消息与 wake 回复；
   - 让前端在 WS 到达当下即可建立 `msg_id ↔ turn_id` 绑定，不再等 HTTP 返回后才补写 `turnId`。

4. **Phase A 验证**
   - 后端 pytest 验证：一次正常聊天 `queued → running → committing → completed` 过程中，`history_revision` 仅在真实内容提交/停止/删改时变化；桌面端 `rid` 请求在关闭 `mobile_realtime` 时 `/chat-log/{date}` 仍返回 `request_id`；WS `channel_message` 含 `turn_id`。

---

### Phase B：后端 `/chat-log/{date}` 顺序层重构与工具持久归组（后端）

> **目标**：让后端 `/chat-log/{date}` 成为真正权威、顺序确定、工具归属清晰的展示投影接口，不破坏既有记忆写入层。

1. **解除展示型 `tool_activity` 受 30 条 `action_trace` 环淘汰的限制**
   - **保留** `core/memory/action_trace.py` 面向 Prompt 10.5 层的 `_MAX_ENTRIES = 30` 环形记忆约束不变；
   - **新增或扩展**独立的持久化工具展示索引/记录（例如跟随 `event_store` 或 `conversation_control` 同 scope SQLite 表的轻量只读展示记录，记录 `event_id`、`chain_id`、`turn_id`、`request_id`、`char_id`、`origin`、`tool_name`、`status`、`ts`、`seq`），确保历史日期内已完成的工具链不会因为后续又执行了 30 次工具而突然从 `/chat-log/{date}` 消失（也不再退化成残缺旁白混排）。

2. **重构 `admin/routers/chat_log.py` 的时间线构造与排序层**
   - **修复 `_parse_day()` 边界缺陷**：
     - 同时提取 `user_meta` 中的 `turn_id`（兼容无助手回复或尾部损坏块）；
     - 不再因正文中的普通 Markdown `---` 或 `## ` 误截断或切碎对话块（严格匹配完整块边界或以 `event_store` 主账本为优先投影来源、MD 解析作旧历史降级兼容）。
   - **建立轮次级（Turn-level）归组与严格单调排序**：
     - 对所有具有 `turn_id` 的工具活动，按 `turn_id` 归组或紧邻绑定到对应轮次，保证渲染语义顺序恒为：**用户消息 → 本轮工具链 → 助手回复**（不再出现工具排在用户提问前面，也不因工具与回复跨分钟而被拆成两段）；
     - 对无 `turn_id` 的独立 `autonomy` 工具链，按其真实发生时间戳独立排在相邻轮次之间；
     - 彻底移除 `order(entry)` 中 `(minute, 0 if ts > 0 else 1, ts)` 的双轨反超逻辑：为无 `ts` 的老旧条目赋予基于文件自然位置/前驱后继插值的单调保序键，确保同分钟内**绝不发生早条目排到晚条目之后**；
     - 同步对齐 `stopped_turns`（使用明确的轮次发起/停机顺序位置）与跨午夜轮次（归属日以用户/轮次主锚点一致为准，避免同轮 `user`、`tool`、`assistant` 散落两天）。

3. **梳理流式工具与流式正文下发顺序（`core/owner_chat/generation.py`）**
   - 检查 `_use_stream` + `_loop_active` 路径：当前在 `pipeline.tools.run()` 之前就发送了 `message_stream_start`，导致桌面端先创建流式气泡、再收到 `tool_activity` 卡片，工具排在回复下方、刷新后又跳到上方。
   - 调整为：在真正收到首段可见文本前不占位于工具下方，或由流式帧/工具事件携带 `request_id` / `turn_id` 顺序槽位，保证流式实时顺序与历史刷新顺序完全一致。

4. **契约文档同步**
   - 同步更新 `Emerald-presence/docs/protocol-v0.md`、`Emerald-presence/docs/three-repo-interface-catalog.md`、`Emerald-client/docs/backend-integration.md`（若修改了响应结构或新增可选字段，需保持旧客户端向后兼容）。

5. **Phase B 验证**
   - 新增专门的顺序层单测 `tests/test_chat_log_chronology.py`，覆盖：
     - 同分钟有 `ts` 与无 `ts` 条目混排不颠倒；
     - 跨分钟工具调用（工具 `22:45:58`、回复 `22:46:02`）仍紧跟本轮 `user` 与 `assistant` 之间；
     - 执行 > 30 次工具后早期日期工具链仍在 `/chat-log/{date}` 中且顺序正确；
     - 正文含 `---` / `## ` 的多行消息不被截断且不丢失 `turn_id`；
     - `stopped_turns`、主动触发消息、`autonomy` 工具与普通用户轮次混排顺序确定。

---

### Phase C：桌面端 `Emerald-client` 刷新收敛与原位对账

> **目标**：消除 `ChatPanel.tsx` 的全量重建抖动与盲目尾部拼接，保证发送、流式、工具、刷新全过程气泡零吞、零跳位。

1. **收敛 `ConversationControls.tsx` 的自动刷新触发**
   - 消费后端 `history_revision`（若旧后端未下发则回退查 `/conversation/mutations` 过滤出 `turn_deleted` / `turn_restored` / `stopped` 等真正改写历史的 mutation，忽略自己正在执行中的 `queued`/`running`/`committing`）。
   - 禁止在用户刚点发送、流式输出中触发整页 `init(true)`。

2. **重构 `ChatPanel.tsx` 的消息稳定 ID 与对账逻辑**
   - **稳定 `id`**：`entriesToMsgs()` 对历史消息生成基于 `turnId` / `requestId` / `chain_id` / `(historyDate, entryIndex, partIndex)` 的确定性稳定 `id`，严禁每次刷新用 `newId()` 导致整棵 React DOM 树重建。
   - **废除分桶硬拼**：将 `init(true)` 里的 `setMessages(previous => ...)` 抽离为纯函数模块（例如 `src/windows/chat/chatHistoryMerge.ts` + 同级 `.test.ts`），严格按以下规则对账：
     - 已存在 `historyDate` 标记的历史记录，按新拉取的权威历史原位更新；
     - `tool:<chain_id>`：**不再**因 `savedIndex < 0` 就无条件 `merged.push(pending)`！若其属于已被历史覆盖的轮次（有 `turnId`/`requestId` 且对应轮次已在 `merged` 中），或早于当前最新已提交历史时间锚点且不再返回，则不许把它推到列表末尾；仅保留尚在执行中的本轮工具，并紧跟对应用户气泡、位于流式/正式回复之前；
     - 尚未落盘的用户气泡（`delivery === 'sending' | 'processing' | 'unknown' | 'failed'`）与尚未被历史吞并的当前回复（`liveReplies`），必须保留它们之间原有的发送→工具→回复因果顺序，不得先推进所有 `localMessages` 再统一追加所有 `liveReplies`；
     - 一旦 WS `channel_message` 带上 `turn_id`，立即写入消息 `turnId` 并注册 `historyLocalIdsByTurnRef`，避免已落盘回复重复落入 `liveReplies`。
   - **吸底滚动保持**：刷新前后记录「用户是否处于底部（`nearBottom`）」，只要刷新前在底部附近，刷新后不论 `messages.length` 增减都应保持贴底（利用 `useLayoutEffect` 或 `requestAnimationFrame` 对齐，不依赖 `cur > prev`）。

3. **Phase C 验证**
   - 为 `chatHistoryMerge.ts` 编写覆盖完整的 `vitest` 单测（不引入 jsdom，纯函数测试）：
     - 发送中触发后台刷新：用户气泡保留在底部且状态不丢；
     - 上一轮旧工具未出现在本次 `/chat-log` 中：刷新后**不会**瞬移到最新消息下方；
     - 连续发送 A、B 两轮且回复尚未全部落盘时刷新：顺序保持 `A_user → A_assistant → B_user → B_assistant`，不发生 `A_user → B_user → A_assistant → B_assistant` 交错；
     - 同轮次 `user → tool → assistant` 顺序在流式与刷新后完全一致。
   - 跑通 `npx.cmd tsc --noEmit`、`npm.cmd run build`、`npm test` 与 `cargo check`。

---

### Phase D：手机端 `Emerald-mobile` 对齐与三面闭环收口

> **目标**：确保手机端消费同一套后端控制面与 `/chat-log/{date}` 协议时行为一致，不破坏既有功能。

1. **检查与对齐 `Emerald-mobile`**
   - 更新 `lib/controllers/conversation_control.dart`（与桌面端同理：优先比对 `history_revision`，仅在真实历史变更时回调 `refresh = true`，避免发消息途中频繁触发 `loadHistory(backgroundRefresh: true)`）。
   - 核对 `lib/models/app_models.dart`（`ChatLogEntry.fromJson`）与 `lib/controllers/chat_controller.dart`（`loadHistory` 合并/对账逻辑）对 `tool_activity` 归组字段、`turn_id`、`request_id` 的解析与渲染顺序，确保不会将归属到轮次中的工具或已有 `turn_id` 的消息重复显示或排错位置。
2. **三面闭环核对与联调验证**
   - 验证真实联机场景（含：连续快发多条消息、工具调用跨分钟、>30 次工具调用后刷新、删除/恢复轮次同步、停止生成后历史恢复、桌面与手机同会话切换）。
   - 核对 `Emerald-presence/docs/three-repo-interface-catalog.md` 状态并收口。

---

## 3. 与后续后端 3 个大模块拆分的衔接说明

- **本工单先于大模块拆分执行**：在 Phase A～D 落地且顺序层契约测试稳定绿灯后，再启动后端 3 个大块头重构（按 `core/memory/fixation_pipeline.py` → `core/prompt_builder.py` → `admin/routers/settings_llm.py` 顺序推进）。
- **防回退约束**：后续拆分 `fixation_pipeline.py`（尤其是 `capture` 阶段）时，必须直接受 Phase A/B 新增顺序层与持久工具关联契约测试约束，防止再次因内部重构破坏前后端聊天顺序。
