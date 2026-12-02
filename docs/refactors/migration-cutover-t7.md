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

## 2026-12-02：增补后继续 T7-B

[B1 增补](migration-cutover-t7b-review.md) 先独立交付 #74，main
`d3629a2269f6c65d91cb781f4690bd68174db013`，双 Python full、Browser、Architecture、
Offline 均通过。本节继续 T7-B，不部署、不停服、不执行生产 apply。

### 真实备份的派生恢复

从既有可信本机备份找到 T5-C 快照 `9744cbc6-ca14-4c69-97c9-aca7b3c5f0c6`。
正式 verify 通过；原快照以当前源码完整 restore 返回 configuration_invalid：配置仍含
T6 已退休的 tool_loop.categories/exclude_tools。原样完整恢复失败，不记为 PASS。

用正式 restore 的 bytes-only 模式发布独立副本，再复用现有 T6 脚本，对显式 1 config
与 11 cards 先 plan、带原件备份和 CAS apply：12 文件纳入、4 文件变化。原快照和线上
配置不变。用正式 inventory create/verify 创建派生快照
`958b8fd7-0b99-4488-8d60-ff5a4ac3853d`，默认完整 restore 成功：5676 文件、27 SQLite
quick/integrity/foreign-key 检查、全部角色/Lore/Pipeline/authored/JSON 初始化通过，
file_read_only=enforced、零外发，overall_status=ok。原快照再次 verify 通过。
没有用整个安装/虚拟环境复制代替 inventory，也没有使用旧 snapshot-initial。

本单最终源文件又执行正式只读初始化：5676 文件前后 hash 差异均 0，940 JSON、146
Dream/Stage 文件通过；原快照 verify 再次通过。源文件 SHA、转换原件、manifest 与
receipts 保留在 ignored 私有目录/可信备份位置。该证据是“真实备份 + 正式 T6 离线
转换”的派生恢复，不能冒充原快照原样 PASS、VPS 私有 overlay 实际安装或当前生产
coverage；business/actual_installation_validation=not_run、migration_ready=false 保留。

### 冲突分类：不同维度不混算

12-02 再次用远端审计拒写、SQLite mode=ro、既有只读 API 调查 29 scope：total 5954、
parsed 5815、legacy_unknown 139。较前次增加 4 个计划条目；线上仍正常使用，两次
扫描不是一致性快照。

| 原始字段 | 数量 |
|---|---:|
| plan_duplicate / plan_conflict | 0 / 0 |
| ledger_duplicate / ledger_conflict | 355 / 2497 |
| already_live / would_write | 2926 / 176 |
| indeterminate | 0 |
| source_isolated / unknown_source | 723 / 45 |

139 解析未知与来源隔离/未知属于独立维度，不再加入写入分类，不从摘要差额推断丢失。
无 plan 冲突；2497 均为 ledger 冲突，逐条按正式比较器归类：2129 个 source +
safe_text_fingerprint 不同，368 个仅 fingerprint 不同，turn/actor 均一致，实际 ledger
redaction_state 全为 memory_cleaned。每类最多三个 digest 抽样，共 6 个，仅私有保存
哈希，不输出正文/原始 ID。正式 live writer 使用 memory_cleaned，fingerprint 优先
memory_text；可定位比较原因不等于语义等价，不能覆盖 canonical evidence、换 ID、
猜时间/来源，或把冲突保全引用当新主召回证据。

实际安装没有源码中的 conversation_recovery 模块；扫描 scope 未发现控制库/归档。
visibility 状态明确 unverified_visibility，不能由 memory_cleaned 推导为未撤回，
不把源码栅栏当作已部署。3 个未注册 scope 仍由 API 422 拒绝，仅离线分类，不注册假
角色。远端写入尝试 0，未上传/运行 pytest。

### Shadow 分阶段测量

