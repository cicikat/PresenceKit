# PresenceKit：拆分收口与 P0 漏洞修补工单

日期：2026-12-04  
主仓：`cicikat/PresenceKit`（`Emerald-presence` `main` `7a2c9bf`）  
关联仓：`PresenceKit-desktop`（`4323d0b`）、`PresenceKit-mobile`（`11101bf`）  
状态：后端修补与桌面门禁已实现；验证/交付证据见文末。手机 JVM 根因与双端真机验收仍 open。

---

## 0. 背景：上一轮问题核查结论

截至 `origin/main`（后端 `7a2c9bf`、桌面 `4323d0b`、手机 `11101bf`），此前指出的三仓旧债**绝大多数已由 PR #107–#112（后端）、PR #28–#32（桌面）、PR #30–#31（手机）补齐**：
- **后端旧 4 项**：`fixation_*` 死循环导入已删；`fixation_episodic` / `prompt_persona` 已拆减体积；`core/pipeline.py` 已切换 `PromptContext` 且 `prompt_builder.py` 缩至 263 行；`test_ar02` 已把 `core/prompt_*.py` 纳入 `target_files()`。同时 **P0-1 / P0-2 / P0-3 已全部合入 `origin/main`**。
- **桌面旧 2 项**：`ChatPanel.tsx` 已收口到 `<= 450` 行；`CROSS_WINDOW_WHITELIST` 42 条豁免已彻底清空，并禁止 `src/shared/` 反向引用 `src/windows/`。
- **手机旧 4 项**：`chat_controller.dart`（611 行）、`app_shell.dart`（630 行）、`MainActivity.kt`（109 行）、`MobileNotificationService.kt`（391 行）、`capability_sheet.dart` 均已拆到 `<= 650` 行；`_widgetBackendClientAllowlist` 已清空；无障碍服务已迁为 `CompanionAccessibilityService.kt`（403 行）。

本工单专门修复本轮审计新发现的**残留漏洞、门禁缺口与未闭环项**。

---

## 1. 后端修补项（`Emerald-presence`，独立 PR）

> 前置：如在本地分支操作，先执行 `git pull --ff-only` 将本地 `main` 从 `6deb960` 同步至 `origin/main`（`7a2c9bf`）。

### R1. 清理 `core/tool_runtime/` 与 `core/autonomy/policy.py` 残留耦合
1. **`core/tool_runtime/execution.py` L118 死导入**：
   - 删除第 118 行未使用的 `from core import user_relation`。
2. **`core/tool_runtime/policy.py` 残留技能特判收口**：
   - `_SIDE_EFFECT_TOOLS`（L37–67）仍硬编码 26 个具体工具名；核对这些工具在 `core/tools/*_definitions.py` 中的 `effect` / `dangerous` 元数据是否已全部显式声明，声明齐全后将其降为极简或清零，避免新增有副作用工具漏记；
   - `_is_tool_enabled()` / `execution_admission()` 中专设的 `requires_intiface_opt_in` + `intiface_opted_in()` 分支统一收口为通用 `is_enabled` / `admission_check` 声明钩子（由 `devices_definitions` / `hardware_tools` 注册时声明）；
   - 将 `policy.py` L130 的 `from core.mcp_client import normalize_domain_selector` 与 `core/autonomy/policy.py` L247 的 `from core.mcp_client import server_runtime` 改为通过抽象契约/注册端口读取（或把 `core.mcp_client` 契约化后明确其合法消费边界），防止技能层直接穿透进 MCP 客户端内部实现。

### R2. 补齐 `tests/test_ar02_dependency_directions.py` 门禁漏网模块与天花板
1. **收紧 PR #107 已拆分文件的天花板并补录新子模块**：
   - 收紧已有条目：`core/prompt_builder.py`（当前 263 行，ceiling 从 400 收紧至 `<= 280`）、`core/prompt_persona.py`（当前 466 行，ceiling 从 640 收紧至 `<= 480`）、`core/memory/fixation_episodic.py`（当前 551 行，ceiling 从 800 收紧至 `<= 570`）；
   - 补录 PR #107 新增文件：`core/prompt_finalization.py`（151 行，建议 `<= 200`）、`core/prompt_persona_assets.py`（191 行，建议 `<= 250`）、`core/memory/fixation_episode_resolution.py`（280 行，建议 `<= 320`）。
2. **补录 PR #111 新增模块的行数天花板与反向依赖守卫**：
   - 将 `core/proactive/state.py`（315 行）、`core/proactive/ledger.py`（248 行）、`core/proactive/overflow.py`（172 行）、`core/proactive/dnd.py`（62 行）、`core/memory/recall_recency.py`（253 行）、`core/autonomy_delivery.py`（119 行）纳入 `test_large_backend_modules_do_not_grow`（单文件 `<= 350~400` 行）；
   - 为 `core/autonomy/store.py`（634 行）与 `core/autonomy/signal_adapters.py`（621 行）设立“只减不增”天花板（`<= 634` / `<= 621`），防止 P0-2 刚拆完又膨胀；
   - 将 `core/proactive/*.py`、`core/memory/recall_recency.py`、`core/autonomy_delivery.py` 纳入 `target_files()` 与 `forbidden_targets()`（禁止反向导入 `admin`、`channels`、`core.pipeline`、`core.tool_dispatcher`；`proactive` / `recall_recency` 禁止反引 `core.scheduler` 与 `core.autonomy`）。
