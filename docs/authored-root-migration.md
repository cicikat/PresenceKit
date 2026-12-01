# Authored 根迁移 dry-run

## T5-B/C 2026-12-01 执行

用户已授权完成全部 T5，包含已批准的一字节 world 修复、真实 authored 迁移、验证后
删除旧 authored reader。T6–T9 不在范围内。最新备份和实际执行结果在本节及交付 PR
记录；下文 A/A.1/ID 为历史证据，不再代表缺少本次执行授权。

**完成状态：T5-A/A.1/ID/B/C 均已完成，2026-12-01 VPS 已生效。** B 的真实迁移、
C 的旧 reader 删除、当前程序切换与实际安装检查均已执行。旧私有原件和历史备份保留；
T6–T9/HINT 未启动。下方早期 blocked / incomplete 为各阶段当时的记录。

`scripts/authored_root_migration.py` 为受控离线安装事务入口。prepare 要求正式 inventory
快照 verify/coverage 与当前安装一致、独立恢复副本的完整只读无外发初始化通过，逐文件
核对恢复副本与原快照；只允许操作者用精确路径与替换 SHA-256 批准的 authored 修复。
随后复用离线计划，apply 保留旧原件、校验输入与输出、写持久日志，complete 在实际安装
初始化成功后记录完成。rollback 只撤销本次未被后续编辑的输出，修复原件来自原快照，
不恢复或覆盖任何聊天/运行时数据。status 输出无正文摘要。日志通过 DataPaths 位于
受正式备份 inventory 保护的 runtime migrations 中，是安装私有 ignored 状态。

```text
python scripts/authored_root_migration.py prepare --root <installation> --snapshot <verified-snapshot> --restored <verified-recovery> --approved-repairs <private-exact-hashes.json> --plan <private-plan.json>
python scripts/authored_root_migration.py apply --root <installation> --plan <private-plan.json>
python scripts/authored_root_migration.py complete --root <installation>
python scripts/authored_root_migration.py status --root <installation>
python scripts/authored_root_migration.py rollback --root <installation>
```

所有写入者须停止；快照下载和副本演练不占停服窗口。源发生新写入时 prepare 拒绝，
重新创建一致性备份，不以旧快照覆盖新历史。公开 bundled 只作为同版本验证依赖。

外部引用保留原配置，按正式消费者区分：已退役的顶层 `diary.obsidian_path` 不被 scoped
diary reader 消费；`emerald_desktop.path` 仅在共同 capability policy 判定 remote_server
时是禁用的本地依赖。按角色日记引用、本地模式的桌面引用和其他未知外部依赖仍要求
独立保护并拒绝自动迁移。没有通用忽略列表或删除配置来通过检查。

入口回归覆盖真实快照、Unicode 身份、完整恢复、apply 重跑、实际安装初始化、回滚、
后续编辑拒绝和 source drift/running writer 拒绝；定向备份/恢复/迁移/架构/换行组
265 passed。首次外部引用 fixture 使用了不适合 Windows 的 POSIX 绝对路径，另有旧
manifest 断言缺少新增 disposition 字段；修正前置条件/明确字段后通过，未弱化业务断言。

首次生产事务在 complete 的校验子进程加载旧安装 `core` 时失败，已自动回滚并恢复服务。
验证入口改为执行所选验证源码的明确文件，不再依赖 cwd 对 `python -m` 的包解析顺序。
新增含旧 `core` 的真实安装 fixture，原入口复现失败，修复后迁移/备份组 34 passed；
再验证已完整回滚的事务使用新快照重试（2 passed）。旧日志已纳入新快照后才能替换，
活动/完成中的另一事务或回滚后被改写的输出仍拒绝，不吞初始化错误。

