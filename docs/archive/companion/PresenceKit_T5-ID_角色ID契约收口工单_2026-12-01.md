# PresenceKit · T5-ID：角色 ID 契约收口与完整恢复解阻

日期：2026-12-01
性质：P1 / T5 阻塞缺陷，独立提交。不是 T5-B/C 的生产迁移授权。
基线：backend `0c4befac80db83e276cfbfa4f6b8da7bb48962d5`（#56）；T5-A.1 功能基线 `28e2c09e2257a69594e780bc4fac7e173a158a49`（#55）；desktop `cf3fd6a91d98e17bb4c187be6333b8424060f681`，mobile `51ed607f06f1a1c9afd585c618f34aa60f28d41c`（开工时重新核对）。

## 0. 事实和冻结范围

- `docs/archive/data/authored-root-migration.md` / `docs/archive/system/known-issues.md`：真实 VPS inventory v3 已完成 create/verify/coverage、加密回传及本机 verify，5577 文件，857080068 bytes，backup ID `fc66b655-ae6e-4896-8851-669a528c0f19`。停服 67 秒后恢复，健康端点 200。27 SQLite 结构检查通过，但 `--no-startup-check` 仅字节/结构恢复，不能当作完整恢复。原备份、私有 overlay、运维配置不得改写、删除、公开。
- 完整恢复因已注册非 ASCII 角色 ID 被 Lore scope 校验拒绝、随后 log_error 尝试写日志被恢复审计截获，报 `validation_write_attempted`。#56 仅文档，未修运行时代码。
- 损坏 Dream world 的单字节 YAML 修复已获用户批准并在隔离副本验证后回滚；正式修复仍受原授权的完整恢复前置条件限制。注意同一份原始快照含已知损坏 world，故先在合成 fixture 证明完整恢复入口，再在独立真实恢复副本验证 ID；如仍被已知 YAML 阻断，仅在另一个隔离副本按已批准的一字节修复方案演练并注明原始快照和变更哈希，不篡改原备份、不把修复副本声称为原样恢复。
- 两个外部引用仍需按实际消费者分类并审核；不能仅为了通过迁移计划删配置。T5-B/C 尚 blocked，T6–T9/HINT 冻结。

## 1. 源码依据与缺陷边界

1. `core/asset_registry.py::_scan_characters`（约 131–204）：旧根及 userdata 的卡直接以文件 stem 为 ID；`_avatar_info_for` 用 runtime_character_dir。`normalize_legacy`（397 起）先按 `Path(value).stem` 去点后部分，再查 exact/label；存在带点 ID 被误解为扩展名、label 歧义的待验证边界。`resolve` 是 exact ID 查找。不要把角色 label 当授权身份。
2. `admin/routers/character.py::new_character`（179 起）仅禁止前导点及路径分隔符等，非 ASCII 可创建；upload（235 起）、rename、save、active、cleanup 等入口须同样审计，不能只改 new。active 写配置及 active_prompt_assets 后才 reload，并捕获 reload 错误返回成功，需用真实负例检查身份拒绝是否发生在持久副作用前，限定本单修身份相关问题，不重构全部设置事务。
3. `core/data_paths.py::safe_user_id`（64 起）用 `[A-Za-z0-9_-]+`，被大量角色路径和 owner/其他 ID 共用；`runtime_character_dir`、`memory_char_root` 等却直接把 char_id 交给 `_p`；`_memory_character_ids` 用 ASCII validator 枚举并跳过非 ASCII。仅放宽 `safe_user_id` 会扩大 owner/task/receipt 等边界；仅改 prompt selection 不能解决运行路径。
4. `core/prompt_asset_selection.py::active_character/for_character/update` 直接用 safe_user_id 校验角色。`core/lore_engine.py::load` 调用 for_character 并捕获异常/log_error，是本次真实阻塞链；身份错误不得被降级成空 Lore 后继续生成。
5. `core/session_scope.py::_validate_character`（89 起）复用 `_OPAQUE_RE = [A-Za-z0-9._:-]{1,128}`（还用于 session/request ID），与上述两种规则都不一致。须将角色校验从 opaque token/request 校验分离，保持隐藏角色拒绝、registry exact resolve、load、token/owner/domain/grant 边界；不要把 Session ID 或 request ID 改成 Unicode。
6. `core/memory/scope.py::MemoryScope/require_character_id` 目前仅检查非空字符串，`path_resolver.resolve_path` 对 uid 有 safe_user_id 而 char_id 交各 DataPaths；需审计真正的数据写/读及 scope 构造入口，保持 global/reality/dream 区别，验证恢复库和事件库使用同一个身份。
7. desktop `src/shared/api/sessionScope.ts` 用 JSON 组合键和精确 grant.char_id 比较；mobile `lib/models/session_scope.dart` 对 scope 字符串 trim，部分 cache key 用 `|` 拼接。已读这两处但未证明全部客户端 URI/IPC/cache 消费者支持 Unicode。若需改客户端，最小迁移正式消费者并跑三仓合同，不更改 wire schema 或 Session 生命周期语义。

