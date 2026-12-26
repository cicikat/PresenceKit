<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 527–679 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## Brief 171 deployment capability gate

`core/deployment_capabilities.py` is the central policy seam for
`deployment.mode`. In `remote_server`, `device_shutdown`, `device_sleep`,
`exit_yandere`, workspace CRUD/undo, and `process_run` are removed from
schema/probe exposure and fail closed through direct `execute()` as well.
`fs_list` / `fs_read` remain in schema so the same character can read this
process's backend files after redaction; path-level guards still reject
user-PC external paths with `disabled_remote_server_local_capability`.
The decision is process configuration only; callers cannot widen it through
request fields or prompt text.

Desktop action tools remain client capabilities. In remote mode they require
an online desktop WebSocket and a successful ack; server-local file fallback
is disabled. `GET /observability/deployment-capabilities` reports the redacted
logical status and recent ack time.

## fs 只读浏览工具（Brief 31；工单 256 B current）

文件：`core/tools/fs_browse.py`。`fs_list` / `fs_read` 仍是只读。写入面不是单一出口：
toybox 兼容入口、self 通用文件、workspace 突变、chat artifacts、记忆修订、花园、硬件与
`manage_self_capability` 都是独立写路径。per-char self 写工具与 AGENT.md 属 256 D current。
合同见 [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)。

默认两条路径都不含 `fs`；需要在 `tool_exposure.path_a/path_c` 或对应角色覆盖中明确加入。
Path A 开启后 QQ、desktop、mobile 共享同一只读浏览能力。principal 由
`execute_structured(user_id=, char_id=)` 冻结传入；模型参数里的 `user_id` /
`uid` / `char_id` / `owner` / `realm` 一律 `grant_principal_mismatch`。

```yaml
fs_access:
  enabled: false                  # 旧总开关：未写 external_read 时沿用它控制外部读
  backend_read: true              # 本进程仓库/配置/日志/内部文件；省略则默认开
  external_read: false            # 本机普通文件；省略时跟随 enabled
  allow_roots: []                  # 外部发现提示与相对路径解析根，不是唯一准入
  max_read_chars: 12000           # 脱敏后的单次截断
  max_list_entries: 100
  max_read_seconds: 5
```

- **backend 与 external 独立解析**：仓库根、`data/` 沙盒根、`config.yaml` 是 backend；
  其余本机普通文件是 external。显式 `backend_read: false` / `external_read: false`
  仍生效。旧 `enabled: true` 在未写 `external_read` 时打开外部读。
- **allow_roots 不是唯一准入**：绝对路径的普通外部文件只要 OS 允许即可读，不必落在
  allow_roots 内。相对路径仍按 allow_roots 解析；多根命中同一相对名返回
  `path_not_found`。省略 path 的 `fs_list` 只返回发现提示，不枚举全盘。
- **隔离仍在**：取消的是整类 `data/` / 项目目录封禁，不是 owner/char/realm 隔离。
  其他角色桶、Dream 树、auth token 库、self_meta 审计库分别返回
  `cross_char_denied` / `cross_owner_denied` / `dream_isolation_denied` /
  `credential_store_denied` / `audit_store_denied`。列目录时隐藏隔离子项。
- **统一脱敏**：`core.sensitive_redaction` 先于截断、分页、模型出口和可读缓存。
  失败返回 `sensitive_redaction_failed`，不退回原文。私钥/密码库/浏览器凭据库按
  类型与内容拒绝（`high_risk_secret_denied` / `credential_store_denied`），禁止
  `token` 子串误杀 `tokenizer.py` 这类源文件。
- **路径形态**：UNC `unc_network_denied`；ADS `ads_denied`；设备名
  `device_path_denied`；symlink/junction/reparse `reparse_denied`。读后 `st_size`
  变化视为并发替换，返回 `path_not_found`。
- **限额**：单次 12_000 字符（硬上限 32_000）、文件 5 MiB（硬上限 8 MiB）、
  列 100 条/深度 2（硬上限 200/3）、耗时 5s（硬上限 15s）。超限返回稳定拒绝码；
  列表截断行含 `list_limit_exceeded`。`fs_read` 的 `offset` 是脱敏后的字符分页。
- **文件类型**：已知文本扩展名走 UTF-8/GBK；未知扩展名先做受限文本检测（含 NUL
  则拒绝）；`.docx`/`.doc` 走既有 `parse_file_bytes`；其余非文本
  `unsupported_file_type`。不承诺任意二进制均可理解。
