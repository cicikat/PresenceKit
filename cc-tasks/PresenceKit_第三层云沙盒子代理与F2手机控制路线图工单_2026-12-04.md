# PresenceKit：第三层云沙盒子代理与 F2 手机控制路线图工单

日期：2026-12-04  
仓库：`cicikat/PresenceKit`（`Emerald-presence`）  
基线：`main`（`6ce6065`，已含 PR #119–#127）  
状态：待施工（承接 `cc-tasks/PresenceKit_工具与通道修复及气泡引用粒度工单_2026-12-04.md`；C2/C3 仍按主人要求搁置，不纳入本单）

---

## 0. 前置核查结论与顺手修补清单（来自 PR #120–#127 核查）

针对第一张工单已合入的 PR #120–#127 复核结果：**B1–B4 与 C1 主体功能合格、结构干净**，目标回归套件共跑通 **459 passed**，但发现 **1 项门禁阻断 + 1 处 C1 边界小缺陷**，须在本单 **Phase 0 率先顺手修补完毕并全绿后**再展开沙盒功能开发：

1. **【阻断门禁】`core/prompt_memory_layers.py` 行数超限（533 > 530）**
   - **实测证据**：运行 `tests/test_ar02_dependency_directions.py` 等 9 个相关测试集时，`test_large_backend_modules_do_not_grow` 报错 `core/prompt_memory_layers.py: 533 > 530 lines`（PR #126 新增 `in_recent_history` 投影逻辑导致超出上限 3 行；最终统计 `1 failed, 459 passed`）。
   - **修补动作**：在不破坏现有注释完整性与可读性的前提下，删去末尾多余空行并提炼/收紧小片段，将 `core/prompt_memory_layers.py` 压回 `<= 530` 行，使 `tests/test_ar02_dependency_directions.py` 恢复零失败通过。
2. **【小修】`core/reply_context.py` 长动作助手气泡引用失配（第 126–142 行）**
   - **问题原因**：`resolve_reply_context()` 第 126 行读取 `visible_text` 后，在 `item['author'] == 'assistant'` 时（第 127–130 行）直接用 `_sanitize_assistant_message()` 原地覆盖了 `full_text`，随后第 141 行将已被剥离括号动作的文本传给 `verified_focus(full_text, reply_to)`。当被引用的是超过 80 字且含长括号动作的 assistant 气泡时，客户端按真实展示气泡截出的 `focus_text` 可能与脱敏后文本不匹配而被静默丢弃。
   - **修补动作**：保留 `visible_for_focus = strip_render_tags(raw_visible_text)` 专供 `verified_focus(visible_for_focus, reply_to)` 校验；仅 `_source_text_hash` 继续使用脱敏后文本以匹配 `short_term` 存储；补充对应单测。
   - *注：复核时同步核对过 `core/prompt_memory_layers.py::build_history_layers()`（第 478–480 行），确认 PR #126 已接入 `in_recent_history(_hm['reply_to'], _history_for_prompt)`，该处无需返工。*

---

## 1. 第三层总体架构与已拍板边界

### 1.1 目标架构（Muse 式高能动外包副链）

延续 `docs/contracts/agent-runtime-architecture.md` 定义的「同一角色，不同执行链」原则，不做第二个独立人格体：

```text
用户 (桌面/手机/QQ)
  │
  ▼
[主进程 / Reality 主脑 (轻量 VPS: 2C ~3G)]
  ├─ 保留：角色人设、情景/长期记忆、mood、短期对话、channel 广播、conversation_gate、Dream 隔离
  ├─ 新增工具：start_sandbox_task / get_sandbox_task / cancel_sandbox_task (仅下达意图与约束)
  │
  ├─ 调度异步副链 (TaskManager + WorkSession)
  │     │
  │     ▼
  │  [Sandbox Subagent Runner (独立执行副链，无角色记忆/人设)]
  │     ├─ 独立模型路由：call_category="sandbox_worker"
  │     ├─ 独立系统提示词 + 多步工具循环 (bash/读写/脚本/网页抓取与调试)
  │     └─ 远端 API ──► [独立云沙盒容器 (独立节点，仅锁资源配额)]
  │
  └─ 消费 SandboxTaskResult (紧凑摘要 + 校验后 chat_artifacts) ──► autonomy/signal 回流，以角色口吻统合回复
```

### 1.2 主人已拍板的 5 条核心约束

