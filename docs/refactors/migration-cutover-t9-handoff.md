# T9 验收与接手记录

更新：2026-12-02 19:29（UTC+8）。**partial / OPEN，总工单不能关闭，HINT 冻结。**
用户要求额度耗尽前优先保存报告。后续每个验收结果追加时间、SHA、命令/实际入口、结果和日志，
不覆盖历史失败，不把合同/构建/合并替代原生实测或生产一致性。
本轮未修改生产程序、未停服、未迁移真实数据、未正式发布客户端。

## 1. 已合并交付与版本

| 项目 | 交付 |
|---|---|
| T9-A 程序 manifest/同步/回滚 | [后端 #84](https://github.com/cicikat/PresenceKit/pull/84)，merge `18165f4a2399324e806822048d5d511ad9868d19`；已有 builder/updater 增加 commit、SHA256、退役程序清理、私有范围保护及 program-only 回滚，没有第二套部署框架 |
| T8-F 显式角色迁移 | [#85](https://github.com/cicikat/PresenceKit/pull/85)，merge `421a084cec3f9624ac4e4f1facfd14225455b6b5`；QQ/media/Dream/scheduler/tools 迁移，旧 get_active_char_name 删除，角色/owner/延迟/无角色负例已测 |
| T8-G 定义模块直导入 | [#86](https://github.com/cicikat/PresenceKit/pull/86)，merge `afe356eae4cb17e1d0d27afa9749be1540b8b90c`；scheduler/agent_runtime 包根重导出删除 |
| T8-G 遗漏测试入口 | [#87](https://github.com/cicikat/PresenceKit/pull/87)，merge `74c348de2a3e40184647100d70331b9a0cf3014b`；Watch 测试改向定义模块，门禁覆盖 package alias；Tests 46868019827、Offline 成功 |
| T9 共享 Control/Recovery 合同 | [后端 #88](https://github.com/cicikat/PresenceKit/pull/88)、[桌面 #25](https://github.com/cicikat/PresenceKit-desktop/pull/25)、[手机 #29](https://github.com/cicikat/PresenceKit-mobile/pull/29) 均已合并 |

T8-F/G 详细消费者/保留理由见 [F/G 报告](migration-cutover-t8-f-g.md)。T7 按用户确认已完成并部署；
T7-C.1 草稿是独立九条 review 线索，不能称九个已确认 bug，也未在本单修复。

| 仓库 | 最新合并合同 SHA | 本轮产物/运行源码 |
|---|---|---|
| backend | `781f9b63f6c852a259a10903291965e696af54fc` | 手机服务导出 `afe356eae4cb17e1d0d27afa9749be1540b8b90c`；后续 #87/#88 仅测试/合同 |
| desktop | `86838e16c6e613f2df7ecc1e9b9af36903726be7` | 全套/build/Rust 和原生包基线 `98b840db035ffe9d3ad732a242996ad08b6d349f`；#25 仅测试 |
| mobile | `9e76ebead1550aa576b98ff6db67fc49cda94c98` | 真机 APK 导出 `51ed607f06f1a1c9afd585c618f34aa60f28d41c`；#29 仅测试 |

[精确 SHA 联跑 46869791384](https://github.com/cicikat/PresenceKit/actions/runs/46869791384) **success**：
实际 checkout 与三仓输入完全一致，provider+recovery、desktop consumer、mobile consumer 成功。
protocol.json/JUnit artifact 已下载到 ignored `.tmp/t9-protocol-evidence/`，
现有 `.github/protocol-matrix.json` 已按实际证据更新；后续提交不继承精确 SHA 结果。
新增 `conversation_control.json` 在原 fixture 中覆盖 running 优先、withdrawn/visibility、stopped terminal，
mobile archive/restore=403 与 desktop chat.recovery。后端用真实挂载路由，两端用生产消费者，未新造协议所有者。

## 2. 自动验证账本

| 检查 | 实际结果 | 本机 ignored 日志/证据 |
|---|---|---|
| #84 updater | 最终31 passed；Tests/Offline 成功 | `.tmp/t9-updater-final.log`；Actions 46860906423 / 46860906341 |
| F 本机全量 | 初轮9276 passed/5 failed/13 subtests；4项角色 fixture 后修，余下 Windows 默认编码项同测试 `-X utf8` 通过；原失败保留 | `.tmp/t8f-full.log`、`t8f-final-recheck.log`、`t8f-unicode-recheck.log` |
| F/G 最终 CI | #85 成功；#86 原双 Python 各1项 Watch root alias 失败，#87 修复后全绿（含 Architecture/Browser/Offline） | Actions 46865566955、46866427017、46868019827 |
| #88 定向 | 初轮101 passed/2 failed（Path漏import）；补齐后58 passed/45 deselected | `.tmp/t9-contract-backend.log`、`t9-contract-backend-recheck.log` |
| #88 CI | code Tests46869665836成功；merge Tests46869679892在本报告检查时仍运行，Offline成功 | GitHub Actions，继续跟进merge SHA |
| desktop 基线 | 122 files/680 passed；生产前端build成功（chunk warning保留）；cargo check成功 | desktop `.tmp/t9-{tests,build,cargo}.log` |
| desktop 新合同 | 5 passed | desktop `.tmp/t9-control-contract.log` |
| mobile 基线 | analyze无问题；503 passed；dev debug APK构建成功 | mobile `build/t9-audit/{analyze,tests,build}.log` |
| mobile 新合同 | 初次测试构造器漏settingsStore编译失败；补齐后6 passed | mobile `build/t9-audit/control-contract.log` |
| 源码安装同步补充 | **32 passed**，code `4d1d5eb`、[#89](https://github.com/cicikat/PresenceKit/pull/89)；取消SHA pin的故障注入触发真实CLI断言失败1项 | `.tmp/t9-source-sync-tests.log`、`t9-source-sync-red.log` |

后续复查：#88 merge Tests46869679892也成功；手机#29的flutter与finance-native成功
（Actions46869725451，非新merge SHA运行，不混称merge head）。
桌面merge CI46869711571失败：frontend新增合同1项ENOENT，旧workflow backend pin未含新fixture；
Windows Rust/Chromium成功，macOS job失败原因待读原日志。已独立提交workflow pin修正，
交付分支 `codex/t9-protocol-fixture-pin`，其PR/合并/后续CI仍须查询最新状态。

## 3. 本轮实体手机

实体 PJF110；独立 application ID `com.presencekit.mobile.dev.t9control`，标签 `T9 Acceptance`，
1.3.0/code87；aapt在运行前核对。Flutter runner结束会自动卸载测试包。
stop runner构建包SHA256 `4c53138d2c774849dd1303f22f75262c91ce2cfb3ca4178377bcc1e370bc5483`，
后续runner重建APK不继承此哈希。

| 实际入口 | 结果 |
|---|---|
| 手机发送→模型等待→UI停止→持久stopped | PASS，CONTROL_PHYSICAL_MODEL_STOP_PASS |
| 另一端scoped HTTP执行→手机UI停止 | PASS，CONTROL_PHYSICAL_CROSS_CLIENT_STOP_PASS；另一端不是原生桌面 |
| 手机长按删除→scoped HTTP恢复→手机重读→再删除 | PASS，CONTROL_PHYSICAL_DELETE_RESTORE_DELETE_PASS；恢复不是桌面点击 |
| A→B→A，已删除轮次保持不可见 | PASS，CONTROL_PHYSICAL_ROLE_ISOLATION_PASS |
| 当前真机语音/离线迟到/重启/共享poll ACK/双原生同时在线 | 本轮NOT RUN，不能挪用旧T4证据 |

stop runner 1 passed/36s；control runner 1 passed/54s。第二次安装等待OEM确认，用户允许后继续。
最新复查正式包 `com.presencekit.mobile` 仍为1.3.0/code88。
交接摘要曾记载旧 `.dev` 包，最新 `pm list packages presencekit` 只显示正式包；
缺少可靠本轮前后逐包原始记录，**不能断言所有旧开发包均保留，也不能断言由本轮卸载**。
后续先核对原始清单/安装记录，禁止擅自装不同版本覆盖用户数据。

服务使用公共角色、合成凭据、loopback模型/STT，audit hook拒绝外网socket，无真实provider/计费成功证据。
本机证据均在 backend `.tmp/t9-acceptance/`：`{stop-device,control-device,server}.log`、
`backend-device-runtime/audit.jsonl`、`backend-device-source.json`、`mobile-device-source.json`。
复用旧integration harness，只改隔离包身份、fixture根和桌面通道注册，未改手机业务源码。
截图若存在于runtime，接手逐张检查后再引用可见结果。

## 4. VPS 源码唯一化：尚未通过

本轮**只读**。安装最接近已合并T7 commit `8766dfb`：903个审计文件无缺失，仅`config.example.yaml`不同；
另有3个不在正式源码中的可执行文件：`core/memory/historical_import.py`、
`core/memory/historical_memory.py`、`scripts/import_historical_memory.py`。只读扫描未找到现存导入消费者。
初次范围未复用正式PROGRAM_ROOTS的tools等完整边界，最终应直接用manifest核对，不能把局部一致当全树通过。

systemd active/running、NRestarts0，cwd/main.py匹配，无PYTHONPATH或配置路径override；
鉴权health200/无鉴权401。首版脚本把venv解释器symlink解析到系统Python误判false；
后续 `/proc/PID/exe.resolve()==venv/python.resolve()` 为true，该误报不是故障。
仍缺进程内全部module.__file__来源直接证据。

安装缺VERSION，普通updater的v1/layout准入不能直接用。预检marker检查了错误的历史文件名，
**未证明真实data/layout_version.json缺失**；必须按正式路径重查，不得伪造标记绕过。
原91文件替换收据不代表完整源码一致。

确定GitHub源码 `8766dfbe2769719ecf97a763c4b9e99f306191a9` 已构建
`dist/PresenceKit-v1.3.0-program.zip`，SHA256
`a317b63d24930b509d8f5c1c5de543da37b3691aff060348d8dd6dab508f3fe3`；**未上传/安装**。
允许正常版本时差，不擅自部署最新功能。

本轮补充（#89已合并，merge `27f6b753381a86035652f63d7b893be9ee5c9291`，CI运行中）：现有updater的 `--program-only-sync --source-zip --sha256-file --source-commit`，
仅用于已独立核对数据兼容commit的源码安装同版本修复；复用manifest/apply/rollback，
强制停服/完整SHA/checksum/包校验，不迁移数据、不sync依赖，不改变普通v1升级禁止降级规则。
32项通过，包含错误SHA零写入、旧程序清理、重复同步保留最初回滚点、程序恢复和今日数据不变。
须确认此补充已合并并记录对应CI，再进行运维。

运维前：核对昨天既有backup原件/receipt、剩余空间、程序级回滚；按正式backup_state inventory
在停服边界计算受保护数据前后摘要，不新建全量备份，不用昨日快照覆盖今日数据。
已有备份ID `9744cbc6-ca14-4c69-97c9-aca7b3c5f0c6` 来自T7历史收据，**本轮未重新验证完整性**。
同步后立即恢复服务，核对manifest零漂移、无额外程序、健康/鉴权/角色/设置/只读关键链路。
脚本/结果：`.tmp/t9_remote_{audit,preflight}.py`、`.tmp/t9-production-{audit,preflight}.json`。
凭据在ignored运维位置，不写入报告或代码。

## 5. 正式所有者与保留债务

已补ARCHITECTURE、data-taxonomy及三仓接口目录（当前未提交）；data_registry已有
conversation_control canonical/reality/per_char_user条目，无需另造类别。

| 关系 | 正式职责/保留理由 | 删除前条件 |
|---|---|---|
| execution→control `_path/_BOOT/_mutation` | 同一控制库执行/提交事务，新增Core私有耦合 | control提供事务公开合同，竞态/重启语义等价后迁消费者 |
| recovery→control `_path/_mutation` | archive-first、visibility/source fence、repair/CAS | 同库事务正式合同覆盖原子性，不新建删除索引 |
| recovery→event_log私有reader/block parser | `_event_log_read_dir`、`_legacy_read_dir_if_eligible`、`_TURN_ID_RE`、`_block_key`、`_split_blocks`仍服务历史归档/投影 | 合法v1/v2升级fixture、原ID/锚点/lineage无损后切断，不恢复主召回 |
| recovery→short_term私有路径/写入/长消息 | UI历史和实体CAS恢复，保留后续无关轮次 | 正式历史归档读写合同等价覆盖后迁移 |
| request receipt与execution/control | 前者request幂等/响应恢复，后者stop/commit/visibility，职责不同 | 全消费者/未知结果/重启合同迁完才删适配 |

此表仍需同步既有 migration inventory，不扩架构白名单、不全盘重构。T0–T3.2关闭边界继续保护；
T3.2报告头已标完成，历史open检查点保留。

## 6. 运行中检查与接手顺序

1. 源码安装同步补充32 passed：code `4d1d5eb`、#89；跟进merge及CI，不把本机测试当当前head CI。
2. 原生桌面第三次构建也已失败：原session16966，desktop `.tmp/t9-native-build-final.log`。
   三次均磁盘不足（os error112，lib.rmeta/静态归档写入），不能写PASS。
   Cargo限定包clean回收17.5GiB后仍失败；debug=0/incremental=0。
   下一步先评估产物空间及嵌入资源；不要原命令反复重跑。可研究隔离导出仅构建可执行所需rlib，
   但尚未实施，不得偷偷删正式前端资源来换取通过。
   `.tmp/t9-native-config.json`隔离identifier `com.presencekit.desktop.t9acceptance`、标题
   `PresenceKit T9 Acceptance`；使用production dist，无安装器/正式发布。
   exe位于本次专用Cargo target的debug目录（本机命令记录可查）；禁止替换用户原有tauri-app。
3. 构建完成后为新进程cwd放独立 `config/client.local.json`：backend/WS仅loopback18766，
   fixture desktop token，sensor/visual关，diary无本地源；确认配置命中与appdata隔离再CUA。
4. 手机隔离后端原session66620，端口18766，`.tmp/t9-acceptance/device_server.py`；
   继续测试前确认仍存活。结束只停止该精确进程并移除该端口adb reverse，不杀其他服务。
5. #88 merge CI成功、手机#29 PR检查成功；跟进#89 Tests46871561855/Offline46871561848、
   桌面fixture pin补充PR及CI（另查macOS失败），报告提交自己的CI也须跟进。
   固定SHA合同artifact已归档、既有matrix已更新。
6. 完成VPS前置、正式程序同版本同步和全树/保护摘要/来源验收，不能仅记录残留而勾选通过。

工具session ID只适用于原会话；接手以日志/进程复核。通用递归缓存删除曾被自动审批拒绝，未绕过；
随后Cargo自身 `clean -p tauri-app` 在本次专用target成功，未清理其他项目。

## 7. 未完成矩阵与关闭门槛

| 门槛 | 当前判定/下一步 |
|---|---|
| T8-F/G | 代码已合并最终CI绿；补F/G报告最终状态 |
| 三仓control/recovery合同 | PASS，仅表中精确SHA；待artifact/matrix更新 |
| 原生桌面冷启动/离线/慢偏好/慢后端/设置/辅助WebView | NOT RUN；先解除磁盘构建阻塞，再真窗口验收，含鉴权前禁止请求、迟到结果与配置重开 |
| 双原生同时在线stop/delete/restore | NOT RUN；另一端HTTP runner不替代桌面点击 |
| 当前真机语音/失效grant/重启/离线迟到/共享poll ACK | NOT RUN；现有t41 harness可复用，先审查包身份和权限，不能用旧T4结果替代 |
| stop/commit竞态、T7防复活、合法旧归档升级 | 已有后端专测/CI；最终逐项映射未完成；复用conversation execution/recovery与T7测试，禁止真实数据删除测试 |
| owner/char/domain、日记、工具暴露/配置及恢复初始化 | 既有阶段证据可查；当前最终组合尚未逐项映射，保留精确版本限制 |
| VPS正式manifest全文件/无旧程序 | FAIL/待修：3旧程序、模板差异、完整范围、正式sync及保护摘要/来源 |
| 独立review、T7-C.1 | 未完成；不把线索当确认bug，不偷偷扩大施工 |
| 总工单/HINT | OPEN/冻结；所有必需项闭环或用户明确重定义验收范围后关闭 |

## 8. 工作区保护

后端六份cc-tasks预先存在的删除与未跟踪T7-C.1草稿、手机五份平台生成文件修改，
均非本任务改动，禁止stage/restore。当前本任务未提交项以git status核对：
验收报告/功能地图、既有inventory/主工单状态；updater补充已独立code提交至#89。
每次追加验收及时保存并独立交付；未完成项不得因为额度/上下文限制改成PASS。