线上仍只有 1/29 scope 有历史记录：31 个采样日期、548 非 disabled、52 完成、475
timeout/busy/cancelled，覆盖均值 0，失败率 0.8668。old mapped events 1127；old result
count 147、residual 11（0.0748）。不改分母、阈值、预算，不制造生产模型样本。

真实派生副本 4 个 ledger scope 各做 3 次正式 shadow/query 确定性事件身份探针：
12 次，9 ok/3 timeout（冷 3 ok/1 timeout，热 6 ok/2 timeout），timeout=120ms、SQLite
=40ms 保持。线程调度等待最大 14.906ms；同 scope 工作占用明确 busy；受控 recovery
锁占用 50ms 的实际调用约 91.1ms、status=ok。另一次 cProfile 分别记录连接/SQL、
visibility、seed/window/related 和旧 ID 映射，累计时间互相包含，不能相加。
Windows asyncio 内部 self-pipe 在审计前建立；业务期间文件写入、外部 socket 和
subprocess 拒绝，实际尝试 0。副本 Windows、有限样本、测试负载和 profiler 开销不代表
生产延迟；不能断言历史 475 次失败来自某单一阶段。生产逐调用锁/队列 trace 仍缺，
三个 timeout 也不支持退休准入。这些探针不计为生产覆盖样本。

### Dossier 防复活修补与验证

隔离矩阵又复现：repair_pending 时旧 understanding 仍注入 prompt、维护候选仍领取
隐藏事件（ASCII/Unicode 共 4 个负例失败）；引用既有 occurrence 的迟到 revise 仍能
提交旧结论（2 个负例失败）。修补保留现有所有者：Event Query 提供 scoped 撤回 ID
投影和 ingest checkpoint 有界读取，复用 SQL source/visibility 边界；删除 Dossier 两处
自行读取 ledger 的 SQL。Dossier search 在 LIMIT 前排除受撤回来源影响的结论，read
也不泄露待清理结论；apply 在 recovery→存储锁序中重新核对显式 evidence、既有
occurrence/merge 依赖及 processing_items。已提交 receipt 仍优先返回原结果，不执行
第二遍；不误删无关 dossier，不新增台账，恢复后维持 recompute_required。

初组 118 passed，补迟到提交 120 passed；完整影响面定向 465 passed，含固化 worker/
admin、日记取样/补写、迁移/查询、恢复及架构守门；Smoke 459 passed；最终聚焦/守门
262 passed，架构债务 0→0。最终 CI 对应
本单新 SHA 在 PR 追加。无静态资源和权限变化；跨端原生/provider 未运行。

仍未完成：真实 v1 无样本，升级/目录退休 NOT RUN；全部 capture retry/日记/迟到提交
组合与新唯一主召回的时间/排序/token/来源/权限端到端等价尚未全覆盖。冲突和未知数据
没有迁移处置结论、没有当前生产停机 coverage 或生产 apply 授权，shadow 仍不达标。
T7-C 继续禁止切换，旧主召回与必要恢复 parser 保留。

## 2026-12-02：继续 T7 的语义对账、召回候选与回放

此前 T7-B 的检索、归档及 Dossier 修补作为已交付基线，本轮未重复施工。
本轮没有部署、停服、生产 apply 或主路径切换。T8 仅只读调查，独立交付
[调用者清单](migration-cutover-t8-readonly.md)（PR #76）；没有删除 reader、parser、
adapter 或正式回执入口。

### Ledger conflict 的确定性处置

原比较器将 legacy parser 丢弃空行/缩进后的正文，与 canonical memory_text 的指纹
直接比较，因此同一实际事件出现大量 conflict。新增比较器要求实际 event/turn/actor
身份一致、来源兼容且账本未 tombstone；只有 canonical 正文经过同一声明的旧格式
writer/parser 后，恰好得到一个身份、来源及正文完全一致的 legacy_message，才接受
`canonical_writer_parser_projection`。这不是模糊相似度，也不把 raw/visible 的另一种
投影当作 canonical memory_text 等价。原文、真实 ID、来源、时间及账本全部保留。

