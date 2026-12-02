<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `cc-tasks/PresenceKit_迁移遗留架构彻底切断工单_2026-11-22.md` 第 714–890 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`cc-tasks/PresenceKit_迁移遗留架构彻底切断工单_2026-11-22.md`。类别：过程工单，归档保留 -->

## 0. 执行前基线与范围

本次远端核查 main：
- backend `828fd89b2ed636aa2d27c757d27b39507fc50bc3`
- desktop `b948a42afed11f1a0e45061f3082fbff77613f04`
- mobile `7387ee1da56fb073f97d4b06a1e9095853db99f9`

三仓最新 main 与前次审查相同；本轮额外读取了直接 push 的非 PR 提交。执行前重新 fetch 三仓 main，检查直接提交、merge commit、未合并分支、工作区以及线上实际运行 SHA；不要将本地未提交修改当作远端事实。基于当前 main 施工，禁止回到旧工单所列 SHA 覆盖并行功能。

- T0–T3.2 代码已收口，不重复施工；T4/T4.1 已合并，整体验收仍 partial；DIARY-01 已随此前授权部署，生产日记实际生成需观察。
- T5–T9 尚未开始，HINT 继续冻结。不得将 T3.2 已完成误写成 open。
- 用户已授权默认提交、push、merge；测试/设备/独立审查状态真实记录，不把其作为默认合并门槛。生产部署、正式发布、真实数据迁移 apply、T7 正式切换仍需各自明确授权。旧工单相反的合并要求以本条为准。
- 不新增兼容 facade/adapter/bridge/wrapper、第二份状态或宽泛 fallback；不为通过门禁降低断言、增加白名单、跳过测试。已有正式 Rust HTTP bridge、受控 SDK close、明确的网络错误处理和离线恢复能力不是因名称类似就应删除的迁移垃圾。

### 证据来源

- 原始总工单 2026-11-22、T4.1/T3.2 收口工单 2026-11-26。
- 后端直接提交 `d961cf056e`（控制底座）、`a8bdb57a70`（停止）、`3300f9fc4a`（Python 3.10 与清理）、`6dbc42d078`（删除/恢复）、`e926775086`（三端状态）、`6f5c0eca23`（撤回与准入竞态）、`a2827300fb`/`9414e24d29`（交付记录）。
- 桌面 `df28376a70`、`9569de6535`、`b16dd332b9`、`0eb449f626`（停止、删除、恢复与 UI）；PR #18/#19（启动与循环依赖）。
- 手机 `0810487708`、`0585b768fc`（停止/删除/再次删除）。
- 后端 `docs/archive/conversation/conversation-control-delivery.md`、`docs/memory.md`、`docs/modules/security/security.md`、`docs/three-repo-interface-catalog.md`、`docs/archive/conversation/PresenceKit_聊天轮次删除与双端停止工单_2026-11-27.md`。
- 后端 `docs/archive/companion/t4-02-final-acceptance.md` 与 `docs/archive/system/migration-cutover-inventory.md`。已有固定三仓合同及最新 main CI 成功，不等同于新增功能全部真机验收；旧 14 项失败是历史快照，不当作当前 CI 失败。

## 1. T4-CONTROL：新增独立验收包（可与 T5 调查并行）

只对现有实现补审查与测试，失败才定点修复，不重新设计聊天系统。实际入口包括 `admin/routers/conversation.py`、`core/conversation_control.py`、`core/conversation_execution.py`、`core/conversation_recovery.py`、既有 session_request/桌面持久 receipt、双端状态控制消费者。

### 1.1 真实执行与停止