1. **主端轻量不搬家**：主端 VPS（2C ~3G）继续只承载 PresenceKit 主脑与核心记忆状态，不直接在主 VPS 上硬跑重浏览器/长构建/复杂环境依赖。
2. **云沙盒首期只锁「资源配额」，其余能力先放开（cici 拍板）**：
   - **必须硬锁的配额**：单容器 CPU 上限、内存上限、PID/进程数上限、磁盘写入/空间上限、单命令超时、任务总步数/总时长 TTL 上限、任务结束与超时闲置自动销毁重建。
   - **首期明确放开**：暂不做严格出网域名白名单、禁装 pip/npm/apt 包、禁运行自定义脚本等强约束；先保证高能动试错畅通，待实际运行观测后再按需收紧。
   - **基础底线不破**：主端敏感凭据/token/`data/` 目录/真实环境变量绝不注入沙盒容器，沙盒与主进程间只传脱敏任务入参与受限产物。
3. **子代理是完整 Agent，但不注入角色人设与记忆（cici 拍板）**：
   - 具备完整的独立执行系统提示词、工具循环、工具定义、权限与 step/audit 轨迹；
   - **严禁注入** `core/prompt_persona.py`、世界书、episodic、mood、`user_identity`、`short_term` 历史（大幅节省 token，且避免角色扮演语气干扰代码/脚本/网页执行）；
   - **零直写权限**：子代理不得直接写主端任何记忆文件或直接向用户通道发消息，一切收口经主进程校验。
4. **子代理独立模型路由**：新增专用模型分类（建议 `sandbox_worker`），可在管理面独立配置主选与 fallback 模型（例如偏向强 Tool Calling / 代码与长链推理的模型），未配置时优雅回退默认路由，不拖累主聊 `chat` 响应选型。
5. **F2 手机控制先留接口与路线位**：不在本单直接做 Android 端完整无障碍执行，但在 `TaskManager` / `WorkSession` / 异步完成信号与风险暂停点上为 F2 留好同构插槽。

---

## 2. 现有代码审计结论（避免踩坑与破坏门禁）

动手前必须对齐以下已核实的代码事实：

1. **现有 `core/agent_runtime/agent_tasks.py` 不可直接当沙盒副链**：目前它只是一个调用 `call_category="chat"` 的单轮 JSON 规划器，没有多步工具循环与工作区隔离执行能力；且 `core/deployment_capabilities.py` 中 `REMOTE_BLOCKED_TOOLS` 在 `is_remote_server` 开启时会禁用 `start_agent_task` / `workspace_*` / `process_run`（这是为了保护主 VPS 宿主机，**不得**为云沙盒而放开主端 `process_run`）。
2. **模型路由与超时的封闭位置**：
   - `core/llm_failover.py` 定义了 `CATEGORY_TIMEOUTS` 与 `TOTAL_WALL`；
   - `admin/routers/settings_llm_presets.py`（第 90–111、197–215 行）在接口返回里显式列举了 `routing_effective` / `effective` 分类清单；新增 `sandbox_worker` 必须同步接通，不能漏在管理面之外。
3. **WorkSession 能力清单封闭**：`core/agent_runtime/work_sessions.py`（第 28 行）的 `CAPABILITY_MANIFESTS` 限制了合法能力域与产物类型，需显式登记沙盒能力域。
4. **强制建筑守则与依赖方向（`tests/test_ar02_dependency_directions.py`）**：
   - `core.tool_runtime.*` 与 `core.owner_chat.tool_loop*` **禁止反向导入** `core.agent_runtime` 与 `core.tools.*`（除 `core.tools.tool_result`）；
   - `core/agent_runtime/__init__.py` 保持仅含 docstring；
   - 工具新增必须经 `core/tool_runtime/state.py` 唯一 `_TOOL_REGISTRY` 并在各自域定义（或独立域文件）挂载 `INVOCATION_ADAPTERS` / `invoke(Invocation)`，且通过 `tests/test_tool_registration_contract.py` 与 `tests/test_tool_schema_portable.py`；
   - 所有落盘路径经过 `core/sandbox.get_paths()` / `core/data_paths.py`，遵循规则 9（禁硬编码角色/用户名）与规则 11（禁写明文密钥、真实账号或本机绝对路径）。

---

## 3. 分阶段实施路线（Phase 0 → Phase 4）

