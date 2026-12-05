# PresenceKit：安全凭证保险箱 + 主从双向交互 + 沙盒路由可视化工单

日期：2026-12-04  
涉及仓库：`Emerald-presence`（后端/管理面，基线 `138119b`）+ `Emerald-client`（桌面端）+ `Emerald-mobile`（手机端，基线 `5393f0c`）  
状态：待施工（整合并替代此前未动工的 `PresenceKit_VPS与手机更新及沙盒双向交互小工单`；**本单三块收口后，高能动云沙盒角色即可完整投入日常使用**）

---

## 0. 执行总则与硬红线

1. **推荐分批合入顺序**：
   - `PR-1`：**管理面 `sandbox_worker` 独立可视化路由卡片**（低风险纯前端增补，最快交付）；
   - `PR-2`：**主↔子代理双向交互升级**（`loop_direct` 直出 + 实时状态条 + `waiting_input` / `reply_sandbox_task`）；
   - `PR-3`：**后端 Credential Vault 安全凭证库 + 沙盒密文注入 + 动态脱敏**；
   - `PR-4`：**跨端凭证弹窗与密码管理页**（桌面端 `Emerald-client` + 手机端 `Emerald-mobile` + Web 管理面板 + 契约落库 [docs/contracts/three-repo/](docs/contracts/three-repo/)）。
2. **绝不触碰的红线**：
   - **模型永不见明文密码**：无论是主角色还是沙盒 LLM 的 `messages`、工具回执、`tool_audit`、`sandbox_store`、记忆库或日志，**严禁出现凭据明文**；模型只能看见 `{credential_id, label, site_name, url, username, notes, enabled}` 元数据句柄。
   - **大模块行数上限（[tests/test_ar02_dependency_directions.py](tests/test_ar02_dependency_directions.py)）**：`core/prompt_builder.py`（≤280，余 17 行）、`core/prompt_signal_layers.py`（≤530，余 10 行）、`core/owner_chat/tool_loop.py`（≤500，余 4 行）极其紧张。新增辅助与渲染拼装必须放在 `core/agent_runtime/sandbox_tasks.py` / `core/credential_vault.py` 等独立模块，prompt/tool_loop 侧仅留 2–3 行挂载。
   - 遵守 `AGENTS.md` 规则 1/2/6/7/9/11/12（路径走 `sandbox.get_paths()` 与 `data_registry.py`；工具进唯一 `_TOOL_REGISTRY` + 契约/便携校验；禁硬编码角色/用户名；禁写死本机路径或真实凭据；新增持久台账配只读观测或安全 CRUD 接口）。

---

## 1. 模块一：Muse 式安全凭证保险箱（Credential Vault）与三端交互

### 1.1 后端密文保险箱（`core/credential_vault.py`）

1. **受控加密落盘（不进 `data/memory/`、不进 `config.yaml`）**：
   - 在 [core/data_paths.py](core/data_paths.py) 与 [core/data_registry.py](core/data_registry.py) 注册保险箱文件及请求台账路径。
   - 使用高强度认证加密（如 `cryptography` AES-GCM / Fernet）保存 `secret_value`：主密钥优先读取环境变量 `PRESENCEKIT_VAULT_KEY`，缺省可基于本机/服务端私密随机种子文件或已配置的非占位 `admin.secret_key` 派生；若环境完全无有效密钥则 fail-closed 拒绝解密/保存并给出明确错误码。
   - 条目字段设计：
     - `credential_id`（稳定短 ID / UUID）、`label`（如 `"GitHub 主账号"`）、`kind`（`password` | `api_key` | `token` | `cookie` | `ssh_key` | `other`）
     - `site_name`、`url`、`username`、`notes`（用途、2FA 说明、登录入口备注等）
     - `secret_value`（仅密文存储）、`enabled`（布尔值，默认随保存弹窗为 `true`；用户可随时停用不删记录）、`created_at`、`updated_at`
   - 严禁通过任意 memory / episodic / prompt 层读取或固化 Vault 内容。