- 明确 request_id、execution_id、turn_id、WS msg_id、deletion_id、operation_id、credential hash 与 grant 的作用域及转换时点，不相互替代，不靠文字去重推断。
- `queued/running` 可停；`committing/completed` 不回退；`stop_requested` 不冒充 `stopped`。先 stop 后 POST、lookup/admit 之间 stop、断开 HTTP waiter 后跨端 stop、重复 stop、provider stream close、prepare 子任务、工具循环及非流式生成均验证。取消不得进入普通错误重试或 fallback；已执行外部工具不回滚，不承诺上游立即停止计费。
- 真正停止的展示记录保留在 `stopped_turns`，不得写入正式学习记忆或被 T7 当作完成事件；恢复 stopped 记录也不运行模型。
- 同 owner/character/reality 的另一设备可按 execution_id 控制；request stop 按原 credential 隔离。不同 owner/char/domain、缺失/失效 Session、错误 token 均拒绝；不得靠 UA 判权限。
- 控制库是独立 SQLite，保持单运行实例约束；重启遗留非终态为 interrupted，不续跑，不把 boot identity 与 request_id 混用。

### 1.2 状态、消息与客户端生命周期

- `GET /conversation/state`、mutations cursor 与 `conversation_changed` 是无正文控制面。revision 独立于 mobile final seq/ACK/history_index；WS 提示只触发重读，不充当 final；手机仍 final-only。
- 真实双设备验证停止/删除/恢复，A→B→A、旧日页面、延迟 HTTP/WS/history/stream-start、弱网、离线再上线、杀进程/重启、前后台、Session 过期及共享 poll/ACK。不得让已隐藏轮次、未知请求气泡或旧 outbox 恢复为可见；`withdrawn_requests` 按精确关联处理；恢复后状态重读可显示旧日数据，但不重发通知或模型请求。
- 桌面删除、恢复、repair 必须通过既有 allowlisted IPC/session/no-proxy 鉴权；手机不暴露恢复 UI/API。`chat.recovery` 仅由正式 scope 授予；显式 scopes 不能自动升级；admin 凭据另有既有管理权限。
- 删除 → 恢复 → 再次删除：新操作号与旧幂等号区分；冲突/失败不显示成功；403 不当网络错误换 scope 重试。
- 补测上轮 T4.1 未证实项：语音回执进入持久 outbox 后、尚未发出时 Session/连接变化与同角色重新绑定。当前缓存已有 VoiceInputScope，队列持久 scope 不含 grant ID；后端回执归属按 owner/char/domain/world/channel，而非 grant ID。先根据正式合同确定应保留同角色显式恢复语义还是拒绝旧回执，不擅自重写队列；严禁跨角色泄露或已执行请求自动重放。若只需撤下过期语音元数据，不丢用户正文，不破坏 request_id 和未发送/未知/已执行区分。
- 复用现有 `tests/test_conversation_control.py`、`tests/test_conversation_recovery.py`、`tests/test_desktop_chat_receipts.py`、`tests/test_mobile_realtime.py`、`tests/test_session_scope_cutover.py` 及双端现有 control/outbox/recovery/voice 测试；核对当前文件名，必要时增补业务负例，不创建第二套测试门禁。

### 1.3 人工验收剩余项

已有实体手机普通聊天、A/B 历史、正常录音链及普通前后台（合成模型/STT）证据；锁屏阻断的 B-05–B-10 仍待测。桌面实际 completed receipt A 可读、B unknown 已有隔离 HTTP 证据；原生大附件、生成大图、语音生命周期、真实 provider 和新聊天控制功能双实体端到端未完整验收。先使用隔离数据与调试包，设备不可用则精确标 NOT RUN，不阻塞 T5 调查或独立安全迁移，不把模拟器/浏览器当实体设备。

## 2. T5 增补：Authored Root 迁移必须保持已加载角色与运行证据不变

保留原 T5 dry-run/manifest/备份/冲突人工决策/受控 apply/恢复/删除旧读路径要求。`docs/archive/data/authored-root-migration.md` 仍明确现有脚本无 --apply，不得把 dry-run 当作迁移完成。

