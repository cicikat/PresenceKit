# 工单 PK-ADMIN-L23 · 设置页按任务重排

2026-12-11 · 基线 a057de332bdf1e1339ad8789a1c44f340d7f8929（#169）· 仅后端仓 admin 静态资源、对应测试。原工作区、线上配置、数据库均不改。

## 范围与验收边界

设计样本为外部 MCP 工具服务，按二级页计。导航以 admin/static/js/admin-ia-data.js 为准，不以截图猜测。8 个一级模块的入口、卡片、操作、名称、顺序及 sidebar 不动；overview、guide、历史 integrations 不计入可见二级页。审计以静态实现为证，不能代替设备/角色真实行为。本工单在写入首行正式页面改动前建立。

- 注册二级页 24；声明三级区域 69；导航抽屉 17；不同页面/区域/聚焦组合 82，其中 22 个指定聚焦元素。无独立 section 的页按整个 fragment 及其动态编辑器审查。
- 顺序：有效状态和下一步 → 当前任务所需字段 → 操作；必要选填通过标签区分。权限不是连通性，筛选不是授权，已有范围不能悄悄扩大。无用的架构说明、同义标题和英文装饰删，不把文字缩成灰色小字。错误、保存后果、破坏性确认必须保留。
- 不挪原有 data-layout-key / drawer focus 锚点，不复制 DOM，不改变 API 路径/payload、权限模型、输入默认值及凭据可见规则。配置表格允许内容需要的横向滚动，页体本身不横滚。所有按钮为真实原业务动作。

## 逐页复现及处置

复现：按页面 ID 打开二级页；涉及某个 section/focus 时依下方目标表进入。P1 表示容易错误地改配置或找不到主任务，P2 表示高频阅读/导航摩擦。控件数是原 fragment 的输入/选择/文本框与显式 data-action 按钮，不把动态控件冒充静态数。

|页面（分组）|级别|基线控件/操作|进入后可见的问题|处理与分类|
|---|---|---:|---|---|
|character（persona）|P2|24/14|角色选择与三处保存同屏|保留角色选择，把同一草稿收束为一次保存；次要档案操作按任务收起。|
|lorebook（persona）|P2|8/12|条目列表的文件操作与新增条目同权|新增为主；文件交换集中；标签关联输入。|
|dream-settings（persona）|P1|8/20|新建世界与删除世界同组，导出与保存竞争|世界选择、编辑、传输、移除分组；保存是编辑的唯一主动作。|
|data-management（persona）|P1|30/18|资产标题嵌套重复；记忆维护的启停撤销并列|数据查询优先，维护及恢复单列；保留运行状态。|
|observe-vector（memory）|P2|21/16|搜索与工具、调用记录共享多层卡，原始数据挤占结果|搜索条件和搜索动作相邻；记录先摘要、细节按需；保留 7 个深链。|
|observe-prompt（memory）|P1|9/15|只读快照顶部反复解释，诊断与修改层的动作难分|近期快照与导出同组；消融等修改与只读结果分开。|
|observe-dream（memory）|P2|1/7|当前梦境摘要后立即展示原始长 JSON|摘要优先，原始镜像折叠；保留运维状态与跳转。|
|sandbox-tasks（workbench）|P2|2/4|概览与指标重复，列表及概览均提供刷新|单次刷新复用；定位所选任务、详情与产物。|
|autonomy-settings（workbench）|P1|32/11|基础开关与 32 个字段、诊断、预算和定时调优竞争|启动条件/总开关优先；预算、监控、调度专家项分组。|
|character-behavior（workbench）|P1|81/79|14 个区域，重复标题和说明；通话选项和状态混写|保留原模块分类，连接/授权/观测在所属子面板分组。|
|mcp（workbench）|P1|14/9|断开时批量授权比重新连接醒目；网络、预设和删除混排|服务状态和下一步在前；权限、预设、网络、危险操作分层；保留受限与旧模式的真实差别。|
|feature-center（workbench）|P2|1/1|静态首屏重复解释模型/工具状态，动态注册工具和权限同层|有效权限和操作优先，注册清单次之；不改默认授权。|
|model-routing（services）|P1|90/43|文本路由首先出现思考和沙盒；视觉连接之前是 GPU 参数|先当前路由/连接，后高级调优，编辑窗口分必需连接与可选项。|
|client-settings（devices）|P1|36/15|QQ 桥连接在两个输入框前放置一段长说明；接入和排查同层|先地址和保存；Cookie/兼容/诊断就近折叠。|
|owner-turn-api（devices）|P2|4/13|模板、复制按钮、部署预检与回执争夺主焦点|区分接入、回执、预检；次要模板折叠。|
|vault（security）|P1|10/6|已保存列表把编辑表单和凭据显示状态推到下方|先处理待办、编辑/显示，后列清单；不改变敏感值生命周期。|
|auth-tokens（security）|P1|0/5|身份说明与跨页入口挤掉新建密钥；列表操作含高影响操作|当前身份与密钥列表分组，新建为主。撤销/轮换保留确认。|
|status（system）|P2|2/19|状态页出现“角色工具权限默认全开、无需风险说明”等无关旁白|保留状态、原因和诊断；移除与用户当前判断无关的提示。|
|observe-runtime（system）|P2|0/1|六个裸 JSON 以等权重并栏，内部字段名作栏目名|活动通道、消息队列、异常与锁按任务排序；原始记录可展开。|
|logs（system）|P1|5/5|“清空 error.log”和刷新同一工具条|选择和刷新紧邻，清理单独入口，保留明确影响文件和确认。|
|setup（system）|P1|10/6|模型测试、导航链接与保存并列，必填项上有工具权限旁白|连接所需字段优先，已有模型路由导航次之。|
|other（other）|P2|1/3|低频说明重复标题；运行维护与观察记录视觉同权|动作和观测分隔；保留三级入口。|
|frozen-features（other）|P2|22/10|已有“已冻结”徽章后仍连续三段重复，原始运行参数常驻|去重；保留对保存/开关有实质影响的后果和回退。|
|character-cleanup（other）|P2|3/6|角色选择器后操作前后的说明重复，确认弹层内容较重|保留输入角色 ID 与同名恢复冲突检验；删除的后果贴近确认。|

