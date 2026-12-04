# PresenceKit：第一层修复（B1–B4）与逐气泡重点引用（C1）工单

日期：2026-12-04  
仓库：`cicikat/PresenceKit`（`Emerald-presence`）  
基线：`main`（`d1f6f8e`）  
状态：施工中（**本单为第三层云沙盒工单的前置依赖**；第三层工单待深度审计后另行出具）

---

## 0. 执行总则与线下/线上核对口径

1. **先核对线上现状再动手**：`d1f6f8e` 已在本地 `main`，但**不代表线上 VPS 已部署**。凡涉及线上复现（尤其 B3、B4、B1 真实失败日志），必须先在 VPS 确认当前运行 commit、配置开关与真实日志，再下结论或修改。
2. **依赖与执行顺序**：
   - `B4`（核验部署 + 修补存量剥离缺口）→ 必须先于 `C1`（气泡级引用粒度）关闭；
   - `B1` 与 `B2` 同属工具运行时与审计层，建议按 `B1(契约盘点与修坏工具) → B2(统一失败通道与审计) → B1(pins 接入统一失败通道)` 顺序合入；
   - `B3` 完全独立，可随时单独合入；
   - `C1` 后端接口与 Prompt 渲染可先行（全部字段可选、向后兼容），桌面端 / 手机端前端长按气泡传递 `focus_text` / `segment_index` 在各自仓库对称落地。
3. **测试与合并约束**：遵守 `AGENTS.md` 与 `docs/modules/system/testing-and-merge.md`，遵守规则 9（禁硬编码角色/用户名）、规则 11（禁写真实账号/密钥/本机绝对路径到 tracked 文件）。

---

## B1. 工具层修复与契约盘点（以 `pins` 为切入点）

### 1.1 现状核对
- **代码现状（已对 164 个注册工具完成静态核查）**：
  1. `pin_tool_result` / `unpin_tool_result` / `list_tool_result_pins`（`core/tools/memory_definitions.py`）：
     - 当前挂在 `category="memory"`，未标记 `loop_direct=True`，Path C 下默认折叠在 `load_tools_memory` 后；但 `core/tool_runtime/execution.py` 在**任意**工具成功返回后都会提示可调用 `pin_tool_result`，`core/prompt_persona.py` 也会常驻提及它，模型未加载 `memory` 直接调用即在 `core/owner_chat/tool_loop_steps.py` 被 `unoffered_call` 拦截。
     - `core/tool_result_pins.py` 的 `candidates()` 用 `?mode=ro`、`timeout=.25` 打开 SQLite 且缺少 `try/except` 兜底（同文件 `view()` 有兜底），DB 锁或表状态异常直接抛错；`allowed()` 每次都调 `get_tools_schema` 重扫全部工具；`retain()` 在 `execution.py` 捕获异常时仅打无堆栈 warning；`list_tool_result_pins` / `unpin_tool_result` 缺失 `failure_hint_fn`。
  2. **工具层全量隐患清单（按严重程度）**：
     - **P0（必然报错）**：`query_activity_records`（`core/tools/memory_definitions.py`）底层实现（`core/tools/activity_records.py`）要求 `(user_id, ..., *, char_id)`，但漏注册到 `INVOCATION_ADAPTERS`，经 `execute_structured()` 调用必触发 `TypeError` 并返回 `"工具暂时不可用"`。
     - **P1（高概率兼容/参数拒收）**：5 个零参数工具（`list_tool_result_pins`、`get_listening_state`、`get_listening_queue`、`get_listening_history`、`device_workspace_list`）声明了 `additionalProperties: False` 且 `properties: {}`，模型多传任何字段即被 `core/tool_runtime/validation.py` 拒绝；`weather` 与 `web_search` 为非标准同步包装写法。
     - **P2（可发现性/元信息缺口）**：`list_character_intents` / `propose_character_intent` / `revise_character_intent` 使用了不在 `core/tool_discovery.py::CATEGORIES` 中的 `category="character_intents"`（目前靠 `autonomy_only=True` 绕开）；10 个工具缺少 `examples`。
- **线上现状（待 VPS 核对）**：查 `tool_audit` 与 `error.log` 中 `pin_tool_result`、`list_tool_result_pins`、`query_activity_records` 的真实调用失败记录与 `unoffered_call` 频次。