- 资产身份不只是文件名：保留 canonical char_id、显示名、已注册 filename、Dream preset/world ID、package 完整性、active prompt assets 引用和角色卡 world_book；不得迁移后重新分配 ID。以 DIARY-01 白名单精确解析和 Session grants 作为实际回归消费者。
- T3.2 后 `CharacterSession` 负责构建并发布完整 LoreEngine，旧 turn 保留旧快照。测试 legacy-only 资产迁移前后检索等价、同角色 reload、A→B 切换、错误/不完整资产拒绝发布、旧 turn 不受新世界书修改；不恢复旧 Pipeline 属性或 in-place load 来解决失败。
- 新安装 bundled 公共模板和用户 authored root 区分；Dream package 必需/可选项按现有 loader；合法 `_default`、`reality_derived` 语义不是无证据 legacy fallback。先审查再删，禁止从 legacy 自动拼不完整 package。
- T5 只迁移 authored 资产，不触碰 `conversation_control.sqlite3`、事件账本、历史 Markdown、删除归档、visibility/source 栅栏、运行时日记或 outbox。这些是 runtime/记忆数据；即使物理父目录接近，也不能按路径前缀批量删除。
- 按 `core/data_registry.py` 的正式数据类别列出保护范围；同一备份应覆盖相关一致性边界，验证 SQLite 一致性（含必要 WAL/在线备份策略，停服或明确快照边界），不以复制正在写入的单个数据库文件代替一致性备份。真实私有 manifest 仅在授权环境生成，不入库正文、凭据、私有路径。
- 本轮先做 T5-A dry-run、冲突报告、隔离 apply/rollback 和切换前检查；真实安装 apply 与删除旧读路径（T5-B/C）只有已核对所有实际安装数据、备份/恢复和用户授权后才执行。若真实环境不可访问，具体标阻塞，不将私有资产已迁完写成事实。

## 3. T6 增补：配置迁移不得改变现有权限和停止边界

- 延续 `tool_exposure.path_a/path_c` 替换 `tool_loop.categories`、`presence_ext.tool_categories`、旧 info 分类扩展；真实配置、角色卡、模板和已迁移 authored 根一并纳入清单。
- 比较迁移前后每种 owner/char/domain/path 的工具集合、allow/deny、动态 preset、MCP、实时设备授权、probe/relay 及执行时撤权结果。C3 已冻结生成身份，C4 已删除 TypeError 降级；不得为了配置迁移恢复活跃角色反查、categories-only 重试、双重过滤器或 registry 副本。
- 测试工具循环在 stop 与 commit 的竞态下保持原预算及终态语义；配置缺失或旧字段必须显式报错，不调用旧配置 fallback。`chat.recovery` 是外部 API 鉴权 scope，不是工具暴露分类，不能由旧 tool categories 迁移自动授予。保留显式自定义 scopes 不自动提权的规则。
- T5 对同一角色卡有改动时，T6 使用其最终哈希重新生成配置迁移 manifest，避免两个脚本覆盖对方；允许独立调查，不允许未协调地同时 apply。

## 4. T7 增补：Memory Event 切换新增删除、恢复、迟到写入和证据链门槛（最高风险）

这是本轮必须增加的内容，而不是可选优化。源码证据：`core/conversation_recovery.py::_snapshot` 仍直接读取 `event_log._event_log_read_dir`、`_legacy_read_dir_if_eligible`、`short_term` 私有路径/块解析；归档含 `version:1`、相对日志路径、history、events、finals、stopped、patches、vectors 等。`_apply` 和 `_restore_apply` 依赖旧日志结构、实体级 CAS 及旧派生投影。T7 删除旧召回时可能破坏恢复历史归档的能力；这是真实调用关系，不是推测已有故障。

### 4.1 迁移前证据与归档合同

