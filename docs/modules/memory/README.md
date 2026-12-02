# memory 模块文档包

> 文档重构试点（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 memory 模块的**现行**文档；决策记录、工单、审计与历史已移入 `docs/archive/memory/`，不在此混放。

## 职责

记忆子系统：证据台账（Memory Event / evidence ledger）、短期历史、事件流水账、情景记忆、中期记忆、用户画像与隐性状态、固化 pipeline、召回（含 T7 统一召回后的现行口径）、遗忘与精确删除、多角色记忆隔离。

## 边界

- 管：记忆的写入准入、存储分层、召回与注入顺序、遗忘/删除语义、记忆相关的可观测口径。
- 不管：prompt 其他层的组装（prompt 模块）、调度时机（scheduler 模块）、工具暴露配置（tools 模块）；与这些模块的交界只引用对方文档，不复制其内部细节。

## 依赖

- 被依赖：conversation、companion/character、dream（读取隐性状态快照）、proactivity 等以本包描述的记忆层为输入。
- 依赖：character-session 的角色作用域（`uid + char_id`）作为一切记忆读写的前提。

## 文档地图（现行）

| 文档 | 内容 |
|---|---|
| `overview-and-dossiers.md` | 卷首现行口径（工单 288 等）、Character topic dossiers、资料接续回执、API 思考存档与记忆隔离 |
| `evidence-ledger.md` | Memory Event 01–10：evidence ledger schema、dual-write、lineage、T7-C 召回切断、legacy 迁移与遗忘语义、repairs |
| `isolation-and-injection.md` | 多角色记忆隔离不变量、Reality 输出 Scrub 契约、注入层顺序 |
| `layers-short-term-and-event-log.md` | 记忆层一览、短期历史、事件流水账 |
| `layers-episodic.md` | 情景记忆：结构、写入、召回、格式化、衰减、fallback |
| `layers-mid-identity-storyline.md` | 中期记忆、用户稳定行为模式、storyline 叙事弧层 |
| `emotion-fixation-diary-locks.md` | 情绪与认知重评、信息固化 pipeline、日记上下文、并发保护 |
| `pending-perception.md` | 感知暂存两阶段提交 |
| `hidden-state.md` | 用户隐性状态：持久化、integrator、Dream 接口、字段规则 |
| `vectors-profiles-provenance.md` | 语义向量库、工具已读指纹、用户画像条目模型、改动溯源 |
| `forget-and-growth.md` | G2 粒度删除 API、自主记忆更正、角色成长状态 |
| `recall-boundaries-and-turn-deletion.md` | 角色知识召回边界、agent-task 记忆边界、遗忘级联、精确轮次删除 |
| `character-memory-dossiers.md` | Character memory dossiers（原 `docs/character-memory-dossiers.md` 逐字迁入） |

## 契约

本试点范围内，分类未单列 memory 的独立契约篇；跨模块/跨仓契约区在 `docs/contracts/`（本批为空骨架，见其 README）。dossiers 的格式面在 `character-memory-dossiers.md` 与 `overview-and-dossiers.md` 中，后续契约批再决定是否抽出单篇。

## 历史与过程

- 决策记录、T7 切断记录、审计、工单与交接：`docs/archive/memory/`
- 原 `docs/memory.md` 的历史节（Path truth census、变更记录、MER 修复门）：`docs/archive/memory/memory-md-history/`

## 跨模块关联

- 功能控制面（feature control）整组文档在 autonomy 模块包 `docs/modules/autonomy/feature-control-*.md`，其中包含与本模块相关的内容（跨模块有效状态面，按 Q10 拍板整组保留在 autonomy，不拆散归还）；本包不复制其正文。

## 读法注记

`evidence-ledger.md` 中的「Memory Event 01–10」是**现行结构说明**（evidence ledger 的现行 schema），不是历史记录；历史迁移与切断过程在 `docs/archive/memory/`。