- **remote_server**：schema 仍暴露 fs，以便读本进程 backend；外部本机路径拒绝。
- **探针默认不覆盖 fs 类**：默认 Path A 是 info/desktop。
- **工具权限**：`fs` 默认开放，可手动关闭。
- **action_trace**：`trace_args: ["path"]`，收口在 `execute_structured()`。
- **观测**：`GET /observability/backend-read`（`state.read`）返回 configured/
  effective、关闭原因、脱敏版本与计数；不含正文、秘密或完整路径。
- **不做什么**：写入/删除/移动；`fs_search`/grep；全盘枚举；把 fs 升级为写工具。

## 角色自有文件工具（工单 256 D current）

文件：`core/character_self.py`（存储）+ `core/tools/character_self.py`（注册）。
`self_list` / `self_read` / `self_create` / `self_update` / `self_move` / `self_delete` /
`self_restore` 操作 Reality `owner+char` 桶，相对路径只落在
`character_self_root`。`manage_self_capability` 是 overlay grant，不是这个文件空间。

```yaml
self_access:
  max_file_bytes: 262144
  max_total_bytes: 8388608
  max_files: 200
  max_revisions: 20
  revision_ttl_days: 14
  max_trash: 50
  trash_ttl_days: 30
  max_list_entries: 100
  max_list_depth: 2
  max_read_chars: 12000
  agent_md_chars: 2000            # self/AGENT.md 注入预算，硬上限 4000
```

- **默认授予、管理员可撤**：无 `grant.json` 时 `allowed=true`；`set_grant(allowed=false)`
  后所有操作返回冻结码 `self_revoked`。不依赖 danger 模式。
- **相对路径**：绝对路径、`..`、UNC、ADS、设备名、`.tmp` 以及 `revisions`/`trash`/
  `audit.jsonl`/`quota.json`/`grant.json` 分别返回 `self_escape_denied` /
  `unc_network_denied` / `ads_denied` / `device_path_denied` / `self_path_denied`。
  指向 `self_meta` 为 `audit_store_denied`；指向其他角色、workspace、Dream 或系统文件为
  `self_escape_denied`。symlink/junction/reparse 为 `reparse_denied`；hardlink 逃逸拒绝。
- **写入**：每桶 `uid:char_id` `threading.RLock` + `safe_write_*` + `expected_revision`
  CAS（冲突 `revision_conflict`）。move 同时校验源/目标；目标覆盖必须 `overwrite=true`
  且带 `dest_expected_revision`。删除进有界回收站，按 revision 恢复；self 内删除不要求
  每次用户确认。配额耗尽 `quota_exhausted`，不静默删现文件。
- **创建可执行文本 ≠ process grant**：`.py`/脚本只是文本；执行仍走 Runtime process。
- **脱敏**：`self_read` 先 `inspect_high_risk` 再 `redact_for_export`，失败拒绝不退原文。
- **remote_server**：可写本进程 self 桶；不因此获得用户电脑外部写或 process。
- **工具权限**：category `self` 默认开放，可手动关闭。
- **结构化资料库 `self_db_*`（T2）**：每个 owner+char 桶一个 SQLite（`character_self_db()`，位于 self 文本根之外，`self_*` 读不到）。
  不开放原始 SQL：标识符正则 `^[A-Za-z_一-鿿][\w一-鿿]{0,31}$`（表名另不得以 `_` 开头）加双引号，值全部参数绑定；
  列类型 text/number/bool/date；`where` 支持 eq/ne/gt/lt/contains/in，update/delete 必填 where；单次插入 ≤50 行、
  查询 ≤50 行；配额：表 ≤20、每表行 ≤5000、文件 ≤ `self_access.max_total_bytes`，超限 `quota_exhausted` 并回滚、不静默删。
  `self_db_drop_table` 把表改名进回收区（`_trash_<ts>_<table>`），按 self 的 trash TTL/上限清理。权限与 `self_*` 同一 grant
  （`self_revoked` 全部冻结），写工具在 autonomy `_SANDBOXED_WRITE_TOOLS`，群聊禁用。审计复用 self 审计（操作、表名、行数，不含行内容）；
  观测 `GET /observability/character-self` 的 `self_db`（表名、列数、行数、文件大小、回收数）。
- **自制工具（T3，声明式配方）**：`self_tool_define` / `self_tool_list` / `self_tool_run`（category `self`，`core/self_tool_recipes.py`）。
  配方存 `self/tools/<name>.json`（复用 self 的 revision/trash/配额/审计），不执行任意代码、不碰 `process_run`。
  步骤限制与重新校验规则见 [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)；
  `load_tools_self` 入口描述会附「你做过的工具：…」（最多 10 个，读 `self/tools/` 目录）。上限 20 个配方。
