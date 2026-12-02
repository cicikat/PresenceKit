# security 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 security 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `intent-grounding.md` | 安全补丁验收 Checklist(通用模板) |
| `security.md` | 鉴权模型（SEC-AUTH-2：Scoped Tokens） |
| `security_model.md` | 工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- 无

## 两篇分工

`security.md` 管**鉴权实现**（token、scope、profile，代码 `admin/auth.py`、`admin/scopes.py`、`admin/token_registry.py`）；`security_model.md` 管**信任边界与安全模式**（谁可信、执行权限边界）。改鉴权代码读前者，改权限/边界设计读后者，不要混用。