- 以 `core/conversation_control.py`/`conversation_recovery.py` 为现有控制/归档所有者，`core/memory/event_store` 为证据账本所有者，不能将 archive 变成普通主召回来源，不能另建一套删除索引或恢复服务。
- 扫描真实删除/恢复/repair/迁移消费者，包括旧 event-log reader、short-term、long-message、mobile_finals/queue、向量、mid_term、episodic、storyline、Dossier、日记/延迟任务。把每项区分为正式证据、派生投影、UI 历史、离线归档或已废弃召回。删除旧召回不等于删除 UI 历史、仍有效的派生数据或正式恢复契约。
- 对已存在的 snapshot v1 建立只读版本与数量清单，覆盖已删除、repair_pending、已恢复、失败/冲突状态；不记录正文。迁移必须能读取或一次性转换合法旧归档，验证 hash、canonical ID、实体 CAS、相邻锚点与 source lineage。只有通过真实归档升级 fixture 后才删除旧解析依赖。
- 如果旧归档保存的日志相对路径会落到即将退休的目录，明确迁移或转换策略；恢复不应静默创建被退休的运行时旧读路径。历史备份恢复与日常 API 恢复区分；可用一次性离线转换，不允许永久双召回或 new→old fallback。若无法无损转换，停止该依赖的删除并记录具体阻塞及退出条件。
- 真实数据未获授权前，不执行批量恢复、删除或改写；不清空 archive/visibility/blocked_sources/mutations/operation_id 台账以让测试通过。

### 4.2 删除后不得复活（必测）

- 选定 canonical turn：普通完成轮次、主动 assistant-only、跨日、stopped、旧有可靠 turn ID、无可靠 ID 历史（后者明确不可猜测删除）。验证同一轮删除后的普通召回、Event Store 新召回、shadow、向量、派生投影、历史页面与通知均不含已撤回证据。
- 真实 `scripts/migrate_memory_events.py`/`core/memory/event_migration.py` 重跑、旧备份输入、批次断点恢复、索引 rebuild、capture_turn_retry、slow queue、Dossier 重算、延迟日记/固化任务应遵守同一 visibility/source fence 和 tombstone。特别验证 archive 成功而投影清理失败时仍不复活。当前迁移代码以 event_id/fingerprint 判重复/冲突，未在该文件找到直接 visibility 查询；必须追踪 event_store 下游证明栅栏覆盖，不据此直接断言漏洞。无证明则加最小正式所有者检查，不能导入 Router 或增加第二份全局状态。
- 删除发生在向量写入、事件写入、召回、派生提交、迁移 apply、恢复之间的竞态：检查锁序 conversation_lock → uid_lock → 存储临界区；跨进程读写栅栏、单运行实例和停服迁移边界；故障注入后原 operation_id 可修复，不能因迁移脚本扫描旧文件而复活正文。
- 精确 lineage 的混合来源结论整体退出召回直至正确重算；其他证据不误删。无可靠 lineage 的旧 identity/facts/情绪列 manual_review，不按文字模糊匹配；未知历史不能被猜成确定事实。验证这些例外不会被影子指标掩盖。
- 新主召回必须从正式 Event Store 查询层验证隔离；不将 UI 可见性过滤当作模型上下文过滤的证明，不让 deleted archive 出现在模型、工具、普通 WS、日志或报告正文中。

### 4.3 恢复合同

- archive-first、visibility fence、repair_pending、冲突拒绝、实体级 CAS 保留后续无关轮次；恢复失败仍隐藏。恢复合法旧归档和新归档后重读 Event Store/历史，原 ID 不变，不重跑模型、外部工具、通知，不移动 mobile ACK/seq。
- 恢复索引标 index_pending，通过正式机制重建；Dossier 标 recompute_required，不复制旧合成结论冒充重算。stopped 展示记录保持非学习语义。真实验证恢复 → 再删除 → 重启 → 重跑迁移。
- 恢复权限遵循 desktop `chat.recovery` 和 frozen Reality scope；不能向手机增加恢复权限或以 admin 权限替代正确 scope 验收。

### 4.4 切换及退休门禁

- 在原 shadow 指标之外增加删除/恢复覆盖矩阵：已隐藏事件与派生结果泄漏数应为 0；待修复失败不能计为正常可召回；明确分母、样本数、旧数据缺口。`event_retirement.py` 仍 pending_approval；不得改数字以自动批准切换。
- T7-A：观察、读写图和归档升级设计；T7-B：隔离迁移、故障恢复、删除/恢复兼容验收；T7-C：用户明确批准正式切换后才能切主路径、删除已无正式消费者的旧召回，并证明旧归档仍可恢复。T7-C 前禁止直接删旧 Markdown 证据、恢复所需 parser 或向量派生投影。
- 所有新安全断言进入现有 CI，分别验证新召回和切换后唯一正式路径。离线工具不被正常请求 import/call；保留备份与恢复证据，不以运行时 fallback 取代回滚。

