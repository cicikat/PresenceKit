# owner_chat 主链（core/owner_chat）

> 文档重构二期补写（2026-12-02，CONTENT-PLAN M1）。本篇是 owner 对话生成主链的现行说明：手机、桌宠与外部脚本的 owner 发言都汇入这一条链。它只描述现行实现，逐节对代码；回合的落盘与后处理见本包 `post-process.md` 与 `assistant-turn-sink.md`。

## 入口与调用方

唯一入口是 `core/owner_chat/service.py` 的 `run_owner_chat_turn(...)`（模块 docstring 自述：Owner admission, frozen identity and lock across all turn phases）。调用方：

- `admin/routers/chat.py`（桌宠 `POST /desktop/chat` 等，两处调用）
- `admin/routers/mobile.py`（手机通道）
- `admin/routers/owner_turn.py`（`POST /v1/owner/turns`，以 executor 形式注入，契约见 `docs/contracts/owner-turn-api.md`）

入口参数即主链的冻结面：`provenance_channel` / `live_origin_channel`（来源与实时来源通道）、`trusted_user_text`（媒体拼接前的原始文本，仅供探针判定，不传时退化为 message）、`reply_to`（引用回复契约）、三组工具许可（`allowed_tool_categories`、`allowed_tool_categories_path_c`、`allowed_tool_names`）、`frozen_scope`、`envelope`、`event_context` 与去重键（`ingress_event_id` / `ingress_dedupe_key` / `request_id`）等。Pipeline 未初始化或 owner_id 未配置时直接 503，不降级。

## 一轮的四个阶段

主链按 `OwnerChatTurn`（`core/owner_chat/models.py`，另有 `PreparedTurn`、`GeneratedTurn` 两个阶段产物）流转：

1. **准入与冻结（service）**：标记用户活跃并通知调度器（`mark_user_active`、`notify_owner_turn`、`record_user_message`，失败只记日志不阻断）；以探针文本做 `input_message` 入口处理；**turn 级 scope 冻结**——一轮内只解析一次活跃角色（`pipeline.character_state.reality_scope(user_id)`），fetch_context / build_prompt / post_process 全程消费同一 frozen scope，管理面中途切角色不能把一轮的读写劈到两个角色上；冻结失败整轮 503 中止。同时冻结 ingress 身份（`EventContext.from_ingress`），此后不再查活跃角色。引用回复在此处经 `apply_reply_prefix` 拼入 message（探针刻意用拼接前原文，避免引用里的操作性短语被误判为当轮指令）。
2. **准备（prepare）**：`prepare_turn()` 并行跑探针与上下文获取——探针（`_probe_and_execute_tools`，自读 short_term 最近 4 条、不吃 context）与 fetch_context 互不依赖，用 asyncio 并发并各自计时（`[owner_chat/timing]` 打点）；同级任务带 sibling cancellation（一个失败取消其余）。产出 `PreparedTurn`（context、pretool 结果、工具结果文本与状态等）。
3. **生成（generation）**：`generate_turn()` 做模型/Agent 选择、工具协议过滤（`ToolProtocolStreamFilter`）与流式生命周期管理。流式分支条件：desktop channel 且任一 UI 客户端（桌宠/设备）已连接时逐 token 推送、最终以 scrub 后文本替换；其余 channel 与全部离线时保持非流式，保证完整消息语义。连接状态在 emit 时实时绑定，不用轮首快照（防轮中才连上的桌面端丢 tool_status）。需要多步工具执行时走 Path C 的 `ToolTurnRunner`（`core/owner_chat/tool_loop.py`）：构造时必须注入五项生成能力回调（run_llm、run_llm_stream、两道输出守卫、anti-collapse 重试），缺一即 TypeError；实际 LLM 调用由 `core/owner_chat/reply_generation.py` 的 `ReplyGeneration.run_llm()` 承担（失败自动重试，角色由注入的 CharacterSession 能力在请求前冻结）。
4. **提交与投递（delivery）**：`commit_and_deliver()` 做输出清洗、全仓唯一的 turn_sink 提交（见 `assistant-turn-sink.md`）与 canonical 流式投递；手机侧的 durable mirror、fanout 范围（`fanout` 参数）与审计附加字段都在此消费。

## 锁与一致性

`run_owner_chat_turn` 的准入段在 `core/conversation_gate.py` 的 conversation_lock 语义下执行（service docstring 明示：conversation_lock 覆盖 fetch_context → LLM → critical post_process），保证同一用户多端输入不会并行读取旧上下文。锁内执行体是 `_execute_owner_chat_turn_locked()`。函数带 `@associate_owner_turn` 与 `@associate_owner_tools` 两个装饰器，把本轮与 reasoning 存档、工具活动账本关联。

## 与相邻模块的边界

- prompt 组装本体在 `core/prompt_builder.py`，主链只消费；prompt 层规则见 `docs/modules/prompt/`。
- 工具的注册与执行闸门在工具系统（`docs/modules/tools/`），主链只按本轮许可面（categories / names）放行。
- 回合落盘、记忆写入与慢后处理在 `core/turn_sink.py` + `core/post_process/`，见本包 `post-process.md`。
- 群聊（Stage）不走本链，走 `core/stage/`（见 companion 包 `stage.md`）。

## 依据（代码出处）

- `core/owner_chat/service.py`（`run_owner_chat_turn`、`_execute_owner_chat_turn_locked`、scope 冻结与 ingress 冻结段）
- `core/owner_chat/models.py`（`OwnerChatTurn` / `PreparedTurn` / `GeneratedTurn`）
- `core/owner_chat/prepare.py`（`prepare_turn`、`_probe_and_execute_tools`）
- `core/owner_chat/generation.py`（`generate_turn`、流式分支与 ToolProtocolStreamFilter 接线）
- `core/owner_chat/delivery.py`（`commit_and_deliver`）
- `core/owner_chat/tool_loop.py`（`ToolTurnRunner` 五回调契约）
- `core/owner_chat/reply_generation.py`（`ReplyGeneration.run_llm`）
- `core/conversation_gate.py`（conversation_lock）
- 调用方：`admin/routers/chat.py`、`admin/routers/mobile.py`、`admin/routers/owner_turn.py`