> **推进纪律**：每个 Phase 独立提交合并或完成阶段验收，前一步未绿灯不强行跳入下一阶段。所有新开关默认关闭，不影响现网未开启用户的对话体验。

### Phase 0：前序小修 + `sandbox_worker` 独立模型路由 + 契约骨架

- **目标**：清掉 PR #120–#127 遗留门禁失败，并建立独立模型分类、配置段与不可变内部契约。
- **准入条件**：基线 `6ce6065`。
- **关键改动点**：
  1. **完成 Section 0 两项小修**（`core/prompt_memory_layers.py` <= 530 行；`core/reply_context.py` 保留展示态原文做 `verified_focus`）。
  2. **独立路由 `sandbox_worker`**：
     - 在 `core/model_registry.py`、`core/llm_failover.py`（设定独立单次/总时长窗口，如长工具链允许比 `chat` 更宽的 wall timeout）、`admin/routers/settings_llm_presets.py` 纳入 `sandbox_worker` 分类，默认缺省回退至 `default_preset`（或按配置回退 `chat`）。
     - 确认路由解析不强制依赖角色卡覆盖，并兼容 `tool_call_mode == "function_calling"` 校验。
  3. **配置与路径契约**：
     - 配置增加 `sandbox:` 段（默认 `enabled: false`），涵盖远端 provider 类型/端点/凭据环境键名、资源配额（`cpu_cores`、`memory_mb`、`disk_mb`、`pids_limit`、`cmd_timeout_s`、`task_ttl_s`、`max_steps`、`idle_destroy_s`、`max_concurrent_sessions`）。
     - 通过 `core/sandbox.py` / `core/data_paths.py` 定义沙盒任务记录与拉回产物的受管目录；在 `core/agent_runtime/work_sessions.py::CAPABILITY_MANIFESTS` 注册云沙盒能力集（如 `sandbox_exec` / `sandbox_artifact`）。
     - 冻结任务输入/输出数据契约 `SandboxTaskRequest` 与 `SandboxTaskResult`（状态含 `completed`、`failed`、`cancelled`、`timeout`、`outcome_unknown`，结果含脱敏摘要、耗时/步数统计与受检产物列表）。
- **退出验收**：
  - `tests/test_ar02_dependency_directions.py`、`tests/test_reply_focus.py`、`tests/test_reply_context_boundary.py` 全绿；
  - 管理面 LLM routing 接口返回包含 `sandbox_worker`，未配置时可正确回退，单测验证通过。

---

### Phase 1：云沙盒 Provider 抽象与配额受控执行器

- **目标**：打通主进程与远端隔离沙盒节点之间的会话创建、命令/文件执行、产物回收与强销毁链路，做到「环境真隔离、资源有天花板、主端不泄密」。
- **准入条件**：Phase 0 验收通过。
- **关键改动点**：
  1. **Provider 接口与实现**：新增 `core/agent_runtime/sandbox_provider.py`（及协议适配）：
     - 抽象 `create_session(quota)`、`exec_command(session_id, cmd, timeout)`、`read_file`、`write_file`、`pull_artifact(session_id, remote_path, local_dest)`、`destroy_session(session_id)`、`healthcheck()`。
     - 首期优先支持 **远端 HTTP(S)/mTLS Worker 服务协议**（独立节点跑 Docker/容器池，彻底脱离 2C 3G 主 VPS），另可选轻量本地 Docker CLI adapter 仅作开发/自托管实验开关，默认关闭。
  2. **仅锁资源配额（cici 拍板）**：
     - Worker 侧对每个会话强制应用容器级 CPU / 内存 / PID / 磁盘配额与单命令超时，超限即截断并回收；
     - 闲置超时（`idle_destroy_s`）或任务终态自动销毁容器与临时卷；
     - 不限制沙盒内部出网和常用研发工具安装，**但主进程侧严禁向沙盒透传任何主服务 config/secret/cookie/env**。
  3. **远程安全策略对齐**：在 `core/deployment_capabilities.py` 保持对 `process_run`/`workspace_*` 的封锁不变，仅将云沙盒相关远端编排工具列为合法远端能力。
  4. **输出与体积护栏**：单条命令回传给 LLM 的 stdout/stderr 强制做头尾截断，从沙盒拉回主端的产物校验扩展名、单文件大小上限（复用 `core/tools/chat_artifacts.py` 边界与 `core/sandbox.py` 路径检查，防路径穿越）。
