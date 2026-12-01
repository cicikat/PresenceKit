# 离线私有状态 backup

`scripts/update_release.py` 为 updater rollback 创建的是**程序文件**副本。它会有意保留本地状态，因此不是私有状态 backup。`backup-state` 是独立的离线快照命令，负责保存下文描述的本地私有状态。

## 范围与安全边界

只有在 PresenceKit 已停止后才能创建快照。命令会在读取任何源文件前检查 lifecycle PID marker 和进程状态。若服务仍运行或结果无法确定，则 fail closed；它不会停止进程、围绕并发写入重试，也不会执行在线 backup。

当前的非敏感决策状态也可由 `state.read` token 通过 `GET /observability/backup-service-state` 查询；返回值只有 `offline`、`running` 或 `unknown`。

当前 protection inventory（版本 3，manifest schema 仍为版本 1）包括：

- `data/`，包括 `data/inbox/` 原始上传。事件引用可能只有这一份原件，快照保留停机时仍存在的上传；仍排除派生向量索引与其明确命名的 SQLite sidecar、旧 memory index、缓存、普通日志、debug 输出、pending perception、LLM debug request log、测试沙盒和临时 service PID marker；
- 存在时的 `userdata/`；
- 必需的 `config.yaml`，以及存在时的 `config.local.yaml`、`secrets.local.yaml`；
- 仍为兼容性保留的 legacy 私有 authored-asset 子树：cards/notes、Reality/Dream 资产、贴纸和按角色 content。default 和 `.example.` 名称不再豁免；仅与同版本 bundled 对应素材哈希相等的 default seed 排除。无法证明公共来源时保留，不能静默丢弃私改。公共 `bundled/`、defaults、examples、源代码、虚拟环境、构建输出、release-updater backup 和普通日志不会被复制。

inventory 集中在 `core.backup_state.PROTECTION_ROOTS`。未来经过审计的私有根目录必须在这里分类；已知但未分类的根目录会导致创建失败，而不是被静默省略。

T5-A.1：CLI create/coverage 和 weekly ZIP 显式核对实际 `PRESENCEKIT_CONFIG_PATH`。
若生效配置不在安装 config.yaml 的固定保护位置，返回 `effective_config_unprotected`，
拒绝创建或宣称完整覆盖；不会自动复制未知外部配置/凭据。显式离线 Python API 可传
`effective_config_path` 做同一检查，未传则结果为 `effective_configuration=not_audited`。
这只说明固定文件清单的字节保护，不证明运行进程/systemd/外部状态全部覆盖，
`migration_ready` 始终为 false；生产准入还须独立核对所有实际生效配置和写入者。

## 创建与验证

### Windows 每周 ZIP

在根目录双击 `备份数据.bat`。先手动停止服务；运行中或状态未知时拒绝打包。
脚本复用 protection inventory，排除 `data/test_sandbox/` 和上述缓存，先在安装目录外
创建并验证临时快照，再在根目录生成 `presencekit-data-<时间戳>-<随机后缀>.zip`。
ZIP 内保留 manifest 和 checksum，逐文件解压读取并核对 SHA-256 后才发布最终文件。
不覆盖或删除旧备份；失败清理本次临时文件。需要安装目录所在卷有足够的暂存空间。

这是用户主动选择的本地未加密 ZIP，包含配置、凭据与私有记忆，不能当成加密便携归档。
仅存放在可信存储；已加入 Git 忽略。每周复制到自行选择的备份介质。
恢复时先解压到独立目录，再用下文的 `backup-state verify` / `restore`。
此入口不改变原有 `backup-state create` 的输出边界与 portable encryption 限制。

快照必须放在安装目录之外，包括其 `data/` 和 `userdata/` 根目录之外。输出路径不能已经存在。

```powershell
python main.py backup-state create --output <protected-volume>\presencekit-snapshot --protection-mode protected_volume
python main.py backup-state verify <protected-volume>\presencekit-snapshot
```

使用 `--json` 获取小型结构化结果，使用 `--quiet` 抑制成功消息。结果不会打印 config、token、secret、memory 或 manifest 文件内容。

首个发行版本唯一支持的模式是 `protected_volume`：它是未加密的目录快照，operator 必须明确声明目标位于受保护卷中。不能把它描述成 encrypted。Portable/offsite archive 需要经过审计的标准加密后，命令才会支持。当前依赖集合没有获批准的 archive-encryption library，因此本功能不会自创密码学，也不接受命令行密码。未来 portable mode 应增加经过审核且维护中的依赖，并使用隐藏输入或 OS secret-store 处理密钥。

## Manifest 与验证

每份快照都有 `manifest.json` 和同级的 `manifest.sha256` integrity check。版本化 manifest 包含产品版本、data-layout marker 字段、时间戳、backup ID、protection mode、protection-root inventory、可选的缺失文件，以及每个文件的相对路径、大小、SHA-256 和 root ID。

