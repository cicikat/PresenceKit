# 已知问题与技术债（现行活文档）

> 本页只记**未解决**条目：条目解决后从本页移除（历史留痕在归档全文里）。
> 历史全量流水（1195 行，含已完成条目与全部背景）见 `docs/archive/system/known-issues.md`，只读、不再更新。
> 本页于 2026-12-02（文档重构收尾批，Q6 拍板）从归档全文中摘出明确未解决的条目建立：摘入条目正文逐字自归档全文，明确标已完成 / fixed / 已修复 / 已退役的条目未摘入（清单见当批报告）；状态含糊的按未解决摘入。
> 体检注记：2026-12-02 体检，126 条中销账 17（明细见体检口径），现存 109 条；「验不了」4 条保留并在条内注明所缺信息。

## PK-24 历史话题（observe，需单独验收）

本地已阻断四类伪任务及无来源摘录。线上两实例尚未审计/清理，范围与条数须先核准；工单见 [PK-24](../cc-tasks/20261213-24-thread-anchor.md)。脚本仅处理派生线程文件，不动聊天、事件、承诺或提醒。去重依据同一来源或规范化正文；独立摘要的同义改写仍可能共存。未用真实角色评估口吻。

另行核实，不在本次变更范围：mid_term 分段排序与第三人称摘要；5_profile 旧事实时效；历史中的拟工具文本是否会被模仿；affective_state 是否持续影响口吻。未读取真实历史或据此推断任何角色状态。

## 首发额度接管与聊天上游拒绝（2026-11-22，open / observe）

结构化额度拒绝的同轮接管和冷却期错误回执已修复并上线。后端运行时隔离验证通过，打包桌面与生产新后端的真实联验待完成。近期线上聊天 500 另有上游 403、400 与 5xx，尚待确认上游 400 的请求或适配原因。单独复测的中转站目录可读而生成返回 403，未证实具体拒绝原因。详见 首发额度接管。

## 记忆恢复与多端收件回执（observe）

手机纯图片及识图失败的回复已覆盖本地上传、历史与原图读取。生产节点和手机、桌面同时在线时的回显仍待验证。工具长时间运行时，手机和桌面的等待可能先到期。后续设计见 [工具后台执行与回信](../cc-tasks/20261225-chat-tool-continuation.md)。

第一轮 R3/R4（observe）：capture、单轮摘要、身份整合已有持久补偿，
vector补缺、反思恢复、摘要下游重放、日志半条恢复及manifest已有合成定向证据；
真实模型与生产故障恢复仍observe，见第一轮故障矩阵。
主动消息已记录每通道结果并接入手机既有持久收件ACK；桌面正文无收件ACK，
accepted不能视为客户端收到，手机ACK也不表示用户已读。真实设备/生产端到端仍observe。
详见 第一轮交付，不得据局部回归宣称联合交付完成。

## 工具后空收尾与主模型延迟（326，2026-11-16，observe）

08:32工具步骤成功后，额外tool-free收尾产生空正文，后端08:32:56返回502且回执failed，无canonical；并非昨晚的多工具封包异常。已修复空收尾丢弃同轮已有自然回答：候选重新经过完成声明及工具元数据守卫，不重跑工具，两份正文均空仍失败。已随325模块拆分部署；隔离真实pipeline/dispatcher、真实模型单/双工具及来源隔离验证通过。08:59自然消息后端completed、133字符；该轮主模型90秒超时后备用约8秒成功，延迟仍observe，未调整模型配置。原生展示及工具后空收尾的自然用户验收仍待观测。管理面VPS实际新资源/受影响页面加载已验证；完整登录刷新脚本在隧道guide恢复超时，尚未完成该项验收。详见[326交付历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/326-empty-tool-closing-and-vps-delivery.md)。

## 管理面板 200ms 预算（2026-11-15，open / observe）

