# PK-21 §6 · 长任务和聊天轮分离

## 传输约定

- 对应客户端在带会话凭证的聊天、文件请求中加 `X-Presence-Tasks: 1`，保留原始请求 ID。未协商的老客户端不切换回信渠道。
- `start_sandbox_task`、`device_file_task_start` 和 `start_agent_task` 复用原执行器。当前账号和角色范围内按请求和工具去重；重复且内容冲突时拒绝，不补写。首次持久化回执后本轮直接答复，不由模型反复查进度。短查询保留原路径。
- `GET /v1/chat/tasks` 要求 chat 权限和有效同源 grant。按 owner + Reality + character 读取，先用 request_id 关联请求，首轮落库后绑定 turn_id。WebSocket 仅提示刷新，冷启动或断网恢复用同一份快照。任务按 task_id 更新，回信按 reply.msg_id 合并。隐藏原轮同时隐藏该任务。
- queued / running / waiting_user 不是失败。未知、执行中失联或超期一律不重新派单；未知状态无完成回信。仅未执行即过期或明确失败显示 failed。成功、取消或失败时和任务状态一起原子写入独立 reply；不是 GET 触发生成。客户端接收后 `POST /v1/chat/tasks/ack`（task_id、msg_id），重复确认不改变首次送达时间。已确认历史保留 30 天，未送达不随执行记录淘汰。
- 回信来自专属会话收件箱，不是主模型再写一遍，也不是跨渠道主动消息。云沙盒附脱敏摘要和已公开产物；工作区、设备返回可核验计数，只有明确的同角色、非私稿、非会话限定外链的聊天产物 ID 可以生成附件。不能把本机路径、工作区 ref、内部摘要或私稿当作聊天附件。一般同步慢工具没有无条件迁移。
- 验收：`python -m pytest -q tests/test_pk21_chat_tasks.py tests/test_device_file_agent.py -k "chat_task or workspace_receipt"`。含真实 FastAPI 路由、脚本模型、临时本地沙盒、设备协议模拟。无真实设备或付费模型请求。