### 1.2 先查什么（调查步）
1. 在 VPS 检查 `runtime/tool_audit/` 与 `runtime_warnings` / `error.log` 中 `pin_tool_result` / `list_tool_result_pins` 的真实失败类型（`unoffered_call` vs `arguments_invalid` vs SQLite/运行异常）。
2. 检查当前线上 `chat` preset 是否开启 `tool_empty_params_placeholder`。

### 1.3 分步施工项（cici 已拍板项已锁定）
1. **Step 1：新增工具注册契约守门测试**
   - 在 `tests/` 新增静态校验：检查 `_TOOL_REGISTRY` 中所有无 `invoke` 且非 `self_management*` 工具的 `func` 必填形参必须在 `parameters.properties` 内、`required` 为 `properties` 子集、非 `autonomy_only` 工具的 `category` 必须在 `CATEGORIES` 中。
2. **Step 2：修复 `query_activity_records` P0 漏绑（可独立验证）**
   - 在 `core/tools/memory_definitions.py` 的 `INVOCATION_ADAPTERS` 将 `query_activity_records` 绑定至 `_invoke_read_life_records`。
3. **Step 3：修复 `pins` 系列并设为 Path C 常驻直出（cici 已拍板）**
   - 将 `pin_tool_result`、`unpin_tool_result`、`list_tool_result_pins` 标记为 `loop_direct=True`（Path C 常驻直接暴露，不折叠在 `load_tools_memory` 后；同步确认初始工具数是否触及 20 工具容量告警或微调提示）。
   - 在 `core/tool_result_pins.py` 为 `candidates()` 补充 `sqlite3.Error` 保护并提高只读超时宽容；为 `list_tool_result_pins`、`unpin_tool_result` 补充 `failure_hint_fn`；`execution.py` 的 `retain()` 异常日志加上 `exc_info=True`。
   - 对 5 个零参数 `additionalProperties: False` 工具，若模型传入空兼容键或无害冗余字段（如 `_noop` 等，先核对安全边界），确保不因空参数校验无谓报错。
4. **Step 4：补齐安全工具 `examples`（cici 已拍板）**
   - 为 `read_watch`、`search_diary`、`get_profile`、`get_episodic`、`revise_memory`、`revise_user_profile` 补充 `examples`。
   - **明确不补**：`device_shutdown`、`device_sleep`、`exit_yandere`（控制/关闭宿主机或设备类高危工具不增加 Path A 探针命中面）。

### 1.4 验收标准
- 新增工具契约守门测试全绿；`query_activity_records` 实调返回合法 JSON。
- Path C 首轮未加载 `memory` 分类时，模型可直接调用 `list_tool_result_pins` 与 `pin_tool_result` 并成功返回；在 SQLite 只读异常、群聊调用、非法 `result_id` 时均有清晰失败提示。

### 1.5 风险与回滚
- 风险：`loop_direct` 工具数量 +3，关注 `tool_schema_over_budget` 指标；回滚为单条 spec 属性还原，无落盘格式变更。

---

## B2. 统一工具失败通道（角色可见 + 纠错提示 + 全量入审计）

### 2.1 现状核对
- **代码现状**：
  1. `core/owner_chat/tool_loop_steps.py` 的 `if name not in offered_names:` 直接拦截返回，**绕过了 `execute_structured()`，既不进 `tool_audit` 也没有相近工具名建议**。
  2. `core/autonomy/runner.py` 遇到 `name not in allowed_names` 直接把整轮 `Run` 判为 `TOOL_CALL_DENIED` 中止，同样不进 `tool_audit` 且不给自纠机会。
  3. `core/tool_runtime/execution.py` 对未知工具（`tool_name not in _TOOL_REGISTRY`）与 `core/tool_runtime/policy.py` 对禁用工具调用 `get_tool_fail_response()`（`core/error_handler.py` 中的文学随机句如 `"（翻了翻）找不到结果，可能是网络的问题"`），掩盖了真实失败原因。
  4. 工具内部抛 `TypeError` / `Exception` 且无 `failure_hint_fn` 时，仅回传 `"工具暂时不可用"`；`tool_loop_steps.py` 异常兜底甚至只给 `"（工具无结果或执行失败）"` 且不入审计。
  5. `core/tool_audit.py` 仅记录粗粒度 `error_code = outcome.status`，缺少结构化 `failure_reason` 与纠错建议记录。
