# T7-A/B：Memory Event 调查与恢复边界修补

日期：2026-12-01。施工基线：`4b2aac9f694c46e8a31820771a4299152dd92722`。
T6.1 已先独立提交、push、合并（#71、#72）；本单不部署、不重启、不改真实配置，
不执行生产迁移 apply、删除或恢复。T7-A 调查已执行，T7-B 的下列隔离回归已交付，
**T7 整体未完成，T7-C 未切换**。T8/T9/HINT 未施工。

## 真实安装的只读调查

使用实际安装的 scope/path resolver、migration dry-run 和既有只读观测入口。
扫描注册角色和 canonical memory 根下历史 scope 的并集，共 29 个 owner/character
Reality scope（注册角色 11 个）。远端 Python 禁止文件写入、子进程和非只读 SQLite
连接；API 仅访问本机既有只读观测。私有逐 scope 清单、源 digest、返回状态保留在
ignored 验证目录，公开报告不记录正文、角色 ID、凭据或安装绝对路径。

| 检查 | 当前结果 | 解释 |
|---|---|---|
| 控制库归档 | 已发现控制库 0、归档记录 0 | 本次已枚举 scope 中没有可供真实 v1 升级演练的归档；不是全盘不存在归档的证明 |
| dry-run 计划总计 | total 5950、parsed 5811、malformed/legacy_unknown 139 | 各 scope 的计划计数之和，不能解释为跨 scope 唯一证据数 |
| 已存在与未完成 | already_live 2923、would_write 176、conflict 2496 | 冲突不覆盖；未知条目不猜测 actor/time/source；不能宣布已迁完 |
| 旧 scope 管理入口 | 3 个 migration API 返回 422 | 本地只读 scanner 仍完成其调查；API 拒绝没有当作零条目或正常完成 |
| shadow 有效状态 | 29 scope enabled；28 未运行、1 有运行记录 | 开关开启不等于观察完成；本次没有触发模型或主动制造生产样本 |
| retirement | 29 scope numeric_ready=false，全部 pending_approval | 没有调整阈值、采样预算或 allowlist 以通过门槛 |

有记录 scope 的 30 个采样日期中，draft 汇总为 546 次非 disabled 调用、52 次完成；
old mapped events 1127，覆盖均值 0；old result count 147、residual unmapped 11
（0.0748）；timeout/busy/cancelled 合计 473（473/546=0.8663）。
覆盖分母为 old mapped events，残余分母为 old result count，失败率分母为非 disabled
calls。日期存在不代表每日样本充分。单日 summary（20 calls、1 completed）与跨日
draft 不混用。当前覆盖和失败率已明确不满足 draft；其他 28 scope 还有观察窗口与
完成样本不足。仍需定位超时、冲突、未知数据并复核真实覆盖，不能直接切主召回。

这是已部署 T5/T6 overlay 的只读调查，不是当前源码已部署的声明，也不是一致性备份。

## 正式消费者与退出条件

| 数据/调用链 | 分类与正式所有者 | T7 当前结论 |
|---|---|---|
| owner reply → reality_context → episodic/event-log/vector | 正式主召回，RealityContextReader | 新路径能力与真实覆盖尚不完整；保留当前主路径，不增加 new→old fallback |
| capture/迁移 → event_store.append_event | 正式证据；Event Store | 下游复用 recovery 的持久 visibility/source 栅栏；不能因 migrator 文件没有 visibility 查询就判定缺失 |
| event_query → 显式 read tools/Admin、shadow | scoped 证据查询 | 默认隔离 web/dream_echo/coplay；shadow 只写脱敏 trace，不进入 prompt，不承担新主召回 |
| short_term/long-message、mobile_finals/queue、stopped/history | UI 历史/投递 | 保留；不是可随旧主召回一起删除的证据副本；ACK/seq 不动 |
| mid_term/episodic/storyline/vector | 派生投影 | 精确 lineage 失效；混合结论整体隐藏，后续无关证据保留；向量恢复 index_pending |
| Dossier | 证据派生 | 保留失效/重算合同；恢复 recompute_required，不伪造旧综合结论 |
| identity/facts/情绪等无可靠 lineage 数据 | 人工复核 | 不按文字模糊删除；不能靠 shadow 数字掩盖缺口 |
| conversation_recovery → event_log 私有读根/块解析、short_term 路径 | 离线归档/API 恢复消费者 | v1/v2 目前均仍依赖；相对日志路径会恢复到既有路径，未完成目录退休转换，禁止先删 parser/读根 |
| capture_turn_retry/slow queue/日记与固化任务 | 迟到写入生产者 | 必须各自遵守同一栅栏；本单已有入口覆盖不等于全部重算/进程崩溃组合已验收 |

锁序维持 conversation_lock → uid_lock → recovery/storage 临界区。CLI apply 仍要求
正式离线备份和单运行实例边界；进程内锁不冒充跨进程写入互斥。没有新增 Router 反查、
第二套删除索引、恢复服务或 archive 普通召回来源。

## 功能覆盖矩阵

