# 跨模块/系统级 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 跨模块/系统级 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `backend-upgrade-recovery.md` | 后端升级与恢复 |
| `dev-environment.md` | docs/modules/system/dev-environment.md — Windows Agent 开发与验证环境 |
| `fresh-clone-testing.md` | docs/modules/system/fresh-clone-testing.md — 新用户开箱测试姿势 |
| `release-guide.md` | 三仓 Release 制作指南 |
| `testing-and-merge.md` | 测试与合并约束（**管流程纪律**：选测、证据、提交与合并规则） |
| `testing-matrix.md` | 后端测试矩阵（**管矩阵**：各子系统测什么、覆盖到哪） |
| `three-repo-doc-index.md` | PresenceKit 三仓文档总索引（已退役，指针页；原文归档至 `docs/archive/system/three-repo-doc-index-2026-09-19.md`） |
| `v1-cold-start-single-user-deployment.md` | v1 冷启动与单用户部署 |
| `v1-release-readiness.md` | v1 发布就绪度 |

## 契约

- `docs/contracts/api-reference.md`（后端 API 参考）
- `docs/contracts/backend-integration.md`（后端集成契约（跨仓共用字段））
- `docs/contracts/protocol-compatibility-workflow.md`（Cross-repository protocol compatibility）
- `docs/contracts/three-repo/system-boundaries-and-authority.md`（1. 系统边界与权威来源）
- `docs/contracts/three-repo/transport-and-http-catalog.md`（2. 共同传输规则）
- `docs/contracts/three-repo/request-response-contracts.md`（4. 核心请求/响应合同）
- `docs/contracts/three-repo/desktop-websocket-and-mobile-interfaces.md`（5. 桌面 WebSocket 与 Tauri IPC）
- `docs/contracts/three-repo/settings-observability-and-self-audit.md`（7. 设置面、观测面和功能闭环）
- `docs/contracts/three-repo/maintenance-rules.md`（9. 维护规则）
- `docs/contracts/v1-release-contract.md`（v1 发布契约）

## 历史与过程

- `docs/archive/system/`（33 篇）
