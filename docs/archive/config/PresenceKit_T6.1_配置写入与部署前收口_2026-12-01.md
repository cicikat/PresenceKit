> 2026-12-01 执行口径：用户已确认 T6 部署完成，本轮仅收尾，不重新部署；本单收尾后继续 T7 调查与隔离验证，正式切换仍须满足原 T7 门槛。源码修复与只读核对见 [T6.1 报告](../docs/archive/config/migration-cutover-t61.md)。原文的部署前提和阶段限制保留为历史工单。

# T6.1：配置写入准入与 T6 上线前收口

基线：backend main `d8576e8f005e7d1f9fc4e58686432f45679acbdf`（#69）。T5-A/A.1/ID/B/C 已完成且 T5 scoped overlay 已上线；T6 源码已合并，本机/VPS 配置已转换，T6 程序未上线。不要重做 T5，不执行 T7–T9/HINT。本单默认提交、push、merge；不自动部署、重启、修改真实配置或迁移记忆。

## P1 角色卡写入入口没有遵循 T6 校验

证据：`admin/routers/character.py::upload_character` 仅 `json.loads(content)`，随后独占写入；`save_character` 解析 JSON 后直接 `json.dump`，热重载异常被记录为 non-fatal。两者没有调用 `core.tool_exposure.validate_character`。而 `core/character_loader.py::load` 在构造 Character 后调用该校验，旧 `presence_ext.tool_categories` 或非法分路类型会拒绝加载。可导致成功保存的卡随后无法签发 Session、无法恢复或无法正常重载。不是已确认的线上故障。

- 先在当前源码用合成角色卡通过真实 mounted HTTP upload/save 复现：旧别名、错误 categories 类型、未知分路字段；检验返回、文件字节、角色加载、旧有效 Lore/Session 状态。另测合法中文/组合字符/带点 ID 正常保存。
- 在持久化副作用之前复用正式校验所有者 `validate_character`，以 loader 实际消费的顶层 `presence_ext` 为准；非法输入返回稳定 422，已有卡字节、缓存、registry、活跃角色/绑定均不变，新卡不产生文件。审查 JSON 卡顶层/非 mapping presence_ext 的明确合同，不引入隐式转换或回退。
- 追踪新建模板、其他真实写卡/导入接口及 config 写入入口，确认不会重新引入旧字段；仅迁移实际有问题的消费者。禁止让运行时自动调用旧转换脚本；旧备份/旧导入需要用户明确执行离线转换。
- 检查 `core/tool_exposure.resolve` 既有 character_load_failed fail-soft 的调用链。配置错误必须 fail closed；若一般角色加载失败能绕过角色暴露限制，先通过真实 schema/执行测试证实，再最小修复，不另起权限系统。不把既有 fail-soft 直接认定为已发生越权。

## P1 T6 上线准入（调查/隔离演练，本单不授权部署）

- VPS 仍运行 T5 overlay 的旧 T6 reader/writer，真实配置已换新格式；重新核对 12 个已管理文件及备份 hash，检测旧管理面是否重写旧字段、后续用户编辑。禁止覆盖后续编辑或对新语义 info-only 重跑旧语义转换。
- 对真实配置与全部角色在隔离的 T6 最终候选程序上重新验证 48 个 global/role/path 组合；进一步验证实际 schema/可执行权限，显式 tools、excludes、preset/MCP、动态设备撤权、owner-input A/C 分离、stop 和 frozen ID。不得将类别列表等价冒称执行授权等价。
- 复核 T5 scoped overlay（包括 4 项合并、2 项私有历史补丁）与候选 T6 文件，精确列出部署/回滚文件及哈希；不可全量 checkout main。保留原 T5 程序和 T6 前配置对应恢复点；切回旧程序时确认配置兼容，若必须恢复旧配置则检查后续修改和原字节。
- 使用现有 inventory 对 T6 新 schema 的真实恢复副本做完整只读/零外发初始化，全部角色及 SQLite 检查；历史 T5 快照按相应源码版本恢复，若需升级则在副本上执行离线 T6 转换并重新验证，不在 loader 增加旧字段兼容。
- 准备独立部署申请：停机窗口、备份/配置/程序回滚点、实际源码 hash、候选初始化及上线后健康/设置写入只产生新 schema 验证。若需实际数据或生产改动，明确报告阻塞，等待用户另行授权。若无生产权限不声称已上线。

## 验收

1. 旧代码真实 HTTP 负例复现，修复后原断言通过；合法卡、T5 ID/旧根防复活、恢复/角色绑定不退化。
2. T6 原有工具权限及配置测试、架构、双 Python full CI、Browser/Offline 按新 SHA 验证；若修改跨端合同再跑固定三仓合同。无新增 facade/adapter/fallback、白名单、skip 或降低断言。
3. T5 状态不回退；T6.1 合并与线上部署分别记账。T7 只允许只读调查，不切换召回或改真实事件数据。HINT 冻结。
4. 记录 actual vs inferred、测试范围、尚未验收项；私有数据、密钥、路径与原始 manifest 不入库。