T5-B 已实际执行成功：前置回传快照 `9a8eb53e-f88f-4213-a27e-4ef956fd028a`
5641 文件，在本机逐项 verify；停服窗口另建 `212636d1-d3df-4e9e-9d0e-bb6de42bfb70`
5644 文件的一致性回滚快照并完整隔离恢复。生产仅复制 2 个 scenario，应用已批准的
一字节 world YAML 修复；保留旧原件，记录 complete。已有保护文件中只改变修复目标与
迁移日志自身，聊天及其他 runtime 文件 SHA-256 不变。事务窗口 210 秒，服务恢复
active/running，正式鉴权 `/system/health` 返回 200。最初健康探针误用了端口/路由，
已按实际配置复核，并非服务故障。

两次未完成的事务均已回滚后再重试：第一次为验证源码加载问题，第二次为执行端把
迁移日志的合法状态变化误判为数据变化。最终只容许 world 修复和自身日志变更，所有
其他既有文件仍逐项核对；对应 fresh-backup/retry/completion 回归 2 passed，引用分类
12 passed。最终迁移前补充快照已完整回传，T5-C 部署结果如下。

### T5-C 正式 reader 切断与旧快照升级

正式消费者已删除旧 authored 根的读取：角色注册/加载/管理及头像、Reality 模块、
Dream world/preset/scenario、voice/model/sticker 发现、traits/activity/notes、信件/知识
及模板播种均只读 canonical 用户根和对应公共 bundled。旧单目录兼容 accessor、
注册表旧目录别名、分层 resolver 的 legacy 分支及其专用测试同步删除；新守卫禁止
重新引入旧 accessor，实际 registry/HTTP/scenario/voice/sticker 回归验证旧原件不复活。

公共 `_default`、`reality_derived` 和 bundled 资源保持正式语义。旧根仍由保护 inventory
和离线工具扫描，供原备份恢复与显式升级；这些不是运行时 fallback。旧角色删除归档的
legacy 键只在明确 restore 请求中映射到 canonical 目标，同目标多份资产拒绝覆盖。

旧快照包含 legacy-only 资产时，完整 restore 返回稳定的 `authored_migration_required`
和 `authored_migration` 阶段，不跳过资产或关闭审计。升级需单独派生副本：

```text
python main.py backup-state restore <verified-snapshot> --target <isolated-recovery> --no-startup-check
python scripts/authored_root_migration.py rehearse --root <isolated-recovery>
```

第一步只算字节/SQLite 恢复。rehearse 复用离线 manifest/plan/apply，在副本复制所需 authored
文件，然后用正式 canonical reader 做完整、只读、无外发初始化，记录独立演练证据。
原恢复报告及其原始哈希不被改写。存在损坏资产或冲突仍拒绝，不能自动修复。
将迁移后副本用正式 `backup-state create` 制作为新的派生快照，再完整 restore 验证。
生产 prepare 逐项重新核对演练源/目标、公开依赖、原快照与批准修复、新增输出集合和
完整初始化，不能只信完成 marker；当前实例没有再次调用生产 apply。

迁移前最终快照 `212636d1-d3df-4e9e-9d0e-bb6de42bfb70` 的 5644 个文件已在本机复算
并 verify。独立副本只应用批准修复及两项 scenario 复制，派生快照完整恢复通过：
27 SQLite、全部角色/Pipeline、只读与无外发边界成功。删除前后代码在同一迁移副本上
通过正式 reader 对比，28 作用域、595 条历史、4 事件库及 scenario/notes/sticker 投影
完全一致，原快照未变。此为明确修复/迁移后的派生证据，不声称损坏原快照原样恢复成功。

程序切换前再次复用正式 inventory 创建一致性快照
`9744cbc6-ca14-4c69-97c9-aca7b3c5f0c6`，5676 文件；备份停服窗口约 50 秒，
恢复服务后才加密回传。本机复用已校验的相同文件并验证所有变化文件及完整 snapshot，
不是另做整个安装目录或 data/userdata 归档。此快照已含 B 的正式修复/迁移，原样完整
隔离恢复通过：27 SQLite、全部角色/Pipeline、只读保护、外发 0；28 作用域、596 条
历史、4 事件库、2 scenario、3 notes pool、24 sticker 与 T5-ID 基线 reader 投影一致。
原快照和恢复文件逐项哈希不变。旧部署 reader 的身份错误单独保留，未冒称旧程序通过。