scan 与 apply 共用比较器；apply 重新读取账本，计划之后正文变化仍暂停为 conflict。
`projection_equivalent` 是 duplicate/already_live 的子集，不能再与它们相加。
正式状态与只读观测只增加该计数，不输出证据正文。

| 证据边界 | 结果与处置 |
|---|---|
| 冻结派生恢复副本 | 2455 个相关 conflict 均满足同一 parser 投影证明；不是线上 2497 的冻结集合 |
| 最新 VPS 只读调查 | 原比较器 2499 conflict，候选比较器 2130 already_live、368 duplicate、1 conflict |
| 剩余 1 条 | canonical 848 字、旧条目 252 字；canonical 重投影分出 2 条，属于旧消息边界歧义；保留 conflict，禁止自动裁剪/覆盖/换 ID |
| 生产处置 | 0 写入；2498 条仅有可复核归类，尚未生产 apply，也没有删除旧证据 |

线上持续有真实活动，较上一节 2497 增至 2499；上一节只保存了 6 条 digest 抽样，
因此不能声称逐 ID 复核了原 2497 的冻结全集。139 个解析未知、45 个来源未知、176 个
待写及 3 个 API 拒绝 scope 的问题没有因此消失。memory_cleaned 不证明未撤回；实际
安装缺少当前 visibility owner 的限制仍为 unverified_visibility。

29 scope 按保留证据分成 13 个 `no_retained_activity_observed`、8 个
`event_or_markdown`、8 个 `derived_history_only`；其中 5 个有 Markdown 迁移计划。
“未观察到保留活动”不能证明历史从未互动，derived-only 也不能当空 scope 豁免。
有历史的 scope 逐项处理 lineage/迁移义务；没有保留样本的 scope 不制造生产对话。
私有逐条 digest/分类回执保留在 ignored 目录，公开报告只记录聚合数据。

### Shadow 的执行成本与候选边界

新增共享 `event_recall` 引擎，Shadow 和离线唯一主召回候选使用同一 Event Store
查询。自然语言整句 LIKE 改为有限 n-gram 相关度，再按时间/seq/真实 ID 排序；正式
forensic search 仍保持字面查询。一次 batch 共用只读连接和 durable visibility 快照，
扩展事件同样检查时间范围。scope/source/visibility 仍由 canonical SQL 在预算前裁决。
没有增加 fallback、改变超时/SQLite 预算、阈值或原正式比较分母。

新增三个可重建 SQLite 查询索引，加速 scope 内时间邻居及双向 edge；schema 版本不变。
内存 n-gram 索引最多保留 2 个 scope，按真实不可变事件增量构建；撤回由 canonical
SQL 再过滤，首次构建时已 tombstone 的记录在正式恢复后重新纳入。无持久证据/事件
ID 写入，没有隐式 startup 服务；冷构建、进程重启、scope 淘汰及热开启成本仍须收口。
只读观测新增 recall_algorithm/lexical_index_ready/indexed_event_count，不泄露词项/正文。

离线候选通过真实 prompt_builder 的现有 6b_event_search 层验证 scope、来源隔离、
时间范围、排序、字符/估算 token 预算、撤回/修复/恢复的真实 ID；禁止读取旧 event_log、
episodic 或 vector 作为补路。该候选尚未接入正式 Reality 主路径，字符除以四只是原有
token 估算，不是 provider tokenizer 验收。semantic_vector_parity 明确 not_verified；
episodic 派生叙事和纯语义查询的业务能力仍没有等价证明。

### 真实副本的历史回放口径

新增 `scripts/eval_event_recall_cutover.py`：只接受完整恢复回执成功的隔离根目录，
SQLite mode=ro、拒绝文件写入和业务外发；不调用模型，不生成对话或推造 event ID。
按现有观测的 31 日期、每天最后 20 条非 disabled 记录取样。单独输出冷态与显式
`--warm-indexes` 准备成本，production_gate=false。