## 三级区及抽屉核查清单

复核依据：每一行的 section 与 focus 名保持不变；“整页”表示该页没有在中央注册 section。高风险范围始终检查禁用态、未连态、草稿及撤销。

- **character**：整页。
- **lorebook**：整页。
- **dream-settings**：整页。
- **data-management**：角色档案与 trait (data-character-profile)；现实资产启用与头像 (data-reality-assets)；素材与数据管理 (user-data)；角色记忆档案 (memory-consolidation)。
- **observe-vector**：搜索索引 (observe-vector-base)；印象从哪里来 (observe-provenance)；记忆摘要 (observe-memory-summary)；记忆的事件证据 (observe-memory-events)；查找记忆 (observe-memory)；工具执行记录 (observe-tools)；服务调用与任务记录 (call-records)。
- **observe-prompt**：现实 Prompt (observe-prompt-base)；梦境prompt检视 (observe-dream-prompt)；回答生成排查 (generation-debug)。
- **observe-dream**：梦境状态 (observe-dream-base)；梦境运维观测 (observe-dream-operations)；共同听歌状态 (observe-listening)；情绪与花园状态 (observe-mood)；用户隐性状态 (observe-hidden)；酒意（虚构状态） (observe-drinking)。
- **sandbox-tasks**：整页。
- **autonomy-settings**：自主活动安排 (autonomy-main)。
- **character-behavior**：行为设置分类 (behavior-index)；看屏幕与操作电脑 (device-policy)；表情包与回复表现 (output-settings)；陪玩游戏识别 (coplay-config)；Minecraft 共玩 (minecraft)；共同听歌播放器 (listening-player)；邮件连接 (mail-config)；日记数据来源 (diary-config)；用户资料与纪念日 (personal-settings)；聊天方式与思考 (conversation-settings)；IME 输入法接收 (observation-center)；资料读取 (behavior-reading)；身体信号 (behavior-health)；通话互动 (behavior-call)。
- **mcp**：整页。
- **feature-center**：功能开关 (feature-flags)；角色能使用哪些工具 (tools)。
- **model-routing**：角色绑定与形象 (model-role)；文本模型 (model-text)；图像识别模型 (model-vision)；图像生成 (model-generation)；语音识别（STT） (model-stt)；角色声音与试听（TTS） (model-tts)；记忆搜索模型（Embedding） (model-embedding)。
- **client-settings**：客户端快捷开关 (client-quick)；QQ · OneBot 桥连接 (client-qq-bridge)；QQ · 回复范围 (client-qq-scope)；QQ · 空间说说与互动 (client-qq-zone)；微信 · 桥连接与绑定 (client-wechat)；电脑前端 · 连接与权限 (client-desktop)；手机前端 · 连接与后台唤醒 (client-mobile)；部署与兼容 (client-deploy)；服务配置总览 (service-center)。
- **owner-turn-api**：整页。
- **vault**：整页。
- **auth-tokens**：登录密钥与访问权限 (auth-tokens-base)；运行事件与信号 (observe-runtime-signals)；接口兼容检查 (observe-api-contract)。
- **status**：运行状态 (status-base)；资源完整性 (observe-resource-completeness)；主动消息与定时提醒 (scheduler)；角色当前可用的能力 (observe-char-permissions)；主动活动记录 (observe-autonomy)；为什么没有正常工作 (observe-system-diagnosis)。
- **observe-runtime**：整页。
- **logs**：整页。
- **setup**：基础聊天模型 (setup-chat)；所有者 ID (setup-owner)；其余模型路由 (setup-effective)；代理与手机连接 (setup-network)。
- **other**：高级运行配置 (runtime-config)；群聊仲裁 (observe-group-arbiter)；支出观测 (observe-spend)。
- **frozen-features**：整页。
- **character-cleanup**：整页。