它不会保存安装路径、配置内容、memory、token 或 secret。SQLite 文件只在服务停止时复制；未被明确排除的 WAL/SHM 文件作为普通声明文件纳入，不会被猜测或删除。

`verify` 会验证 manifest/checksum、受支持的 schema、layout metadata、root inventory、必需 config 条目、每个声明文件的大小/哈希、安全相对路径、reparse point、可读性和意外文件。它只验证 backup 完整性。

旧 inventory v1/v2 仍可验证和恢复，沿用原清单，不修改旧 manifest 来补造完整性；旧快照不代表覆盖当前安装全部资产。需要证明当前覆盖范围时，在同一停机窗口执行 `python main.py backup-state coverage <snapshot>`。按路径、保护类别、大小和 SHA-256 核对，前后复核源 inventory 和服务状态；同大小改内容、增删、重命名均失败。报告只输出分组计数、稳定错误码和容量状态，不输出私人路径或正文。

create 在复制前确定全量源哈希，复制后重扫清单和全量哈希，发布前再次检查停服状态；
源变化或服务重启不发布正式目录，失败清理暂存。create/coverage/restore 共用默认
100000 文件、8 GiB 上限；create/restore 提前核对暂存盘空间，超限不标迁移就绪。
根、父目录和递归文件拒绝 symlink/junction；create 提前检查跨平台文件名和大小写冲突。

这些检查不是写入者互斥锁，不能阻止检查间瞬时重启后恢复原字节。正式停机窗口必须由
运维停止所有写入者、禁止自动重启，并保持停止直至 create/verify/coverage 完成。
既有 lifecycle PID/进程检查仅识别后端实例，不能证明 systemd timer、外部服务、独立脚本
全部停止。外部配置、环境凭据、挂载及数据库未知时标 BLOCKED，另经授权保护，不能仅凭
`UNCLASSIFIED_PRIVATE_ROOTS=()` 或公共 fixture 宣称真实部署已穷尽。

## 不支持的行为

该命令不会原地 restore、修改 live data、停止/启动服务、在服务运行时 backup、上传云存储、复制到网络盘或自动删除旧快照。在 restore 和 operator 存储策略经过设计与测试前，Retention 会刻意保持独立。

## Restore 与恢复演练

Restore 会先验证源快照，然后只发布到 live installation 和快照之外的不存在目录或完全空目录：

### Memory Event migration recovery drill

Historical Memory Event import requires a stopped service and a fresh verified
snapshot. First run `python scripts/migrate_memory_events.py --uid <uid>
--char-id <char_id>` against an isolated copy. Review the dry-run
`malformed`, `legacy_unknown`, and `conflict` counts before using `--apply
--backup-output <protected-volume>\<new-snapshot>` for one small batch.
Interruption is resumed by rerunning the same command; do not remove migration
state, old Markdown, archive DB, or media manually. Restore drills use
`backup-state restore` into a new empty directory, then verify the migration
pre-state and snapshot checksum before an operator decides to continue.

```powershell
python main.py backup-state restore <snapshot> --target <new-empty-directory>
```

它会拒绝不安全/绝对路径、reparse point、Windows 大小写冲突、ADS/device name、过长路径、超出文件数量/大小限制的输入以及哈希不匹配。每个恢复文件都会重新计算哈希。所有模式对隔离副本内的 SQLite family（含 WAL）运行 quick_check、integrity_check、foreign_key_check；检查使用可丢弃副本，不修改证据。默认 startup check 在独立子进程中显式绑定恢复 config/cwd，清除继承的配置覆盖和凭据环境，使用同版本正式 bundled 依赖；加载全部注册角色与 Lore、active Pipeline、Dream world/scenario，并解析 JSON。文件 audit 拒绝写入和外部私有文件读取，Lore 缺失 ID 导致的规范化写入也会失败，不会无声改写快照。no-outbound guard 阻止正式外发边界，进程 audit 另阻止 socket/子进程；不启动服务或消费 queue。它是受信源码的恢复检查边界，不是对抗任意恶意扩展的 OS 沙箱。

恢复目录收到 `.presencekit-recovery/recovery-report.json`，分别记录哈希、SQLite、startup、只读与外发保证；business_validation 和 actual_installation_validation 未运行则明确 not_run，migration_ready=false。`--no-startup-check` 结果为 bytes_and_structure_only，不是完整恢复 PASS。空目录目标也只在所有检查完成后一次 rename 发布；失败不留下部分已发布内容。最终切换依照服务器手册停机、移开旧根、整体切换、验哈希、健康检查或回滚，不做合并复制。

报告另记录恢复验证所用公开 bundled 的 package SHA-256。离线 authored 计划只允许使用
同一公开依赖；旧报告缺少依赖或摘要不匹配时须重新恢复验证，不能在报告中补造成功。
bundled 是验证代码的明确公开依赖，不复制线上私有数据，不加入产品备份 inventory。
报告存在、哈希成功或 fixture apply 成功均不授予生产 apply 权限。
