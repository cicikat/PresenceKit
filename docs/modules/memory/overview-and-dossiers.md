<!-- 导航头（文档重构试点，2026-12-02）：本篇由 `docs/memory.md` 第 1–113 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/memory.md`。类别：现行真相（memory 模块包） -->

工单 288 C2：health_state（生理期、睡眠、传感器与 HDS）按 uid+char_id 保存。设备输入缺省归属接收时的当前角色；prompt、工具和主动心率链使用本轮角色。旧同角色 profile 可导入；旧 global 健康账本只经 migrate_character_user_facts.py --artifact health_state 显式归属，默认 dry-run，不覆盖目标且保留原件。GET/PUT/DELETE /period 可传 char_id，省略时使用当前角色。共享连接、鉴权与运行日志不属于角色记忆。

工单 288 C：用户事实与第三人称称谓改为 uid+char_id；记忆读写、固化/抢救、prompt、用户/记忆管理接口均传入角色。旧 global_facts 字段只是兼容名称，不再共享内容。关系称呼与 extra_prompt 保存到角色 user_relations.yaml；平台黑名单和连接配置保持安装级。traits 使用 {traits: [...]} 中性 schema，单角色数据管理新增定义编辑和所有权清单。非默认角色不再回退到默认 traits 或 author notes；缺失时为空。历史共享事实不自动认领，离线迁移脚本显式指定 uid/char-id，默认 dry-run，保留原件且不覆盖目标。

# docs/memory.md — 记忆子系统设计

P2 只读向量对账使用 `python scripts/check_memory_projections.py --owner <uid> --character <char_id>`。它输出限定 Event Log 时间窗和情景主记录的候选数、当前索引数及缺失数。命令只扫描新事件桶，避免首次读取 legacy 时写入历史归属。索引不存在时不创建，索引不可读时报告不可用。既有 janitor 复用同一计划函数，按原有授权和上限补缺，保留外部来源及现有文件布局。

第一轮 R3：`capture_turn_retry`、`summarize_to_midterm`、`reflect_to_episodic` 与 `consolidate_to_identity` 使用有界 SQLite outbox，
路径由 `DataPaths.memory_task_outbox()` 获取，属于备份 inventory 覆盖的 data/runtime。
capture 在首个投影写入前保存恢复快照，完成后清除正文；失败保留原 scope/source/授权源/
发生时间，恢复仅补记忆投影，绝不重跑工具或投递消息。每任务跨进程最多三次尝试，
event_log追加另存同一SQLite中的临时字节意图（位置、尾部校验及待追加块），
先持久化意图再追加，落盘后清除；启动最多恢复32个，积压上限1000。
只补齐已证明匹配的字节前缀，支持UTF-8字符中间退出；外部编辑冲突保留原文件并阻止追加。
不重写长日志，也不把意图作为检索证据；观测接口 projection_repair 仅给数量和最早时间。
pending/running/DLQ正文合计上限1000，保留最多1000条无正文完成回执；DLQ不自动重放。
身份整合按冻结episode ID集合去重；先保存派生执行计划，再用乐观比较写入身份，
随后提交证据标记。重启复用同一计划，不重复调用模型；中途出现新身份或画像时停止旧计划，
进入有界重试/DLQ，不覆盖用户更新。隔离来源（含混合来源列表）不进入整合。
执行计划只在恢复DB暂存，完成清正文，不参与检索。
反思按mid ID集合持久去重，已存在episode时仅补齐晋升血缘；核验实际episode与mid文件后收口。
核心合并保留source_mid_ids，计数从未固化的canonical证据重建，避免重放累加。
模型格式失败进入有界重试/DLQ（每次最多3次解析调用，任务最多3次尝试）。其余慢任务仍为内存态。
摘要重放遇到已有mid时仍补办下游；必须读回实际mid后才能完成任务。情绪段落关闭时
先持久化反思任务再清缓冲，重复mid不重复增加段落或平静轮计数；空摘要进入有限重试。
`GET /observability/memory-task-outbox`（state.read）只读状态计数、
最早积压时间和限额。其余整合任务的恢复覆盖仍见第一轮交付未验收项。
同接口的by_task_type区分任务种类，turn_manifest分别统计接收、关键写入、证据完成/
不需要证据、索引待补与慢任务待处理/完成；只覆盖保留的回执，不暴露正文、路径或turnID。
详细故障注入与恢复边界见 [第一轮故障矩阵](docs/archive/system/round1-fault-matrix.md)。
既有每日 memory_janitor 从 canonical episodic 和近30天 event_log 补回缺失向量，
每个scope每轮最多10项，不清空其他来源；隔离来源不参与恢复。失败保留缺口待下轮，
不把恢复当作新发生的事实。`GET /fixation/status`（memory.read）的 fixation_state 中
janitor_vector_repair 返回检查时间、缺失/尝试/完成/剩余数量与批次上限，不暴露正文。

329：动态事实时效复用 scoped profile 的 `temporal_facts`，不新建记忆库。
真实 owner 的明确自述在 capture 后幂等追加；fetch 在原检索后按发生时间、证据权威、
生效/失效与替代关系投影当前状态，原始历史不删。计划、推断、外部来源、低置信语音
不覆盖当前事实；压缩或晚入库不能把旧状态重新升级。metadata-only 观测为
`GET /memory/{user_id}/temporal-facts?char_id=...`（`memory.read`）。边界、前向兼容、
回滚和验证见 [329 交付](refactors/329-memory-temporality-and-read-reliability.md)。
管理员原有 profile 地点/职业编辑保留明确优先更新语义；画像/情景/dossier 工具与
聊天检索共用时效投影。被撤回的来源不再作为当前依据，证据不可用则未知。

工单 286：mid_term 存储合同不变；prompt 只补充本轮所选 history 未覆盖的来源回合。
有 source_turn_id 时精确去重，缺少血缘时仅过滤可证实的正文重复，不按整个历史时间跨度
删掉中间未选中的回合。按 occurred_at 排序（旧数据回退 ts），逐条完整日期时间，
最多8条/1200字符，不截断半条概要；保留最近能容纳的条目并以发生时间升序展示。
派生概要明确可能有偏差；原始记录与既有12h过期/20条存储上限不变。

原独立「收藏小本本」与「饮食清单」模块已于 P1-E 退役：原话收藏归入创作空间（`core/studio_spaces.py` `quote_collection` 模板，受 Event Store 来源真实性校验），饮食偏好/约束归入统一事实通道（`core/memory/unified_facts.py` + `core/task_routing.py`）。历史设计见归档 [quote-notebook.md](../../archive/companion/quote-notebook.md) 与 [food-memory.md](../../archive/companion/food-memory.md)。

## Character topic dossiers (Brief 258)

The current storage, authority, grant, invalidation, coexistence and rollback
contract is in [character-memory-dossiers.md](character-memory-dossiers.md).
Dossiers are derived Reality-scoped state: they cite event evidence but never
write their summaries back into the evidence ledger or legacy memory writers.
Storage, bounded chat recall/tools, the silent maintenance worker, and the admin
control plane are implemented. The feature is default-off; production enablement
remains gated by Brief 259 A-C and the separately authorized Brief 258 F rollout.

Brief 259 now has a redacted inventory, a per-source-item processing ledger in
the scoped dossier store, resumable store-level manifest state, verified
offline-backup gate, recovery-drill helper, and an admin-only bounded event-log
apply endpoint. The inventory reports separate evidence / derived / archive
denominators, ingest time ranges, lineage-missing counts, and a 30-day first-
night candidate cut versus remaining history. Creating a dry-run manifest
enumerates event_store / event_log / mid_term / episodic / storyline / identity
identities into `source_items` without copying prose. Bounded claims take a
stably ordered slice, inspect already-linked dossiers by evidence ID (not
title), and recover expired leases from durable receipts before retry. The apply
path can admit one same-scope dossier pass using the configured cheap
`便宜小模型grok-see` preset. Isolated same-character side-chain calibration
records latency, estimated tokens, retry rate, structural quality flags and a
rate band with quota/failure/foreground headroom; it never applies patches or
admits production first-night. Claims freeze a first-night range
(correction → active theme → recent 30-day candidates → remaining) and keep a
cold-theme share so remaining history is not starved. Production admission is a
separate freeze: go-live date, timezone, first-night manifest, range totals,
character grant, preset, call/token/cost hard budgets, morning stop, and
verified-snapshot restore strategy. `action=run` remains blocked until that
record exists; admission itself does not enable the scheduler or send a
conversation message. The explicit first-night runner (`action=run`) uses
`run_operator_pass` so a disabled scheduler can still execute one bounded
same-scope pass; it keeps pause, grant, budget, backoff and foreground
yielding, records a metadata-only `last_closeout`, and never treats
excluded/deferred as understood. A later claimed attempt reopens a failed
work session for the same task instead of treating it as terminal, and the
maintenance request includes a user turn. After a terminal failed first-night
task, a later operator pass opens a new claimable task; leftover dossier
backlog is not reported as understood. Isolated inventory counts are not a
production scan, and this runner still needs a real first-night plus
next-morning check before Brief 259 D is accepted.

## 资料接续回执（2026-09-13）

经用户授权，owner 上传与生活记录增加有界自动投影；主动工具 safe_summary 增加 24 小时历史参考。
这替代下文 Brief 228 的“完全不自动注入”旧约束，但仍不直接写 history/event_log/episodic/identity。
context_continuity 使用独立 per-owner/char SQLite 回执与有界结果表，250ms 锁等待、事务写入、
state.read 无正文观测。模型成功评估与用户可见回复分别记账；源记录更正/撤回优先。
完整范围见 [资料接续](media-continuity-2026-09-13.md)。

## API 思考存档与记忆隔离（2026-09-09）

按用户明确要求，API 实际返回的思考默认存入独立 SQLite archive；此前“思考永不落盘”
约束改为“不进入对话记忆、检索、prompt 回流或广播”。该 archive 不是 identity/episodic/
mid_term 写入点，不参加 provenance 固化链。sandbox 路径、250ms SQLite 写锁等待、
admin-only 列表/详情接口与失败语义见 `model-presets.md`。保留期无限，不自动删除。

