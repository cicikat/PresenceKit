<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/feature-control-surface.md` 第 220–551 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/feature-control-surface.md`。类别：现行真相（autonomy 模块包） -->

## 天气查询直连（2026-09-18）

`weather` 仍是已注册 info 工具，角色可读取当前天气。`tools.weather.use_proxy` 默认
`false`：请求直连 wttr.in，不继承全局 `proxy`。梯子环境下直连通常更稳；需要走代理时
在管理面「功能开关总览」打开天气工具后，到「工具」页勾选「天气请求走全局代理」。
`GET/PUT /settings/tools` 读写 `weather.use_proxy`，热更新，无新端点。桌面/手机无独立
天气设置。

> 本文是后端功能开关、effective state、权限和观测入口的权威文档。跨仓调用方只记录
> 自己的设置归属与接入差异，完整映射请查 [后端文档索引](../../README.md) 和
> [三仓接口总账](../../contracts/three-repo/)。

## 固定会话 scope（2026-09-17，backend current）

`GET /auth/whoami` 广告 `capabilities.session_scope=v1`；`POST /v1/sessions` 签发
24 小时进程内 grant。无独立开关，旧请求仍跟 live `active_character`。
`GET /observability/session-scope`（`state.read`）提供脱敏 effective state、TTL、计数和拒绝原因；
不得复用 deployment-capabilities。合同见 [session-scope-contract.md](../../contracts/session-scope-contract.md)。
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
图片 cached/vision/ocr 是单次工具参数，不改全局模型配置。三端闭环与限制见 [施工记录](../conversation/media-continuity-2026-09-13.md)。

## 管理面图像连接与全局所有者（2026-09-12）

图像连接列表与用途分配分开保存，手机视觉覆盖仍继承通用配置；未新增视觉配置真值。
admin POST /image-recognition/test/{general|ocr|phone} 用合成图片测试已保存连接，
既有 API 账本提供观测，测试不计入角色统计。全局所有者只在配置页编辑，调度页不再
重复提交身份或无消费的签名表单。详细 UI、浏览器与三面核对见 [admin-settings-visual-review.md](../../admin-settings-visual-review.md)。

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
详见 [ime-ingest.md](../companion/ime-ingest.md)。这一条替代早期“未实现角色消费/仅存储”的状态说明。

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
- admin 专用配置：`/model-presets/*`、`/proxy`、`/tts-config`、`/sticker-config`、`/scheduler/config`、`/settings/relay`、`/settings/mcp`。routing profile 也包含 `sensor_judge`、`rpg_kp` 与 `scenario_reconcile`：`sensor_judge` 是后台裁决专用 category，`rpg_kp` 是 RPG Dream 中立裁决，`scenario_reconcile` 是 Dream 发送后的语义校准 category。`sensor_judge` / `scenario_reconcile` 都应映射到稳定的轻量 `chat_completions` preset，缺失时分别兼容回退 `intent → chat`；`rpg_kp` 缺失时回退 `chat`。它们使用短 timeout 与零 SDK retry，未在桌面设置页单独暴露。preset 的 `api_protocol` 由管理面和 `PUT /model-presets/presets/{name}` 管理，取值为 `chat_completions`（默认）或 `responses`；它独立于 `provider_kind` 与 `tool_call_mode`，保存后热重载，不会静默切换 API。`POST /model-presets/presets/{name}/rename` 会原子重命名 preset 并更新所有 routing profile 引用、`default_preset` 和 `fallback_routes`，随后热重载。`POST /model-presets/routing-profiles/{name}/rename` 会同步 `active_routing` 与 `fallback_routes` 键并改写角色卡 `presence_ext.model_routing`；`DELETE /model-presets/routing-profiles/{name}` 不能删最后一个，删当前生效方案时切到剩余方案（优先 `default`），绑定该方案的角色卡清除为跟随全局，该 profile 的失败兜底一并删除。`PUT /model-presets/default-preset` 设置未映射 category 的默认 preset；空字符串清除。`PUT /model-presets/routing-profiles/{name}` 允许空字符串清除单个 category 映射；可选独立 `fallback` 映射不嵌进 category 字符串，缺省不改已有兜底。仍被 `default_preset` 或 `fallback_routes` 引用的文本 preset 拒绝删除。失败兜底旧配置默认关闭；主路由用尽现有重试后最多换一次已配置的兜底 Preset。观测入口 `GET /observability/llm-failover`（`state.read`）返回尝试/逻辑/兜底分母与跳过原因，不保存 prompt、正文或密钥，也不覆盖 `GET /observability/api-calls`。桌面和手机设置可切换已有全局 profile，角色卡绑定优先，不新增失败兜底设置。

