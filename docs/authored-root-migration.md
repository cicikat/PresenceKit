# Authored 根迁移 dry-run

`scripts/authored_root_migration_dry_run.py` 是 C1.3 检查步骤，用于检查安装中是否仍有位于旧位置的私有 authored 资产。它是只读操作：不会复制、移动、删除、覆盖或创建 authored 资产，没有 `--apply` 选项，也不会创建迁移 marker。

在后端仓库根目录运行：

```powershell
python scripts/authored_root_migration_dry_run.py
python scripts/authored_root_migration_dry_run.py --json-output migration.json --markdown-output migration.md
python scripts/authored_root_migration_dry_run.py --fail-on-diverged --fail-on-invalid
```

对于隔离的升级 fixture，`--repo-root`、`--userdata-root` 和 `--legacy-root` 可显式选择安装根目录。报告路径始终使用根别名（`userdata/...`、`legacy/...`、`repo/...`），不会使用普通私有绝对路径。报告只包含 ID、大小、哈希、校验 metadata 和字段完整性，不包含 authored 文本、token、密码、模型内容、音频或视频。

## Resolver 对齐与 manifest

JSON schema 版本为 `presencekit.authored-root-migration-dry-run.v1`。每个资源同时包含候选路径与哈希、等价于生产环境的有效来源、活动引用类型、完整性、状态、建议和原因。文件与 package 的优先级由 `core.authored_asset_resolver` 负责；Dream preset ID 使用 `core.asset_registry` 的稳定映射，包括中文 stem。

扫描范围包括 cards、按角色划分的 authored 文件（notes、traits/activity、voice、knowledge、letter samples）、模块化及合并后的 Reality lorebook/jailbreak 资产、Dream preset/world package/scenario、贴纸及 packs、头像、Live2D/3D package、公共 seed/template 根目录、生成的 memeval residue，以及配置和所有角色 active-asset 引用。旧 scenario 从正式 DataPaths 历史 accessor 定位，只扫描 loader 接受的 `.yaml`，用其 ID/结构验证；不会搬整个 data/dream。大型二进制文件以流式方式计算 SHA-256，不会被解码。绝对外部引用只标 BLOCKED，不擅自将公共模型或前端本地模型认作后端私有资产。

同一逻辑文件或 package 以 `userdata` 为优先。只有 legacy-only 资源才可能在未来迁移计划中成为复制候选；资源发生 divergence 时始终需要人工复核。`bundled/` 是发行版拥有的公共 seed/template 素材，永远不是迁移候选。旧的 `characters/`、`content/`、`defaults/` 和 `examples/` 路径在一个发行周期内仍作为 compatibility-only reader；本 dry-run 永远不会删除私有 legacy 资产。

## Dream package

每个 Dream world 作为一个 package 评估。loader 要求的字段是 `ruleset.md`、`mes_example.md` 和 `vocab.json`；loader 消费的可选字段包括 lorebook、symbolic profile、HUD labels、scene labels 和 meta。报告列出必需/可选字段的缺失情况、选定根目录对 `_default` fallback 的依赖、是否可独立生成，以及同 ID package 的 divergence。

不完整的 userdata package 不会从 legacy package 自动修复。同 ID 冲突的唯一安全建议，是在完成 backup 后由 operator 未来显式选择整个 package。`_default` 和 `reality_derived` 保持各自 loader 语义。

## 未来执行 apply 的前置条件

本 dry-run 产生的是证据，不代表迁移完成。不能仅因为 canonical 目录存在，就删除 legacy 私有资产。未来的 apply 工单必须满足：

1. 已审核的稳定 manifest，并对每一个 diverged、invalid、incomplete 和 unresolved 条目作出明确决定。
2. 已验证的 `userdata` 与 legacy 私有资产子树 backup，并独立保存 manifest。
3. 只有在可逆的 apply 成功后才能写入每次安装的完成 marker；本 dry-run 有意不创建 marker。
4. 完成升级和恢复演练，保护 `userdata/`、legacy 私有 `characters/`、`content/characters/` 和 `assets/stickers/` 根目录，同时保留发行版拥有的 `bundled/` 素材。
5. 有能够恢复 backup 的 rollback 路径，并在 manifest 证据被接受前继续保留 legacy reader。

