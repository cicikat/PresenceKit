# 设置作用域矩阵与全局默认 → 角色覆盖契约（工单 20261207-02）

状态：`current`（后端 02 施工落地）。跨仓公共契约只维护在本文件；桌面/手机只留指针。
作用域注册表代码权威：`core/feature_flag_scope.py`（`FLAG_SCOPE`，与管理面
`admin/routers/settings_feature_flags.FLAGS` 白名单由
`tests/test_feature_flag_character_scope.py` 逐项对齐守门）。

## 解析规则

1. **global**：部署级（通道、凭据相邻、设备/系统能力、鉴权策略、自管总闸）。
   只存全局 config，角色上下文保存被拒（422），防止全局保存伪装成角色保存。
2. **character**：能力/行为选择。解析顺序：角色显式覆盖
   （`feature_flag_overrides.<char_id>.<flag>`，版本键
   `feature_flag_overrides_version: 1`）→ 全局配置值 → 内置默认。
   显式 `false` 与未设置不同；删除覆盖即恢复继承。
3. effective state 在上述布尔解析之后，再叠加既有硬约束（服务端规则、
   设备权限、外部前提、remote 禁用等，见各开关 `effective_state`/
   `blocking_reason`）；未配置的外部前提显示未配置/待授权，不伪造可用。
4. 角色设置请求必须显式绑定目标：`GET/PUT /settings/feature-flags?char_id=`
   与请求体 `char_id`、`/admin/self-management` 的 `char_id`（query/body）。
   服务端用角色注册表校验，未知角色 422，绝不静默回退到 live active；
   自管接口未指定时保留原有入站解析。功能开关 GET/PUT 不传目标仍为**全局默认**，
   绝不解释成正在运行的角色；角色视图的共享项只读，必须显式切回全局。
5. 角色「可使用功能」与「可修改全局/其他角色配置」分离：角色覆盖只能由
   admin scope 写入自己绑定的角色条目，不能改全局默认、他人覆盖或共享凭据。

## 管理面板条件保存（v2-04）

- 功能开关、梦境设置、画像及短期历史在 HTTP 读取时返回不透明 ETag。面板携带
  原目标和 If-Match，按返回的修订继续编辑；实例/进程变化、目标变化或快照已更新
  时返回 412，保留当前草稿，重新读取后再决定。ETag 不授予权限，不替代鉴权。
- 功能开关、梦境、画像写入可用查询或正文指定角色；两处冲突时拒绝。旧客户端
  的明确目标普通写仍兼容，无修订时不提供并发保护。梦境与画像 HTTP 写入没有目标
  时返回 428；梦境只改下一场。旧清空画像及清理历史要求对应条件，合并清理额外核对
  X-Presence-History-Match，不能用画像的修订代替历史修订。
- 生效状态表按选中角色投影，未选择时展示运行实例。投影不是运行角色切换，
  也不会令尚未接入的角色开关自动生效。

## 消费者接线状态

- 已接线（运行时按角色解析）：`studio_spaces`（`core/tools/studio_space_tools`
  全部 space_* 工具闸门）、`self_wakeup`（`core/agent_runtime/self_wake`
  的工具发现、执行、建 Pin 及到期领取）、`goal_loop`（目标工具、建项、回执、调度、关联 Pin 和观测）。
  工具或工具组的显式禁用和用户授权仍独立生效。无角色上下文时沿用全局默认。
- 会话工作记忆与历史话题摘录已按角色解析，前者关闭时后者不生效。
- 其余 character 开关：覆盖已可经管理面读写并在端点返回 effective/source，
  运行时消费者仍读全局值，逐项接线为 `open` 后续项，不得宣称已隔离。
- tool loop 的全局默认与角色卡 `presence_ext.tool_loop` 覆盖是既有独立链
  （`core/tool_dispatcher.tool_loop_active`），不在本矩阵重复造第二套。

## 默认策略