2. **运行时末跳注入 + 动态双保险脱敏**：
   - 扩展 `start_sandbox_task(..., credential_ids: list[str] = [])` 与 `reply_sandbox_task(..., credential_ids: list[str] = [])`：仅允许 `enabled == True` 的 `credential_id`（停用或不存在返回 `credential_disabled_or_missing`）。
   - **安全注入机制（主进程在最末一跳构造给 Worker 容器，不经 LLM）**：
     - 仅在本次沙盒会话内注入单次临时环境变量（例如按规范化句柄名 `$PK_CRED_<SAFE_ALIAS>` 及关联的 `username`/`url` 元环境变量，绝不跨会话留存、不入磁盘 `sandbox_store`）。
     - 告诉沙盒子代理的消息里只写可用句柄名与站点/用户名说明（如 `Available credential handles: $PK_CRED_GITHUB (for https://github.com, user: ...)`），严禁写明文。
   - **双向脱敏加码**：在 [core/sensitive_redaction.py](core/sensitive_redaction.py) 扩展按任务/进程级动态已激活明文值集合登记（fail-closed），确保所有 `SandboxProvider.exec_command` stdout/stderr、`read_file`、`sandbox_store` 审计与 `SandboxTaskResult.summary` 只要匹配到本次注入的真实密码/key 原文，一律强制替换成 `[REDACTED]`。

3. **主端角色工具（注册进 `_TOOL_REGISTRY`，`loop_direct=True`）**：
   - `list_vault_credentials()`（只读）：返回已存凭证元数据列表（只含 `credential_id, label, kind, site_name, url, username, notes, enabled`，**绝无明文**），让角色派活前先核对是否已有启用凭证。
   - `request_credential_input(label, url="", username="", notes="", kind="password", sandbox_task_id="")`：当缺少凭证、凭证已停用、或沙盒提示需要新登录/OTP/密码时调用：
     - 生成有界临时请求单 `credential_request_id`（含过期时间、预填好的 `label`/`kind`/`url`/`username`/`notes` 及可选关联 `sandbox_task_id`）；
     - 立刻向当前在线渠道广播弹窗请求（桌面 WS `credential_request`、手机 `/mobile/poll` + 实时 socket 队列、管理面板待填写清单），并立即返回给主角色「已弹出填写窗口等待主人提交，请求编号 …」，不卡死主对话。

4. **用户自主管理 REST API（带后端登录态校验，不暴露给 LLM）**：
   - `GET /vault/credentials`：列表（默认 `secret_value` 全掩码 `••••••••` 与末尾保留/掩码预览，不直接裸回明文）；
   - `POST /vault/credentials/{id}/reveal`：用户手动点击「查看密码」时显式按需解密返回一次（写审计 `vault_revealed`，不进任何模型上下文）；
   - `POST /vault/credentials`：手动新增，或提交某个 `credential_request_id`（支持用户在弹窗勾选是否立即 `enabled: true`，并可自动触发关联 `sandbox_task_id` 的续接/唤醒）；
   - `PATCH /vault/credentials/{id}`：修改名称、网址、账号、密码、备注或切换 `enabled` 启用/停用开关；
   - `DELETE /vault/credentials/{id}`：物理删除；
   - `GET /vault/requests/pending` & `POST /vault/requests/{request_id}/cancel`：待处理填写弹窗状态查询与用户点取消（取消后通知主脑或标停关联沙盒任务）。

### 1.2 前端弹窗与密码本页面（桌面端 + 手机端 + 管理面板）

> 契约规范必须先登记到 [docs/contracts/three-repo/](docs/contracts/three-repo/)（如推送事件 `credential_request` 与 REST 负载）。

1. **Web 管理面板（`Emerald-presence/admin/static/`）**：
   - 新增「密码保险箱」管理页面（或在控制中心/设置导航加明确入口）：展示全部凭据表格（类型标签、名称、网址、账号、备注、启用开关、编辑/查看密码/删除），顶部可「+ 新增凭证」，以及展示当前「待填写弹窗请求」横幅方便浏览器直填。