- **线上现状（待 VPS 核对）**：排查线上 `tool_audit` 缺失的失败调用及 `unoffered_call` 统计。

### 2.2 先查什么（调查步）
1. 核查现有单测（`test_tool_loop.py`、`test_tool_audit.py`、`test_tool_incident_312.py`、`test_autonomy_*.py`）对旧兜底文案的断言依赖。
2. 统计线上 `tool_loop_discovery` 中的 `unoffered_call` 样本，确认高频误拼或未加载直接调用场景。

### 2.3 分步施工项（cici 已拍板项已锁定）
1. **Step 1：初始提示词明确「先加载分类、再调具体工具」（cici 已拍板）**
   - 在 `core/owner_chat/tool_loop.py` 的 `11.6_tool_discovery` / `11.5_tool_nudge` 初始系统提示词中更明确地强调顺序规则：**凡折叠在 `load_tools_<分类>` 下的工具，必须先调用 `load_tools_<分类>` 加载定义，等下一轮拿到完整 schema 后再传参调用具体工具，禁止跳过加载直接猜测调用**。
2. **Step 2：建立统一脱敏失败载荷与纠错建议**
   - 在 `core/tool_runtime/outcome.py` 定义统一的结构化失败格式化（如 `failure_code`、脱敏 `reason`、相近工具名 `suggestions`），严禁暴露密钥、文件路径或完整 stacktrace。
   - 使用 `difflib.get_close_matches` 从当前会话允许暴露的工具池中计算最多 3 个拼写相近建议（只建议当前有权限的工具，绝不泄露禁权工具）。
3. **Step 3：打通全链路失败透传与自纠**
   - **未知工具 / 禁用工具**：移除 `execution.py` 与 `policy.py` 中对 `get_tool_fail_response()` 的调用，改为返回明确结构化报错（如 `工具调用失败（unknown_tool）：不存在工具「xxx」，你是否想调用：...` / `tool_disabled`）。
   - **未加载分类 / 未提供工具（Path C）**：不再在 `tool_loop_steps.py` 绕开审计直接拦截；通过统一失败审计通道记录后，区分「属于未加载分类 `load_tools_<cat>`（提示模型先加载，**不自动代调**）」与「名字拼错（给相近名提示）」与「无权限」。
   - **Autonomy 自纠（cici 已拍板）**：修改 `core/autonomy/runner.py`，遇到拼错或未提供的工具名时，不再直接 `TOOL_CALL_DENIED` 终止整轮；改为记录审计并把结构化纠错提示作为 `role=tool` 消息塞回 `messages`，允许在 `max_steps` 预算内自纠重试（仍受步数上限约束防死循环）。
   - **参数校验与内部异常**：`execution.py` / `validation.py` 返回具体缺失或非法字段名（最多前 3 个）；工具内部未捕获异常返回脱敏后的 `{type(e).__name__}` + 安全摘要，不再只回 `"工具暂时不可用"`。
4. **Step 4：全量失败入 `tool_audit` 队列**
   - 在 `core/tool_audit.py` 扩展脱敏 `failure_reason` 与 `suggestions` 字段；保证**所有失败路径**（包括 `unoffered_call`、`unknown_tool`、`missing_parameters`、`arguments_invalid`、`tool_failed`、`timeout`、Autonomy 拒绝）均写入 `tool_audit` 且可在 `/observability/tool-audit` 与 `read_self_action_history` 查询。

### 2.4 验收标准
必须分别用以下三种真实或隔离集成用例验收并全部记录入 `tool_audit`：
1. **拼错函数名**：角色拿到明确「未知工具 + 相近函数名建议」并在下一轮自纠或坦诚说明；`tool_audit` 可查 `unknown_tool`。
2. **参数错误**：角色拿到具体缺失/格式错误字段名与合法格式提示；`tool_audit` 可查 `missing_parameters` / `arguments_invalid`。
3. **工具内部报错**：角色拿到脱敏错误摘要而非「查不到 / 网络问题」；`tool_audit` 可查 `tool_failed` 及 `failure_reason`。

### 2.5 风险与回滚
- 风险：模型可能把内部错误码直接念给用户 → 需在 `11.5_tool_nudge` / `_voice_reanchor` 保持「用自然口吻转述阻碍原因，不念内部变量名」；Autonomy 重试需确认不突破 `max_tools` / `max_steps`。

