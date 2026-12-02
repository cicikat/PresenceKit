# config 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 config 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `token-rotation.md` | Token 轮换与配置速查 |
| `配置改进候选.md` | 配置改进候选清单（已归档，指针页；原提案已归档至 `docs/archive/config/配置改进候选.md`） |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- `docs/archive/config/`（2 篇）

## 配置真值

配置真值在仓根 `config.example.yaml`（运行时 `config.yaml` 由它生成，见 `docs/user/` runbook 的生成说明）与 T6 后的工具暴露配置篇（`docs/modules/tools/` 及 contracts 侧）；本包只保留轮换等专题篇。原「配置改进候选」提案已归档至 `docs/archive/config/`。