### 抽屉全部目标

- **persona-data**：角色档案与 trait → data-management#data-character-profile；现实资产启用与头像 → data-management#data-reality-assets；素材与数据管理 → data-management#user-data；角色记忆档案 → data-management#memory-consolidation。
- **memory-index**：搜索索引 → observe-vector#observe-vector-base；印象从哪里来 → observe-vector#observe-provenance；记忆摘要 → observe-vector#observe-memory-summary；记忆的事件证据 → observe-vector#observe-memory-events；查找记忆 → observe-vector#observe-memory；工具执行记录 → observe-vector#observe-tools；服务调用与任务记录 → observe-vector#call-records。
- **memory-prompt**：现实 Prompt → observe-prompt#observe-prompt-base；梦境prompt检视 → observe-prompt#observe-dream-prompt；回答生成排查 → observe-prompt#generation-debug。
- **memory-dream**：梦境状态 → observe-dream#observe-dream-base；梦境运维观测 → observe-dream#observe-dream-operations；共同听歌状态 → observe-dream#observe-listening；情绪与花园状态 → observe-dream#observe-mood；用户隐性状态 → observe-dream#observe-hidden；酒意（虚构状态） → observe-dream#observe-drinking。
- **workbench-autonomy**：例行来源与发言预算 → autonomy-settings#autonomy-main#scheduler-config-card；Pin 自唤醒 → autonomy-settings#autonomy-main#self-wakeup-card；手机环境触发主动行为 → autonomy-settings#autonomy-main#phone-ambient-card；主动时段可用工具 → autonomy-settings#autonomy-main#autonomy-tools-card；自主管理能力 → autonomy-settings#autonomy-main#self-management-panel。
- **workbench-behavior**：看屏幕与操作电脑 → character-behavior#device-policy；表情包与回复表现 → character-behavior#output-settings；陪玩游戏识别 → character-behavior#coplay-config；Minecraft 共玩 → character-behavior#minecraft；共同听歌播放器 → character-behavior#listening-player；邮件连接 → character-behavior#mail-config；日记数据来源 → character-behavior#diary-config；用户资料与纪念日 → character-behavior#personal-settings；聊天方式与思考 → character-behavior#conversation-settings；IME 输入法接收 → character-behavior#observation-center；资料读取 → character-behavior#behavior-reading；身体信号 → character-behavior#behavior-health；通话互动 → character-behavior#behavior-call。
- **workbench-features**：功能开关 → feature-center#feature-flags；角色能使用哪些工具 → feature-center#tools。
- **devices-clients**：客户端快捷开关 → client-settings#client-quick；QQ · OneBot 桥连接 → client-settings#client-qq-bridge；QQ · 回复范围 → client-settings#client-qq-scope；QQ · 空间说说与互动 → client-settings#client-qq-zone；微信 · 桥连接与绑定 → client-settings#client-wechat；电脑前端 · 连接与权限 → client-settings#client-desktop；手机前端 · 连接与后台唤醒 → client-settings#client-mobile；部署与兼容 → client-settings#client-deploy；服务配置总览 → client-settings#service-center。
- **devices-mail**：Google OAuth 应用配置 → character-behavior#mail-config#mail-oauth-card；角色 Gmail 邮箱 → character-behavior#mail-config#mail-gmail-card。
- **security-tokens**：登录密钥与访问权限 → auth-tokens#auth-tokens-base；运行事件与信号 → auth-tokens#observe-runtime-signals；接口兼容检查 → auth-tokens#observe-api-contract。
- **system-status**：运行状态 → status#status-base；资源完整性 → status#observe-resource-completeness；主动消息与定时提醒 → status#scheduler；角色当前可用的能力 → status#observe-char-permissions；主动活动记录 → status#observe-autonomy；为什么没有正常工作 → status#observe-system-diagnosis。
- **system-setup**：基础聊天模型 → setup#setup-chat；所有者 ID → setup#setup-owner；其余模型路由 → setup#setup-effective；代理与手机连接 → setup#setup-network。
- **other-misc**：高级运行配置 → other#runtime-config；群聊仲裁 → other#observe-group-arbiter；支出观测 → other#observe-spend。
- **services-text**：思考 → model-routing#model-text#mr-thinking-card；云沙盒子代理模型路由 → model-routing#model-text#mr-sandbox-card；当前生效路由方案 → model-routing#model-text#mr-active-heading；Presets → model-routing#model-text#mr-presets-heading；Routing Profiles → model-routing#model-text#mr-profiles-heading；失败兜底观测 → model-routing#model-text#mr-observability-heading。
- **services-vision**：推理 GPU 并发组 → model-routing#model-vision#inference-gpu-limits-card；Presets · 图像连接 → model-routing#model-vision#vision-connections-heading；Routing · 图像用途 → model-routing#model-vision#vision-routing-heading。
- **services-generation**：当前生效的生图路由 → model-routing#model-generation#ig-routing-heading；Presets · 生图连接 → model-routing#model-generation#image-generation-card；角色可用生图连接 → model-routing#model-generation#ig-character；生图提示词约束 → model-routing#model-generation#ig-prompt-heading。
- **services-stt**：云端语音识别 → model-routing#model-stt#stt-config-card；本地语音识别 → model-routing#model-stt#stt-local-heading。

