# 持久目标与真实执行回执

Goal Loop 复用 self-wake 存储、锁、Pin 和既有 Scheduler；任务执行仍由现有工具、Agent Tasks 与 Sandbox Tasks 所有者承担。

## 完成与回执

有步骤的目标仅在全部步骤 done、每步有有效 `step_execution` 成功回执时完成。手动完成和 Scheduler 关闭共用同一校验；失败不取消有效 Pin。计划不能预置 done，重复 step_id 拒绝。

`wake_observation` 只记录唤醒观察，`delegation` 只记录派单绑定，两者不能充当执行证据。回执 ID 幂等；无效/缺失步骤、已完成步骤、无关任务和错误来源拒绝。成功步骤证据不因观察回执滚动淘汰。

无步骤目标必须提供创建之后的、同 scope 的真实写工具审计回执才能显式完成；空声明、发言、自唤醒和派单启动回执均拒绝。否则应先规划步骤。

## 工具与任务绑定

`manage_goal` 的身份、角色和会话来自 Invocation，不接受模型的 task_id。read/list 返回有界审计回执元数据；result 使用其中的 receipt_id 验证实际写工具结果。

委派顺序：调用已授权的 `start_agent_task` 或 `start_sandbox_task` → 从工具审计取得真实 receipt_id → `manage_goal(action=delegate, goal_id, step_id, receipt_id)`。绑定从真实回执取得 task_id，并通过 Task Manager 再验当前 owner/character。

任务完成消费者回读 Task Manager 状态，成功后以 `source=subagent` 和真实 task_id、step_id、产物元数据记账。任务只绑定一个目标步骤；旧任务迟到结果不能覆盖新一次委派。Scheduler 可在重启后补做持久化结果对账，不重复派单。

## 失败与恢复

实际工具/模型失败、子任务失败进入有限次数的指数退避；权限不足、撤权、配置关闭和等待确认进入阻塞，取消 Pin。未知副作用进入外部阻塞，普通 ready 操作不能解除，不自动重试。取消或阻塞的目标不接受迟到结果复活。

执行预算、尝试次数和可选 `deadline_at` 到期进入有限终态。恢复只读取既有持久目标和 Task Manager，不依赖进程内计划。

## 观测

`GET /observability/self-wakeups`（`state.read`）除原 Pin 计数外，提供有界 Goal 状态、步骤状态、task link 和回执类型/ID；不返回描述、总结、证据正文或用户标识。完整私有记录仍由当前 scope 的 manage_goal read 读取。