## T5-A 2026-11-30 施工与阻塞

基线 backend `afb7b223abeb8d476e41929e660252cfeae31b29`。本单修改现有 backup_state、
recovery_validation、weekly ZIP、authored dry-run 及相关测试/文档；不改运行时 reader、
outbox、工具权限、三端协议或客户端，故无桌面/手机源码修改和管理面静态缓存更新。
T3.2 顶部已是 C1–C5 完成，本次复核后保留；T4-CONTROL 原始 CI 与设备 partial 分开保留。

### 分类与保护

正式 protection inventory 升为 v3，旧 v1/v2 清单离线可读。cards/notes、Reality 资产、
Dream presets/worlds、stickers/packs、角色 content 的 voice/traits/activity/knowledge/
letter samples 由原 legacy selector 保护；userdata 全根保护 canonical authored、Live2D/3D。
历史 data/dream/scenarios 是 authored 例外，已经由 data 根保护，原缺口是 dry-run 漏扫。
DataPaths 注册的 content/jailbreak_presets 分支也存在真实 consumer，新增为正式可选保护根，
没有第二套 inventory；它还没有 userdata 正式目标，不能擅自套用迁移路径。
同样核对了 postcard 的真实 legacy template consumer：非发行同哈希的私有 `.md`
模板纳入原 selector，dry-run 明确 no-canonical-writer 并阻断自动迁移，不将其误当公共目录。

动态回归遍历 data_registry 所有 authored accessor，在隔离真实文件树上写入代表输入，
与 create 的真实 manifest 比对；同时预先建立 content/jailbreak_presets，避免仅走其
data fallback 而漏测。default 公共性改为同版本 bundled 素材哈希证明，私改及
`.example.` 内容保留。默认角色被 bundled 遮蔽时标冲突，不能复制后悄悄改变 effective
来源；author notes 按正式两层 legacy 优先级归一到 `author_notes.json`，分歧拒绝合并。
无消费者的 bundled/defaults/examples、源码/venv 不作为私人迁移输入。

### 隔离演练入口和边界

CLI 仍为只读，`read_only=true/apply_supported=false`。同一离线脚本提供仅供已验证
恢复副本的 Python 入口：`migration_plan(root)`、`apply_to_restored_fixture(root, plan)`、
`rollback_restored_fixture(root)`。没有生产 CLI apply 或安装完成 marker。

计划确定逻辑 ID、原文件名和源/目标相对路径、文件/package 哈希、实际引用及冲突；
包整体复制，不拼接 Dream 冲突版本。每个输入必须落在正式保护清单；只有 legacy-only
且无冲突的已分类内容允许复制。恢复报告、离线状态、源哈希、目标冲突和跨平台安全路径
均检查；原子日志支持中断后重跑，暂存复制核对源/目标哈希，rollback 只撤销日志拥有的
未被编辑副本，不删除旧原件。未知迁移目标、有效 legacy/external 配置引用或分歧则拒绝。

演练组合：create→verify→增强 hash coverage→空目录 restore→dry-run→中断注入→
重跑 apply→重复 apply→rollback→重复 rollback→再次 apply。真实 reader 比较 scenario、
稳定 character ID、notes、完整 Dream world、同角色 Lore reload、A→B→A 和旧 turn
Lore 快照；编辑迁移输出后 rollback 拒绝。未执行任何真实私有 apply。

恢复回归使用真实 control/event SQLite 和 WAL：两角色/owner、完成轮次、恢复后再删、
repair_pending、stopped 非学习记录、保留后续未删除轮次、blocked_sources、mutations、
operation_id、事件/原始媒体引用。恢复后通过正式 reader/repair 重试，并运行正式
vector_store.rebuild（仅 embedding 外部边界为合成），隐藏 episode/turn 不复活。
poll/ACK 既有合同保持，相关测试复用；没有新增恢复即重发模型/通知/工具的路径。

