# 文档索引

> 文档重构已于 2026-12-02 完成全量迁移：全部文档按「模块归属 × 生命周期」重新组织，结构规则见 [STRUCTURE.md](STRUCTURE.md)。迁移时在旧路径留下的指针页已于同日删除审计中一并移出当前树，旧路径内容可通过 git 历史找回。
> 旧索引（最后修改 2026-09-21）已随删除审计移出当前树（git 历史可查），其中对个别文档的状态注记（如拟议合同未上线、A 冻结/B/C current 等）如需参考请查 git 历史版本。

[已知问题](known-issues.md) · [跨模块待验收事项](modules/system/open-observations.md)

## 按模块找（现行文档包 / 历史归档）

| 模块 | 现行文档包 | 历史归档 |
|---|---|---|
| 跨模块/系统级 | [modules/system/](modules/system/README.md)（9 篇现行） | [archive/system/](archive/system/README.md)（6 篇） |
| agent-runtime | [modules/agent-runtime/](modules/agent-runtime/README.md)（6 篇现行） | [archive/agent-runtime/](archive/agent-runtime/README.md)（2 篇） |
| memory | [modules/memory/](modules/memory/README.md)（13 篇现行） | [archive/memory/](archive/memory/README.md)（3 篇） |
| scheduler | [modules/scheduler/](modules/scheduler/README.md)（8 篇现行） | [archive/scheduler/](archive/scheduler/README.md)（1 篇） |
| tools | [modules/tools/](modules/tools/README.md)（10 篇现行） | [archive/tools/](archive/tools/README.md)（2 篇） |
| prompt | [modules/prompt/](modules/prompt/README.md)（9 篇现行） | [archive/prompt/](archive/prompt/README.md)（0 篇） |
| companion/character | [modules/companion/](modules/companion/README.md)（10 篇现行） | [archive/companion/](archive/companion/README.md)（3 篇） |
| conversation | [modules/conversation/](modules/conversation/README.md)（8 篇现行） | [archive/conversation/](archive/conversation/README.md)（0 篇） |
| autonomy | [modules/autonomy/](modules/autonomy/README.md)（9 篇现行） | [archive/autonomy/](archive/autonomy/README.md)（1 篇） |
| dream | [modules/dream/](modules/dream/README.md)（3 篇现行） | [archive/dream/](archive/dream/README.md)（0 篇） |
| coplay | [modules/coplay/](modules/coplay/README.md)（1 篇现行） | [archive/coplay/](archive/coplay/README.md)（0 篇） |
| activities | [modules/activities/](modules/activities/README.md)（7 篇现行） | [archive/activities/](archive/activities/README.md)（0 篇） |
| channels | [modules/channels/](modules/channels/README.md)（5 篇现行） | [archive/channels/](archive/channels/README.md)（0 篇） |
| integrations | [modules/integrations/](modules/integrations/README.md)（3 篇现行） | [archive/integrations/](archive/integrations/README.md)（0 篇） |
| embodiment/device | [modules/embodiment/](modules/embodiment/README.md)（1 篇现行） | [archive/embodiment/](archive/embodiment/README.md)（0 篇） |
| security | [modules/security/](modules/security/README.md)（3 篇现行） | [archive/security/](archive/security/README.md)（0 篇） |
| config | [modules/config/](modules/config/README.md)（1 篇现行） | [archive/config/](archive/config/README.md)（1 篇） |
| data | [modules/data/](modules/data/README.md)（4 篇现行） | [archive/data/](archive/data/README.md)（3 篇） |

## 跨模块区

- [contracts/](contracts/README.md)：跨模块/跨仓现行契约单一权威区（24 篇，含三仓接口契约 `contracts/three-repo/`）。
- [user/](user/README.md)：面向使用者的部署与运维文档（3 篇）。
- [other/](other/README.md)：「其他」兜底区——归属待定的文档暂存于此，逐篇有理由记录。

## 入口文件（仓根，位置未动）

- [AGENTS.md](../AGENTS.md)：任务入口、强制规则与关键文件速查。
- [ARCHITECTURE.md](../ARCHITECTURE.md)：系统全貌与主 pipeline。
- [README.md](../README.md) / [README.zh-CN.md](../README.zh-CN.md)：项目门面。
- `DESIGN.md`：已废弃（cici 拍板 Q2，2026-12-02）。文件不在仓内，入口文件中的引用已在二期清理；现行文档中仅保留历史出处注记（如 stage.md 的决策来源标注）。

## 有意未迁移（原地保留）

- **admin（管理面板）冻结区 28 篇**：管理面板代码正在拆分，其文档原地未动，等拆完再按同一体系处理。
- **分类待定的临时工单 7 篇**：仓库主人自用的工作文件，原地未动。
- `.claude/`、`.github/` 下的协作/工具文件：原地未动。
- 非文档资产（bundled 种子/模板、tests fixtures、requirements、字体许可证）：随代码原地保留。
