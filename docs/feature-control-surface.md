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

服务配置的自动记账卡片控制 `finance_ingest.enabled` 与 `character_readable`，默认均关闭。GET/PUT `/settings/finance` 为 admin-only 热更新，返回 effective 与默认关闭的配置；关闭停止同步及角色读取，保留既有账本。`GET /observability/finance`（state.read）提供无正文计数。手机收集开关独立且按 origin+owner 隔离，不能替代后端 enabled；桌面无新原生消费者。数据、权限、错误/恢复合同见 [finance-ingest.md](finance-ingest.md)。

## 329 事实时效与读取可靠性

无新增运营开关或客户端设置。动态事实沿用 profile 与既有 prompt 层预算；
`GET /memory/{user_id}/temporal-facts?char_id=...`（`memory.read`）只读返回来源 ID、
时间、状态与裁决原因，不含正文。生活记录读取沿用原总开关及 character_readable，
权限关闭明确失败，不变成“没有记录”。详见 [329 交付](refactors/329-memory-temporality-and-read-reliability.md)。

## 工单56 失败流正文与历史显示（2026-11-15）

无新控制项、默认值或权限。缓冲模型调用失败时，桌面可保留去除思考/工具协议后的已收到正文；执行与回执仍为 failed，不进入成功记忆或工具执行。沿用现有模型路由、调用观测及 stream 消息，历史过滤不改变结构化关联键。[交付与 open 边界](chat-recovery-stream-56.md)。

## 本地文件 Agent（318）

314：桌面预览复用 `device_file_agent.enabled`、桌面启用/暂停及具体文件工作区授权；无限制 grant 不用于浏览器预览。安装 Windows sidecar 后才广告 browser 能力，无第二套开关或视觉连接。视觉沿用管理面 screen 主备路由；无路由明确 vision_unavailable。管理面「感知与电脑操作」增加只读截图刷新/复核，元数据和私有 JPEG 复用 state.read 观测；600 秒 TTL、撤权失效、不持久化。手机不执行此能力，无新增手机设置。真实完整应用联合验收仍 observe，详见 [314 交付](browser-workbench-314-delivery.md)。

工单 313：新增独立 `device_file_list_dir/stat/find_name/search_text/read` 只读入口，复用现有总闸、桌面授权、Task Manager 和观测。复合任务可固定 inspect/search/read/edit/create 意图；只读证据可零写入完成，编辑仍要求保存 ACK 与 hash 校验。queued/running/paused 返回 accepted，普通审计保持 pending。观测增加安全意图、完成原因和证据计数。无新运营开关、scope 或客户端设置；桌面必须广告原子操作能力，旧客户端明确拒绝。真实设备链仍 pending physical verification；协议与限制见 `device-file-agent-contract.md`。

工单 312：本地文件工具仅在 owner 私聊的工具循环暴露，自主调用仍拒绝。状态查询明确区分请求完成与任务 queued/running/paused/failed/succeeded/outcome_unknown；失败、暂停和未决写入不再显示工具成功。编辑没有写入回执不能完成。既有只读观测和 status 增加脱敏阶段/计数/时间/校验错误字段；不新增开关，不改桌面授权或传输协议。web_search 异常返回明确失败，成功零结果独立为 empty，复用既有审计及工具活动展示。

`device_file_agent.enabled` 默认 false，在管理面「感知与电脑操作」热切换。有效状态为关闭、等待已授权设备或已连接。关闭停止下发命令，普通聊天继续可用。桌面「偏好 → 通用 → 本地文件 Agent」控制设备启用、暂停、文件或目录访问及写权限。桌面的「无限制访问本地文件」默认关闭，开启后可访问本机磁盘上的受支持文本，需另行勾选写入权限。任务元数据从私有 `GET /observability/device-file-agent` 查看。

## 手机前台实时连接 R2（mobile43）

`mobile_realtime.enabled` 默认 true；管理面「消息分发与客户端设置」提供独立开关，GET/PUT `/settings/clients` 的 mobile_realtime 返回 enabled/effective/mode/default（admin），热更新。关闭即回到 HTTP，不停用手机通道、不删除队列/历史；client_channels.mobile 总开关优先。当前 mode 固定 final_only；手机只读 GET `/mobile/realtime` 发现能力，无本地提权开关。state.read 观测 `/observability/mobile-realtime`，连接/失败/补收及无正文的本机延迟样本；reply_apply_ms 不等于屏幕首字。详见 [R2合同](mobile-realtime-r2.md)，真机仍 observe。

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

2026-10-11：新增「排错与管理 → 删除相关」，admin 权限，预览后可恢复地删除角色卡及默认勾选的专属数据。无新配置开关。共享数据保留，使用中或被引用的角色阻断；详见 [character-cleanup.md](character-cleanup.md)。素材列表按分类降级，单类错误不阻断其余素材显示。

新版「多模态模型路由」集中角色绑定与形象、文本模型、VLM/OCR、STT（远程连接与本地运行）、TTS（声音与试听）和记忆搜索模型六个可收起大模块。单角色模型方案、语音预设、表情包池、Live2D/3D 形象与 TTS 参数继续共用角色选择，保留全局默认声音入口。全局连接和用途仍使用原有接口。

「自主活动安排」集中 scheduler 的例行来源开关、发言间隔与每日预算，不包含 HDS 接收设置（已迁入角色行为）。scheduler 产生候选、自主活动评估机会；每日评估上限与每日发言上限保留各自含义和保存接口。「主动消息与定时提醒」归入「系统状态」大模块，保留触发器状态和发言账本。旧手动触发、手表事件测试、旧手表状态及其前端轮询退役，不改变生产 HDS API。

新版「角色行为」包含浏览器任务权限、看屏幕与操作电脑、表情包与回复表现、陪玩游戏识别、Minecraft 共玩、共同听歌播放器、邮件连接、日记数据来源、用户资料与纪念日。每部分使用可收起的大卡片，内部保留独立设置组与保存操作；旧页面链接在新版指向合并页。工具页移除文件只读访问展示及两张总说明卡。

新版「首次配置与连接检查」加入原代理页面的内容；客户端设置中的手机中继表单保留原位。「高级运行配置与实验」归入「功能与行为」。「数据管理」集中现实资产启用与头像、关系与重要事实、素材与数据管理及角色记忆档案，四个模块独立收起。启用角色与素材页面退役，剩余指路删除。聊天记录、聊天产物文件、聊天媒体引用三个管理页及专用脚本退役；后端日志、产物与媒体接口继续供客户端和工具使用。

新版「系统状态」分运行状态、资源完整性、主动消息与定时提醒、角色当前能力、主动活动记录与故障诊断六个大模块。「Prompt 检视」分现实与梦境两个模块。「记忆索引」分搜索索引、印象来源、记忆摘要、事件证据、查找记忆、工具执行记录与服务调用任务记录七个模块。「观测总览」分别框起梦境状态与梦境会话记录，另有共同听歌、情绪与花园、用户隐性状态和酒意（虚构状态）模块。角色状态总览及提醒与任务触发条件页面退役；系统诊断仍读取后端触发目录接口。

本次只调整管理面归属，配置字段、默认值、scope、API 和桌面/手机协议不变。旧版保持配置布局，已退役测试卡片、工具说明卡、三个聊天观测页、启用角色与素材、角色状态总览及提醒与任务触发条件在两个版本均删除。

## 饮食清单（F4）

F7 无新增配置开关：角色工具选择1..10轮，固定3项/6000字/24小时上限；现有 context-continuity 观测包含驻留元数据。见 [tool-result-pins.md](tool-result-pins.md)。

工具页增加收藏小本本的只读检索/详情（memory.read）及用户笔记更正、删除（admin）；无新开关，见 [quote-notebook.md](quote-notebook.md)。

工具页 `food_memory.enabled` 默认开启，`GET/PUT /settings/food-memory` 热更新并返回 effective state；关闭恢复原偏好投影。模型路由页提供 `food_extract`，使用标准 fallback，20秒调用、SDK零重试。清单观测、用户原话更正和失败重试在工具页；scope 与数据边界见 [food-memory.md](food-memory.md)。桌面/手机无新增设置。

## 个人微信（2026-10-07，268）

`wechat.enabled=false`、`proactive_enabled=false` 默认关闭；关闭通道即停止微信收发。
`transport=openclaw_weixin`（270 腾讯官方模块独立桥接）、`base_url`、`account_id`、`owner_sender_id` 的管理面入口是
「高级运行配置与实验 → 个人微信」，`GET/PUT /settings/wechat`（admin）。所有可见配置
校验后热更新；开关总览也提供 wechat.enabled。凭据来自进程环境
`WECHAT_TRANSPORT_TOKEN`（本机桥接 Bearer 密钥，不是微信 bot token），管理面仅返回 credential_configured，不读写明文密钥。
有效状态与配置开关分开，缺绑定/未启动/连接中/在线均有状态；
`GET /observability/wechat`（state.read）只读返回计数、连接、队列深度与稳定错误码。
后端启动拥有 supervisor，独立于 standalone/QQ；桌面和手机没有新增设置或协议。
微信 reference profile 和真收发验收边界见 [wechat-reference-transport.md](wechat-reference-transport.md)。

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