### 本地只读盘点与真实安装阻塞

本次只输出分组计数与哈希元信息，未输出正文、凭据、私有 ID 或路径；没有创建生产快照。
只读时本地正式 inventory 选择 4492 文件、712636988 bytes，低于默认 100000/8 GiB；
data 4357 文件/379669284 bytes，userdata 133/332928118，基础 config 1/37178，
local secrets 1/2408。当时进程环境无 PRESENCEKIT_CONFIG_PATH override，本地 config.local
不存在、secrets.local 存在；这不证明 systemd 或实际 VPS 的环境相同。

当时 dry-run 122 资源：92 canonical-only、2 legacy-only（均 scenario）、1 invalid-canonical
（Dream world）、无 divergence/incomplete/unresolved；2 canonical 配置引用，2 external
引用 BLOCKED。报告仅证明读取当时状态；后续 schema 改进和真实安装应重新生成计划。
损坏世界 package、外部引用的实际归属和目标安装清单尚未解决，不能认定可迁移。

以下仍为 BLOCKED / NOT VERIFIED：实际 VPS 安装完整 SHA、旧 `3aefc403...` 私有 overlay
当前差异、systemd unit/EnvironmentFile/环境凭据、独立写入者/外部数据库服务、所有实际
安装与有效引用、已审核独立回传介质及可回滚程序依赖。本地源码 main 不代表已部署。
没有递归搜索 home、读取未指定凭据文件、停服、生产 create/restore/apply、部署或发布；
不把后端快照算作桌面/手机本地存储备份。

T5-A 的自动化前置修复和隔离演练不等于真实迁移完成。T5-B 的具体申请需先填齐上述
安装/冲突、批准停机窗口、独立备份目录、回传介质、程序与数据各自回滚方案；当前信息
不足，不提交模糊停服申请。T5-C 删除候选仍为既有 authored legacy reader/resolver 分支，
须真实迁移/恢复/加载证据后与测试、守卫、文档联删，本次不执行清理。

### 验证证据

Python 3.12.13 / Windows，隔离合成数据。初始 5 个负例在旧代码全部失败：coverage
放过同大小改内容，复制期间 modify/add/delete/restart 未拒绝发布。修复后通过。
本地命令（解释器为项目支持的 3.12，下面省略机器路径）：

```powershell
python -m pytest tests/test_backup_state.py tests/test_backup_restore.py tests/test_backup_weekly.py tests/test_authored_root_migration_dry_run.py tests/test_authored_resource_resolver.py tests/test_authored_legacy_writer_gate.py tests/test_authored_assets.py tests/test_lore_engine_cold_start.py tests/test_conversation_recovery.py tests/test_conversation_control.py tests/test_data_registry.py tests/test_memory_path_resolver.py tests/test_ar02_dependency_directions.py tests/test_ar02_extension_boundaries.py tests/test_line_endings.py tests/test_vector_store.py -n 4 -q --tb=short
$scenarioTests = @(Get-ChildItem -Path tests -Filter 'test_dream_scenario*.py' | ForEach-Object FullName)
python -m pytest @scenarioTests tests/test_character_prompt_assets.py tests/test_pipeline_read_scope.py tests/test_char_routing.py tests/test_dream_world_isolation.py -n 4 -q --tb=short
python -m pytest tests/test_backup_state.py tests/test_backup_restore.py tests/test_backup_weekly.py tests/test_authored_root_migration_dry_run.py -n 4 -q --tb=short
python scripts/check_architecture_debt.py --baseline-ref origin/main
git diff --check
```

