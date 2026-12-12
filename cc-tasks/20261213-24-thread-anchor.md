# PK-24 · 当前会话历史话题归档

- [x] S0 基线 fa06e641，远端 open PR 复核 0。PK20/21 主线已合；本地 0916909 只改 result_clock 和 DST 测试，不引入此分支。
- [x] S1 基线合成风筝五轮；普通 250 字符，PK20/21 各 188 字符。测试只量锚点正文，估算按组装层 len / 1.7，不是账单。
- [x] S2 先断双出口，再退役粗抽取与 Q5。
- [ ] S3 PARTIAL（合成双角色已验，真人未授权） 按角色清理工具、备份、回滚；真数据仅在审核范围与条数后执行。
- [x] S4 覆盖历史、概要、召回和本轮的去重。
- [x] S5 日期、句界、来源、自然文本与快照估算。
- [x] S6 新日常、真实承诺与角色隔离探针。
- [x] S7 管理面、文档与附带问题登记。

## S0 路径与边界

- fixation_capture.capture_turn → 持久化 apply_turn（occurred_at）→ WorkingMemoryStore；path_resolver 的 artifact 只定位目录，实际文件是 scope 摘要命名的 session_working_*.json。SessionWorkingMemory 的 apply_turn 关键词会误判并硬截，摘要滚动也可能截断。时间并非全丢：旧数据、截断或不再匹配的分项会失去出处，last_active_at 不是证据。
- memory/reality_context.fetch 在内存预演当前轮，影响迁移、merged_tags、Q3、Q5、召回闸门，构造 thread_anchor_text。agent_runtime/commitment_dialogue 的有证据阅读续接是工单 10 的独立消费者；不能跟旧字段一起删。reminders 不读此状态。
- pipeline → prompt_context → prompt_builder → prompt_thread_anchor → prompt_turn_guidance / prompt_assembly（working_thread、不可信用户数据）；owner_chat/prompt_projection 与 relative_projection 还会从隐藏字段重新组装，两个出口都要改。
- 管理面：settings_feature_flags、feature_flag_scope、settings-feature-center、i18n、config.example。桌面 src、移动 lib 搜索 thread_anchor / session_working_memory，无字段直读；本单不改线路协议。
- 关联测试：test_session_working_memory_b01、test_abcd_closure、test_memory_abcd_b06/b07、test_p1_reply_window、test_p1_typed_recall、test_pk20_orchestration、test_pk20_wire、test_pk21_projection、test_reality_clock_and_reply_delta、test_reality_date_projection、test_admin_onboarding_and_flags、test_long_term_commitments。新增 test_pk24_anchor。

## 断点 A：独立本地分支 fix/pk24-thread-anchor

只在 Windows 隔离工作树操作。无推送、部署、线上读写、真人数据迁移或主目录改动。未读取私人提示快照；工单、夹具及结果采用合成样本。

| 阶段 | 提交 | 证据 |
|---|---|---|
| S1 | aa649406 | 8 failed、1 measurement passed；五类表达（四种误归档）、不完整句、无日期及旧数据入口。 |
| S2-a | 864acf63 | 普通 / PK20 / PK21 同时断开旧注入，工单 10 只将可验证阅读续接交给单独的 user 引文，不依赖粗字段。 |
| S2-b | 6a198b26 | 停止创建四类字段，不再喂 Q5、低信息豁免、话题迁移。历史存量不自动销毁。 |
| S2-c/S4/S5 | 06265748 | 最多 2 条，每条 ≤96 字；长句没有完整边界就略过。日期只取原始用户消息的 occurred_at 按聊天时区换算；真实调用还复查事件、时间、作者、内容、可见性。事件 ID 与规范化原文去重；不做跨层语义改写或清空真实历史。无关插话不承接 Q3/主线标签。20 项针对性检查通过（含捕获至 prompt、撤回及并发）。 |
| S3 | 5823b893 | 两个合成角色各 1 文件 / 3 线程 / 6 项。独立审计、备份、隔离、幂等、精确恢复、陈旧摘要与角色错配拒绝均通过。真实两实例的范围、数量、备份、清理均 NOT RUN。 |

同一批五条合成输入测量单层正文（Unicode 字符数 / 1.7）：普通 250 → 103 字符，约 147.1 → 60.6；PK20、PK21 各 188 → 103，约 110.6 → 60.6。全部覆盖时这一层不发送。只表示提示文本变化，不是线上模型 token、账单或实际口吻结果。

### 复跑与回滚

从工作树根用开发环境 Python 3.12，Windows 需 IANA tzdata 或为测试进程设置 PYTHONTZPATH 指向本地已有 zoneinfo。命令行前缀 python -B -m pytest -q，专项 tests/test_pk24_anchor.py tests/test_pk24_cleanup.py -s。重放红测需单独工作树检出 aa649406。代码回退按本分支提交倒序 revert；不要自动切换用户目录、不要回滚其他并行工单。开关 session_working_memory.anchor_enabled=false 只禁话题，保留工单 10 和提醒。