2. **桌面端（`Emerald-client`）**：
   - 参考 [ws.ts](..\Emerald-client\src\shared\api\ws.ts) 与 [AppRoot.tsx](..\Emerald-client\src\features\app\AppRoot.tsx) 中 `video_call_invite` / `dream_invite` 模式，监听 WS 事件 `credential_request`：弹出高优先填写窗口，**自动预填好角色带过来的 `url`、`label`、`username`、`notes`、`kind`**；用户输入秘密后点「保存并启用」直调 `POST /vault/credentials`，点「拒绝/取消」调 `/vault/requests/{id}/cancel`。
   - 桌面端设置/主菜单提供独立「密码保险箱」入口窗口，支持列表查看（默认掩码+小眼睛按需显示）、手动新增、修改、删除、启用开关。
3. **手机端（`Emerald-mobile`）**：
   - 在 [chat_api.dart](..\Emerald-mobile\lib\services\api\chat_api.dart) / [mobile_realtime_controller.dart](..\Emerald-mobile\lib\controllers\mobile_realtime_controller.dart) 及 `channels/mobile.py`（持久化队列事件 + 实时 socket 推送）接收 `credential_request`（带去重与过期判断）：应用在前台时立即弹出填写对话框并预填 `url`/`label`/`username`/`notes`；若打开时已在队列中则显示待填卡片提示。
   - 在手机端设置页新增「密码保险箱」原生页面：同样支持掩码查看、新增、编辑、删除、开关授权，并在弹窗或输入页对密钥输入框禁用系统输入法明文联想/截屏敏感标记（Android `FLAG_SECURE` / `obscureText` 可选切换）。

---

## 2. 模块二：主↔子代理交流升级 + 主脑轻规划补强

1. **工具直出（`loop_direct=True`）**：
   - 将 [core/tools/files_agents_definitions.py](core/tools/files_agents_definitions.py) 中的 `start_sandbox_task`、`get_sandbox_task`、`cancel_sandbox_task` 以及本单新增 `reply_sandbox_task`、`list_vault_credentials`、`request_credential_input` 设为 `loop_direct=True`；全部保留 `is_enabled` 闸门（未开启云沙盒时只隐藏沙盒工具；密码库在未禁用时即可备查或按开关控制），免去 `load_tools_info` 多余轮次。
2. **实时对话「沙盒任务轻量状态条」**：
   - 在 [core/agent_runtime/sandbox_tasks.py](core/agent_runtime/sandbox_tasks.py) 实现 `format_live_status_hint(uid, char_id)`：只读注入 1–4 行紧凑提示，覆盖 `running`、`waiting_input`（附子代理追问问题摘要）以及**已完成/失败但尚未转述（`reported_at is None`）**的任务；无任务返回空串。
   - 在 `get_sandbox_task` 读取或 Autonomy `sandbox_task_completed` 成功投递后打标 `reported_at`，防止重复刷屏；以独立 `_layer="sandbox_status"` 与 `_drop_priority` 挂入 [core/prompt_signal_layers.py](core/prompt_signal_layers.py)（控制在 ≤530 行内）。
3. **`waiting_input` 原地挂起 + `reply_sandbox_task` 双向追问与喂密**：
   - 在 [core/agent_runtime/sandbox_contracts.py](core/agent_runtime/sandbox_contracts.py) 的 `SANDBOX_TASK_STATUSES` 加入 `waiting_input`（非终态）；[core/agent_runtime/sandbox_worker.py](core/agent_runtime/sandbox_worker.py) 新增内部工具 `sandbox_ask_supervisor(question, need_credential=False, credential_hint=None)`。
   - 子代理调用该工具时：冻结保存当前 `session_id`、脱敏 `messages` 与已消耗步数并退出本轮循环，**不销毁容器**（仍受 Worker `idle_destroy_s` 与 `task_ttl_s` 兜底）；主端收到唤醒通知（实时状态条 + Autonomy 信号）后，可用自然口吻问主人、或直接调 `request_credential_input` 弹窗收密。
   - 主端调用 `reply_sandbox_task(task_id, reply_text="", credential_ids=[])`（或在用户提交对应 `credential_request_id` 后支持自动/显式续接）：校验任务处于 `waiting_input` 且原容器仍有效后，带着补充答复与新注入的 `$PK_CRED_*` 句柄原地恢复沙盒循环；若容器已因闲置过期回收（`sandbox_session_not_found`），诚实落入 `failed`/`outcome_unknown` 提醒主脑重派。