第一组 624 passed，第二组 202 passed；最后增补旧 inventory v2 兼容后，备份四文件
定向组 50 passed。各组无 skip/xfail。首次本地 `-n auto` worker 启动迟迟未收集完成，
已中断，不计 PASS；改用有界 4 worker 后完成。误用本地 `--ci` 缺 GitHub event 环境，
改为正式本地入口 `--baseline-ref origin/main`，债务 0→0 通过。逐文件普通与忽略 CR 的
numstat 一致，差异检查通过。当前 SHA 双 Python CI 单独跟进，不沿用 T4 的 9047 passed
或旧 GitHub run 作为本次证据。

## T5-A.1 2026-12-01 迁移计划修补与真实准入

基线 `dad49bb1493a17855fa569a3c3f6682c58444676` / PR #54。该提交的双 Python
9067 passed、71 skipped、13 subtests 与 Architecture/Browser/Offline success 是历史
T5-A 交付证据；A.1 当前提交的 CI 单独跟进。范围仅离线计划、备份入口准入和只读调查，
未变更运行时贴图 reader、客户端、工具权限、生产数据或部署。

### 修补与故障证明

贴图目标保留完整 `relative_resource_key`，如 `happy/cat.png` 与 `sad/cat.png` 各自迁往
canonical 情绪子目录。其他类别继续遵守其正式 reader/writer：按角色 authored 文件保留
相对路径，notes 归一成 `author_notes.json`，Dream world 整包复制，cards/presets/scenario/
Reality 模块/头像保留既有文件名和稳定 ID。没有机械替换所有类别的路径规则。

贴图的运行时是目录级优先：只要 canonical 根存在，legacy 素材就整体被遮蔽。因此
canonical 部分覆盖且仍有 legacy-only 文件时返回 `sticker_visibility_conflict`，不合并
隐藏素材。纯 legacy 根才可按原完整目录结构迁入；rollback 清理日志拥有的空情绪目录
与根，使 picker 再次看到原 legacy 集合。后续额外内容导致 rollback 拒绝；rollback 后
根被另行创建也拒绝重放旧计划。公共 `.gitkeep` 与 legacy 保护 selector 一样排除。

计划 schema 升为 `presencekit.authored-offline-plan.v2`，旧 v1 apply 须重新生成；这不改变
backup manifest 或旧 v1/v2 快照离线恢复支持。计划显式 `production_apply_supported=false`，
apply 返回 `production_admission=not_granted`，不会因恢复报告存在而获得生产许可。

恢复报告记录验证代码同版本 bundled 的 package SHA-256。计划核对该依赖，显式传入
同一 bundled 根供 dry-run 分类；worker 也用这一根。未向产品备份 inventory 加入公共
bundled，没有从 live 私有根补资源，也没有增加运行时 fallback。依赖缺失、摘要变化或
旧报告未记录依赖均拒绝计划，须重新隔离恢复验证。真实 round trip 中，私改 legacy
default 在恢复前后都仍由公共 default 遮蔽，计划标冲突，不擅自将私改卡升为有效卡。

CLI create/coverage 与 weekly ZIP 显式核对 `PRESENCEKIT_CONFIG_PATH`；它不指向受保护
安装 config.yaml 时返回 `effective_config_unprotected`，不自动复制外部配置，也不标完整
覆盖。面向显式离线根的 Python API 若未传 effective_config_path，仅返回
`effective_configuration=not_audited`，不是实际运行配置证明；所有结果保持
`migration_ready=false`。环境凭据、EnvironmentFile 和其他外部状态仍须独立核清。

先在原行为复现 3 个贴图负例：同名文件目标冲突、单文件迁后 picker 集合变空、部分
canonical 未拒绝。另短暂撤下 A2 修补，真实 CLI create/coverage 对外部配置返回成功，
以及 round trip 私改 default 被误列可迁，共 3 个业务负例失败；随后恢复修补并验证。
测试通过 build_manifest→migration_plan→apply→真实 picker→rollback，覆盖同名、不同名、
单文件和部分覆盖；random.choice 只用于确定抽样，不替换 reader/文件系统。

### A3 只读问题清单与实际安装差异

