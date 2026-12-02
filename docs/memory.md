# 已迁移（文档重构试点，2026-12-02）

`docs/memory.md`（原 2156 行）已按节逐字拆分，迁入 memory 模块包与归档区，正文未改写、未删字。
模块入口：`docs/modules/memory/README.md`；结构说明：`docs/STRUCTURE.md`。

## 逐节去向

| 原行号 | 内容 | 去向 |
|---|---|---|
| 1–113 | 卷首（工单 288 等现行口径）、Character topic dossiers、资料接续回执、API 思考存档与记忆隔离 | `docs/modules/memory/overview-and-dossiers.md` |
| 114–412 | Memory Event 01–10（evidence ledger schema、dual-write、lineage、T7-C 召回切断、legacy 迁移与遗忘语义）与 repairs | `docs/modules/memory/evidence-ledger.md` |
| 413–469 | Path truth census（writer/read/history/prompt 边界普查）与 observability ownership map | `docs/archive/memory/memory-md-history/path-truth-census.md`（审计快照，归档） |
| 470–634 | 多角色记忆隔离（P0 审计与不变量）、Reality 输出 Scrub 契约、注入层顺序 | `docs/modules/memory/isolation-and-injection.md` |
| 635–819 | 记忆层一览、短期历史（short_term）、事件流水账（event_log） | `docs/modules/memory/layers-short-term-and-event-log.md` |
| 820–1111 | 情景记忆（episodic_memory）：结构、写入、召回、格式化、衰减、fallback | `docs/modules/memory/layers-episodic.md` |
| 1112–1352 | 中期记忆（mid_term）、用户稳定行为模式（user_identity）、storyline 叙事弧层 | `docs/modules/memory/layers-mid-identity-storyline.md` |
| 1353–1540 | 情绪/表达/认知重评、信息固化 pipeline、他日记与日记上下文、并发保护（locks） | `docs/modules/memory/emotion-fixation-diary-locks.md` |
| 1541–1564 | 感知暂存（pending_perception） | `docs/modules/memory/pending-perception.md` |
| 1565–1624 | 变更记录（2026-05/06 三条） | `docs/archive/memory/memory-md-history/changelog.md`（历史，归档） |
| 1625–1811 | 用户隐性状态（user_hidden_state）：持久化、integrator、Dream 接口、字段规则 | `docs/modules/memory/hidden-state.md` |
| 1812–1971 | 语义向量库、工具已读指纹、用户画像条目模型、改动溯源（provenance_log） | `docs/modules/memory/vectors-profiles-provenance.md` |
| 1972–2025 | G2 粒度删除 API（显式遗忘）、自主记忆更正、角色成长状态 | `docs/modules/memory/forget-and-growth.md` |
| 2026–2102 | MER-09 final repair gate、MER-10 post-gate corrections、identity soak readiness | `docs/archive/memory/memory-md-history/mer-repair-gates.md`（修复门/验收记录，归档） |
| 2103–2156 | Brief 228 角色知识召回边界、Proactive history、Brief 256 agent-task 记忆边界、遗忘级联、2026-11-27 精确轮次删除（current） | `docs/modules/memory/recall-boundaries-and-turn-deletion.md` |