DOM 增量投影、脚本并行下载、本机中文字体与 C 安全 YAML 已部署指定实例。已测本地常速切页约 28–117ms，隔离配置 POST 约 83–111ms；冷启动与压力冷切页仍可超过 200ms。服务器内部约 3ms，但实际管理隧道首字节约 0.88–1.54 秒，DERP 往返约 304–330ms。公网直连试验失败，代理设置已恢复；认证后全部页面和真实外部操作未验收，不能宣称全局达标。证据、部署边界及既有失败见 [管理面板延迟验收](admin-latency.md)。

角色行为的共享表单首次导航被清空及悬挂请求兜底已修复并部署；进入顺序、局部重试和草稿回归通过。已登录现场点击复测仍待窗口恢复，见 [角色行为分区恢复](admin-behavior-recovery.md)。

## 工单323/56 桌面发送与流响应（2026-11-15，partial / open）

已确认线上六次桌面502为 gemini-ol / gemini-4-carbon 流结束后非法 choice，另一次500为配置重载关闭在途连接。工单56修复桌面流可见后忽略错误、失败回执删除正文及未回复历史尾注泄漏；缓冲失败正文可安全投递但仍为 failed。工单324确认20:21、20:22及20:44同类失败；20:44出错步骤缓存正文0字符、工具1个，同事件再次出现tool_calls包。单工具探针正常；进一步真实合成双工具探针捕获每工具单独finish_reason=tool_calls且重复index=0、独立工具ID，旧解析器在第二包复现同一格式错误。已部署逐工具封包适配、重复快照去重、失败正文保留及诊断；必须收齐空stop总结束包再释放工具，截断不执行。真实同/不同工具双调用及捕获合成SSE回放通过。历史失败原包缺失，原生设备及自然用户聊天恢复仍observe；热重载在途连接竞争仍open。见 [324工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/324-stream-tail-compatibility.md)、[323诊断历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/323-desktop-chat-failure-investigation.md) 与 [56交付](modules/conversation/chat-recovery-stream-56.md)。

## Browser + Visual Workbench 314（open / observe）

Windows packaged Chromium、Rust授权执行/保存回读/刷新/撤权进程树和合成HTTP→真实视觉路由分层验收已通过；完整Tauri窗口→远程HTTP→Chromium→VLM、物理断网/重启、修复后的VLM复评和Canvas专门视觉评价仍未完成。可信React/Vite源码预览只支持显式manifest和随包runtime，不执行Vite server、插件或任意npm依赖。桌面授权变更需等待在途native调用返回（响应超时20秒），非即时中断。视觉曾漏报低对比度，不能把模型结论视为穷尽缺陷。详见 314证据。

## 输入来源与只读任务加固验收（observe）

开发身份隔离、关键词候选和双端只读意图守卫已有合成 API/文件回归；真实 Windows
Tauri→HTTP 联调及真实模型自主查证质量尚未验收。旧事件 audit 无真人作者证据，不能由
assistant_loop 倒推真人委托。详见 交付与历史窗口证据。

## 本地文件 Agent 318（open）

322 的独立文件权限开关、任务接续和 Computer Use 选窗已覆盖本地代码及协议测试。角色经生产模型发起操作、Windows 切到实机目标窗口，以及打包客户端和物理紧急停止仍待验证。

Windows 原地 HTML 与回滚由 Rust 文件测试覆盖，真实角色发起、桌面选择器、物理断网回执及 macOS Apple Silicon/TCC 验收待完成。自动语法检查目前覆盖 JSON。构建与视觉检查报告 unknown。活跃任务内暂停与调整已接入；崩溃后继续原计划、由聊天拉起选择器及新建文件的撤回仍待补齐。

## 角色私有意图（311，observe）

隔离验收覆盖意图的来源、作用域、静默、工具回执和未知结果保护。真实模型的行动质量、费用变化、Android 连发期间的真实主动避让，以及另一套桌面共听实现与音乐账本的联动待验收。电脑控制继续服从既有主人实时入口和设备授权。

## Gmail OAuth 生产账号验收（303，open）

