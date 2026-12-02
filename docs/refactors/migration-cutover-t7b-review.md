# T7-B 审查增补：候选筛选与归档引用

日期：2026-12-02；基线 `0067836a218cec7cb73d7db189a70f207ac2e65b`（#73）。
对应 [施工增补](../../cc-tasks/PresenceKit_T7-B_续施工审查增补_2026-12-02.md)。
本单修补 B1，再继续既有 T7-B；不切换 T7-C，不改阈值、不部署、不执行生产 apply。

## 已复现与修补

- 正式 HTTP `/memory-events/search?q=...` 在 repair_pending 时能按隐藏正文命中；
  原代码同一负例失败。最初用例误用 `text` 参数仅复现了空查询预算问题，已按正式
  `q` 参数重新运行旧代码，确认关键词业务断言失败，未用前一结果冒充关键词证据。
- 28 个 ASCII/Unicode × v1/v2 × 日志/日期/块/长消息/final/patch 归档负例失败：
  部分进入第一项 projection 写入，错误 patch 则抛非正式异常。修补后在引用准入拒绝。
  后续另补 final envelope、派生 lineage、vector 引用、repair 与合法 Windows 路径。
- 检索在 recovery→ledger 锁序中从现有 durable visibility 所有者读取一次隐藏集合，
  用连接级 SQL 函数在 WHERE 中排除隐藏/tombstone，早于排序、LIMIT 和游标生成。
  不建立新索引、全局缓存或第二份删除状态。search、window 邻居、related 邻居共用
  这条边界；隐藏 target 不可扩展，授权按 ID 查询仍返回无正文 tombstone 诊断。
  最终 projection 使用同一查询快照。进程锁只覆盖单运行实例；CLI 写入仍须停服，
  不能解释为支持多进程在线迁移。
- 现有 owner service 的 conversation_lock 覆盖 context/tool 检索→prompt→模型阶段，
  删除入口在该阶段明确拒绝 conversation_busy。回归在真实 service 的 prepare/model
  等待边界尝试撤回，停止后才允许删除；不靠跨网络持有同步存储锁保护 prompt。
- 新归档与旧 v1 的引用在正式 recovery 所有者内统一校验，delete 归档前及
  detail/restore/repair、apply/restore_apply 写前均执行。checksum 不替代引用归属：
  final 的 msg/event/envelope scope、长消息 turn/序号、派生 artifact/key/ID/lineage、
  vector 与 request links 均须属于该轮；不允许任意 artifact 路径或字段引用。
- event_log 正式所有者只接受本 scope 的 canonical 日文件，或已冻结归属的 uid-only
  历史日文件；拒绝跨 owner/角色、其他 data 文件、非法日期、绝对路径/遍历/ADS、
  错 turn block 和不一致的日期头。v1 Windows 分隔符按明确既有格式读取；历史根
  恢复目标统一为同 scope 的 canonical day，不创建旧目录、不重新认领历史归属。
  双根重复副本允许一致内容；不一致归档拒绝，不静默选择一份。原归档不自动改写。

## 计数与验证口径

隐藏事件在 SQL 阶段已不可成为候选，因此旧 `withdrawn_event_count`（shadow 实际遇到
的不同隐藏 ID）可能为 0；保留其有界语义，不解释为全库无删除、零泄漏或退休完成。
原隐藏 ID 不进入结果的断言保留；仅把旧的“必遇到两条隐藏候选”改为新准入结果。

首轮修补相关组 85 passed/2 failed，失败为上述旧计数预期；更新后 105 passed。
最终定向、Smoke、架构与双版本 CI 证据在交付 PR 追加，失败记录保留，不新增 skip。
HTTP 验证包含秘密词/不存在词、正常可见同关键词、空查询、有限预算/分页、窗口和
关系邻居；归档验证覆盖任何 projection 写入前拒绝及保持隐藏、无关文件字节不变。

最终本机 Python 3.12.13：扩展定向 351 passed；加入迁移旧用例后 367 passed/1 failed，
旧用例仍要求 related 返回 tombstone。更新为候选为空并核对底层边保留，补齐新断言
所需 sqlite3 import（该补测首跑 121 passed/1 NameError，不计业务负向证据），单项复验
通过。最后引用/合法历史/边保留组 47 passed，其中非法引用另断言控制库字节不变；
Smoke 459 passed；架构债务 0→0。没有削弱 tombstone 正文清空或边保留断言。

本单无静态资源与端权限变动；现有显式 Memory Event 工具授权、source policy、UI
历史、投递、ACK/seq、原 ID/CAS、stopped 非学习合同保持。原生双端与真实模型未运行。
没有真实 v1 归档样本，真实 v1 升级为 NOT RUN；合法 v1 证据仅为隔离历史格式 fixture。

## 继续 T7-B 的边界

真实 dry-run 的解析计数与写入分类是不同维度；后续分别报告 plan/ledger duplicate、
plan/ledger conflict、already_live、would_write、indeterminate，不从总计差额推断丢失。
3 个未注册 scope 继续离线分类，保留 API 拒绝，不伪造注册角色。冲突不覆盖、不换 ID、
不猜时间/来源，冲突保全引用不进入新主召回。

已找到本机 T5-C 正式快照并用正式 verify 验证通过；原快照完整恢复返回
`configuration_invalid`，其 config 仍有 T6 已退休的 tool_loop.categories/exclude_tools，
按正式 schema 复验同样拒绝。没有修改原快照或标 PASS。其派生副本完整恢复、冲突
抽样和 shadow 分阶段测量在本单独立合并后继续，结果追加既有 T7 报告。旧快照不冒充当前
生产 coverage；备份、真实迁移、切换授权各自独立。T7-C 仍 pending_approval，
used_as_gate=false；旧主召回、归档 parser 和正式恢复职责不删除。