## 2. ID-01：建立唯一角色 ID 契约（先审计后施工）

- 明确区分 canonical character ID、display label、filename、owner UID、world ID、session/request opaque ID。由已有正式身份/路径层中的一个纯函数负责角色 ID 语法和可移植单路径组件校验；registry 继续独占资产存在性/授权可选性。禁止另建 registry、全局状态、alias map 或多套平行 validator。避免 data_paths ↔ registry 循环；路径语法检查不依赖当前活跃角色或 registry 全量读取。
- 默认保持现有合法 ID 字节/Unicode 字符串完全不变：至少覆盖合成中文、其他安全非 ASCII 字母/数字/组合字符及原 ASCII；不转拼音、slug/hash，不自动 NFC/NFKC/casefold/trim 改 ID，不重命名卡或目录、不改 SQLite 现存主键和历史、绑定、缓存、receipt。具体可接受字符集合应由现有安装的只读分类和 Windows/Linux/客户端约束决定；若真实 ID 含不安全字符，报告具体类别及受影响引用，暂停并另行审批方案，不以此工单授权 ID 迁移。
- 角色 ID 必须是唯一安全路径组件，拒绝空、`.`/`..`、路径分隔符（双平台）、控制字符/NUL、Windows 非法字符/设备名含扩展名、尾点/尾空格、可能越界的绝对/盘符/UNC 路径；按真实消费者约束处理前导空格/点、超长、保留命名空间（如 memory/global、chat_artifacts/_lookup、activity/reading，先核实实际碰撞）。禁止解码二次路径绕过、symlink/junction 越界。不能仅靠 `_p` 根内约束，因为可从 A 路径逃到 B 仍在 data 内。新注册、写入、跨平台恢复前明确检测 casefold/Unicode 等价和同 stem 多扩展名碰撞，拒绝歧义，不改变已有 exact ID、不把正常 canonical/legacy 同一 ID 层级覆盖当不同角色。已有歧义则只读报告，保留原件。
- owner UID、task/world/session/request/credential 等现行校验保持，除非独立授权修另一个实际缺陷；禁止全局改宽 safe_user_id 或 _OPAQUE_RE。对旧合法 ASCII ID 逐项证明路径、wire 值、权限、历史引用完全等价。
- registry exact ID 优先于 legacy filename/label；仅在明确的历史导入/配置迁移入口做受控解析，未知/多义拒绝。现存 ID 含点时不得无条件 Path.stem 截断（先确认真实支持集合）；Session/授权严格 exact ID，不根据 label 重新绑定。不要新增通用 alias fallback。

## 3. ID-02：迁移真实消费者、身份错误早拒绝