## 5. T8 增补：收口执行/回执双入口，但不提前删正式契约

现有 `docs/archive/conversation/conversation-control-delivery.md` 已将双 executor receipt 适配与旧无 turn_id 文本去重列为删除候选。它们目前还有真实调用，不能直接删除。

- 列出手机 session_request → session_scope.execute_request，桌面带 `X-Presence-Chat-Request` → 持久 receipt/owner_turn，未带该 header 的桌面兼容入口，以及上传等真实消费者。核对持久 receipt 与 Conversation Control 的职责：前者处理 request 幂等/响应恢复，后者仲裁执行、停止、可见性；不要因表面状态相似而合并两种所有权。
- 证明哪些兼容分支确实无消费者；如目标是统一执行入口，先确定唯一正式 executor 入口，迁移调用者及测试，确保未知结果、持久 receipt 查询、停止意图、提交原子性、重启 interrupted、撤回栅栏、request_id 与 credential 作用域不退化。禁止引入第三套 executor 或临时通用 facade。无法证明安全切断则保留明确候选、退出条件及验证计划。
- 旧无 turn_id 文本去重：先证明旧版本、历史消息、队列、附件及已安装客户端的数据迁移条件；无可靠 ID 的旧数据不得猜测归组或删掉合法重复文本。仅删除确认无消费者的运行时兼容，保留必要离线转换与历史证据。
- T7 中归档/恢复仍依赖的旧 reader、parser 或路径不得由 T8 抢先删。T0–T3.2 的已关闭边界继续保持；不按文件名批量删除 bridge/adapter。

## 6. T9 与 T0 门禁的增补

- 将 Conversation Control/Execution/Recovery 列入正式功能地图、数据 registry、依赖图及三仓接口目录；清点新增私有跨模块访问（尤其 recovery 对 memory 私有路径/块解析、control._path/_mutation 以及 projection 写入的实际关系）。先定位真实所有者，新增债务放入现有迁移清单，禁止无证据扩张白名单；不借审计立即全盘重构。
- 桌面 PR #18/#19 解决启动循环依赖与绿栏白屏。补当前生产 build 的入口加载/循环依赖回归：启动离线/慢偏好/慢后端、设置可用、鉴权未就绪不发受保护请求、旧窗口迟到结果、辅助 WebView、配置重开、草稿与历史保留规则。不要以 lazy import 隐藏重新引入的依赖环。若需要机器门禁，扩展现有 TS 构建/依赖检测，不造新全局服务。稳定 200ms 和安装版冷启动属独立性能验收，不因未达 200ms 阻塞架构迁移。
- 使用最新功能组合、最新 main 及真实部署/客户端版本分别记录 SHA；运行三仓正式 protocol fixtures、全量/架构/浏览器/Offline/客户端构建和 control/recovery 的专用跨端合同。现有固定三仓合同 success 不自动证明新增 control 的完整双端端到端；缺合同用例则扩展现有 fixture/测试矩阵，而不是重新建一份协议所有者。
- 验收矩阵至少包含：Session/语音回执、停止/提交竞态、轮次删除/恢复/再删除、离线及迟到投递、共享 poll/ACK、T7 新召回防复活、旧归档升级、角色/owner/domain 隔离、桌面启动、日记与工具暴露配置。
- 更新 `docs/archive/agent-runtime/migration-cutover-t3.md` 的过期 T3.2 open 文案；原历史检查点保留。旧 conversation delivery 记录的 14 failed 标历史，引用当前 CI 不覆盖原证据。所有 skip、NOT RUN、partial、阻塞原因与实际通过分开记录。设备不可访问时不能声称验收完成。
- 验收报告明确无生产部署/正式发布，除非用户明确授权；本次未直接读取 VPS 文件或私有生产数据。之前 T4 部署证据不得移作 T4.1/T3.2/Conversation Control 已上线证据。

## 7. 修订后的执行顺序（不要一次性施工所有阶段）