### 注册表外动态编辑器 / 隐藏面

从页面 ownership 对应的 JS 枚举 modal/dialog/editor/preset 等入口（同源在多页面复用，不等于每一个函数都是可见路由）。再检查内联 details、卡片 body 与嵌套模板。MCP 服务选择展开、连接请求头/导入测试、分类映射、每工具策略、控制台、预设新建改名/删除、批量和删除确认需从运行态进入；检查空列表/断开/失效权限，而不是只审截图。

- lorebook.js：openLoreModal、closeLoreModal、openJbModal、closeJbModal。
- dream-settings.js：loadStandaloneDreamPresets、onStandaloneDreamPresetChange、loadStandaloneDreamPresetContent、saveStandaloneDreamPreset、createStandaloneDreamPreset、saveStandaloneDreamPresetSelection、deleteStandaloneDreamPreset、openDreamLoreModal、closeDreamLoreModal、openDreamScenarioEditor、closeDreamScenarioEditor。
- mcp.js：_mcpHeaderEditorOptions、_mcpPresetButtons、_saveMcpToolPresets、selectMcpToolPreset、_mcpPresetsFromCard、createMcpToolPreset、editMcpToolPreset、deleteMcpToolPreset。
- settings-auth-network.js：openCreateTokenModal、closeCreateTokenModal、_openAtConfirm、closeAtConfirmModal、confirmRotateToken、confirmToggleToken、showAtSuccessModal、closeAtSuccessModal。
- settings-llm-routing.js：saveDefaultPreset、_renderPresetsTable、testPreset、openCreatePresetModal、confirmDeleteProfile。
- settings-llm-modals.js：openPresetModal、_openPresetModal、closePresetModal、discoverPresetModels、submitPresetModal、addPresetParam、confirmDeletePreset、openProfileModal、closeProfileModal、submitProfileModal。
- settings-vision-image.js：toggleVisionEditor、_imagePresetReady、_imageEditorAddress、openCreateImagePreset、editImagePreset、saveImagePreset、deleteImagePreset、loadNamedImagePresets。
- vault.js：vaultEditCredential、vaultCancelEdit。
- status-users.js：openMemModal、closeMemModal、editProfile、closeProfileEdit。
- agent-runtime-browser.js：confirmBrowserRuntimeTask。
- character-cleanup.js：confirmCharacterRestore。

