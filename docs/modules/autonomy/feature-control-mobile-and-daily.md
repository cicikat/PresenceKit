<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/feature-control-surface.md` 第 1–219 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/feature-control-surface.md`。类别：现行真相（autonomy 模块包） -->

## 第一轮：手机环境主动行为（current / observe）

R4只读观测：「系统状态/主动活动记录」新增投递回执，展示运行/机会/消息关联、关键落盘、
各通道结果及脱敏reason_code。`GET /observability/autonomy-deliveries`（state.read）最多100条。
mobile ACK表示持久收件；desktop正文无ACK，accepted不能当收到或已读。中断尝试在重启后
显示outcome_unknown，保留去重，永不自动重发。无新运营开关或客户端设置。

Autonomy 设置页「手机环境触发主动行为」独立于手机上传和系统 Usage Access；
默认 enabled=false，light/motion/usage 分项默认 true。关闭恢复原行为。
管理面 PATCH /admin/autonomy/config 的 phone_ambient，手机 GET/PATCH
/sensor/ambient/policy 使用同凭据 Reality session。手机读需 state.read+chat，
写需 persona+sensor.write+chat；管理面写需 admin。保存为角色 scoped 原子配置，
返回 configured/effective/reason_codes，观测 /observability/phone-ambient（state.read）。
effective 表示授权及可用事实，不保证开口；仍经去抖、冷却、Autonomy 和 talk gate。
真实设备/生产端到端待验收。完整合同见 three-repo-interface-catalog.md。

## 330 自动记账

第一轮 Gemini 原生文本：模型预设显式选择 gemini_generate_content/provider_kind=gemini，
创建、编辑、JSON 导入、目录、测试与保存沿原管理面入口。force_stream 同时支持此协议。
配置热重载只影响新回合，原协议默认不变。`/llm-params` 新增
frequency_penalty_supported；原生 Gemini 为 false，管理页不发送该不支持参数。

第一轮记忆恢复观测：`GET /observability/memory-task-outbox`（state.read）只返回状态计数、
最早积压时间、容量1000与重试上限3；恢复仅作用于幂等记忆任务，不增加运营开关。

第一轮主动投递观测：`GET /observability/autonomy-deliveries`（state.read）返回当前
owner/char 的最多100条无正文回执。claimed、attempted、accepted、failed 与
outcome_unknown 分开；accepted 仅代表通道接口接受，acknowledgement_available=false。
不新增配置开关，不自动重投已占用的关联 ID。

「功能开关总览 → 功能总开关 → 自动记账」与服务配置的详细卡片共用 `finance_ingest.enabled`，支持搜索、热切换和已生效提示；细分设置指向「消息分发与客户端设置」中的原卡片。只切换总开关不会改变独立的角色读取授权或手机系统权限。

服务配置的自动记账卡片控制 `finance_ingest.enabled` 与 `character_readable`，默认均关闭。GET/PUT `/settings/finance` 为 admin-only 热更新，返回 effective 与默认关闭的配置；关闭停止同步及角色读取，保留既有账本。`GET /observability/finance`（state.read）提供无正文计数。手机收集开关独立且按 origin+owner 隔离，不能替代后端 enabled；桌面无新原生消费者。数据、权限、错误/恢复合同见 [finance-ingest.md](../companion/finance-ingest.md)。

## 329 事实时效与读取可靠性

无新增运营开关或客户端设置。动态事实沿用 profile 与既有 prompt 层预算；
`GET /memory/{user_id}/temporal-facts?char_id=...`（`memory.read`）只读返回来源 ID、
时间、状态与裁决原因，不含正文。生活记录读取沿用原总开关及 character_readable，
权限关闭明确失败，不变成“没有记录”。详见 [329 交付](refactors/329-memory-temporality-and-read-reliability.md)。

## 工单56 失败流正文与历史显示（2026-11-15）