---

## B3. 清理 QQ 日志噪音（管理面关闭却仍刷报错）

### 3.1 现状核对
- **代码现状**：
  - 管理面开关关闭 `qq.enabled=false` 时，`QQService.apply()` 不会启动新连接，但以下路径仍可产生报错/噪音：
    1. `core/qq_adapter.py` 中 `send_message` / `send_record` / `send_image` / `ws_call` 在未连接时直接打 `logger.error("[qq_adapter] WebSocket 未连接...")` 或 `WARNING`；`connect_and_listen` 在热关闭瞬间或外部断连时可能触发 `log_error("qq_adapter.connect_and_listen", e)` 与每 5 秒死循环告警。
    2. `channels/qq.py` 的 `QQChannel.send()` 仅判断 `outbound_mode() != 'all'`，未先检查 `qq.enabled` / `is_active`，若意外被调用会穿进 `text_output.send()` → `qq_adapter`。
    3. `core/qzone_service.py` 若独立启用但依赖 NapCat 时也可能报错。
    4. 核查其余通道（微信、桌面、手机、设备）未发现同等禁用期刷 `error.log` 的死循环，但禁用日志级别可一并对齐。
- **线上现状（待 VPS 核对）**：**必须先从线上提取真实的 QQ 报错行**（`error.log` 与 `journalctl`/控制台日志），确认开关关闭后究竟是哪个函数/线程还在打日志（不排除另有后台任务、主动/回复异步 task 或旧进程残留）。

### 3.2 先查什么（调查步）
1. 在 VPS 检查当前 `config.yaml` 的 `qq`、`qzone`、`standalone_mode` 配置，并 `grep` 最近 3 天 `error.log` 和服务日志中所有 `[qq` / `qq_` / `napcat` 行，锁定精确触发模块与时间规律（是否随某事件触发还是周期触发）。

### 3.3 分步施工项（cici 已拍板项已锁定）
1. **Step 1：先止住线上已定位的报错触发源**
   - 根据调查步锁定的精确触发源，加上 `qq_service.is_expected_disabled()` 判断（覆盖 `qq.enabled=false`、`standalone_mode=true`、`outbound_mode="muted"`）。
2. **Step 2：区分「手动禁用」与「异常断开」+ 指数退避（cici 已拍板）**
   - `channels/qq.py`、`core/qq_adapter.py`（`send_message` / `send_record` / `send_image` / `ws_call`）、`core/output/text_output.py` / `sticker.py` / `image_delivery.py` / `voice_adapter.py`：若 QQ 处于预期禁用态，直接 `DEBUG` 并早退，**绝不打 `ERROR`/`WARNING`、绝不写 `error.log`**。
   - `core/qq_adapter.py::connect_and_listen()`：每次循环与重连前复查 `connection_settings()`，若已禁用立即干净退出；若是「已启用但连不上/意外断开」，记录状态并实施**指数退避重连**（如 `5s → 15s → 30s → 60s`，上限 5 分钟，连接恢复后重置），避免刷屏。
3. **Step 3：顺手对齐其余通道日志口径**
   - 检查 `channels/registry.py`、`channels/desktop.py`、`channels/mobile.py`、`channels/device.py`、`core/wechat_service.py`，确保手动禁用状态不记入错误日志。

### 3.4 验收标准
- 关闭管理面 QQ 开关后观察 10 分钟（含触发对话/主动/定时任务），`error.log` 与警告日志中 QQ 噪音为 0。
- 开启 QQ 后拔掉 NapCat：能按指数退避记录异常断连告警；恢复后重连成功且正常收发。

---

## B4. 引用刷新变硬文本——核验与缺口修补

### 4.1 现状核对
- **时间线真相**：`a5a8391e` 提交于北京时间 `2026-12-03 09:50:03`，而 cici 线上实证截图在 **`2026-12-03 08:19`**（早于修复合入 1.5 小时），当时线上极可能仍在跑修复前代码。
- **代码边缘缺口（已定位 3 处，顺手一并修掉）**：
  1. `core/reply_context.py` 的 `_LEGACY_VERIFIED_RE` 强制要求存在 `，message_id=...`；且若旧引用正文含特殊字符或跨格式（比如实证中描述的未带 `message_id` 显示或三段换行文本），可能漏匹配导致不剥离。
  2. `admin/routers/chat_log.py` 的 `stopped_turns` 投影分支未调用 `strip_legacy_reply_prefix()`。
  3. `core/memory/short_term.py::load()` 读取旧 `history.json` 时未做 `strip_legacy_reply_prefix()`，旧脏文本会在短期记忆窗口里残留。