- 无外部依赖且已实现的功能中，16 项已内置默认开（见矩阵「关/开」列中
  标注开者）：affective_engine、dream_impression_recall、fs_backend_read、
  goal_loop、logging_console_quiet、memory_incremental_digest、
  mobile_realtime、prompt_speaker_boundary、pseudo_stream、
  self_management、self_wakeup、session_working_memory、
  session_working_memory_anchor、studio_spaces、tool_preflight、
  unified_owner_auth。
- 其余默认关逐项理由：需外部凭据/服务/硬件/设备授权（矩阵「外部前提」
  列）、互斥或枚举型行为（如 task_routing_async_hint）、实验/冻结
  （event_edge_proposer、spend）、或会改变既有安装行为的
  记忆/召回策略（memory_consolidation 等）。本单**不翻转**任何既有内置
  默认：config 缺键对存量安装同样生效，翻转等于静默改变线上行为并可能
  扩大旧授权，违背工单「不静默扩大」约束；候选翻转清单留待仓库主人拍板
  （见施工 PROGRESS 的删除/决策 brief）。
- 已有用户显式关闭、角色覆盖与锁定不被新默认覆盖；本单无数据迁移：
  旧全局值原样成为全局默认，覆盖层从空开始，写入带版本键，可重入，
  回滚 = 删除 `feature_flag_overrides` 节（解析自动回到全局默认）。

## 权限差异来源（面板可解释项）

角色间实际权限差异来自：角色卡 `presence_ext`（tool_loop/主动禁用等）、
self-management 授权记录与锁定（按 uid/char_id 存储）、工具暴露配置
（tool_exposure path_a/path_c 与角色覆盖）、模型 preset 能力
（function_calling 等）、设备在线状态与部署模式（remote 禁用项）。
这些是合法差异来源；面板以 effective_state/blocking_reason 呈现，
不把差异一律视为 bug。

## 矩阵

