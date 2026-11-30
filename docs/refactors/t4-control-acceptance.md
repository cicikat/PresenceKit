# T4-CONTROL 独立验收包（2026-11-30）

状态：自动化审查与补测交付，整体 **partial / not_verified**。下文保留 T4-CONTROL 当时证据；后续 #52/#53 已合并，当前用户已另行授权 T5-A，见 [备份与迁移准备](../authored-root-migration.md#t5-a-2026-11-30-施工与阻塞)。原生桌面双在线、真实 provider、完整生命周期仍 partial。无生产部署、正式发布或真实数据迁移；历史 CI 不移作本次 SHA 的证据。

## 1. 实际修改与基线

开工 fetch 后三仓 HEAD 与 origin/main 一致：

| 仓库 | 完整源码 SHA | 工作区 |
|---|---|---|
| backend | `828fd89b2ed636aa2d27c757d27b39507fc50bc3` | 用户工单未跟踪；施工期间出现其他工单删除，均不纳入提交 |
| desktop | `b948a42afed11f1a0e45061f3082fbff77613f04` | clean，本单无修改 |
| mobile | `7387ee1da56fb073f97d4b06a1e9095853db99f9` | 五个平台插件生成文件已有修改，保留不动 |

检查当前 main 的直接提交和 merge 历史，并核对 `branch -r --no-merged origin/main`，三仓无已获取的未合并远端分支；未以本地文件推断线上状态。VPS 实际 SHA **NOT RUN**：本单未连接生产环境，不能挪用先前 T4 部署证据。

修改：现有 control/recovery/session cutover/tool loop 测试、手机现有 recovery/upload 测试、主工单及迁移状态文档。没有删除文件、旧入口或修改生产实现；没有发现需要定点修复的已复现产品错误。T3 报告顶部 T3.2 open 改为 C1–C5 已交付，历史检查点保留。

## 2. 唯一所有者、实际调用与 ID 边界

| 身份 | 正式含义与转换 |
|---|---|
| Session grant | HTTP 入口由 Bearer label 校验；冻结 owner/char/reality，不能由 UA、body 或 active 角色代替 |
| credential hash | `conversation_control.credential_id` 哈希 token label；隔离原 request 查询/停止，不是 Session ID 或 token 原文 |
| request_id | 客户端请求关联及 receipt 幂等键；admit 按 scope + credential + request_id 分配 execution_id |
| execution_id | 控制库唯一执行身份；同 owner/char/reality 的另一合法 Session 可精确停止 |
| turn_id | critical commit 后的 canonical 轮次；停止记录另用 stopped ID，只用于展示，不成为学习完成事件 |
| WS msg_id | 流开始时分配的传输关联；canonical 消息关联同一流，不代替 turn_id |
| deletion_id | archive-first 删除快照身份；恢复读旧归档，不运行模型/工具/通知 |
| operation_id | 每次删除/恢复的幂等操作；恢复后再次删除需新操作号，旧重试不能重新隐藏 |
| revision | 独立控制库 mutation 游标；不移动 mobile seq、ACK 或 history_index |

实际入口：`admin/routers/conversation.py` → `conversation_control` / `conversation_execution` / `conversation_recovery`。手机 session_request 的 shield executor 与桌面持久 owner-turn receipt executor 均接现有 execution；取消 HTTP waiter 不等于停止执行。停止通过真实 task 传播至 prepare、普通/流式生成和 tool runner。已执行外部工具不回滚，上游停算/计费没有立即终止保证。

控制 SQLite 已在 `core/data_registry.py` 注册 canonical/reality/per_char_user。按单运行实例拥有私有目录的合同工作；不同 boot 的非终态标 interrupted，不续跑。没有声称支持两个后端同时共享目录。

桌面控制消费者走 `shared/api/conversation.ts` → `invokeGated` → allowlisted `conversation_request` Rust IPC/session/no-proxy。手机仅停止/删除和状态重读；没有恢复 UI/API。恢复由正式 `chat.recovery` scope 保护，显式 scopes 不自动升级；admin 权限仍按既有规则处理，403 不换 scope 重试。

语音合同：后端回执是 TTL 内的一次性 owner/char/domain/world/channel 凭据，不含 grant ID。手机持久 outbox 还包含 origin 隔离，原 request_id、正文与 receipt 一起保存。同角色显式重新绑定允许恢复未发送队列；角色/连接不匹配不能派发，unknown/已执行请求不能因重绑自动重放。回执过期时已有消费入口忽略语音元信息，正文继续保留；本单没有重写队列或变更 payload digest。

## 3. 验收矩阵与测试证据

全部本地后端测试使用 Python 3.12.13、公共 fixture、函数级 sandbox；模型/STT/设备边界为合成，不使用生产记录。