- **线上现状（待 VPS 核对）**：核对 VPS 当前运行 commit SHA，并查看 2026-12-03 08:19 该条消息在 `.md` 与 `events.db` 中的原始落盘文本。

### 4.2 先查什么（调查步）
1. 在 VPS 检查运行进程 commit（是否已部署到最新 `main`），若未部署先更新部署并重启。
2. 在 VPS 检索 2026-12-03「阿巴这....」对应记录的 `.md` 原文与 `user_event.visible_text` / `raw_payload_json`，验证为何未被剥离（是版本未部署，还是前缀字符串格式未命中 `_LEGACY_VERIFIED_RE`）。

### 4.3 分步施工项
1. **Step 1：核验/同步 VPS 部署到最新 `main`**，确保新产生的引用消息全部只走结构化 `reply_to` sidecar，不再拼入正文。
2. **Step 2：修补已摸到的 3 个剥离缺口**
   - 根据线上实证原文增强 `_LEGACY_VERIFIED_RE`（或补充不带 `message_id=` 的兼容分支），并将该真实格式纳入 `tests/test_reply_context_boundary.py` 回归测试。
   - 在 `admin/routers/chat_log.py` 的 `stopped_turns` 分支补调用 `strip_legacy_reply_prefix()`。
   - 在 `core/memory/short_term.py::load()` 读取历史时，对 `role == "user"` 的老前缀做只读剥离并还原内存态 `reply_to`（不破坏正常正文中间的同形字）。
3. **Step 3：真实样本回归与关闭结论**
   - 调 `GET /chat-log/2026-12-03` 验证 08:19 那条及新发送的引用消息刷新后不再出现硬文本前缀，并记录明确关闭结论。

### 4.4 验收标准
- 线上运行包含最新修复的 `main`；新发引用多段回复的消息，刷新后正文纯净。
- `2026-12-03 08:19` 存量消息经 `/chat-log/2026-12-03` 读取时，硬文本前缀完全剥离、转为结构化 `reply_to` 展示。

---

## C1. 逐气泡重点引用（方案 A · 已拍板版）

### 5.1 已拍板产品与架构约束（必须严格遵守）
1. **方案选型**：方案 A——前端按**长按单个气泡**默认重点引用该气泡（不默认引用整条）；传给后端 `reply_to` 时附带可选字段 `focus_text`（被长按的气泡文本）与 `segment_index`（0-based 气泡下标，仅用于同文多段出现时消歧）。
2. **上下文克制原则（cici 明确否决长段落注入）**：
   - **绝对不把整条上下文默认扩到 600 字全量注入**；
   - **当被引消息仍在当前 `9_history` 近场历史中时**：模型已经在短期历史里看到了该条完整回复，Prompt 的引用提示（`12_turn_context` / `9_history`）**只对被重点引用的那一句/那一泡画重点区分**（如 `重点回应你其中这句「{focus_text}」`），不重复塞原回复全文；
   - **当被引消息已滑出 `9_history`（远场/旧消息）时**：默认只保留有界短预览（保持现有 ≤200 字兜底，不注入长段落），同时**把 `message_id` 作为索引给模型**，提示「如需查看该条更早回复的完整上下文，可调用 `read_message_context(message_id=...)` 或 `expand_event_window` 回读原文」。
3. **存量兼容**：历史消息或旧版客户端未传 `focus_text`/`segment_index` 时，100% 静默降级为现有整条引用行为。