- **退出验收**：
  - 完整 mock / 本地可选容器 smoke test 覆盖：建仓、带配额跑脚本、超时终止、大日志截断、路径穿越拒绝、拉取产物、异常销毁回收；
  - 沙盒节点离线/未配置时 fail-closed，返回清晰可观测错误而不抛未捕获异常。

---

### Phase 2：独立 Sandbox Subagent Runner（无角色记忆与人设）

- **目标**：实现真正能多步思考与工具自纠的独立子代理闭环，彻底替代单轮 JSON 猜测，且严格剥离角色人设与记忆层。
- **准入条件**：Phase 1 Provider 契约稳定并有可用 mock/本地验证桩。
- **关键改动点**：
  1. **独立 Agent 循环**：新增 `core/agent_runtime/sandbox_worker.py`：
     - 与 `TaskManager`（`core/agent_runtime/task_manager.py`）和 `WorkSession`（`core/agent_runtime/work_sessions.py`）绑定租约、取消信号与生命周期转换；
     - 构建**纯技术型系统提示词**（任务目标、沙盒目录与配额边界、必须先核验再收口、失败须如实汇报、最终生成精简结构化结论），**物理隔离** `prompt_persona` / `prompt_memory_layers` / `episodic` / `mood` / `short_term`。
     - 内部工具集（仅暴露给沙盒 subagent，**不混入**主聊 `_TOOL_REGISTRY`）：`sandbox_bash`、`sandbox_read_file`、`sandbox_write_file`、`sandbox_edit_file`、`sandbox_list_files`、`sandbox_submit_result`（显式提交结构化终点，附带要回传的产物路径）。后续如需接 Playwright/无头浏览器，可直接在沙盒容器与本工具集增量挂载。
  2. **多步预算与失败自纠**：
     - 使用 `llm_client.chat_turn(..., call_category="sandbox_worker", tools=...)` 跑工具循环；
     - 强制 `max_steps` 与 `task_ttl_s` 硬预算；单工具参数错误或返回非零 exit code 时允许在预算内自纠重试；接近预算最后几步注入系统提醒要求收口总结；
     - 断电/超时/Worker 失联落入 `outcome_unknown` 或明确 `failed`，禁止静默吞错或伪造成功。
  3. **独立脱敏审计与防直写边界**：
     - 每步执行记录脱敏摘要（工具名、耗时、exit code、截断后片段），单独存入沙盒任务轨迹文件；
     - 终态对超长输出做结构化压缩，确保返回给主进程的 `SandboxTaskResult.summary` 简洁干净，产物经 `chat_artifacts` 受控落盘。
- **退出验收**：
  - 单测断言：Subagent 送出的 `messages` 零包含角色设定词、零记忆层；多步工具出错可自纠、超步数正确收口、取消即时中断循环、异常不触碰主端记忆目录。

---

### Phase 3：主端工具接入、异步信号唤醒与只读观测

- **目标**：让主脑自然派活、不阻塞前台多端闲聊，并在子代理完工后用角色本人的语气稳妥交付结果与附件。
- **准入条件**：Phase 2 跑通完整多步 mock 闭环。
- **关键改动点**：
  1. **主端注册极简调度工具**（挂载到 `_TOOL_REGISTRY`，同步补全 `examples` / `keywords`，满足 `loop_direct` 或分类发现规划与 `test_tool_schema_portable.py`）：
     - `start_sandbox_task(goal, context_brief, expected_outputs, ...)`：创建 `TaskPrincipal.reality(uid, char_id)` 任务并立即返回受理回执与 `task_id`（不卡住当前回复生成）；
     - `get_sandbox_task(task_id)`：主动查询进度/最近一步脱敏状态与结果；
     - `cancel_sandbox_task(task_id)`：用户喊停或任务走偏时中止沙盒执行并回收容器。
     - *开关门禁*：`sandbox.enabled == False` 或未配置 provider 时对模型隐藏或明确返回未开启，不污染默认主聊工具槽。
  2. **异步唤醒与通道统合回流**：
     - 任务终态由主进程通过 `core/autonomy/store.py::enqueue_signal`（扩展 `sandbox_task_completed` 信号，参考 `core/agent_runtime/agent_tasks.py` 与 `core/autonomy/intent_context.py` 的对账模式）唤醒主脑；
     - 严格经过 `core/conversation_gate.py`、`Dream` 隔离护栏、频道可达性及静默/睡眠策略检查，确认安全后以角色自然口吻总结结论，并将 `chat_artifacts` 随统一 `core/turn_sink.py` 下发到桌面/手机/可用通道（若用户当前在 Dream 中或处于勿扰时段，则延后至出梦/活跃时段再顺滑提及，绝不裸丢原文）。
  3. **只读观测端点（规则 7 强制）**：
     - 在 `admin/routers/observability.py` 新增（或合并进 Agent Runtime 观测）`GET /observability/sandbox-tasks`（`state.read` scope）：仅返回任务状态分布、配额命中次数、平均步数/耗时、Worker 健康度与脱敏 step 状态列表，**禁止**返回原始私钥、宿主机绝对路径或用户私密全文。