315：工具 turn 内备用模型成功接管后，后续工具规划和最终回复沿用该已配置路由；临时状态随 turn 结束或取消清理，不新增开关、不写回 preset。已完成工具回执不再阻止当前推理请求的传输层故障切换；协议损坏、未知工具结果及流式已输出边界仍保留。`GET /observability/api-calls`（`state.read`）可查看匿名 `turn_id`、`turn_step`、`effective_preset`、`tool_history_present`、`breaker_open`，不记录工具参数、结果或提示词。无桌面/手机设置与通道字段变动。

网关的结构化额度拒绝（HTTP 403 / `local:insufficient_quota`）可在本次调用内走已配置备用。后台可在既有 API 台账查看 `upstream_quota_exhausted`、换路原因和最终结果。管理面沿用现行备用配置。
- 单人 Scenario 的 Dream setting `scenario_injection_mode` 由 `GET/PATCH /dream/settings` 管理，取值为 `strict_stage`（默认）或 `full_script`；full mode 只在下一次入梦时冻结，预算超限会明确拒绝入梦。Sandbox、Mirror、Group Dream 与 Reality chat 不消费该字段。该端点按当前角色隔离，不是 per-user 共享。
- LLM/model preset/vision/proxy 热重载会等待旧 AsyncOpenAI/httpx client 关闭后再返回；关闭失败
  fail-open 记 warning，旧实例已从 registry 摘除，新请求只会按新配置惰性建 client。
- admin 功能开关白名单：`GET/PUT /settings/feature-flags`。只接受 `settings_feature_flags.FLAGS` 中已有运行时消费者的布尔字段，不接受密钥、路径、额度或任意 YAML。每项返回 `apply_mode` / `restart_required`，PUT 返回 `reload_status` 和本次确实改变且需要重启的字段。`qq.enabled` 只在 `main.py` 启动阶段注册通道、回调和监听任务，因此明确为 `restart_required`，不得显示成热生效；`mail` 及其余逐次读配置的功能仍是 `hot_reload`。`private_exchange.enabled` 与 `qq`/`mail` 两个通道总开关均走这条白名单；desktop/mobile/device 通道没有独立 enabled 字段，是否可用只取决于对应 token 是否配置且未停用。管理面编辑入口为「高级设置 → 运行配置」；「系统状态」只读展示通道摘要，不再承载保存控件。
- 工单 303 在邮件连接页新增 admin-only Gmail 授权、测试、撤销和同步开关/间隔。GET /settings/gmail 返回状态、实际 scope、同步时间、错误和待核查投递哈希。PUT /settings/gmail/sync 热生效，默认开启、300 秒，关闭即停止轮询及待处理信号。GET/PUT /settings/mail 的 backend 默认 smtp，可热切换 gmail_api。部署与授权见 [Gmail OAuth](../integrations/gmail-oauth.md)。
  303 验收修复：已授权且通过角色与模型预设过滤的 Gmail 工具通过 `load_tools_gmail` 进入私聊发现流程，加载后提供具体参数。配置、权限、设置入口和跨端协议沿用上述合同；本次修复后端发现分类遗漏。
  304：邮件连接页新增 admin-only OAuth 应用配置，`GET/PUT /settings/gmail/oauth/config` 和 `POST /settings/gmail/oauth/config/validate`。私有 `oauth_client` 整组优先于环境变量；Secret 留空保留、响应仅返回是否已配置；保存热生效且轮换不清除邮箱和投递账本。`GET /settings/gmail` 新增 `token_state`，区分配置缺失、等待授权、轮换待验证、授权有效、客户端禁用与需要重授权。格式验证不代表 Google 授权成功。仅后端管理面消费本次新字段，桌面/手机协议不变。