OrangeVPS 上的角色 Google 账号需要管理员本人授权。授权后需现场核对实际授予的 scope、真实收信/搜索/读取/发送及同线程回复、服务重启后的续期与新邮件去重，以及 SMTP 回归。部署与操作入口见 [Gmail OAuth](modules/integrations/gmail-oauth.md)。

## Reality 对话自然度（2026-11-04，observe）

已放松最低段数、逐条强调与强制换措辞，短回复不再按长度触发扩写，完整短应答不计重复起手；工具成功与事实来源闸保持。私有角色的作者注释轮换暂停，照料/查证/账本义务改为情境与证据驱动，已有记忆和账本正文保留。相关回归只验证提示与状态合同；真实模型在连续闲聊、分歧、澄清、离开与重逢中的自然度尚待用户体验，不能由源码断言或单轮回复代替。

## 手机 R2 现场验收与历史覆盖（mobile43，observe/open）

2026-10-26 句中断词/逗号拆泡（observe）：首轮词内单换行修复已部署，但遗漏标点旁和连续换行。用户明确普通回复只在`。`后拆；新规则统一合并其余正文换行，自动分段也移除问号/叹号/省略号候选，显式代码/列表结构保留。未标明逐行排版不能绕过此规则，需原样换行可关闭开关。原始生成、记忆及既有历史不回写；最新回归/发布状态与真实新生成验收边界见 [reply-boundaries.md](modules/conversation/reply-boundaries.md) 及 句号工单。

本地完成独立前台WS和HTTP历史恢复，固定 final_only，尚未部署。真实手机/代理、前后台、跨端联合及首字p50/p95未测，不宣称首token提速。上线前无展示投影的旧消息沿原历史降级；独立贴纸/behavior缺少父turn身份，仍依赖既有队列/inbox，不能保证清队列后的此类旧元数据恢复。正文/artifacts投影只在原持久证据仍有效时读取，失效资源保持不可用。详见 [R2验收边界](modules/channels/mobile-realtime-r2.md)。

## 手机可靠收件 R0/R1 本地实现（2026-10-24，mobile42）

current：后端19176cc已修ACK写盘失败传播、mobile镜像先入队；手机1ae32a9/f251c1e/4663d6c/06387c0已实现HTTP打开/总期限与接收取消、网络epoch、连续wait25/limit50补收、history并行、完整inbox先持久化再ACK、非删除peek与精确scope/id/seq确认、后台回源失败秒级退避。settings ABI为加法，legacy consume/seq/TTL/单消费者和desktop WS合同保留；没有新后端字段、运营开关或状态库。手机inbox复用既有pendingCount/pendingLimit观测，不引入第二份业务真值。

三面核对：后台client_channels与relay配置不变，管理面无新控件；桌面只读、不会被手机HTTP抢占；request_id/turn_id/msg_id/seq、auth、去重、ack、TTL、epoch与fallback按完整调用链回归。手机新增presence_mobile/network只传epoch、不改VPN策略；原生能力授权/动作边界未改。393项Flutter全量/零分析问题、后端52项与Android25项相关回归通过，设备/线上仍observe。R2独立mobile WS与流式、R3多设备游标、连接池和更细投递时延观测保持roadmap，不把接口或构建存在当作真机完成。实现细节：手机 docs/mobile/reliable-message-delivery.md；工单42/43。

## 手机可靠投递 R1b（2026-10-24）

current：ACK队列写盘False抛出明确异常，不返回ok=true；恢复后重试与重复ACK保持幂等。turn_sink先完成mobile持久镜像再按原相对顺序发送其他通道，保留独立fanout_failures，不再被前面网络/动作ACK拖延。seq、TTL、单消费者、字段和scope不变。52项相关回归通过（新测试先2失败/1通过，再全部通过）。observe：真实手机/线上部署未验收；其余网络恢复/本机交接仍由手机工单42施工。

## 手机聊天关联与排序（2026-10-07，工单 267）