| 能力 | 旧主召回 | Event Store/query/shadow 现状 | 正式切换前缺口 |
|---|---|---|---|
| 范围 | episodic 结论、日志、语义向量及旧数据 | 确定事件、窗口/边与显式工具；其他资产 inventory_only | 不能以事件行数代替结论/语义业务覆盖 |
| owner/角色/realm | 正式 scope/path | 每查询 scope 检查；隔离回归覆盖 Unicode 角色与异 owner | 新唯一主路径尚未接入，仍须端到端验收 |
| 来源 | 现实来源隔离与回流约束 | 默认排除隔离来源，Admin 显式选择仍保留标签 | 保持新主 prompt/固化链同等来源约束 |
| 时间 | 时间意图、按日旧日志/召回 | occurred_at/seq/event_id 确定序、相邻窗口 | 历史未知时间保留 unknown，不猜测补齐 |
| 排序/截断 | 语义与标签、多层 token 预算 | seed/window/related 与有界 trace；不是旧语义排序替代 | 需新主路径自身排序与 token 等价证据 |
| 隐私/删除 | visibility、派生失效、迟到写入守卫 | 本单遮蔽 tombstone topics、shadow 排除撤回事件 | rebuild/所有迟到生产者完整竞态矩阵仍待补齐 |
| 追溯/恢复 | 原 ID、实体 CAS、相邻锚点与 source lineage | v1 正式 reader；新写 v2 scope+校验和 | 无真实旧归档样本；退休路径映射和真实恢复演练未完成 |

## 本单修补

1. `event_query` 在投影 tombstone/持久隐藏事件时同时清空 topics。底层 topic 关联保留，
   合法恢复后仍可读。scope/source 过滤不变。
2. `event_shadow_recall` 的所有 seed/window/related 汇入点拒绝隐藏/tombstone 事件，
   不再计入新结果与覆盖分子。trace 与既有 `state.read` 观测逐记录增加
   `withdrawn_event_count`：本次有界查询中遇到的不同撤回 event ID 数，不是全库删除总数，
   也不是竞态泄漏率或 T7 完成判据。旧 trace 无该字段仍可读。
3. `conversation_recovery` 的新归档写 version 2：canonical JSON SHA-256（不含
   sha256 字段本身）、uid/char_id/realm/turn_id scope。detail/restore/repair 共用
   正式 decoder，拒绝未知版本、坏校验和、错 scope 或无效结构，失败仍保持隐藏。
   SHA 用于损坏检测，不能替代鉴权或证明恶意改写无法伪造。合法 v1 保留正式读取，
   不自动改写或假称已有 checksum。新相对路径统一为 POSIX 分隔符；没有迁移真实归档。
   detail 增加 `archive.version/integrity/scope_bound` 元信息；仍仅 desktop
   `chat.recovery`，手机无新增恢复权限。desktop 当前只读取其所需详情字段，忽略新增元信息。

删除候选是新主路径完成并批准后的旧运行时主召回与无正式消费者的 shadow 比较分支；
当前没有授权删除这些依赖。v1 reader/旧根的退出条件是有真实归档样本及无损、可逆的
离线转换验证，且恢复不重建已退休目录。新写 v2 本身不满足该退出条件。

## 验证与未完成项

- 修复前真实业务负例 6 failed：topic 泄露、repair_pending 的 shadow 结果含已隐藏 ID、
  未知归档版本可恢复（ASCII/Unicode 两套）；不是 fixture/收集失败。
- 首轮隔离恢复组 34 passed：原 ID/相同正文不同 turn、v1 恢复、v2 损坏/错 scope 拒绝、
  无可靠 ID 不猜测删除、归档失败、repair_pending、实体 CAS、原 operation 恢复、
  stopped 非学习、跨进程持久栅栏、恢复再删除、旧备份日志重复迁移及公共向量写入口拒绝。
- 迁移重跑使用正式 `scan_legacy/apply_batch` 和隔离输入，测试传入合成 verified backup；
  不冒充生产 CLI 完整备份/真实恢复演练。外部 embedding 被禁止调用。
- 事件/迁移/控制/查询/来源/lineage/工具定向组 139 passed；Smoke 459 passed。
  随后扩展重启用例，验证恢复→再删除→新解释器→重复导入旧日志；增加真实 sqlite-vec
  rebuild 与 embedding 在删除后完成的受控竞态，正例使用无关证据证明索引仍可用。
  首次额外测试 2 failed/281 passed：缺少无关正例，既有 aggregate 栅栏正确挡下了全部
  含撤回来源的候选；补齐独立来源前提，不修改产品或放宽撤回断言。最终复查与 CI
  均对应实际提交：恢复/shadow/vector 与架构、硬编码、scope、换行组 283 passed；
  架构债务基线对比 0→0，通过。完整 CI 在本单交付 PR 追加。

尚未验收：当前完整候选的真实 inventory 备份恢复初始化、真实 v1 归档升级/目录退休、
全部 rebuild/慢写/Dossier/日记竞态的组合矩阵（单独的恢复→再删除→进程重启→迁移已测）、
新唯一正式主召回的端到端测试、原生双设备与真实 provider。没有静态资源或界面行为
修改，不要求本单浏览器缓存验收；API 增量验证不代表三仓 native 联调已通过。

下一步在隔离恢复副本中分类 2496 个冲突、139 个未知条目及 3 个未注册 scope，补齐上述
矩阵和新主召回候选，再取得足量真实 shadow 与备份恢复证据。T7-C 仍需明确切换批准；
`pending_approval`、`used_as_gate=false` 及原阈值全部保留。不得用合并通过替代切换准入。
