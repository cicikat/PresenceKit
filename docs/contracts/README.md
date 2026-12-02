# 契约区（docs/contracts）

跨模块/跨仓的现行契约放这里：字段、协议、fixture、版本与兼容承诺。规则见 `docs/STRUCTURE.md`。单一权威：同一契约只在这里有一份权威版，其他位置只能留指针。

状态（2026-12-02 全量批）：已迁入下列契约篇。原 `docs/three-repo-interface-catalog.md`（1562 行）的编号合同正文（§1–§9）拆入 `three-repo/` 子目录；其按日期追加的台账条目已归档至 `docs/archive/system/interface-catalog-ledger/`。

## 单篇契约

| 文档 | 来源模块 | 首个标题/主题 |
|---|---|---|
| `docs/contracts/agent-runtime-architecture.md` | agent-runtime | Agent Runtime Architecture Contract (Brief 229) |
| `docs/contracts/api-reference.md` | 跨模块/系统级 | 后端 API 参考 |
| `docs/contracts/backend-integration.md` | 跨模块/系统级 | 后端集成契约（跨仓共用字段） |
| `docs/contracts/character-files-and-agent-autonomy.md` | companion/character | 单角色文件、自有空间与 Agent 自主能力（现行合同） |
| `docs/contracts/coplay-device-contract.md` | coplay | 292-B：陪玩设备采集合同 v1 |
| `docs/contracts/desktop-client-protocol.md` | channels | Desktop client protocol |
| `docs/contracts/device-file-agent-contract.md` | channels | device-file-agent.v1 |
| `docs/contracts/external-companion-contract.md` | channels | External Companion contract |
| `docs/contracts/owner-turn-api.md` | conversation | Owner Turn API v1 |
| `docs/contracts/protocol-compatibility-workflow.md` | 跨模块/系统级 | Cross-repository protocol compatibility |
| `docs/contracts/rpg-dream-api.md` | dream | RPG Dream API v1 |
| `docs/contracts/rpg-dream-client-guide.md` | dream | RPG Dream Client API Guide |
| `docs/contracts/session-scope-contract.md` | companion/character | T4 当前实现与验收边界（2026-11-25，partial） |
| `docs/contracts/v1-release-contract.md` | 跨模块/系统级 | v1 发布契约 |
| `docs/contracts/visual-perception.md` | companion/character | 视觉观测生产者契约 |
| `docs/contracts/xiaohongshu-continuation.md` | integrations | 小红书续读合同 |

## 三仓接口契约（原 three-repo-interface-catalog 编号正文拆分）

| 文档 | 首个标题/主题 |
|---|---|
| `docs/contracts/three-repo/system-boundaries-and-authority.md` | 1. 系统边界与权威来源 |
| `docs/contracts/three-repo/transport-and-http-catalog.md` | 2. 共同传输规则 |
| `docs/contracts/three-repo/request-response-contracts.md` | 4. 核心请求/响应合同 |
| `docs/contracts/three-repo/desktop-websocket-and-mobile-interfaces.md` | 5. 桌面 WebSocket 与 Tauri IPC |
| `docs/contracts/three-repo/settings-observability-and-self-audit.md` | 7. 设置面、观测面和功能闭环 |
| `docs/contracts/three-repo/maintenance-rules.md` | 9. 维护规则 |