1. T5-A：先核对真实资产、dry-run、冲突和隔离恢复演练；T4-CONTROL 剩余设备/回执补测可并行。若找到实际安全错误，独立小工单修复。
2. T5-B/C：经用户授权迁移真实资产、验证后切断旧 authored reader。受阻时保留明确阻塞。
3. T6：以 T5 最终资产为准迁移工具配置，验证等价并删除旧解析。
4. T7-A/B：shadow、事件迁移、删除/恢复栅栏和旧归档升级；没有真实数据/批准不得切换。T7-C 用户批准后执行。
5. T8：正式消费者迁移完成后，按证据删除剩余兼容入口，包括本轮新增候选；不先删归档依赖。
6. T9：三仓最终审计、真机与全部迁移验收；所有实质阻塞明确列出，HINT 仍冻结直到原总工单验收条件满足。

下一条给 Codex 的执行指令：只开始 T5-A，并把 T4-CONTROL、T7、T8、T9 的新增约束写入现有迁移 inventory/对应测试计划；若设备可用，可独立完成 T4-CONTROL。不要以本增补为授权执行生产数据迁移、T7 切换或发布。每项按原总工单报告格式交付，额外列出当前 SHA、对应实际消费者、已删除/保留路径、隔离测试/真实设备/生产各自证据。默认提交推送合并，不因测试绿灯而自动部署。

---

# PresenceKit T8–T9 增补：正式源码唯一化与部署防分叉

日期：2026-12-02
适用：现有《PresenceKit_迁移遗留架构彻底切断工单_2026-11-22.md》。本增补仅修改源码权威、部署与 T8/T9 的相关验收要求；其他安全、数据迁移和业务验收约束不变。
远端核查基线：backend main `0a5b3678f8786292dcb5a654392b6d22d84f91e9`（#79）。执行以最新已合并 main 为准，不回退覆盖后续施工。

## T8-SYNC：源码唯一化（继承正在执行的强制同步，不重复部署）

用户已明确选择 GitHub 为唯一正式程序源码，授权废除 VPS 私有程序 overlay，并正在要求 Codex 执行完整同步。不要再将旧 VPS 私有程序补丁作为必须保留的功能，不执行三方合并以延续分叉，不恢复旧架构。若已完成同步，直接继承实际部署收据，仅补缺失的验收证据。

1. 本地有效程序改动经正式 commit/push/merge；部署使用确定的 GitHub commit，而非本地未提交工作区或手工拼接文件。禁止为历史 overlay 新增兼容层。
2. 完整同步正式发行范围内的程序、管理面静态资源、bundled 公共程序资产及必要依赖声明。删除已退役的程序文件和不再属于正式发行清单的旧程序副本；不得仅覆盖同名文件而留下可被导入或执行的旧实现。明确发行范围及排除项，不要求服务器携带开发测试、Git 历史或整个仓库。
3. 私人 config、环境变量/凭据、userdata、角色卡、用户资产、记忆/聊天/控制库、归档、队列、日志、备份、运行时目录和环境依赖不作为 GitHub 程序覆盖目标。使用正式 DataPaths/registry 与实际服务配置核定保护范围；不得在混有数据的安装根执行无范围的 git clean、rsync --delete 或递归删除。T7 授权的数据迁移通过正式迁移入口执行，与程序同步分开记账。
4. 复用用户指定的昨天备份，不重复创建全量数据备份。确认已有快照与当前操作范围、校验和、可恢复性及前版本程序回滚点相符；明确快照之后新增数据的保护/回滚策略，不能直接用昨日快照覆盖今日新数据。必要的程序级回滚点与迁移事务原件/收据不等于重新做全量数据备份。缺少安全回滚条件时停止受影响的不可逆操作并说明具体缺口。
5. 仅补一次部署一致性验收：以确定 SHA 的正式发行清单逐文件核对实际安装哈希，报告缺失、变更、多余可执行程序文件；核对 systemd 实际 ExecStart、WorkingDirectory、解释器、实际模块来源与运行进程，排除仍从旧目录/私有补丁路径加载的情况。记录真实运行 SHA 和文件清单，不以改写版本标记冒充部署。不得在报告泄露配置、环境凭据或私有正文。
6. 使用原有部署/健康/业务验证入口完成启动、鉴权、角色/设置查询，以及 T7 recall/control/recovery 与日记等直接受完整部署影响的关键链路回归。复用已有同 SHA CI，不重复全量测试或无关历史审计；失败定点修复正式仓库并重新部署对应 commit，不在 VPS 手工维护程序补丁。生产测试不得误删真实记忆或发送未经授权的外部请求。

