# autonomy 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 autonomy 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `autonomy.md` | Signal-first Autonomy |
| `effective-state.md` | 全局有效状态契约（core/control_center，二期补写） |
| `feature-control-mobile-and-daily.md` | 第一轮：手机环境主动行为（current / observe） |
| `feature-control-connectivity-and-chat.md` | 天气查询直连（2026-09-18） |
| `feature-control-memory-and-agent.md` | Brief 203 Memory Event candidate relations |
| `feature-control-settings-and-models.md` | Image upload OCR routing |
| `feature-control-state-and-media.md` | Brief 258 memory dossier consolidation |
| `proactivity-2026-09-12.md` | ﻿# 主动性排查与调整（2026-09-12，partial） |
| `wake-bridge.md` | Wake Bridge P0.5：Durable External Stimulus Inbox |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- `docs/archive/autonomy/`（1 篇）

## 跨模块注记

`feature-control-*` 五件描述的是跨模块的有效状态面（control_center / autonomy 为核心，牵连管理面、模型、记忆等），按 cici 拍板（Q10）整组留在本包不拆散；各节的模块归属见各节标题，相关模块包 README 已加反向链接。
