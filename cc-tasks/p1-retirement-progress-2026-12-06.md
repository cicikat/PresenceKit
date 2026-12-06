# ABCD PostClosure P1 施工记录

## 基线与边界

- 开始前 fetch：HEAD 与 origin/main 均为 `1f90e73913f3a61b90be63996ebd1dea6d060180`。
- 生产程序 SHA：工单给定 `ab83dd8cb6da1822b46e2f03d86627dd945cf5b6`；尚未重新核验服务器。
- 工作区原有四个工单删除和本次输入工单未跟踪，保留，不纳入功能提交。
- 生产 migration apply、物理删除、批量改写和部署均未执行。

## P1-A：Typed Recall

- 根因：多来源裸 ID 共用 event hydration；Q6 另行追加正文。
- 新链路：七通道按 `(source_type, source_id)` RRF → 各来源所有者重新读取和可见性校验 → 一个排序与字符预算 → 现有 Prompt Assembly。
- event 由 event_query 读取；fact 由 Unified Facts 按任务重新裁决；episode 由 Episodic 检查状态、有效期、scope 和所有 source_event_ids。
- 同名 ID 不再串读；dossier overlap 只按 event 命名空间抑制；来源故障只丢该来源。
- 删除 Q6 额外正文追加，统一层接管 episode 正文，保留有消费者的底座。
- 检索 trace 只含 typed refs；最终 Assembly 在预算/消融后仅报告仍在 Prompt 中的完整证据行。
- 脱敏合成示例：同一 source_id 对应 event/fact/episode 三项，正文分别来自 Event Store、Unified Facts、Episodic；tombstone 后仅无该来源依赖的 fact 保留。
- 回归证明：用 HEAD 旧 hydration 替换运行时函数，新增同名 ID 用例在正文断言失败（1 failed），不是 fixture/收集失败。
- Windows / Python 3.12：`pytest -q tests/test_p1_typed_recall.py tests/test_abcd_closure.py tests/test_session_working_memory_b01.py tests/test_memory_abcd_b02.py tests/test_memory_abcd_b06.py`，首次扩展 93 passed / 2 failed（测试仍检查旧独立 episode 层），保留原有正文保留/抑制断言并改验统一层后 115 passed。新增最终 Assembly trace 用例另行验证。
- 未完成验收：完整 Python 3.10/3.12 CI、最终全量、浏览器/真实客户端、生产 scope 迁移，均不以本地定向验证代替。

## 待续阶段

P1-B、P1-C、P1-D、P1-E0/E1 尚未完成；生产 E2/E3 受工单迁移授权和回滚窗口门槛约束，不能提前声称旧 scope 已退役。