本地当前 clone 的只读清单仍为 122 资源、92 canonical-only、2 legacy-only scenario、
1 invalid-canonical Dream world；无 divergence/incomplete/unresolved。下列记录不含私有
逻辑 ID、绝对路径、正文或凭据，未自动修复任何私有资源。

| 项目 | 已核实事实 | 可选决策 / 未满足条件 |
|---|---|---|
| Dream world | `lorebook.yaml` 为 YAML ParserError | 由作者修正后重新校验，或明确暂停该 package；禁止用另一版本拼包 |
| 顶层 `diary.obsidian_path` 引用 | 正式 diary reader 读取按角色 `diary.by_character.<id>.obsidian_path`；远端走 diary mirror。顶层旧字段不能直接证明有外部私有有效内容 | 核对实际角色绑定及日记原件/镜像所有权，明确独立保护或认定无消费者；不凭旧字段扩大备份 |
| `emerald_desktop.path` 引用 | 本地 legacy 工具 consumer 可写其 data 下的退出 signal；remote 模式禁用此本地能力 | 核对实际运行模式与本地桌面状态，决定另行保护或排除该端；不是后端 authored 素材，不能盲目复制 |
| 2 个历史 scenario | 仍在旧 authored 例外位置；A.1 未改私有文件 | 后续完整备份与真实 reader 证据通过后，另获 apply 授权 |

使用既有 SSH key / known-hosts 入口只读查询现有 VPS `presencekit.service`：服务 active，
MainPID 存在，声明了 EnvironmentFile；当前 SSH 账户读取进程 environ/cwd 和该配置文件
遇到 PermissionError。非交互只读 sudo 探测也未获准，未更改权限或服务状态。因而实际
PRESENCEKIT_CONFIG_PATH、环境凭据、实际源码完整 SHA/overlay 均 NOT VERIFIED；没有将
Git 读取失败或缺少输出解释为“无 overlay”。仅查询了明确的 unit、进程与配置文件，
没有递归搜索 home。进程名采样不能证明已穷尽写入者/外部数据库或服务。

本地 clone 清单不是 VPS 清单，不能拿本地 4492 文件/容量或旧来源 `3aefc403...` 充当
当前服务器备份/源码证据。独立写入者、外部挂载、两处可信介质、程序依赖/overlay
回滚点仍 BLOCKED / NOT VERIFIED。本次未执行生产 create、restore、apply、停服或发布。

### T5-B 申请准备状态

目标为上面已访问的现有 VPS 服务，当前只申请材料补齐，不申请停机或 apply。正式
T5-B 申请须填齐：有权限的只读配置/源码清单、用户批准的停机窗口、两处独立可信介质
及具体备份目录、源 SHA/overlay 与程序回滚依赖、world/外部引用决策、所有写入者停止
方案和数据整体切换回滚位置。当前缺这些实证，不发出可误认为准入通过的停服申请。
真实 create→verify→增强 coverage→回传复算 hash→隔离恢复及业务验证通过后才可
单独申请真实 apply；T5-C 删除与 T6–T9/HINT 均未启动。

### A.1 验证

Python 3.12.13 / Windows，隔离合成 fixture；下列定向组最终 295 passed，无 skip/xfail。

```powershell
python -m pytest tests/test_backup_state.py tests/test_backup_restore.py tests/test_backup_weekly.py tests/test_authored_root_migration_dry_run.py tests/test_authored_resource_resolver.py tests/test_authored_legacy_writer_gate.py tests/test_authored_assets.py tests/test_sticker_config.py tests/test_sticker_broadcast.py tests/test_ar02_dependency_directions.py tests/test_ar02_extension_boundaries.py tests/test_line_endings.py -n 4 -q --tb=short
python scripts/check_architecture_debt.py --baseline-ref origin/main
git diff --check
```

首次指定了不存在的 test_sticker.py，未运行用例，不计 PASS；按真实文件入口修正。
Architecture debt 仍 0→0。客户端、协议、设置面和静态 UI 未改变，无跨仓或本地浏览器
验收扩展；GitHub 当前 head/main CI 结果单独记录，不能复用上轮成功计数。