4. **主脑派单提示优化**：
   - 更新 `start_sandbox_task` 工具说明：派单前从对话与记忆里提炼清晰上下文、期望产物路径及已启用的 `credential_ids` 句柄，不要只甩一句含糊需求给子代理。

---

## 3. 模块三：管理面板「子代理模型路由」首屏直接可视化

- **现状核对**：`138119b` 已把 `sandbox_worker` 接入后端 `/model-presets` 与前端 `Routing Profiles` 编辑弹窗的 18 项分类下拉里（[model-routing.html](admin/static/pages/model-routing.html#L70)、[settings-llm-routing.js](admin/static/js/settings-llm-routing.js#L4)、[settings-llm-modals.js](admin/static/js/settings-llm-modals.js#L246)），但因为藏在弹窗长列表深处，主界面一眼看不到也无法快捷修改。
- **可视化补充改动**：
  - 在 [admin/static/pages/model-routing.html](admin/static/pages/model-routing.html)（「文本模型」区域内、紧邻 `Thinking` 卡片或 `当前生效路由方案` 下方）新增一张独立的 **「云沙盒子代理模型路由（`sandbox_worker`）」可视化卡片**；
  - 展示当前实际生效模型详情（当前激活全局 Profile 名、命中的 Preset 与真实 `model` 名、是 `单独指定` 还是 `回退 default_preset / chat`、单步 `120s`/总墙钟 `900s` 预算、以及是否启用了原生 Tool Calling 的提醒）；
  - 卡片上直接放置 **主 Preset 下拉 + 兜底 Preset 下拉 + 「保存」/「恢复跟随默认」按钮**（读写当前 `active_routing` profile 的 `sandbox_worker` 字段与 `fallback`，与 Profile 弹窗保持唯一真相源双向同步），并补齐 [admin/static/i18n.js](admin/static/i18n.js) 中英文词条。

---

## 4. 整单验收标准

1. **安全红线测试**：单元测试覆盖「Vault 加密持久化、未配置主密钥 fail-closed、模型调用 `list_vault_credentials` 零明文输出、启用/停用权限隔离、沙盒 stdout/stderr/文件打印真实凭据时被动态 `[REDACTED]` 剥除、审计无明文」。
2. **三端弹窗与自助管理**：Web 管理面、`Emerald-client`、`Emerald-mobile` 均可新增/修改/删除/启停凭据；角色调 `request_credential_input` 时桌面/手机均能弹出预填好 `url`/`label`/`username`/`notes` 的填写窗，保存后关联沙盒可消费该 `credential_id`。
3. **主从交互与路由可视化**：`loop_direct` 直出生效；实时聊天可见轻量状态条且不重复刷屏；`waiting_input` → 弹窗补密/问用户 → `reply_sandbox_task` 原地续接全链路测试通过；管理面「模型路由」页首屏即可见并独立修改 `sandbox_worker` 主/备模型。
4. **全门禁回归全绿**：`test_ar02_dependency_directions.py`（检查新增代码未突破各层行数上限）、`test_tool_registration_contract.py`、`test_tool_schema_portable.py`、`test_no_hardcoded_character.py`、`test_r3_scope_lint.py`、`test_sandbox_*.py`、`test_sec_auth2_scopes.py` 及新增 Vault 与客户端契约测试全部 PASS。