VPS 已部署源码 `84cc3ec277196854f7c5999d1bdde2fa9b3f0901` 对应的 82 个本单
程序文件，停服切换约 35.19 秒。部署是基于既有安装的 scoped overlay，不是整个 main
部署：原 `DEPLOYED_COMMIT` 保持，`DEPLOYED_T5.json` 单独记录源码、逐文件哈希、
4 项与既有调用合同的合并及 2 项私有历史记忆补丁保留。独立程序回滚副本只含被替换
程序文件。配置和凭据未改，公开 bundled 未删。

停服后先用候选程序验证当前实际数据，再替换程序，并在独立子进程用**实际安装程序**
完成全部角色/Pipeline/authored 初始化；只读与无外发保护有效。重启前正式 inventory
所有受保护数据哈希不变。重启后服务 active，正式鉴权 `/system/health` 为 200；
`/characters` 与 `/dream/scenarios` 的列表投影前后一致。后续逐项复核 82 个部署哈希、
迁移日志 complete、实际安装无退休 accessor。完整 app 的合成隔离聊天通过，正式卡
HTTP 200、删除 canonical 后旧同 ID 卡不复活（404）、scenario HTTP 200，模型角色
保持冻结；仅模型/embedding 外部边界被替换，无真实模型或设备验收声明。