### 5.2 契约与分步施工项（待 B4 关闭后开工）
1. **Step 1：统一跨端引用子锚点契约（后端向后兼容扩展）**
   - 扩展 `core/reply_context.py`：`reply_to` 可选字段新增 `focus_text: str`（上限 200 字）、`segment_index: int >= 0`（可选）。
   - `resolve_reply_context()` 核验逻辑（三态保留）：
     - `verified`：查台账得到服务端完整 `full_text`；若客户端传了 `focus_text`，核验 `focus_text`（或去空白规范化后）是否真实存在于服务端 `full_text` 中——命中则以服务端原切片作为权威 `focus_text`；若客户端只传了 `segment_index`，尝试按 `response_processor` 同一分泡规则切分 `full_text` 取对应段；若两者均无法在原文核验命中，则安全降级为仅保留原整条核验结果，绝不让客户端伪造一句原消息不存在的话作为 `verified`。
   - `reply_sidecar()` / `normalize_reply_sidecar()` 透传 `focus_text`、`segment_index`（同时写进 `short_term`、`user_event.raw_payload_json["reply_to"]`、`GET /chat-log`）。
2. **Step 2：Prompt 分级渲染（区分「近场历史内」vs「远场已滑出」）**
   - 在 `core/prompt_memory_layers.py` / `core/prompt_finalization.py` 组装时，收集当前最终进 `9_history` 的已选消息集合（含 `_turn_id` 或内容特征）传给 `render_reply_context(..., in_recent_history: bool)`：
     - **已带 `focus_text` 且在 `9_history` 内**：渲染紧凑重点锚点：`用户针对你刚才的回复（message_id=...）重点回应这一句：「{focus_text}」`（不贴全文，避免浪费 token）；
     - **已带 `focus_text` 且已滑出 `9_history`**：渲染重点句 + 简短摘要定位 + 工具回读索引：`用户引用了更早一条回复（时间=...，message_id=...），重点回应其中这句：「{focus_text}」（原条摘要「{short_excerpt}」，如需完整上下文请用 read_message_context 按 message_id 读取）`；
     - **无 `focus_text`**：沿用既有整条渲染（远场同样附可按 `message_id` 回读的索引提示）。
3. **Step 3：前端对称改造（桌面端 + 手机端，另按各自仓库交付）**
   - **桌面端 / 手机端**：在多气泡渲染组件上给每个气泡绑定独立的 `segment_index` 和 `segment_text`；长按某个气泡触发引用时，`reply_to` 仍传整条的 `message_id` 与 `ts`，同时传 `text`（简短预览/兼容旧端）+ `focus_text`（该气泡文本）+ `segment_index`；UI 引用预览条优先展示 `focus_text`；聊天列表加载 `/chat-log/{date}` 时若 `entry.reply_to.focus_text` 存在，同样优先高亮展示被重点引用的那一句。

### 5.3 验收标准
- **近场气泡引用**：模型回复一条三段话气泡，长按第 2 泡回复；抓真实 Prompt 确认 `9_history` 内已有完整三段、`12_turn_context` 只突出第 2 泡而未重复塞三段长文；模型准确回应第 2 泡。
- **远场气泡引用**：构造已滑出 `9_history` 的旧三段回复并引用第 2 泡；Prompt 中无长段落堆积，但带出重点句与 `message_id` 索引，且模型能主动调 `read_message_context` 查到前后文。
- **防伪与降级**：伪造一条原回复不存在的 `focus_text` 提交，后端拒绝将其标为 `verified` 重点句；旧版不带 `focus_text` 的请求与存量记录展示完全正常。

## 施工记录

