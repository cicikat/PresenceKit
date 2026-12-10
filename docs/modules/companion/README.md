# companion/character 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 companion/character 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

> 分组读法（二期整理，只改本 README 地图，不动各篇）：**感知**——audio-perception、ime-ingest、screen-observation；**生活记录**——life-records（原 food-memory、quote-notebook 已于 P1-E 退役并迁入归档区，饮食偏好/约束走统一事实 `core/memory/unified_facts.py` + `core/task_routing.py`，原话收藏走创作空间 `core/studio_spaces.py` `quote_collection` 模板；finance-ingest 已于 2026-12-10 工单 D 删除，原文见 docs/archive/companion/finance-ingest-removed-2026-12-10.md）；**表达与舞台**——affective-engine、perform-mapping、thinking-voice、stage、character-cleanup。下表仍按文件名排列，查篇用表、理解结构看分组。

| 文档 | 首个标题/主题 |
|---|---|
| `affective-engine.md` | 事件驱动的情绪与表达（2026-10-25） |
| `audio-perception.md` | 语音识别与听觉印象（Brief 253.6 + 工单 260） |
| `character-cleanup.md` | 角色删除与恢复 |
| `finance-ingest.md` | 330 财务候选账本 v1（2026-12-10 工单 D 已删除，见 docs/archive/companion/finance-ingest-removed-2026-12-10.md） |
| `ime-ingest.md` | IME 输入观察、编辑事件与主动关心 |
| `life-records.md` | 生活记录 v1 |
| `perform-mapping.md` | docs/modules/companion/perform-mapping.md — 句级表演意图映射（Brief 20） |
| `screen-observation-2026-09-12.md` | 角色按需截图（2026-09-12，partial） |
| `stage.md` | docs/modules/companion/stage.md — Multi-Character Stage |
| `thinking-voice.md` | 角色心声文风（2026-09-11） |

## 契约

- `docs/contracts/character-files-and-agent-autonomy.md`（单角色文件、自有空间与 Agent 自主能力（现行合同））
- `docs/contracts/session-scope-contract.md`（T4 当前实现与验收边界（2026-11-25，partial））
- `docs/contracts/visual-perception.md`（视觉观测生产者契约）

## 历史与过程

- `docs/archive/companion/`（3 篇，含已退役 `food-memory.md`、`quote-notebook.md`）
