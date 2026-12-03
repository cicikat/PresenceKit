# 三仓拆分收口与耦合清理工单

日期：2026-12-03。状态：施工中；逐项完成、验证后勾选。仅重构与清理，不部署、不发布。

## 基线与准备

- [x] 三仓先执行 `git pull --ff-only`，保留已有未跟踪工单。
- [x] 核对基线：后端 `a5a8391`、桌面 `489e341`、手机 `278a867`。
- [x] 读取三仓工程规则及测试、环境约束。

## 后端

- [x] B1 删除 fixation 三处无用循环导入。
- [x] B2 拆出 episodic 时间/闭合辅助与 persona 解析辅助，降低文件体积。
- [x] B3 主链路切换 PromptContext；尾段消息、ablation、完整性和预算统计退出门面。
- [x] B4 Prompt 新模块全部纳入禁止反向依赖门禁，补防回归验证。
- [x] B5 运行相关行为测试、结构和换行检查，提交、push、合并并核对远端：backend PR #107（`afa0006`）、PR #108（`5c176eb`）。

## 桌面

- [x] D1 ChatPanel 收口至不超过 450 行；提取回执/回复恢复、附件、TTS 与布局协调。
- [x] D2 跨窗口复用迁入 shared/features，清空跨窗口白名单；门禁禁止回退。
- [ ] D3 相关测试、TypeScript、构建及浏览器交互验收，记录实际结果（结构/TS/Vitest/构建/Rust 单测及 CI 已绿，纯浏览器缺少 Tauri IPC，完整聊天正文/拖拽/语音交互未完成）。
- [x] D4 独立提交、push、合并并核对远端：desktop PR #28（`c0b66a9`）、#29（`656bf7d`）、#30（`f3d0754`）、#31（`81c65a4`）。

## 手机

- [x] M1 ChatController 用独立协作者和显式状态拆分同步、Outbox、媒体/产物加载。
- [x] M2 app_shell 提取领域控制与生命周期协调，不使用 part/part of。
- [x] M3 MainActivity、通知服务、无障碍服务按职责拆分；无障碍类去除旧角色名并核对系统组件兼容。
- [x] M4 移除 8 处 Widget 直连 BackendClient；capability_sheet 收口到通用上限以内。
- [ ] M5 收紧结构门禁，运行 Windows flutter analyze/test 和 Gradle 单测并处理相关失败（Flutter 524 项、CI `ci`/`android-instrumented` 已绿；Windows 离线 Gradle 10 类 73 项通过，仅 `FcmPushTest` 在 Windows JBR 21 teardown 复现 `StackTraceElement$HashedModules` 崩溃）。
- [x] M6 独立提交、push、合并并核对远端：mobile PR #30（`9b1e227`）、#31（`11101bf`）。

## 用户追加：VPS 同步与 SSH 授权

- [x] 使用既有密钥以 pkadmin 登录，添加用户指定公钥；精确匹配仅一条，授权文件权限 600、属主 pkadmin。不在版本库保存真实公钥或凭据。
- [ ] 后端合并后，用 GitHub 已合并提交构建程序包并复用正式 program-only 更新器同步 VPS；核对程序清单、私有状态摘要与服务健康（前段已同步 `afa0006`、892 程序文件校验一致、私有状态摘要未变、4 个健康接口通过；后续 PR #108 `5c176eb` 仅补 `12_turn_context` authority 登记，本续接会话本地无 SSH 私钥，尚未再次同步至 `5c176eb`）。

## 收尾

- [x] 核对三个仓库最终 SHA、CI 与未完成的设备/可视验收，不能用编译替代验收。
- [x] 清理本任务临时目录及产物，保留其他任务文件。

## 删除候选及边界

本次已授权：死导入、迁走后的旧实现、跨窗口/Widget 网络白名单随依赖一起删除。
其他历史模块、旧工单及无关角色命名清理只列候选，不扩展执行。

## 验证记录

### 后端验证

- Python 3.12：固化、时间/闭合、梦境隔离、Prompt 消融/裁剪/泄漏、用户正文、引用回复、依赖和换行定向套件 568 项通过。
- 主链路用户事实测试改用真实组装入口，预算告警改为真实日志/裁剪结果断言；新 Prompt 模块均做反向依赖注入验证。
- 最后补跑语言/资产/预算相关 97 项、记忆相关 53 项通过。新增子模块继续纳入现有梦境隔离扫描。
- pytest 公共配置跟随进程临时目录，避免生成仓库 `.tmp`。

### 桌面验证

- TypeScript 与结构门禁通过；57 个相关 Vitest 文件、376 项测试通过；Vite 生产构建通过。
- 原 42 条窗口白名单全部删除；另迁出 shared 对 Room/Dream 私有模块的倒挂依赖，门禁同时禁止 shared 引用 windows。
- 浏览器已打开本地页面并目检：停在原生连接配置检查界面。纯浏览器缺少 Tauri IPC，聊天正文、拖拽和语音真实交互验收未完成；编译与单元测试不替代该验收。