[C 源码 #66](https://github.com/cicikat/PresenceKit/pull/66) 与
[fixture 收口 #67](https://github.com/cicikat/PresenceKit/pull/67) 已合并。
`#67` head `3c2bace0eb22137a44746c758a998269d82a4bca` 的
[双版本 CI](https://github.com/cicikat/PresenceKit/actions/runs/46625751640) 全部通过，
Python 3.12 为 9126 passed、71 classified skips、13 subtests，串行隔离组 82 passed；
Python 3.10 全量、双版本 smoke、架构、浏览器与
[离线评估](https://github.com/cicikat/PresenceKit/actions/runs/46625751653) 均通过。
[三仓合同](https://github.com/cicikat/PresenceKit/actions/runs/46627499773) 通过，固定
backend `84cc3ec277196854f7c5999d1bdde2fa9b3f0901`、desktop
`98b840db035ffe9d3ad732a242996ad08b6d349f`、mobile
`51ed607f06f1a1c9afd585c618f34aa60f28d41c`。最后的证据/静态守卫提交单列其当前 SHA
CI，不借用上述结果。本单无前端静态资源修改，无需新缓存版本；原生端和真实供应商
未追加测试。T6–T9/HINT 不在本次范围。

首轮 C 全量 CI 为 134 failed / 8994 passed / 71 classified skips / 13 subtests，
浏览器、双版本冒烟、架构与离线评估通过。全量暴露的 valid-card fixtures 仍放在旧根，
现迁往 canonical，保留原 scope/拒绝/副作用断言；仅旧根回读专用用例随分支删除。
模型路由/资产绑定测试额外保留独立旧原件，验证 canonical 编辑不改原件。安装 CLI 的
进程状态采用同一 fixture 的外部边界前置条件，避免并行用例启动的相对 main.py 干扰，
真实 parser、迁移、落盘与只读初始化仍执行；生产 service_state 拒绝规则未改。
对应 CI 失败所有者组 286 passed / 4 failed，修正四项独立原件前置条件后相关组 18 passed。
修正后的双版本全量结果见上方，不将这些定向结果称为全量 PASS。

## T5-ID 2026-12-01 角色身份收口与真实恢复解阻

开工基线 backend `3541de1bbbcbb3792ca1b28fe628ff2b97daaeb9`，desktop
`0da1af375c9a35e75e709d8ae81d1e4c0fb58806`，mobile
`51ed607f06f1a1c9afd585c618f34aa60f28d41c`。本单修复身份契约；不授权 T5-B/C
生产资产迁移、安装完成 marker、reader 删除、部署或发布。

### 唯一语法所有者与消费者

`core.data_paths.safe_character_id()` 负责角色 ID 的纯语法校验。保留原字符串，接受
中文、安全非 ASCII 字符、组合字符、带点 ID 和原 ASCII；不 trim、改大小写、归一化、
转拼音、slug 或 hash。最多 128 UTF-8 bytes，拒绝首尾空白、前导/尾点、双平台路径
分隔符、控制/格式字符、Windows 非法字符、百分号编码路径、设备名及其扩展名。
`global`、`reading`、`_lookup`、`_stage` 与现有 memory/activity/artifact/Dream 共享
目录冲突，不能注册为角色。NFKC/casefold 仅生成冲突比较键，不作为路径或持久 ID。
现有双角色关系/transcript 用 `__` 连接 ID；`(a__b,c)` 与 `(a,b__c)` 实际碰撞，
因此该组合为保留分隔符。真实卡只读分类中此组合为 0；没有改写既有 ID 或关系文件。
旧代码的双角色路径负例已复现失败，修复后连同 HTTP 注册拒绝一起验证。

DataPaths 的角色入口、MemoryScope/require_character_id、prompt selection、Lore、
Session、角色管理/清理、资料库、媒体、日记、Agent Runtime principal、Stage、scheduler
及工具消费者使用这一语法所有者。`userdata_assets.validate_character_id` 直接导入同一
函数；没有第二套 validator、alias map 或 registry。owner UID、world、task、Session/
request opaque ID 的原规则保留。字符路径拒绝 symlink/junction；新注册还检查已有关联
状态，禁止把新角色静默附到同名或等价旧桶。注册表拒绝跨层不同等价 ID、同层同 stem
多扩展名；同一 exact ID 的正式 canonical/legacy 层级覆盖仍保留。备份/恢复同时检查
中间目录的 Unicode/大小写等价冲突，不能借不同子文件名漏过目录冲突。

Registry 保留资产存在性所有权。Session 与 loader 均 exact resolve；未知 ID、label、
filename 不会重新绑定另一个角色。显式历史导入仍可先调用已有 normalize_legacy，
该入口 exact ID 优先、只移除已知文件后缀，并拒绝未知/多义 label。角色新建、上传、
保存、重命名和激活在持久副作用前拒绝非法身份/扩展名冲突；身份错误不被裁剪或
替换成默认角色。既有 grant、owner/domain 鉴权、隐藏角色拒绝、Lore 快照及回执生命周期保持。
恢复失败诊断新增脱敏 stage，保留只读与无外发保护。

桌面实际发现日记目录绑定的 ASCII-only 过滤，以及 computer-use 的 80-byte 上限。
前者改为保留后端签发/注册的原 ID，后者对齐 128-byte wire 上限；不增加客户端语法
权威、别名或缓存。日记原配置/manifest 状态所有者不变，Rust URL query 编码往返及
TypeScript A→B→A 精确比较覆盖中文、组合字符、带点 ID。手机现有 URI 编码、JSON 和
Session/cache 比较支持这些合法 ID；因后端拒绝首尾空白和 `|`，现有 trim/分隔缓存键
不会改变合法身份，本单未改手机源码。未变更 wire schema、权限 scope 或配置开关。

### 负例与合成验证

改产品前，三个完整恢复场景（ASCII active/Unicode inactive、中文 active、组合字符
active）及恶意注册入口共复现 12 个失败、1 个通过。失败覆盖完整恢复、身份被 trim、
保留名/百分号路径获准及 NUL 进入文件系统。修复后原断言保留。
后续新增/扩展真实 registry/loader、mounted HTTP 注册、真实 Session issuance/重放与撤权、
真实 owner-chat Pipeline（仅 LLM/embedding 外部边界合成）、MemoryScope/路径、Unicode
角色删除/恢复/repair/重启、SQLite 与向量重建、A→B→A/Lore 冻结及 authored apply/rollback。
路径负例逐一调用公开 DataPaths 角色入口，验证拒绝且无目录副作用。

本地 Python 3.12.13 / Windows 首轮全量：9197 passed、4 failed、13 subtests。
其中旧测试把合法中文当非法角色，或要求 trim/静默忽略非法选择；按新正式契约改为
真正的非法输入、明确拒绝及原字节不变断言。没有删卡、跳过测试、降低断言或改宽
owner/opaque ID。合成完整恢复保留 startup_check，所有快照文件逐项 hash 不变。
早期定向组 246 passed；迁移/选择/清理组 36 passed；最后旧 loader 导入边界及选择负例
复验 26 passed。一次定向组的跨盘 relpath 前置失败通过同盘临时目录复验；架构清单仅
更新行号，31 个保留 Registry 点及其理由/退出条件不变，债务扫描 0→0。
最终补齐真实 Unicode grant 的 mounted HTTP 回归：媒体、产物、历史 URL 和语音 receipt
均经真实 registry/Session 准入；同角色可读、另一角色拒绝。仅 STT 外部边界合成，
没有 mock 身份验证或路径 resolver，该回归本地通过。

相关命令（使用项目支持的解释器，临时目录位于独立可写位置）：

```text
python -m pytest tests/test_backup_restore.py tests/test_character_new.py tests/test_asset_registry.py tests/test_character_loader.py tests/test_character_switch.py tests/test_character_prompt_assets.py tests/test_memory_path_resolver.py tests/test_session_scope.py -n 4 -q --tb=short
python -m pytest tests/test_conversation_recovery.py tests/test_character_cleanup.py tests/test_authored_root_migration_dry_run.py tests/test_char_routing.py -n 4 -q --tb=short
python -m pytest -n auto -q --tb=short
python scripts/check_architecture_debt.py --baseline-ref origin/main
```

本地全量使用 `-n auto`，环境把 auto worker 数限制为 4。最终双 Python 全量、Architecture、
Browser、Offline 与三仓精确 SHA 合同单独跟进当前交付，不复用 #56 的 CI。
桌面本地全量前端 680 passed、Rust 117 passed/4 个既有 ignored、production build 通过；
手机协议/Session 13 passed。原生手工窗口/设备验收未执行，不将单元测试写成原生 UI PASS。

后端 [#58](https://github.com/cicikat/PresenceKit/pull/58)、桌面
[#24](https://github.com/cicikat/PresenceKit-desktop/pull/24) 已合并。后端首轮 CI
Python 3.12 为 9131 passed / 4 failed / 71 skipped / 13 subtests；smoke、Architecture、
Browser、Offline 通过。四个失败顺序复现为 4 failed / 1 passed：新增真实对话回归留下
活动时钟使后续 gating 静默，另一个是 loader 文档移除名字面量后的过期白名单。
后续修补仅恢复测试自有的活动时钟、会话及调度缓存，并删除已无字面量的白名单条目；
不改运行时 gating、不降低断言。同序列 16 passed，最终 SHA 双版本全量重新跟进。

桌面 [CI 46578030699](https://github.com/cicikat/PresenceKit-desktop/actions/runs/46578030699)
的前端、Windows Rust、macOS Rust 全部成功。首轮
[三仓合同 46578127915](https://github.com/cicikat/PresenceKit/actions/runs/46578127915)
成功，精确组合为 backend `282adc2352bb8aee713a533d969e280d405f2d8a` / desktop
`98b840db035ffe9d3ad732a242996ad08b6d349f` / mobile
`51ed607f06f1a1c9afd585c618f34aa60f28d41c`。测试隔离修补后的新 backend SHA 另行触发
合同，不把这份成功自动移植到新提交；最终 run URL/结果补在对应 PR 交付记录。

### 可信本地真实恢复与读侧等价

既有备份 ID `fc66b655-ae6e-4896-8851-669a528c0f19` 的原件再次 verify 通过。
只读分类：11 张卡含 1 个非 ASCII ID，未发现不安全 ID 或等价冲突；没有重命名卡、
目录、数据库主键、绑定、历史或 receipt。原快照完整 restore 现已越过身份阻塞，
准确返回 `authored_validation_failed / authored_validation`，原因仍是已知损坏 world。

另从正式字节恢复得到独立输入，仅删除已批准 YAML 的一个多余闭括号，减少 1 byte；
不改原始快照。原文件 SHA-256 为
`daa3a4c909f41ffe855a9856aea283fb4c27644972bf608b69665abbde9f7c24`，修复候选为
`3069d74a8e3eb94d7876763ea87abce4c97884ee63b0849ac546da896f4be2da`。
派生快照 ID `cc1a7915-bb3c-4943-90c7-2f37db8dd412`，独立 create/verify/coverage 后
完整 restore：全部角色、Pipeline、authored、JSON、27 SQLite、只读与无外发检查通过。
这是**带一字节修复的派生快照恢复**，不能写成原快照原样完整恢复成功；
`actual_installation_validation=not_run`、`migration_ready=false` 保留。

独立只读/无外发进程对比原快照与修复恢复副本：28 个作用域、597 条历史、4 个事件库，
2 个 scenario、3 个 notes pool、24 个贴图的正式 reader 投影完全一致。没有 control
数据库文件，故真实 control 库读取不适用，相关写入/删除/恢复只在合成 fixture 验证。
读取后再次核对全部恢复文件 hash，原快照 verify 再次通过；无写入/外发尝试。
私有副本未运行通用 pytest、真实模型、外部工具或通知。

修复副本 dry-run：122 资源、93 canonical-only、2 legacy-only scenario、invalid=0，
无 divergence/incomplete/unresolved。顶层 diary 旧字段不是按角色 reader 的数据源；
remote_server 模式使用受保护的 diary mirror。旧桌面路径是 remote 模式禁用的本地
工具依赖，不是 authored 迁移输入。分类证据单独保存，未删配置或复制外部目录；
现有计划器仍将两处 external 引用作为 `migration_conflict` 拒绝，真实 apply/rollback
未执行。合成 Unicode authored、scenario、notes、Dream package、贴图的演练保持原语义。

T5-ID 已解除身份这一恢复门槛；T5-B/C 仍须处理外部引用审核、生产 world 修复/资产
迁移的各自执行条件，生产有新写入时先重新备份、回传并恢复验证，保留独立程序回滚点。
旧 reader 删除候选仍与 T5-C 的专用测试、守卫、文档联删，本单不执行。

## T5 2026-12-01 VPS 备份、回传及真实恢复阻塞

本节更新此前 A/A.1 的真实环境状态。用户本次授权执行 T5，并要求先按既有脚本完成
VPS 数据备份、回传本机再继续。另明确批准损坏 Dream world 的最小 YAML 语法修复；
生产修复须在隔离恢复通过后执行。当前 T5 **blocked / incomplete**，不是迁移完成。

### 已完成的真实备份

- 验证代码基线：backend `28e2c09`；VPS 无 Git 目录，部署标记为
  `3aefc4031c9f2027d740a6c3431b98e79df96de6`。该标记不等于全部运行文件同 SHA；
  已单独保存实际 core/admin/channels/bundled 文件哈希，未覆盖私有 overlay。
- 通过既有 SSH/sudo 运维入口确认实际进程使用安装内 `config.yaml`。systemd unit、
  drop-in、EnvironmentFile 及有效进程环境另行精确备份；未输出凭据值。
- 已检查相关 timer、其他进程的安装 cwd/私有文件句柄；未发现另一数据写入进程。
  备份持有既有运维锁，并临时 mask 后端防止重启。create→verify→coverage 后恢复服务，
  停服 67 秒。健康、whoami、记忆 inventory 端点均返回 200。
- 采用现有 `core.backup_state` inventory v3 脚本；新版本模块只暂存到独立运维目录，
  未部署到运行安装。保护 5577 文件 / 857080068 bytes：data 5442、userdata 133、
  config 1、secrets 1。legacy selector 和 jailbreak preset 根没有私有文件。
  源码、venv、普通日志、可重建向量索引和缓存均未加入数据快照。
- create、独立 verify、停服期 coverage 全部成功。通过既有 CMS 加密传输流程回传
  到本机既有可信备份盘；VPS 独立快照和加密包均保留，未做旧备份清理。
  主加密包 628937317 bytes，SHA-256 为
  `771e49310709b5523b065b953c4fcf31a021f453d35eadebccc04c9c948584e3`。
  本机认证解密、归档成员及全部文件大小/SHA-256 比对成功，正式 verify 再次成功。
  systemd/环境配置小包单独回传并校验；这不代表备份了外部服务数据库、桌面或手机存储。
- 本机 27 个 bundled 文件与 VPS 逐项哈希一致，无缺失、差异或新增；不把公共依赖
  复制进产品数据 inventory。实际备份 ID 为 `fc66b655-ae6e-4896-8851-669a528c0f19`。
  原始 manifest、私有源码清单、恢复报告、加密包和明文证据仅留在可信本机/VPS，未提交。

### 真实数据检查与恢复边界

快照 dry-run 连续两次完全一致：122 资源，92 canonical-only、2 legacy-only scenario、
1 invalid-canonical Dream world；无 divergence、不完整 package 或 unresolved ID。
两处非 authored 外部配置引用仍由现有计划器标为 BLOCKED：顶层 diary 旧字段不是
当前 reader；VPS remote_server 模式使用 diary mirror，桌面本地退出工具被禁用。
一个按角色配置的日记源在 VPS 不存在且不在保护根内；未扩大扫描或复制其未知原件，
也未改配置来消除计划拒绝。

正式完整 restore 返回 `validation_write_attempted`，未发布目标目录。只读诊断发现，
注册表接受一张非 ASCII 文件名角色卡，但全角色 Lore 初始化在
`prompt_asset_selection.for_character()` 的 `safe_user_id()` 被拒。随后 `log_error()`
试图创建 `data/logs`，被只读保护截获。这是既有角色 ID 契约不一致，不能改名、删卡、
跳过角色或关闭审计来使恢复通过。历史阻塞及 T5-ID 修复见 [已知问题](known-issues.md#t5-真实恢复角色-id-契约2026-12-01fixed)。

另执行显式 `--no-startup-check` 到全新独立目录：5577 文件字节恢复及 27 个 SQLite
数据库的 quick_check、integrity_check、foreign_key_check 通过。报告准确保留
`bytes_and_structure_only`、`startup_check=skipped`、`migration_ready=false`；
不能将这份报告写成完整恢复成功。未对私有数据运行 pytest、模型调用或对话测试。

经用户批准的 world 修复在该隔离副本演练：仅删除 YAML 第 51 行一个多余闭括号，
文件减少 1 byte，正文其余字节不变；dry-run invalid 从 1 降至 0，正式
`load_dream_lore_entries()` 返回 6 条。原文件随后按原字节回滚，全部 5577 个恢复文件
重新对比快照哈希，差异为 0。快照原件与 VPS 文件始终未修改。
当前迁移计划仍返回 `migration_conflict`，未执行 scenario apply、运行时迁移或旧 reader 删除。

### 后续条件与删除候选

先以独立缺陷工单修复角色卡注册 ID 与 scope/path 校验契约，保持既有 ID、资产绑定、
历史和运行记录不变；补合成入口回归后重做完整真实恢复。再明确处理非 authored 外部引用，
重生成计划，并完成真实数据隔离 apply/rollback 与加载等价证据，才能继续生产 T5-B。
本次仅实现了 world 最小修复候选，完整恢复未通过，故未满足其生产执行条件。
T5-C 删除候选仍为 authored resolver、DataPaths、registry 的旧 reader 分支及其专用
测试/文档；待实际安装迁移与加载证据通过后联删。本轮无删除、部署、发布或 T6–T9/HINT。

本轮仓库只更新本报告、迁移 inventory、总工单当前状态和已知问题；未改运行代码、
设置、静态资源或三端协议，无需客户端构建或浏览器/设备扩展验收。验证采用上述真实
运维入口和离线恢复检查，以及文档结构、链接、敏感值和 LF 差异检查；未将历史 CI
或旧合成测试计数当成本次恢复成功证据。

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