- 先扫描 `safe_user_id(char_id/character_id/scope.character_id)`、直接路径拼接、正则、strip/lower/normalize_legacy、路径枚举、URL/IPC 序列化，列真实调用图；不能只做字符串替换。覆盖 DataPaths 所有 char_id 方法、`MemoryScope`/`require_character_id` 与 resolver、registry/loader、prompt selection、角色管理/切换/清理、Session 及角色上下文、scheduler/diary、tool exposure、chat/media/voice、conversation recovery/event ledger、Dream、Coplay、后台任务、可观测性；区分角色 ID 与同名变量实际语义。
- 将角色路径及枚举迁到同一正式角色语法所有者。语法检查不替代 grant 鉴权和 registry 角色存在性验证；未知、hidden、跨角色、跨 owner、domain 不匹配仍按正式权限失败；角色删除/恢复不影响其他角色、全局状态或其他 owner。
- 在写 config、active assets、建目录、申请 grant、写记忆/删除档案、启动任务前拒绝无效身份。身份错误传播，不能通过 Lore 空列表、默认角色、捕获 TypeError/ValueError、静默跳过、log_error 写失败等方式假装成功。恢复 worker 保留只读/无外发 guard；诊断能输出不含私有 ID/内容的稳定错误类别及阶段，不通过禁审计绕开。
- C1–C5 冻结身份、LoreEngine 新快照发布、T4 grant 与回执、T4-CONTROL 停止/删除/恢复语义不回退。需要 UI 时复用原客户端状态所有者，不新建 client alias/cache 或双绑定。

## 4. ID-03：负例先行、真实入口回归（禁止私有数据进入 CI）

- 合成两角色 A=`fixture_ascii`、B=`角色测试`（另加与实际类别匹配的安全 Unicode 合成 ID，不使用私有角色名）。通过真实 registry/loader、角色新建/导入、激活及 by_character、Lore load/热加载、真实 Session issuance、两角色同 owner 普通发送/历史/音频/附件、不同 owner 隔离、Dream、日记、事件账本/控制库路径。对 A→B→A 验证冻结旧 turn 与 grant、旧回执/迟到响应、禁止重放、删除/恢复/repair 及索引重建。真实 LLM/embedding 外部边界可合成；不 mock 掉真正的身份验证或路径 resolver。
- 对 B 的角色路径实际写读、枚举、备份/恢复前后读取等价；对既有 A 的有效路径及 ID 无变更。负例至少覆盖 path traversal (`../x`, `a/b`, `a\\b`)、绝对路径/盘符/UNC、控制字符、保留名、尾点/尾空格、casefold/Unicode 等价碰撞、同 stem 扩展名冲突、label 多义、未知/hidden ID、跨 owner/char。按实际政策补 Unicode 正例；无效输入不得创建文件、改配置、发 grant、进入 generation。对 request/session/owner 旧非法值继续拒绝。
- `backup-state create → verify → coverage → restore` 用真实合成文件和正常 startup_check，覆盖 ASCII active + 非 ASCII 非活跃（真实阻塞形态），及非 ASCII active 两组；全角色验证保持，SQLite/WAL、私有资料、Lore 等价、无写入/外发、逐文件哈希不变、无 `validation_write_attempted`。`--no-startup-check` 不得用于退出条件。若故障注入无效 ID，确认原始拒绝原因可观察，不输出私有正文。
- 用现有测试文件与门禁：`test_asset_registry.py`、`test_character_loader.py`、`test_character_new.py`、`test_character_prompt_assets.py`、`test_character_switch.py`、`test_character_cleanup*`、`test_character_data_isolation.py`、`test_character_diary_isolation.py`、`test_memory_path_resolver.py`、`test_session_scope*`、`test_conversation_control.py`、`test_conversation_recovery.py`、`test_backup_restore.py`、`test_authored_root_migration_dry_run.py` 等实际存在的覆盖，按 call graph 扩充。至少一条旧代码失败、修复后通过的完整恢复业务回归；禁止降低断言、跳过卡、弱化安全门禁、只测 validator。双 Python 全量 CI、架构/Browser/Offline、三仓 exact SHA 协议合同；如客户端改动跑对应客户端全量及 Unicode URL/IPC/缓存回归。默认 push/merge 不等于生产准入，失败如实记录。