### 手机验证

- Windows 隔离副本运行 `flutter analyze --no-pub`：No issues found。
- Windows `flutter test --no-pub`：全量 524 项通过，未用 skip/xfail 回避失败。
- 修复上轮 API 拆分后静态方法未限定所属类型的编译错误；原有匿名工具回执按服务器时钟保序；拆分后的 UI 异步入口先检查 mounted 再取 context。
- 现有回归曾分别捕获排序错误与卸载后的异步 context 访问，修复后保留原业务断言并复跑通过。
- Android Kotlin/Java 编译通过；通知投递与前台通知幂等两项 Robolectric 测试通过。整批 JVM 单测继续核对，不能用编译成功替代。
- Gradle 全量尝试在 `FcmPushTest` 业务断言通过后的 class teardown 遭遇 `StackOverflowError`，随后 JBR 报 `StackTraceElement$HashedModules` 初始化失败并停滞。逐类隔离复现；额外重试还遇到 Google Maven TLS/离线缓存解析失败。未改为跳过、未声称全量 JVM 绿灯。
- 实现使用 `CompanionAccessibilityService`。Android 已保存的服务组件名继续由独立兼容薄类承接，Manifest 与启用状态检查保持同一组件身份，避免升级丢失既有无障碍授权；未操作真实手机。

### 续接收口验证（2026-12-03 13:27–13:44）

- **后端**（`cicikat/PresenceKit` PR [#108](https://github.com/cicikat/PresenceKit/pull/108) 已合并，main `5c176eb5ad749598f1883dd58e6a9a992ae46c4b`）：
  - 提交并合并 `core/memory/authority.py` 登记 `"12_turn_context"`。
  - Windows Python 3.12.13：`tests/test_state_composer_shadow.py`、`tests/test_ar02_dependency_directions.py`、`tests/test_line_endings.py` 322 passed；`pytest -m smoke -q` 574 passed（8898 deselected）。
  - GitHub CI `offline-evals`（`47043452670`）通过；`Tests`（`47043452798`）中 `browser`、`architecture` 通过，`full-pytest (3.10)` 与 `full-pytest (3.12)` 的 pytest 用例全部通过，仅 `Classify skipped regression coverage` 因 `full-pytest` 环境未安装 `acorn` 触发 `test_admin_architecture_gate` 跳过而红灯（该门禁已在 `browser`/`architecture` job 执行并通过）。
- **桌面**（`cicikat/PresenceKit-desktop` PR [#31](https://github.com/cicikat/PresenceKit-desktop/pull/31) 已合并，main `81c65a48afcff0260182cdee43af5ea1b7d79a1d`）：
  - 修复 `src-tauri/src/avatar_file_tests.rs` 对 `crate::commands::chat::{ChatAttachment, read_chat_attachment}` 的导入，并将 `ChatAttachment` 字段调整为 `pub(crate)`。
  - Windows `cargo test --locked --lib` 117 passed、0 failed、4 ignored（交互/硬件/视觉 smoke）；`npm.cmd run check:structure` 与 `npx.cmd tsc --noEmit` 通过。
  - GitHub CI `ci`（`47043463907`）全部通过：`rust (macos-15)`、`frontend`、`rust (windows-latest)`（含 `Device file tests` 与 `Real Chromium preview acceptance`）。
  - 真实 Tauri 窗口下的完整聊天正文、拖拽与语音交互仍未完成（纯浏览器缺少 Tauri IPC）。
- **手机**（`cicikat/PresenceKit-mobile` PR [#31](https://github.com/cicikat/PresenceKit-mobile/pull/31) 已合并，main `11101bf3c5f7bf21027f84e276e12d4b85943e21`）：
  - 将 `NativeCapabilitiesInstrumentedTest` 入口修复提交（`f3ed2af`）建 PR 并合并。
  - GitHub CI `ci`（`47043476527`：`flutter`、`finance-native`）与 `android-instrumented`（`47043476521`：`emulator-contract`）全部通过。
  - Windows Android Studio JBR 21.0.10 离线运行除 `FcmPushTest` 外的全部 10 个 JVM 单测类（`AmbientSensorsTest`、`BackendSecurityPolicyTest`、`CredentialMigrationTest`、`FinanceTest`、`LifeRecordsTest`、`MobileDeliveryStateStoreTest`、`MobileNetworkObserverTest`、`MobileNotificationDeliveryTest`、`MobilePullRecoveryTest`、`SettingsChannelDeliveryTest`）共 73 项全部通过；单独运行 `FcmPushTest` 仍稳定复现 `NoClassDefFoundError: StackTraceElement$HashedModules`。未操作真实手机。
- **VPS 与清理**：
  - 前段已同步 `afa0006`；续接合并 PR #108（`5c176eb`）后本机未持有 SSH 私钥，未再次执行 VPS 同步。
  - 检查三仓工作区及 `.tmp`，未遗留本续接会话临时产物，保留既有其他任务文件。