| 验收项 | 当前证据 |
|---|---|
| 先 stop 后 POST；lookup/admit 竞态；断开 waiter 后 stop | 复用 `test_conversation_control.py` 真实执行/挂载路由回归 |
| 重复 stop 与清理 | 新用例用 Event 卡住 finally，stop_requested 时没有 stopped 展示记录，释放后才 stopped |
| committing/completed 不回退 | 新用例在 committing 阻塞 delivery，真实 stop 不取消任务，最终仍 completed |
| prepare 两个子任务、流式/非流式取消 | 原 owner pipeline 用例扩展 prepare/generation × desktop/mobile，检查两子任务清理、锁释放和短期记忆为空 |
| 工具循环取消 | 真实 `Pipeline.tools.run` 接 execution，取消模型边界后退出，不进入 fallback/收尾生成 |
| owner/char/credential/Session/token | 新挂载 API 六类拒绝用例，断言原执行保持 queued；跨端 execution 与 request 隔离沿用原测试 |
| 删除→恢复→再删、相同文字的其他轮次 | 新操作号用例与原精确 ID/CAS 用例；旧操作重试不重新删除 |
| stopped 恢复不学习；失败仍隐藏；重启 interrupted | 复用 recovery/control 的真实独立进程、持久存储与归档故障注入 |
| 无正文 control hint；final-only；ACK 不受影响 | 复用 mobile realtime、conversation control 与两端状态消费者测试 |
| 已入持久队列的语音 A→B→A | 手机新增实际 Controller + 持久 Store 回归，B 不可见/不发送，回 A 使用新 grant、原 request_id/receipt，仅执行一次 |
| 同角色新 grant 回执与跨 scope 拒绝 | 后端新增 cutover 用例：拒绝其他 owner/char/channel 后合法消费者仍能一次性消费 |

故障注入：临时撤销 `_CANCEL_SENT` 防重复取消守卫，新清理用例真实失败于 `closed == [True]`（实际为空）；已恢复守卫。没有放宽断言、跳过或加入白名单。

实际命令（仓库根执行；手机/桌面命令在各自根执行）：

```text
python -m pytest tests/test_conversation_control.py tests/test_conversation_recovery.py tests/test_desktop_chat_receipts.py tests/test_mobile_realtime.py tests/test_session_scope_cutover.py tests/test_llm_force_stream.py tests/test_llm_protocol_responses.py tests/test_tool_loop.py tests/test_ar02_dependency_directions.py -q
python -m pytest tests/test_conversation_control.py tests/test_tool_loop.py -q
python -m pytest tests/test_protocol_fixtures.py tests/test_activity_contract.py tests/test_conversation_control.py -q
npm test -- src/shared/api/conversation.test.ts src/shared/api/voiceScope.test.ts src/shared/api/sessionScope.test.ts src/windows/chat/chatRequests.test.ts src/windows/chat/chatReconciliation.test.ts src/windows/chat/chatReceiptPolling.test.ts
npm test -- tests/protocol-fixtures.test.ts
flutter test test/conversation_control_test.dart test/chat_recovery_upload_test.dart test/mobile_outbox_deadline_test.dart test/chat_interaction_regression_test.dart test/voice_input_controller_test.dart test/mobile_realtime_test.dart
flutter test test/protocol_fixtures_test.dart
```

结果依次：523 passed（最后 prepare/tool-loop 扩展前）、106 passed（最后扩展后的受影响组）、132 passed、45 passed、4 passed、104 passed、5 passed。组之间有重叠，不累加成独立样本。静态差异及换行检查通过；无产品构建变化，未重跑安装包构建。基线另有后端 114 passed、桌面 10 passed、手机 96 passed，不冒充新增用例结果。