- 邮件连接页 `GET/PUT /settings/mail` 提供 `connection_mode=auto|direct|proxy`。`auto` 兼容旧配置（有 `proxy_url` 时走代理）；`direct` 即使保留代理地址也让 SMTP 直连；`proxy` 要求代理地址。邮件发送逐次读取该值，保存后热生效。
- `GET/PUT /proxy` 增加 `model_connection_mode=follow_global|auto|direct|proxy`。默认跟随全局 `proxy.enabled`；`auto` 按每次请求的 DNS 选路，命中 Fake-IP 或解析失败时用 `proxy.http`；`auto`/`proxy` 需要有效 HTTP 代理地址。保存后热重载模型与视觉客户端。管理面入口为「代理与中继」；系统状态只读展示当前模式。桌面/手机无新设置。
- admin 配置中心（Brief 93 §1，管理面板「配置」页，`GET/PUT /settings/base-model`、`GET/PUT /settings/embedding`、`GET /settings/setup-status`）：`/settings/base-model` 只读写 `model_presets` 主聊天 preset，遵循 chat → default_preset → 首项的全局路由；缺少该块时 GET 标 `mode=missing`、PUT 返回 400。扁平 `llm:` 合成已退出，不引入第三套真值来源。`/settings/embedding` 读写 `embedding:` 块（缺失时向量召回 fail-open 降级为关键词路径，不算必填），首次写入补齐 openai_compat provider；未支持的 provider、缺失连接或示例凭据均不标可用。示例凭据不触发网络重试。`/settings/setup-status` 的 `needs_setup` 驱动面板首次登录自动跳转与顶部红色横幅，判定标准是 base_url/api_key/model 三者均非空且不是 `config.example.yaml` 里 `YOUR_`/`YOUR-` 前缀的占位符。保存仅刷新本区未继续编辑的输入；可选模型摘要读取后端 routing_effective。
- 密钥本快捷入口（Brief 93 §2，`GET /system/secrets-book`、`POST /system/secrets-book/open`）：仅当请求方 `request.client.host` 是 `127.0.0.1`/`::1`/`localhost` 时可用，用系统默认程序打开 `secrets.local.yaml`；非本机请求悬浮按钮隐藏、`open` 端点直接 403。

管理面状态与配置入口（Brief 163，Phase B 单版聚合后）：「系统状态」仅读取 `/status`、`/model-presets`、`/tts-config`、`/proxy`、`/settings/relay`、`/settings/relay/mobile`（托管时）、`/scheduler/status`、`/settings/feature-flags` 和有限错误摘要，展示当前值、配置来源、生效范围、刷新结果及明确的外部健康边界。编辑入口按功能域收敛到「其他（runtime-config）」「多模态模型路由（含 TTS）」「自主活动安排」「首次配置与连接检查（代理）」与「消息分发与客户端设置（relay）」；编辑页的布尔、枚举、数值控件分别使用 checkbox/select/range，并标注 hot reload、immediate 或 restart-required。数据环境只展示 formal/test、脱敏的测试会话标签、逻辑数据位置和隔离测试用户数量，不展示本机绝对路径或用户 ID。

「消息分发与客户端设置 → 手机前端 → 手机通知中继」使用严格 admin 的
`GET/PUT /settings/relay/mobile`，只在同源 HTTPS、实例私密目录模式下可编辑。部署文件优先且只读；
无部署来源时保留原全局中继；已选托管但未配置、过期或撤销时只轮询。系统状态展示配置状态而非
外部可达性。凭据只写、生成主题、轮换和撤销见
[手机通知中继引导](../../contracts/three-repo/mobile-relay-bootstrap.md)。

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

瘦执行器灰度（工具循环瘦身工单，2026-12-09）：`tool_loop.slim_executor.enabled` 默认关，
`/settings/tool-loop` 可热更新 `slim_executor_enabled` 与 `slim_executor_categories`
（灰度分类白名单，空为不限分类），GET 同端点回显 effective 值。开启后 owner 私聊轮次先走
一次派单调用：主模型发出 `dispatch_tool_task` 派单包（命令 + 工具 allowlist + 已定参数 +
记忆约束，均以主模型派单版本为准）时，由瘦执行器（`core/owner_chat/slim_executor.py`）
只带派单包与被派工具 schema 执行，工具按 `core/tool_grading.py` 分 A（机械）/B（带语气
判断，须主模型给全内容才投递）/C（开放类，不走执行器）；派单不成立、执行器回
insufficient_constraint/escalate/失败时一律回落旧 Path C 循环，关闭开关即完全回到现状。
记忆召回与历史窗口不受此开关影响。

279：既有 `tool_loop.nudge_hint` 软提示强化主动完成查询/读写/操作、纠正后重定目标及文件归属引导；关闭时不注入此提示。没有新增配置、权限或客户端设置，现有发现/预算/执行闸门继续生效。