F6 observe：desktop/mobile 引用稳定锚点及邻近消息工具已实现，真实设备/模型尚未验收。QQ 精确引用于2026-10-07由用户取消，保留普通消息/引用文本降级，不再列为待施工；旧日志无台账身份不可精确展开，不猜测作者与时间。

2026-10-07 工具多轮模型实测 observe：活跃角色完整工具schema请求成功，隔离模型已调用双方收藏和搜索；后续上游503 model_not_found，重复尝试仍失败。备用小模型的多工具流被 choices after completion 校验拒绝，需脱敏chunk证据再判断网关格式问题或协议兼容缺口。没有为此修改生产模型路由；工具驻留等真实多轮验收未跑完。

current：工具 receipt 关联真实 owner 回合；历史使用 ledger epoch，用户事件采用已有 EventContext ingress 时间；同作用域 grant 重绑保持 request 去重。observe：实际手机与真实工具调用；open：旧日志分钟级时间无法精确还原，trace/receipt 仍有界，后端重启后回执不持久。手机 native consume 崩溃窗口与 artifacts/sticker 完整 handoff 另列 mobile 工单 26，不将接口存在记为无损投递完成。

292-B `observe`：远程陪玩设备租约、Windows采集器、后端零OS回退、权限/TTL/去重及管理面状态已实现；尚未使用真实Windows游戏与云端后端完成联合采集、存档、锁屏/撤权、重连和完全退出验收。Steam库目录未配置时可识别RunningAppID，但无法证明游戏前台窗口归属，故不截图。旧桌面程序不会生成采集报告；不把离线/过期当作游戏退出。本地部署分支保留，未执行退役删除。见[合同](contracts/coplay-device-contract.md)。

工单291 `observe`：管理面语言已持久联动后端框架提示词，隔离浏览器与中英文相关回归通过；真实模型的英文策略遵从与全部功能组合的逐层prompt快照尚未实测。原始角色卡、世界、历史和工具证据保持原文，因此English模式不承诺最终消息全英文。范围见 [prompt-language.md](modules/prompt/prompt-language.md)。

292-D `observe`（2026-10-17）：陪玩及视觉辅助框架EN模板、工具失败提示已补齐，原始证据与视觉JSON/隐私/路由不变。空流式尾块问题已修复并部署，主动/梦境的真实模型合成工具调用、成功/失败识别、驻留ID/轮数及软退出JSON验证通过。聊天路由仍HTTP 402；完整角色聊天/心声/全部功能组合尚未验收。未变更生产模型路由或服务商账户。

292-E 审计：服务器最近100条主动run只有6次工具调用，均为跨次唤醒的屏幕观察，没有同轮重复。6份快照均含3条近期工具结果、pin提醒和result_id；说明有界结果确实进入prompt，不证明每次刷新均有必要，也不证明工具schema在快照中完整可见。未发现应加全局重复禁令的证据；实际pin创建/续轮/过期/撤权仍由隔离回归验证，不冒充生产中已发生。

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

> 验不了：缺生产 config.yaml 与 api_calls 台账快照。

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

