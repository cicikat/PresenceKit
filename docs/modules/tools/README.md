# tools 模块文档包

> 文档重构全量批（2026-12-02）建立。结构规则见 `docs/STRUCTURE.md`。本包只放 tools 模块的**现行**文档；决策记录、工单与历史已移入归档区，不在此混放。

## 文档地图（现行）

| 文档 | 首个标题/主题 |
|---|---|
| `mcp-server-authoring-template.md` | 已归档（2026-12-02，Q8）：正文见 `docs/archive/tools/mcp-server-authoring-template.md`；原位指针页已随同日删除审计移除 |
| `tool-discovery.md` | 聊天工具按需加载（2026-09-13） |
| `tool-result-pins.md` | 工具结果临时驻留（F7） |
| `safety-gates-and-mcp-auth.md` | 工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 |
| `trigger-paths-and-per-char-hooks.md` | 工具触发路径 |
| `mcp-client.md` | MCP（Model Context Protocol）外部工具客户端（Brief 29 · 4） |
| `file-tools.md` | Brief 171 deployment capability gate |
| `registry-and-probe.md` | 工具注册表与探针（现行小结，2026-12-02 合并重写） |
| `execution-gates-and-toolresult-contract.md` | execute_structured() origin 闸门 |
| `registered-tools-notes.md` / `registry-probe-and-desktop-actions.md` | 已合并归档（指针页）：归档正文已随 2026-12-02 删除审计移出当前树（git 历史可查），现行小结见 `registry-and-probe.md` |

## 契约

本模块暂无单列契约篇；跨模块/跨仓契约见 `docs/contracts/`。

## 历史与过程

- `docs/archive/tools/`（5 篇）
