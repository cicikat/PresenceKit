# T4-CONTROL 独立验收包（2026-11-30）

状态：自动化审查与补测交付，整体 **partial / not_verified**。不启动 T5–T9 或 HINT；无生产部署、正式发布、真实数据迁移。主工单已完整附入 11-30 增补，当前用户指定 T4-CONTROL 优先于增补末尾的 T5-A 建议。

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

- 实体手机 ADB 可见，但 `dumpsys window policy` 显示 keyguard showing=true；锁屏阻断本次隔离 UI 操作，未绕过解锁。已询问用户解锁；未完成的项目仍 **NOT RUN**。
- 原生桌面 + 实体手机同时在线停止/删除/恢复/再次删除，旧日页面、弱网离线、杀进程重启、前后台、Session 过期、共享 poll/ACK 和迟到 HTTP/WS/history/stream-start 的完整实体组合 **NOT RUN**。既有独立自动测试不当作完整双端证明。
- 真实 provider stream/非流式/工具停止与计费效果 **NOT RUN**；合成模型的取消传播不代表上游计费验收。
- 本单无 UI 产品改动，未重做浏览器验收；既有浏览器证据仅属历史。三仓固定 protocol fixtures 的新 SHA 组合、独立审查与生产实际 SHA 未验收，overall 保持 partial。
- T5–T9 的新增约束已记入现有 inventory 计划，本单不执行资产 apply、Event Store 正式切换、删除旧归档解析或清理其他工单。
