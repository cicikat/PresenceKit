# PK-24 · 当前会话历史话题归档

- [x] S0 基线 fa06e641，远端 open PR 复核 0。PK20/21 主线已合；本地 0916909 只改 result_clock 和 DST 测试，不引入此分支。
- [x] S1 基线合成风筝五轮；普通 250 字符，PK20/21 各 188 字符。测试只量锚点正文，估算按组装层 len / 1.7，不是账单。
- [ ] S2 先断双出口，再退役粗抽取与 Q5。
- [ ] S3 按角色清理工具、备份、回滚；真数据仅在审核范围与条数后执行。
- [ ] S4 覆盖历史、概要、召回和本轮的去重。
- [ ] S5 日期、句界、来源、自然文本与快照估算。
- [ ] S6 新日常、真实承诺与角色隔离探针。
- [ ] S7 管理面、文档与附带问题登记。

## S0 路径与边界

- fixation_capture.capture_turn → 持久化 apply_turn（occurred_at）→ WorkingMemoryStore；path_resolver 的 artifact 只定位目录，实际文件是 scope 摘要命名的 session_working_*.json。SessionWorkingMemory 的 apply_turn 关键词会误判并硬截，摘要滚动也可能截断。时间并非全丢：旧数据、截断或不再匹配的分项会失去出处，last_active_at 不是证据。
- memory/reality_context.fetch 在内存预演当前轮，影响迁移、merged_tags、Q3、Q5、召回闸门，构造 thread_anchor_text。agent_runtime/commitment_dialogue 的有证据阅读续接是工单 10 的独立消费者；不能跟旧字段一起删。reminders 不读此状态。
- pipeline → prompt_context → prompt_builder → prompt_thread_anchor → prompt_turn_guidance / prompt_assembly（working_thread、不可信用户数据）；owner_chat/prompt_projection 与 relative_projection 还会从隐藏字段重新组装，两个出口都要改。
- 管理面：settings_feature_flags、feature_flag_scope、settings-feature-center、i18n、config.example。桌面 src、移动 lib 搜索 thread_anchor / session_working_memory，无字段直读；本单不改线路协议。
- 关联测试：test_session_working_memory_b01、test_abcd_closure、test_memory_abcd_b06/b07、test_p1_reply_window、test_p1_typed_recall、test_pk20_orchestration、test_pk20_wire、test_pk21_projection、test_reality_clock_and_reply_delta、test_reality_date_projection、test_admin_onboarding_and_flags、test_long_term_commitments。新增 test_pk24_anchor。
