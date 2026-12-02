# prompt 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 prompt 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `prompt-language.md` | 框架提示词语言（291） |
| `context-continuation-and-sources.md` | docs/prompt-layers.md — Prompt 层结构 |
| `layer-overview-and-tag-gating.md` | 叶层总览（原始构建顺序） |
| `author-note-and-anti-collapse.md` | 层11 Author's Note 内容构成 |
| `token-trimming-and-history-selection.md` | token 裁剪 |
| `layer-boundaries-and-authoring-rules.md` | PromptLayer 与 LLM 边界（R4-A） |
| `structure-origin-and-provenance.md` | 结构定界约定（XML 成对标签） |
| `inspectors-and-ablation.md` | 梦境 Prompt 检视器（Dream Prompt Inspector） |
| `roadmap-and-recent-additions.md` | 待评估：Prompt 层配置化 + 面板调参（Phase 2） |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- `docs/archive/prompt/`（2 篇）

## 跨模块关联

- 功能控制面（feature control）整组文档在 autonomy 模块包 `docs/modules/autonomy/feature-control-*.md`，其中包含与本模块相关的内容（跨模块有效状态面，按 Q10 拍板整组保留在 autonomy，不拆散归还）；本包不复制其正文。