无新控制项、默认值或权限。缓冲模型调用失败时，桌面可保留去除思考/工具协议后的已收到正文；执行与回执仍为 failed，不进入成功记忆或工具执行。沿用现有模型路由、调用观测及 stream 消息，历史过滤不改变结构化关联键。[交付与 open 边界](../conversation/chat-recovery-stream-56.md)。

## 本地文件 Agent（318）

314：桌面预览复用 `device_file_agent.enabled`、桌面启用/暂停及具体文件工作区授权；无限制 grant 不用于浏览器预览。安装 Windows sidecar 后才广告 browser 能力，无第二套开关或视觉连接。视觉沿用管理面 screen 主备路由；无路由明确 vision_unavailable。管理面「感知与电脑操作」增加只读截图刷新/复核，元数据和私有 JPEG 复用 state.read 观测；600 秒 TTL、撤权失效、不持久化。手机不执行此能力，无新增手机设置。真实完整应用联合验收仍 observe，详见 [314 交付](../../archive/agent-runtime/browser-workbench-314-delivery.md)。

工单 313：新增独立 `device_file_list_dir/stat/find_name/search_text/read` 只读入口，复用现有总闸、桌面授权、Task Manager 和观测。复合任务可固定 inspect/search/read/edit/create 意图；只读证据可零写入完成，编辑仍要求保存 ACK 与 hash 校验。queued/running/paused 返回 accepted，普通审计保持 pending。观测增加安全意图、完成原因和证据计数。无新运营开关、scope 或客户端设置；桌面必须广告原子操作能力，旧客户端明确拒绝。真实设备链仍 pending physical verification；协议与限制见 `device-file-agent-contract.md`。

工单 312：本地文件工具仅在 owner 私聊的工具循环暴露，自主调用仍拒绝。状态查询明确区分请求完成与任务 queued/running/paused/failed/succeeded/outcome_unknown；失败、暂停和未决写入不再显示工具成功。编辑没有写入回执不能完成。既有只读观测和 status 增加脱敏阶段/计数/时间/校验错误字段；不新增开关，不改桌面授权或传输协议。web_search 异常返回明确失败，成功零结果独立为 empty，复用既有审计及工具活动展示。

`device_file_agent.enabled` 默认 false，在管理面「感知与电脑操作」热切换。有效状态为关闭、等待已授权设备或已连接。关闭停止下发命令，普通聊天继续可用。桌面「偏好 → 通用 → 本地文件 Agent」控制设备启用、暂停、文件或目录访问及写权限。桌面的「无限制访问本地文件」默认关闭，开启后可访问本机磁盘上的受支持文本，需另行勾选写入权限。任务元数据从私有 `GET /observability/device-file-agent` 查看。

## 手机前台实时连接 R2（mobile43）

`mobile_realtime.enabled` 默认 true；管理面「消息分发与客户端设置」提供独立开关，GET/PUT `/settings/clients` 的 mobile_realtime 返回 enabled/effective/mode/default（admin），热更新。关闭即回到 HTTP，不停用手机通道、不删除队列/历史；client_channels.mobile 总开关优先。当前 mode 固定 final_only；手机只读 GET `/mobile/realtime` 发现能力，无本地提权开关。state.read 观测 `/observability/mobile-realtime`，连接/失败/补收及无正文的本机延迟样本；reply_apply_ms 不等于屏幕首字。详见 [R2合同](../channels/mobile-realtime-r2.md)，真机仍 observe。

工单 288 C3：现实世界书/提示词启用组合按角色保存在 active_prompt_assets.by_character；旧全局组合仅属于其 active_character，切换新角色从空组合开始。条目管理文件改到角色 authored 目录，API CRUD/import/export 支持 char_id 并在 await 前冻结。共享模块文件是安装级素材目录，只有用户为角色显式选择的模块可注入；条目文件不跨角色回退。历史共享条目可用迁移脚本 --artifact lorebook/jailbreak_entries 显式归属，默认 dry-run 并保留原件。单角色管理清单补条目文件与资产绑定。

