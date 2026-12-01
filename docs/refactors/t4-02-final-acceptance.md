# DIARY-01 / T4 后续收口与最终验收记录

日期：2026-11-26；后续更新至 2026-11-30。状态：T4.1 / T3.2 代码已交付，T4 整体验收 **partial / not_verified**。
同日后续授权：用户要求部署到 VPS，已完成后端程序切换，详情见文末部署记录。
下文“没有部署”描述本报告原交付检查点，不能据此判断后续 VPS 状态。
用户最新指令覆盖原工单的 Draft、测试绿灯、设备及独立审查合并门禁；不覆盖如实记录证据的要求。
本后续单没有生产部署、生产数据测试、APK 或桌面正式发布。T3.2 后续施工和 CI 见文末；T5–T9、HINT 未施工。

## 合并事实与精确源码组合

| 仓库 | 原 T4 PR 最后 head | 原 PR 合并提交 | 本轮合同请求时 main |
|---|---|---|---|
| backend #38 | `a4360b97397647c8143754cb5af89baa817e54db` | `7409e3d6b0575ce07f523ee831602a66e7b87c5f` | `bcc7da2a96af426f86f34f2060b764e4e5795331` |
| desktop #14 | `c497124a8876204ba1c08d2d53af137084e61ff1` | `c598e5ac8b0a8ec5a814148b631315d6c5aff5f3` | `895f3e2081ade604a3770ed08da0f44dd2a40850` |
| mobile #21 | `706fe530ce7e6bfd31624e82a663c32435aeda6d` | `3a5d88d0528b308889790cdd3844db6d2a9a1a9b` | `6439fcea5ea3b964b6e8c4a8674ba30c89ffd2f3` |

原三仓先合并手机、桌面，再合并后端。默认提交/push/合并规则随后通过 backend #39、desktop #15、
mobile #22 同步。日记故障补测独立为 backend #40（head `9f64346`），媒体修补独立为 #41
（head `0748d7b9ce09159e393e0656a18ff17621a874f5`）。桌面和手机本轮集成文档 head 分别为
`8982a02`、`a22fb0f`，均已合并。表格记录合同派发时的 main，后续证据文档提交不能自动继承新的精确 SHA 结论。

T3.1/T3.1.1 已由 #37 合并 `d2fe511200b90f55e6dbead72e2a62608b238829`，过期状态已校准。
2026-11-26 时 T3.2 尚有 TurnSink 身份、Lore 快照、Schema 间接 Registry、TypeError 兼容、
Pipeline 属性代理五项；后续 C1–C5 已逐项交付，见 [T3 报告](migration-cutover-t3.1.md)。T5–T9 与 HINT 未开始。

## 实际修改、所有者与依赖

- DIARY-01 原修复已存在，未重复施工；本轮补真实 lease 占用及日记写入失败/退避恢复用例。
  唯一生成/存储和 Task/Work Session 所有权不变，见 [日记报告](diary-01-delivery.md)。
- T4 原 11 个旧测试已迁移真实 grant，未恢复 `_owner_qq` 或无 Session fallback。
  手机组合根已用正式方法引用减行，未提高结构门槛；本轮无额外 Flutter 运行时改动。
- 验收发现 inbox 全局字节被其他角色持摘要读取、生成图 ID lookup 覆盖调用者身份两处漏洞，
  本轮修补 `core/chat_media.py`、`core/image_gen.py`，补实际 HTTP/引用回归，详见 [媒体报告](t4-media-scope-followup.md)。
- 无删除文件；无新增 facade/adapter/bridge/wrapper、静默 fallback、白名单例外、重复业务状态或仅为旧测试服务的兼容实现。
  未更改 HTTP schema、配置字段、数据布局、scope 权限或客户端设置；无需管理面静态资源升级。
  所有实际媒体消费者已传 uid/char_id，工具与 HTTP 共用正式授权证据；无未迁移调用者。
- 其余修改是三仓状态、集成说明、迁移清单和 matrix；不借此删除 T3.2/T5–T9 旧入口。
  后续删除候选仍须各自工单的真实调用图、迁移与数据条件，本轮不授权清理。

## 自动检查与 CI

