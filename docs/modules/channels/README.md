# channels 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 channels 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `channels.md` | 第一轮：手机环境候选 |
| `client-distribution-settings.md` | 消息分发与客户端设置 |
| `fcm-device-feasibility.md` | 317 Android FCM 真机可行性 |
| `mobile-realtime-r2.md` | 手机前台实时分发 R2 |
| `wechat-reference-transport.md` | 腾讯微信 transport（270） |

## 契约

- `docs/contracts/desktop-client-protocol.md`（Desktop client protocol）
- `docs/contracts/device-file-agent-contract.md`（device-file-agent.v1）
- `docs/contracts/external-companion-contract.md`（External Companion contract）

## 历史与过程

- `docs/archive/channels/`（6 篇）

## 跨模块关联

- 功能控制面（feature control）整组文档在 autonomy 模块包 `docs/modules/autonomy/feature-control-*.md`，其中包含与本模块相关的内容（跨模块有效状态面，按 Q10 拍板整组保留在 autonomy，不拆散归还）；本包不复制其正文。