工单 288 A2：自主工具继承普通工具权限，未配置自主覆盖时默认开放；显式关闭仍有效。旧危险/确认标记不再拦截执行。新 MCP 默认不要求本地分类白名单（用户可主动收窄），工具无需风险说明或确认。手机自动化与设备动作已去除起手/敏感页面确认；设备系统权限、连接、取消和执行预算保持有效。

工单 288 C：用户事实与第三人称称谓改为 uid+char_id；记忆读写、固化/抢救、prompt、用户/记忆管理接口均传入角色。旧 global_facts 字段只是兼容名称，不再共享内容。关系称呼与 extra_prompt 保存到角色 user_relations.yaml；平台黑名单和连接配置保持安装级。traits 使用 {traits: [...]} 中性 schema，单角色数据管理新增定义编辑和所有权清单。非默认角色不再回退到默认 traits 或 author notes；缺失时为空。历史共享事实不自动认领，离线迁移脚本显式指定 uid/char-id，默认 dry-run，保留原件且不覆盖目标。

288 B：冻结（Intiface 工具、支出意向、玩具自主生长、Garden 论坛唤醒）与实验（记忆事件候选边、shadow recall）设置集中到「排错与管理 → 冻结or实验性功能」，普通功能页和工具列表过滤这些设置；读取失败不伪装为关闭。分类由功能/工具 API 提供，不改变运行授权或自动开启冻结实现。

# 工单 288 权限更新

292-B：远程陪玩复用coplay.enabled、游戏名单与screen_observation开关，不增加部署总闸。GET `/coplay/state.collection` 提供实际来源、在线/新鲜度、图像/元数据授权和阻断原因；管理面陪玩页增加只读刷新。电脑sensor关闭则无游戏元数据，按需截图许可关闭则无游戏图像。配置/Token/角色变化与disarm使旧租约失效；部署模式remote_server不再读取后端OS。本机部署行为保持；真实设备验收observe。

292-F：公共首次配置修复工具字段被误嵌到小红书/资料库之下的问题，clone 与 Release 共用模板。tool loop 默认开启，分类为 info/desktop/memory/mcp；普通工具授权与文件读取工具可用，外部文件仍需独立授权；显式禁用与冻结硬件保持有效。桌面/手机通道及需额外配置的外部服务默认关闭，管理面开启对应客户端后才接受其收发；空 Embedding 连接只走关键词召回，表情包默认关闭。沿用现有设置接口，不覆盖已有安装，不新增运行开关或客户端协议。

角色工具默认全开，不再设 safe/danger 模式，不要求执行风险说明或二次确认。用户可在管理面手动调整工具及角色权限；首次配置与连接检查提供提示。`/system/meta-mode` 已删除，消费端不得再依赖该接口。鉴权、来源、参数、角色范围和实际依赖检查仍适用。

# 功能控制面事实清单（最后核对：2026-09-28 模型出站网络自适应）

2026-11-04：Reality 回复格式允许单句/单段与零强调，熟悉短语可自然重复。`anti_collapse` 沿用管理面既有总开关；长回复提示改为按当前内容决定是否收短，无硬字数上限；`recent_n_short` 仅兼容读取，不再因连续短回复要求扩写。工具执行成功闸、事实来源边界与发送副本段落兜底保持原合同，无新设置、权限或跨端协议字段。作者注释仍是各角色自有资产，空 notes 池即无轮换注入，不影响其他角色。私有角色卡及 self 习惯调整不进入发行默认资产。桌面/手机共用后端生成，无需新增客户端设置；真实长对话的自然度仍需体验验证。