手机补测 [PR #27](https://github.com/cicikat/PresenceKit-mobile/pull/27) 已 MERGED：功能提交 `1c386e1`，merge `b3107bdaf9a5c3411e72c81559afc0214fa2e96a`；新提交 CI 在交付收尾跟进。第一次误在 backend 根运行 flutter 提示缺 pubspec，改到手机根后执行成功；它是命令目录错误，不计为业务失败或 PASS。

合并后核验：backend [PR #52](https://github.com/cicikat/PresenceKit/pull/52) 已 MERGED，远端 main 包含 `b8fdd2dacbc7b07bc97d325490ab2dd486c9e7da`；[Tests](https://github.com/cicikat/PresenceKit/actions/runs/46399144530) 双 Python 各 9047 passed / 71 skipped / 13 subtests，Architecture、Browser 全部 success，[Offline](https://github.com/cicikat/PresenceKit/actions/runs/46399144295) success。手机上述 merge 的 [CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/46398925333) Flutter / finance-native success，[模拟器合同](https://github.com/cicikat/PresenceKit-mobile/actions/runs/46398925477) success；后者不等于实体手机。

精确组合 backend `b8fdd2dacbc7b07bc97d325490ab2dd486c9e7da` / desktop `b948a42afed11f1a0e45061f3082fbff77613f04` / mobile `b3107bdaf9a5c3411e72c81559afc0214fa2e96a` 的 [正式三仓合同](https://github.com/cicikat/PresenceKit/actions/runs/46399198714) success。本地换行守卫另 1 passed。CLI 曾因网络 EOF 无法查询，后由 GitHub 连接器核对当前 run jobs 的真实终态，没有据此误报失败。

开工 backend main [CI](https://github.com/cicikat/PresenceKit/actions/runs/46330914990)、desktop [CI](https://github.com/cicikat/PresenceKit-desktop/actions/runs/46299011057)、mobile [CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/46335912867) success。它们仅证明表中基线，不是本单新提交结果。conversation delivery 里的 14 failed 是历史 SHA 快照，保留原始证据，当前检查另记。

## 4. 架构检查与保留路径

- 新增 facade/adapter/bridge/wrapper：否。
- 新增 fallback：否。
- 新增静默降级：否。
- 新增白名单例外：否。
- 保留双份业务逻辑：本单未新增；两种 receipt adapter 仍有真实调用，其职责不与执行仲裁混同。
- 未迁移调用者：本单不迁移消费者；现有桌面/手机正式入口继续有效。

删除候选仅记录：T8 在消费者与持久 receipt 合同迁移完成后审计双 executor adapter、旧无 turn_id 文本去重；T7 先完成旧归档升级再决定删除 recovery 使用的 event_log/short_term 私有 reader/parser。现有 Rust HTTP bridge、SDK stream close 与离线恢复不按名称删除。

无配置、默认值、effective state、权限或产品行为变更，故无新增设置开关、Admin 静态资源版本或客户端发布构建。新增断言进入现有测试文件，由现有 CI 收集，没有另起门禁。

## 5. 未完成项

- 最初 keyguard showing=true，随后用户明确回复已解锁并要求继续；本次实体补验见下一节，不能继续把锁屏当作未测原因。
- 原生桌面窗口 + 实体手机同时在线的完整双端组合仍 **NOT RUN**；本轮另一端是正式 desktop scoped HTTP。旧日页面、弱网离线、杀进程重启、前后台、Session 过期、共享 poll/ACK 和迟到 HTTP/WS/history/stream-start 的完整实体组合 **NOT RUN**，未挪用此前 T4.1 的局部通过证据。
- 真实 provider stream/非流式/工具停止与计费效果 **NOT RUN**；合成模型的取消传播不代表上游计费验收。
- 本单无 UI 产品改动，未重做浏览器验收；既有浏览器证据仅属历史。三仓固定 protocol fixtures 的新 SHA 组合、独立审查与生产实际 SHA 未验收，overall 保持 partial。
- T5–T9 的新增约束已记入现有 inventory 计划，本单不执行资产 apply、Event Store 正式切换、删除旧归档解析或清理其他工单。

## 6. 用户解锁后的实体手机补验

独立公共 fixture 运行 backend `b8fdd2dacbc7b07bc97d325490ab2dd486c9e7da` 与 mobile `b3107bdaf9a5c3411e72c81559afc0214fa2e96a` 的 archive。手机为 PJF110 / Android 14；隔离包 `com.presencekit.mobile.dev.t4control`，只覆盖 dev applicationIdSuffix、integration_test SDK 依赖和外部 harness，未改正式运行文件。隔离后端/数据目录、LLM HTTP 等待边界及 scoped mobile/desktop fixture 凭据均独立于生产，未用 admin 凭据替代恢复权限。

`flutter test --no-pub integration_test/stop_device_test.dart -d <physical-device> --flavor dev`：**1 passed，32s**。手机真实输入/发送，模型 HTTP 边界已进入等待后，点击可见停止按钮；后端 execution 为 stopped。另一客户端以 desktop Session 发起 `/desktop/chat`，手机发现并点击停止，原桌面 HTTP 也返回 stopped。此证明实体 UI + HTTP/session/真实 executor 取消，不代表真实 provider 停算/计费。

`flutter test --no-pub integration_test/control_device_test.dart -d <physical-device> --flavor dev`：**1 passed，50s**。手机长按唯一可见合成答案、菜单与二次确认、精确删除，desktop `chat.recovery` Session HTTP 恢复后手机自动重读显示；再次长按删除得到新的 deletion_id；A→B→A 后仍隐藏。停止 runner 之后另直接查询隔离控制库与事件库：2 条 stopped，正式 events 中对应 turn_id 为 0 条。

失败记录保留：早期把停止叠在末尾的 runner 在发送按钮定位处失败，不能把其整轮计 PASS；另有 Finder API 编译错误、键盘/懒加载/可见列表定位错误，以及临时 harness 复用旧 restore operation_id 导致的正确 409 `operation_payload_conflict`。最终使用唯一可见合成答案和独立恢复操作号，原删除/恢复/再删/角色隔离断言保留；没有修改产品或降低断言。两组独立 runner 最终成功，不抹掉此前失败。

构建与安装均为独立 debug 包，无正式 APK/桌面发布或生产部署。Flutter 依赖在线 TLS 失败后使用缓存 `pub get --offline`；OEM 安装扫描与安装确认正常完成，没有关闭系统安全机制。脱敏日志、截屏、源码 SHA manifest 和 harness 保留于本机任务临时目录，不提交原始 Session、凭据或本机绝对路径。测试 fixture 的 author_note 警告、未配置 relay 警告按合成环境边界记录，不当生产故障修复。