280：文档分块概要复用既有 summary 模型路由（冻结 char_id），上传后默认在发送后后台生成；主模型可通过 read_document 的 summary 模式补全。资料库观测返回无正文的概要覆盖和阅读进度，仍由后端管理面负责。无新开关；分块/时间/输出上限是内部资源约束，工具原有开关、暴露面和权限继续生效。见 [document-reading.md](../agent-runtime/document-reading.md)。
Path C 固定采用分类按需加载，无新增开关：首轮仅提供最终获授权的非空分类入口。
`max_steps` 之外最多增加非空分类数（至多 10）个纯发现轮，发现/relay/执行共用总超时；
thinking 前处理和无工具最终生成维持原预算边界。只读 `runtime-signals` 的
`tool_loop_discovery` 提供实际 schema 数量、加载/拒绝/耗尽/超时观测。
桌面继续从管理面配置，手机无本地权限副本；详见 [tool-discovery.md](../tools/tool-discovery.md)。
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

DIST-03 的 GPT-SoVITS 私网节点由既有 TTS 管理页配置。节点 URL 默认留空，清空后恢复 Gradio。角色、版本和情绪的资源选择在主后端映射为逻辑 ID。`/tts-config` 展示 transport 与配置有效状态，`/tts-config/test` 报告节点请求结果。详见 [部署步骤](../agent-runtime/distributed-inference.md#dist-03-gpt-sovits-私网节点)。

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

DIST-04：语音识别命名连接支持直连和每次请求超时，默认沿用全局代理。`PUT /stt-presets/routes` 接受可选 `fallback_voice_message`；省略时保留已有选择，显式留空则关闭备用。`GET /stt-presets` 返回备用配置与 `fallback_effective`。两项设置由语音管理页热更新，桌面和手机继续消费主后端 `/transcribe`。详见 [STT 回退](../agent-runtime/distributed-inference.md#dist-04-stt-和文本回退)。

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
`metadata_overrides`，以及 `domain_selector`。这是 PresenceKit 客户端扩展，不是 MCP 官方分类标准；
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

生成后段落兜底开启时，普通正文只在中文句号`。`后保留或新增分段；逗号旁、句中以及问号/叹号/省略号后的单换行和空行合并，代码/列表等显式结构保留。既有阈值控制自动分段长度，不要求每个句号都拆。桌面流式与最终正文、手机最终消息共用规则，不新增本地设置或协议字段。关闭仍保留模型原换行；详细边界见 [reply-boundaries.md](../conversation/reply-boundaries.md)。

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


## 日常对话与留下心情

高级功能中 voice_master 控制 chat_voice.enabled，voice_history 控制 history，默认均关。两项打开后桌面与手机私聊把角色卡示例作为独立资料，旧历史保留原文投影。关闭恢复原布局。

voice_judge 控制 chat_voice.judge（日常对话判断（需配置 voice_judge）），默认关，总开关关闭时暂停，热更新不删除历史。

voice_character 控制 chat_voice.character（角色留下心情），默认关，总开关关闭时暂停，热更新不删除历史。

voice_stance 控制 chat_voice.stance（短期立场与表达选择），默认关，总开关关闭时暂停，热更新不删除历史。

voice_preference 控制 chat_voice.preference（按用户心情调整语气示例排序），默认关，总开关关闭时暂停，热更新不删除历史。

在管理面「功能中心 → 日常对话与心情」设置。需要同时打开总开关、隔离语气资料、日常对话判断，并配置对应角色的 voice_judge 路由。停用偏好只停止新增推断和选例重排。总开关关闭后不注入心情，也不删除已有记录。无需修改角色卡。

用户给角色气泡选任意支持的表情均记一分。替换覆盖，撤回归零。角色反应不计分。异步判断只比较目标附近语境与最多八组卡内示例，话题、事件、低把握和未选择均不迁移。仅保存锚点、版本和示例摘要。最近 32 条匹配记录中，至少两个不同轮次支持同组示例才提升排序。读取时重验消息来源，过滤与历史重复的示例。用户明确否定此前推断的交流偏好时，保守地停用该用户与该角色此前全部排序依据，原始表情与分数保留。以后可从新反馈重新积累。

管理面数字为当前服务进程的累计操作量，重启归零，不代表当前有效样本库存。分题明细展示最近 512 项判断的结果类别和耗时分位。未配判断路由时保留原有表情写入，不会改用主聊天模型。