| 检查 | 实际证据 |
|---|---|
| 日记定向，Windows Python 3.12.13 | `python -m pytest tests/test_inner_diary_write.py tests/test_diary_backfill.py -q --tb=short`，53 passed |
| 媒体/产物/参考隔离，Python 3.12.13 | `python -m pytest tests/test_session_scope_cutover.py tests/test_chat_media.py tests/test_chat_artifacts.py tests/test_image_gen_reference.py -q --tb=short`，103 passed；修补前有实际越权失败 |
| 依赖/路径/schema 守门 | `python -m pytest tests/test_ar02_dependency_directions.py tests/test_memory_direct_path_lint.py tests/test_tool_schema_portable.py -q --tb=short`，229 passed |
| 本轮本地 Smoke | Windows / Python 3.12.13，`python -m pytest -n auto -m smoke --junitxml=.tmp/t4-02-smoke.xml -q --tb=short`，450 passed（170.75s），失败清单为空 |
| 矩阵/换行 | `python -m pytest tests/test_protocol_matrix.py tests/test_line_endings.py -q --tb=short`，3 passed；本轮新增文档 LF、相对链接与 diff 检查通过 |
| backend main `bcc7da2…` | [Tests](https://github.com/cicikat/PresenceKit/actions/runs/45746570095)：3.10/3.12 full、Architecture、Browser 全部 success；[Offline](https://github.com/cicikat/PresenceKit/actions/runs/45746570076) success |
| backend JUnit | 两版本各 parallel XML 9072 tests / 71 skipped / 0 failures / 0 errors；各 serial 77 tests / 0 skipped / 0 failures / 0 errors。71 项分类为跨仓 66、Windows-only 5；跨仓项在固定 SHA 三仓合同另外执行，Windows-only 不由 Linux CI 代验。不得把 XML tests 数直接当成 passed 数。失败清单为空 |
| desktop main `895f3e2…` | [CI](https://github.com/cicikat/PresenceKit-desktop/actions/runs/45747427964) frontend、Windows/macOS Rust success；此前功能源码完整 Vitest 653 tests、TypeScript/Vite build 通过 |
| mobile 功能源码 `706fe53…` | 既有完整 Flutter 479 passed、analyze 无问题、dev APK build 通过；未重做等价修补 |
| mobile main `07033f5…` | [Flutter/native CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/45744803953)、[Android instrumented](https://github.com/cicikat/PresenceKit-mobile/actions/runs/45744804032) success；不能当成物理手机 |
| mobile main `6439fce…` | [Flutter/native CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/45747410308) success；该 SHA 的 Android instrumented 另行跟进，不当成物理手机 |
| 本轮固定 SHA 合同 | [run 45747493358](https://github.com/cicikat/PresenceKit/actions/runs/45747493358) success；机器 evidence 的 requested/actual 三仓 SHA 全部等于上表，三端结果均 success；matrix compatible 仅指合同 |

JUnit 与隔离运行日志保存在本机 ignored `.tmp/t4-02-ci-media`、`.tmp/t4-02-live-runtime`。
只读摘要包含合成身份/请求结果，正式凭据和私人配置未入库；临时服务已停止，原客户端配置逐字节恢复。

## 桌面实际窗口与 HTTP 证据

Windows Tauri debug 窗口使用 desktop `c497124…` 运行时代码；后续合并只改文档，运行时代码 diff 为空。
隔离 localhost 服务与公共角色 A/B；通过正式 capture_turn、artifact、reasoning 存储入口预置样本。
这是合成历史/产物的真实读取验收，不是模型生成质量或生产内容验收。

| 工单项目 | 实际操作、请求与可见结果 |
|---|---|
| A 绑定、普通聊天、附件 | 2026-11-25 已实际完成，HTTP `/desktop/chat`、`/upload/ingest` 与历史均带 A grant；模型回复读出合成附件词。上游辅助鉴权失败仍单列，不宣称全模型健康 |
| 历史、思考 | 本轮开窗显示 A 样本历史；展开思考显示合成 monologue；`/chat/turns/t4-02-seed-a/reasoning` 200，同 A grant |
| 产物预览/下载 | 实点文本预览显示样本 Markdown；实点图片预览打开 modal（1×1 PNG，不能代表大图观感）。两种产物预览、下载均 200；系统保存对话框保存成功，文本内容一致，PNG SHA-256 与源一致 |
| B 隔离 | 实际选择 Fixture Peer，A 气泡/产物消失；正常键盘选项绕开原生 popup 自动化点击限制，未绕过目标校验。同窗口实际 B grant 补只读 HTTP 核对：A 媒体 410、产物预览/下载 404、显式 A 历史 403；A 思考 200 但 entries=[]、available=false。相同 A grant 的对应读取均 200 |
| 断网/恢复 | 停止隔离后端后发送合成样本；恢复后只查询原回执，没有 `/desktop/chat` POST 自动重发。服务重启初始化的角色变更另触发正常角色绑定，不能把该次 create 解释为旧请求重放 |
| 同角色后端重启 | 保持 A 后再次重启隔离后端；发送新样本返回 404 `session_not_found`，窗口显示“暂时无法连接当前角色。请重新打开聊天窗口后再试。”；没有自动 create/重发 |
| 关闭/重开 | 关闭失效窗口再启动，新增 create 201，A history dates/day 200，原样本历史可见；被拒绝请求没有自动重发 |

HTTP audit 记录 path/status、是否带 grant、合成 owner/角色和 request_id；本轮思考、产物成功读取均携带
冻结 A grant，B 读取使用另一个实际 UI grant。原始 grant 不写入本报告。
回执 GET 用于未知结果核对，不属于生成请求重放。角色 B 对 A 的真实已完成聊天回执隔离仍由既有自动
测试覆盖，本轮没有额外预置跨角色 completed receipt 进行 UI 攻击；该细分人工场景未单独执行。

## 合同逐项归属与验证入口

| 合同 | 实现所有者/消费者 | 对应验证 |
|---|---|---|
| discover/create/hold/失效；无 refresh/destroy API | backend session_scope、桌面 RealitySessions、手机 DeviceController | backend `test_session_scope.py`、`test_session_scope_cutover.py`；desktop `src/shared/api/sessionScope.test.ts`；mobile 现有 session 用例 |
| Header、owner/char/domain、错误码 | backend session_requests、三端 HTTP transport | 三仓 protocol fixtures；backend scope cutover；桌面本轮旧 grant 拒绝与 A/B HTTP |
| request_id、msg_id/turn_id、持久回执 | backend owner_turn/session_scope、桌面回执与手机 outbox | `test_dedupe_key_stability.py`、`test_mobile_realtime.py`；desktop chatReceiptPolling；mobile chat recovery/outbox/protocol |
| media/attachments、artifact preview/download | backend scoped upload/ledger/artifact；桌面 IPC，手机 BackendClient | `test_chat_media.py`、`test_chat_artifacts.py`、`test_image_gen_reference.py`；本轮桌面预览下载和 B 拒绝 |
| history/reasoning | backend chat_log/reasoning；双端读取 | `test_event_log_known_violations_fixed.py`、`test_reasoning_turn.py`；本轮桌面真实窗口 |
| transcription/voice receipts | backend scoped transcription/receipt；桌面/手机录音消费者 | scope cutover 和双端既有语音/迟到结果回归；本轮手机物理录音 NOT RUN |
| 角色/连接/过期/重启与未知结果 | 三端会话和请求生命周期 | scope cutover、桌面 sessionScope/authGate/chatReceiptPolling、手机聊天恢复与 stale generation 回归；桌面实际重启/重开 |
| owner 共享 poll/ACK 游标 | backend mobile queue、手机 durable inbox | `test_mobile_realtime.py`、三仓 protocol fixtures、手机 protocol/ACK 用例；本轮物理手机 NOT RUN |

固定组合命令：backend `python -m pytest -n 4 -q -ra tests/test_protocol_fixtures.py tests/test_activity_contract.py`；
desktop `npm test -- --run tests/protocol-fixtures.test.ts`；mobile `flutter test test/protocol_fixtures_test.dart`。
逐项自动测试覆盖与上述真实窗口证据组合使用，不能把 fixture 合同声明为每个完整端到端场景均已执行。

## 未完成项与下一步

- **手机真机十项全部 NOT RUN**：本轮多次 `adb devices` 为空；用户确认有测试机，已请求连接及 USB 调试授权。
  未安装本轮 dev 包。待设备可用后按原工单第 9.2 节逐项验收，包含普通聊天、切换、录音转写/语音回执、
  前后台、过期、重启、断网、不重绑不重放、迟到响应隔离、owner 共享 poll/ACK。
- **独立审查未记录**：由用户协调 ChatGPT，Codex 不代签。按用户指令已合并，仍不能把审查记为通过。
- **桌面细分人工场景**：A 已完成回执的 B 攻击、真实模型生成大图和大附件完整观感未在本轮重做；
  已有隔离测试不替代这些人工证据。整体 matrix 必须保留 not_verified。
- 无生产部署或正式发布授权；旧无 Session 客户端不能直接搭配强制 Session 后端。

## 同日后续：用户授权 VPS 部署

用户在原报告交付后明确要求先部署 VPS，以恢复前端使用。已部署后端 main
`3aefc4031c9f2027d740a6c3431b98e79df96de6` 的 113 个变化程序文件。
基于实际线上文件哈希和上次 P2 清单比对，保留历史记忆、模型和管理面既有定制；
历史记忆查询接线迁到 `RealityContextReader`，没有恢复已删除的 Pipeline 门面。
来源 SHA 与服务器 overlay 差异分别记录在部署 manifest，不能把定制安装声称为未经修改的 Git tree。

候选使用公共资产和隔离数据验证：Session/日记/媒体/图像参考/思考 189 passed，
上下文与思考 47 passed，历史查询的 frozen scope、seed/none/群聊闸门及 prompt 接线 3 passed。
未执行生产聊天、模型故障注入或私有记忆检索测试；没有配置或数据迁移。
按工作入口规则没有默认创建新数据备份，仅保存本次覆盖程序文件和校验清单用于回滚。

停止服务到健康恢复 8.16 秒；独立复核：服务 active/running、NRestarts=0，健康 200，
无凭据健康 401，能力发现 session_scope=v1，Session create 201 且角色匹配；
无 Session 的聊天和历史入口均 422 session_scope_required，未执行测试消息。
所有部署程序哈希、私有配置及历史模块保护哈希匹配；Traceback/ImportError/
ModuleNotFoundError/SyntaxError/startup failed 五类启动错误计数均为 0。

部署与独立验证记录保存在本机服务运维目录；服务器 stage 保留程序回滚副本，
失败恢复不会自动回滚用户数据。本次只部署后端，没有发布 APK、桌面安装包或 GitHub Release。
前端应重新打开聊天窗口以签发新 Session。手机真机、独立审查及原人工缺口仍未关闭。

## T4.1 A 后端语音回执修补（未部署）

2026-11-26 后续工单 A：`core/audio_perception.py` 原先先 pop 再检查 scope；
新用例在旧实现实际失败四次：错误 owner/角色/通道销毁合法回执，错误 domain 甚至取得 payload。
现在先核验 owner/角色/domain/world/通道与有效期，再原子 pop。没有 await 或网络临界区，
并发合法消费者只有一个获得 payload。过期清理、合法 scope 的改文/分析关闭销毁、多段与 marker-only
沿用原安全语义。Session grant ID 仍不作为回执业务主键，同 frozen scope 更换 grant 不改变归属。
QQ 使用直接 impression，未经过此一次性 HTTP 回执缓存；无显式 scope 的原路径仍解析 Reality 身份。

`python -m pytest -n 4 tests/test_audio_perception.py tests/test_a3_voice_marking.py
tests/test_session_scope_cutover.py tests/test_mobile_chat_channel.py tests/test_ar02_dependency_directions.py
-q --tb=short`：Windows / Python 3.12.13，335 passed（48.32s）。
没有新增 API、配置、持久数据、facade、兼容 fallback 或第二份所有者；手机修补单独交付。
本项尚未生产部署，不把此前 VPS 部署证据转记为本补丁已上线。

## T4.1 A 三仓修补交付（2026-11-27）

后端 [#44](https://github.com/cicikat/PresenceKit/pull/44) 合并
`a4157b8269aea0b1413c1c64ff6e4ecd25a5600b`；Tests 45761179894、Offline 45761179897 success。
手机 [#24](https://github.com/cicikat/PresenceKit-mobile/pull/24) 合并
`7930d159ce9691fb4b5f4c0e6b86f9541d917429`；Flutter 45762627232、Android instrumented 45762627227 success。
桌面 [#17](https://github.com/cicikat/PresenceKit-desktop/pull/17) 合并
`f4e89e43675d3089a6825cb44863927855a4d49f`。

手机通过既有 ProfileAppearanceController grant/generation 捕获 VoiceInputScope，录音、转写提交、
缓存、取回执和 outbox 使用冻结身份；删除 sendChat 隐式取缓存和仅 token/文本匹配的路径。
桌面同样实际存在迟到缓存和 ABA 问题，已由 RealitySessions 冻结 grant/revision，
单次及连续录音携带同一归属；原生配置变更通知使跨窗口连接失效可见，不传递凭据。
两端乱序响应不能覆盖新缓存，失效工作不自动重绑或重放。没有新增 Session 所有者、API、
持久格式、facade 或降级分支；回执由既有 outbox/发送入口单次取出。

手机旧实现复现同 token/文本跨角色和迟到 A 结果被 B 使用；修复后定向 136 passed，
完整 Flutter 495 passed，analyze 无问题，补充正式 profile ABA/结构回归 28 passed。
桌面旧实现三项失败；修复后 120 文件 659 passed，TypeScript/Vite build 通过，
Rust 配置写入 11 passed。客户端源码与命令明细见各仓现有 integration 记录。

物理设备现已连接。隔离包 `com.presencekit.mobile.dev.t41` 使用上述手机源码，
仅改测试包后缀及加入 integration_test，未覆盖正式或既有 dev 包。
后端为上述冻结源码的独立公共 fixture；模型和 STT 为合成 HTTP 边界。
首轮 B-01 等待 UI 回复超时，未观察到聊天 POST，正在排查测试入口；B 项尚不记 PASS。
这不等于原生录音、真实模型、真实 STT 或全部设备验收通过，亦未部署生产。

## T4.1 / T3.2 最新交付与设备证据（2026-11-30）

T3.2 C1–C5 均已独立提交、push 并合并：[#46](https://github.com/cicikat/PresenceKit/pull/46)、
[#47](https://github.com/cicikat/PresenceKit/pull/47)、[#48](https://github.com/cicikat/PresenceKit/pull/48)、
[#49](https://github.com/cicikat/PresenceKit/pull/49)、[#50](https://github.com/cicikat/PresenceKit/pull/50)。
最后功能 head `c576e6bc288cfe6eeae9147c2efa0228e75f6f72`，合并 `50fba954c9cd3d3c0d9ae6a898b61b4451db592d`。
[当前功能 CI](https://github.com/cicikat/PresenceKit/actions/runs/46281022675) 全绿：Python 3.10/3.12
各 9034 passed / 71 skipped / 13 subtests，隔离复核各 82 passed；Architecture 199 passed，Browser success。
[Offline](https://github.com/cicikat/PresenceKit/actions/runs/46281022632) success。中间本地失败仍保留在 T3 报告。

固定三仓组合经 [合同运行 46281206869](https://github.com/cicikat/PresenceKit/actions/runs/46281206869)
验证为 compatible；已下载机器 artifact 并核对 requested == actual，三项均 success：

| backend | desktop | mobile |
|---|---|---|
| `50fba954c9cd3d3c0d9ae6a898b61b4451db592d` | `0eb449f626ab5eb6a95ee907b819f2bf470d3e8e` | `0585b768fc1fa3d983f63e5e16856a72c804d4fd` |

桌面该 SHA [CI](https://github.com/cicikat/PresenceKit-desktop/actions/runs/46119474942) success；
手机该 SHA [CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/45982004861) 与
[instrumented CI](https://github.com/cicikat/PresenceKit-mobile/actions/runs/46208165983) success。
后续纯证据提交不自动继承新的精确 SHA 结论；上述合同不是设备 verified 声明。

真机：PJF110 / Android 14，隔离包 `com.presencekit.mobile.dev.t41`。
初始 archive 为手机 `7930d159ce9691fb4b5f4c0e6b86f9541d917429`；加入
[#25](https://github.com/cicikat/PresenceKit-mobile/pull/25) 的录音手势修补后，169 个 lib / Android
运行文件与合并 `6aedfe834ed3853d53901bf48ddcf14b93d6c112` 逐文件比较一致。
仅测试包后缀、integration_test SDK 依赖及外部 harness 有测试覆盖层；未覆盖正式或原 dev 包。
测试后端是 `a4157b8269aea0b1413c1c64ff6e4ecd25a5600b` 的独立公共 fixture，
真实 HTTP/Session/Pipeline/ledger/音频消费，LLM 与 STT 为合成 HTTP 边界。该设备组合与上表合同组合分开记录。

| 编号 | 当前证据 | 结论与范围 |
|---|---|---|
| B-01 | 真机输入，实际聊天 POST 200、角色 Session/request_id、可见回复 | PASS（合成模型） |
| B-02 | 设置页 A→B→A；B 的聊天/历史走 B grant，恢复 A 后仅显示 A 样本 | PASS；实体 integration runner 通过 |
| B-03 | 实际发现经典布局内层 Tooltip 抢占长按；旧控件测试录音 0 次。#25 修补后原生录到 47,347 字节，转写/聊天均 200，模型边界看见 voice hint | 正常录音链通过；STT 质量未测，迟到/切角色录音生命周期仍待验收。该轮 runner 曾因 ErrorWidget.builder 收尾失败，未写整轮 PASS |
| B-04 | 实际退后台、再回前台，A 历史恢复；HTTP 恢复活动/历史读取 | 正常恢复 PASS；异常迟到链见 B-09 |
| B-05 / B-06 | 已准备可控过期/真实进程重启 harness，但安装后设备锁屏，未执行业务步骤 | NOT RUN |
| B-07 / B-08 | 已准备实际 USB loopback 断链/恢复和 POST 次数核对 | NOT RUN；构建或控制代码不等于验收 |
| B-09 | 迟到 A→B / A→B→A / 连接变化 | 真机 NOT RUN；三仓自动回归另有证据 |
| B-10 | owner 共享 poll/ACK / 持久收件箱 | 真机 NOT RUN；固定 SHA 合同通过不替代本项 |

B-02/B-04 的最终实体 runner `physical role history and background recovery` 为 1 passed（26s），
角色及后台恢复 UI/HTTP 均已核对。没有把模拟器、桌面浏览器或 Flutter widget 用例记为真机。
后续生命周期 runner 停在安装/锁屏阶段并超时，清理隔离包也被设备拒绝；没有清除正式数据或改变安全设置。

桌面 completed receipt 的单独隔离样本已完成：先真实执行 A 聊天并完成落盘，A 读取返回
HTTP 200 / completed / result；B 持同一请求号读取返回 HTTP 200 / unknown，且没有 result 或 turn_id。
请求记录仅保留脱敏摘要 `6212fa53a157`，不记录原始 Session。使用上述 fixture backend，模型合成；
这是实际完成请求的授权隔离，不是 pending 样本，也不是原生 UI 攻击操作。

另已从当前桌面 SHA 编译隔离原生测试目标：独立 app identifier、窗口标题、开发端口，
仅公共 loopback 凭据，sensor/visual perception 关闭；没有改现用客户端设置。
Windows 自动化启动返回 `GetCursorPos failed: 拒绝访问 (0x80070005)`，刷新窗口列表后也无测试窗口。
因此真实生成大图/较大附件完整原生 UI、桌面语音生命周期仍 NOT RUN，不能用编译通过替代。

已请求用户解锁手机及 Windows 后继续。独立审查仍由用户协调，未代签；overall 保持
`partial / not_verified`。本批 A/C 修补未部署生产，未发布正式 APK、桌面包或 Release。
## 2026-12-01 桌面 Session 后续修复（partial）

原文后端重启需重开窗口为历史验收结果。桌面后续修改原 RealitySessions：过期新操作续建、
临时绑定失败释放、明确失效按代际清除，下一次新操作重新绑定；当前失败请求不自动重放。
权限拒绝、冻结媒体与未知 request_id/receipt 对账合同保留。21 项定向桌面测试通过；
真实后端重启、断网/丢响应与双设备尚未复验，不能将新的代码行为写作实机 PASS。