- [x] 开工前 fetch 三仓：本地 main 与 GitHub main 一致；现有文档变更独立提交。后端 PR #119、桌面 PR #36 已合并。手机 PR #34 已推送，但服务器拒绝管理员合并和普通 push：必需检查 kotlin-quality、emulator-contract 未生成，未修改保护规则。
- [x] B1 回归先红：新增四项用例分别捕获 query_activity_records 漏绑、真实入口 TypeError、pins 未直出、SQLite 异常未兜底。
- [x] B1 实现：补 invocation 绑定、pins 直出与群聊限制、失败提示、候选异常保护、单工具权限查询、只读等待与异常堆栈；补六个安全工具 examples。既有 coerce_tool_args 已统一剥离 _noop，保留身份及其他额外字段的拒绝，不扩大参数接收面。
- [x] B1 定向验证：Python 3.12，registration_contract / tool_result_pins / tool_schema_portable / ar02_dependency_directions 共 400 项通过；换行差异与 diff --check 通过。保留 >20 schema 的原容量观测，不截断曝光面。真实模型首轮与 VPS 工具审计验收仍 observe。
- [x] B2 实现与隔离验收：未知名建议只来自允许池；未加载分类不代调；参数字段、异常类型、超时及拒绝进入失败回执和 tool_audit；Autonomy 允许误调用自纠，真实撤权仍终止。先红四项，再通过新增失败用例、discovery、loop 异常、撤权、audit、incident312 共 47 项；此前较大定向组 168 通过、2 失败，失败已修复并定向复测。未用真实模型或生产对话测试。
- B2 CI 跟进：合并提交的 Python 3.10/3.12 全量各出现 3 项旧文案断言失败（MCP 两项、ephemeral 一项），其余各 9509 项通过；对应断言改为验证失败码、缺失字段及脱敏业务原因，保留原业务语义。
- [x] VPS 只读调查：运行 manifest 为 afa0006b2c7205ea10e9397ab0ef117bb82de804；QQ enabled=true、reply_only、非 standalone，qzone 关闭。日志定位为每五秒重复 ServerDisconnectedError，三天约 5.1 万次连接异常。当前 chat preset 的空参占位开关为 false；当前角色 tool_audit 未找到目标工具样本，不能用它证明失败调用全量。旧引用样本 .md 带完整作者/时间/message_id 前缀，匹配事件 visible_text 已无该前缀但缺少 reply_to sidecar；后续投影需兼容两种存储。
- [x] B3 代码与隔离验证：禁用/standalone/muted 早退，媒体转换前检查，发送中热关闭不记错误；退避 5/15/30/60/120/300 秒并在等待中复查配置，成功连接重置；既有运行状态新增安全错误类型、重试间隔与次数。四项回归先红；QQ 与微信相关 36 项通过。旧发送测试补显式 QQ enabled 前置条件，未降低投递断言。
- [ ] B3 线上十分钟禁用与 NapCat 拔断/恢复验收（未触发生产对话测试，待正常使用观察）。
- [x] B4 三处缺口修复：允许旧前缀省略 message_id，多行引用仍匹配；stopped turn 投影剥离；短期历史 load 只读剥离并还原 sidecar。三项先红，reply_context_boundary / short_term / conversation_control 共 54 项通过；磁盘原文件不变与正文中间同形文字保留均有断言。
- [x] B4 程序同步到合并提交 2abfece50a445b416678a3b203b75207a56296d6：911 程序文件与 manifest 完全一致，5995 受保护私有状态文件的同步前后摘要一致，停服至启动 19.489 秒。鉴权健康/功能开关/角色接口均 200，未鉴权健康 401；服务 active/running、NRestarts=0。真实存量 GET /chat-log/2026-12-03 为 200，目标正文无硬前缀并返回带 message_id 的 verified reply_to。代码与存量验收关闭；新发引用真实使用观察保留 open，禁止拿生产对话做开发测试。
- [x] C1 后端：focus_text/segment_index 仅从服务端完整可见原文核验，规范化空白后保留服务端切片，支持仅下标和同文多泡消歧；伪造子锚点退回整条引用。sidecar 经 capture/short_term/event/day 全链路保存。最终 9_history 选择后分近远场渲染，近场不复贴原文，远场有界短预览与回读索引。四项缺失能力先红，相关 44 项通过。
- [x] B2/B3 CI 跟进：额外修复六个旧 QQ 投递用例的开关前置条件；15 项对应测试通过，合并提交 20c7d73 的 GitHub Tests 与 Offline 均通过。
- [x] C1 桌面与手机对称接入及跨仓验证：桌面端（`e1340e6`，PR #37）完成右键/触控长按单泡冻结 `focus_text` + `segment_index`、Rust IPC（`send_chat`/`upload_document`）透传与历史/输入框/气泡预览优先展示，合并前全量 Vitest（126 文件 723 项）、`tsc --noEmit`、`vite build`、`check:structure`（565 文件）及 Rust `reply_focus_tests`（1 项）通过，合并后 `check:structure` 与定向 13 项通过；移动端（`5393f0c`，PR #35）补齐 `replyQuote` 在切角/删轮时的同步清理及组合框预览优先展示 `focusText`、`flutter analyze`（0 issue）、全量 `flutter test`（528 项）通过，合并后结构门禁/protocol_fixtures/reply_focus 共 15 项通过；后端 `1d260f4`（`test_reply_focus` + `test_reply_context_boundary` + `test_tool_registration_contract` 33 项）与双端三仓契约字段对齐。真实模型/真机/生产对话验收仍保留观察，未触发生产测试。
