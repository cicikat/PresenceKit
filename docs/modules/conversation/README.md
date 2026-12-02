# conversation 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 conversation 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `assistant-turn-sink.md` | 触发器统一写入与广播 — 设计文档（Phase 1） |
| `chat-recovery-stream-56.md` | 聊天恢复与正文清理（工单56，2026-11-15） |
| `conversation-calendar.md` | 对话日历统计 |
| `interaction-event-model.md` | docs/modules/conversation/interaction-event-model.md — Interaction / Event Envelope Model |
| `media-continuity-2026-09-13.md` | 上传资料回读与跨轮接续 |
| `owner-chat-main-chain.md` | owner 对话主链（core/owner_chat 四阶段，二期补写） |
| `post-process.md` | 回合后处理（core/post_process 两段式与慢队列，二期补写） |
| `reply-boundaries.md` | 普通回复的句号分段 |

## 契约

- `docs/contracts/owner-turn-api.md`（Owner Turn API v1）

## 历史与过程

- `docs/archive/conversation/`（5 篇）

## 主链说明

owner 对话主链（`core/owner_chat/`）的现行说明见本包 `owner-chat-main-chain.md`（二期补写）；回合后处理（`core/post_process/`）见本包 `post-process.md`。