## T8 正式施工

继承 #76 的调用者清单，直接施工与 T7 无依赖的旧入口、包装、无效导出及重复执行入口的消费者迁移。不重新进行同一轮全仓调查，不新增 wrapper/facade/adapter/fallback。仍有正式消费者的入口先迁移后删除；持久 receipt 与执行控制的不同职责保持。T7 需要的旧召回路径只能在 T7-C 正式切换时退出；历史归档、UI 历史与必要离线 parser 不因名字为 legacy 就删除。允许 T7 与独立 T8 项并行，不并发改写同一正式所有者或真实数据。

## T9 新加强制验收：部署可重现

- 每个产品仓库分别对应正式源码版本与其发布产物；后端 VPS、后端本地工作区分别核对各自选定的正式 commit。允许正常版本升级时差，不允许未入库的私有程序分叉。三仓不要求共享同一个 SHA。
- 现有正式部署命令/发行流程能够从 GitHub 指定 commit 重建程序；重复部署同一版本不残留旧程序，也不重置用户数据。回滚使用正式版本及相应数据契约，而不是永久保留私有 overlay 或运行时 fallback。
- 优先修正已有部署脚本、清单及门禁，禁止为此新增第二套部署框架。将正式发行清单、完整同步和多余程序检测纳入现有部署验收流程；如已有等价能力直接复用。
- 最终证据：各仓/客户端真实版本、后端正式发行程序哈希一致、无未说明的旧可执行文件、实际进程加载来源、受保护数据及迁移收据、关键业务结果。测试通过、部署成功、真实数据迁移完成、T7-C 切换完成分别记录，不相互替代。

## 本次执行边界（2026-12-02）

T7 已完成并部署，以用户当前确认和最新正式收据为准；原增补的 T7 待授权说明已被本次状态覆盖。#76 调查已交付，T8 继承调用者清单，完成消费者迁移、删除及定向验证后独立提交、push、合并。T9 最终审计与 HINT 不在本次施工范围；不授权无关生产操作或客户端正式发布。

## T8 施工收口（2026-12-02）

已完成无消费者包装及 recall 别名调用迁移；实际删除清单、正式回执/历史解析保留理由及验证见 [T8 执行报告](../docs/archive/system/migration-cutover-t8.md)。本次源码交付未部署，T9/HINT 未启动。

## 2026-12-02 后续授权与当前收口

用户已授权 T9；发布防分叉清单/更新修复 #84 已合并，三仓构建/测试及线上只读审计已启动。
随后用户要求先补 T8-F/G。T8-F 显式角色消费者迁移已由 #85 合并，T8-G 定义模块导入与包重导出删除已实现并独立交付；
逐项范围及验证见 [补充施工](PresenceKit_T8-F-G_显式角色与定义模块收口_2026-12-02.md)
与 [报告](../docs/archive/companion/migration-cutover-t8-f-g.md)。之后继续 T9；总单尚未验收关闭，HINT 未启动。

2026-12-02 19:24：用户要求额度耗尽前先保存报告、边验收边记录。
当前检查点见 [T9 接手记录](../docs/archive/system/migration-cutover-t9-handoff.md)：
T8-F/G 最终 CI 绿，三仓新增 Control/Recovery 精确 SHA 合同通过，手机停止/删除恢复再删除/
角色隔离通过；原生桌面、完整生命周期组合和 VPS 全树源码唯一化仍未关闭。
总工单保持 OPEN，HINT 冻结；后续 agent 按接手清单继续，不把合并或额度不足当验收通过。