284 P3：自主兴趣播种/练习/评分等级/技巧成长/MCP等级解锁已删除；practice 开关与成长观测路由/页面不再提供。MCP仍经服务器启用、工具暴露、角色授权与 origin；安全模式和风险确认已由工单288删除。旧 practice_session 队列项跳过且在 runtime-signals 记录 retired_practice_skipped，不再调用模型。历史作品文件不清理，可按既有文件阅读权限访问。

284 P2：随机活动池/定时切换/随机旁白删除，无重新开启模拟的开关；presence.growth_activity_prob 停止消费并从示例删除。真实活动启动与权限不变，/activity/current 为空是正常状态。

## 新版管理面板页面归属（2026-10-11）

2026-10-18 起首次访问默认新版；顶栏「界面」可切换新旧版，已有选择继续由浏览器 localStorage 保留。此偏好不写后端配置，不影响桌面与手机。

本轮：角色行为新增资料读取（小红书与天气）、身体信号（HDS）、通话互动（主动插话）与 IME 接收。服务配置总览移入客户端设置。吃食与收藏记录移入记忆索引，只读，无用户记录写入接口。功能总览移除其他细分与模型工具预设卡片。有效调度字段以逐项说明并入自主管理能力；总闸还影响维护与扫描，不是自主发言开关。日记注入独立开关无运行时消费者，已移除；任务保留并受调度总闸控制。

2026-10-11：新增「排错与管理 → 删除相关」，admin 权限，预览后可恢复地删除角色卡及默认勾选的专属数据。无新配置开关。共享数据保留，使用中或被引用的角色阻断；详见 [character-cleanup.md](../companion/character-cleanup.md)。素材列表按分类降级，单类错误不阻断其余素材显示。

新版「多模态模型路由」集中角色绑定与形象、文本模型、VLM/OCR、STT（远程连接与本地运行）、TTS（声音与试听）和记忆搜索模型六个可收起大模块。单角色模型方案、语音预设、表情包池、Live2D/3D 形象与 TTS 参数继续共用角色选择，保留全局默认声音入口。全局连接和用途仍使用原有接口。

「自主活动安排」集中 scheduler 的例行来源开关、发言间隔与每日预算，不包含 HDS 接收设置（已迁入角色行为）。scheduler 产生候选、自主活动评估机会；每日评估上限与每日发言上限保留各自含义和保存接口。「主动消息与定时提醒」归入「系统状态」大模块，保留触发器状态和发言账本。旧手动触发、手表事件测试、旧手表状态及其前端轮询退役，不改变生产 HDS API。

新版「角色行为」包含浏览器任务权限、看屏幕与操作电脑、表情包与回复表现、陪玩游戏识别、Minecraft 共玩、共同听歌播放器、邮件连接、日记数据来源、用户资料与纪念日。每部分使用可收起的大卡片，内部保留独立设置组与保存操作；旧页面链接在新版指向合并页。工具页移除文件只读访问展示及两张总说明卡。

新版「首次配置与连接检查」加入原代理页面的内容；客户端设置中的手机中继表单保留原位。「高级运行配置与实验」归入「功能与行为」。「数据管理」集中现实资产启用与头像、关系与重要事实、素材与数据管理及角色记忆档案，四个模块独立收起。启用角色与素材页面退役，剩余指路删除。聊天记录、聊天产物文件、聊天媒体引用三个管理页及专用脚本退役；后端日志、产物与媒体接口继续供客户端和工具使用。

新版「系统状态」分运行状态、资源完整性、主动消息与定时提醒、角色当前能力、主动活动记录与故障诊断六个大模块。「Prompt 检视」分现实与梦境两个模块。「记忆索引」分搜索索引、印象来源、记忆摘要、事件证据、查找记忆、工具执行记录与服务调用任务记录七个模块。「观测总览」分别框起梦境状态与梦境会话记录，另有共同听歌、情绪与花园、用户隐性状态和酒意（虚构状态）模块。角色状态总览及提醒与任务触发条件页面退役；系统诊断仍读取后端触发目录接口。

