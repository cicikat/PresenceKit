# T7 生产迁移与服务恢复验证（2026-12-02）

本报告供独立审查，记录生产候选更新、离线迁移回执与启动故障恢复的实际证据。
截至 **2026-12-02 07:48:17 UTC**，后端已恢复，桌面连接可用；QQ 未恢复，真实聊天、
真实模型端到端验收及 T7-C 主召回切换均未完成。不能将本报告解释为 T7 全体验收通过。

相关实现、历史验证及切换准入见 [T7 总账](migration-cutover-t7.md)。

## 授权与部署边界

- 用户在后续会话授权生产程序更新、真实数据迁移与恢复服务，并明确复用既有备份，
  不再新建备份。总账此前“未获生产授权”的表述是该授权发生前的历史状态。
- 前序部署脚本与部署回执指向源码提交
  `0a5b3678f8786292dcb5a654392b6d22d84f91e9`，报告替换 91 个程序文件、保留配置。
  本次恢复未重新执行全部部署文件哈希比对；该 SHA 是部署来源，不是完整安装树
  与 Git 提交逐字节一致的证明，亦不是本次报告提交的 CI 证据。
- 未新建生产数据快照。迁移回执复用此前正式验证的快照，且明确记录
  `current_state_coverage=not_asserted`；旧备份不能证明迁移前最新生产状态的覆盖。
- 实际执行的是前序临时运维脚本，调用 `scan_legacy`、`apply_batch`、
  `migrate_retained_lineage`、原件保全及 `vector_store.rebuild(only_missing=True)`。
  没有执行总账建议的 `scripts/migrate_event_recall.py --apply --backup-output ...`
  完整入口；不能把该入口的所有检查或备份保证算作本次通过。
- 回执 `primary_switched=false`，没有执行 T7-C 主召回切换或旧 reader/parser 退休。

## 迁移完成证据

本地结构化运行日志以 `phase=completed` 结束；服务器存在独立完成回执
`<安装根>/data/runtime/t7-production-migration-20261202.json`，11 个 scope 的状态
均为 `completed`，耗时约 289.61 秒。两份记录的聚合数一致：

| 字段 | 数量 | 解释 |
|---|---:|---|
| scope | 11 | 本次脚本发现并处理的 scope；不等于历史 census 的 29 个 scope 全部验收 |
| migration written | 12 | 此次新增迁移写入，不是 ledger 总事件数 |
| migration quarantined | 143 | 隔离保全，不能算作已准入的 live evidence |
| migration conflict | 1 | 仍有冲突；脚本使用 `skip_conflicts=True`，completed 不表示零冲突 |
| lineage backfilled | 14 | 派生血缘回填 |
| derived quarantined | 77 | 派生项隔离，与源记录隔离分别计数 |
| semantic records | 9,471 | 各 scope rebuild 返回数之和；后续只读 SQL 计数相同 |

恢复工作没有重跑迁移、覆盖冲突原文或将隔离项重新认定为已接受证据。原件、冲突、
未知来源及无保留活动的业务准入仍遵循总账；本次没有逐条重审这些内容。

## 启动故障与修复

接手时服务处于 `activating/auto-restart`，主进程为空。进程检查没有发现应用 Python
迁移进程。journal 显示 11 个既有事件账本中仅 4 个健康，7 个初始化失败：

```text
attempt to write a readonly database
Memory Event ledgers discovered=11 healthy=4 upgraded=0 failed=7
[startup blocked] EventContext observe requires all existing Memory Event ledgers healthy
```

systemd 服务用户及组均为 `presencekit`。runtime memory 目录内发现 46 个 root 所属
普通文件，包括 7 个事件数据库及其 WAL/SHM；前序迁移脚本经 sudo 以 root 执行。
这些文件的权限阻止服务用户写入，启动健康闸门因此拒绝启动。

处理时先停止自动重试，再仅将 runtime memory 目录中 root 所属的普通文件改归
`presencekit:presencekit`，随后启动服务。没有放宽启动健康闸门或修改权限模式。