DIST-08：管理面模型路由可编辑 `inference_gpu_limits`，默认空对象，显式清空即恢复默认调度。`GET/PUT /inference-gpu-limits`（admin）显示生效组和占用，活跃时拒绝修改。只影响主后端的 VLM、命名 STT 和 TTS 出站准入。详见 [GPU 并发组](distributed-inference.md#gpu-并发组)。

工单 300 DIST-02：模型路由的视觉连接可填写 `camera_private_endpoint`。管理员必须确认加密私网并填入与该连接 `base_url` 完全匹配的私网 IP URL；清空即撤销。默认摄像头仍只用本机 HTTP。`GET /image-presets` 和 `GET /video-call/state` 分别展示两个摄像头用途的授权类型、配置与短时故障状态。保存后热更新。详见 [分布式推理](distributed-inference.md#dist-02-摄像头私网连接)。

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
精确单位、状态机、计数口径和宿主盘点见 [audio-perception.md](audio-perception.md)。

## 天气查询直连（2026-09-18）

`weather` 仍是已注册 info 工具，角色可读取当前天气。`tools.weather.use_proxy` 默认
`false`：请求直连 wttr.in，不继承全局 `proxy`。梯子环境下直连通常更稳；需要走代理时
在管理面「功能开关总览」打开天气工具后，到「工具」页勾选「天气请求走全局代理」。
`GET/PUT /settings/tools` 读写 `weather.use_proxy`，热更新，无新端点。桌面/手机无独立
天气设置。

> 本文是后端功能开关、effective state、权限和观测入口的权威文档。跨仓调用方只记录
> 自己的设置归属与接入差异，完整映射请查 [三仓文档总索引](three-repo-doc-index.md) 和
> [三仓接口总账](three-repo-interface-catalog.md)。

## 固定会话 scope（2026-09-17，backend current）

`GET /auth/whoami` 广告 `capabilities.session_scope=v1`；`POST /v1/sessions` 签发
24 小时进程内 grant。无独立开关，旧请求仍跟 live `active_character`。
`GET /observability/session-scope`（`state.read`）提供脱敏 effective state、TTL、计数和拒绝原因；
不得复用 deployment-capabilities。合同见 [session-scope-contract.md](session-scope-contract.md)。
Dream settings 归属为 per-character：`GET/PATCH /dream/settings` 读写当前角色树
`data/runtime/dreams/{char_id}/settings/{uid}.json`，不把 live active / default 目录
偶然位置当共享语义。旧 uid-only 文件仅冻结的历史默认角色可读。桌面/手机消费者仍走
既有 `/dream/settings`，无新设置 UI；真实联调仍 open。只读观测
`GET /observability/dream-settings`（`state.read`）返回 effective char、canonical 是否存在、
是否有资格读 legacy，不含正文。

## 聊天产物文件（2026-09-16）

Path C `artifacts` 类（`write_artifact` / `update_artifact` / `read_artifact` / `list_artifacts`）写出沙盒文本文件；不进 Path A 探针。没有独立客户端开关，暴露面由 `tool_exposure.path_c.categories` / 角色 `presence_ext.tool_categories_path_c` 决定。管理面产物观测页已退役；后端元数据接口仍为 state.read，下载/预览仍走 chat scope。桌面气泡消费 live payload，不新增设置。手机 UI 为 roadmap。

## 资料接续（2026-09-13）

生活记录角色可读沿用 enabled/character_readable；已就绪未读资料随下一次 owner 私聊/主动机会提供。
管理面服务配置卡增加有界待评估数量、结果保留窗口与“已读不等于回复”说明。
GET /settings/life-records 增加 continuity，独立 state.read 观测为 /observability/context-continuity。
主动工具 safe_summary 沿用 action_trace.enabled 控制，保留 24 小时/最多 12 条，prompt 最多 3 条。
未配置的四个资料回读工具在 autonomy 继承读取授权，显式禁用和角色权限优先；不新增客户端设置真值。
图片 cached/vision/ocr 是单次工具参数，不改全局模型配置。三端闭环与限制见 [施工记录](media-continuity-2026-09-13.md)。

## 管理面图像连接与全局所有者（2026-09-12）

图像连接列表与用途分配分开保存，手机视觉覆盖仍继承通用配置；未新增视觉配置真值。
admin POST /image-recognition/test/{general|ocr|phone} 用合成图片测试已保存连接，
既有 API 账本提供观测，测试不计入角色统计。全局所有者只在配置页编辑，调度页不再
重复提交身份或无消费的签名表单。详细 UI、浏览器与三面核对见 [admin-settings-visual-review.md](admin-settings-visual-review.md)。

## 角色按需截图（2026-09-12，partial）

管理面功能开关 `screen_observation.enabled` 默认关闭，实际可用还需 `visual_perception.enabled`、
视觉模型配置及活跃设备本地授权。功能开关页提供 effective state、设备/请求回执查询
（`GET /perception/screen/status`，state.read）。电脑视觉观察页与手机系统配置页分别有
独立「允许角色按需截图」UI，默认关闭，不等同于旧周期采样或屏幕文字分享。
全局开启时，自主工具 `observe_user_screen` 在未显式配置其策略时继承启用；显式禁用优先。
工具暴露、自我能力、冷却、Dream/对话锁和免打扰保持原有执行约束。
三端构建及定向回归完成，真实设备验收 open；详见 `screen-observation-2026-09-12.md`。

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


## API 思考存档（2026-09-09）

后端默认记录 API 返回的思考，保留期无限；这是存储行为，与控制模型是否生成思考的
`thinking.enabled` 独立，不新增开关。只读 `GET /observability/llm-reasoning` 与
`/{call_id}` 均为 admin-only，列表不含正文，详情按需读取。管理面板与双端展开 UI
为 roadmap，标准客户端 token 无权读取，不能把本地展示偏好当作存储开关。

现实资产启用（2026-09-14）：管理面创作页把启用组合与头像拆成设置行。
`GET /settings/prompt-assets` 的 lorebooks/jailbreaks `label` 由扫描写入（标题/关键词/条目标题），`id` 仍是 stem。
`PATCH` 只接受 id，不接受 label/filename。无新落盘或观测端点；桌面仍走管理面，手机若展示资产名需改读 label（observe）。

功能分类：管理面功能与行为按感知与电脑、输出与互动、外部能力分组，开关行带细分跳转。危险模式及其接口已退役；现行工具与设备授权使用普通角色权限和各设备控制入口。

管理服务的设置面分三层：

RPG Dream's `rpg_kp` route is a backend capability, not a client setting; it is now selectable in admin Routing Profiles alongside `sensor_judge` and `monologue`（前置独白）. Effective routes remain visible with the other model categories. Unmapped ordinary categories resolve `default_preset → chat → first preset`; do not describe this as “未配置直接回落 chat”. Desktop/mobile do not gain a new toggle.


所有写入 `config.yaml` 的设置端点统一经过 `admin.config_control`：写请求按进程内锁串行，
用临时文件原子替换，并以读取时快照做三方合并，避免并发设置覆盖无关字段。运行时只使用
`config.yaml`；管理面和手工编辑修改的是同一份配置。

- persona 级：`/settings/model-routing`、`/settings/tts-desktop`、`/settings/tts-auto-play`、`/settings/tool-loop`、`/settings/thinking`、`GET/PUT /output-segment-enforce`，供客户端使用；不返回模型密钥。段落兜底开关热更新 `output.segment_enforce`，只影响发送副本（桌面流式 delta、最终 canonical 与非流式输出），默认关闭。
- admin 专用配置：`/model-presets/*`、`/proxy`、`/tts-config`、`/sticker-config`、`/scheduler/config`、`/settings/relay`、`/settings/mcp`。routing profile 也包含 `sensor_judge`、`rpg_kp` 与 `scenario_reconcile`：`sensor_judge` 是后台裁决专用 category，`rpg_kp` 是 RPG Dream 中立裁决，`scenario_reconcile` 是 Dream 发送后的语义校准 category。`sensor_judge` / `scenario_reconcile` 都应映射到稳定的轻量 `chat_completions` preset，缺失时分别兼容回退 `intent → chat`；`rpg_kp` 缺失时回退 `chat`。它们使用短 timeout 与零 SDK retry，未在桌面设置页单独暴露。preset 的 `api_protocol` 由管理面和 `PUT /model-presets/presets/{name}` 管理，取值为 `chat_completions`（默认）或 `responses`；它独立于 `provider_kind` 与 `tool_call_mode`，保存后热重载，不会静默切换 API。`POST /model-presets/presets/{name}/rename` 会原子重命名 preset 并更新所有 routing profile 引用、`default_preset` 和 `fallback_routes`，随后热重载。`POST /model-presets/routing-profiles/{name}/rename` 会同步 `active_routing` 与 `fallback_routes` 键并改写角色卡 `presence_ext.model_routing`；`DELETE /model-presets/routing-profiles/{name}` 不能删最后一个，删当前生效方案时切到剩余方案（优先 `default`），绑定该方案的角色卡清除为跟随全局，该 profile 的失败兜底一并删除。`PUT /model-presets/default-preset` 设置未映射 category 的默认 preset；空字符串清除。`PUT /model-presets/routing-profiles/{name}` 允许空字符串清除单个 category 映射；可选独立 `fallback` 映射不嵌进 category 字符串，缺省不改已有兜底。仍被 `default_preset` 或 `fallback_routes` 引用的文本 preset 拒绝删除。失败兜底旧配置默认关闭；主路由用尽现有重试后最多换一次已配置的兜底 Preset。观测入口 `GET /observability/llm-failover`（`state.read`）返回尝试/逻辑/兜底分母与跳过原因，不保存 prompt、正文或密钥，也不覆盖 `GET /observability/api-calls`。桌面继续只切已有 profile，不新增失败兜底设置。

315：工具 turn 内备用模型成功接管后，后续工具规划和最终回复沿用该已配置路由；临时状态随 turn 结束或取消清理，不新增开关、不写回 preset。已完成工具回执不再阻止当前推理请求的传输层故障切换；协议损坏、未知工具结果及流式已输出边界仍保留。`GET /observability/api-calls`（`state.read`）可查看匿名 `turn_id`、`turn_step`、`effective_preset`、`tool_history_present`、`breaker_open`，不记录工具参数、结果或提示词。无桌面/手机设置与通道字段变动。

网关的结构化额度拒绝（HTTP 403 / `local:insufficient_quota`）可在本次调用内走已配置备用。后台可在既有 API 台账查看 `upstream_quota_exhausted`、换路原因和最终结果。管理面沿用现行备用配置。
- 单人 Scenario 的 Dream setting `scenario_injection_mode` 由 `GET/PATCH /dream/settings` 管理，取值为 `strict_stage`（默认）或 `full_script`；full mode 只在下一次入梦时冻结，预算超限会明确拒绝入梦。Sandbox、Mirror、Group Dream 与 Reality chat 不消费该字段。该端点按当前角色隔离，不是 per-user 共享。
- LLM/model preset/vision/proxy 热重载会等待旧 AsyncOpenAI/httpx client 关闭后再返回；关闭失败
  fail-open 记 warning，旧实例已从 registry 摘除，新请求只会按新配置惰性建 client。
- admin 功能开关白名单：`GET/PUT /settings/feature-flags`。只接受 `settings_feature_flags.FLAGS` 中已有运行时消费者的布尔字段，不接受密钥、路径、额度或任意 YAML。每项返回 `apply_mode` / `restart_required`，PUT 返回 `reload_status` 和本次确实改变且需要重启的字段。`qq.enabled` 只在 `main.py` 启动阶段注册通道、回调和监听任务，因此明确为 `restart_required`，不得显示成热生效；`mail` 及其余逐次读配置的功能仍是 `hot_reload`。`private_exchange.enabled` 与 `qq`/`mail` 两个通道总开关均走这条白名单；desktop/mobile/device 通道没有独立 enabled 字段，是否可用只取决于对应 token 是否配置且未停用。管理面编辑入口为「高级设置 → 运行配置」；「系统状态」只读展示通道摘要，不再承载保存控件。
- 工单 303 在邮件连接页新增 admin-only Gmail 授权、测试、撤销和同步开关/间隔。GET /settings/gmail 返回状态、实际 scope、同步时间、错误和待核查投递哈希。PUT /settings/gmail/sync 热生效，默认开启、300 秒，关闭即停止轮询及待处理信号。GET/PUT /settings/mail 的 backend 默认 smtp，可热切换 gmail_api。部署与授权见 [Gmail OAuth](gmail-oauth.md)。
  303 验收修复：已授权且通过角色与模型预设过滤的 Gmail 工具通过 `load_tools_gmail` 进入私聊发现流程，加载后提供具体参数。配置、权限、设置入口和跨端协议沿用上述合同；本次修复后端发现分类遗漏。
  304：邮件连接页新增 admin-only OAuth 应用配置，`GET/PUT /settings/gmail/oauth/config` 和 `POST /settings/gmail/oauth/config/validate`。私有 `oauth_client` 整组优先于环境变量；Secret 留空保留、响应仅返回是否已配置；保存热生效且轮换不清除邮箱和投递账本。`GET /settings/gmail` 新增 `token_state`，区分配置缺失、等待授权、轮换待验证、授权有效、客户端禁用与需要重授权。格式验证不代表 Google 授权成功。仅后端管理面消费本次新字段，桌面/手机协议不变。
- 邮件连接页 `GET/PUT /settings/mail` 提供 `connection_mode=auto|direct|proxy`。`auto` 兼容旧配置（有 `proxy_url` 时走代理）；`direct` 即使保留代理地址也让 SMTP 直连；`proxy` 要求代理地址。邮件发送逐次读取该值，保存后热生效。
- `GET/PUT /proxy` 增加 `model_connection_mode=follow_global|auto|direct|proxy`。默认跟随全局 `proxy.enabled`；`auto` 按每次请求的 DNS 选路，命中 Fake-IP 或解析失败时用 `proxy.http`；`auto`/`proxy` 需要有效 HTTP 代理地址。保存后热重载模型与视觉客户端。管理面入口为「代理与中继」；系统状态只读展示当前模式。桌面/手机无新设置。
- admin 配置中心（Brief 93 §1，管理面板「配置」页，`GET/PUT /settings/base-model`、`GET/PUT /settings/embedding`、`GET /settings/setup-status`）：`/settings/base-model` 只读写 `model_presets` 主聊天 preset，遵循 chat → default_preset → 首项的全局路由；缺少该块时 GET 标 `mode=missing`、PUT 返回 400。扁平 `llm:` 合成已退出，不引入第三套真值来源。`/settings/embedding` 读写 `embedding:` 块（缺失时向量召回 fail-open 降级为关键词路径，不算必填），首次写入补齐 openai_compat provider；未支持的 provider、缺失连接或示例凭据均不标可用。示例凭据不触发网络重试。`/settings/setup-status` 的 `needs_setup` 驱动面板首次登录自动跳转与顶部红色横幅，判定标准是 base_url/api_key/model 三者均非空且不是 `config.example.yaml` 里 `YOUR_`/`YOUR-` 前缀的占位符。保存仅刷新本区未继续编辑的输入；可选模型摘要读取后端 routing_effective。
- 密钥本快捷入口（Brief 93 §2，`GET /system/secrets-book`、`POST /system/secrets-book/open`）：仅当请求方 `request.client.host` 是 `127.0.0.1`/`::1`/`localhost` 时可用，用系统默认程序打开 `secrets.local.yaml`；非本机请求悬浮按钮隐藏、`open` 端点直接 403。

管理面状态与配置入口（Brief 163）：「系统状态」仅读取 `/status`、`/model-presets`、`/tts-config`、`/proxy`、`/settings/relay`、`/scheduler/status`、`/settings/feature-flags` 和有限错误摘要，展示当前值、配置来源、生效范围、刷新结果及明确的外部健康边界。编辑入口分流到「高级设置 → 运行配置」「高级设置 → TTS 配置」「模型路由」和「调度器」；编辑页的布尔、枚举、数值控件分别使用 checkbox/select/range，并标注 hot reload、immediate 或 restart-required。数据环境只展示 formal/test、脱敏的测试会话标签、逻辑数据位置和隔离测试用户数量，不展示本机绝对路径或用户 ID。
- 401 人话化（Brief 93 §6）：`admin/auth.py` 的 401 响应体 `detail` 从纯字符串改为 `{"message", "hint"}`；`/ws/desktop`、`/ws/device` 鉴权失败的 WS close 附带同语义的 `reason`（受 RFC 6455 123 字节上限约束，文案比 HTTP hint 精简）。桌面端 Brief 34 直接透传 `detail.hint` 显示。

扁平 `llm:` 合成与 `POST /model-presets/bootstrap` 已退出。缺少 `model_presets` 时
须按 `config.example.yaml` 配置该块，不能再从顶层 `llm:` 一键初始化。

`/settings/model-routing` 切的是**全局** active_routing；per-角色覆盖是另一条入口：
`GET/PATCH /character/{char_id}/model-routing`（persona 级，Brief 87）读写角色卡
`presence_ext.model_routing`，绑定对象是 routing profile 整体（不支持绑定单个 preset），
`null` 或字段缺失才表示清除声明、回落全局；`"default"` 是一个真实的 profile 名，和其他字符串 profile 一样会固定绑定角色。可选 profile 清单走 `GET /model-presets/routing-profiles`
（persona 级，不含 api_key/base_url）。管理面 `GET /model-presets` 会附带当前活动角色的有效固定绑定（若有），在切换全局路由时明确提示该角色不受影响。跨群一致——不做 per-group override。

`presence_ext.tool_loop` 是角色卡级 Path C 覆写，不经设置 API：`"on"` 在全局
`tool_loop.enabled=false` 时仍为该卡开启多步工具循环，`"off"` 强制关闭，缺失或非法值回落全局。
全局 `tool_loop.total_timeout_s` 控制单轮工具循环的总墙钟预算，默认 300 秒；管理面可调范围为 5–720 秒。

279：既有 `tool_loop.nudge_hint` 软提示强化主动完成查询/读写/操作、纠正后重定目标及文件归属引导；关闭时不注入此提示。没有新增配置、权限或客户端设置，现有发现/预算/执行闸门继续生效。

280：文档分块概要复用既有 summary 模型路由（冻结 char_id），上传后默认在发送后后台生成；主模型可通过 read_document 的 summary 模式补全。资料库观测返回无正文的概要覆盖和阅读进度，仍由后端管理面负责。无新开关；分块/时间/输出上限是内部资源约束，工具原有开关、暴露面和权限继续生效。见 [document-reading.md](document-reading.md)。
Path C 固定采用分类按需加载，无新增开关：首轮仅提供最终获授权的非空分类入口。
`max_steps` 之外最多增加非空分类数（至多 10）个纯发现轮，发现/relay/执行共用总超时；
thinking 前处理和无工具最终生成维持原预算边界。只读 `runtime-signals` 的
`tool_loop_discovery` 提供实际 schema 数量、加载/拒绝/耗尽/超时观测。
桌面继续从管理面配置，手机无本地权限副本；详见 [tool-discovery.md](tool-discovery.md)。
它仍要求 owner 私聊与当前 chat preset 的 `tool_call_mode=function_calling`；角色卡不能借此绕过
工具暴露分类或危险工具排除。`examples/assistant.example.json` 展示人机直连组合，普通角色卡未声明时
继续遵从全局默认关闭。

工具暴露面按路径而非端区分：QQ、desktop、mobile 都经 `core.pretool_router.route_pretool()`，共享
`tool_exposure.path_a`；Path C 共享 `tool_exposure.path_c`。每条路径都可设置 `categories`、精确
`tools` 白名单和 `exclude_tools`，后两者只会收窄 schema，不能授予执行权限。旧
`tool_loop.categories/exclude_tools` 已拒绝，既有模型 `tool_preset` 仍是最终的内置工具收窄层。角色卡可用
`tool_categories_path_a/path_c`、`tool_tools_path_a/path_c`、`tool_exclude_path_a/path_c` 覆盖；旧
`tool_categories` 已拒绝。info 不再隐式扩展其他分类；迁移时显式保留旧有效集合。
`/settings/tool-loop` 的 HTTP categories/exclude_tools 字段保留为新 schema 的读写投影，不再写回旧 YAML。`GET/PUT /settings/tools` 读写全局 `tool_exposure`，
`GET /observability/character-permissions` 回显两条路径的解析结果与来源。显式快速路径白名单当前仅
`get_time`，不由设置页或工具 keywords 扩大；Path C 激活时只跳过普通 probe，快速成功会从本轮 loop schema 排除同名工具。
角色资产无法加载时，普通对话仍可返回文本，但 Path A/C 工具面与 self-management 网关均关闭；配置类型错误或旧字段直接抛错。上传、保存、绑定编辑和管理面配置写入在持久化之前校验，非法输入返回 422，不自动转换旧配置。phone-control 只读诊断使用同一解析器并 fail-closed，
不会把全局默认误报成当前角色已授权。

DIST-03 的 GPT-SoVITS 私网节点由既有 TTS 管理页配置。节点 URL 默认留空，清空后恢复 Gradio。角色、版本和情绪的资源选择在主后端映射为逻辑 ID。`/tts-config` 展示 transport 与配置有效状态，`/tts-config/test` 报告节点请求结果。详见 [部署步骤](distributed-inference.md#dist-03-gpt-sovits-私网节点)。

TTS 有三个层次的开关：`tts.enabled` 是服务端能力总开关；`tts.desktop_enabled` 是旧桌面语音条显示兼容项，并与 `tts.auto_play.desktop_pet` 双向同步；`tts.auto_play` 则按 `chat`、`dream`、`video_call`、`desktop_pet`、`mobile` 独立决定客户端是否自动请求/播放，全部默认关闭。`GET/POST /settings/tts-auto-play` 是该落盘状态的读回观测面。桌面设置页提供已接入语音条的聊天、桌宠气泡与视频电话开关，并在收到回复后实际自动合成播放。`POST /tts/synthesize` 只在能力总开关开启且 persona 鉴权通过时按需合成，接受可选 `scene`（旧客户端可省略），并在合成前移除中英文括号中的旁白/动作描写；返回 base64 WAV。手机轮询消息只携带 `voice_available` 轻量标记，绝不携带音频本体；手机端在本机“自动播放语音”开启时，以该标记按需请求并播放音频。管理面“观测 → 资源完整性”分别报告 TTS 服务就绪和桌宠手动语音条可用性；前者为关闭时，后者即使单独开启也会明确报告为不可合成。

TTS provider 由管理面（admin token）经 `GET/PUT /tts-config` 管理：`tts.provider` 当前支持 `gsv` 与明确标注为预留的 `openai_compatible`，每个 provider 可放在 `tts.providers.<provider>`。`GET` 会分别返回各 provider 的脱敏参数块，面板切换 provider 时显示对应参数且保存互不污染；预留 provider 在面板禁用，绝不猜测或发起云厂商请求。GSV 可选 `gpt_model_path` / `sovits_model_path`，留空时分别切回 v3 / v2ProPlus 默认底模；模型切换是 GSV 服务的全局状态，后端会把切换与同次合成串行化，路径错误时自动回退对应底模。GSV 默认启用后端分句：清洗控制/格式字符并识别实际、字面 `\\n` 与 `/n` 换行，按 `。！？；……` 优先切分，只有超过 `segment_max_chars`（默认 42）才在逗号或破折号处兜底；每段以 GSV `不切` 请求、按中文/英文脚本选择语言模式，再校验 PCM WAV 参数并插入 `segment_pause_seconds`（默认 0.25 秒）静音拼接。`external_segment_enabled: false` 可临时恢复 GSV 内部切分。旧有顶层 GSV 字段（`api_url`、`ref_audio`、情绪参数等）会自动映射，保持已有本地 GPT-SoVITS 部署行为不变。`POST /tts-config/test` 只试听已就绪 provider，`GET /observability/api-calls?caller=tts` 可查询最近合成结果与失败类别（`state.read`）。

TTS 管理页默认选择当前活跃角色，也可切换到其他角色或全局默认。`PUT /tts-config` 携带 `char_id` 时写入该角色的命名 preset 和 `tts.role_routes` 显式路由；不携带时修改全局回退。运行时优先使用显式路由，再使用角色卡 `presence_ext.tts_preset`，最后使用全局值。参考音频从该角色 authored `voice` 目录按逻辑名解析，已有中文文件名可直接选择；`reference_texts` 保存该作用域内每份音频的手填参考文本，选音频时管理面带出对应文本，合成优先使用绑定文本，未配置映射时兼容旧 `prompt_text`。GPT `.ckpt`/`.pt` 与 SoVITS `.pth`/`.safetensors` 模型从当前角色 authored 目录及其子目录发现并按逻辑名解析，旧外部路径仍可读。GSV `gsv_version` 可选 `auto`（兼容旧配置）、`v2`、`v3`、`v2Pro`、`v2ProPlus`；`version_models` 为每个显式版本保存独立的 GPT/SoVITS 权重配对。显式版本未配齐两项时状态为未就绪且试听/合成不调用服务；版本值仅决定选择哪组权重，实际架构仍由 GSV 从权重识别。视频电话本地视觉请求时限 105 秒、单帧总时限 110 秒，低于桌面客户端的 120 秒 HTTP 上限；仅一个帧请求在途，后续帧不排队。

视觉模型不进 LLM 的 `routing_profiles`：管理面「模型路由」页用 `GET /image-presets` +
`PUT/DELETE /image-presets/presets/{name}` + `PUT /image-presets/routes` 管理命名图像连接
（`kind: vision|ocr`）及用途（聊天图 / 生活记录饮食·购物车·账单 / 屏幕 / 摄像头）。无
`image_presets` 块时从 `vision:` / `image_recognition:` / 旧 `phone_control_vision:` 合成，
不改运行语义。旧 `GET/PUT /vision-params` 仍写 legacy 槽位并热重载；
`/vision-params/phone-control` 已退役（手机自动化并入 `screen` 路由）。
`screen` 是按需看屏幕、影子观测、手机自动化共用的一条路由，可经 `image_presets.fallbacks.screen`
指定备用连接：主连接连不上（超时/连接失败/5xx 等，规则同文本模型 failover）才换备用，
模型已回复但内容不合格不换连接重试。`/phone_control/status` 按 `screen` 主连接的
`base_url` 与 `model` 判断 `vision_configured`。删除仍被用途引用的连接（含仅作备用）返回 409。

图像连接新增显式隐私标记 `image_presets.presets.{name}.is_local`（bool，默认 false，
fail-closed）：管理面「模型路由」连接编辑器手动勾选「本地模型」，连接列表显示「本地 / 云端」
标识；新建连接时按 loopback 地址给默认勾选，勾选与地址不一致仅给提示、不阻断保存，已有连接
升级后保持 false。`GET /image-presets` 的 `presets.{name}.is_local` 与 `purposes[].is_local`（含 screen）与 `purposes[].fallback_is_local`（fallback 连接单独判定，无 fallback 为 false）
可读。本字段目前无运行时消费方，不改变任何识图行为；与文本 preset 的 `provider_kind: local`
无关。

工单 264 / DIST-02：`video_call` 是独立图像用途，默认未路由。接受启用的本机 HTTP
Chat Completions（`localhost`、`127.0.0.1`、`::1`）或管理员授权的匹配私网端点。
`GET /video-call/state`（chat）返回 effective 与阻断原因；`GET /observability/video-call`
（state.read）另含无图像内容的处理计数。摄像头预览可在路由无效时独立显示，但不会送帧。
本机 TTS 与视频视觉共用推理锁；视觉忙时跳过帧，TTS 按已有播放队列等待。GSV 调用有硬超时（`segment_timeout_seconds` 默认 30、`model_switch_timeout_seconds` 默认 60，写在 tts provider 配置块）；超时后该 `api_url` 标记不健康，下次请求先探测通过才进锁，任何失败都清除模型缓存。等待中的 TTS 请求上限 `max_pending`（默认 4），超出直接丢弃。`GET /admin/tts-config` 的 `runtime_status` 只读暴露锁持有者、队列长度、丢弃数、最近错误与健康状态。
本地视觉连接拒绝时停止 SDK 自动重试，15 秒内跳过后续帧并在客户端提示服务不可达；
推理超时与连接失败分别显示。TTS 配置读取若遇到不能作为 authored 资产索引的旧角色 ID，
仍返回现有 TTS 设置和外部参考音频，资源列表置空并给出 `blocking_reason`。

工单 265：视频电话摄像头开启且 `video_call` 路由有效时，周期识别结果每隔至少 60 秒可形成一次有期限的 autonomy 候选，即使画面没有变化；候选有效期 10 分钟，通话持续且最近 120 秒无用户发言时可进入主动评估。角色仍通过梦境、免打扰、预算、冷却与发言门控决定是否通知。`observe_video_call_camera` 仅在活跃视频电话中请求新帧，走 `/video-call/camera/poll` 与 `/video-call/camera/result` 的 10 秒单次请求，再用独立的 `video_call_tool` 路由识别（未配置时沿用 `video_call`，显式留空则工具关闭而周期观察保留）；两条路由均要求 Chat Completions，并遵循 DIST-02 的摄像头连接授权；`GET /video-call/state` 快照的 `tool_connection` 给出按需路由的 connection/effective/blocking_reason。`POST /video-call/close` 清除会话与待消费结果；`GET /observability/video-call` 增加活跃会话及待领取请求数，不返回图像或描述正文。屏幕的 `observe_user_screen`、实验性 `/perception/visual` 和 `visual_perception` 配置均不参与摄像头链。
工单 266：`tools.invite_video_call.enabled` 与 `allowed_char_ids` 限制发起角色；autonomy 另需该工具的显式 allowlist，不能由普通对话开关推导为主动可用。来电 10 秒超时，接通只进入视频页，主人仍自己决定摄像头和麦克风。挂断生成一次主动候选，是否通知仍遵循 Dream、DND、预算及发言间隔。只读观测见 `/observability/video-call.invites`。

DIST-04：语音识别命名连接支持直连和每次请求超时，默认沿用全局代理。`PUT /stt-presets/routes` 接受可选 `fallback_voice_message`；省略时保留已有选择，显式留空则关闭备用。`GET /stt-presets` 返回备用配置与 `fallback_effective`。两项设置由语音管理页热更新，桌面和手机继续消费主后端 `/transcribe`。详见 [STT 回退](distributed-inference.md#dist-04-stt-和文本回退)。

摄像头描写（周期帧与 `observe_video_call_camera` 共用同一 prompt）：以镜头内人物的动作、姿态、表情、视线为首要且写细腻（只描写可见状态，不推断内心情绪），环境只给轮廓，人物与物件互动或举物展示时才展开该物件；总长约 300 字。`video_call` 视觉用途的 `max_tokens` 由 120 放开到 500（`core/llm_client.py::VIDEO_CALL_MAX_TOKENS`），落库截断 `MAX_OBSERVATION_CHARS=800` 保持兜底，三者须一致（见 `core/video_call.py` 顶部注释）；回执 TTL 仍为 45 秒，单帧耗时逼近时优先降 `max_tokens`。

视频通话帧差分 `video_call_frame_diff.enabled`（默认 `false`，`GET/PUT /settings/feature-flags` 白名单 `video_call_frame_diff`，热生效；设置中心按 API 返回的 label 自动列出，无专属页面）：关闭时行为与此前完全一致。开启后只对周期帧（`POST /video-call/observe`，`purpose=video_call`）生效，按需工具 `observe_video_call_camera`（`video_call_tool`）始终走全量 prompt。一次通话的第一帧仍用全量 prompt 并存为底稿；之后每帧把上一次描述作为数据传入，要求只输出相对变化（约 100 字，输出上限由 500 收紧到 `VIDEO_CALL_DIFF_MAX_TOKENS=200`），并以 `NO_CHANGE` / `[minor]` / `[major]` 前缀标注幅度，解析不出前缀按 `minor`（fail-safe，不触发主动）。写给聊天模型的回执仍是「底稿 + 最近 3 条变化」，不是裸增量；无变化时回执沿用当前场景并刷新采集时间。记忆只是会话 dict 的子字段 `frame_memory`（纯内存、不落盘），随 15 秒断帧失效或 `POST /video-call/close` 一并清掉；开关中途关闭也会丢弃。开启后心跳式 60 秒 signal 被取代：只有 `[major]` 才入队一条 `source=video_call_camera` 的 autonomy 候选（`evidence.fact=video_call_camera_change`，priority 0.5，同一通话两次触发至少隔 20 秒，`dedupe_key` 为变化文本指纹），入队前先过 `receive_perceive_event`（`low_trust` + Dream Guard + 幂等）。该 source 沿用 `video_call_camera`，所以通话内放宽判定、`close_camera()` 的待办信号清理、autonomy 的会话关闭检查与「摄像头文本是不可信数据」包装都原样适用；DND、Dream Guard、未回应硬停、熔断与 `max_talks_per_call` 一律不放宽。观测：`GET /observability/video-call`（`state.read`）的 `counts` 增加 `frame_diff_no_change`、`frame_diff_minor`、`frame_diff_change_triggered`、`frame_diff_signal_suppressed`，不含图像或描述正文。客户端仍按固定周期上传，差分全在服务端；让客户端先做图像差分是更彻底的省成本方案，已决定本阶段不做，待本开关的实测节省数字再评估（open：尚无真实通话的 token 对比数据）。
`GET/PUT /stt-vocabulary`（admin）保存最多 32 条发音/误识别词映射，默认关闭；
本地 Whisper 与兼容 STT 都只收到词表的纯词表字符串（逗号分隔，不再带「以下是语音中的专有名词」前缀），
仅对确切匹配文本做有界纠正；转写结果若与本次提示词高度相似（Whisper 把提示当成转写复读）会被丢弃并按「未能听清」处理。

表情包由管理面（admin token）经 `GET/PUT /sticker-config` 管理：`sticker.enabled` 是总开关，`sticker.trigger_prob` 是 0–1 的每轮独立触发概率。缺失该配置块时保持兼容行为（启用、0.06）；关闭时不会发送或广播表情包。TTS 的概率单独掷骰，不会抢占或缩减表情包的配置概率。GET 返回当前有效值，兼作该落盘配置的只读观测面；若已命中概率但目标情绪目录无图，服务端会记录目录路径以便排查。

MCP server 由管理面（admin token）经 `GET/PATCH /settings/mcp`、`POST /settings/mcp/test`、
`POST /settings/mcp/import`、`PATCH /settings/mcp/{name}`、`POST /settings/mcp/{name}/reconnect`
和 `DELETE /settings/mcp/{name}` 管理。URL 导入必须先完成
`initialize + list_tools` 测试才写入配置；URL 导入可选 `streamable-http`（推荐）或 `sse`，而配置文件也可声明
`stdio`；旧 `http` 配置继续按 `streamable-http` 处理。HTTP endpoint URL 与 headers 都支持 `${ENV_VAR}` 展开：
服务商使用路径认证时可将敏感路径段写为 `${MCP_TOKEN}`，缺失变量会 fail-closed；管理面不回显字面 URL
路径或 header 值。新建 server 的 header editor 默认为空，只有操作者显式添加 bearer template 后才会提交。
MCP 不继承环境代理：loopback/localhost 地址始终直连，远程地址可在管理面单独设置
`use_proxy`，启用后使用全局 `proxy.http` / `proxy.https`。删除会立即断开该 server 并摘除它的动态工具；总开关写盘后把同步信号入队即返回，不把每台 MCP 连上当作 HTTP 完成条件；单 server 的启停/白名单只重载该 server；工具调用以
`caller=mcp__{server}__{tool}` 记录到 API 调用总账。`tool_timeout_s` 是 server 默认值，`tool_timeouts_s.<tool>` 可为个别工具覆盖 1-660 秒的调用上限；设置读取接口会返回两者，更新会热重载对应 server。动作工具超时会记录相同 `request_id` 并返回 `outcome_unknown`，不会自动重放。工具策略新增 `unrestricted`（面板显示“无限制执行”）：管理员选择时强制显式幂等、跳过确认，并以同一 `request_id` 最多重连重试三次。`tool_policy.<tool>.ui_label` 是可选的本地瞬态展示标签（1-48 字符），仅供已配对桌面端的 NOW 状态使用；它不影响权限、确认、重试或调用参数，缺失时统一显示“外部工具”，不会回显远端工具名、说明、参数或结果。

后端管理面 MCP 页的 Tool-call Console 仅通过 admin-only 的 `POST /settings/mcp/console/invoke` 与
`POST /settings/mcp/console/confirm` 调用。路由只接受当前已连接、有效 allowlist、已注册且本地 policy 已确认的动态工具，并在服务端以工具的 JSON Schema 校验参数；绝不接受任意 MCP method 或 server command。它复用 `tool_dispatcher.execute_structured(origin="admin_console")`、effect/确认门、每工具超时和 MCP API 调用总账，不直接触碰 session；高危调用返回一次性确认票据（120 秒、仅原工具原参数可确认）。tuple `execute()` 已删除。控制台响应和总账以 `audit_id` 关联，且总账不记录 arguments 或返回正文。桌面客户端不代理 MCP 管理调用、配置或密钥。

每个 MCP server 可保存命名的 `tool_presets`（每项是一组工具白名单）和当前 `active_tool_preset`。选择预设会将该工具集写回运行时实际使用的 `allow_tools` 后热重载；手工改复选框则回到“自定义”选择，避免悄悄改写命名预设。开启 `require_local_policy` 时，`allow_tools` 仍是唯一运行时白名单；管理面 URL 导入和普通白名单保存会在工具探测成功后为新白名单工具写入本地默认 `tool_policy`，保留已有显式策略。MCP annotations（`readOnlyHint` / `destructiveHint`）或名称和描述只能影响默认 effect 建议，不能授予远端权限或自动开启确认：未知语义落为 `write + require_confirm: false`。管理页逐工具“每次执行前确认”复选框显式保存 true/false；导入、普通保存和批量默认授权都只补缺失字段，不覆盖已有选择。无法从当前运行时快照补齐策略时，严格写入会被拒绝，不会注册或调用。保存时会清理已移出白名单的策略项。单 server 保存向对应 owner task 发送重载信号：连上返回 `reload_status=reloaded`；热重载已执行但未连上返回 `connection_failed`（附 `last_init_error`，owner task 仍在，可用「重新连接」再走同一热重载）；只有信号未能交给 owner 时才是 `restart_required`。连接失败不再叫重启。

Brief 137 增加每 server 的可选 `metadata_mapping`、按远端工具精确名称保存的
`metadata_overrides`，以及 `domain_selector`。这是 Emerald 客户端扩展，不是 MCP 官方分类标准；
第三方 server 无需实现即可继续连接和调用。远端 `_meta` 只被压缩为有界 domains、interaction
提示、status/source/version，不改变 `category="mcp"`、allowlist、effect、确认、幂等、origin、
schema 校验、连接或 proficiency。selector 缺失时保持旧行为；启用时只收窄已经授权的本轮 schema，
`include_unclassified: true` 保留普通无 metadata server。管理面逐工具分开展示“已发现 / 已授权 /
当前会话可暴露”，并允许选择使用远端分类、本地覆盖或忽略远端分类。`GET /settings/mcp` 不返回
完整 `_meta` 或完整参数 schema；管理面工具目录返回最多 1000 字符的远端 description 供管理员核对，控制台显示有界参数摘要，调用时仍由服务端用
完整 registry schema 校验。直接加载的 MCP JS、i18n 和 page fragment 使用同一静态资源版本。

管理面「运维 → 工具」经 admin-only `GET/PUT /settings/tools` 统一观察内置已注册工具、读写
`tool_exposure.path_a/path_c`，命名的 `tool_loop.tool_presets` 仍可经设置 API 绑定到
`model_presets.presets.<name>.tool_preset`。Path 暴露配置可以同时收窄 category 和具体工具名；该预设
只继续收窄该聊天模型收到的内置 function schema，且不替代 `tools.<name>.enabled` 全局执行闸门。
MCP 在此页只显示全局启用状态，动态工具目录、连接与配置仍不由此页维护。模型工具预设编辑卡片已从管理面移除；API 删除工具预设仍会同步清除模型绑定。

LLM 请求快照是独立的高敏感调试开关：管理面 MCP 页通过 admin-only 的
`GET/PUT /llm-debug-requests` 控制 `llm_debug_requests.enabled` 与 `keep_days`（1–7，默认关闭/1 天）。
开启后，`core/llm_client.py` 会在实际请求发出前记录 messages、tools 与生成参数；疑似密钥字段和
`data:image/...` 二进制数据会被遮蔽。读取只能经 admin-only 的
`GET /observability/llm-debug-requests`，并可经同为 admin-only 的 `DELETE /observability/llm-debug-requests` 主动清空；不可复用普通 `state.read` API 调用总账权限。它只应用于短时
排查，关闭后不再产生新快照，既有快照按保留期自动轮转清理。

生成后段落兜底开启时，普通正文只在中文句号`。`后保留或新增分段；逗号旁、句中以及问号/叹号/省略号后的单换行和空行合并，代码/列表等显式结构保留。既有阈值控制自动分段长度，不要求每个句号都拆。桌面流式与最终正文、手机最终消息共用规则，不新增本地设置或协议字段。关闭仍保留模型原换行；详细边界见 [reply-boundaries.md](reply-boundaries.md)。

降级路径：关闭对应功能布尔值时保留其余配置；tool loop 回到普通单次回复，thinking 回到无前置思考，桌面 TTS 回到纯文字，生成后段落兜底关闭后直接发送清理后的模型原文，模型可切回稳定 routing profile。

2026-11-16：工具循环保留既有tool-free声音重锚；若额外收尾正常返回空正文，同轮已生成的自然回答可作为候选重新经过完成声明与工具元数据守卫，不重跑工具。没有有效候选仍明确失败；异常和结果未知的语义不变。无新增开关、权限或客户端设置，诊断复用运行告警日志。

内置唤醒由 `GET/PATCH /admin/autonomy/config` 与 `GET/PATCH /admin/autonomy/tools`、`POST /admin/autonomy/tools/bulk`（一键开启/关闭内置可授权工具，MCP 不在批量范围）控制，「自主活动安排」页有对应的「主动时段可用工具」卡片，配置和有限运行记录按 owner/角色写入独立 autonomy state，不写入 `config.yaml`。默认关闭；启用后的 job 仍只由现有 scheduler tick 消费。`tool_eligibility()` 只判断 autonomy allowlist 能否显式打开一项工具，不是最终 schema/execute 答案。`GET /admin/autonomy/tools` 返回唯一 `AutonomyToolDecision`：`allowed`、`decision_source`（`autonomy_allowlist` 或 `global_read_inheritance`）、`global_enabled`、`deployment`、`self_capability`、`mcp_policy`、`autonomy_policy`、`danger`、`confirmation` 及兼容字段 `final_schema`/`execution_allowed`。全局已连接的只读 MCP 工具仍可经 `global_read_inheritance` 进入自主工具面，且必须通过全局启用、部署闸、MCP local policy、Self Capability 与动态注册；写入工具继续要求 autonomy allowlist 和代码审查的 sandboxed write（当前为花园浇水）。schema 暴露、管理面矩阵和 run audit 读同一决策；执行前仍复查当前 allowlist，展示允许但执行时撤权会记 `tool_call_denied`。`manage_self_capability` 只在存在可由角色修改的、用户已授权且未锁定的能力时暴露。每次 run 会保存只读记忆、最近五轮和基础角色描述组成的 prompt 快照；普通运行列表不返回快照，只有 `GET /admin/autonomy/runs/{run_id}/prompt`（`admin` scope）可读取。关闭 autonomy 会停止 tick 对 pending signal 的消费、job 创建和 run/发言；迁移后的 scheduler conversational trigger 即使留下有界候选事实，也不会退回旧 `_pipeline_send` 发言路径，过期事实会在再次启用后的首次 drain 中丢弃。`desktop_wake` 是一次性特例：autonomy 已关闭时 Path B 不入队；入队后再关闭时，下一次 tick 会删除 wake signal 并写入 terminal suppression，后续重新开启不会补发。普通 owner chat tool loop 与 Wake Bridge 不受影响。`scheduler.morning_greeting`、`night_reminder`、`random_message` 等来源开关仍是各例行信号的权威生产闸门；关闭来源后，已排队但尚未消费的同源事实也不会形成 opportunity。

工单 311 在「自主活动安排」总控增加 `character_intents_enabled`，默认关闭，按 owner 与角色热生效。关闭后不再向自主模型提供意图，保留私有记录。原调度、Dream Guard、工具授权、写预算和执行许可仍适用。管理页可查看 `/observability/character-intentions` 的脱敏状态，撤销单条意图或清理已终结记录。

Self Capability P0 uses `GET /admin/self-management` and fixed `POST` actions for grants, locks, restore, and undo. Its durable state and audit are scoped by `uid + char_id` under the runtime sandbox, separately from autonomy state and `config.yaml`. The global `self_management.enabled` master switch is exposed in System Status -> Feature switches and is hot-reloaded. `enabled=false` closes the overlay only: durable agent overrides go dormant, `effective()` returns `(True, None)` so legacy tool/autonomy defaults apply, the management gateway is hidden, and agent requests are rejected. It is not a capability kill-switch; user grants and audits remain intact for a later re-enable. This round keeps the field name; renaming needs old-config compatibility and client intake. The panel returns capability IDs, status, constraints, revisions, and audit metadata only; it never returns MCP URLs, headers, tokens, or raw tool results. Agent mutations use the internal `manage_self_capability` gateway and require a user grant, `mutable_by_agent`, an unlocked capability, a current revision, and an idempotent action ID. During an autonomy run, the gateway is exposed only while a mutable capability exists; every model step rebuilds the effective schema, and every requested call is checked against that current allowlist before dispatch. Self-management calls use `autonomy_self_management`; business calls use `autonomy_loop`, and the two origins are not interchangeable. Audit records correlate the run/job/action IDs while the autonomy tools endpoint reports the single `AutonomyToolDecision` matrix. The effective runtime decision still intersects global availability and every existing dispatcher/autonomy gate; execution rechecks that current matrix before dispatch.
Self Capability 的角色只读面现有 `list_self_capabilities` 与 `read_self_action_history`；两者仅在总闸开启时进入 owner Path C / autonomy，不进入 Path A 或群聊。前者列出能力与当前状态、授权/锁定、可修改性，后者检索同一 uid+char 的角色变更审计（24h/7d/30d、能力与结果筛选，最多 50 条）。复杂值在角色回执中脱敏。写回执分别表示操作成功与最终值；审计继续由管理面 `/admin/self-management` 只读展示。
工具调用的独立按日审计可通过 `GET /observability/tool-audit/{uid}`（`memory.read`）读取，也随 `read_self_action_history` 返回。它保存白名单关键参数、执行状态、错误码、request_id 和可取得的前后值，不保存原始工具输入或结果。Path C 在回答过去动作的问题前查询近七日审计；部署前没有该审计回执的调用不能据此补造细节。

# MCP 批量授权补充（Brief 135）

Signal-first autonomy lifecycle is read-only at `GET /observability/autonomy-opportunities` (`state.read`): it reports queued, silent, tools-only, sent, and user-canceled outcomes without prompt snapshots. Its `funnel` projection aggregates the latest 24 hours and 7 days by source, covering signal queueing, opportunity creation, admission, model silence, talk availability/gate rejection and delivery. The companion `GET /admin/autonomy/runs` view retains bounded run events; memory-reactivation runs expose `memory_read`, `memory_candidate_evaluated`, and `memory_recall_talk_sent`, so a silent evaluation is not confused with a successful proactive recollection. Proactive delivery remains restricted to the autonomy `talk_owner` outlet.

Brief 153 adds `GET /admin/autonomy/effective-state` (`state.read`) as the single scheduler /
autonomy effective-state contract. It joins configured values, Self Capability overrides, effective
runtime values, source lifecycle, talk gate, cooldown, daily budgets, runtime task availability,
and the owning runtime consumer. Scheduler/autonomy pages should consume this contract instead of
inferring state from unrelated status/config/ledger responses. Manual trigger endpoints are
test-only queue fixtures and advertise `direct_delivery=false`; they never bypass production
autonomy admission. `period_reminder` additionally returns `missing_period_date` without queueing
when the owner-side period input is absent; a valid date still follows the migrated signal-first
path and never invokes direct delivery.

The control-center overview reads `GET /admin/control-center/effective-state` (`state.read`) as
its only global state source. The contract includes a row for Tool Loop, MCP, Self Capability,
autonomy, scheduler, channels, model routing, Embedding, TTS, and the frozen Intiface reserve
line. Each row carries default/configured/effective values, override source, runtime status,
blocking reason, reload mode, runtime consumer, and its canonical edit page. The system status page does
not infer effective values from unrelated status or settings responses; Intiface is reported as
dormant/frozen independently from MCP.

MCP 管理页的 server 卡片提供“默认授权全部”和“无限制授权全部”两个 server 级动作。
它们分别发送一次 `PATCH /settings/mcp/{name}`，请求体只允许
`{"bulk_authorize":"default"}` 或 `{"bulk_authorize":"unrestricted"}`；服务端从当前连接态
`list_tools()` 快照生成白名单，写入一次并热重载一次。响应的 `processed_count`、最终白名单、
policy 和 `reload_status` 是管理面的唯一状态来源；未连接或没有工具目录时按钮禁用并显示原因。

严格本地策略通过 `GET /settings/mcp` 返回的 `require_local_policy` 显示。严格模式空白
`allow_tools` 是零授权；legacy 非严格模式才保留空白即全开的兼容语义。
# Brief 152: Self Capability management controls

Self Capability management IDs are separate from admin API scopes. The
character's default self-mutable setting allowlist is limited to
`setting.autonomy.talk_enabled`, `setting.autonomy.min_interval_seconds`, and
`setting.autonomy.interval.seconds`, all scoped to the owner and character.
The legacy `autonomy.enabled` and `autonomy.min_interval_seconds` IDs still
require an explicit owner grant. Tool switches, Tool Loop exposure and presets,
MCP server/policy controls, global scheduler controls, device, account, file,
and privacy-read permissions remain owner-controlled.

The registry publishes `default_grant`, `mutable_by_agent`, `user_lockable`,
`requires_confirmation`, `high_risk`, and `value_type` for every management
capability. An owner grant cannot make a capability mutable when its registry
spec marks it owner-only; requests to create such grants return
`managed_by_user_only`, and old stored broad grants are rejected at execution.
Owner-managed tool-use grants still govern actual tool availability. MCP
capabilities identify a configured server by name; the model cannot provide a
URL, headers, or transport configuration. Secrets, auth/token profiles and
scopes, proxy/bind/listen settings, destructive deletion/retention, and MCP
imports remain protected.

Every accepted mutation uses the character-scoped optimistic revision and an
idempotent action ID, appends an audit record, and increments the effective
schema revision.  Audit values are bounded and omit URLs, headers, tokens,
passwords, API keys, and raw tool results.  The admin read endpoint is
`GET /admin/self-management` (with `policy_matrix` and `audit`), while the
agent has only the dedicated `manage_self_capability` gateway.

Configured MCP policies remain visible for owner review but cannot be changed
through the character's management gateway, including ordinary read/write
policies. Existing actuate, emergency, and unrestricted policies retain their
high-risk markers.

## 轻量判定与外部依赖失败降噪（工单 F）

失败仍可查，但不再每次写一条 ERROR 栈。统一口径：每次失败都计入 `runtime_signal_observability`
（`GET /observability/runtime-signals`，`state.read`），日志只留每个 context 的首条与每 20 条一条。

| 来源 | 计数 `category/code` | 日志/台账变化 |
|---|---|---|
| wttr.in 天气（`core/tools/weather.py`） | `third_party_upstream/weather_unavailable` | 网络/证书/超时/HTTP 非 200 不再进 `error.log`；每次失败写 `api_call_log`（`caller=weather`，`error_category=upstream_unavailable`）。`get_weather` 带 45 分钟内存缓存，失败时回「（这是约 N 分钟前的缓存天气…不是此刻的实况）」；解析异常等真 bug 仍走 `log_error` |
| 爱意探针 `detect_affection`（具身爱心） | `model_quality/probe_failed` | 不再 `log_error`；`detect_affection_checked()` 区分「判定为否」与「探针失败」（None） |
| 爱心触发 `core/embodiment/heart.py` | `model_quality/heart_probe_skipped`（`reason=backoff\|sampled_out`） | 探针连续失败退避 `min(60·2^(n-1), 900)` 秒，一次成功判定清零；新增 `embodiment.heart.sample_rate`（0–1，默认 `1.0` = 每条回复都判，健康时行为不变）。管理面无专属 UI，只能改 `config.yaml`，`config.example.yaml` 已示例 |
| `sensor_judge` | `model_quality/sensor_judge_failed` | 只聚合日志，**不采样**：每次调用对应一个真实传感器事件，且失败是 fail-closed（丢弃该事件），跳过调用会改变哪些主动决策被做出，不只是降噪 |
| `event_edge_proposer` scope 超时 | `model_quality/edge_proposer_scope_timeout` | 只聚合日志，**不调高** `scope_timeout_seconds`：实测超时是持续性的（上游模型本身不可用，见 known-issues「轻量模型路由整体不可用」），加大阈值只会把系统性过慢藏得更深 |

熔断器本身（阈值与恢复）未改；熔断拒绝（`breaker_open`）现在只计数。`empty_completion`、`detect_emotion`
主路径与调用时机不在本单范围。

## Brief 203 Memory Event candidate relations

`event_edge_proposer.enabled` is exposed through the existing hot-reloaded
`GET/PUT /settings/feature-flags` desktop Runtime Configuration surface. The
feature is disabled by default and never sends a turn. Its bounded runtime
settings live in `event_edge_proposer` (`cooldown_seconds`, event window,
per-run candidates, daily call/token budget, and `scope_timeout_seconds`);
the dedicated `event_edge_proposer` routing category is selectable on the
desktop Model Routing page. `GET /observability/memory-event-edge-proposals`
requires `state.read` and returns only content-free counters, daily budget use,
and process-local discovery/timeout counts. No desktop or mobile channel
consumes candidate-edge records.

## 工单 S1 召回兜底

`recall.semantic_min_similarity`（config.yaml，默认 0.0 = 不过滤）：episodic 纯语义候选（无关键词命中）相似度低于该值时不进候选池。管理面见“工单 S 系列开关接入管理面”，下一轮生效。`fetch_context(query_free_fallback=)` 为代码参数，非配置：普通聊天 False，调度器主动开口 True；recall_trace 新增 `episodic_fallback_mode`（`GET /observe/recall/{uid}`）。

## 工单 S5b 隐性状态置信度门控

`hidden_state.confidence_gating`（config.yaml，默认 false）与 `hidden_state.min_confidence`（默认 0.3）：开启后按字段置信度门控 overflow `hidden_need_score`、letter_writer 隐性原因与 dream 快照（不足输出 `unknown` 不渲染）。管理面见“工单 S 系列开关接入管理面”，下一轮生效；关闭时行为与现状一致。观测：`GET /debug/user-hidden-state`（`scalar_views` / `evidence`）与 autonomy overflow Signal evidence 的 `hidden_need_raw/gated/confidence`。

## Brief 204 Memory Event shadow recall

`event_shadow_recall.enabled` is exposed through the hot-reloaded feature flag
surface and defaults to false. The dedicated
`GET/PUT /settings/event-shadow-recall` endpoint manages bounded `uids` and
`char_ids` allowlists for grey rollout; these scopes may be enabled while the
global flag remains off. Shadow recall runs in parallel with the legacy read
path, records only event IDs and content-free metrics in `recall_trace`, and
never changes prompt injection or memory writes. Use
`GET /observability/memory-event-shadow-recall` (`state.read`) to inspect
status, budget, event/turn overlap and coverage, mapped/unmapped results,
semantic/lexical seed ordering, rejection, truncation, and timeout counters.
T7 also projects `recall_algorithm`, `lexical_index_ready`, `indexed_event_count`,
`semantic_status`, `derived_rejections` and `trace_ids_truncated` as content-free metadata.
The shared candidate reuses existing semantic and derived selection only after
complete canonical evidence admission. No new flag or threshold is
introduced; the Event Store-only primary candidate remains offline and does not
change the active prompt route. Writer-maintained lexical preparation happens
before traffic; querying never performs a cold corpus build.
`overlap_rate` remains an event-level compatibility alias, never a comparison
between episodic/vector IDs and ledger IDs. The same endpoint now includes
`retirement_draft`: denominators are mapped old events, residual unmapped
legacy, and non-disabled timeout/busy/cancelled calls. Draft thresholds stay
`pending_approval` and `used_as_gate` is always false. Turning the flag off or
clearing the allowlists immediately falls back to the legacy path after
config reload.

## Brief 158 TTS resource selection

The admin TTS status card queries `/tts-config?char_id=<logical-id>` and
`/tts-resources`. Responses expose the character's named-preset resolution and
logical authored voice resources without local filesystem paths. Preview calls
carry the selected character ID through the same `resolve_tts_config()` path as
real synthesis. Character preset binding remains owned by the existing
character asset-binding endpoint, so role inspection cannot overwrite global
TTS configuration.

## Brief 171 deployment mode and integration controls

`deployment.mode` is a process-owned enum with `local` as the compatibility
default and `remote_server` as the explicit server deployment mode. It is not
an admin hot-switch and is not accepted from owner-turn requests, prompts, or
models. The admin surface exposes only the read-only capability and preflight
projections:

- `GET /observability/deployment-capabilities` (`state.read`) reports logical
  enabled/disabled/online-required states and recent desktop WS ack time.
- `GET /system/deployment-preflight` (`state.read`) reports redacted topology
  and persistence checks; it does not scan ports or claim external tunnel,
  backup, HTTPS, or WSS health.

Remote mode disables server-local shutdown/sleep, exit signaling, filesystem
browsing, and desktop file fallbacks. Desktop actions require WS ack. Diary
mirror writes are a separate `diary.sync` capability and are not part of the
general admin settings surface.

## Brief 173 owner-turn API and admin observability

The admin navigation entry 「工具与连接 → 接口与部署」 is a read-only control
surface for the v1 owner-input contract, token metadata, receipt observability,
and deployment/diary summaries. It does not proxy chat, create a test turn, or
display token plaintext, request bodies, prompts, tool inputs/results, hashes, or
filesystem paths. Its receipt table reads `GET /observability/owner-turns` with
bounded filters and opaque cursor pagination; the endpoint requires `state.read`.

Deployment capability, preflight, desktop WS, and diary sync are shown as
separate signals. `configured`, `online`, `last_success_at`, and `E2E verified`
must not be collapsed into one health claim.

## Brief 163 Admin status and configuration UX

「系统状态」是只读摘要页：`/status` supplies runtime/data-environment basics;
`/model-presets`, `/proxy`, `/settings/relay`, `/scheduler/status`,
`/settings/feature-flags`, `/tts-config`, and the bounded error-log query supply
the remaining summaries. The logs page also exposes a separate admin-only
`GET /logs/runtime-warnings` window over WARNING+ JSONL (UTC start/end, level,
logger substring, offset/limit). It reports retention, truncated days, and
write/read faults; an unreadable rotated file is never shown as “no warnings”.
Clearing still only empties `error.log`. Desktop/mobile do not consume this
endpoint; no new client settings. Each card shows its current value, source, effective
scope, refresh result, and a conservative note when configuration does not prove
external health. Editing is routed to 「高级设置 → 运行配置」, 「高级设置 →
TTS 配置」, Model Routing, or Scheduler.

The runtime configuration page uses boolean controls for boolean flags, selects
for enums, and bounded numeric/range controls with units. It keeps the endpoint's
apply mode visible, including `restart_required` for `qq.enabled`. The TTS page
keeps character scope, named-preset binding, global fallback, logical authored
resource selectors, provider parameters, emotion tiers, preview, and call logs in
one independent editor. Provider keys are write-only; advanced key/value rows are
folded and boolean values use a selector rather than free text. Resource labels
are logical and redacted, with no local physical-path input. Preview success is
reported as synthesis success only, never as client playback or provider health.

## Brief 216 Memory Event control and effective state

The backend-only shadow recall and relation proposer remain disabled by default.
Runtime Configuration shows desired state, effective state, and apply mode. The
shadow card retains global, UID, and character allowlists and hot-reload result.
The proposer flag states that it writes unreviewed candidates only; Model Routing
shows the effective `event_edge_proposer` preset and model separately from the
feature flag. Effective states distinguish disabled, no eligible scope, running,
schema blocked, route blocked, and enabled but not yet run.

The Memory Event evidence page consumes the existing `state.read` endpoints and
shows aggregate calls, budgets, source filtering, failures, timeouts, coverage,
latest-run evidence, and a pending retirement draft. Empty evidence is labelled
`未运行`, never healthy. No prompt, body, event ID, token text, or local path is
projected. Desktop and mobile clients do not add settings or consume these
backend diagnostics. Existing owner-turn, Agent Runtime, autonomy, proactive,
action, mail, and API ledgers keep their own endpoints; I does not add a
universal ledger.

## Brief 217 EventContext observer

`event_context_observer.mode` is a hot-reloaded admin runtime-config control with
`disabled` as the default. `GET`/`PUT /settings/event-context-observer` require
`admin`; `observe` records content-free traces, while `enforcing` is accepted
only when the durable S1 sample gate has at least 200 committed canonical turns
and 100 accepted stimuli with no hard identity/orphan failures. Otherwise the
endpoint returns readiness gaps and leaves the mode unchanged. `GET /observability/event-context` requires `state.read` and
returns only desired/effective/run state, aggregate counters, latency buckets,
and redacted status codes. It never returns source text, complete IDs, user IDs,
or media data. No desktop/mobile setting or protocol is introduced.
## Brief 228 character document retention

`character_document_library.retain_raw_uploads` is an admin-only deployment
configuration switch and defaults to `false`. It is read during upload import;
there is no desktop/mobile setting or hot-reload endpoint. Observability reports
effective retention counts without content, raw bytes, or filesystem paths.

## Brief 217 EventContext readiness repair

The observer remains backend-only and defaults to `disabled`. Its read projection
now includes startup ledger readiness, persistent chain linkage, and latency
percentiles. Enabling `observe` reruns existing-ledger initialization and returns
503 without changing config if a ledger fails or the bounded scan truncates.

## Brief 229 Agent Runtime architecture contract

Brief 229 only freezes the future Clock/Trigger, Task, Agent, Capability, and Interaction plane
boundaries. The Agent plane is the same character's durable/specialized 副链 lifecycle layer, not a
second agent. It adds no setting, endpoint, worker, client control, or capability. Existing autonomy,
scheduler, tool, deployment, and EventContext controls retain their current ownership and semantics.
Future Briefs 230-237 must add configured/effective/runtime-observed controls in the same change as
each implemented task or capability; clients must not infer availability from existing tool names,
and must not infer that a capability is unavailable on the foreground 主链 merely because it also
has a durable 副链 path.

Brief 237 closes legacy scheduler execution lanes: due schedules use the normal Reality interaction
adapter, the reminder JSON fallback is retired, and manual direct-trigger execution is unavailable.
Task cancellation is admin-only via the metadata endpoint in the interface catalog.

Work order 256 B is current for backend/external read effective state. Historical sentence
above remains true for Brief 229 itself. See
[character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md).
`fs_access.backend_read` defaults on unless explicitly `false`; `external_read` follows the
new key or legacy `enabled`. `allow_roots` are discovery hints, not the sole admission for
ordinary external files. Whole `data/` deny and substring `deny_names` are retired for fs
reads. `GET /observability/backend-read` (`state.read`) reports configured/effective,
blocking reasons, redaction version and counts; no file body, secret, or full path.
Self space is H current: default grant, admin revoke, quotas in `self_access`
(including `agent_md_chars`, default 2000 / hard 4000), tools `self_*` plus thin
`read_toy_file`/`write_toy_file` self-relative compatibility entry in category `info`, observability
`GET /observability/character-self` (`state.read`) with remaining quota, grant
revision, file counts, AGENT.md inject status (no body), legacy toy ownership
and recent op metadata; no private notes. `toy_autogrow.enabled` remains the
character habit switch; its cooldown is owner+char scoped in self meta. Reminders are H current: tools
`list/get/add/update/cancel/restore_reminder` write Runtime schedules for the
frozen character; `GET /observability/character-reminders` (`state.read`) is
metadata-only; legacy JSON live readers and maintenance fallbacks are retired. Agent-task
lifecycle observation reuses the existing metadata-only `GET /observability/agent-runtime-tasks`.
`agent_tasks.enabled` is the separate, default-off admission gate for the F worker.
`start_agent_task/get_agent_task/cancel_agent_task` use the frozen owner+character
principal and a server-defined `workspace_manifests.<workspace_id>` revision/expiry. A
manifest narrows operations to `read/create/update/run`; it cannot add an operation
disabled by `workspace_access` or `process_runner`. Chat tool visibility grants no
autonomy authority: autonomy also requires its existing explicit tool allowlist,
character capability, deployment gate, and the same manifest. `max_steps`,
`max_seconds`, `max_tokens`, and `max_concurrent_per_character` are hard-capped by
the worker. The worker makes one routed model call, so token capping is also its
current cost bound; no currency estimate is exposed because presets have no pricing
metadata. Task receipt observation remains metadata-only; private goals, bounded
input text, model plans, and command output stay in the Agent-task payload store.

`workspace_access` roots now also accept `{id, path}` entries. Legacy string roots
retain compatibility IDs (`default`, `workspace-2`, ...). Process/browser behavior
is otherwise unchanged and model-facing reads/outputs reuse the same redaction service.

## Brief 232 Agent Work Sessions

Agent Work Sessions are backend-only and have no client setting. They are the same character's
durable/specialized 副链 sessions, not a second acting subject. The scheduler's
`inner_diary_write` maintenance task uses the Reality Task Manager plus the independent
`work_session_id` store. `GET /observability/agent-runtime-work-sessions` exposes bounded lifecycle,
artifact-kind, digest, and error metadata only; it never exposes work context, prompts, diary正文, or
paths. `daily_journal` remains governed by the existing autonomy signal controls.
A failed session may be explicitly retried while its task is queued, or while a
claimed worker already holds a valid lease for that same task. If that day's
Reality task is already terminal and the diary file is still missing, the next
scheduler tick mints a fresh task instead of reusing the exhausted key.

`backfill_diary` is an owner-private info write tool (`tools.backfill_diary.enabled`，默认启用)
that reuses the same authored_diary Work Session, fact/feeling generator, and
`authored_diary:{char_id}:{date}` lock. Local time 23:00 onwards may backfill today;
yesterday may be backfilled all day. Existing files, including empty files, are never
overwritten. Missing records are not invented. Desktop/mobile keep consuming the existing
diary and chat interfaces; there is no new protocol or settings UI. Observation reuses
Agent Runtime task / work-session read endpoints and the existing diary read tools.

## Brief 233 workspace capability

`workspace_access` is a local deployment capability with explicit roots and independent read/list/create/
update/delete permissions. It defaults disabled and is unavailable in `remote_server` mode. Limits are
bounded by file bytes, aggregate bytes, concurrent operations, read characters, and listing entries.
The backend adapter rejects project data, symlinks, and sensitive names; mutating operations use the
Reality Task Manager receipt boundary with `causation_ref.kind=tool_request` (request fingerprint),
not `reality_turn`. The current control surface is backend configuration, the
generic admin feature-flag control, and read-only `GET /observability/agent-runtime-workspace` plus
Task receipt observation; no desktop/mobile setting or protocol is introduced until a client consumes
workspace results.

## Brief 234 process runner capability

`process_runner.enabled` is a local-only, default-off capability. It executes only allowlisted
program types already inside a configured `workspace_access` root, accepts structured argument
arrays, never invokes a shell, and keeps network disabled. `process_runner.limits` bounds wall time,
CPU, memory, process count, and captured output. The effective redacted state and task outcomes are
available from `GET /observability/agent-runtime-processes` with `state.read`; `remote_server`
always disables execution. Desktop and mobile do not yet expose a task/result control surface.

## Brief 239 browser worker confirmation hardening

Brief 239 binds each task to a normalized `http/https` URL (fragment removed, query retained),
operation, typed bounded parameters, Reality principal, and Workspace path digest. The server
stores only a `browser-request.v1` fingerprint and safe summaries; substitutions fail before claim

Browser policy and task control are owned by the backend admin surface. The admin-only
`GET/PUT /settings/agent-runtime-browser` contract edits the local allowlist, worker adapter,
bounded limits, and upload/download switches; task creation and confirmation use the same
backend-owned owner/character scope. Desktop clients do not expose browser task submission or
require a manually entered `botUserId`.
with `task_request_mismatch`. High-risk confirmation is a one-shot state transition, while raw
queries, paths, profiles, credentials, and page payloads stay out of receipts and observability.

`browser.enabled` is an opt-in local capability and remains disabled by default. Explicit
`allowed_domains`, bounded page limits, and an optional reviewed Playwright adapter are required.
Each task runs in a private profile and uses Reality Task Manager receipts; credentials, cookies,
headers, profile paths, URLs, and page source are excluded from observations. High-risk operations
park in `waiting_confirm`; pause, cancel, timeout, browser disconnect, and unknown results are
durably represented. Downloads and uploads must use the Workspace capability. The browser
observability endpoint exposes only effective state, limits, worker health, and aggregate counters.

The backend admin surface is the sole configuration and submission control plane. The former
`/agent-runtime-browser/*` owner-bridge routes and `GET /observability/agent-runtime-browser` had
no current Emerald-client source callers after Brief 72 removed the Tauri commands, so the routes,
legacy request schema, and duplicate serialization have been retired. The three-repository catalog
and OpenAPI assertions record the deletion. The remaining settings/task projections do not return
URL/query, cookie, token, profile path, page body, or raw params in receipts/observability.
## Image upload OCR routing

Model Routing exposes named image connections (`GET /image-presets`,
`PUT/DELETE /image-presets/presets/{name}`, `PUT /image-presets/routes`) plus
legacy `GET/PUT /image-recognition` for the OCR slot and chat-upload mode.
Purpose rows pick any saved connection. GLM Layout Parsing uses an exact Endpoint
URL; OpenAI Chat Completions uses a Base URL. Keys are write-only; blank saves
preserve keys. Ready is not tested. Runtime metadata uses
`/observability/api-calls?caller=image_ocr` (`state.read`). Desktop/mobile keep
`/upload/ingest`; screen automation never inherits OCR.

## Forced streaming compatibility (2026-09-09)

2026-11-15: The admin Preset editor also exposes `stream_compatibility` (`strict` by default,
optional `openlux`) and `protocol_recovery` (`off` by default, optional `fallback` or
`nonstream_then_fallback`). Existing admin GET/PUT model configuration hot reloads both and
returns effective defaults; non-default policies require Chat Completions. `openlux` also
deduplicates a complete tool snapshot under the same terminal event ID only when every tool
index, ID, name, argument string and signature metadata matches the assembled calls exactly.
It retains the first copy and never replays an action. It also buffers the observed per-tool
terminal packets (same event, one complete function per packet, distinct tool IDs, reused index
zero) until the same event's empty outer stop trailer arrives. Incomplete packets or missing
outer stop fail the entire group before dispatch. Strict mode is unchanged. Turning them off
restores strict trailer parsing and the existing protocol-error behavior. Recovery applies to
buffered create calls before tool results exist: at most one nonstream attempt and one configured
fallback within the existing time budget. Completed tool receipts prohibit automatic replay,
including after prompt conversion. API-call observability retains the failed primary and each
recovery/fallback attempt. No new scope or desktop/mobile setting is needed. Chromium hard-refresh
verification completed for defaults, saving, reopening, disabling and credential preservation
through the actual admin API. See [model-presets.md](model-presets.md) for the exact parser boundary
and live-probe evidence limits.

`model_presets.presets.<name>.force_stream` defaults to false. The admin Preset editor exposes it through existing admin-only GET/PUT model configuration with hot reload. Chat Completions only; unsupported protocol combinations are rejected. The selected preset governs both tool decisions and final generation for all channels. Clients do not duplicate this setting or request extra scopes. Request snapshots expose the actual stream flag. Browser verification is incomplete: this session provides no Browser execution tool. JS syntax and focused API/protocol regressions provide alternative validation; real gateway verification remains observe.


## 设置重整：角色模型只读状态（2026-09-10）

角色模型绑定 GET/PATCH 返回追加 `resolved_chat_model`、`global_profile`、
`binding_source`、`chat_configured`。不返回密钥或连接地址；配置齐全不代表网络测试成功。
清除绑定仍发送 `model_routing: null`，返回当前全局方案和实际模型。
全局生效投影已修正角色开启多步工具循环覆盖全局默认关闭时的错误展示。

## 设置重整（Brief 242，2026-09-10）

当前管理面一级导航为概览、功能与行为、服务配置、创作、观测、运维与调试。
功能页区分全局配置、工具执行许可和后端 effective state，支持搜索；调度、自主活动、
语音和工具各自进入真实细分页。服务首页只展示配置状态，未知与未配置分开，配置齐全
不证明连通性；模型、向量、邮件、日记、代理分别编辑。

角色模型/声音/形象绑定位于服务配置；模型重置仍为 PATCH 的 `model_routing:null`，
纯文本卡在 UI 中只读。创作页可保存 Reality 世界书/提示词启用组合，上传或恢复角色头像。
对话模式、风格、分条、思考、多步工具调用在对话设置；消融、请求快照和自主测试入队
在生成调试，完整自主提示词也移至该页。观测首页按排查任务分组，调用记录显示时间、
状态、调用方、模型、失败类别及耗时，支持筛选，原始详情按需展开。语音入口限定 caller=tts。

工单 285：Reality 注入按六个来源区块集中排列，生成调试仍按原叶层消融和展示正文。
旧 `perception_block_disabled` 保持有效，待确认动作/接续数据移至 `1.4_perception`，
可通过既有消融接口单独关闭；角色规则不再承载此数据。没有新增 config 开关或客户端设置。

工单 286：真实性边界前置；mid_term 投影排除本轮历史已覆盖回合并有界逐条标时。
破限条目存在同 ID 的 stems 副本时，管理面 EntryManager 的正文、layer 和关闭状态优先，
防止已关闭条目被旧预设副本继续注入。独立 ID 不受此覆盖规则影响，现有 scope/API 不变。

工单 287 A：HDS 的角色读取许可也控制实时心率prompt投影，接收龄超过30秒即不注入。
复用现有HDS设置和状态端点，不新增开关。真实设备持续发送/实际模型理解尚待在线验收。

桌面只保留界面、连接、本机采集同意、播放、活动/桌宠交互和当前角色切换；当前角色
模型状态只读。Activity 外观并入聊天偏好，原五个偏好 key 不变。后端 scope、REST 写入
路径、配置锁、WS/poll/ack/TTL 与发送链未改变，没有新增存储或客户端权限判断。
`chat_configured` 对兼容协议允许无密钥连接，对原生 Anthropic 保留密钥检查；仍不表示
上游已测试。旧 REST/IPC 包装保留给其他调用方，旧独立偏好组件已删除。

验证：后端相关 UI/API 89 项通过；桌面相关 Vitest 40 项、TypeScript、生产构建通过。
Playwright 加载真实管理面资源并清缓存，18 个新页、中英文切换、搜索、重置、开关和
资产组合写请求通过；桌面真实 React 组件的阅读保持、角色切换、未知状态、聚焦刷新、
失败重试通过。浏览器 API/IPC 使用夹具，未修改生产配置。
`observe`：真实 Tauri 原生窗口与真实上游连通性未验收；手机未做设备回归，本次未修改
其设置调用、HTTP/WS、Flutter/Android、relay 或通知路径。不得把夹具结果当作实机结果。

## 模型目录发现（2026-09-11）

管理面「模型连接」编辑框提供获取可用模型、选择和手填。admin-only
`POST /model-presets/discover` 接收 base_url、api_key、preset_name（可选）、
api_protocol、anthropic_auth_mode；use_base_model 可引用基础模型连接。
空 key 仅在目录地址与已保存连接相同时复用密钥。请求不会保存或修改配置。
根 URL 映射 /v1/models；已有版本/代理路径保留，完整生成端点替换为 /models。
返回 status、models，成功可含 has_more；不支持、空目录、鉴权、格式、网络和超时
分别返回状态，均保留手填。目录不验证生成协议、工具能力或实际生成可用性。
管理面是唯一编辑入口，双端仍消费既有 routing profile，无需新增客户端设置。
本地 36 项回归通过，真实静态资源浏览器清缓存刷新验证了选择与手填降级；
远端目录响应在浏览器测试中模拟，真实中转可用性属于 observe。
## 聊天回合思考读取（2026-09-11）

`current`：GET `/chat/turns/{turn_id}/reasoning` 要求 memory.read，标准 desktop/mobile
profile 可读取已关联的 Reality owner 回合，返回 available/entries（含 parts）。
桌面/手机共享 owner 入口在生成期间关联调用，工具循环子任务同样关联，post-process
前停止采集关联，防止后台思考串入；关联失败不影响回复。旧归档不推测关联。
原 admin-only 全局归档接口不变。无新增生成开关，不修改正文、WS、poll、ack 或 TTL。
`roadmap`：客户端按气泡展示和真机验收、QQ/主动消息/Dream/Stage 回合关联。
前端工单见 cc-tasks/244-frontend-reasoning-handoff.md；按用户要求未跨仓修改。
## 角色心声文风（2026-09-11）

current：管理面「模型连接与分工」通过既有 GET/POST /settings/thinking（persona）控制
总开关、mode、character_voice（默认 true、随 thinking.enabled 生效）、独白预算、主动消息
和 display_prefer_monologue（默认 true，只改气泡顺序：有独白先显示独白）。
开关（生成思考 / 角色心声 / 应用于主动消息 / 气泡优先显示前置独白）用 `admin-toolbar` +
`checkbox-row` 分组，方式与独白预算单独一组 `field`，仍一次保存，不逐项 PATCH。
思考卡片只读展示当前角色实际生效的前置独白路由（profile / 主 Preset / 兜底 Preset / 继承来源 / 启用状态）
与最近一次独白状态；native 使用 chat preset，auto 说明实际解析。角色固定绑定时标明覆盖，
不把正在编辑的 profile 报成当前生效方案。GET 附加 `monologue_route` / `last_monologue` 为脱敏元数据，
不返回独白正文，桌面/手机不新增设置或权限。
「聊天方式与思考」只留跳转。voice_preview 给出当前拼接提示、
情绪/稳定变体和 enabled/effective/blocking_reason；output_guaranteed=false 明确其只是通用
提示引导。native 不增加 LLM 调用，monologue 复用已有前置调用。可能影响最终回复。
桌面只控制本地显示，不新增设置；手机思考展开 UI 仍 roadmap。见 [thinking-voice.md](thinking-voice.md)。

## IME v2 接收预备（2026-09-11，历史条目）

`current`：POST `/v1/ime/drafts`（sensor.write）按设备 token label + id + revision
事务覆盖完整草稿；默认 ime_ingest.enabled=false，通过 feature-flags 的 ime_ingest
控制。admin-only GET `/observability/ime-drafts` 提供三小时内原始字段与 effective 状态。
独立 inbox 不接入 LLM/记忆/任务/广播；原 sensor、聊天、WS、ack、TTL 不变。
`observe`：尚未启用真实 IME 传输；私网 HTTPS、证书与设备配对需部署验证。
只读核对输入法真实 v2 代码，未跨仓修改。详细协议与限制见 docs/ime-ingest.md。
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

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
`local_service` 开启后由后端启动、检查和回收固定版本本地服务；安装/扫码是 admin-only 操作，
GET 返回 installed/state/login_status/install_error 等只读状态。客户端只展示控制面，不自行启动进程。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/xiaohongshu-reader.md。
`current`：本地 Docker 服务已部署、扫码登录并开启配置；用户分享正文、图片识别及10条评论样本实测成功。新增单进程串行与15–25秒冷却、拒绝后5分钟退避；配置查询提供 busy/cooldown_seconds。`observe`：运行中后端重启加载新代码及原生聊天验收。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## Model probe diagnostics (2026-09-11)

Admin-only preset test now uses 256 output tokens, a 30-second total budget and zero SDK retries. It returns category, safe error/hint, HTTP status, error type, declared protocol and request path. Provider bodies and credentials are never echoed; UI uses textContent. Empty visible output is a warning rather than evidence of working conversation. Network/TLS/timeout, authentication, quota, endpoint/model, rejected parameters and response schema are distinguished.

Validation: 69 related tests passed; cache-cleared Chromium Model Routing test rendered quota/protocol/status guidance. Live bounded probes succeeded for the configured Grok Responses and Gemini Chat Completions presets; another relay returned HTTP 403 INSUFFICIENT_BALANCE. No protocol/routing setting was changed. This is unrelated to desktop/device WS protocols. Native clients continue to open the backend management UI; no new local settings or secrets.


## Life records v1 backend (2026-09-11)

current: /life-records capabilities/sync/list/detail/observability are implemented with dedicated life_records scope (mobile profile), transactional images/jobs/receipts, revisions/tombstones, bounded snapshot pagination, asynchronous OCR/vision, correction locks and owner-only read_life_records tool. Admin Service Configuration owns switches, effective recognition, task/device/audit observation and failed-task retry. See backend docs/life-records.md and brief 245. No changes to chat/poll/ack, notifications or payment.

observe: physical phone/network/Doze and live image-model end-to-end validation remain open. Backend tests include atomic retry, edits versus recognition, deletion, scopes, decimals, snapshot pagination and worker recovery; 72 initial scope/store tests and 39 focused/mobile regressions passed. Android LifeRecords/security/credential targeted task succeeded (cached unit-test output). Admin browser hard refresh used real isolated API. Desktop native record UI and original-image refetch remain roadmap.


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
now forwards when desktop WS is connected). roadmap: mobile tool chain UI and full unbounded
historical tool receipts. Client evidence: docs/tool-activity-2026-09-12.md in the desktop repository.

## Autonomy XML compatibility and cadence (2026-09-12, partial)
Autonomy opts into existing XML tool encoding in chat_turn; ordinary native-only callers keep
strict FC semantics. Parsed tools remain bounded by the exposed names; private prose never sends.
Existing run.events now retain safe evaluation_error/error_type metadata. No new store or scope.
Runtime settings were updated through admin APIs and read back: interval 30 minutes, 96 evaluations/day,
global proactive gap 45 minutes; daily talk cap 16 and evaluation minimum interval 15 minutes unchanged.
open: restart backend to activate code and observe real delivery/circuit recovery. No real test message sent.
Screenshot planning remains separate: desktop visual sampling is shadow-only and local consent is off;
mobile offers a text snapshot, not this requested on-demand image capture. See desktop docs/proactivity-2026-09-12.md.

## 生活记录描述与路由（2026-09-12）

后端 /settings/life-records 管理同步、后台同步、角色只读、原图保留；饮食/购物车固定 vision，账单固定独立 OCR，连接仍在模型页编辑。/life-records/capabilities 与设置观测逐分类返回 recognition_routes；普通聊天图片用途选择不影响生活记录。管理面显示任务状态和逐条重试按钮，技术台账折叠。手机展示独立图片描述与用户备注，不复制模型配置。角色查询原开关生效，用户备注优先；桌面经管理面配置，原生生活记录列表仍为 roadmap。

## 管理面样式定稿实施（2026-09-12）

灰绿状态色、中性按钮、分隔线设置区、复杂表单折叠及 JSON 填表已接入；观测与工具页复用现有 state.read 全局状态表。原保存 API、客户端管理面 bridge 和手机消费路径不变。
current / open / roadmap / observe 与验证证据见 [admin-design-implementation.md](admin-design-implementation.md)。
roadmap：逐请求的视觉、权限、队列、发送、ack/TTL 尚未合并入十类全局状态表，不能据此宣称端到端链路全部可观测。observe：原生容器与真实服务未联调。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

工单 253.6：语音页「语音合成与声音（TTS、STT）」提供 STT 命名连接、voice_message 用途和默认关闭的感知开关。GET/PUT /stt-presets* 为 admin；客户端仅传音频和短期凭据，不维护后端权限副本。完整兼容、有效状态和超时语义见 [audio-perception.md](audio-perception.md)。

## Brief 256 G: character file and Agent-task effective state

The admin call-records page now links to
`GET /observability/character-file-autonomy` (`state.read`). The projection
combines backend/external read, character self, and Agent-task configured/effective
state, blocking reasons, quotas, grant revisions, and redaction version. Agent-task
execution remains default-off under `agent_tasks.enabled`; each workspace also
needs a live server-defined manifest. Desktop and mobile gain no setting or
confirmation field. An absent grant is reported as waiting for admin approval.

## Brief 259 history reconciliation inventory

`GET /observability/memory-history-inventory?uid=...&char_id=...` (`state.read`)
returns a versioned, content-free inventory of the scoped history stores. It is
strictly read-only: it does not initialize stores, create migration state,
invoke a model, or change production memory. The inventory reports source
counts, byte totals, ingest time ranges, separate evidence/derived/archive
denominators, lineage-missing counts, estimated tokens, and a 30-day first-night
candidate cut versus remaining history. Independent experience counts stay
`unknown` until a later semantic pass. Metadata revisions still let a separately
authorized batch manifest detect source changes before retrying. Background
consolidation continues to use the existing
`memory_consolidation.background_preset`; set it to the configured cheap
`grok-see` preset for bulk work.

## Brief 258 memory dossier consolidation

`config.yaml:memory_consolidation` is the backend authority. It is default-off.
The admin page writes it through `PATCH /settings/memory-consolidation` (`admin`)
and can start, stop, pause, resume, revoke, or explicitly resolve unverified
scope outcomes through `POST /memory-consolidation/control` (`admin`). Revocation
increments `grant_revision`, disables new work, and causes any in-flight patch to
fail its commit-time authority check.

`GET /observability/memory-consolidation` (`state.read`) reports
configured/effective state, blocking reason, night window, limits and remaining
daily budgets, backoff, current batch, checkpoint, backlog, status counts and
hashed run/task/session identifiers. With `uid + char_id` it adds one Reality
scope; without them it returns only global state. Dossier text, evidence and
revision detail are excluded and require `memory.read` through
`GET /memory/dossiers*`.

The controls are backend-admin only. Desktop and mobile have no duplicated
switch, permission, protocol field, queue, acknowledgement or TTL change.

## Brief 259 history reconciliation

The read-only inventory is exposed at
`GET /observability/memory-history-inventory` (`state.read`). A persisted,
content-free store-level manifest and status ledger are created with
`POST /memory-history-reconciliation/manifest` and read through
`GET /observability/memory-history-reconciliation`. Creating a manifest also
seeds the scoped dossier `source_items` table with one pending receipt per
stable source identity; it never copies source prose. Status reports both
store-level counts and `source_item_counts`. Bounded claims mark a stably
ordered slice `running` with a recoverable lease; related dossiers are looked
up by evidence ID, not title. Bounded item receipts and processing reasons are
read with `GET /memory/history-source-items`
(`memory.read`). Admin pause/resume/dry-run uses
`POST /memory-history-reconciliation/control`; `action=calibrate` runs an
isolated same-character side-chain sample (latency, estimated tokens, retry
rate, structural quality flags, rate band with headroom) and freezes the
first-night priority range. It does not apply patches, enable the scheduler, or
admit production first-night. `action=freeze` pins the
manifest revision and that frozen range before apply, and `action=apply` additionally
requires a server-side verified offline snapshot path and a bounded batch size.
`action=admit` freezes production-admission artifacts: go-live date, timezone,
first-night manifest revision, range totals, character grant, preset,
call/token/cost hard budgets, morning stop, and verified-snapshot restore
strategy. It records 258 B–E, recovery drill, and spot-check as preconditions
and never enables the scheduler. Isolated calibration freeze is not admission.
`action=run` is the explicit first-night runner: it additionally requires the
frozen manifest revision, a verified snapshot, a matching admission record, and
a stop deadline no later than the admitted morning cutoff, then returns a
metadata-only closeout report. Dossier passes go through
`run_operator_pass`, which bypasses only scheduler enablement and the night
window; it never flips `memory_consolidation.enabled` or sends a conversation
message. A later claimed attempt reopens a failed work session for the same
task, and the maintenance request keeps a user turn. After a terminal failed
first-night task, a later operator pass opens a new claimable task; leftover
dossier backlog is not treated as understood. Conservation checks after each batch stop that batch on count/revision
regression while leaving other scopes untouched. Status exposes `last_closeout`
and combinable `source_item_outcomes`; excluded/deferred are never treated as
understood. It is never invoked by the scheduler automatically. The apply path
is default-off at the operational level and is not a production rollout switch.

The current adapter applies the existing event-log migration in bounded
batches. When `consolidate=true` (the admin apply default), it then admits one
same-scope dossier pass through the existing `memory.consolidation` capability,
pinned to the configured cheap `便宜小模型grok-see` preset. Other historical
derived historical stores may be closed only as `evidence_only` when the
provider is unavailable; this is not semantic calibration or an active dossier
conclusion. The verified offline snapshot and recovery drill are recorded
outside this control surface. Isolated calibration may freeze a first-night
range from inventory; that freeze is not production admission. Production
admission may freeze go-live artifacts after 258 B–E, recovery, and
spot-check; it still does not run first-night. Isolated tests now cover the
operator-pass bypass, conservation stop, incremental watermark and closeout
denominator. No production snapshot, first-night apply, or morning closeout
has been performed in this slice.

When the configured provider is unavailable, admin may explicitly use
`action=evidence_only` with a non-empty `reason`. This closes only the
processing receipt as `evidence_only`; it creates no dossier fact or inference
and does not alter source evidence. Provider timeout remains observable in the
consolidation task and work-session status.
# HDS 本地心率接收

`GET/PUT /settings/hds-local`（`admin`）由调度器管理页读写本机 `config.yaml`
中的 `enabled`、`port`、`source_mode`、`interface`、`allowed_subnets`。
默认关闭；自动模式按选中网卡实时发现地址和网段，不保存当前 IP。
开关启用或端口变更需要重启后端；来源网段变化即时生效。独立 HTTP 接收端口不走代理；
`GET /watch/hds-local`（`state.read`）只读显示留存样本和最近接收状态。
此功能不提供桌面或手机设置入口。
实机 HDS 普通 IP 输入只填当前网卡 IP（不含协议、端口和斜线），关闭 Advanced IP entry；
该模式使用默认 3476 端口。接收端会确认并忽略非心率的 motion/calories 报文，
仅留存 `heartRate:<bpm>` 样本。

## 工单 S2 StatePacket 影子模式

`state_composer.shadow`（`enabled` 默认 false，`uids` / `char_ids` 灰度名单，语义同
`event_shadow_recall`）在 `build_prompt()` 之后记录每轮各 prompt 层的来源、authority、
字符数、reason 与 item id，写入 recall_trace 同级的 `state_packet/{date}.jsonl`。
关闭时不计算；不改变 prompt。观测：`GET /observability/state-packet`（`state.read`）。

## 工单 S3 Dossier 解释权收拢

`memory_dossiers.prompt_injection`（默认 true）：false 时 `6b_memory_dossiers` 不注入且不触发
对 episodic / event_search 的抑制；dossier 工具与夜间 worker 不受影响。
`memory_dossiers.suppression`（`global` 默认 | `overlap`）：`global` 为 dossier 有文本即整体清空旧召回
（现状）；`overlap` 只移除与本轮 dossier 引用证据（event id）有交集的 episodic 项。event_search 命中拿不到
event id 时整体抑制并在 recall_trace `dossier_suppression.suppression_fallback` 标记。观测：
`GET /observe/recall/{uid}` 的 `dossier_suppression`（mode / removed_episode_ids / removed_event_ids / kept_count）。

## 工单 S 系列开关接入管理面（状态权威）

`GET/PUT /settings/state-authority`（`admin` scope，热生效，写 config.yaml 后 `reload_config()`）统一管理：
`state_composer.shadow`（enabled / uids / char_ids，观察用，默认关）、`memory_dossiers.suppression`（`global|overlap`，默认 global）、
`memory_dossiers.prompt_injection`（默认 true）、`hidden_state.confidence_gating`（默认 false）与 `hidden_state.min_confidence`（0~1，默认 0.3；
confidence 是估计的可信度而非强度）、`recall.semantic_min_similarity`（0~1，默认 0 = 不过滤，页面放“高级设置”）。取值非法返回 422。
页面位置：管理面「运行配置」页“状态权威与记忆解释开关”卡片。所有默认值保持现状，关闭/恢复默认即回到现状。
上方 S2 / S3 / S5b 小节中“无管理面开关”的描述以本节为准。

小红书续读工具已接入同一控制面，具体统计、缓存、限额及远端分页边界见 [续读合同](xiaohongshu-continuation.md)。


271：管理面新增「消息分发与客户端设置」，集中客户端开关、QQ/微信连接与手机唤醒。`GET/PUT /settings/clients`（admin）热更新桌面/手机入口与投递开关，缺省开启，关闭不删除队列；QQ 开关及 host/port 保存后热启停 / 重连，返回实际连接状态，standalone 仍阻断。不改变客户端协议；真实设备投递验收仍为 observe。详见 [客户端分发设置](client-distribution-settings.md)。

<!-- qzone-272-control-surface -->
QQ 空间控制：消息分发与客户端设置 → QQ 空间卡片，`GET/PUT /settings/qzone`（admin）热更新启用、写操作、桥地址、write-only Token、预期账号与角色白名单；默认关，关闭只停止空间能力。`POST /settings/qzone/probe` 只读验登录，`login-cookie` / `sync-napcat-cookie` 更新桥登录；`GET /observability/qzone`（state.read）返回脱敏进程计数与最后状态。没有新增桌面/手机设置；见 [qzone-integration.md](qzone-integration.md)。

<!-- qzone-273-control-surface -->
273：同一卡片新增事件开关（默认关）、关注 QQ（空默认主用户 QQ）、收到回复（默认开，依赖事件总开关）、轮询间隔（默认 120 秒，60–3600）、自主评论/回复/点赞（默认关，依赖写总开关）。关闭回到按需工具，不触发主动机会；首次/换来源只建基线，热更新撤销旧候选。`GET /observability/qzone` 增加活动角色持久事件元数据；管理面显示有效关注、扫描状态、入队与去重。自主工具沿原 autonomy 矩阵显式禁用优先，不开放自主发布/删除。完整边界见 [空间事件](qzone-integration.md#273空间事件--主动机会)。
<!-- minecraft-274-control-surface -->
275：Minecraft 共玩增加 `reaction_enabled` 默认false、每会话120次、间隔5秒；同页快速模型选择与模型路由页 `minecraft_reaction` 共用生效profile。接口严格校验预设与profile，不另存游戏模型；修改路由关闭会话。靠近/持续陪伴/跟随保护从管理页显式开启，保护需 `allow_defend`。
274 D：`allow_mining` 默认 false，管理面热更新并撤销旧会话。`collect_iron` 参数 count/radius 均为 1–8 整数，最多120秒，限定当前会话的可见铁矿；不探索地下、不跨重启恢复。观测提供采集阶段、数量、回执与最近模型延迟，尚需真实采集验收。
274：管理面“Minecraft 共玩”通过 `GET/PUT /settings/minecraft`（admin）热更新总开关、
Docker 桥地址、游戏连接、owner UUID、拾取/PVE 权限及模型预算。默认关闭，拾取与防守默认关；
关闭停止活动连接，普通聊天不变。任何配置变化撤销当前会话，需显式重新开始。
`GET /observability/minecraft`（state.read）提供无聊天/坐标/账号内容的状态和动作回执；
`/activity/minecraft/*`（activity）提供显式会话、手动指令与活动内聊天。
凭据通过 ignored 本地文件注入，不回显；无桌面/手机设置入口，见 [Minecraft Activity](minecraft-activity.md)。

Minecraft建造：`minecraft.allow_building=false`，`GET/PUT /settings/minecraft`（admin）热更新并撤销会话；共玩页提供5×5小屋材料、显式整数坐标和停止按钮，80块用户材料，不拆块/续建。动作接口activity scope，只读回执placed/total由state.read观测。不涉及桌面/手机设置。

276：消息分发与客户端设置 → QQ 回复范围。`GET/PUT /settings/feature-flags`（admin）的 `qq_group` / `qq_other_users` 对应 `qq.group_enabled` / `qq.allow_other_users`，均默认 false、逐消息热读。关闭在解析及队列消费前拒绝输入，阻止状态、媒体和模型处理；群聊不受其他用户私聊开关控制。effective_state 返回 disabled / standalone-blocked / qq-disabled / enabled；enabled 仅表示配置准入，连接实际状态仍看 QQ 通道观测。QQ 总开关已由 startup supervisor 热启停，关闭同时撤销旧代回合投递。无桌面/手机协议变化。

263 A/B：模型连接与分工的 preset 协议新增 `systemone`，原生 Jev 当前可选 sensor_judge / detect_emotion / minecraft_reaction / ime_judge。API preset CRUD、profile CRUD、默认 preset 与运行时均校验兼容性；失败兜底只允许文本。profile 编辑显示实际协议与未配兜底失败语义提示；IME 还说明该文本预设用于通过后的开放文案，缺预设不入队，effective 返回 open_fields/open_fields_preset。连通性测试改用具名 choice，不做聊天 ping。`GET /observability/decisions`（state.read）显示无正文的近期原生判断，持久尝试复用既有 API 账本。无新的桌面/手机设置和接口。

263 C：probe 可选原生 Jev；管理面说明文本预设承担开放补参及不兼容 schema 的完整探针，未配文本不暗中选主模型。有效状态同样返回 open_fields/open_fields_preset。MCP relay 和 Path C 不切原生。

263 D：模型路由新增 letter_eval 与 invariants_relation 行（后者未映射沿用 summary），并允许 scenario_reconcile 原生 choice。各行 effective protocol 与失败文本兜底复用既有状态；信件正文、梦境观察提取与主回复仍是文本用途。未引入跨客户端字段。

## 文档笔记（281）

`read_document_notes` / `write_document_note` 复用既有工具开关与 capability 授权，后端 owner 私聊闸门和冻结角色作用域生效；无新配置。现有 `/observability/character-library`（state.read）增加每文档自动概要条数及角色笔记条数，不输出内容。桌面和手机无新设置字段，通过原工具链使用；详见 [document-reading.md](document-reading.md)。

### Temporary admin copy editing

The admin toolbar provides temporary text overrides and sidebar ordering, persisted in browser local storage. Export the edits before removing the editor so approved copy can be applied to source. These overrides do not change backend settings or API data. Global effective state is shown under system status; experimental observations group arbitration and spending intentions. Generation debugging is grouped under prompt inspection. User pronoun preferences are edited on the character page.

Approved operator text lives in `admin-copy.js`; it remains independent of the temporary editor. The current sidebar order is stored in the shell. New UI places tool presets/exposure and detailed tool configuration under Feature switches; only the feature-switch list edits global execution switches, while the tool table shows that state read-only. Conversation settings and service configuration are folded into Character behavior. Image recognition records live under Memory index; runtime signals and API compatibility live under Access credentials. Page introduction/related-navigation panels are removed.

The temporary editor additionally persists card order within each existing parent container. Drag a card heading after enabling editing; collapse buttons remain operational. Export includes `cards` alongside `text` and `order`. Stable module keys preserve order across fragment reloads; existing IDs, fields and save handlers move intact. Removing the editor requires retaining the approved copy projection and applying any newly exported card order to source.

Image records use the existing `GET /perception/visual-trace` (`state.read`) and sandbox-managed runtime ledger. VLM, OCR, chat uploads and cached reuse, image rereads, life-record recognition, camera/video calls, screen observation, phone automation, coplay fallback, Xiaohongshu image analysis and admin connection tests report actual results. Each row identifies source/model and result or failure state; sensitive observations and confirmation-stopped phone output omit content. Neither images nor request credentials are recorded. Rows cap result text at 12000 characters (explicit `truncated`), keep 30 days, and compact the log around a 16 MiB bound. These diagnostic results never feed prompt or long-term memory by this ledger. Existing recognition permissions, routes, camera loopback restriction and all lifecycle controls stay in effect; recording does not initiate any extra recognition call.


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。该段是284的表达基线；2026-10-25新增事件评价热开关、内在投影与观测，当前合同见 [affective-engine.md](affective-engine.md)。随机活动与成长等级控制仍不恢复。

QQ 发送模式：消息分发与客户端设置 → QQ 回复范围，qq.outbound_mode 默认 reply_only，admin PUT /settings/clients 的 qq_outbound_mode 可选 reply_only/muted/all；返回 outbound_mode、broadcast_enabled。all 恢复旧广播，muted 停止 QQ 消息而保留空间。空间同卡片新增 request_interval_seconds（默认3，1–60）、write_interval_seconds（默认60，10–3600），poll_interval_seconds 默认改600，现有显式值保留。GET /observability/qzone 的 pacing 返回进程内剩余冷却/退避及计数；无关闭节流选项，关闭空间仍回到无空间请求。

管理面「消息分发与客户端设置 → QQ · 空间说说与互动」的“自动扫描关注用户空间”控制 events_enabled。关闭停止周期扫描和空间事件候选；qzone_get_feeds/posts/comments 的自主按需读取不依赖该开关，仍需总开关、owner/角色授权、工具许可及主动性准入。只读模式关闭 write_enabled 与 autonomy_interactions_enabled，不改变桌面/手机协议。
# 288 日记源角色归属

后端日记源 `/settings/diary` 以 char_id 为键保存于 diary.by_character，管理页固定加载角色后保存并热重载。新角色没有源时只读自己的日记目录，旧全局 obsidian_path 不自动继承；旧值保留供人工归属。远程日记镜像及观测支持 char_id，日记注入使用同一角色桶。桌面本地目录另由客户端保存绑定角色，旧未绑定目录需重新选择。

## 框架提示词语言（291）

管理面登录后的语言菜单同时管理 `prompt_language: zh|en`（默认zh；切回zh恢复原中文框架）。`GET /settings/prompt-language`（persona）返回 language/effective_language/default；`POST`（admin）严格校验并原子保存、热重载。前端先保存后切换，失败恢复旧显示并报错；登录以服务端为准。所有后端聊天/主动链共享，桌面和手机没有独立设置。角色卡、历史及原始资料不翻译，不强制回复语言。详见 [prompt-language.md](prompt-language.md)。

292补齐陪玩与视觉辅助模型模板及工具结果失败提示，沿用同一设置，不增开关；视觉caption仍按既有合同输出中文，STT纯词表保持用户原文。既有游戏日志不重写，数据/权限/JSON枚举与路由不变。

## 事件情绪引擎（2026-10-25）

affective_engine.enabled 默认 true；管理面通用高级功能开关热保存，enabled / expression-only 表示实际消费模式。关闭恢复仅明确表达余韵，不删除事件。GET /mood/state（state.read）新增省略证据正文的 affect / 资格 / 状态；GET /mood/events（memory.read）返回有界来源与重评。Prompt 实际注入另查观测。模型沿 detect_emotion 路由发送后运行，旧单标签检测器已删除，硬件爱意探针仍复用路由。新控件与事件卡已接入「情绪·花园」，客户端无新的心理开关或状态写入者。完整合同见 [affective-engine.md](affective-engine.md)。

## 294 生图配置与提示词约束
管理面「模型连接与分工 → 图像生成」独立于 VLM/OCR。GET/PUT/DELETE `/image-gen-presets` 预设接口保留；新增 POST `/image-gen-presets/discover` 查询模型目录（目录可混有文本模型，允许手填），POST `/image-gen-presets/presets/{name}/test` 真实生成单图并丢弃图片（可能计费，不写聊天/记忆），PUT `/image-gen-presets/default-preset` 设置默认连接。全部 admin scope；密钥不回显，变更地址须重新提供密钥；全局默认仅在该角色可见连接中生效。
PUT `/image-gen-presets/prompt-constraints` 保存 `{selected, custom, presets}`。selected 为空不附加，`__custom__` 用手写内容，否则选命名预设；最多50项，每项4000字符。实际文生图与参考图编辑均在画面描述后附加当前用户约束，extra_params 不能覆盖 prompt。默认不附加；用户可随时选择、改写、另存或停用。
角色 asset-bindings.image_gen 为 list[str] 或 null：null 继承全局，[] 禁止生图，非空列表为白名单；角色调用时可选连接。配置完成不代表可调用：仍需启用生图总闸、角色允许 media 工具且使用 Path C function calling。真实服务费用/效果与实际设备仍需验收。

## 295 Runware与管理面登录
生图预设 provider_kind 新增 runware，使用用户配置的 Runware Native Models API（官方URL https://api.runware.ai/v1），POST任务数组。模型目录调用modelSearch，可填写搜索词并返回最多100条AIR ID，has_more表示仍有后续项；用户仍可手填模型。文生图/参考图分别用imageInference与inputs.seedImage，服务返回base64 PNG后沿原产物链交付；单次1图，沿用用户已选prompt约束。同步120秒预算，超时不自动重复付费请求，原OpenAI Images适配保留。密钥仅在私有配置，不回显上游错误正文。
管理登录改用/auth/whoami确认admin scope；10秒鉴权超时，自动/手动登录按代际隔离，后者取消前者。语言和首次配置检查最多8秒后台执行，不阻塞已通过鉴权的用户。401、权限不足、网络超时和HTTP错误分别展示。主题在head同步恢复，body挂载时继承首屏主题；公共管理静态资源gzip压缩，带版本号资源immutable缓存，HTML与无版本资源仍revalidate，API/WS/SSE不进入此压缩层。

## 296 高质量生图与低成本测试
生图预设新增 test_model、test_extra_params，仅用于管理面测试；配置后测试接口返回 configured_model/tested_model/same_model。低成本连接测试不代表高级模型生成已验证。角色只从已公开且白名单允许的模型中选型。管理面测试去除浏览器原生confirm依赖，按钮/行内反馈显示进度、成功或错误；模型目录显示可见选择框，仍允许手填，目录25秒、测试140秒前端预算。
provider_kind 新增 venice。Base URL为 https://api.venice.ai/api/v1，原生POST /image/generate，GET /models?type=image；填写完整/image/generate时保存为根地址。此适配暂不开放参考图。Runware高级编辑模型可在extra_params设置reference_input=referenceImages（适配器消费，不透传此选项）；扩散模型仍用seedImage。

角色侧 `generate_image` 的可选 `preset` 枚举仅包含公开、已配置且角色获准使用的连接名。没有符合条件的连接时不提供工具定义。省略参数时沿用当前默认选择。指定无效连接时返回可用连接提示，且不自动改用另一付费连接。

## 302 CU-05 Windows Computer Use 视觉定位

管理员通过「多模态管理 → 图像用途 → Computer Use · Windows 视觉定位」或 `PUT /image-presets/routes` 修改 `image_presets.routes.computer_use`。默认空值，关闭后仅使用 UI Automation。`GET /image-presets` 显示 `ready`、`transport_mode` 和 `blocking_reason`；`GET /computer-use/status` 另显示会话视觉状态及最近一次云端请求的结果、时延与尺寸。云端路由就绪后，桌面仍需在开启每次会话时勾选授权。

「看屏幕与操作电脑」通过 `PUT /computer-use/vision/settings`（`admin`）热更新 `computer_use.local_vision_timeout_s`（默认 18，范围 1–18 秒）和 `computer_use.cloud_vision_timeout_s`（默认 25，范围 1–25 秒）。修改对下一次步骤分发生效，状态端点显示当前有效值。总闸关闭即撤销会话；UIA 会话无须勾选云端截图。

## 301 CU-04 Windows Computer Use 授权与状态

`computer_use.enabled` 默认 `false`，管理面「看屏幕与操作电脑」通过 `PUT /settings/feature-flags` 热更新。有效状态为 `disabled`、`no-active-device` 或 `ready`。关闭后撤销桌面执行租约，普通聊天照常。桌面「偏好 → 系统设置」提供本机授权开关，开启后由角色选择窗口。授权无固定倒计时，关闭、紧急停止、锁屏或失去后端连接都会结束本机授权。主人现实私聊可通过普通探针或工具循环调用，继承 `desktop` 类别和角色权限。

管理面状态卡通过 `GET /computer-use/status` 展示授权范围、模型路由、当前或最近任务、动作数、平均步时延和最后错误。状态不含用户目标、输入内容、UIA 文本或截图。