本次只调整管理面归属，配置字段、默认值、scope、API 和桌面/手机协议不变。旧版保持配置布局，已退役测试卡片、工具说明卡、三个聊天观测页、启用角色与素材、角色状态总览及提醒与任务触发条件在两个版本均删除。

## 饮食清单（F4）

F7 无新增配置开关：角色工具选择1..10轮，固定3项/6000字/24小时上限；现有 context-continuity 观测包含驻留元数据。见 [tool-result-pins.md](../tools/tool-result-pins.md)。

工具页增加收藏小本本的只读检索/详情（memory.read）及用户笔记更正、删除（admin）；无新开关，见 [quote-notebook.md](../companion/quote-notebook.md)。

工具页 `food_memory.enabled` 默认开启，`GET/PUT /settings/food-memory` 热更新并返回 effective state；关闭恢复原偏好投影。模型路由页提供 `food_extract`，使用标准 fallback，20秒调用、SDK零重试。清单观测、用户原话更正和失败重试在工具页；scope 与数据边界见 [food-memory.md](../companion/food-memory.md)。桌面/手机无新增设置。

## 个人微信（2026-10-07，268）

`wechat.enabled=false`、`proactive_enabled=false` 默认关闭；关闭通道即停止微信收发。
`transport=openclaw_weixin`（270 腾讯官方模块独立桥接）、`base_url`、`account_id`、`owner_sender_id` 的管理面入口是
「高级运行配置与实验 → 个人微信」，`GET/PUT /settings/wechat`（admin）。所有可见配置
校验后热更新；开关总览也提供 wechat.enabled。凭据来自进程环境
`WECHAT_TRANSPORT_TOKEN`（本机桥接 Bearer 密钥，不是微信 bot token），管理面仅返回 credential_configured，不读写明文密钥。
有效状态与配置开关分开，缺绑定/未启动/连接中/在线均有状态；
`GET /observability/wechat`（state.read）只读返回计数、连接、队列深度与稳定错误码。
后端启动拥有 supervisor，独立于 standalone/QQ；桌面和手机没有新增设置或协议。
微信 reference profile 和真收发验收边界见 [wechat-reference-transport.md](../channels/wechat-reference-transport.md)。

## 模型出站网络自适应（2026-09-28，current）

`proxy.model_connection_mode` 默认 `follow_global`，兼容旧配置：全局代理开则模型走
`proxy.http`，关则直连。可选 `auto` / `direct` / `proxy`。`auto` 每次模型请求解析目标
DNS：`198.18.0.0/15` Fake-IP 或解析失败时用已配置 HTTP 代理，其余直连；DNS 变化不需
重启。`auto`/`proxy` 保存时要求有效 `proxy.http`。`GET/PUT /proxy` 读写该字段，保存后
热重载文本模型与视觉客户端。新版管理面「首次配置与连接检查 → 代理与手机连接」提供下拉与说明（旧版仍在代理页）；系统状态摘要只读展示
当前模式，编辑入口仍在该页。手机聊天继续复用后端模型连接，桌面/手机无新设置。真实模型
网络与手机端验收 observe。静态版本 `v1-call-presence-1`。其他出站工具仍用各自代理
策略。

## 通话内主动性放宽 `video_call_presence`（2026-09-30，默认关闭）