- **退出验收**：
  - 集成测试验证：主对话派发任务即时回执 → 异步 Runner 完工 → `enqueue_signal` 触发主脑总结 + 产物附件投递；主动 cancel 立即停止计步并销毁会话；Dream 场景不穿透、观测端点脱敏符合契约。

---

### Phase 4：F2 手机控制（Phone Control）架构预留位与后续路线图

- **目标**：明确 Phase 0–3 沉淀的底座如何无缝承接 F2（远程/自主操作手机），本单仅做接口文档对齐与轻量插槽预留，**不在本单强行开发 Android 自动化执行器**。
- **现状差距核实**：
  - 现有 `core/phone_control/task_state.py`、`admin/routers/phone_control.py`、`channels/mobile.py` 已存在任务状态草稿与 HTTP 轮询收发壳子，但还缺少真实端侧控制闭环。
- **复用的 F1 底座契约**：
  1. 共用 `TaskPrincipal` / `WorkSession` 租约与状态机（`pending / running / waiting_user_confirm / completed / cancelled / outcome_unknown`）；
  2. 共用「主脑下达高层目标 → 独立视觉/动作规划子代理循序步进 → 回传紧凑结果与 `enqueue_signal` 唤醒」解耦模式。
- **F2 后续立项前明确登记的端侧待补缺口**（留待另单协同 `PresenceKit-mobile` 评估）：
  1. **Android 端感知与注入层**：`AccessibilityService`（UI 节点树读取与点击/滑动/输入）+ `MediaProjection`（按需截屏供视觉模型识别）；
  2. **实时双向传输**：需轻量 WebSocket 步进指令与 ACK 通道（现有 `channels/mobile.py` 轮询延迟无法支撑连贯界面操作）；
  3. **人机共驾安全闸门（高优先）**：高风险操作（支付、转账、删除数据、对外发送消息/发帖）必须先挂起进入 `waiting_user_confirm` 等待主人确认；手机端须提供随时覆盖与物理/悬浮窗一键急停优先权。

---

## 4. 全单回归验证清单与风险回滚

1. **必须执行的验证矩阵**：
   - `tests/test_ar02_dependency_directions.py`（依赖方向 + 模块行数上限全绿）
   - `tests/test_tool_registration_contract.py` & `tests/test_tool_schema_portable.py`
   - `tests/test_no_hardcoded_character.py` & `tests/test_r3_scope_lint.py`
   - `tests/test_reply_focus.py` & `tests/test_reply_context_boundary.py`
   - 现有 Agent Runtime & Autonomy 回归：`tests/test_agent_runtime_work_sessions.py`、`tests/test_agent_runtime_agent_tasks.py`、`tests/test_autonomy_*.py`、`tests/test_tool_loop*.py`
   - 本单新增的 `sandbox_worker` 路由、Sandbox Provider、Subagent Runner、异步唤醒与观测脱敏测试。
2. **风险与回滚**：
   - **费用与死循环风险**：由 `sandbox_worker` 独立路由选低成本高性价比/长链模型 + 硬 `max_steps` / `task_ttl_s` / 并发会话上限兜底。
   - **安全与资源失控风险**：沙盒完全隔离于独立计算节点，主程序侧不放开 `REMOTE_BLOCKED_TOOLS` 中的宿主机工具；任意 Phase 若发现异常，`sandbox.enabled: false` 可一键零成本退回现网纯伴侣态。
3. **完工后文档收口**：各 Phase 合入后如新增持久架构结论，按 `AGENTS.md` 规范补充至 `docs/contracts/agent-runtime-architecture.md` 或对应 `docs/modules/` 文档，并把本工单施工流水留存于 `cc-tasks/` 归档（不往现行文档头部追加流水）。
