<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 1280–1321 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：历史/过程性质，归档保留 -->

## 周信发送断链修复（2026-09-11）

`current`：letter_writer 曾被标为 migrated，winner 仅转入通用 TALK 信号，
而 autonomy 没有邮件发送适配器，导致原邮件回调永远不执行。现将邮件能力准确标为
active，仍经原 QUIET/活跃窗口/DND/角色主动开关与周契约准入，执行仅走邮件子系统。
无论 autonomy 是否开启，scheduler 都经 run_shadow_tick：已迁移的聊天触发器只入队，
不执行旧回调；原生邮件/明信片可继续交付。没有恢复 retired assistant speech outlet。
周契约未到期（已发送、退避、租约或窗口外）时不再落入事件理由旁路。

`current`：GET `/observability/mail-weekly`（state.read）显示配置齐备、scheduler 开关、
窗口、scope_ready、当前周状态及下一次重试，沿用 `/observability/mail-executions` 查阶段。
周信是“每 ISO 周最多成功一封，到期可候选”，不是固定星期保证送达；阻断可导致本周未发。
原手动 trigger 仍只排队测试信号，不会直接发信，不能再按旧文档把它当 SMTP 验证入口。

`observe`：本地配置中 mail/scheduler 已开启且 SMTP 字段齐备，历史台账最后记录为
empty_content/quality_rejected，没有 SMTP 成功证据。本次仅 mock 回归，不发送真实邮件，
不修改收件地址、凭据或运行配置；部署后下一次合法调度需要观察生成质量和 SMTP。
`roadmap`：Task/Agent authored artifact 邮件迁移尚未完成，不把通用 TALK 信号当邮件实现。
管理面继续使用邮件配置和只读观测；桌面/手机不用新增发送控件，未跨仓修改。

验证：41 项邮件/周契约/gating/信号回归通过；相邻测试文件另有一个既有 MCP 静态版本
断言失败（要求早期 brief-195 版本字串），与邮件执行无关，未修改该旧断言。

## 296 角色内心日记排版
23点静默写作的时间窗口不变。感受层提示词明确要求自然段、禁止词中/句中硬折行，落盘前通过core.diary_format.normalize_diary_prose清理单换行；空行和Markdown结构保留。事实层原格式不改。日记只读接口同时修复旧内容的展示投影，源文件不变。相关证据见工单296与test_diary_format.py；不触发重写真实角色日记来做测试。

## DIARY-01 白名单解析与失败重试（2026-11-25）

`diary.characters` 非空时仍为显式白名单：每项必须匹配 AssetRegistry 中已存在的
ASCII ID、唯一的精确显示名或已注册文件名。未知、重名和不安全 ID 明确失败，
不回退到 active/default，也不改写配置。仅空白名单保留原先 active/default 选择。
每角色的解析、路径、素材准备、Task/Work Session、lease、生成、写入和终态操作
均隔离异常；失败不设置完成冷却。无 event_log 不创建任务、不调用模型、不写空日记。
没有 lease 的前置失败和无素材复用 scheduler 的 15 分钟起、倍增至 2 小时上限的
attempt backoff；取得 lease 的执行失败仍使用 Task Manager 的有界重试。
发言 proposal 异常单独记录，不能跳过同轮静默维护。

日志字段 `diary_status` 区分 scheduler_disabled、outside_window、cooldown、
owner_missing、character_id_invalid、no_event_log、task_created、lease_unavailable、
work_session_failed、diary_written、diary_already_exists；并附角色引用与可用的 task ID。
持久状态仍只由现有 Task/Work Session 存储与观测接口负责，无新增台账或开关。
验证与 23:30 模拟证据见 [DIARY-01 交付](docs/archive/companion/diary-01-delivery.md)。