- **AGENT.md 可见性**：`self_create`/`self_update` 描述写明 AGENT.md 作用与 2000 字预算；`self_list` 在根目录无 AGENT.md 时返回 `hint`（提示不是错误）。
- **autonomy**：写工具在 `_SANDBOXED_WRITE_TOOLS`；仍须显式 allowlist `enabled`。
- **观测**：`GET /observability/character-self`（`state.read`）返回配额余量、grant
  revision、文件计数、最近操作元数据、AGENT.md 注入状态（无正文）和 legacy toy
  迁移计数；不含私有正文、秘密或绝对路径。
- **AGENT.md**：`self/AGENT.md` 是角色自写工作习惯，不是仓库 `AGENTS.md`，也不是
  grant 入口。聊天 / autonomy / 日记副链复用同一 scoped 快照；本轮冻结，修改下一轮
  生效。层 `6i_self_agent_md`，预算 2000 / 硬上限 4000，`_drop_priority=75`。

### 角色自查与记忆修订

私聊或获准的自主循环可以调用 `inspect_runtime`。默认返回本轮绑定的主对话路由（如有）、
角色当前配置、上传图片的辅助视觉模型、部署方式和本次启动时间。辅助模型不代表发言模型。
再次指定 `section` 查询详情，`models` 每页两条，`vision` 每页四条，按条目数增加 `offset`。
服务器仅显示主机和端口。`starts` 保留最近 32 次后端启动时间，无法推断停机原因。
`changes` 只读本机 Git 最近六条非合并提交的摘要，不代表实际加载的版本。

- `inspect_profile` 每页三项，读取本角色持有的用户资料原值。`edit_profile` 按字段名、精确旧值、
  新值和依据修改基础字段或已有的重要事实。事实保留原标签与时间。资料修改和历史读取沿用 self 授权。
- `self_update` 和 `edit_profile` 先在当前角色与用户的私有 self_meta 下追加
  `memory_edits.jsonl`。每笔记录包含时间、定位和前后值。笔记按字符偏移保存去掉共同前后缀的片段。
  写入后追加对应的 `applied` 标记。缺少标记时应先核对原文件，不能假定写入成功或失败。
- `inspect_memory_edits` 在日志末尾 4 MiB、最多 200 行内逐条查看已确认的修改，按 `offset` 翻页。
  返回值脱敏并截断，完整差异保留在私有日志。恢复资料时先核对现值，再交换前后值调用
  `edit_profile`。恢复笔记时先读取最新版本，仅在对应片段仍匹配时反向替换并调用 `self_update`。
  自动抽取、删除、情景记忆修订和旧版恢复沿用各自机制，不进入这份日志。

### 角色提醒（256 E current）

有到期/重复语义的提醒归 Runtime scheduler；无时间的自由笔记放 self。往 self
文件里写“明天提醒”不会隐式建定时任务。

- **工具**：`list_reminders` / `get_reminder` / `add_reminder` / `update_reminder` /
  `cancel_reminder` / `restore_reminder`。category `schedule`（原 `info`），写工具不经 danger 闸。
  frozen uid/char 由 dispatcher 注入；模型 JSON 指定 principal 返回
  `grant_principal_mismatch`。角色靠 `schedule_id` + `expected_revision` 操作，
  不靠文字匹配删除。内部 `task_id` 只关联 Task Manager lease，不出现在角色投影。
- **生命周期**：CAS 更新；cancel 停止未来提醒并可恢复；restore 生成新的可运行
  lease，不能复活已完成那一次。到期投递前复核 revision/取消；已进入发送标
  in-flight，已发送不能撤回。重复提醒每轮新 task，避免完成后再旁路发送。
- **权威**：live 查询只读 Runtime store；legacy `reminders.json` 仅档案/迁移源。
  迁移脚本 `scripts/migrate_legacy_reminders.py`：dry-run 默认，归属冻结一次，
  已完成/取消不重新调度，回滚不覆盖较新 Runtime 行。
- **autonomy**：reminder 写工具在 `_SANDBOXED_WRITE_TOOLS`，仍须显式 allowlist。
- **观测**：`GET /observability/character-reminders`（`state.read`）返回状态计数、
  revision、到期、重复种类和 legacy 迁移计数；不含正文、秘密或绝对路径。
- **prompt**：层 `5.2_reminders` 读本角色 Runtime 安全投影；新加即可见。
- **时间**：`remind_at` 按后端本机本地 naive datetime 解析，不附加时区；过去的 `HH:MM`
  滚到明天，无年份的 `MM-DD HH:MM` 若已过则滚到明年。

---

