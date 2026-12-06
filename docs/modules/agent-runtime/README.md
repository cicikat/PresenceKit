# agent-runtime 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 agent-runtime 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `agent-capability-matrix.md` | Agent 能力矩阵（313 · PR-A 基线及 B/C 更新） |
| `agent-runtime-browser-route-matrix.md` | Agent Runtime Browser 路由调用矩阵（Brief 240） |
| `distributed-inference.md` | 分布式推理调用链（工单 300） |
| `document-reading.md` | 长文档阅读与接续（280 / 281） |
| `goal-loop.md` | 持久目标、真实执行回执、委派绑定与失败恢复 |
| `model-presets.md` | docs/modules/agent-runtime/model-presets.md — 多模型 Preset 系统 |
| `runtime-lifecycle.md` | Runtime 生命周期 |

## 契约

- `docs/contracts/agent-runtime-architecture.md`（Agent Runtime Architecture Contract (Brief 229)）

## 历史与过程

- `docs/archive/agent-runtime/`（9 篇）

## 权威关系

本包是导航与本模块现行说明；**Agent Runtime 的架构契约权威在 `docs/contracts/agent-runtime-architecture.md`**，不在本包内。`agent-capability-matrix.md` 是能力清单快照，不是契约权威，读时以契约篇与 `core/agent_runtime/` 现行实现为准。