从既有正式派生快照另建候选查询副本；4 个 ledger 经正式 initialize 安装查询索引。
所有 canonical 表行/edge 前后 hash 一致，但 SQLite 文件字节已经改变，明确不是
hash-identical restore。原恢复副本与原快照没有被这个准备过程修改。

526 条可执行真实历史查询，原记录 475 timeout、51 ok，来自 1 个 scope；与上一节
线上 548 条观测属于不同采样时点/副本，不互相覆盖。离线按 trace 时间限制新候选的
ingested_at 与 occurred_at，禁止召回未来证据。naive trace 假定 UTC，当前 VPS 时区
已只读核对 UTC，历史时区连续性仍未证实。

旧 episodic 引用有 42 处已无法在保留副本找到。能重建的引用仍使用当前保留 lineage/
turn 映射，不冒充当年的完整 denominator；原历史 event_coverage 与 retirement_draft
不改写。重建覆盖低只能说明候选尚无等价证明，不能据此伪造历史来源或调整准入。

初次显式准备约 4.52 秒，526/526 完成；排序审查修补后的一次并发验证为 523 ok /
3 timeout，准备约 4.63 秒。冷态另一轮为 479 ok /47 timeout。对应暖态 489 个有可映射
旧事件的完成样本，重建 coverage 均值约 0.0296，409 个为零。这些探索回执全部保留，
不能只挑无超时的一轮当生产准入；最终独立回放和验证结果在交付记录追加。

### 当前准入结论

T7 仍未达到切换条件：剩余分段歧义/未知与待写项未正式处置，当前安装 visibility 未验，
冷启动未收口，业务语义覆盖不足，缺少候选部署后的真实观察窗口；真实 v1 无样本的
限制也保留。本轮不申请 T7-C 授权，不将离线回放计作生产 soak，不退休旧主召回。
下一步须先完成上述实现与证据缺口，再按既有原阈值提交切换准入报告等待正式授权。

验证针对后端查询/迁移/候选及现有 metadata API；没有管理面静态资源、客户端设置或
跨端合同变化，无本轮浏览器缓存更新和手机/桌面设备验收。既有 PR #76 的双 Python
full/Smoke、Browser、Architecture、Offline 已通过；该结果仅属 T8 文档提交，不能代替
本轮 T7 代码验证。

最终独立回放：暖态 524 ok /2 timeout，索引准备 4686.219ms、22787 个真实事件；
冷态 489 ok /37 timeout，失败率约 7.03%。暖态 516 条有 seed；490 个可重建旧映射的
完成样本 coverage 均值 0.02951，其中 410 个为零。两轮写入/业务外发尝试均为 0，
输出标记 historical_mapping_equivalence_verified=false，并保存候选源文件 SHA。
这些结果仍不作为生产门禁，原阈值 0.80、真实观察窗口和 pending_approval 不变。

本轮验证：定向 419 passed；新/改用例聚焦 41 passed；Smoke 459 passed /8854
deselected；架构债务相对 main 为 0→0，差异/换行检查通过。旧代码负例已分别复现
3 个投影语义业务失败与 2 个自然语言召回/连接预算失败；新增测试还覆盖查询计数位
别名导致的重复/错序、增量追加、时间快照及首次建索引前撤回后恢复。CLI 明确拒绝
当前运行根目录。419 组之前一次错误路径选择没有运行任何用例，不计为验证通过。

当前候选核心源文件再次执行正式只读恢复初始化：5676 文件前后 hash 零漂移，原始
T5-C 快照再次 verify 通过；全部角色/Lore/Pipeline/authored/JSON 初始化与零外发守卫
通过。该回执仍是派生恢复验证，business_validation=not_run，不能当实际生产安装
或当前停机 coverage。原正式回执保留，新增独立回执，没有覆盖此前证据。
当前提交的 CI 在交付 PR 跟进；未运行的真实 provider/native/生产观察仍为未验收。