DIST-08：管理面模型路由可编辑 `inference_gpu_limits`，默认空对象，显式清空即恢复默认调度。`GET/PUT /inference-gpu-limits`（admin）显示生效组和占用，活跃时拒绝修改。只影响主后端的 VLM、命名 STT 和 TTS 出站准入。详见 [GPU 并发组](../agent-runtime/distributed-inference.md#gpu-并发组)。

工单 300 DIST-02：模型路由的视觉连接可填写 `camera_private_endpoint`。管理员必须确认加密私网并填入与该连接 `base_url` 完全匹配的私网 IP URL；清空即撤销。默认摄像头仍只用本机 HTTP。`GET /image-presets` 和 `GET /video-call/state` 分别展示两个摄像头用途的授权类型、配置与短时故障状态。保存后热更新。详见 [分布式推理](../agent-runtime/distributed-inference.md#dist-02-摄像头私网连接)。

配置块 `video_call_presence`：`enabled`（默认 `false`）、`max_talks_per_call`（1–10，默认 3）、
`min_gap_seconds`（30–3600，默认 180）、`silence_seconds`（5–120，默认 30；全局规则是 120）、
`camera_signal_interval_seconds`（15–600，默认 60，与原常量相同）。管理面「自主活动安排」页有卡片，
`GET/PUT /video-call/presence`（`admin` scope，含本进程发言计数与被拦下的闸分布，同样并入
`/observability/video-call` 的 `presence` 字段）。桌面/手机无新设置。

生效条件：开关开、摄像头会话存活、且 job 带 `video_call_camera` 信号。此时只放宽三件事：
`camera_silent` 准入的静默窗口与循环内"用户又说话了"取消窗口（两处同一判据）、相机来源的最小评估
间隔（取全局值与 `min_gap_seconds` 的较小者）、全局发言间隔与每日上限改为**每通电话**上限 + 间隔
（计数放在摄像头会话里，挂断即恢复，下一通从 0 开始）。不放宽：免打扰、梦境守卫、连续未回应硬停、
熔断、`record_send` 记账（豁免的是"能不能发"，不是"要不要记"）。

与开关无关的修复：`policy.admission()` 里 `latest` 原取所有 source 的 `last_evaluated_at` 最大值，
interval / topic_followup 每 tick 刷新它，相机信号总被判 `duplicate`；现在**只有相机 job**（
`allow_camera_silence`）按 `video_call_camera` 自己的时钟判定，其余 source（ime、desktop_wake 等）语义不变。
同文件还修了一个既有崩溃：函数内的 `import time` 使 `time` 成为局部变量，`camera_silent` 那一行在
CHATTING 状态下 `UnboundLocalError`，即通话中用户一说话相机 job 就在准入处崩掉。

## 本地 STT 运行参数 `stt_local`（2026-09-30，backend current；工单 H 增加 sherpa-onnx 引擎）

配置块 `stt_local`：`engine`（`faster_whisper` | `sherpa_onnx`，**默认 `faster_whisper`**，不改变现有部署）、
`timeout_seconds`（5–120，默认 20，两个引擎共用），以及按引擎分组的参数：

* faster-whisper 组（保持原有扁平键）：`model_size`（tiny/base/small/medium/large-v3，默认 `small`）、
  `device`（auto/cpu/cuda，默认 `auto`）、`compute_type`（int8/int8_float16/float16/float32，默认 `int8`）、
  `beam_size`（1–10，默认 5）。
* sherpa-onnx 组（子块 `sherpa_onnx`）：`model`（目前一个：`zipformer-bilingual-zh-en-2023-02-20`）、
  `decoding_method`（`modified_beam_search` 默认 | `greedy_search`；热词只在束搜索下生效）、`num_threads`（1–16，默认 2）、
  `max_active_paths`（1–16，默认 4）、`hotwords_score`（0–10，默认 1.5）、`endpoint_silence_seconds`（0.3–5，默认 0.8，
  句间停顿切分）、`repeat_collapse_min_run`（3–20，默认 4：连续相同字 ≥N 折成 2 个）、`download_base`（模型下载源，默认
  HuggingFace，可填镜像；下载始终按 SHA-256 校验）。

只严格校验**当前引擎**那一组；另一组按有效值保留、无效值退回默认，所以来回切换不丢参数。实例身份（`_key`）含引擎，
切换必重建。远程 OpenAI 兼容连接仍在 `stt_presets`，两处不重叠；**配置里存在 `stt_presets` 块时 `POST /transcribe`
远程优先**，此时这里选的本地引擎不会被用到（管理面页会提示）。
生效方式：下一次 `/transcribe` 发现配置与已加载实例不一致即重建，新模型加载并跑通后才替换，
失败时保留旧实例；手写无效值退回默认。**选了 sherpa-onnx 而缺包/缺模型/校验失败/自检失败时明确报错，绝不回落到 Whisper。**
`auto` 回落 CPU 与原因可在 `core.stt_local.snapshot()`
看到。观测：`/observability/api-calls`（`state.read`；`provider=sherpa_onnx|faster_whisper`，`model` 含模型 id）。
模型权重不进 git：显式下载到 `get_paths().stt_model_dir()`（`data/cache/stt_models/<model>/`，约 200 MB），
`POST /settings/local-runtime/stt/sherpa/download`（`admin`，后台线程，进度见 `GET /settings/local-runtime` 的 `sherpa.download`）。

新版「多模态模型路由 → STT」包含本地运行设置（旧版 `local-model-runtime`，`admin` scope）：
`GET /settings/local-runtime`（configured / effective / 回落原因 / 最近一次切换结果）、
`GET /settings/local-runtime/hardware`（只读探测，不加载模型，缺运行库时给出下一步）、
`PUT /settings/local-runtime/stt`（先热切换，成功后才写 `config.yaml`；失败返回 409，
`saved:false` 并带仍在使用的实例，配置与旧实例都不动）。每个选项旁标注内存/速度/精度代价。
桌面与手机无新设置。

## 每日互动预算加倍（2026-09-21，current）

`scheduler.max_daily_proactive` 默认 16；`PUT /scheduler/config` 可写 1–64，管理面调度器页可改。
自主评估默认 `daily_evaluation_budget` 96（API 上限仍 100）。屏幕观察本身没有独立日计数，
卡点是评估预算与主动发言账本。热加载后当日剩余额度立即按新上限计算。桌面/手机无新设置。

## 音频分析与共同听歌（2026-09-21，A–G current）

工单 260 四路默认关闭开关，配置根 `audio_music`：`speech_analysis`、
`music_analysis`、`music_control`、`music_autonomy`。STT 已配置不等于声学分析可用。
管理面功能开关总览热读写这四路；`GET /settings/feature-flags` 同时返回 desired 与
effective（语音分析还看 STT effective 与 numpy）。B 提供 `core/audio_analysis.py`
（PCM WAV + numpy）；缺 numpy 或解码失败时分析 `unavailable`/`failed`，不挡现有转写。
C：`speech_analysis` 开启后接入凭据与 `3.8_audio_impression`；关闭时仍只注入 253.6 tone。
D：`core/listening_store.py` 维护曲库/session/history/stats/角色注释；
`GET /observability/listening`（state.read，无标题/注释/正文，含开关 effective 与
adapter 元数据）与 `GET /listening/history`、`GET /listening/notes`（memory.read）。
`music_analysis` 关闭或音频非 backend_readable 时分析保持 unavailable。
E：`music_control` 默认关；开启后 `core/player_adapter.py` 接受命令，真实事件由管理面
HTMLAudioElement 宿主经 `/player/*`（admin，状态只读走 state.read）写入账本。断连策略
`local_may_continue_unsynced`。
F：六项听歌工具挂在 `music_control`；`music_autonomy` 关闭时不入队 `music_playback`。
G：管理面观测页 `observe-listening` 只读展示账本/播放器/开关；静态版本
`v1-260-admin-surface-1`。隔离管理面 Playwright 证明真实 HTMLAudioElement 出声并暂停
同页 TTS peer。
设置写 admin；转写凭据仍 chat；正式桌面 transport 仍预留 ws.desktop，本轮不扩展
v0.1 desktop action。桌面/手机无新设置。旧 `play_netease` / 媒体键不是本控制面。
精确单位、状态机、计数口径和宿主盘点见 [audio-perception.md](../companion/audio-perception.md)。