## 5. ID-04：真实恢复解阻（仅可信本地隔离副本）

- 用已验证的真实备份和匹配的公开 bundled 依赖重新运行完整隔离恢复；验证实际 ID 的类别与安全性，不公开名字、路径、正文、密钥。不把测试 fixture 的成功替代真实恢复。原始快照只读，重复 verify/哈希；程序代码基线与 VPS 私有 overlay 分别核清，不覆盖线上文件。
- 原快照中的已知 YAML 错误按第 0 节处理；完整初始化、全角色加载、资产绑定及实际历史/控制数据库读侧核验成功后才继续。不要对私有恢复副本运行会改写记忆的通用 pytest 或真实模型/外部工具/通知；业务写入仅在合成 fixture。若恢复仍失败，记录准确阶段、错误类别与未满足条件，不尝试扩大权限或迁移 ID。
- 外部非 authored 引用按真实消费者区分部署依赖/无效历史字段/运行期必需外部私有状态，不擅自复制未知目录或移除配置。重跑 manifest、实际场景/贴图/notes 加载等价及隔离 apply/rollback，保证 T5-A.1 语义。此工单不新增生产 apply CLI，不写安装完成 marker，不删 reader。
- 已有备份是 12-01 的时间点，生产 T5-B 若之后发生新写入，需要新停服窗口、新快照、verify+coverage+回传/恢复确认及独立代码回滚点；不得用过期快照覆盖新增对话。生产 world 修复/资产 apply/reader 删除/部署按原批准条件分别执行，先报告结果。

## 6. 交付与退出条件

在总工单/known-issues/迁移 inventory 记录 T5-ID 实际状态；报告：唯一角色语法 owner、迁移/未迁移消费者及原因、ASCII/Unicode/恶意输入矩阵、真实测试命令和 SHA/CI、真实恢复报告（脱敏）、原始快照不变证明、外部引用和 YAML 阻塞是否仍存在。不得新增运行时 fallback、别名 registry、默认角色替代、文档白名单、临时兼容路径。若发现不安全既有 ID 或需要真正重命名，停在只读报告另行决定，不在本单自动迁移。

完成定义：所有安全既有 ID 原样贯穿注册、授权、scope、path 与恢复，合成完整恢复和身份隔离通过；真实完整恢复通过才能解开 T5-B 的该项门槛。T5-C 仍待实际资产迁移及加载等价证据；T6–T9/HINT 不启动。

## 7. 2026-12-01 执行结果

语法所有者为 `core.data_paths.safe_character_id`；registry/loader、Session、scope/path、
管理入口和实际消费者已收口，桌面日记 ASCII 过滤同步修正。合成完整恢复、身份隔离及
Unicode authored 迁移/回滚验证通过。11 张真实卡均安全，原快照已越过 ID 阻塞，但仍有
已知 YAML 错误；按批准的一字节修复建立独立派生快照后，完整初始化/27 SQLite/只读/
无外发检查成功。真实历史、事件、scenario、notes、贴图 reader 投影等价，原件哈希不变。
完整证据、故障证明、执行命令、三仓基线与验收边界见
[T5-ID 报告](../docs/archive/data/authored-root-migration.md#t5-id-2026-12-01-角色身份收口与真实恢复解阻)。
原始快照的 YAML、两处外部引用审核和生产 apply 仍按各自条件处理；未生产写入、
新增生产 apply CLI、创建完成 marker、删除 reader、部署或发布。当前交付 SHA 的双版本
CI 与三仓 exact-SHA 合同在 PR/交付结果记录，不沿用历史 CI。