## 施工顺序与验证

1. MCP：先改真实服务卡及导入/控制台/预设的层次，不复制离线样稿的模拟逻辑。原有名称、URL、headers、授权来源、草稿、启用及危险操作都是业务契约。连接操作不得隐式批量授权。
2. 高频表单：模型、客户端、角色行为、初始配置、功能中心与自主活动；按主任务重排，必要的测试动作和高级参数保留但不抢保存。
3. 数据、角色、访问控制与运维：在原二级页内部隔离编辑/导入导出/删除/恢复，保留角色和用户作用域。观察型页按摘要→记录→原始数据组织；原始日志仍可查阅和导出。
4. 使用二三级范围内的共用垂直布局/操作行/折叠，不全局替换 .card/.btn；只对证据充足的同义解释做减法。严禁隐藏必须填写的输入、拒绝原因与确认后果。
5. 自动闸：导航严格 JSON、所有注册锚点、i18n、架构、MCP 接口合约；静态资源按 AGENTS 的 Admin Static Asset Cache 更新 index 的 ?v= 与 ADMIN_UI_FRAGMENT_VERSION。既有 prompt 摘要选择器若不唯一改为定位实际证据而不是 first()；测试失败不删断言。
6. 用本地合成数据在真实浏览器验证桌面与窄屏、键盘遍历/折叠、MCP 导入与拒权、模型预设、角色数据/日志、删除取消、只读观测。区分静态覆盖与实际点验；生产真实服务不作为样例。

不在本单：一级首页重做、换配色主题、创建新的权限策略/API、部署或发布。未完成或未经人工真实设备验证的路径单列，不按“全部验收”关闭。

独立浏览器基线：合成本地 API、真实页面壳；1440/480 宽下 24 页 + 69 分区均可达、17 个导航抽屉遍历、无页面异常或整体横溢出。17 个视图存在可见控件无标签，18/20 个视图存在多个主按钮样式；每一轮观测有 73 个弱化说明节点（不可等同 73 处缺陷）。抽屉自动截取正文首段是重复旁白的系统来源，移除自动摘录但保留入口与焦点。模型文本页面最多 6 个主按钮、MCP 5 个；作为前后对比基线。

## 验证记录（2026-12-11，隔离工作区）

|证据|改前|改后|
|---|---:|---:|
|1440 / 480 宽，成功进入的级别 2/3 视图|各 93 / 93|各 93 / 93|
|至少一个可见表单控件无名称的视图|各 17|各 0|
|扫描到的弱化说明节点（不等于缺陷数量）|各 73|各 30|
|同视图出现多个主按钮，桌面 / 窄屏|18 / 20|13 / 14|

17 个抽屉入口全部点验，浏览器没有未处理 JS 异常和页面级横向溢出。页面信息量与主次问题并非由数字自动判定：仍要支持不同区域各自保存；必须保留凭据、删除、权限变化的真实后果。整批遍历用的是拦截后的合成 API，不能代替生产服务、真实账号或设备验收。

- 自动门禁：导航、i18n、MCP 接入、模型预设、Setup 的 38 个 pytest 检查通过（1 个按项目标记未入该组）；架构门禁通过（35 个片段、69 个脚本）。原有 MCP 单文件 706 行上限未放宽。
- MCP：模拟断连可管理、重新连接保留草稿、取消删除不发请求、变更地址后重新测试、选用预设不隐式授权、无运行时工具时保存不改已有授权。
- 模型及设置：预设读取模型列表并保存、客户端接入与 Cookie、通话、主动设置、可选项及键盘；合成角色、世界书、数据、密钥、保险箱、沙盒、外部接口。修复隐藏全局对话框按钮未绑定，以及关掉 Token 结果后 DOM 仍留明文的真实缺陷。CI 保留 Token/Lorebook 真实点击回归。
- 范围：原首页、后端接口与权限策略未改；本次不验证生产数据或部署。路由覆盖工具原基线已有五项未映射后台路由，不把既有缺口记成本轮通过项。