| 修复文件类别 | 数量 |
|---|---:|
| episodic.json | 7 |
| event_migration_state.json | 11 |
| event_migration_state.json.bak | 1 |
| event_store.sqlite3 | 7 |
| event_store.sqlite3-shm | 7 |
| event_store.sqlite3-wal | 7 |
| mid_term.json | 4 |
| vector_store.db | 2 |
| 合计 | 46 |

修复后同目录 root 所属普通文件计数为 0。临时迁移脚本的执行身份尚未改造成可复用
运维入口；以后再次离线运行迁移时仍须核对服务用户及生成文件归属，避免重现。

## 恢复后验证

以下是生产运行状态的只读检查及启动日志核验，没有向生产发送合成聊天或运行 pytest。

| 检查 | 入口或方法 | 实际结果 |
|---|---|---|
| systemd | `systemctl show presencekit` | `active/running`；07:45:03 UTC 启动；截至 07:48:17 UTC 重启次数 0 |
| 事件账本启动闸门 | 当前启动 journal | discovered=11、healthy=11、failed=0 |
| 语义启动准备 | 当前启动 journal | semantic_extension=ready、prepared=11、unavailable=0 |
| 健康鉴权 | Bearer 请求 `GET /system/health` | HTTP 200；仅记录启动时间，不输出 token 或私有正文 |
| 未鉴权拒绝 | 无 Bearer 请求同一接口 | HTTP 401 |
| 客户端状态 | 鉴权 `GET /settings/clients` | HTTP 200；desktop=connected、mobile=waiting_for_client、QQ=connecting/connected=false |
| 事件数据库完整性 | 11 库，SQLite `mode=ro`，`PRAGMA quick_check` | 全部返回 ok |
| 向量数据库完整性 | 11 库，同上 | 全部返回 ok |
| 向量记录数 | 11 库只读 `SELECT count(*) FROM vec_meta` 汇总 | 9,471，与迁移完成回执一致 |
| 修复后阻塞日志 | 自本次启动以来 journal | 未再出现 readonly database 或 startup blocked |

最初探测 `/health` 和 `/settings` 返回 404，因为这两个路径不是实际检查接口；
后来改用上述已核对路由。404 未计作健康或鉴权通过。数据库 quick_check 证明检查时
的 SQLite 结构完整性，不替代业务语义、血缘完整性或跨端聊天验收。

## 遗留与审查重点

1. **QQ 未恢复。** NapCat 容器处于 running，后端持续报 `ServerDisconnectedError`；
   本机映射端口连接被重置，近期容器日志反复提示二维码/扫码登录。当前证据指向
   需要用户重新完成登录，但尚未通过登录后重连确认根因。未重启容器或变更 QQ 配置。
2. **后台模型请求失败。** 恢复后记录一次 `event_edge_proposer` 调用的 HTTP 400，
   消息为 `contents is required`。没有在恢复任务中修复，亦无真实 provider 成功验收。
3. **迁移不等于准入通过。** 1 项冲突及两类隔离保全项仍须业务审查；11 个 scope
   的完成不能替代历史 29 个 scope 的全量处置或真实观察窗口。
4. **主召回未切换。** 原 T7-C 阈值、观察期、真实分母、切换授权和退休约束保留。
5. **证据范围有限。** 仅观察恢复后约三分钟的进程稳定性；没有实际发送聊天、
   浏览器交互、手机真机或长期 soak。本次只交付文档，无静态资源、跨端合同变化。

私有完成回执、结构化运行日志及恢复检查脚本保留在 ignored 运维位置；本公开报告
不包含真实账号、密钥、连接地址、用户正文或本机绝对路径。审查者可复核上述聚合
证据与限制，但不能仅凭本报告重建全部逐事件迁移结果。

本次报告提交只做文档结构、相对链接、敏感信息、差异与 LF 检查；没有将此前代码
提交的测试结果作为本次提交的测试通过证明。报告提交的 GitHub 检查以对应 PR 为准。
