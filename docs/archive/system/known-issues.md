## T5 真实恢复角色 ID 契约（2026-12-01，fixed）

T5-ID 已将注册、授权、scope/path 与 loader 收口到唯一角色语法规则，保留所有安全
既有 ID。合成完整恢复与 Unicode 身份隔离通过；真实原快照不再报身份错误，仍被已知
world YAML 损坏阻断。按用户批准的一字节修复派生快照完整恢复通过，原始备份不变。
后续 T5-B 已完成真实 scenario 迁移及批准的 YAML 修复；T5-C 已切断旧 authored
reader 并完成 VPS 程序切换。实际安装完整只读初始化通过，保护数据哈希不变，服务
active、鉴权健康 200；双版本全量与固定 SHA 三仓合同通过。完整证据单独记录，
不复用身份修复的 CI。详见
[T5-ID 结果](authored-root-migration.md#t5-id-2026-12-01-角色身份收口与真实恢复解阻)。

以下为修复前的真实阻塞证据：

真实 VPS 备份已按正式 inventory 创建、校验并回传，本机完整恢复仍失败：资产注册表
允许非 ASCII 文件名作为既有角色 ID，`character_loader.load()` 可加载该卡；
`recovery_validation` 逐角色调用 `LoreEngine.load()` 后，
`prompt_asset_selection.for_character()` 使用 ASCII-only `safe_user_id()` 拒绝该 ID。
错误记录尝试创建日志目录，随后被恢复只读审计阻止，对外稳定码为
`validation_write_attempted`。诊断没有关闭只读保护，也未改角色 ID 或私有文件。

应以独立缺陷工单统一注册/授权/scope/path 的角色 ID 契约，并用合成角色卡通过真实
恢复入口验证；不能重命名既有角色、跳过卡、关闭审计或放宽验收掩盖问题。
退出条件：保留 ID、资产绑定和历史证据的完整恢复及 T5 隔离迁移/回滚通过。
字节恢复与 27 个 SQLite 完整性检查成功不代表完整恢复成功。详见
[T5 真实证据](authored-root-migration.md#t5-2026-12-01-vps-备份回传及真实恢复阻塞)。

## T4 Session Scope 联合验收（2026-11-25，partial / open）

三仓原 PR 已合并；验收仍 partial。用户同日后续授权 VPS 部署，后端程序已切换，健康与 Session 签发通过。
2026-11-26 后端 #41 修补全局 inbox 媒体与
生成图参考的跨角色读取，103 项相关回归及 229 项架构/路径/schema 守门通过，双版本 CI 通过。
桌面补齐思考、产物预览下载、B 切换及同 grant HTTP 拒绝、重启/重开和断网不重发证据。
open：ADB 当前无设备，手机普通聊天、录音和完整生命周期十项均 NOT RUN；独立审查未记录。
matrix compatible 仅指固定组合合同，整体验收仍 not_verified。
详见 [T4-02 验收](docs/archive/companion/t4-02-final-acceptance.md)。

## 首发额度接管与聊天上游拒绝（2026-11-22，open / observe）

结构化额度拒绝的同轮接管和冷却期错误回执已修复并上线。后端运行时隔离验证通过，打包桌面与生产新后端的真实联验待完成。近期线上聊天 500 另有上游 403、400 与 5xx，尚待确认上游 400 的请求或适配原因。单独复测的中转站目录可读而生成返回 403，未证实具体拒绝原因。详见 [首发额度接管](docs/archive/agent-runtime/first-send-quota-failover.md)。

## 330 自动记账真机验收（observe）

第一轮 R3/R4（observe）：capture、单轮摘要、身份整合已有持久补偿，
vector补缺、反思恢复、摘要下游重放、日志半条恢复及manifest已有合成定向证据；
真实模型与生产故障恢复仍observe，见第一轮故障矩阵。
主动消息已记录每通道结果并接入手机既有持久收件ACK；桌面正文无收件ACK，
accepted不能视为客户端收到，手机ACK也不表示用户已读。真实设备/生产端到端仍observe。
详见 [第一轮交付](docs/archive/system/round1-delivery.md)，不得据局部回归宣称联合交付完成。

已完成独立原生收集/队列、用户账本API、管理控制面和Flutter确认页；合成原生→真实本地HTTP→后端SQLite验证回执丢失重试与纠错沿用同一交易ID。Android14真实支付通知、ROM折叠/缺失、授权往返、后台/强停/重启、真实角色查询与生产部署尚未验收，不能视作已完成微信实机自动记账。跨渠道证据不足时只提示疑似重复，不自动合并；完整报表和账单导入属后续范围。见 [财务合同](finance-ingest.md) 与手机 docs/mobile/auto-bookkeeping-330.md。

## 工具后空收尾与主模型延迟（326，2026-11-16，observe）

08:32工具步骤成功后，额外tool-free收尾产生空正文，后端08:32:56返回502且回执failed，无canonical；并非昨晚的多工具封包异常。已修复空收尾丢弃同轮已有自然回答：候选重新经过完成声明及工具元数据守卫，不重跑工具，两份正文均空仍失败。已随325模块拆分部署；隔离真实pipeline/dispatcher、真实模型单/双工具及来源隔离验证通过。08:59自然消息后端completed、133字符；该轮主模型90秒超时后备用约8秒成功，延迟仍observe，未调整模型配置。原生展示及工具后空收尾的自然用户验收仍待观测。管理面VPS实际新资源/受影响页面加载已验证；完整登录刷新脚本在隧道guide恢复超时，尚未完成该项验收。详见[326交付历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/326-empty-tool-closing-and-vps-delivery.md)。

## 管理面板 200ms 预算（2026-11-15，open / observe）

DOM 增量投影、脚本并行下载、本机中文字体与 C 安全 YAML 已部署指定实例。已测本地常速切页约 28–117ms，隔离配置 POST 约 83–111ms；冷启动与压力冷切页仍可超过 200ms。服务器内部约 3ms，但实际管理隧道首字节约 0.88–1.54 秒，DERP 往返约 304–330ms。公网直连试验失败，代理设置已恢复；认证后全部页面和真实外部操作未验收，不能宣称全局达标。证据、部署边界及既有失败见 [管理面板延迟验收](admin-latency.md)。

角色行为的共享表单首次导航被清空及悬挂请求兜底已修复并部署；进入顺序、局部重试和草稿回归通过。已登录现场点击复测仍待窗口恢复，见 [角色行为分区恢复](admin-behavior-recovery.md)。

## 工单323/56 桌面发送与流响应（2026-11-15，partial / open）

已确认线上六次桌面502为 gemini-ol / gemini-4-carbon 流结束后非法 choice，另一次500为配置重载关闭在途连接。工单56修复桌面流可见后忽略错误、失败回执删除正文及未回复历史尾注泄漏；缓冲失败正文可安全投递但仍为 failed。工单324确认20:21、20:22及20:44同类失败；20:44出错步骤缓存正文0字符、工具1个，同事件再次出现tool_calls包。单工具探针正常；进一步真实合成双工具探针捕获每工具单独finish_reason=tool_calls且重复index=0、独立工具ID，旧解析器在第二包复现同一格式错误。已部署逐工具封包适配、重复快照去重、失败正文保留及诊断；必须收齐空stop总结束包再释放工具，截断不执行。真实同/不同工具双调用及捕获合成SSE回放通过。历史失败原包缺失，原生设备及自然用户聊天恢复仍observe；热重载在途连接竞争仍open。见 [324工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/324-stream-tail-compatibility.md)、[323诊断历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/323-desktop-chat-failure-investigation.md) 与 [56交付](chat-recovery-stream-56.md)。

## 工具回合在模型切换后再次回到熔断主模型（2026-11-15，open）

生产只读取证：UTC 02:14:54–02:15:04、02:16:38–02:16:56 的两次桌面请求均以 failed 结束，
分别记录 InternalServerError 和 RuntimeError。服务日志与当日 api_calls 台账一致：
主模型 gemini-3.8-flash-high 返回 503 model_unavailable（线路繁忙或维护）；第一次已有工具历史，
failover 以 tool_history_present 跳过备用。第二次首步切换 claude-sonnet-5-5 成功，后续工具回合
重新选择主模型，命中 breaker_open，再因 tool_history_present 跳过备用，最终异常为
RuntimeError: tool_history_present。无最终 canonical 回复；期间 QQ 断线日志不是这两次 HTTP 500 的异常来源。

排查入口：core/llm_failover.py 的 execute_create 工具历史闸门、core/llm_client.py 的 chat_turn、
core/pipeline.py 的 run_agentic_loop。建议另单设计回合内模型接续，使工具响应留在匹配的执行模型，
保留工具历史兼容保护与动作去重，不直接删除闸门或自动重放用户请求。本次只记录证据，未改生产路由或运行代码。

## Browser + Visual Workbench 314（open / observe）

Windows packaged Chromium、Rust授权执行/保存回读/刷新/撤权进程树和合成HTTP→真实视觉路由分层验收已通过；完整Tauri窗口→远程HTTP→Chromium→VLM、物理断网/重启、修复后的VLM复评和Canvas专门视觉评价仍未完成。可信React/Vite源码预览只支持显式manifest和随包runtime，不执行Vite server、插件或任意npm依赖。桌面授权变更需等待在途native调用返回（响应超时20秒），非即时中断。视觉曾漏报低对比度，不能把模型结论视为穷尽缺陷。详见 [314证据](browser-workbench-314-delivery.md)。

## 输入来源与只读任务加固验收（observe）

开发身份隔离、关键词候选和双端只读意图守卫已有合成 API/文件回归；真实 Windows
Tauri→HTTP 联调及真实模型自主查证质量尚未验收。旧事件 audit 无真人作者证据，不能由
assistant_loop 倒推真人委托。详见 [交付与历史窗口证据](input-isolation-delivery.md)。

## Computer Use 英文工具描述与全量 CI（2026-11-14，open）

`computer_use_start` 的中文描述已改为桌面偏好开启权限并提供目标窗口，但英文翻译条目的 `source` 仍为旧版临时授权描述，英文模式回退到中文。PR #10 的 Python 3.10/3.12 全量均在 `test_tool_loop_offers_scoped_definitions_and_prompt_on_first_turn[owner]` 和 `test_tool_annotations_are_english_but_schema_values_unchanged` 失败；两版本均为 8298 passed、2 failed、71 skipped。

在修复前基线 `60a2da9caf3797f86c964c3c53acdfaf8ecb6dc9` 的独立临时源码快照中，使用公开示例配置及 Python 3.12.13 单独运行这两项，同样 2 failed。此问题先于文件工具/搜索异常修复，需另单同步翻译并复跑既有回归。CI 与复现范围见 [生产取证报告](311-vps-evidence.md#ci-交付与基线失败)。

## 本地文件 Agent 318（open）

322 的独立文件权限开关、任务接续和 Computer Use 选窗已覆盖本地代码及协议测试。角色经生产模型发起操作、Windows 切到实机目标窗口，以及打包客户端和物理紧急停止仍待验证。

Windows 原地 HTML 与回滚由 Rust 文件测试覆盖，真实角色发起、桌面选择器、物理断网回执及 macOS Apple Silicon/TCC 验收待完成。自动语法检查目前覆盖 JSON。构建与视觉检查报告 unknown。活跃任务内暂停与调整已接入；崩溃后继续原计划、由聊天拉起选择器及新建文件的撤回仍待补齐。

## 角色私有意图（311，observe）

隔离验收覆盖意图的来源、作用域、静默、工具回执和未知结果保护。真实模型的行动质量、费用变化、Android 连发期间的真实主动避让，以及另一套桌面共听实现与音乐账本的联动待验收。电脑控制继续服从既有主人实时入口和设备授权。

## Gmail OAuth 生产账号验收（303，open）

OrangeVPS 上的角色 Google 账号需要管理员本人授权。授权后需现场核对实际授予的 scope、真实收信/搜索/读取/发送及同线程回复、服务重启后的续期与新邮件去重，以及 SMTP 回归。部署与操作入口见 [Gmail OAuth](gmail-oauth.md)。

## Reality 对话自然度（2026-11-04，observe）

已放松最低段数、逐条强调与强制换措辞，短回复不再按长度触发扩写，完整短应答不计重复起手；工具成功与事实来源闸保持。私有角色的作者注释轮换暂停，照料/查证/账本义务改为情境与证据驱动，已有记忆和账本正文保留。相关回归只验证提示与状态合同；真实模型在连续闲聊、分歧、澄清、离开与重逢中的自然度尚待用户体验，不能由源码断言或单轮回复代替。

## 手机 R2 现场验收与历史覆盖（mobile43，observe/open）

2026-10-26 句中断词/逗号拆泡（observe）：首轮词内单换行修复已部署，但遗漏标点旁和连续换行。用户明确普通回复只在`。`后拆；新规则统一合并其余正文换行，自动分段也移除问号/叹号/省略号候选，显式代码/列表结构保留。未标明逐行排版不能绕过此规则，需原样换行可关闭开关。原始生成、记忆及既有历史不回写；最新回归/发布状态与真实新生成验收边界见 [reply-boundaries.md](reply-boundaries.md) 及 [句号工单](docs/archive/conversation/reply-period-only-2026-10-26.md)。

本地完成独立前台WS和HTTP历史恢复，固定 final_only，尚未部署。真实手机/代理、前后台、跨端联合及首字p50/p95未测，不宣称首token提速。上线前无展示投影的旧消息沿原历史降级；独立贴纸/behavior缺少父turn身份，仍依赖既有队列/inbox，不能保证清队列后的此类旧元数据恢复。正文/artifacts投影只在原持久证据仍有效时读取，失效资源保持不可用。详见 [R2验收边界](mobile-realtime-r2.md)。

## 手机可靠收件 R0/R1 本地实现（2026-10-24，mobile42）

current：后端19176cc已修ACK写盘失败传播、mobile镜像先入队；手机1ae32a9/f251c1e/4663d6c/06387c0已实现HTTP打开/总期限与接收取消、网络epoch、连续wait25/limit50补收、history并行、完整inbox先持久化再ACK、非删除peek与精确scope/id/seq确认、后台回源失败秒级退避。settings ABI为加法，legacy consume/seq/TTL/单消费者和desktop WS合同保留；没有新后端字段、运营开关或状态库。手机inbox复用既有pendingCount/pendingLimit观测，不引入第二份业务真值。

三面核对：后台client_channels与relay配置不变，管理面无新控件；桌面只读、不会被手机HTTP抢占；request_id/turn_id/msg_id/seq、auth、去重、ack、TTL、epoch与fallback按完整调用链回归。手机新增presence_mobile/network只传epoch、不改VPN策略；原生能力授权/动作边界未改。393项Flutter全量/零分析问题、后端52项与Android25项相关回归通过，设备/线上仍observe。R2独立mobile WS与流式、R3多设备游标、连接池和更细投递时延观测保持roadmap，不把接口或构建存在当作真机完成。实现细节：手机 docs/mobile/reliable-message-delivery.md；工单42/43。

## 手机可靠投递 R1b（2026-10-24）

current：ACK队列写盘False抛出明确异常，不返回ok=true；恢复后重试与重复ACK保持幂等。turn_sink先完成mobile持久镜像再按原相对顺序发送其他通道，保留独立fanout_failures，不再被前面网络/动作ACK拖延。seq、TTL、单消费者、字段和scope不变。52项相关回归通过（新测试先2失败/1通过，再全部通过）。observe：真实手机/线上部署未验收；其余网络恢复/本机交接仍由手机工单42施工。

## 手机投递与代理卡住联合审计（2026-10-24，open / roadmap / observe）

open：mobile ACK的safe_write_json(False)仍返回ok=true，故障注入确认确认成功与磁盘不一致；共享队列单消费者不支持双手机独立补收；串行fanout会使不活跃mobile的末尾durable mirror被前面慢通道拖延。手机真实HTTPS CONNECT黑洞代理实验16,011ms仍占用前台收件单任务，存在打开请求总期限/取消/网络恢复缺口，但未证明用户V2Ray VPN使用同一HTTP代理路径。正常前台已停ntfy，不能用后台15分钟补偿解释全部前台卡住。

roadmap：先网络恢复+连续HTTP长轮询+可靠ack/本机交接，再独立mobile WS+HTTP；禁止让手机复用会替换桌面连接的 `/ws/desktop`。observe：实际部署/安装版本、手机路由、真实卡住点、Doze/OEM未测。后端49既有+4隔离注入=53 passed，手机78回归+1真实本地代理实验通过；仅文档，无跨端运行行为影响。见[联合审计与施工顺序](docs/archive/channels/channel-delivery-audit-2026-10-24.md)。

## 手机聊天关联与排序（2026-10-07，工单 267）

F6 observe：desktop/mobile 引用稳定锚点及邻近消息工具已实现，真实设备/模型尚未验收。QQ 精确引用于2026-10-07由用户取消，保留普通消息/引用文本降级，不再列为待施工；旧日志无台账身份不可精确展开，不猜测作者与时间。

2026-10-07 工具多轮模型实测 observe：活跃角色完整工具schema请求成功，隔离模型已调用双方收藏和搜索；后续上游503 model_not_found，重复尝试仍失败。备用小模型的多工具流被 choices after completion 校验拒绝，需脱敏chunk证据再判断网关格式问题或协议兼容缺口。没有为此修改生产模型路由；工具驻留等真实多轮验收未跑完。

current：工具 receipt 关联真实 owner 回合；历史使用 ledger epoch，用户事件采用已有 EventContext ingress 时间；同作用域 grant 重绑保持 request 去重。observe：实际手机与真实工具调用；open：旧日志分钟级时间无法精确还原，trace/receipt 仍有界，后端重启后回执不持久。手机 native consume 崩溃窗口与 artifacts/sticker 完整 handoff 另列 mobile 工单 26，不将接口存在记为无损投递完成。

# docs/archive/system/known-issues.md — 已知问题与技术债

292-B `observe`：远程陪玩设备租约、Windows采集器、后端零OS回退、权限/TTL/去重及管理面状态已实现；尚未使用真实Windows游戏与云端后端完成联合采集、存档、锁屏/撤权、重连和完全退出验收。Steam库目录未配置时可识别RunningAppID，但无法证明游戏前台窗口归属，故不截图。旧桌面程序不会生成采集报告；不把离线/过期当作游戏退出。本地部署分支保留，未执行退役删除。见[合同](coplay-device-contract.md)。

工单291 `observe`：管理面语言已持久联动后端框架提示词，隔离浏览器与中英文相关回归通过；真实模型的英文策略遵从与全部功能组合的逐层prompt快照尚未实测。原始角色卡、世界、历史和工具证据保持原文，因此English模式不承诺最终消息全英文。范围见 [prompt-language.md](prompt-language.md)。

292-D `observe`（2026-10-17）：陪玩及视觉辅助框架EN模板、工具失败提示已补齐，原始证据与视觉JSON/隐私/路由不变。空流式尾块问题已修复并部署，主动/梦境的真实模型合成工具调用、成功/失败识别、驻留ID/轮数及软退出JSON验证通过。聊天路由仍HTTP 402；完整角色聊天/心声/全部功能组合尚未验收。未变更生产模型路由或服务商账户。

292-E 审计：服务器最近100条主动run只有6次工具调用，均为跨次唤醒的屏幕观察，没有同轮重复。6份快照均含3条近期工具结果、pin提醒和result_id；说明有界结果确实进入prompt，不证明每次刷新均有必要，也不证明工具schema在快照中完整可见。未发现应加全局重复禁令的证据；实际pin创建/续轮/过期/撤权仍由隔离回归验证，不冒充生产中已发生。

## 桌面 WS 旧连接消息竞态（2026-10-18，observe）

`channels/desktop_ws.py::handle_connection` 替换旧连接后，接收循环未验证消息来自当前连接，
`_handle_message` 仍更新共享 pong/ACK 状态。静态可见旧连接残留消息干扰当前状态的窗口，
尚未确定性复现；本轮未修改 WS。后续先做旧连接 ACK/pong 失败注入，再单独收紧连接所有权。
范围与已完成手机投递修复见
[通道审计工单](docs/archive/channels/channel-delivery-audit-2026-10-18.md)。

## Reality 提示词双来源入口（2026-10-12，工单 286）

current：同 ID 的 EntryManager 条目在 builder 中覆盖 stems 副本，包括关闭状态、正文和 layer；
已修复“条目已关闭但 base 旧副本仍注入”的问题。
open：现实设定仅展示条目管理，文件级 stems 位于创作启用组合，入口未合并；文件预设用
首条标题作展示名（例如 base 显示为“情绪张力”），容易被误认成同一条目。
应统一展示来源及 effective 状态，明确文件与条目层级；本单未修改页面或做浏览器验收。

## 屏幕识图详细模式与细节回查（2026-10-07，工单 C，roadmap）

静态核对：B（`f642735`）已在当前 main，图像连接的显式 `is_local` 标记与管理面已实现；
C1/C2 均未实现。施工与验收以 [原工单 C](work-orders/perception-prompt-and-presence.md#工单-c屏幕识图详细模式限本地模型-细节回查工具)
及该文档「零、约束 1、2、3」为准。

- C1：`core/perception/vlm_client.py` 仍只有简略 prompt、caption 上限 120 字与 `max_tokens=400`，
  没有消费 `is_local` 的详细模式。应先独立提交：只对实际调用的 screen 连接以 `is_local is True`
  放行，主连接与命名 fallback 分别判断；标记缺失或非本地时保持简略模式。详细 prompt 与独立上限
  需匹配，保留 scene/activity 枚举校验，强化敏感判定与禁止转述屏幕具体文字。
- C2：尚无屏幕详细描述档案、指纹、TTL、缓存回查工具或对应只读观测。C1 后独立施工：
  档案路径经 `sandbox.get_paths()`；tool result 与 `10.8_recent_tool_results` 只留短摘要、指纹和
  回查提示；工具注册含 examples/keywords，观测使用窄 scope。详细内容不得进入 event_log、
  episodic 或 visual_trace_log；保持 `echo_event_log=False` 与 action_trace 内容省略。
- 留存边界待确认：`retain_result` 仍仅在 `origin == 'autonomy_loop'` 执行；该限制由
  `d2a128e` 引入，现有视觉契约与该提交尚不足以证明它是专门的隐私设计或遗漏。
  C2 开工前进一步核对设计与历史，不直接扩大聊天路径留存；若确属有意设计，回查仅覆盖 autonomy。

优先级：可排期的体验/能力缺口，当前未发现由此引入的隐私回归或聊天阻断；简略观察仍可用，
`sensitive` 命中仍只返回状态，屏幕工具不回流 event_log，动作摘要仍省略内容。本次只登记，
没有开启详细输出或新增留存。仅完成源码与历史核对，未做真实截屏/模型验收。

后续验收必须覆盖本地主连接、非本地主连接、非本地 fallback、敏感命中、短摘要投影、
详细内容不回流、按指纹缓存回查与 TTL 过期；同步 visual-perception/tools/prompt-layers/
feature-control-surface 文档。已知两个 phone-vision 残留 UI 断言失败不属于本单，不顺手修复。

## 个人微信 reference transport（2026-10-07，268，observe / open）

270 已按用户要求取消 PadPro，改用腾讯 openclaw-weixin 官方模块独立 Docker 桥接。
observe：真实扫码、微信到达、跨端记忆延续与重启登录分项验收；本地 fixture
不代表真实到达。open：进程内去重、桥接游标/队列/context 不能跨重启保证
exactly-once，没有持久补发、微信媒体/群聊；无近期 context 时主动下行拒绝。

## TTS 卡死与长回复堵塞（工单 B3，2026-10-03，部分修复）

GSV 调用无超时导致两把锁永久占用、锁让出被取消时归属错乱、模型缓存失败不失效。已修：每次 GSV 调用硬超时、超时后健康探测恢复、`_hold_local_resource` 显式持有标记（取消安全）、失败清模型缓存、`max_pending` 有界等待与丢弃、`/tts-config` 的 `runtime_status` 观测、`send_voice` 裸 except 改日志。B3 后仍复发的根因是锁顺序反转：多句合成在句间让出 `local_resource` 时仍持 `_GSV_SYNTHESIS_LOCK`，排队的第二个 TTS 请求会抢到 `local_resource` 再等 GSV 锁，两者永久互等，`pending` 满 4 后全部 `queue_full`。已修：本地 TTS 先排 `_LOCAL_TTS_QUEUE_LOCK` 再取共享锁，句间空档只让给视觉（`runtime_status.tts_queue_locked` 可观测）。open：同 turn 多段合并成单任务与「同 turn 新请求取代旧请求」未做；超时线程无法强杀，可能残留至 GSV 自行返回。

## 聊天产物编辑的剩余缺口（工单 A6，2026-10，roadmap）

`update_artifact` 已支持原地改文本产物（保留一版 `.prev`）。仍未做：前端产物文件列表与历史版本入口；
二进制产物（目前仅文本扩展名白名单）。

## 语音转写整段等齐才开始（工单 B，2026-10-01，open）

两条转写路径（本地 faster-whisper、远程 `audio/transcriptions`）都是整段音频到齐才开始识别，没有流式/
分段，这是长语音延迟的结构性上限；改动涉及桌面/手机录音协议，不在埋点工单范围，跨仓部分见
`docs/three-repo-interface-catalog.md` 开头。`observe`：工单 B 要求给出远程 STT 的 P50/P95 与本地首次 vs
后续耗时，埋点（`api_call_log` `caller=stt`，`purpose=transcribe_remote|transcribe_local`）刚落地、
本机没有远程 STT 连接，**没有实测延迟分布**，也没有做预热前后首次转写对比；`beam_size`/`model_size` 默认值未改，
调参结论要等 `GET /observability/api-calls?caller=stt` 积累数据后再判断。

## 轻量模型路由整体不可用（工单 F/G 诊断，2026-10-01，open · 配置问题）

`current` 实测（`data/runtime/observability/api_calls-*.jsonl`，2026-09-25 至 10-01，约 1.6 万条）：
当前 `active_routing` 下，`detect_emotion` 指向的轻量 preset（grok-4.5 中转）**失败率 97.6%**
（3553/3641）：timeout 1746、cancelled 945、breaker_open 446、geo_blocked 376，成功的 88 次
p50 7.7s / p95 9.9s，几乎贴着 10 秒预算。同一个 preset 同时是 `default_preset`，
未单独映射的类别同样整体失败：`summary` 99.2%、`event_edge_proposer` 99.7%、`ime_judge` 100%、
`sensor_judge` 99.8%（成功样本也要 8–25 秒）。`detect_affection` 复用 `detect_emotion` 路由，
所以每天 100–300 条错误（爱心功能已开启，每条回复都会打一次空炮）。

这是**配置问题，不是代码问题**：该 preset 对轻量调用实际不可用（超时 + 地区封锁），代码侧
降噪（见 feature-control-surface「轻量判定与外部依赖失败降噪」）不会让它变好。需要把
`detect_emotion` / `summary` / `consolidation` / `event_edge_proposer` / `ime_judge` /
`sensor_judge` 重新路由到可用 preset 或为其配置 `fallback_routes`。换哪个模型/供应商涉及费用与
数据去向，**本单没有改 `config.yaml`**，等用户决定。
`observe`：修配置后失败率是否归零、降噪后 `error.log`/`runtime_warnings` 的实际增长量，都还没有实测数字；
工单要求的「手动打一次该 preset」没做，以账本实测代替。
关联：DLQ 积压（工单 G）的记忆固化 `summary`/`consolidation` 失败极可能同源。

## DLQ 积压 96 个失败任务（工单 G，2026-10-01，open · 同源于上条）

`current`：`data/logs/dead_letter_queue/` 共 96 个（工单盘点时 93，一天内 +3），最早 05-22，
`consolidate_to_identity` 48、`reflect_to_episodic` 43、`practice_session` 4、`toy_autogrow` 1。
G1 诊断（`core/dlq_inspect.py` 按错误末行分类，与人工逐条核对一致）：

| 失败原因 | 数量 | 说明 |
|---|---|---|
| timeout | 53 | `consolidate_to_identity` 38、`reflect_to_episodic` 15 |
| upstream_blocked（geo_blocked / Upstream access forbidden） | 19 | 轻量 preset 的中转地区封锁 |
| bad_request（`请求异常，请检查参数后重试`） | 9 | 中转侧 400，**不能确定是管线问题还是中转问题** |
| connection | 7 | |
| synthesis_failed（`consolidate_to_identity LLM 合成失败`） | 6 | 下游于 LLM 失败 |
| upstream_error | 1 | |
| code_error | 1 | `toy_autogrow` 的 `ImportError: AGENT_MD_REL`（09-19 开发中途态，现 `core/character_self.py` 已有该常量） |

结论：96 个里 86 个（timeout 53 + upstream_blocked 19 + connection 7 + synthesis_failed 6 + upstream_error 1）是
**上游模型超时/封锁/连接失败的级联**，与「轻量模型路由整体不可用」同源；9 个 400 不能确定；1 个是已修的代码缺陷。
记忆固化管线本身未发现缺陷，所以本单没改它（`consolidate_to_identity` / `reflect_to_episodic` 是记忆写入点，受 `AGENTS.md`
规则 6 约束）。9 个 400 若在修好路由后仍复现，再单独开工单查是 prompt/参数问题。
**止血决定：不重放。** 失败原因没消除（该 preset 近 7 天仍 97%+ 失败），重放只会再失败一次并让积压翻倍；
**更新 2026-10-02**：用户已把路由换成 gemini-2.5-flash，真实调用 9/9 成功（detect_emotion/summary/consolidation，1–7 秒；detect_emotion 首次 6.6 秒贴近 10 秒预算）。已提供 `scripts/replay_dlq.py`（dry-run 默认、`--batch-size` 小批次、连续失败即停、成功才归档到 `dead_letter_queue/replayed/`、不删除、可重入、**服务运行时拒绝写入**，因为用户锁是进程内的）。干跑结果：97 个里 44 个 reflect 任务的 mid_term 早已被后续处理（免调模型，仅归档）、48 个 consolidate 只对应 3 个角色范围（只需 3 次模型调用，其余 45 个按「已覆盖」归档）、practice_session×4 与 toy_autogrow×1 与过去时刻绑定，不重放、原样保留。`open`：真实回放尚未执行（需先停后端）。
本单只做了可见性：`GET /observe/runtime`（`memory.read`）的 `dead_letter_queue` 现带 `by_task_type`
（含各自失败原因与最早/最新时间）、`reasons`、`oldest_failed_at`、`cap`、`recent_samples`（错误末行，已脱敏
截断，**不含任务载荷**），旧字段 `count`/`recent` 保留；`dlq_monitor` 由 24h 改 6h，按「首次/增长/满 24h」
升 WARNING。管理面「运行状态」卡片仍只显示 `count` + `recent`，新增分组没有 UI（open）。
保留上限：既有 `retention.dead_letter_queue.max_files`（默认 200）超出时**物理删除最旧**，当前 96 个未触发；
这与「遗忘=降级而非删除」不一致，改成归档需要用户授权，本单未动，仅把删除日志提升到 WARNING。
`docs/scheduler.md` 此前写的「超 30 天自动归档到 `expired/`」代码里不存在，已更正。

## 键鼠在场信号三个采集缺口与 edit_hint（工单 E，open）

1. 桌面与手机共写同一个 `realtime_state` 内存字典，无设备维度，最后写入者赢；键鼠历史与 gating 在场判定会被另一端覆盖。
2. Windows `idle_seconds` 是桌面进程内对 `device_query` 100Hz 轮询的计时，不是系统级 `GetLastInputInfo`，进程刚启动时视为刚活跃。
3. macOS / Linux 桌面端未采集键鼠，等同无数据：`get_presence()` 返回 `unknown`，gating 回退为纯聊天信号。
4. 桌面 publisher 从不发送 `input.edit_hint`，且不上报退格数，后端无法推导「反复修改（deleting）」。层 3.9 现用后端内存键鼠短历史推导「持续打字」补位；`edit_hint` 分支保留为兼容（字段存在才用），`editing` / `deleting` 仍是桌面端未实现。

跨仓部分见 `docs/three-repo-interface-catalog.md` §3.3。

## 声线印象 v1 未经真实录音核对（2026-09-30，observe）

`unsteady` / `breathy` / `low_toned` 的阈值只在合成信号上标定，工单要求的"故意压低嗓子 / 气声 / 起伏各说
一遍"的人工核对尚未做；真实麦克风、降噪与 opus 压缩会改变高频占比，110 Hz 以下低嗓拿不到 `breathy`。
核对前不要把新标签当可靠信号；误判率高就调高 `core/audio_music_contract.py` 里的阈值或停发。
详见 `docs/modules/companion/audio-perception.md` 工单 E 一节。

## 视频通话持续录音段边界丢音（2026-09-30，observe）

`useContinuousCallVoice.ts` 在 `onstop` 里才重启 MediaRecorder，段边界有短暂丢音窗口；
分段从 12 秒缩到 6 秒后边界出现频率翻倍。若验收听感变差，另立项改双 recorder 交替或
AudioWorklet 连续采集。真实录音的 STT 延迟复测也尚未做（合成音数字不可直接采信）。

2026-10 补注（工单 A4）：通话断句已改为 4s 后遇短停顿切、8s 绝对上限，自动发送等在途分段转写完且静音满 1.5s；分段边界丢音本身仍 open（需双 recorder / AudioWorklet）。

## 视频通话 TTS 重复播报（2026-09-30，observe）

`current`：后端 `msg_id` 每轮唯一且跨通道共享（`core/turn_sink.py`）；`channels/desktop_ws.py` 无补发缓冲，
`channels/desktop.py` 的 `channel_queue` 文件队列目前没有客户端读取方，读码未发现投递侧重复路径。
客户端去重已加固（`callSpeechDedup.ts`：模块级、按时间窗过期、统计 `enqueued` / `duplicateHits`）。
`observe`：**"投递重复"与"原文重复"尚未判定**——需要复现一次通话，看控制台
`[video-call] duplicate speech ignored` 是否出现，以及重复两行的 id 是同 msg_id 不同 index（原文重复，属生成层，
另立项，不在播放层删重复句）还是同 msg_id 同 index（投递重复）。

## 工单 260 音频与音乐感知（2026-09-21）

`current`：A 已冻结 schema、预算、scope、状态机、计数口径和宿主盘点
（`core/audio_music_contract.py`）。B 已落地共享 PCM WAV 解码与 speech/music 特征
（`core/audio_analysis.py`，numpy 可选，无 librosa）。C 已把分析接到现有 STT 凭据与
`3.8_audio_impression`：`audio_music.speech_analysis` 默认关；开启后分析失败不挡文字，
供应商 tone 不能覆盖声学失败。删除「供应商 tone 即最终印象」未授权，开关关闭时仍走 253.6。
没有可复用自有播放器；`play_netease` / 媒体键保持独立桌面动作；TTS 队列不是音乐宿主；
手机不增加播放器。
E 已落地管理面 HTMLAudioElement 宿主与 Player Adapter；`music_control` 默认关；
fake adapter 不能关闭本单。
F 已注册听歌工具与 `music_playback` stimulus；选歌反馈循环冷却 600 s，每会话最多 2 次开口。
G 已把四路 `audio_music` 开关做成功能总览热开关，并提供 `observe-listening` 只读观测；
隔离管理面 Playwright 证明 HTMLAudioElement 真实出声并暂停同页 TTS peer。
`observe`：真实语音听感、歌曲特征、端到端共同听歌、QQ/供应商编码、桌面窗口与 TTS
共存；WAV 以外编码。独立 demo 工单仍未施工。

## 工具循环尾部控制标记（2026-09-20）

`current`：Path C 最终生成（自然结束、工具后收尾、空完成、步数/总预算耗尽、反坍缩重试、流式零产出降级）统一剥离内部 `{false}` / `{true: 意图}`。真正需要执行 relay 的分支先提取意图再清理展示文本；纯展示/历史/fanout/TTS 入口只清理，不据标记重放工具。流式在 delta 发出前暂存可能的协议前缀，避免闪现。工具关闭后的收尾不再携带鼓励输出该标记的 nudge。REST/WS 字段未改，无新客户端设置。
`observe`：桌面流式气泡与最终气泡需运行中后端加载新代码后对照一次；QQ/手机走同一清理出口，真机闪现对照仍待看。不批量重写旧生产历史。

## 257 运行时回归验收（2026-09-19）

`current`：R1–R7 已按工单独立提交。R8 复用后端/手机既有测试形成验收记录
[`runtime-recovery-257.md`](runtime-recovery-257.md)；自动化覆盖冷启动时序、会话重绑、
角色归属、历史/附件、生活记录、主动消息落盘、日记/花园/Dream 与失败气泡 `request_id`
复用。天气失败与模型超时已单独诊断，不并入架构回归。
`open`：桌面 session-scope 消费者、固定 SHA 三仓 matrix、真机冷启动/前后台/重连/后台/撤权、
手机 owner 共享 `seq`。
`observe`：天气实网（wttr.in / 环境代理）、记忆固化与主聊天超时 soak。
本轮测试通过不能写成其余功能全部正常。

## 文档真值与兼容删除候选（2026-09-18）

`current`：ARCHITECTURE / agent-runtime 已按实现改 current/roadmap。Dream Stage 是
sandbox-mode 已实现，不是全局 fail-closed。`self_management.enabled=false` 只关 overlay。
`core/paths.py` 与预留 `GET /spend/mandates` 读面已删；历史 `mandates.jsonl` 不由代码清掉。
`GET /dream/state` 不再双发 `yexuan_tension`；扁平 `llm:` 合成已退出。
`open` / 未授权删除：无。G4 传感死分支、J2 三个 shim
（`record_rejections`、period shim、`context.max_turns` 读 fallback）与
tuple `execute()` wrapper 已删。

| 已删候选 | 当前路径 |
|---|---|
| `source_policy.record_rejections` | `event_tools` 直接 `record_filtered_query()` |
| `user_profile.get_period_info` / `set_period_date` | 生产与测试均走 `health_state` |
| `context.max_turns` 只读 alias | `get_history` / `GET /context-config` 只读 `memory.short_term_rounds`；`PUT` 仍只写该 owner |
| tuple `execute()` wrapper | 生产与测试均走 `execute_structured()` / `ToolExecutionOutcome` |
| `core/paths.py` experimental namespace | 路径权威仍是 `get_paths()` / `DataPaths` |
| `GET /spend/mandates` reserved reader | `/spend/ledger`、`/spend/budget`、`POST /spend/check` 保留；历史 jsonl 不由代码清掉 |
| `GET /dream/state` `yexuan_tension` alias | 协议字段仅 `char_tension`；内部 plumbing 未改 |
| sensor `_audit_*` judge aliases | 快照正式字段仍是 `judge_input_prompt` / `judge_output_raw` |
| flat `llm:` synth | 缺 `model_presets` fail-loud；残留 `llm:` 不参与路由 |

## Memory Event 退场阈值（2026-09-18）

`current`：event_store 仍是 evidence，当前 recall 仍是旧栈；shadow / proposal 不进
prompt。观测端点投影 `retirement_draft`，分母已钉死，但 `status=pending_approval`、
`used_as_gate=false`。未批准前不得把 coverage / unmapped / fallback / migration
数字当成退场闸门，也不得因重复存储删除旧召回。
`open`：14 天 soak、阈值批准、灰度切换决策。物理删除仍是
`disabled_pending_owner_policy`。

## 固定会话 scope（2026-09-17）

`current`：后端广告 `session_scope=v1`，签发 token/owner/角色绑定的 24 小时 session；
chat、上传、wake、媒体、历史、calendar、reasoning 使用同一可选 session header，
并提供有界 request receipt 与脱敏观测。无 header 的 legacy 行为不变。
手机消费者已接入发现/绑定/角色归属与失败气泡 `request_id` 复用（2026-09-19 自动化验收，
见 [`runtime-recovery-257.md`](runtime-recovery-257.md)）。
`open`：桌面消费者接入；真实重连、后台、撤权与真机验收；手机共享 `seq` 仍要求
先持久化所有角色信封再 ack。固定 SHA 三仓 matrix 尚未更新，不能写成联调完成。

## 聊天媒体读取（2026-09-17）

current：`GET /chat/media/{sha256}` 提供鉴权原图读取；inbox/image_cache GC 有 live-ref 守卫。HTTP 不再返回 `stored_path(s)`。旧无 sha256、已删且无 raw blob 的图不可恢复。
observe：真机换设备/重装/断网/权限失效；管理面媒体观测页需硬刷新。

## 前置独白优先出现在思考气泡（2026-09-16）

current：独白正文以 source=monologue 归档并可绑定 owner turn；GET /chat/turns/{turn_id}/reasoning 默认独白在前，
display_prefer_monologue=false 时原生在前。这是展示策略，不改 thinking.mode。探针/摘要和独白 helper 自身的 native CoT 仍不进气泡。
observe：桌面展开气泡需运行中后端加载新代码后，真实独白回合仍待看；手机思考 UI 仍为 roadmap。

## Chat Completions memory 分类整包 400（2026-09-16）

current：查生活记录时 Path C 先 load_tools_memory，再把 memory 整包 schema 送给
gemini 中转；其中 forget_episodic 的顶层 anyOf[required] 会被模糊 upstream_error 拒绝，
饮食记录工具本身与 tool 续轮白名单均正常。已去掉该 registry 写法，协议出口也会剥掉
“仅含 required 的 anyOf/oneOf”以兜住 MCP；实网探测确认 memory 整包可通过。
observe：运行中后端需重启后，桌面真实“查看饮食记录”回合仍待点一次确认。

## Chat Completions 工具续轮 400（2026-09-15）

current：复杂 tool 请求被中转以模糊 upstream_error 拒绝时，协议出口已改为白名单重建
Chat Completions 历史（丢掉 SDK dump 的 refusal/annotations/audio/reasoning 与内部键），
工具 schema 仍走 type 联合 anyOf；仅含 required 的 anyOf/oneOf 会再剥掉。失败记
error_category=upstream_request_rejected，不含请求体。
observe：续轮白名单已用合成与实网续轮复测通过；与 memory 整包 schema 问题分开跟踪。

## 现实来源边界（2026-09-13，observe）

1.5 的全局未知断言和重复桌面摘要已移除；3.9 是有时效的桌面活动线索，并非常驻事实。
真实桌面活动与用户自述同轮的模型表现仍待验证。

## 主聊天角色定位（2026-09-13，observe）

框架人称说明已从主提示移除，非助手定位按所选用户称谓插值；原文材料不做替换。
真实模型文风与双端聊天体验仍需运行服务加载后验证。

## IME 判定与去重审计（2026-09-13）

current：提示词明确陪伴手机包的用途，日常分享不局限于购物或负面情绪；历史删除不再重复
触发本系统聊天分析。既有观测返回判定原因、响应字符数和成功修订号。客户端上传按接收端和
修订确认，后端按设备/记录替换，模型判定另有一分钟间隔；不是每次上传都调用模型。
observe：跨记录语义重复仅靠候选冷却，不能承诺完全去重；真实模型质量及手机重试仍需实测。
最新判断回执会被覆盖，历史 API 成功不等于候选入队或角色发送，旧请求不能完整还原。

## 资料回读联合验收（2026-09-13，observe）

`open`：定向路径登记审计发现既有 conversation_stats_db / ime_drafts_db / life_records_db /
llm_reasoning_db 未登记，共 5 项失败；新增 context_continuity_db 已登记并通过。
资料接续与静默结果回归、管理面隔离后端清缓存实测通过；运行中服务需重启加载代码。

合成图片与模拟 OCR/vision 回归通过；真实三端上传、模型服务联合验收未完成。
旧资料库已截断正文无法恢复，需要重新上传；原图过期后只能读已有描述。
范围见 [资料接续施工说明](media-continuity-2026-09-13.md)。

## 原生工具调用 type 数组（2026-09-13）

current：空枚举修复后，上游继续拒绝工具 schema 的 type 数组。Chat Completions 出口统一
转换为等价 anyOf，涵盖嵌套参数和 MCP 工具，无需删工具或放宽本地校验。
56 项定向回归通过；当前中转合成类型联合请求已接受。observe：运行中动态 MCP 全集与
真实角色完整聊天仍待重启验证；合成请求不执行工具、不写对话记忆。

## 原生工具调用空枚举（2026-09-13）

current：read_life_records.category 移除空字符串枚举，省略仍查询全部分类，修复已报告的
上游 enum[0] cannot be empty HTTP 400。observe：重启后真实中转和双端聊天仍待复测。

## 工具探针读取超时（2026-09-13）

current：probe 请求超时由 10 秒放宽到 15 秒，超时仍返回 probe_unavailable 并继续聊天。
observe：部署后真实模型延迟及 QQ/桌面/手机聊天仍待验证；连接测试成功不等于工具探针成功。
SDK 重试可能使总等待超过 15 秒。function_calling 与有效 tool loop 同时成立才自动跳过前置探针。

## 图像连接测试预算（2026-09-13）

current：修复 32 token 探针让 GLM 思考耗尽预算后误报 empty_response；预算提高至
1024，截断单独报告 output_truncated。实测旧参数正文为空，1000 token 可读出合成
图片文字。observe：部署后管理页按钮与实际聊天图片仍待复测；API 成功不等于正文非空。


## Conversation calendar (2026-09-12)

管理面 UI：current / observe 见 [admin-settings-visual-review.md](admin-settings-visual-review.md)。
本次页面的浏览器清缓存验收完成，真实模型探针及原生容器未联调。
open：全站 i18n 两项扫描仍有既有 IME、生活记录、设备、小红书页面的未翻译文本；本次修改页面翻译检查通过。

Current: GET /chat-log/stats/calendar requires memory.read + state.read. All four metrics are scoped to owner + character; period=day/week/month/year with date, or start/end (up to 366 days). Missing history is null, never zero. Coverage and totals_partial disclose incomplete data. See backend docs/modules/conversation/conversation-calendar.md.
Roadmap: native desktop/mobile heatmap and day detail UI. Observe: real provider streaming usage and independent automation transport coverage. Existing history, WS/poll/ack/TTL remain unchanged.

## Relay SDK User-Agent compatibility (2026-09-12)

- current: registry-built OpenAI clients identify as `PresenceKit/1.0`; 82 targeted tests pass.
- observe: a live relay Responses probe no longer returned immediate HTTP 403 after the
  User-Agent change, but exceeded the 30-second budget. Generation remains unverified;
  neither a specific WAF rule nor a bulk-usage classification has been established.
- open: running backend must restart to load the change; repeat admin connectivity test
  and verify actual chat/device delivery after upstream availability is established.
- Scope and three-surface review: [model-presets.md](model-presets.md#preset-http-client-identification-2026-09-12).

## Prompt 统一审计（Brief 247–249，2026-09-11）

- current：248/249 已删除 Reality 全文代词替换、修复 mood/perception 槽位条件断链与 Path C 静态工具规则冲突，删除两处无生产消费者的代码及专用测试。相关回归见工单验收记录。
- open：现有 Prompt 检视包含 builder 与 thinking 追加，尚非 Path C 每一步完整请求观测。
- roadmap：Dream D1/D8 与心声独立视角校准；不能直接套用 Reality 文案。
- observe：真实模型文风 A/B、同名多角色及双端真机体验未验证；重复记忆/时间强化暂保留。
- 本轮沿用管理面 memory.read 观测与 admin 消融、桌面管理面桥接、手机 owner-chat；无新 REST/WS/IPC/权限/状态存储。证据与范围见 [prompt-unification-audit.md](prompt-unification-audit.md)。

## IME 活动理解与主动关心（2026-09-11）

current：IME 编辑事件与独立 `ime_judge` 活动判定已接入 scheduler → autonomy signal →
talk_owner → turn_sink；管理面功能总开关新增 `ime_awareness`（默认关闭），接收开关独立。
模型路由页可选 ime_judge；未配置依次回退 sensor_judge / intent / chat。
「记录与状态总览 · IME」展示 effective、阻塞原因、判定结果、编辑记录和 signal_id；
最终交付在现有自主性观测中按 opportunity signals 的 source=ime / signal_id 关联。
详见 [ime-ingest.md](ime-ingest.md)。这一条替代早期“未实现角色消费/仅存储”的状态说明。

observe：真实手机安装、不同应用删除反馈、断网后上传以及真实模型主动关心体验未实测。
本地自动化采用合成资料，不给真实角色发送测试消息。桌面/手机沿用普通主动消息展示与通知，
没有新增原生设置或 IME 原文读取权限。处理事务/聊天分类不充当忙碌抑制；正在处理本系统
对话的锁、DND、梦境和主动消息预算仍有效。周期为 scheduler 的约 60 秒扫描，非即时推送。


> 最近核对：2026-08-23（补充 SCHED-1/SCHED-2 调度器后续风险；23 点日记回归已修复）。
> 这里只保留仍需行动或观察的条目；已关闭条目的完整背景保留在 Git 历史。

## 当前仍存在

### 管理面新导航的原生容器验收

**状态**：`observe`（2026-09-10）。可折叠分类、文档快捷入口及返回历史已经在本地
admin 真实静态资源上完成 Chromium 桌面和窄屏验证，包含清缓存刷新、输入保留、
语言切换及快速跳转。浏览器回归拦截业务 API，不使用生产 token；真实登录、桌面
原生桥接窗口与手机 WebView 仍待部署验证。参见 `docs/admin-navigation-guide.md`。

### API 思考存档的展示接入

**状态**：`roadmap` / `observe`（2026-09-09）。后端默认独立保存已返回的思考并提供
admin-only 列表/详情。管理面板查看页、聊天 turn_id 关联、桌面/手机可选展开尚未实现，
当前 call_id 仅代表一次 API 尝试，不能按时间近似匹配聊天回合。跨三协议本地模拟回归
覆盖存档、流式中断与权限；真实中转返回字段及真机界面尚未验收。

### 空回复后的客户端恢复验证

**状态**：`observe`（2026-09-09）。共享 owner chat 已在写入前拒绝空/纯空白正文，
返回 HTTP 502 与安全提示，不写 assistant 记忆、不广播伪回复。回归覆盖手机与桌面
流式路径、工具循环开关、失败后同一用户再次发送成功及锁释放。
手机已有错误展示与 sending/typing 的 finally 清理；真实中转、手机及桌面 UI 连续
失败后恢复仍需部署验证。桌面 bridge 对 5xx 保留通用错误，不保证展示后端 detail。
原报告的“首次失败后一直失败”尚未复现，不能据此认定存在持久会话锁死。
空输出增加 `llm_client.empty_completion` 元数据日志：协议、结束原因、正文清理前后
长度、Chat Completions reasoning 长度与原始/归一化工具数，不记录响应正文。
`observe`：等待中转复现以区分上游空正文、仅思考内容及工具字段适配；目前不能
从 owner_chat 的空回复日志确认具体根因。Chat Completions 仅在 finish_reason 为
tool_calls 时接收工具字段，非标准中转结束标记可能使工具调用被忽略，尚未确认本例命中。

### OCR service and device verification

**Status**: `observe` (2026-09-09). Independent OCR supports GLM Layout Parsing and
OpenAI-compatible OCR. Focused regressions cover protocol, cache, configuration and
phone inheritance. Real GLM credentials and physical desktop/mobile uploads need
deployment verification; configuration readiness does not claim live provider success.
PDF input and combined scene-plus-OCR routing remain `roadmap`.

### BROWSER-240：兼容 owner bridge 退役审计

**状态**：`closed`（2026-09-06）

浏览器任务配置与提交已经统一到后端 admin `/settings/agent-runtime-browser`。Brief 72 的
当前客户端源码已删除 `load_agent_runtime_browser`、`create/run/confirm/pause/cancel` 等
Tauri command，`rg` 未发现 source caller；本工单删除了旧写/观测路由、请求 schema、UI
白名单和重复序列化，并在 OpenAPI/三仓总账中记录 retired。admin 仍 fail-closed：高风险
任务先 `waiting_confirm`，确认前不会执行。

### RPG Dream client handoff

The RPG backend contract is complete through Brief 222. Desktop dual-column
UI and mobile consumption remain `open`; clients must use generated
`/openapi.json` schemas and `docs/contracts/rpg-dream-api.md`, not runtime files or
proposed payload examples.

The shared legacy `/dream/enter` and `/dream/archive*` routes still publish
generic object schemas in OpenAPI. The client guide lists their bounded fields;
strict typed request/response models are a follow-up backend hardening item.

### AUTONOMY-195：生产校准观察

**状态**：`observe`（2026-08-27 已定位并修复一类假沉默；模型决策偏置仍待部署后观察）

Brief 195 已提供按 source/disposition 的 24h/7d 漏斗和隔离 `talk_sent` 回归。  
**2026-08-27 现场数据（Brief 224）**：`yexuan/<owner_uid>` 当日 `evaluations=266`、`talks=0`，
留存 runs 全是 `blocked_user_active`。根因不是“没候选/模型太保守”，而是：

1. 卡住的 `dream_seed` ActivitySession（自 2026-08-06 `active`）让 admission 永久返回 `blocked_user_active`
2. admission-only 失败仍计入 `daily.evaluations` 并推进 `last_evaluated_at`，打爆预算并触发跨 source 冷却

已做：运维关闭僵尸 session + 重置当日计数；代码侧 per-type activity TTL、dream_seed 放弃也关闭、
admission-only 不计评估预算、`talks==0` 预算兜底。详见 `cc-tasks/224-autonomy-admission-stale-activity-budget.md`。

部署后继续观察漏斗。只有高价值 signal 已稳定到达模型、`talk_owner` 可用且仍长期
`evaluated_silent` 时，才评估 prompt 决策准则；不得新增 festival/period 直发出口，也不得恢复
legacy `_pipeline_send()`。

### SCHED-1：`practice_help` 的 autonomy 边界审计

**状态**：`roadmap`（中工单；不阻断 `inner_diary_write`）

`practice_help` 的 `UrgencyTier.AMBIENT` 回归已经修复，且 proposer 单点异常现在不会越过
scheduler tick 边界。但该 proposer 的 `execute` 回调仍通过 `execute_prompt()` 直接发言，尚未完成
signal-first/autonomy 契约审计。后续必须单独决定它是迁移到 autonomy，还是作为明确登记的兼容路径保留。

若迁移，只能传递受限事实和稳定标识，不得把练习作品原文或任意 prompt metadata 直接写入 signal，
并补齐 TTL、dedupe、talk gate 和 autonomy 观测。若暂不迁移，必须保持独立开关或默认关闭，不能让
它以未登记状态混在普通 proposer 中。该工单不得改变 `inner_diary_write` 的静默维护边界，也不得
让 `daily_journal` 重新承担日记落盘副作用。

### SCHED-2：`inner_diary_write` 持久任务化

**状态**：`roadmap`（大工单；当前不改变触发器行为）

当前角色日记仍由 scheduler 在 23:00-05:00 维护窗口内直接生成，并以 logical day 文件存在性做幂等。
同一窗口内 Reality task 两次失败后会另开新任务继续写；进程重启仍可能错过当日窗口。这不是本次 `AMBIENT` 回归的完整持久任务化。

长期方案应评估带幂等键的后台维护 job，例如
`inner_diary_write:{char_id}:{logical_day}`：scheduler tick 只负责发现并入队，worker 负责锁、重试、
成功确认和失败退避。实施前必须明确持久 slow queue、只读观测端点、跨角色并发、备份和恢复策略，
不能通过修改 `daily_journal` 或恢复旧的主动发言路径来替代。

### SENSOR-1：sensor signal-first 尚未恢复旧行为 action payload

**状态**：`open`（直发已删；action payload 仍需另立设计）

`core/scheduler/triggers/sensor_aware.py::handle_tick()` 只把 `behavior_id` 等事实放入
`emit_trigger_signal()`，随后由 autonomy `talk_owner` 通过 `talk_gate.send()` 进入普通
`record_assistant_turn()`。旧的 `build_action_packet()`、`_pipeline_send(output_mode="return")`
和 `SENSOR` turn sink 直发已删除。因此 `passive_speak` 等文字候选仍可进入 autonomy 评估，但
`pet_emote` / `notify` / `execute` 不能从这条 signal 自动执行。

若要恢复行为动作，需另立 autonomy payload、危险模式闸门、desktop/mobile 协议和验收方案；
不能恢复已删除的直发。

### PROF-1：user_profile 场景类字段的反抖动阈值曾经"锁死"（已修复 2026-07-25）

**状态**：`closed`（记录于此供以后同类字段参考，不是待办）

`core/memory/user_profile.py::update()` 的 pending-override 反抖动机制默认要求同一
新值被"连续 2 次一致提取"才落盘覆盖，本意是防止单次幻觉提取翻转已确认的值。但
`location` 这类"此刻状态"字段用户通常只提一次（"我现在在绍兴"），`extract_and_update`
每次只喂最近 10 条用户发言，话题一岔开就再也凑不出第二次一致提取，`location` 从此
追不上现实——连带天气工具跟着一直查旧城市（`main.py` 把 `profile['location']` 当天气
查询的默认城市）。已加 `_PENDING_OVERRIDE_THRESHOLD_BY_FIELD`，`location` 单独降为
阈值 1，其余字段（name/pets/interests/occupation）保持阈值 2。同时修了 `main.py` 里
`profile.get("location", "杭州")` 的经典 dict.get 语义坑（key 存在但值为 None 时不
会触发 default，改用 `profile.get("location") or "杭州"`）。回归见
`tests/test_user_profile_override.py`（8/8b 用例）、`tests/test_profile_location_fallback.py`。

若未来再给某个"易变但用户通常只说一次"的字段加反抖动保护，请复用
`_PENDING_OVERRIDE_THRESHOLD_BY_FIELD`，不要照抄默认阈值 2。

### GROUP-1：跨角色印象摘要语气曾无约束、易读出暧昧色彩（已修复 2026-07-25）

**状态**：`closed`

`core/stage/char_relations.py::_relation_prompt()` 生成的角色间"第三人称印象"摘要
会被 `core/stage/context.py::render_presence()` 原样当作既有事实注入每一轮群聊
prompt（无 tag 门控、无相关性判断，roster 里任意两个角色只要有过互动就会被注入）。
旧 prompt 对措辞语气没有约束，LLM 生成摘要时容易往暧昧/亲密方向靠，角色会把这段
"既有印象"当真，没来由地说出"今晚我跟{另一角色}聊天的时候……"这类话（茶茶反馈）。
已给 `_relation_prompt()` 加中性克制的措辞约束。这是内容侧修复；`render_presence()`
本身"每轮无条件注入所有已知关系"的设计没有改动——这是群聊"在场感"功能故意要的
效果（让角色记得彼此），如果以后还想加相关性门控（比如只在话题涉及对方时才注入），
需要专门评估，不在这次修复范围内。

### TRACE-1：recall trace 三元组解包报错（已修复 2026-07-25）

**状态**：`closed`

`core/pipeline.py::fetch_context()` 拼 recall trace 字典时，`semantic_hits` 那行按
`for _sid, _dist in _semantic_hits` 二元解包，但 `core/memory/vector_store.py::
query_async()` 返回的是 `(source_id, distance, ts)` 三元组，线上天天报
`"[pipeline.fetch_context] recall trace write failed: too many values to unpack
(expected 2, got 3)"`（茶茶反馈实际日志）。已改用下标取值（`h[0], h[1]`），与旁边
debug log 那行一直用的写法一致。回归见 `tests/test_recall_trace.py::
TestFetchContextSemanticHitsTraceUnpack`。

### PB4：意图解析旁路（已退役 2026-07-30）

**状态**：`closed`

已删除回复文本反向解析桌面动作的旧旁路、配置开关、120 秒幂等窗口及预留 origin。
原定 2026-08-10 的纯日期观察门槛已取消：删除依据是功能覆盖审计，不是数据质量或资金安全
观察期。审计确认 7 项旧能力均已有正式 desktop 工具路径：`desktop_minimize`、`play_song`、
`desktop_open_url`、`desktop_play_pause`、`desktop_notify`、`dream_invite` 与
`toy_invite`；它们保持既有危险模式闸门、active-character 工具暴露面、action payload 和
前端协议不变。替代验收为 focused/full pytest 及真机 desktop action、ToyWindow、DreamWindow
冒烟；不再以“无历史日志”或日期未到阻塞删除。

**2026-07-25 新增工具**：管理面板「观测」区新增三块面板，供日常自查：
- `GET /observability/resource-completeness`（`core/resource_completeness.py`）——扫描
  各功能开关/素材配置状态，标出"关着"、"开了但缺素材"和"缺依赖"；附一份人工维护的"功能压根还没
  做"清单（当前含移动端 TTS 投递、桌宠语音条 UI 解耦、Live2D/3D 绑定前端消费三项，来源
  见 `cc-tasks/124`/`125`/`docs/tools.md`）。
- `GET /observability/api-contract-check`（`core/api_contract_check.py`）——扫后端
  `_push_desktop_action` 产出的 type 字符串，和前端 `ws.ts` 的
  `_dispatchAction` switch 取差集。前端仓库不存在时优雅跳过
  （约定与本仓同级目录，或设 `EMERALD_CLIENT_REPO` 环境变量）。
- `GET /observability/character-permissions` + `POST .../test`（
  `core/character_permissions.py`）——按类目（info/desktop/memory/system/fs/
  phone_control）列出对某角色的暴露面、是否受危险模式闸门约束，以及身份固化管线
  （角色自己改 identity.yaml 那条后台链路）的状态；测试按钮对 identity_consolidation/
  fs 两条安全链路真实执行一次，其余会产生真实副作用的类目（弹通知/震动/关机等）只做
  就绪检查清单，不会代用户触发。

### ACT-1：阅读动向跨角色串桶

**状态**：`observe`（前端已分桶，待复现观察）
**位置**：后端 activity 路径；前端 `SubFlow.tsx`

后端已确认按 `char_id + uid` 隔离且无角色默认参数。PresenceKit-desktop 已于 2026-07-16 将时间轴改为 `subflow_timeline:{charId}`，旧全局桶一次性迁入当时激活角色并删除。若仍复现，再核对操作时的 `active_character` 与后端请求。

### ACT-2：反坍缩重试未覆盖流式路径

**状态**：`observe`（方案 B 已落地，观察单轮坍缩率）
**位置**：`core/pipeline.py::Pipeline.run_llm_stream()` / `Pipeline._check_stream_collapse()`

`cc-tasks/105` 已裁决并实现方案 B——流式路径不丢弃重试（暂缓前 N token 的方案 A 已封存），
命中句首同质坍缩（S2 同源检测）时只记观测日志（`[anti_collapse] stream_soft_degrade`）+ 写入
下一轮一次性信号，由下一轮 `build_prompt` 注入 `stream_collapse_hint` 层纠偏，详见
`docs/prompt-layers.md` §反坍缩治理 · ACT-2。**观察项**：若上线后单轮内坍缩率（同一条流式回复
内部即出现重复句首，而非跨轮）显著高于非流式路径，需复议启用方案 A。

### F8：管理面板对话 UI 右键历史未实现

**状态**：`post-v0.1`
**位置**：`admin/static/index.html`

不影响主链路。需要时另开管理面体验工单，不在后端技术债清盘中扩张范围。

### DREAM-1：身份稳定性测试仍是弱代理

**状态**：`observe`

人称与依恋关键词只提供最低限度信号；`GET /dream/invariants` 已补跨梦矛盾观测。继续以实际游玩和 identity eval 双轨观察。

### identity-2：identity 注入有冷启动期

**状态**：`closed`

已移除冷启动提示层（2026-10），冷启动期不再注入任何关系时长判断；`identity_coldstart` 观测日志与 `/memory/fixation/identity-coldstart-summary` 端点一并删除。相识时长改由模型从记忆自行判断。

### TD-1：`sandbox.py` 兼容层

**状态**：`observe`

`core/data_paths.py` 已承接实现，但大量调用与测试 fixture 仍依赖 `core.sandbox.get_paths()`。当前把它当稳定兼容层，不为命名整洁做大范围替换。

### Brief 28/29 运行观察

**状态**：`observe`

- Brief 136 已收口 QQ/desktop/mobile 的前置路由：快速路径成功后从 Path C schema 排除同名工具，
  快速失败才允许 loop 重试；原“QQ 快速路径同轮重复执行”观察项已关闭。快速白名单仍只允许无参、
  无副作用工具，新增成员前必须重新评估。
- MCP 工具描述和结果是不可信输入；v1 只有截断和来源边界，后续需要时按 web 召回同级做内容隔离。

## design-backlog

### Memory Event external relation endpoints

**status:** `open` / `roadmap`

`triggered_by`, `derived_from`, `correction_of`, and `media_of` are written
only when both endpoints already exist in the same reality ledger. Scheduler,
sensor, stimulus, and media references do not yet have a shared typed event
node contract, so the system deliberately does not synthesize IDs or dangling
edges for them. A future implementation needs an explicit read-only reference
node lifecycle plus scoped endpoint validation before these relations can gain
additional production sources.

**2026-07-16 全部拍板关闭**，裁决与理由见 `DESIGN.md` §十一（决策 3–8）。摘要：

- D7：**不回流**（自产内容不固化原则）。
- G4：**最小方案**，全落 `storage.json` history；gift 可触发一次性主动消息（走 ledger）。
- DESIGN-1：**默认只影响态度**，直说需 tag 命中 / 健康告警 / 用户显式问三者之一。
- DESIGN-2：**追认现状三级**（健康可打断 / 情感 QUIET+ledger / 信息可 defer）。
- SC1：**维持冻结**。
- REC1：**observe**，出现实际坏召回样本再动。
- PB1：**并入决策 1**（数据级来源标记原则，Brief 79 模式），召回链复评时执行。

需要写码的两条（G4 最小方案、P2-1）已各自出单落地（Brief 83 / Brief 82），见「本轮已核对关闭」。
其余为纯设计裁决无代码工作。

## 用户动作（代码侧无事可做）

- SEC-AUTH-2 P4 后半：各持有方切换新 token；ESP32 重烧录；Watch Shortcut 与管理面板换值；全部确认后再轮换 legacy secret。
- `data/runtime/auth/audit.jsonl` 的历史 `ip=testclient` 噪音不作为当前问题：不删除既有审计记录；2026-08-02 已补回归测试，测试环境的真实 401 审计必须落在活动测试沙箱，不能再写生产台账。
- **浏览器系统代理导致远程管理面板首次请求失败** — `observe` / Brief 194。桌面端已提供 desktop-only 的 loopback native bridge；普通浏览器直接访问远程 tailnet hostname 仍由用户的 DIRECT/PAC 决定，手机端不继承该 bridge。待 Windows 系统代理开启且远程 hostname 未列入 DIRECT 的实机 whoami、设置读写和上传验收完成后关闭本观察项。

## 本轮已核对关闭

| 编号 | 结论 |
|---|---|
| ADMIN-1 | `jailbreak_entries.py` 已导入 `pathlib.Path`。 |
| F11 | Brief 28/29 tool loop 默认 categories 已包含 `memory`，生成侧接线完成。 |
| P2 `_layer` | `llm_client.py` 在 provider 边界统一调用 `sanitize_messages()`。 |
| PB3 | episodic 加载 fail-loud；空列表覆写非空文件护栏、写后 JSON 校验和 `.bak` 均存在。 |
| TEST-1 | `test_sandbox_paths.py` 已断言 `runtime/channel_queue.json`，旧 `_identity_file` 全仓零命中。 |
| B11 / F10 / D2 / P1 / SEC-AUTH-1 / SEC-WS-1 / identity-1 / TD-2 / TD-3 | 均已完成，已从当前问题区移除。 |
| R6 final | 单出口稳态已完成（2026-06-11）：R1-D 后 QQ 路径完整接入 `turn_sink`，全部 LLM_ASSISTANT_REPLY 均经 scrub 链。守卫：`tests/test_r6c_reality_scrub_final.py`。 |
| PB2 | 2026-07-16 在 `1.5_fact_boundary` 加桌宠身份锚点；空屏幕感知时明确禁止虚构屏幕场景，并有专项测试。 |
| P2-1 | Brief 82：`tool_read_log.detect_bypass_intent()` 探测显式重读短语常量表，命中给本轮 `execute()` 传 `bypass_read_log=True`，`is_recently_read(bypass=True)` 放行拦截但指纹照常刷新。 |
| G4 | Brief 83：`garden_manager.daily_check()` 里 `dry`/`gift`/`ask` 处理完成后统一落 `storage.json.history`（`kind/flower/mood_source/ts/note`）并离开 `harvest`；`garden_handle_self` proposer 收窄为仅 vase，`ask`/`dry` 不再发消息，仅 gift 保留经 `ProactiveLedger` 记账的主动消息；`GET /garden/state` 新增 `history_recent`。 |
| H1 | Brief 88：`user_hidden_state` 现实侧写入链已全量接线——`RealityEventType` 扩至 5 类（新增 `BODY_TOPIC` / `AFFECTION_EXPRESSED`）；对话侧判定落在新模块 `core/memory/user_hidden_state_reality_signals.py`，挂 `pipeline.post_process_slow` detect_emotion 之后，trigger 轮零参与；`NO_INTERACTION` 挂现有 `hidden_state_decay` 12h tick，presence gap ≥24h 且逻辑日未记账时 accrue，去重 stamp 落盘于 `hidden_state_no_interaction_stamp.json`；`body_memory` 长期层经 `integrate_body_cue_and_save` 接线，仅在调用方 envelope.can_write_memory=True 时写入；`hidden_state_debug` 观测端点新增 `trigger_counts`。见 `cc-tasks/88-hidden_state现实侧接线-全量信号映射.md`；测试 `tests/test_hidden_state_reality_signals_brief88.py`。 |
| P3 | Brief 102：`build()` 强制裁剪后从最终 `messages` 按 `_layer`（含 `_report_layer` 覆盖）重算 `layers_activated`，新增 `layers_before_trim` 保留裁剪前全集；`_layers` 构建期累加器已删除。`6c_episodic` fallback 分支新增 `_report_layer="6c_episodic_fallback"`，保持与 `_layer` 共享消融规则的同时不破坏 memeval `layers_absent` 对"命中检索 vs 兜底注入"的区分。测试 `tests/test_prompt_trim_layers_recompute.py`。 |
| SCM-1 | Self Capability P0 only stores capability IDs and safe state in its audit. Before adding more MCP-facing capability metadata, review every new log and UI projection to ensure no complete connection URL, header, bearer token, or raw tool payload is persisted or returned. |
# Memory Event repair status (Brief 214-215)

- `closed`: append schema maintenance/linear migration work, duplicate legacy
  import, source-loss migration, storyline partial commits/date-only cursor,
  double shadow comparison, oldest-seed selection, permissive proposer
  discovery, and isolated-inventory `COUNT(*)` observability were addressed by
  MER-09. Its gate was reopened by the post-gate audit, then closed by MER-10
  after Markdown recall isolation, real migration dry-run, dual-source
  storyline cursor v3, parallel bounded shadow reads, and proposer source
  filtering passed the focused regression matrix.
- `roadmap`: production producers for `triggered_by`, `derived_from`,
  `correction_of`, and `media_of` remain limited to evidence-backed call sites.
  No synthetic stimulus/media events were added to close the repair gate.

## Memory Event repair status (Brief 216)

- `closed`: MER-11 fixed dry-run JSON serialization, aggregate indeterminate
  migration status, cross-date Markdown source filtering, and storyline physical
  date deduplication. Backend control and content-free observability now expose
  desired/effective/route/run distinctions without projecting bodies or IDs.
- `observe`: historical migration remains an operator action after read-only
  dry-run and verified backup. Shadow and proposer stay disabled by default and
  must be rolled out per scope; candidate relations are not accepted edges.
- `roadmap`: production producers for `triggered_by`, `derived_from`,
  `correction_of`, and `media_of` remain unchanged and limited.

## Memory Event identity soak (Brief 217)

- `observe`: EventContext now carries the frozen Reality ingress scope through
  the turn sink to ledger evidence provenance. The observer defaults to
  `disabled`; enforcement is intentionally unavailable until the focused S0
  matrix and S1 short soak have accumulated the required restart, duplicate,
  multi-channel, and ledger-unavailable samples. No recall, prompt, ranking,
  Dream/Stage lifecycle, or client protocol consumes this trace.

## Agent Runtime architecture (Briefs 229-233)

Agent Runtime is the same character's durable/specialized 副链 runtime, not a second agent.
Foreground 主链 capability admission remains a permission/confirmation/deployment question.

- `current`: the Reality-only general Task Manager and its metadata-only
  `state.read` observability endpoint are implemented. It provides atomic scoped
  storage, idempotent creation, lease/attempt/TTL/cancel handling, and restart
  recovery to `outcome_unknown` without replay.
- `current`: Brief 231 gives every registered scheduler producer one lifecycle. Proactive candidates
  become autonomy signals, maintenance workers remain silent, and `dream_postcards` is an independent
  scheduled artifact-delivery entry rather than a `dream_exit` alias.
- `current`: Brief 232 provides Reality-only bounded same-character Work Sessions and migrates
  `inner_diary_write`; work context is digested in observation and no work session is an ingress,
  assistant turn, evidence item, or automatic memory fact. A work session is a specialized 副链,
  not a second personality.
- `current`: Brief 233 provides local-only controlled workspace read/list/create/update/delete/undo
  with explicit roots and grants, durable version snapshots, Task receipts, and redacted observation.
- `current`: Brief 234 provides a local-only, workspace-scoped bounded process runner with no shell/network
- `partial`: backend now contains a Reality-only, opt-in browser worker with per-task isolated
  profiles, domain/operation checks, owner confirmation states, pause/cancel/timeout and
  `outcome_unknown` handling, bounded redacted results, and Workspace-only file transfer hooks.
- `open`: Playwright is optional and disabled by default; no desktop/mobile task/result surface or
  production soak is claimed until Brief 239 and an operator-reviewed adapter deployment exist.
- `partial/open` (Brief 239): request fingerprints, one-shot confirmation, redaction, and route
  guards are implemented and covered by backend tests. The local acceptance environment lacks the
  Playwright Python binding, so an actual Chromium fixture and client-side owner bridge remain
  unverified; no completion claim is made.
### KNOW-228: character knowledge client surface

The scoped character knowledge library and admin observability endpoint are
implemented. Desktop/mobile browsing and upload-management UI are intentionally
not added in this brief; they remain `roadmap` and must be specified in the
three-repo interface catalog before client work begins.

## Memory Event identity soak repair (Brief 217)

- `observe`: startup and the enable endpoint now upgrade/check existing ledgers;
  durable trace aggregation survives process restarts. Enforcement remains
  unavailable until the focused S0 matrix and S1 short soak collect the required
  restart, duplicate, multi-channel, and ledger-unavailable samples.

### Forced streaming verification

`observe` (2026-09-09): Chat Completions presets support opt-in force_stream for ordinary generation and tool decisions; incomplete calls are rejected. Real gateway reproduction remains pending, so the original empty completion cause is not confirmed. Admin browser verification is incomplete because this session lacks Browser execution tools; alternatives are JS syntax, configuration API and protocol regressions. Responses/Anthropic forced streaming remains roadmap and unsupported combinations are explicitly rejected.

### Mobile typography verification and historical fidelity

`observe` (2026-09-09): reality replies and mobile queue delivery now carry optional inline display_text; Flutter renders hl/big/sm, including reveal and selection. Widget/controller and backend regressions cover live delivery; no physical phone visual verification has been performed. `roadmap`: chat-log history already stores plain text and cannot reconstruct discarded tags after reload; independent Dream/group typography transport is not included in this reality change.

## Brief 242 验收边界（2026-09-10）

- `observe`：设置重整已通过后端 UI/API、桌面类型/构建与浏览器夹具检查；尚未完成真实
  Tauri 原生窗口和手机设备回归。浏览器使用真实静态/React 资源、夹具 API/IPC，不能
  代表真实 provider 连通、生产配置保存或 native bridge 实机结果。设置与协议事实见
  `docs/three-repo-interface-catalog.md` 的 Brief 242 条目。
- `open`（既有）：`tests/test_admin_tools_mcp_ux.py` 的工具说明覆盖检查发现 `reread_image`
  缺中英文语义说明。此次未修改该工具或放宽断言；需独立补工具文案。

## 聊天回合思考读取（2026-09-11）

`current`：GET `/chat/turns/{turn_id}/reasoning` 要求 memory.read，标准 desktop/mobile
profile 可读取已关联的 Reality owner 回合，返回 available/entries（含 parts）。
桌面/手机共享 owner 入口在生成期间关联调用，工具循环子任务同样关联，post-process
前停止采集关联，防止后台思考串入；关联失败不影响回复。旧归档不推测关联。
原 admin-only 全局归档接口不变。无新增生成开关，不修改正文、WS、poll、ack 或 TTL。
`current`：Brief 244 历史接口仅采用 assistant 尾部元数据的 canonical turn_id，
已覆盖用户 ID 不串入、同分钟回合、多段正文、角色隔离、旧日志和正文伪造字段。
桌面已消费历史 ID 并按回合展示入口；无 ID 不推测，不回写旧日志。
手机已消费 chat-log `turn_id` / `media_refs`；思考仍要求明确 turn_id。
`observe`：真实对话后原生桌面重启、单回合单入口、归档读取与空态重试尚未联调；
目前证据为后端隔离回归和桌面既有夹具。
`roadmap`：QQ/主动消息/Dream/Stage 思考关联。
## IME v2 接收预备（2026-09-11）

`current`：POST `/v1/ime/drafts`（sensor.write）按设备 token label + id + revision
事务覆盖完整草稿；默认 ime_ingest.enabled=false，通过 feature-flags 的 ime_ingest
控制。admin-only GET `/observability/ime-drafts` 提供三小时内原始字段与 effective 状态。
独立 inbox 不接入 LLM/记忆/任务/广播；原 sensor、聊天、WS、ack、TTL 不变。
`observe`：尚未启用真实 IME 传输；私网 HTTPS、证书与设备配对需部署验证。
只读核对输入法真实 v2 代码，未跨仓修改。详细协议与限制见 docs/modules/companion/ime-ingest.md。
## 周信发送断链修复（2026-09-11）

`current`：letter_writer 曾被标为 migrated，winner 仅转入通用 TALK 信号，
而 autonomy 没有邮件发送适配器，导致原邮件回调永远不执行。现将邮件能力准确标为
active，仍经原 QUIET/活跃窗口/DND/角色主动开关与周契约准入，执行仅走邮件子系统。
无论 autonomy 是否开启，scheduler 都经 run_shadow_tick：已迁移的聊天触发器只入队，
不执行旧回调；原生邮件/明信片可继续交付。没有恢复 retired assistant speech outlet。
周契约未到期（已发送、退避、租约或窗口外）时不再落入事件理由旁路。

`current`：GET `/observability/mail-weekly`（state.read）显示配置齐备、scheduler 开关、
窗口、scope_ready、当前周状态及下一次重试，沿用 `/observability/mail-executions` 查阶段。
周信是“每 ISO 周最多成功一封，到期可候选”，不是固定星期保证送达；阻断可导致本周未发。
原手动 trigger 仍只排队测试信号，不会直接发信，不能再按旧文档把它当 SMTP 验证入口。

`observe`：本地配置中 mail/scheduler 已开启且 SMTP 字段齐备，历史台账最后记录为
empty_content/quality_rejected，没有 SMTP 成功证据。本次仅 mock 回归，不发送真实邮件，
不修改收件地址、凭据或运行配置；部署后下一次合法调度需要观察生成质量和 SMTP。
`roadmap`：Task/Agent authored artifact 邮件迁移尚未完成，不把通用 TALK 信号当邮件实现。
管理面继续使用邮件配置和只读观测；桌面/手机不用新增发送控件，未跨仓修改。

验证：41 项邮件/周契约/gating/信号回归通过；相邻测试文件另有一个既有 MCP 静态版本
断言失败（要求早期 brief-195 版本字串），与邮件执行无关，未修改该旧断言。
## 小红书分享工具（2026-09-11）

`current`（2026-09-12）：维护机已切换 Windows 本地读取服务，真实登录、正文及评论读取通过，无需 Docker；部署及本机兼容构建见 `docs/modules/integrations/xiaohongshu-reader.md`。`observe`：没有开机自启或后端启停联动；异常退出可能遗留浏览器进程，原生聊天入口尚未实测。

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/modules/integrations/xiaohongshu-reader.md。
`current`：本地 Docker 登录及真实分享正文、WebP图片、10条评论样本验证通过；补齐 xhslink.cn 与无扩展名 WebP。`observe`：运行中后端须重启加载本轮代码，原生聊天入口尚未实测。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## IME Tailscale deployment (2026-09-11)

current: Admin Observation home now displays IME reception, device filtering, pagination and collapsed escaped draft content. Independent ime-main sensor token is in ignored secrets.local.yaml (ime_pairing). Receive-only ingress is enabled. Local and Tailscale HTTPS empty batches returned 204. The updated IME permits 100.64.0.0/10; older APKs require an update.

Validation: 10 backend tests passed; Chromium cache-cleared UI verified records, escaped/collapsed content, empty/error states using synthetic API data. IME unit tests and Debug build passed with Android Studio JBR.

observe: Phone installation, pairing, actual drafts and offline retry still require device validation. Desktop/mobile main apps do not consume this inbox; no WS/ack or memory changes.


## Proactive history and inline display (2026-09-11)

current: talk_owner stamps the trigger write envelope; autonomy is conversational. The existing capture/slow pipeline records assistant-only history and trigger-aware memory with existing provenance. No candidate signal is represented as a user message. New trigger event-log blocks have timestamps and the reader handles assistant-only entries and canonical turn_id. The canonical ledger keeps inline display markup separately from sanitized memory text. /chat-log/{date} adds optional assistant_display_text by scope and turn ID; desktop replays it through the existing inline renderer with plain-text fallback. No new store, scope, notification or ack policy.

Validation: 48 related regressions plus 3 focused persistence/reload tests passed; desktop TypeScript and production build passed. observe: native desktop restart/phone rendering has not been tested; mobile optional styled history consumption remains roadmap. Historical stripped styles and previously unrecorded proactive messages cannot be reconstructed.


## Life records v1 backend (2026-09-11)

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. See backend docs/modules/companion/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.


## IME reception visibility (2026-09-11)

current: Navigation explicitly labels IME. The admin-only inbox includes device-filtered, pagination-independent draft/test counts and latest draft update time; no new storage. Existing local non-test drafts confirm reception. Browser cache-cleared verification used real assets and synthetic API data.

roadmap: Character consumption remains disabled/unimplemented. Use short-lived, source-attributed summaries, exclude test and companion-chat duplicates, preserve uncertainty; never equate draft text with sent messages or stable user facts. See docs/modules/companion/ime-ingest.md. Physical phone offline retry remains observe.

### 生活记录真实图片识别与手机校正冲突（2026-09-11）

`open`：真机两张图片已通过 /life-records/sync 落库并返回回执，observability 显示两次识别 failed / ValidationError；一次不提交结果的 recognize 诊断又返回 JSONDecodeError。当前只有异常类型，未能定位具体字段，不能断言模型配置就绪等于识别可用。建议独立提取 schema、未知值/用户校正锁隔离校验和结构化输出解析，记录无输入内容的校验字段路径，修复后用原管理面 retry 验收。

另一次同记录本机修改与识别推进的 revision 冲突，手机保留操作，但目前只提供采用电脑版本，缺保留本机修改的合并入口。手机改为每轮连续补传降低等待窗口，不替代正确的冲突处理。后端总开关已按用户授权开启，其他设置不变；没有改后端识别实现或自动丢弃冲突。见 three-repo-interface-catalog 同日条目。


## Character thinking voice (2026-09-11)

current: Composed first-person voice guidance, stable daily registers, three variants per existing mood; admin toggle and read-only effective preview. See docs/modules/companion/thinking-voice.md.

observe: Native summaries are provider-controlled. Two live synthetic chat calls returned text but no reasoning, so native voice compliance is not verified. No historical rewrite; restarting/reloading the backend is required. Mobile reasoning UI remains roadmap. 77 targeted tests and cache-cleared admin browser verification passed.


## 用户称谓接线补充（2026-09-11）

current：复用 GET/PATCH `/users/{user_id}/pronoun`（admin），默认“她”，允许“她 / 他 / 祂 / TA / 它”；管理面「个人设置 → 用户称谓」编辑，保存后下一次组装生效。GET 返回有效称谓，原始配置可经 `/users/{user_id}/facts` 观测。Reality 身份约定、事实边界、长期观察、日记/历史/重点事实框架使用所选称谓；显示名及多人 speaker 归属保留。引用、角色卡、历史正文不做全文替换。未新增配置源、存储或网络调用。

桌面使用现有 openAdminPanel 管理面桥，手机 `/mobile/chat` 继承后端组装；无新 WS/IPC/ack/TTL/锁或通知协议。手机原生称谓编辑及 Dream 专项称谓统一为 roadmap；真实模型文风、双端真机体验为 observe。

thinking 原生提示标题改为【你们约定的思维链thinking输出方式*特调】，保留原有文风正文与执行闸门。

## Tool display receipts (2026-09-12, partial)
Owner reality execute_structured emits tool_activity with event_id, chain_id, char_id,
source=reality, origin=chat|autonomy, tool_name, status and ts. No tool args/results, ack,
TTS, turn_sink delivery or proactive budget effects. Existing dispatcher gates remain authoritative.
Terminal display_activity metadata reuses the bounded 30-row action_trace store; existing
/observability/tool-traces reads it. /chat-log/dates and /chat-log/{date} expose recent receipts
under memory.read, replacing a matching action_trace echo by event_id. Older echoes are narration.
Desktop defaults chat.toolActivityVisible=true; the switch is display-only. Backend action_trace
settings continue to control persistence. No mobile poll/ack/relay contract changes.
Validation: 57 backend regressions, 7 client regressions, build and Edge IPC fixture passed.
open: native Tauri/restarted backend integration after the 2026-09-21 observer
rebinding (chat/QQ attach `push_tool_status` at emit time; autonomy NOW overlay
now forwards when desktop WS is connected). A half-open desktop WS used to
block the shared asyncio loop; desktop send is now 0.5s-bounded and closes
the stalled socket. Restart the running `main.py` to load that timeout.
roadmap: mobile tool chain UI and full unbounded
historical tool receipts. Client evidence: docs/tool-activity-2026-09-12.md in the desktop repository.

## Autonomy XML compatibility and cadence (2026-09-12, partial)
Autonomy opts into existing XML tool encoding in chat_turn; ordinary native-only callers keep
strict FC semantics. Parsed tools remain bounded by the exposed names; private prose never sends.
Existing run.events now retain safe evaluation_error/error_type metadata. No new store or scope.
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 96 evaluations/day,
global proactive gap 45 minutes; daily talk cap 16 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
On-demand screenshots now have desktop and Android implementations; local opt-in and native validation are still required. See docs/modules/companion/screen-observation-2026-09-12.md.

## 按需截图三端接入（2026-09-12，partial）

详见仓库 `docs/modules/companion/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。

## 生活记录描述优先修复（2026-09-12）

current：旧严格 JSON/整记录校验已移除；饮食/购物车视觉描述、账单独立 OCR，可读内容落 recognition_description，备注与用户校正优先。管理面可逐条重试；相关 34 项后端和 16 项手机回归通过，浏览器清缓存检查通过。
observe：真实 OCR 配置与手机新包端到端尚未验证；open：原手机冲突只能采用服务端版本，保留本机修改合并入口尚缺；桌面原生列表与原图下载仍 roadmap。历史两条 ValidationError 与一条 JSONDecodeError 的记录修复结果需按实际重试确认，不能只凭测试宣称恢复。

## 管理面样式定稿实施（2026-09-12）

灰绿状态色、中性按钮、分隔线设置区、复杂表单折叠及 JSON 填表已接入；观测与工具页复用现有 state.read 全局状态表。原保存 API、客户端管理面 bridge 和手机消费路径不变。
current / open / roadmap / observe 与验证证据见 [admin-design-implementation.md](admin-design-implementation.md)。
roadmap：逐请求的视觉、权限、队列、发送、ack/TTL 尚未合并入十类全局状态表，不能据此宣称端到端链路全部可观测。observe：原生容器与真实服务未联调。
# 聊天工具分类发现：实机验证（2026-09-13，observe）

Path C 已改为分类入口 → 具体 schema → 原执行器，保留权限、MCP、确认及两次近期
schema 兼容修复。实现与定向回归见 [tool-discovery.md](tool-discovery.md)。
真实模型网关及 QQ/原生桌面/手机的端到端体验仍需运行环境验证；尤其关注发现增加的
模型往返延迟，以及大 MCP 分类加载后的上下文容量。当前不截断大分类 schema。

## 工单 250.4 夜间自主截屏设备验收（observe）

后端夜间无合格活动时隐藏 observe_user_screen、移除自主截屏提示并在执行前复查已实现；
冻时间回归覆盖无设备、任一端活动、30/300 秒阈值、unavailable 与白天恢复。
桌面/手机既有本地授权和 poll/result 链仅作静态核对，真实双设备、锁屏与后台存活验收
仍为 observe/open；不据此宣称设备实测通过。无新增客户端设置或协议。

## 工单 253.3 聊天产物验收（current / observe）

三个产物工具及 owner-turn → turn sink → desktop/mobile payload 已接入；下载 chat scope，观测 state.read。HTML 预览为 sandbox iframe，响应与 srcdoc 内置 CSP 禁止脚本和联网。桌面 live 卡片实现，手机 UI 与历史卡片重放为 roadmap。后端相关回归 103 通过；两条既有全站 i18n 测试因 IME/生活记录裸文案失败，非产物页。桌面定向 5 项、build、cargo check 通过。隔离管理面硬刷新后 HTML 预览可见且测试脚本未执行；下载 HTTP 内容/鉴权通过，内置浏览器点击无报错但下载事件未返回，文件保存与原生 Tauri 实测为 observe。

253.4 observe：路径提示与授权根读取完成；真实用户文件未用于测试。全后端读取及英文/数字遮罩尚未启用，等待用户在与原方案冲突的补充意见中选择范围。

- Brief 253.5 observe：喝酒模拟状态与现有 perform 映射已完成，真实桌面姿态表现待设备回归；不代表现实酒精测量。

- Brief 253.6 observe：命名 STT、语调层与三端语音凭据已接入；真实麦克风、QQ amr/silk 服务兼容和语调准确率未验收。普通 STT 缺少 tone 字段时只给 unclear。旧本地 Whisper 超时后推理线程可能继续至结束，清理随线程完成；详细边界见 [audio-perception.md](audio-perception.md)。

# 工单 265 验收缺口：视频电话摄像头主动观察

`observe_video_call_camera` 的新帧 poll/result、定时 autonomy signal、关闭撤销及 `video_call` 独立图像路由已有定向测试和桌面构建验证。真实 Windows 摄像头、本地视觉模型响应、静默时角色主动决策/通知、关闭与换角色并发尚未联合实测；状态为 `observe`，不能把构建或 mock 测试视为设备验收。

# 工单 M2 遗留：聊天产物历史卡片

`open`：后端已持久化 artifacts 元数据并由 `GET /chat-log/{date}` 返回，手机刷新历史后卡片仍在；桌面端历史回放（`ChatPanel.tsx` chat-log 初始化/loadMore）尚未读取 entry 的 `artifacts`，桌面刷新后卡片仍会消失（live 路径正常）。手机原生 pending 队列（后台收信）也尚未携带 artifacts，回前台刷新历史后出现。

<!-- qzone-272-observe -->
QQ 空间 272 B（observe）：独立 Docker 桥登录网络探针、只读说说与管理面隔离浏览器交互已通过；真实发帖/评论/点赞/删除及真实模型 self 提醒执行未实测。当前长运行后端仍需首次正常重启加载新增模块，设置本身后续热生效。详见 [qzone-integration.md](qzone-integration.md) 和 [272 工单](../cc-tasks/272-qzone-and-reminder-target.md)。

<!-- qzone-273-observe -->
QQ 空间 273（observe）：事件进入 autonomy、首次基线/去重/关闭撤销及独立互动授权有定向回归。真实新说说/回复到真实模型决策及真实评论投递尚未联合验收；有界轮询不覆盖历史帖、非关注作者帖子中的回复或空间接口未返回的评论。首次运行仍需正常重启后端加载代码，详见 [273 工单](../cc-tasks/273-qzone-autonomy-events.md)。
<!-- minecraft-274-acceptance -->
### Minecraft Activity 首版验收边界（274，observe）

Docker 身体与后端隔离会话已实现；fake-body/协议与生命周期测试不能代替真实游戏。
独立 Bot 账号尚未就位，Microsoft 正版认证、皮肤与长期跟随/战斗验收待完成。
npm audit 报告上游 uuid 缓冲区边界问题传播为 8 个 moderate 依赖告警，当前上游无完整修复组合；
未强制覆盖主版本以破坏认证兼容。部署仅本机桥与受控测试服，后续跟踪上游修复。
Minecraft 不回流主记忆；复杂采矿与长期规划仍 roadmap。

Minecraft275（observe）：陪伴/保护/白名单小屋、共享快模型路由已实现并完成fixture/浏览器与真实模型验证。快层实测一次冷请求触达3秒上限；慢或冷预设可能取消，固定本地行为与停止仍可用。真实游戏持续移动/保护/建造仍按用户安排not-run，正式常驻后端需正常重启加载。

## Jev 与 QQ 多用户边界（276，2026-10-08）

- current / observe：263 A 已实现原生 systemone 出口与 sensor、emotion/affection、Minecraft 六选一决策合同。旧 Jev 预设误走 Chat Completions 的 404 已定位并改为原生协议；隔离真实合成 choice 返回成功（437ms）。兼容映射和显式文本兜底已通过管理面夹具浏览器验收。IME 两段判断/文案已实现（263 B）；Path A probe、scenario_reconcile、letter_eval、invariants_relation 已实现（263 C/D）；E 合成对照已完成：Jev 中文情绪样本出现10秒超时，Minecraft原生/文本合成动作均触达3秒预算，不支持默认切换或宣称稳定快层；生产路由未自动切换，真实业务校准和常驻后端正常重启仍待完成。
- roadmap：QQ 群上下文仅 group_id、共享角色与模型；旧群链在隔离分流前会触碰 owner 活跃/DND/梦境守卫。其他用户私聊使用 reality 主链，仍有共享角色状态、工具与面向 UI 的 tool_status 推送面；普通 QQ 回复正文经 fanout=[] 直发 QQ，尚无完整访客合同。276 默认关闭两入口且早期拒绝；重新开放前应定义角色/群/用户 scope、工具权限与广播接收者。

## 聊天工具主动性与既有文件目标识别（2026-10-08，open）

280 长文档 current / observe：上传初始3000字改为明确范围及全文引用，文档工具最多6000字连续分页，不再被通用2000字裁剪造成漏读；目录、概要、提供进度及DOCX表格已实现。真实模型全文理解/概要质量和三端真实上传仍待验收；旧上传已缺失内容无法凭空补回，旧 DOC、Word脚注/文本框/图片不属于当前提取范围。既有 context-continuity 3项屏幕文案断言失败，未修改版同样复现，本单不改该旁支。见 [document-reading.md](document-reading.md)。

本地会话核查确认：用户希望续写角色此前交付的文件，模型却读取用户长消息，纠正后仍以“记得原文”等角色台词解释而未立即核对文件。后续实际 list_artifacts/read_artifact/update_artifact 成功，不代表早先每轮权限和 schema 必然相同。279 已增强主动完成受托任务、纠正后重定目标及文件归属引导，补齐 self/artifacts；真实模型会话效果仍为 observe，不能用提示回归宣称行为已解决。见 [278 核查](../cc-tasks/278-log-noise-and-tool-initiative-audit.md)、[279 工单](../cc-tasks/279-tool-initiative-and-file-routing.md)。

## 282 Windows HTTP accept 恢复验收

WinError64关闭listener的问题已增加生命周期局部适配，Windows真实TCP故障注入后下一连接成功；生产进程重启及手机收发验收为 observe。相关测试 test_desktop_chat_keeps_desktop_provenance 旧断言未包含既有trusted_user_text参数，当前为 open 测试更新项，本单未改desktop入口。详见 [runtime-lifecycle.md](runtime-lifecycle.md)。


## 工单284交付验收边界（2026-10-11，observe）

current：Reality真实对话统一canonical历史，结构化活动按引用查询，独立交互界面保留；随机ambient/成长等级与强制情绪链已退役。observe：真实设备/模型、桌面3D/Pet/Live2D/视频与手机真机尚未验收；生产服务未由本单重启。现有sensor协议无独立设备身份，设备切换隔离不能据夹具宣称完成。状态revision CAS限单后端进程；活动原文查询返回有界但扫描成本随存量增长。未进行历史私有数据导入或删除。

QQ 回复隔离/空间节流 observe：fixture 和隔离管理面检查不证明真实 QQ/空间投递或账号安全。节流为进程内状态，重启清空；桥内部 fallback/保活及其他消费者不受后端限频控制。空间评论每位作者每轮最多两帖轮换，窗口外事件可能遗漏。

QQ 相关旧 fixture observe：fast-path 四项、tool-reply 一项及 R6C F7 一项只替换 config_loader 而未替换已导入 qq_admission 的配置引用，特定收集顺序下入口被拒；旧贴纸调度 fixture 仍模拟退役的 detect_emotion，缺少显式 expression_signal。七项在未修改 HEAD 主入口/原 Pipeline 上复现，QQ 回复隔离单独回归与实际表达信号贴纸回归通过。

## 情绪引擎实机与模型验收（2026-10-25，observe）

已实现：有来源的混合情绪、确定性衰减、认知重评、独立表达、后台评价、热开关及敏感度分层观测；旧单标签检测器已删除。当前评价发生在发送后，影响后续回合，不能把同轮生成称作受本轮评价驱动。真实模型的因果质量、人格差异及长期盲评，桌面原生切角/动作恢复、手机设备联调仍待验收；GLB/Live2D细粒度新素材及混合声线不在本次交付。详见 [affective-engine.md](affective-engine.md)。

## 294 生图真实服务/设备验收（observe，2026-11-09）
生图配置和两端图片展示/保存链路已接通；真实图像API尚未联调（不预设当前文本Key有生图权限）。桌面原生Tauri窗口和Android真机系统保存器未验收；目前证据为相关回归、真实Chromium隔离页面/组件、Rust检查和Dev APK构建。继续验收：填入Images服务后测试，再在桌面/手机实际接收、放大和保存。

## 295 管理面登录和刷新（fixed / observe，2026-11-09）
已修复登录状态竞态、无鉴权超时、语言查询阻塞、非401错误分类与夜间首屏闪烁；通过Chromium隔离延迟/失败/刷新验证。原18080入口冷启动实测DOM约18.17秒，新增静态压缩与版本缓存后需云端同入口复测。现有用户Edge读取被Computer Use工具中止（无法可靠判断URL），未把隔离浏览器等同用户现有浏览器状态。

## 296 生图交互与日记断行（fixed / observe）
管理面曾仅在卡片底部给出状态、目录仅填隐藏datalist，测试依赖原生confirm，容易表现为点击无反馈。新增行内进度/禁用状态、显式模型选择、超时和实际测试模型提示，并在实际服务页面验证。角色生图需要media分类，已有部署的显式Path C分类列表可能仍不包含新类目；由管理配置授权补入。
日记感受层的词中硬换行来自原始模型输出。修复生成/只读展示，不修改旧私有原文。高级生图模型未执行付费验收，用户明确要求仅低成本模型测试；真实高级画面质量继续observe。

### 296 Venice余额依赖（open）
真实图像请求返回HTTP402（USD/Diem余额不足），目录和密钥验证正常。已在页面测试结果展示明确原因并保留模型配置；充值前不向角色开放此连接，角色默认使用Runware FLUX.2 Pro。高级模型未做付费生成验收；实际UI验证使用低成本模型，不能将其算成高级模型成功。

## 300 分布式推理设备验收（observe）

已验证公网 LLM/Embedding、本机 VLM 和隔离 HTTP 的 Whisper、GPT-SoVITS。仍需用不同设备验证 VPS 到私网 VLM/STT/TTS 的往返、离线恢复、两组角色声线和客户端播放。节点目录、共享 GPU 调度与管理面综合节点状态依赖这项验收。见 [调用矩阵](distributed-inference.md)。

DIST-08 补充：VPS 与 Windows 已通过隔离 STT 和 GPT-SoVITS 真实 HTTP 验证，节点停机、超时、取消与恢复均有记录。生产语音 Preset、真实桌面摄像头到角色回复、物理链路重连、独立双 GPU 实测和 v3 超分仍为 `observe`。见 [两台设备验证](distributed-inference.md#两台设备验证)。

## 301 Windows Computer Use（observe）

真实记事本在 168 DPI 完成观察、全选、输入、保存、停止和拒绝重放。设备协议覆盖五步模拟执行、错设备/nonce、重复回执、迟到观察、断线、切角和撤销。管理面浏览器已硬刷新验证视觉路由与开关，桌面浏览器以 Tauri IPC 测试替身验证授权、暂停、恢复和停止。

私网视觉连接能查询模型列表，视觉定位在 18 秒预算内超时，未执行输入。真实视觉定位、远程部署与桌面客户端及模型端到端、Edge 原生滚动与点击、多屏、锁屏及执行器崩溃恢复仍待验收。

## 302 CU-05 云端视觉实机验收（observe）

- 智谱 GLM-4.6V-FlashX 的真实 Chat Completions 使用三档合成图标界面 JPEG（800×480、1000×600、1200×720，模拟 100% / 125% / 150% 缩放）验证。首轮 3/6 次打满 100 输出 token 且结构不完整。提高到 384 后复测 6/6 坐标落在目标内，p50 2.42 秒、p95 3.22 秒（最近秩）。实际返回 590–1215 输入、90–102 输出 token，按输入 ¥0.15、输出 ¥1.50 / 百万 token 估算约 ¥0.00023–0.00033/次。[智谱模型与价格入口](https://docs.bigmodel.cn/cn/guide/models/vlm/glm-4.6v)
- 隔离主后端用真实聊天发起并查询任务。原文字连接返回 HTTP 402，隔离替代连接可发起任务，规划返回 `planner_failed`。替换为测试规划步骤和模拟桌面回执后，真实代理在 800×600 夹具的三个独立步骤中返回一次命中（3.16 秒）和两次 `vision_invalid_response`。正式桌面遇到该错误会结束当前任务。扫描隔离运行的 20 份日志和状态文件，未发现截图 base64、云端 Key 或冻结定位描述。
- 设备、会话、租约、回放、取消和错误分类由隔离 HTTP/供应商替身测试覆盖。真实私网定位在 14.95 秒内命中 420×300 合成目标，真实记事本通过 168 DPI 下的观察、输入、保存、停止和拒绝重放。原生 Edge 组合验收在前台窗口检查时中止，真实 UIA 点击、云端图标点击和故障恢复仍待现场验证。

## 303 持续桌面工作会话（observe）

隔离协议回归覆盖父会话续轮、改令、重复回执、取消、断线、切角、进程租约失效和失败预算。真实 Windows、真实文本模型、云端视觉与桌面状态界面的组合验收见工单 303 的 AGENT-04/05，等待实测。

AGENT-02 使用真实文本模型及模拟桌面回执，在隔离主人聊天中分别跑通单模型和双模型。两次均在聊天已回复、会话仍运行时继续，两个只读子任务回执后明确完成。单模型 DeepSeek V4.1 Flash 耗时 31.06 秒，三次意图规划合计 2,263 Token，两次 Worker 合计 1,160 Token。双模型使用 DeepSeek V4.1 Flash 和 Gemini 2.5 Flash，耗时 30.72 秒，三次意图规划合计 2,114 Token，两次 Worker 上报 1,021 总 Token。每组一个样本，使用两张公开角色卡和同一模拟观察任务，真实 Windows 操作及成功率仍为 `observe`。当前默认文本路由首轮请求返回 HTTP 402，测试在隔离进程使用替代 Preset。

AGENT-05 主线的记事本样本在真实 Windows、原生 Tauri、隔离后端及真实文本模型上完成。聊天使用 DeepSeek V4.1 Flash，意图及 Worker 使用 Gemini 2.5 Flash。聊天 16.69 秒回复接单，30.82 秒终态 `completed`。四个设备步骤为观察、全选、输入及保存，磁盘文件字节回读符合目标。六次会话规划请求共上报 6,930 总 Token，本例没有视觉请求。复测前修复了输出预算耗尽、短暂后端阻塞触发设备掉线、确认的全选操作反复执行三项问题。旧请求的模拟重放和取消继续由协议回归覆盖。原生运行也验证了一次通过当前设备授权发出的取消，后续无输入，未保存测试文件保持原内容。

Edge 云端视觉仍为 `observe`。独立窗口启动被执行环境策略拦截，Windows Computer Use 因无法可靠识别 Edge 当前 URL 停止，未取得真实点击或视觉定位请求。真实跨聊天改令、物理 Esc、第二块显示器及带真实模型的故障恢复仍待实测。按工单顺序，主动小创作尚未进入施工。

AGENT-06C 通过协议回归验证父会话的活动和弱态提示，以及关闭设备租约后拒绝迟到动作回执。物理 Esc、单屏 125%/150% DPI、混合缩放双屏、窗口切换和锁屏/解锁的组合实测为 `observe`。

AGENT-06D 已有当前修订、动作回执及后置帧绑定的云端核验契约。真实百炼、Edge 纯图标、Canvas 和新版记事本完整链路为 `observe`。测试命令与实际证据见 [AGENT-06 验收记录](agent-06-acceptance.md)。
## 工单 305 · 桌面回合真实设备验收

observe：文字与附件的回执隔离、断线取消、协议分块和副作用防重已覆盖自动回归。真实 Windows 桌面与 VPS 之间的断网重连，以及真实外部 Gmail 写操作的未知结果，仍需设备验收。

### 315 手机后台提醒延迟（observe）

缺少连接真机和带时钟校准的真实后台样本。后端与 Android 已提供时间链，待用前台、后台亮屏、息屏与 Doze 场景复现并核对各段时延。系统推送迁移及 ROM/功耗验收待实测。

### 313–314 环境感知验收（observe）

Windows 摄像头自动曝光、屏幕反光、混合音源和锁屏的真实结果待核验。Android 照度、姿态、使用访问、撤权和进程恢复待连接设备验证。无独立桌面摄像头环境会话；手机声音与当日使用统计仍开放。

### 317 Android FCM (observe)

No connected phone or Firebase project configuration was available for the real delivery matrix. Doze, screen-off, carrier network changes, device rotation and power behavior require the procedure in [317 device feasibility](fcm-device-feasibility.md). A valid FCM sender response is recorded separately from Android notification posting.

## 313 设备原子扫描与实机验收（open / observe）

Windows 原子扫描仍与本机授权设置串行，逐扫描项合作式取消未完成；扫描硬上限一秒，后端撤权/取消后拒绝回执，正文不暴露。no-change 证明和显式复合必要目标清单尚未实现，以上保持原工单 P0 遗留。Python 3.10/3.12 定向各 192 项及兼容回归各 46 项通过；真实 Tauri→HTTP→模型联调、macOS、三仓固定 SHA CI 尚未验收。管理面翻译已更新缓存版本，但浏览器实测未完成（Pencil desktop transport 未连接）。文件协议与部署顺序见 `device-file-agent-contract.md`，证据及后续范围见 [313 交付报告](agent-capabilities-313-delivery.md)。

## memeval 生产目录快照并发竞态（313 验证发现，open）

`tests/memeval/conftest.py::_production_data_entries` 在 `rglob` 遍历后才过滤共享 `data/test_sandbox`，其他 xdist worker 清理子目录时，Windows Python 3.10 可在 fixture setup 抛 `FileNotFoundError`。最终实现 `ae1105b` 的3.10全量为8390 passed / 1 error；失败用例 `ms-05-episodic-plus-profile-natural` 隔离重跑1 passed。3.12同轮8391 passed。后续应在遍历前排除测试命名空间并保持生产新增文件断言，不以吞掉生产目录错误或放宽污染检测修复。本单未修改该测试设施。


## AR-01 管理面浏览器脚本验收缺口（325，328 closed）

模块化前后均复现两项既有失败：`admin_ui_versions_browser.cjs` 在首次新旧版切换
加载聚合子模块时触发“零 API 请求”断言；`admin_ui_business_browser.cjs` 在 tools
字段/保存按钮间距断言失败。328 已确认前者是合法只读初始化，改为严格禁止配置
写入并以故障注入验证；后者测量了已移至隐藏来源页的零矩形，改为导航至真实
拥有者并要求可见后保留原间距阈值。两份脚本已完整通过，67 页宽窄屏无溢出。
隔离 Chromium 证据见 [AR-03](refactors/ar03-admin-components.md)；生产服务与设备
端到端仍不在本次静态/合成 API 验收范围。

## 工单331 附件识别边界（observe）

多格式附件已完成本地HTTP/资料库、桌面浏览器和手机回归验证；真实安装版、手机文件提供器和真实模型尚未验收。PDF扫描页、文档内图片/图表/版面与视频不自动识别，需另发图片；旧DOC/XLS/PPT需转换。详见 [331工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/331-multiformat-chat-attachments.md)。