> 验不了：缺生产 data/logs/dead_letter_queue/ 当前快照与回放记录。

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
`runtime-recovery-257.md`；自动化覆盖冷启动时序、会话重绑、
角色归属、历史/附件、生活记录、主动消息落盘、日记/花园/Dream 与失败气泡 `request_id`
复用。天气失败与模型超时已单独诊断，不并入架构回归。
`open`：桌面 session-scope 消费者、固定 SHA 三仓 matrix、真机冷启动/前后台/重连/后台/撤权、
手机 owner 共享 `seq`。
`observe`：天气实网（wttr.in / 环境代理）、记忆固化与主聊天超时 soak。
本轮测试通过不能写成其余功能全部正常。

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
范围见 [资料接续施工说明](modules/conversation/media-continuity-2026-09-13.md)。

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
- Scope and three-surface review: [model-presets.md](modules/agent-runtime/model-presets.md#preset-http-client-identification-2026-09-12).

## Prompt 统一审计（Brief 247–249，2026-09-11）

- current：248/249 已删除 Reality 全文代词替换、修复 mood/perception 槽位条件断链与 Path C 静态工具规则冲突，删除两处无生产消费者的代码及专用测试。相关回归见工单验收记录。
- open：现有 Prompt 检视包含 builder 与 thinking 追加，尚非 Path C 每一步完整请求观测。
- roadmap：Dream D1/D8 与心声独立视角校准；不能直接套用 Reality 文案。
- observe：真实模型文风 A/B、同名多角色及双端真机体验未验证；重复记忆/时间强化暂保留。
- 本轮沿用管理面 memory.read 观测与 admin 消融、桌面管理面桥接、手机 owner-chat；无新 REST/WS/IPC/权限/状态存储。证据与范围见 prompt-unification-audit.md。

## IME 活动理解与主动关心（2026-09-11）

current：IME 编辑事件与独立 `ime_judge` 活动判定已接入 scheduler → autonomy signal →
talk_owner → turn_sink；管理面功能总开关新增 `ime_awareness`（默认关闭），接收开关独立。
模型路由页可选 ime_judge；未配置依次回退 sensor_judge / intent / chat。
「记录与状态总览 · IME」展示 effective、阻塞原因、判定结果、编辑记录和 signal_id；
最终交付在现有自主性观测中按 opportunity signals 的 source=ime / signal_id 关联。
详见 [ime-ingest.md](modules/companion/ime-ingest.md)。这一条替代早期“未实现角色消费/仅存储”的状态说明。

observe：真实手机安装、不同应用删除反馈、断网后上传以及真实模型主动关心体验未实测。
本地自动化采用合成资料，不给真实角色发送测试消息。桌面/手机沿用普通主动消息展示与通知，
没有新增原生设置或 IME 原文读取权限。处理事务/聊天分类不充当忙碌抑制；正在处理本系统
对话的锁、DND、梦境和主动消息预算仍有效。周期为 scheduler 的约 60 秒扫描，非即时推送。


2026-12-12 拆分，前期跨模块待验收事项见[独立清单](modules/system/open-observations.md)。

## 生活记录描述优先修复（2026-09-12）

current：旧严格 JSON/整记录校验已移除；饮食/购物车视觉描述、账单独立 OCR，可读内容落 recognition_description，备注与用户校正优先。管理面可逐条重试；相关 34 项后端和 16 项手机回归通过，浏览器清缓存检查通过。
observe：真实 OCR 配置与手机新包端到端尚未验证；open：原手机冲突只能采用服务端版本，保留本机修改合并入口尚缺；桌面原生列表与原图下载仍 roadmap。历史两条 ValidationError 与一条 JSONDecodeError 的记录修复结果需按实际重试确认，不能只凭测试宣称恢复。

## 管理面样式定稿实施（2026-09-12）

灰绿状态色、中性按钮、分隔线设置区、复杂表单折叠及 JSON 填表已接入；观测与工具页复用现有 state.read 全局状态表。原保存 API、客户端管理面 bridge 和手机消费路径不变。
current / open / roadmap / observe 与验证证据见 [admin-design-implementation.md](admin-design-implementation.md)。
roadmap：逐请求的视觉、权限、队列、发送、ack/TTL 尚未合并入十类全局状态表，不能据此宣称端到端链路全部可观测。observe：原生容器与真实服务未联调。

# 聊天工具分类发现：实机验证（2026-09-13，observe）

Path C 已改为分类入口 → 具体 schema → 原执行器，保留权限、MCP、确认及两次近期
schema 兼容修复。实现与定向回归见 [tool-discovery.md](modules/tools/tool-discovery.md)。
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

- Brief 253.6 observe：命名 STT、语调层与三端语音凭据已接入；真实麦克风、QQ amr/silk 服务兼容和语调准确率未验收。普通 STT 缺少 tone 字段时只给 unclear。旧本地 Whisper 超时后推理线程可能继续至结束，清理随线程完成；详细边界见 [audio-perception.md](modules/companion/audio-perception.md)。

# 工单 265 验收缺口：视频电话摄像头主动观察

`observe_video_call_camera` 的新帧 poll/result、定时 autonomy signal、关闭撤销及 `video_call` 独立图像路由已有定向测试和桌面构建验证。真实 Windows 摄像头、本地视觉模型响应、静默时角色主动决策/通知、关闭与换角色并发尚未联合实测；状态为 `observe`，不能把构建或 mock 测试视为设备验收。

# 工单 M2 遗留：聊天产物历史卡片

`open`：后端已持久化 artifacts 元数据并由 `GET /chat-log/{date}` 返回，手机刷新历史后卡片仍在；桌面端历史回放（`ChatPanel.tsx` chat-log 初始化/loadMore）尚未读取 entry 的 `artifacts`，桌面刷新后卡片仍会消失（live 路径正常）。手机原生 pending 队列（后台收信）也尚未携带 artifacts，回前台刷新历史后出现。

<!-- qzone-272-observe -->
QQ 空间 272 B（observe）：独立 Docker 桥登录网络探针、只读说说与管理面隔离浏览器交互已通过；真实发帖/评论/点赞/删除及真实模型 self 提醒执行未实测。当前长运行后端仍需首次正常重启加载新增模块，设置本身后续热生效。详见 [qzone-integration.md](modules/integrations/qzone-integration.md) 和 272 工单（原链接已失效：工单文件不在仓内，2026-12-02 二期核）。

<!-- qzone-273-observe -->
QQ 空间 273（observe）：事件进入 autonomy、首次基线/去重/关闭撤销及独立互动授权有定向回归。真实新说说/回复到真实模型决策及真实评论投递尚未联合验收；有界轮询不覆盖历史帖、非关注作者帖子中的回复或空间接口未返回的评论。首次运行仍需正常重启后端加载代码，详见 273 工单（原链接已失效：工单文件不在仓内，2026-12-02 二期核）。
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

280 长文档 current / observe：上传初始3000字改为明确范围及全文引用，文档工具最多6000字连续分页，不再被通用2000字裁剪造成漏读；目录、概要、提供进度及DOCX表格已实现。真实模型全文理解/概要质量和三端真实上传仍待验收；旧上传已缺失内容无法凭空补回，旧 DOC、Word脚注/文本框/图片不属于当前提取范围。既有 context-continuity 3项屏幕文案断言失败，未修改版同样复现，本单不改该旁支。见 [document-reading.md](modules/agent-runtime/document-reading.md)。

本地会话核查确认：用户希望续写角色此前交付的文件，模型却读取用户长消息，纠正后仍以“记得原文”等角色台词解释而未立即核对文件。后续实际 list_artifacts/read_artifact/update_artifact 成功，不代表早先每轮权限和 schema 必然相同。279 已增强主动完成受托任务、纠正后重定目标及文件归属引导，补齐 self/artifacts；真实模型会话效果仍为 observe，不能用提示回归宣称行为已解决。见 278 核查（原链接已失效：工单文件不在仓内，2026-12-02 二期核）、279 工单（原链接已失效：工单文件不在仓内，2026-12-02 二期核）。

## 282 Windows HTTP accept 恢复验收

WinError64关闭listener的问题已增加生命周期局部适配，Windows真实TCP故障注入后下一连接成功；生产进程重启及手机收发验收为 observe。相关测试 test_desktop_chat_keeps_desktop_provenance 旧断言未包含既有trusted_user_text参数，当前为 open 测试更新项，本单未改desktop入口。详见 [runtime-lifecycle.md](modules/agent-runtime/runtime-lifecycle.md)。

## 工单284交付验收边界（2026-10-11，observe）

current：Reality真实对话统一canonical历史，结构化活动按引用查询，独立交互界面保留；随机ambient/成长等级与强制情绪链已退役。observe：真实设备/模型、桌面3D/Pet/Live2D/视频与手机真机尚未验收；生产服务未由本单重启。现有sensor协议无独立设备身份，设备切换隔离不能据夹具宣称完成。状态revision CAS限单后端进程；活动原文查询返回有界但扫描成本随存量增长。未进行历史私有数据导入或删除。

QQ 回复隔离/空间节流 observe：fixture 和隔离管理面检查不证明真实 QQ/空间投递或账号安全。节流为进程内状态，重启清空；桥内部 fallback/保活及其他消费者不受后端限频控制。空间评论每位作者每轮最多两帖轮换，窗口外事件可能遗漏。

QQ 相关旧 fixture observe：fast-path 四项、tool-reply 一项及 R6C F7 一项只替换 config_loader 而未替换已导入 qq_admission 的配置引用，特定收集顺序下入口被拒；旧贴纸调度 fixture 仍模拟退役的 detect_emotion，缺少显式 expression_signal。七项在未修改 HEAD 主入口/原 Pipeline 上复现，QQ 回复隔离单独回归与实际表达信号贴纸回归通过。

## 情绪引擎实机与模型验收（2026-10-25，observe）

已实现：有来源的混合情绪、确定性衰减、认知重评、独立表达、后台评价、热开关及敏感度分层观测；旧单标签检测器已删除。当前评价发生在发送后，影响后续回合，不能把同轮生成称作受本轮评价驱动。真实模型的因果质量、人格差异及长期盲评，桌面原生切角/动作恢复、手机设备联调仍待验收；GLB/Live2D细粒度新素材及混合声线不在本次交付。详见 [affective-engine.md](modules/companion/affective-engine.md)。

## 294 生图真实服务/设备验收（observe，2026-11-09）
生图配置和两端图片展示/保存链路已接通；真实图像API尚未联调（不预设当前文本Key有生图权限）。桌面原生Tauri窗口和Android真机系统保存器未验收；目前证据为相关回归、真实Chromium隔离页面/组件、Rust检查和Dev APK构建。继续验收：填入Images服务后测试，再在桌面/手机实际接收、放大和保存。

### 296 Venice余额依赖（open）
真实图像请求返回HTTP402（USD/Diem余额不足），目录和密钥验证正常。已在页面测试结果展示明确原因并保留模型配置；充值前不向角色开放此连接，角色默认使用Runware FLUX.2 Pro。高级模型未做付费生成验收；实际UI验证使用低成本模型，不能将其算成高级模型成功。

> 验不了：外部账户余额是否已充值，仓内无法证伪（缺 Venice 账户当前余额/充值状态）。

## 300 分布式推理设备验收（observe）

已验证公网 LLM/Embedding、本机 VLM 和隔离 HTTP 的 Whisper、GPT-SoVITS。仍需用不同设备验证 VPS 到私网 VLM/STT/TTS 的往返、离线恢复、两组角色声线和客户端播放。节点目录、共享 GPU 调度与管理面综合节点状态依赖这项验收。见 [调用矩阵](modules/agent-runtime/distributed-inference.md)。

DIST-08 补充：VPS 与 Windows 已通过隔离 STT 和 GPT-SoVITS 真实 HTTP 验证，节点停机、超时、取消与恢复均有记录。生产语音 Preset、真实桌面摄像头到角色回复、物理链路重连、独立双 GPU 实测和 v3 超分仍为 `observe`。见 [两台设备验证](modules/agent-runtime/distributed-inference.md#两台设备验证)。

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

AGENT-06D 已有当前修订、动作回执及后置帧绑定的云端核验契约。真实百炼、Edge 纯图标、Canvas 和新版记事本完整链路为 `observe`。测试命令与实际证据见 AGENT-06 验收记录。

## 工单 305 · 桌面回合真实设备验收

observe：文字与附件的回执隔离、断线取消、协议分块和副作用防重已覆盖自动回归。真实 Windows 桌面与 VPS 之间的断网重连，以及真实外部 Gmail 写操作的未知结果，仍需设备验收。

### 315 手机后台提醒延迟（observe）

缺少连接真机和带时钟校准的真实后台样本。后端与 Android 已提供时间链，待用前台、后台亮屏、息屏与 Doze 场景复现并核对各段时延。系统推送迁移及 ROM/功耗验收待实测。

### 313–314 环境感知验收（observe）

Windows 摄像头自动曝光、屏幕反光、混合音源和锁屏的真实结果待核验。Android 照度、姿态、使用访问、撤权和进程恢复待连接设备验证。无独立桌面摄像头环境会话；手机声音与当日使用统计仍开放。

### 317 Android FCM (observe)

No connected phone or Firebase project configuration was available for the real delivery matrix. Doze, screen-off, carrier network changes, device rotation and power behavior require the procedure in [317 device feasibility](modules/channels/fcm-device-feasibility.md). A valid FCM sender response is recorded separately from Android notification posting.

## 313 设备原子扫描与实机验收（open / observe）

Windows 原子扫描仍与本机授权设置串行，逐扫描项合作式取消未完成；扫描硬上限一秒，后端撤权/取消后拒绝回执，正文不暴露。no-change 证明和显式复合必要目标清单尚未实现，以上保持原工单 P0 遗留。Python 3.10/3.12 定向各 192 项及兼容回归各 46 项通过；真实 Tauri→HTTP→模型联调、macOS、三仓固定 SHA CI 尚未验收。管理面翻译已更新缓存版本，但浏览器实测未完成（Pencil desktop transport 未连接）。文件协议与部署顺序见 `device-file-agent-contract.md`，证据及后续范围见 313 交付报告。

## memeval 生产目录快照并发竞态（313 验证发现，open）

`tests/memeval/conftest.py::_production_data_entries` 在 `rglob` 遍历后才过滤共享 `data/test_sandbox`，其他 xdist worker 清理子目录时，Windows Python 3.10 可在 fixture setup 抛 `FileNotFoundError`。最终实现 `ae1105b` 的3.10全量为8390 passed / 1 error；失败用例 `ms-05-episodic-plus-profile-natural` 隔离重跑1 passed。3.12同轮8391 passed。后续应在遍历前排除测试命名空间并保持生产新增文件断言，不以吞掉生产目录错误或放宽污染检测修复。本单未修改该测试设施。

## 工单331 附件识别边界（observe）

多格式附件已完成本地HTTP/资料库、桌面浏览器和手机回归验证；真实安装版、手机文件提供器和真实模型尚未验收。PDF扫描页、文档内图片/图表/版面与视频不自动识别，需另发图片；旧DOC/XLS/PPT需转换。详见 [331工单历史](https://github.com/cicikat/PresenceKit/blob/a0596b25fd56c10386d1719145e53f0ed00a853a/cc-tasks/331-multiformat-chat-attachments.md)。

## fetch 时当前消息真实 message_id 不存在（2026-12-05，open / 待立项）

现象：消息的 event_id（即 message_id）在 capture_turn 落盘时才生成，而记忆召回的 fetch（prepare_turn）发生在此之前，因此 fetch 时拿不到当前消息的真实 message_id。ingress 侧的 ingress_event_id 是事件行上的独立溯源列，与 evidence 使用的 message_id 不是同一命名空间，不能冒充。

影响：Session Working Memory 的线程 evidence_refs 收不到本轮消息 ID，message_thread_index 只能靠引用解析与 open_thread 的既有证据建立；引用与旧线程恢复场景不受影响（它们使用的是已落盘消息的 ID）。

现状与后续：记忆 ABCD 工单批次 02 已给 fetch / apply_turn 增加可选的 current_message_id 透传参数，调用方真有已落盘 ID 时可直接补入。真解法（capture_turn 落盘后按 ingress_event_id 索引回填线程 evidence，或 ingress 侧预分配 event_id）会动 capture / ingress 契约，建议单独立项；不着急，状态为待立项。