| 开关 | 标签 | 存储（config 路径） | 作用域 | 内置默认 | 外部前提 | 消费者接线 |
|---|---|---|---|---|---|---|
| `finance_ingest` | 自动记账 | — | — | 2026-12-10 工单 D 删除 | — | — |
| `affective_engine` | 事件驱动的混合情绪与认知重评 | `affective_engine.enabled` | character | 开（内置默认） | 无 | 未接线（open） |
| `screen_observation` | 角色按需截图（电脑与手机） | `screen_observation.enabled` | global | 关（内置默认） | 设备本地授权 | — |
| `computer_use` | Windows Computer Use | `computer_use.enabled` | global | 关（内置默认） | 桌面本机授权 | — |
| `device_file_agent` | 本地文件 Agent | `device_file_agent.enabled` | global | 关（内置默认） | 桌面授权目录 | — |
| `sandbox` | 云沙盒子代理（第三层） | `sandbox.enabled` | global | 关（内置默认） | sandbox.provider/endpoint 配置 | — |
| `self_wakeup` | 角色自唤醒 Pin（自己给自己定闹钟） | `self_wakeup.enabled` | character | 开（内置默认） | 无 | 已接线 |
| `studio_spaces` | 创作空间（角色共创画布、便签与空间文件） | `studio_spaces.enabled` | character | 开（内置默认） | 无 | 已接线 |
| `unified_owner_auth` | 单人统一鉴权（所有者 token 等价） | `admin.unified_owner_auth` | global | 开（内置默认） | 无 | — |
| `ime_ingest` | IME 草稿与编辑事件接收 | `ime_ingest.enabled` | global | 关（内置默认） | 输入法回传 | — |
| `ime_awareness` | IME 活动理解与主动关心 | `ime_awareness.enabled` | global | 关（内置默认） | ime_judge 模型路由 | — |
| `qq` | QQ 通道 | `qq.enabled` | global | 关（内置默认） | OneBot 连接 | — |
| `qq_group` | QQ 群聊回复 | `qq.group_enabled` | global | 关（内置默认） | QQ 通道 | — |
| `qq_other_users` | QQ 其他用户私聊回复 | `qq.allow_other_users` | global | 关（内置默认） | QQ 通道 | — |
| `wechat` | 个人微信通道 | `wechat.enabled` | global | 关（内置默认） | 微信绑定与凭据 | — |
| `mail` | 邮件通道 | `mail.enabled` | global | 关（内置默认） | 邮件账号配置 | — |
| `visual_perception` | 视觉感知 | `visual_perception.enabled` | global | 关（内置默认） | 视觉模型连接 | — |
| `spend` | 支出意向 | `spend.enabled` | global | 关（内置默认） | 无 | — |
| `action_trace` | 行为痕迹 | `action_trace.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `self_management` | Self Capability overlay（关=恢复全局默认，不是关能力） | `self_management.enabled` | global | 开（内置默认） | 无 | — |
| `mcp_servers` | MCP 外部工具 | `mcp_servers.enabled` | global | 关（内置默认） | MCP 服务配置 | — |
| `fs_access` | 文件只读访问 | `fs_access.enabled` | global | 关（内置默认） | 无 | — |
| `workspace_access` | Workspace 文件能力 | `workspace_access.enabled` | global | 关（内置默认） | 无 | — |
| `anti_collapse` | 输出防坍缩 | `anti_collapse.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `coplay` | 陪玩部署 | `coplay.enabled` | character | 关（内置默认） | 陪玩部署 | 未接线（open） |
| `web_autosearch` | 自主联网搜索 | `web_autosearch.enabled` | character | 关（内置默认） | 联网搜索服务 | 未接线（open） |
| `performance_mapping` | 表演标注映射 | `performance_mapping.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `private_exchange` | 角色私下往来 | `private_exchange.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `event_edge_proposer` | Memory Event 候选关联边 | `event_edge_proposer.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `session_working_memory` | 会话工作记忆（多通道召回协调） | `session_working_memory.enabled` | character | 开（内置默认） | 无 | 已接线 |
| `tool_preflight` | 工具执行 Preflight（前置检查与写后验证） | `tool_preflight.enabled` | character | 开（内置默认） | 无 | 未接线（open） |
| `long_term_commitments` | 长期承诺与未完事项 | `long_term_commitments.enabled` | character | 关（内置默认） | 无 | 已接线 |
| `goal_loop` | 目标闭环（Goal 生命周期与 Pin 关联纪律） | `goal_loop.enabled` | character | 开（内置默认） | 无 | 已接线 |
| `task_routing_async_hint` | 话题判断异步小模型提示（默认关；开=模糊轮次后台请 intent 类别判断，不阻塞回复） | `task_routing.async_transition_hint` | character | 关（内置默认） | intent 类别小模型路由 | 未接线（open） |
| `prompt_speaker_boundary` | 说话人边界提示层（本轮含引用/转述时注入） | `prompt_assembly.speaker_boundary_layer` | character | 开（内置默认） | 无 | 未接线（open） |
| `speech_analysis` | 语音声学分析 | `audio_music.speech_analysis` | global | 关（内置默认） | STT 配置 | — |
| `music_analysis` | 音乐声音分析 | `audio_music.music_analysis` | global | 关（内置默认） | 受控可读音频 | — |
| `music_control` | 共同听歌控制 | `audio_music.music_control` | global | 关（内置默认） | 自有播放器 | — |
| `music_autonomy` | 听歌主动性 | `audio_music.music_autonomy` | character | 关（内置默认） | 听歌账本/播放器 | 未接线（open） |
| `video_call_frame_diff` | 视频通话帧差分（首帧全量、后续只描述变化） | `video_call_frame_diff.enabled` | character | 关（内置默认） | 视频通话与视觉连接 | 未接线（open） |
| `memory_consolidation` | 夜间记忆整理（记忆档案整合） | `memory_consolidation.enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `memory_incremental_digest` | 增量对话摘要 | `memory_consolidation.incremental_digest_enabled` | character | 开（内置默认） | 无 | 未接线（open） |
| `memory_rumination` | 夜间反刍记忆联想 | `memory_consolidation.rumination_enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `memory_rumination_self_wake` | 反刍温和自唤醒 | `memory_consolidation.rumination_self_wake_enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `agent_tasks` | 后台 Agent 编码/检查任务 | `agent_tasks.enabled` | character | 关（内置默认） | 本地执行环境（remote_server 禁用） | 未接线（open） |
| `fs_backend_read` | 后端代码/配置/日志只读 | `fs_access.backend_read` | global | 开（内置默认） | 无 | — |
| `fs_external_read` | 本机外部普通文件只读 | `fs_access.external_read` | global | 关（内置默认） | 无 | — |
| `pseudo_stream` | 伪流式打字机回放（群聊/梦境/陪玩） | `pseudo_stream.enabled` | character | 开（内置默认） | 无 | 未接线（open） |
| `episodic_two_hop` | 情景记忆二跳关联召回 | `episodic.two_hop_enabled` | character | 关（内置默认） | 无 | 未接线（open） |
| `session_working_memory_anchor` | 历史话题摘录 | `session_working_memory.anchor_enabled` | character | 开（内置默认） | 无 | 已接线 |
| `embodiment_heart` | 回复爱意探针与设备画爱心 | `embodiment.heart.enabled` | global | 关（内置默认） | 已连接硬件设备 | — |
| `character_doc_retain_raw` | 角色文档库保留原始上传文件 | `character_document_library.retain_raw_uploads` | character | 关（内置默认） | 无 | 未接线（open） |
| `dream_impression_recall` | 出梦后印象话题召回 | `dream.impression.recall_enabled` | character | 开（内置默认） | 无 | 未接线（open） |
| `qzone` | QQ 空间说说与互动 | `qzone.enabled` | character | 关（内置默认） | QQ 通道与凭据 | 未接线（open） |
| `minecraft` | Minecraft 共玩 | `minecraft.enabled` | character | 关（内置默认） | Minecraft 共玩部署 | 未接线（open） |
| `hds_local` | HDS 本地实时心率接收 | `hds_local.enabled` | global | 关（内置默认） | HDS 本地服务 | — |
| `life_records` | 生活记录同步 | `life_records.enabled` | global | 关（内置默认） | 手机本机收集 | — |
| `image_gen` | 角色生图（generate_image） | `image_gen.enabled` | character | 关（内置默认） | 生图模型连接 | 未接线（open） |
| `vision` | 图片识别（Vision） | `vision.enabled` | character | 关（内置默认） | 视觉模型连接 | 未接线（open） |
| `stt_presets` | 云端语音识别（STT） | `stt_presets.enabled` | global | 关（内置默认） | 云端 STT 预设与凭据 | — |
| `mobile_realtime` | 手机前台实时 WS 连接 | `mobile_realtime.enabled` | global | 开（内置默认） | 无 | — |
| `desktop_channel` | 电脑前端通道 | `client_channels.desktop` | global | 关（内置默认） | 无 | — |
| `mobile_channel` | 手机前端通道 | `client_channels.mobile` | global | 关（内置默认） | 无 | — |
| `logging_console_quiet` | 控制台精简日志模式 | `logging.console_quiet` | global | 开（内置默认） | 无 | — |
| `notify` | 启动上线 QQ 通知 | `notify.enabled` | global | 关（内置默认） | QQ 通道 | — |
| `thinking` | 内部思考链（原生思考/前置独白） | `thinking.enabled` | character | 关（内置默认） | 支持思考的模型 preset | 未接线（open） |

## 未实现 / open

- 非接线 character 开关的运行时消费者逐项迁移（见上「消费者接线状态」）。
- 手机/桌面设置面消费本契约的角色上下文（本单只交付后端与管理面）。
- 默认翻转候选需仓库主人逐项拍板后另行施工。
