# 通道投递审计复核与第一轮修复工单（2026-10-18）

## 定位结论

基于当前工作树源码核对，原审计链接的行号不作为当前定位依据。

| 项目 | 当前证据与结论 | 本轮处理 |
|---|---|---|
| 桌面 WS 单连接 | `channels/desktop_ws.py::handle_connection` 明确关闭旧连接；`docs/modules/channels/channels.md` 明确约定单连接 | 保留；多设备动作归属需要另立合同 |
| 手机单消费者 | `MobileChannel.ack` 删除共享队列前缀，没有设备游标 | 保留 poll/ack；多设备收件箱另行设计 |
| 手机写盘失败反馈 | `_write_to_queue` 吞异常，且忽略 `safe_write_json` 的布尔结果；后者实际以 `False` 报告大部分 I/O 失败 | 已确认缺陷，工单 A |
| fanout 结果失真 | `_fanout` 在发送前将通道记入 `sent_targets`，失败仍出现在 `TurnResult.fanout_targets`；现有 `fanout_failures` 可承载失败 | 已确认缺陷，工单 A |
| 旧 WS 消息竞态 | 接收循环未验证当前连接，`_handle_message` 更新共享 pong/ACK 状态 | 静态风险已确认，尚未复现；另立失败注入与修复工单 |
| 核心模块规模 | 行数不能证明缺陷 | 本轮不重构；跟随实际需求拆分 |
| 手机离线入队文档矛盾 | `docs/modules/channels/channels.md` 手机通道表与 TTL 段冲突；实际 `_fanout` 在 all/broadcast 且 mirror 开启时补入离线 mobile，仍受通道启用开关约束 | 工单 B 独立修正文档 |

## 工单 A：手机发送失败必须可由 turn sink 观察

范围：`channels/mobile.py`、`core/turn_sink.py` 与相关既有测试。

采用现有 `BaseChannel.send() -> None` 合同：正常返回表示发送步骤完成，持久化失败抛异常；由 sink 现有 `fanout_failures` 返回失败，`fanout_targets` 只保留正常完成的通道。这不代表手机已读取或展示，也不升级其他通道的交付保证。

- [x] 核对 `safe_write_json`、手机入队、sink 与结果消费者的实际实现。
- [x] 先注入 seq 文件/队列文件写入返回 False 及抛异常，确认当前实现无法向上层报告失败。
- [x] 两处发送关键写盘必须检查返回值；失败向调用方传播，失败后不发布 relay 信号。
- [x] sink 只在 send 正常完成后记录成功目标；单通道失败不阻断其他通道。
- [x] relay 调度异常不得把已持久化的消息标成落盘失败；保持后台网络发送与日志路径。
- [x] 覆盖行为入口、离线 durable fallback、旧队列保留、失败后恢复和 canonical ID。
- [x] 运行相关回归、差异和换行检查；完成后立即独立提交。

边界：不改 poll/ack 协议、队列格式、ID、seq 分配次序/允许空洞语义、记忆写入顺序、Dream 链路、通道开关或配置。无需新增持久状态、控制面或跨仓客户端变更。失败反馈复用返回结构和已有日志，不添加自动重试，避免重复副作用。本轮不改变既有队列损坏恢复及 poll/ack 自身写盘失败语义。

## 工单 B：校正手机离线入队说明

- [x] 更正文档 TTL 段，说明统一 sink 的 all/broadcast durable mirror 与原始 registry 活跃通道广播的区别。
- [x] 说明通道禁用/mirror 关闭的边界，以及单消费者队列的现状。
- [x] 记录工单 A 的发送结果合同；同步模块说明，并按实际实现修正 relay token 选填及未配置提醒描述。
- [x] 在 known-issues 登记尚未复现的 WS 竞态风险，保留单独验证边界。
- [x] 结构/链接/差异检查后独立提交。

仅文档与模块说明；无静态页面或跨端 wire schema 变化，无需浏览器或客户端构建验收。

## 后续候选（本轮不施工）

- WS 竞态：以旧连接残留 ACK/pong 的确定性失败注入为起点，明确连接所有权后单独修复。
- 多桌面/多手机：先确认消息同步、设备动作接收方、ACK 所有权与重放语义，再决定是否支持。
- 删除 brief 候选：核对并删除重复或过期的离线入队说明及其仅守护旧语义的测试；本轮只有经源码确认的说明更正，不删除功能或重构核心模块。

## 验收记录

工单 A：Python 3.12.13，相关 11 个测试文件共 **129 passed**。范围覆盖 mobile queue/ack、turn sink、relay、通道开关、inline display、mobile chat、char_id、协议 fixture/matrix、换行守卫与自主发言结果消费。

补丁前，18 个失败用例/断言确认了吞异常、忽略 False、成功目标误记与 relay 调度失败误报；补丁后通过。发送相关既有测试显式启用测试通道，复用 opt-in fixture；生产默认仍关闭，通道禁用回归仍单独验证。差异检查与忽略 CR 后的统计一致。

工单 A 提交：`678bd73`。工单 B：UTF-8/LF、代码块配对、新增相对链接、源码合同与差异检查通过；改动仅说明文字，未重复运行功能测试。上述均为隔离自动化验证，不代表真实手机、弱网或磁盘故障实机验收。
