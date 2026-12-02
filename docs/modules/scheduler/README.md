# scheduler 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 scheduler 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `reminder-target.md` | 提醒对象（272 A） |
| `overview-and-ambient-triggers.md` | docs/scheduler.md — 调度器设计 |
| `main-loop-and-proactive-ledger.md` | 主循环 |
| `state-machine-gating-and-policy.md` | 触发状态机（Phase 2 Step 1） |
| `r2-delivery-and-pipeline-injection.md` | R2-A（2026-06-10）+ R2-B（2026-06-11）+ R2-C（2026-06-11）+ R2-D（2026-06-11） |
| `trigger-catalog-and-cooldown.md` | 完整触发器列表与冷却时间 |
| `observability-dnd-and-sensors.md` | 主动触发 Prompt 可观测性（admin-panel-round6） |
| `trigger-authoring-and-cold-start.md` | 新增触发器规范 |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- `docs/archive/scheduler/`（2 篇）
