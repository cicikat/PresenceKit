# T7-B 续施工审查增补（2026-12-02）

基线：PresenceKit main `0067836a218cec7cb73d7db189a70f207ac2e65b`，PR #73。T6.1 #71/#72 已合并，未部署。T7-A/B 已有交付，T7-C 未获切换准入。本增补并入既有 T7，不另起架构重构，不修改门槛或增加兼容层。

## B1：隐藏证据在检索和归档入口的剩余边界

1. `core/memory/event_query.py::search` 426–503：SQL 先对 raw_text/visible_text/memory_text 做 LIKE、排序及 LIMIT，再通过 projection 遮蔽隐藏轮次。repair_pending 期间原文本可能仍在 ledger，隐藏事件因此可按关键词命中（返回 tombstoned 元信息），且挤占可见结果的有限预算。独立内存 SQLite 复现：合成隐藏行按秘密词命中，按不存在词不命中；不是完整 HTTP 复现。先在正式 search 入口写失败回归；修复需复用现有 durable visibility 所有者，在候选筛选、分页、排序、预算及最终投影均保证隐藏内容不可参与检索；不得只增加第二次清空文本或在 LIMIT 后丢弃而导致结果被挤占。保留授权的按 ID tombstone 元数据诊断，不开放原文。验证 repair_pending、重启、恢复再删除、正常可见同关键词、空查询和游标边界；并检查 window/related 的相同预算问题、查询到 prompt 之间的撤回竞态。保持 scope/source policy 与正式读工具授权。
2. `core/conversation_recovery.py::_load_snapshot/_apply/_validate_restore/_restore_apply`：v2 校验 checksum 与顶层 scope，但 logs.relative 目前只要求 resolve 后位于 `_base`，不是当前 scope 的正式日志根；旧 v1 无 checksum。独立路径条件复现：另一个角色/用户的日志路径仍通过 root containment。尚未证明真实归档存在此问题，也未执行真实 restore。补正式归档负例：v1/v2（重新封存的合成错误归档）指向另一 scope、其他 data 文件、非法日志日期/非当前 turn blocks，以及错误 finals/long_messages/patches 引用，必须在任何写入前拒绝；合法历史归档、ASCII/Unicode、旧 Windows 相对路径按明确既有格式验证，不能创建旧退休目录。用现有 DataPaths 与 event_log 正式所有者判断合法 scope；不要新建 archive registry、任意路径映射或在运行时增加 fallback。结构/作用域失败保持隐藏且不污染无关数据；checksum 只防损坏，不替代业务归属校验。无真实 v1 样本时明确 NOT RUN，不虚构实际迁移。

## B2：既有 T7 继续执行条件（不扩大范围）

- 真实只读 dry-run：29 scope，total 5950、parsed 5811、legacy_unknown 139；already_live 2923、would_write 176、conflict 2496。unknown 是解析维度而非互斥写入状态；按 plan/ledger duplicate、plan/ledger conflict、indeterminate、already_live、would_write 等原始字段分别报告，不从摘要差额推断丢失条数。冲突按 ID/turn/actor/source/fingerprint/撤回状态逐类抽样和归因；不得覆盖、批量换 ID、猜测时间/来源或把冲突保全引用当新主召回证据。3 个 API 拒绝 scope 维持授权边界，离线分类，不注册虚假角色。
- shadow 仅 1/29 scope 有历史运行记录，546 非 disabled、52 完成、473 timeout/busy/cancelled、覆盖均值 0；区分 SQL、锁等待、队列、查询候选、旧 ID 映射和覆盖分母，隔离副本用正式路径测量。不能先放宽阈值、提高预算掩盖瓶颈或制造生产模型样本。保持 pending_approval、used_as_gate=false。
- 继续原 T7-B：当前候选完整真实备份恢复，迟到写入、重算、Dossier、日记、vector rebuild、恢复再删及重启组合回归；新唯一主召回候选的时间/排序/token/来源/权限/撤回端到端等价。保留 UI 历史、投递、ACK/seq、证据派生与恢复职责。
- T7-C 必须满足原工单真实迁移与切换门槛、单独授权。不得先删旧主召回、归档 parser、旧日志恢复根；不得为通过 CI 调整阈值、跳过历史数据、加兼容 facade。

验证要求：先旧代码失败、修后相同断言通过；定向回归、双 Python CI、架构债务不增；默认提交/push/merge，不授权生产 apply、停止服务、部署或发布。真实数据操作另行授权，不在生产跑 pytest。以上独立审查只执行合成 SQL 与路径条件复现，未运行完整仓库测试或访问 VPS/私人备份。