3. **补全 `test_ar02` 技能边界守卫**：
   - 核查并确认 `core/tool_runtime/*`（除 `registry.py`）与 `core/owner_chat/tool_loop*` 禁止导入 `core.user_relation`、`core.deployment_capabilities` 之外的域业务（如把 `core.mcp_client` 内部实现也纳入或通过 runtime port 隔离）。

### R3. 清理本地工作区遗留旧工单
- 检查本地 `cc-tasks/PresenceKit_后端三大模块拆分重构工单_2026-12-03.md`（其内容为已完成的 PR #104–#106 三大模块拆分）：确认无遗漏条目后移入 `docs/archive/` 或删除该未跟踪草稿，保持 `cc-tasks/` 仅保留现行待办工单。

---

## 2. 桌面与手机端补漏项（可选配套 PR / 验收闭环）

1. **桌面端 `Emerald-client`（`4323d0b`）**：
   - 核对 `scripts/check-structure.mjs` 注释声明的 `src/features/` 层次边界：若后续启用 `src/features/` 承载跨窗口组合，在脚本中补充显式规则（禁止 `src/shared/` 与 `src/windows/` 导入 `src/features/`，只允许 `src/features/` 单向组合 `src/shared/` / `src/windows/`）；
   - 抽空完成一次真实 Tauri 窗口下的完整聊天正文、拖拽上传与语音交互手工验收（此前仅在纯浏览器环境验证）。
2. **手机端 `Emerald-mobile`（`11101bf`）**：
   - 排查 `FcmPushTest` 在 Windows Android Studio JBR 21 teardown 复现 `StackTraceElement$HashedModules` / `StackOverflowError` 的根因（是 MockK/Robolectric 与 JBR 21 模块反射冲突还是测试 teardown 递归），确认在 JDK 17 或调整 Robolectric/Gradle JVM 参数下全量 `:app:testDevDebugUnitTest`（含 `FcmPushTest`）真实绿灯；
   - 补做一次真机交互回归验收（注意遵循 `AGENTS.md`，禁止卸载或 `pm clear` 正式包 `com.presencekit.mobile`）。

---

## 3. 验收命令（后端 PR 必跑）

```powershell
python -m pytest -q tests/test_ar02_dependency_directions.py tests/test_ar02_extension_boundaries.py tests/test_tool_runtime_policy_gates.py tests/test_tool_loop.py tests/test_autonomy.py tests/test_line_endings.py
python -m pytest -m smoke -q
```


## 4. 执行记录（2026-12-04）

- [x] 三仓 main 远端同步：后端 `7a2c9bf`、桌面 `4323d0b`、手机 `11101bf`；原有未跟踪草稿保留。
- [x] R1：删除 execution 死导入；补齐旧名单缺失的 14 项 effect；移除中央副作用名单及 Intiface 特判。Intiface 冻结、owner 与角色授权仍由域钩子及原权限门保持。
- [x] R1：新增无传输依赖的 MCP 契约（selector 校验、审计上下文、只读连接/工具名投影），由应用组合根绑定 runtime reader；autonomy policy/executor 不再导入 MCP 客户端。
- [x] R2：收紧三处旧上限并补录拆分子模块；新增 proactive/recall/delivery 依赖守卫与多语法故障注入覆盖；投递器通道读取迁入组合根。
- [x] R3：核对 PR #104/#105/#106 均为 MERGED，并核查拆分子模块及现有门禁；删除已完成的未跟踪旧三大模块草稿，不新增重复归档。
- [x] 后端工单必跑六文件（Python 3.12.13 / Windows，`-n 4`）：528 passed。
- [x] Smoke 最终验证（Python 3.12.13 / Windows，`pytest -m smoke -q -n 4`）：637 passed。
- [x] 补充 MCP、硬件与自主执行验证：130 passed；投递/撤权/视频通话补充组：73 passed。早期门禁失败暴露的 MCP audit_context 直连已修复；早期 Smoke 的测试绑定缺参已修复，最终结果以下方为准。
- [x] 桌面：禁止 shared/windows → features，并将旧梦境按钮/样式移入 shared；structure、TypeScript、生产构建通过，7 文件 24 项定向测试通过；6 种反向引用故障注入拒绝、合法组合及恢复通过。无跨端契约变化。
- [ ] 桌面真实 Tauri 完整正文、拖拽与语音手工验收：not-run；构建与纯逻辑测试不替代原生交互验收。
- [ ] 手机 JVM 排查：旧 JVM 诊断显示首个 StackOverflowError 位于 Robolectric ArrayMap ensureCapacity/putAll 链，FcmPushTest 本身无 MockK；未完成本轮 JDK 17 / JVM 参数 A-B 对照及全量 Android 单测绿灯，根因保持 open，不归因于 HashedModules 报错表象。
- [ ] 手机真机交互：本轮 `adb devices -l` 为空，not-run；未安装、卸载或清除正式包。

本轮不部署、不正式发布；双端设备验收仍是独立未闭环项。
