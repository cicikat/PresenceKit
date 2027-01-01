# dream 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 dream 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `dream-seed-activity.md` | Dream Seed Activity — 梦境预构 |
| `dream.md` | docs/modules/dream/dream.md — Dream System 总览与设计原则 |
| `rpg-dream-mode-design.md` | 跑团梦境模式设计决策（提案） |

## 契约

- `docs/contracts/rpg-dream-api.md`（RPG Dream API v1）
- `docs/contracts/rpg-dream-client-guide.md`（RPG Dream Client API Guide）

## 历史与过程

- 无

## 观察标注

`dream.md` 现约 782 行，接近 STRUCTURE 的 800 行硬上限（二期观察标注，2026-12-02）：再有大段新增时先拆分（候选切点：按子系统节拆至本包），不要继续往本篇堆。


## 单人会话版本 1

`session_spec.resolve` 合并角色偏好、玩法、选角与本次选择。字段来源记录在 sources，显示偏好不进入本场。身份、关系、认知、世界、剧本及其版本在开局确定。镜像保留 mirror 入口，归入自由梦。群梦仍由 Stage 按参与者投影。

| 旧记录 | 兼容读法 |
| --- | --- |
| amnesia / keep_impression | 已存 memory_access 优先，否则遗忘或不留印象用 card_only |
| memory_access | card_only 不取关系。摘要取近期对话与印象，完整快照另取入梦时的情节与中期记忆。现实关系只在延续现实且允许取材时读取，不实时检索 |
| world_layer / lucid_mode | 档内 frozen_world 和清明记录优先。新局还区分知情扮演、知道但不点破、本世界为实 |
| boundary_level | threshold_break 对应数值呈现和解除上限。模拟、呈现、上限可独立调整 |
| cast_performance | 填充身份、相识、取材、认知与回流缺省值，单项选择优先 |
| jailbreak_preset | 单值转有序列表，空列表表示不使用 |

旧档由 current 在内存解析，保留原文。新档保留旧投影与版本化定义。回退前备份完整运行目录，旧版仅在副本上读取兼容字段，保留新版原档以恢复独立选项。分支核对原始作品摘要并沿用存档设置，不复制现实快照。