仅限获授权后离线使用：先在每实例单个角色目录分别审计（--root 指该角色 user_memory_root，绝非部署根目录），不传执行参数、不打印私密内容或角色 ID：

    python -m scripts.pk24_anchor_cleanup --root ROLE_DIR --owner OWNER --character CHARACTER

只匹配 session_working_加 20 位十六进制摘要的 JSON，校验 owner/角色/session/space 组成的 scope 摘要。仅动 active/suspended/closed 下 goal、decisions、open_questions、commitments，并递增版本。审计输出文件数、线程数、各类条数、合计和计划指纹。先向用户核对两实例各自范围和条数；如获准再停写、同命令另加 --backup NEW_PRIVATE_DIR --apply AUDITED_DIGEST。备份在工作目录外，包含完整原文件，必须保密。锁定、逐文件核验字节及完整备份后原子替换。恢复同样停写，用 --backup SAME_PRIVATE_DIR --restore AUDITED_DIGEST；拒绝覆盖任何后续修改。多文件不是一个事务，途中失败时停止，核实备份与摘要，按同一计划恢复；不盲目重试。

## 断点 B：S6/S7

- 009e9c7c：读写端按角色解析工作记忆 / 历史话题开关，保持默认值与覆盖格式。此前管理页只写覆盖、不接运行时；在此版本中已有角色覆盖会真正生效。工作记忆关闭不新增线程，历史状态仍保留；仅关闭摘录不影响召回或工单 10。两处脚本资源版本刷新。未动其他功能页面。
- S6：本地捕获旧倾诉并测试日常插话不带该锚点、继续旧话题只带有出处的引文、撤回后不再出现。两角色隔离、相同正文/同源改写去重、超长句、未知日期、重新载入、PK20/21 均有合成探针。PK10 真实 pretool 路由已用临时配置显式开/关测试，问约定只认已验证来源；真实部署开关未检查。回复内容和语气没有真实模型验收。
- 小套件 42 passed，4 项 JS 架构测试因独立工作树不带 acorn 跳过。只在测试进程增加 NODE_PATH 指向本机已有开发依赖后，node tests/admin_architecture_gate.cjs 已通过（35 fragments / 72 scripts），node tests/admin_copy_i18n.cjs 通过。依赖方向、提示层消融与低信息闸门另 33 passed。测试套件有重叠，不相加。
- 管理面后端 FastAPI 路由 + 静态检查已跑；未在真实浏览器手点或修改角色配置。桌面/手机只消费消息，本单不改客户端或传输协议。
- 附带登记：mid_term.format_for_prompt 分段排列并非全局一次排序，第三人称口吻未抽查；5_profile 经 user_profile.select_for_prompt 投影，事实时效未核对；prompt_history_projection.history_messages 会保留原正文，不足以证明真实残留；prompt_persona 仅在 affect_line 非空时注入 affective_state，长期倾向未测。四项均未顺手改动。

## 交付复核

代码 009e9c7c；下列命令均在隔离工作树根执行（Windows 已有开发依赖，测试进程 PYTHONTZPATH 指向 tzdata/zoneinfo，NODE_PATH 指向包含 acorn 的 node_modules）。最终三组均无失败或跳过；彼此有重叠，不累加。

    python -B -m pytest -q tests/test_pk24_anchor.py tests/test_session_working_memory_b01.py tests/test_memory_abcd_b07.py tests/test_abcd_closure.py tests/test_reality_clock_and_reply_delta.py tests/test_reality_date_projection.py tests/test_pk20_orchestration.py tests/test_pk20_wire.py tests/test_pk21_projection.py tests/test_pk24_cleanup.py tests/test_admin_onboarding_and_flags.py tests/test_p1_reply_window.py tests/test_p1_typed_recall.py tests/test_memory_abcd_b06.py tests/test_ar02_dependency_directions.py::test_large_backend_modules_do_not_grow tests/test_admin_i18n_assets.py tests/test_admin_architecture_gate.py --durations=5
    # 213 passed, 103.94s。含 PK20 三种 wire、PK21、工作记忆、FastAPI 管理开关、清理、架构与 i18n。
    python -B -m pytest -q tests/test_long_term_commitments.py tests/test_p1_reply_window.py
    # 26 passed, 99.42s。工单 10 全套 + 三天前引用窗口。
    python -B -m pytest -q tests/test_ar02_dependency_directions.py::test_domain_dependency_directions tests/test_prompt_ablation.py tests/test_fetch_context_lowinfo_gate.py
    # 33 passed, 21.07s。

过程记录：旧断言中依赖伪字段、无来源锚点或旧 JSON 的案例已改为验证真实证据与去重。三天前引用探针在首轮跨套组合一度缺 recall 诊断，独立复跑、综合套与上述工单 10 组合均已通过，未降断言；其 embedding mock 主动返回空向量的降级告警仍可见。不宣称已验证线上模型或实际账单。
