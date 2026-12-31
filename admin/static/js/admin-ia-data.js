'use strict';
/* Admin V3.5 IA data: module groups, page ownership, section views and
   drawer areas. Kept as strict JSON-shaped data (double quotes, no trailing
   commas) so tests can parse the object literal directly.
   pages:    page -> [group, titleKey]
   sections: page -> [[sectionKey, labelKey, labelZh], ...] in view order
   areas:    areaKey -> [group, titleKey, [[labelKey, labelZh, page, section, focusId], ...]]
*/
const ADMIN_IA_DATA = {
  "quickTargets": {
    "relay": ["client-settings", "client-mobile", "#mr-state", "手机通知中继 · 连接状态", "Mobile relay · connection", ["中继", "后台唤醒", "手机中继", "relay"]],
    "fcm": ["client-settings", "client-mobile", "#mobile-wake > summary", "FCM · 手机投递诊断", "FCM · mobile delivery", ["FCM", "后台唤醒", "手机投递"]],
    "proactive": ["autonomy-settings", "autonomy-main", "#sc-daily-proactive", "全局 · 每日主动消息上限", "Global · daily proactive message limit", ["每日发言", "主动消息", "发言预算", "daily limit"]],
    "role-talk": ["autonomy-settings", "autonomy-main", "#autonomy-talk", "当前角色 · 允许主动发言", "Character · allow proactive speech", ["每日发言", "主动消息", "角色主动发言"]],
    "tool-loop": ["character-behavior", "conversation-settings", "#conversation-form-3 [data-field=max_steps]", "工具循环 · 总步数与高级预算", "Tool loop · steps and advanced budgets", ["多步工具调用", "工具循环", "工具调用", "tool loop"]],
    "routing": ["model-routing", "model-text", "#mr-active-routing-select", "模型路由 · 当前方案", "Model routing · active profile", ["模型路由", "文本路由"]],
    "activity-window": ["autonomy-settings", "autonomy-main", "#autonomy-window-start", "当前角色 · 定时活动允许时段", "Character · scheduled activity window", ["安静时段", "活动时段", "勿扰", "quiet hours"]],
    "call-silence": ["character-behavior", "behavior-call", "#vcp-silence", "通话 · 插话前的静默秒数", "Calls · silence before speaking", ["安静时段", "通话静默", "quiet hours"]],
    "loop-timeout": ["character-behavior", "conversation-settings", "#conversation-form-3 [data-field=total_timeout_s]", "工具循环 · 总超时", "Tool loop · total timeout", ["超时", "timeout"]],
    "autonomy-timeout": ["autonomy-settings", "autonomy-main", "#autonomy-tool-timeout", "自主活动 · 单个工具超时", "Autonomy · tool timeout", ["超时", "timeout"]],
    "memory-timeout": ["data-management", "memory-consolidation", "#memory-consolidation-timeout", "记忆整理 · 单次超时", "Memory consolidation · call timeout", ["超时", "timeout"]],
    "unified-login": ["feature-center", "feature-flags", "[data-center-source=flag][data-center-name=unified_owner_auth]", "全局 · 统一登录", "Global · unified login", ["统一鉴权", "统一登录", "unified login"]],
    "voice-global": ["model-routing", "model-tts", "#tts-enabled", "全局 · 语音合成总开关", "Global · speech synthesis", ["语音总开关", "TTS 总开关"]],
    "autonomy-records": ["status", "observe-autonomy", "#autonomy-delivery-receipts", "主动活动 · 投递记录", "Autonomy · delivery records", ["投递记录"]],
    "deployment": ["owner-turn-api", "", "#owner-turn-readiness", "部署与同步 · 服务就绪状态", "Deployment · service readiness", ["服务诊断"]],
    "edit-card": ["character", "", "#char-select", "选择并编辑角色卡", "Edit a character card", ["换角色", "改人设", "角色编辑", "编辑角色", "character card"]],
    "find-memory": ["observe-vector", "observe-vector-base", "#vec-q", "按内容搜索记忆", "Search memories by content", ["搜记忆", "查记忆", "语义检索", "相似记忆", "memory search"]],
    "access": ["auth-tokens", "auth-tokens-base", "#at-capability-summary", "查看当前登录权限", "Check my access", ["我的权限", "登录身份", "403", "scope", "identity"]],
    "vault-access": ["vault", "", "#vault-permission", "检查保险箱权限", "Check vault permissions", ["保险箱权限", "凭证权限", "vault access"]],
    "group-history": ["other", "observe-group-arbiter", "#obs-arbiter-group", "查看群聊仲裁记录", "Review group arbitration", ["群聊记录", "群聊发言", "仲裁记录", "stage history"]],
    "center-autonomy": ["feature-center", "feature-flags", "[data-center-source=autonomy][data-center-name=enabled]", "自主活动", "Autonomous activity", ["自主唤醒", "自唤醒", "autonomy"]],
    "center-scheduler": ["feature-center", "feature-flags", "[data-center-source=scheduler][data-center-name=enabled]", "调度器", "Scheduler", ["定时调度", "计划任务"]],
    "center-loop": ["feature-center", "feature-flags", "[data-center-source=loop][data-center-name=enabled]", "工具循环", "Tool loop", ["多步调用", "工具循环开关"]],
    "center-tts": ["feature-center", "feature-flags", "[data-center-source=tts][data-center-name=enabled]", "语音合成", "Speech synthesis", ["朗读", "tts"]],
    "center-screen": ["feature-center", "feature-flags", "[data-center-source=screen_peek][data-center-name=enabled]", "屏幕内容查看", "Screen access", ["查看屏幕", "screen peek"]],
    "center-sticker": ["feature-center", "feature-flags", "[data-center-source=sticker][data-center-name=enabled]", "表情包输出", "Stickers", ["发送表情包", "sticker"]]
  },
  "groups": {
    "persona": ["nav.label.core", "nav.category.persona", "module-persona"],
    "memory": ["nav.label.core", "nav.category.memory_center", "module-memory"],
    "workbench": ["nav.label.core", "nav.category.workbench", "module-workbench"],
    "services": ["nav.label.infra", "nav.category.services", "module-services"],
    "devices": ["nav.label.infra", "nav.category.devices", "module-devices"],
    "security": ["nav.label.infra", "nav.category.security", "module-security"],
    "system": ["nav.label.system", "nav.category.system", "module-system"],
    "other": ["nav.label.system", "nav.category.other_pending", "module-other"]
  },
  "pages": {
    "character": ["persona", "nav.page.character"],
    "lorebook": ["persona", "nav.page.lorebook"],
    "dream-settings": ["persona", "nav.page.dream-settings"],
    "data-management": ["persona", "nav.page.data-management"],
    "observe-vector": ["memory", "nav.page.observe-vector"],
    "observe-prompt": ["memory", "nav.page.observe-prompt"],
    "observe-dream": ["memory", "nav.page.observe-dream"],
    "sandbox-tasks": ["workbench", "nav.page.sandbox-tasks"],
    "autonomy-settings": ["workbench", "nav.page.autonomy-settings"],
    "character-behavior": ["workbench", "nav.page.character-behavior"],
    "game-hub": ["workbench", "nav.page.game-hub"],
    "mcp": ["workbench", "nav.page.mcp"],
    "feature-center": ["workbench", "nav.page.feature-center"],
    "model-routing": ["services", "nav.page.model-routing"],
    "client-settings": ["devices", "nav.page.client-settings"],
    "owner-turn-api": ["devices", "nav.page.owner-turn-api"],
    "vault": ["security", "nav.page.vault"],
    "auth-tokens": ["security", "nav.page.auth-tokens"],
    "status": ["system", "status.title"],
    "observe-runtime": ["system", "nav.page.observe-runtime"],
    "logs": ["system", "nav.page.logs"],
    "setup": ["system", "setup.title"],
    "other": ["other", "ia.card.other"],
    "frozen-features": ["other", "nav.page.frozen-features"],
    "character-cleanup": ["other", "nav.page.character-cleanup"]
  },
  "sections": {
    "model-routing": [
      ["model-role", "settings_center.character_bindings", "角色绑定与形象"],
      ["model-text", "routing.text_heading", "文本模型"],
      ["model-vision", "routing.images_heading", "图像识别模型"],
      ["model-generation", "ig.title", "图像生成"],
      ["model-stt", "stt.title", "语音识别（STT）"],
      ["model-tts", "section.voice_tts", "角色声音与试听（TTS）"],
      ["model-embedding", "settings_center.embedding_configuration", "记忆搜索模型（Embedding）"]
    ],
    "observe-vector": [
      ["observe-vector-base", "section.search_index", "搜索索引"],
      ["observe-provenance", "nav.page.observe-provenance", "印象从哪里来"],
      ["observe-memory-summary", "nav.page.observe-memory-summary", "记忆摘要"],
      ["observe-memory-events", "nav.page.observe-memory-events", "记忆的事件证据"],
      ["observe-memory", "nav.page.observe-memory", "查找记忆"],
      ["observe-tools", "nav.page.observe-tools", "工具执行记录"],
      ["call-records", "nav.page.call-records", "服务调用与任务记录"]
    ],
    "observe-prompt": [
      ["observe-prompt-base", "section.reality_prompt", "现实 Prompt"],
      ["observe-dream-prompt", "nav.page.observe-dream-prompt", "梦境prompt检视"],
      ["generation-debug", "nav.page.generation-debug", "回答生成排查"]
    ],
    "observe-dream": [
      ["observe-dream-base", "ia.sec.dream_state", "梦境状态"],
      ["observe-dream-operations", "dream_ops.title", "梦境运维观测"],
      ["observe-listening", "nav.page.observe-listening", "共同听歌状态"],
      ["observe-mood", "nav.page.observe-mood", "情绪与花园状态"],
      ["observe-hidden", "nav.page.observe-hidden", "用户隐性状态"],
      ["observe-drinking", "drinking.title", "酒意（虚构状态）"]
    ],
    "status": [
      ["status-base", "status.runtime_state", "运行状态"],
      ["observe-resource-completeness", "ia.sec.resource_completeness", "资源完整性"],
      ["scheduler", "nav.page.scheduler", "主动消息与定时提醒"],
      ["observe-char-permissions", "nav.page.observe-char-permissions", "角色当前可用的能力"],
      ["observe-autonomy", "nav.page.observe-autonomy", "主动活动记录"],
      ["observe-system-diagnosis", "nav.page.observe-system-diagnosis", "为什么没有正常工作"]
    ],
    "auth-tokens": [
      ["auth-tokens-base", "nav.page.auth-tokens", "登录密钥与访问权限"],
      ["observe-runtime-signals", "nav.page.observe-runtime-signals", "运行事件与信号"],
      ["observe-api-contract", "nav.page.observe-api-contract", "接口兼容检查"]
    ],
    "data-management": [
      ["data-character-profile", "ia.sec.character_profile", "角色档案与 trait"],
      ["data-reality-assets", "settings_center.reality_assets_and_avatars", "现实资产启用与头像"],
      ["user-data", "nav.page.user-data", "素材与数据管理"],
      ["memory-consolidation", "nav.page.memory-consolidation", "角色记忆档案"]
    ],
    "game-hub": [
      ["minecraft", "nav.page.minecraft", "Minecraft 共玩"],
      ["stardew", "nav.page.stardew", "星露谷物语"],
      ["coplay-config", "nav.page.coplay-config", "陪玩游戏识别"]
    ],
    "character-behavior": [
      ["behavior-index", "mod.cb.directory_title", "行为设置分类"],
      ["device-policy", "nav.page.device-policy", "看屏幕与操作电脑"],
      ["output-settings", "nav.page.output-settings", "表情包与回复表现"],
      ["listening-player", "nav.page.listening-player", "共同听歌播放器"],
      ["mail-config", "nav.page.mail-config", "邮件连接"],
      ["diary-config", "nav.page.diary-config", "日记数据来源"],
      ["personal-settings", "settings_center.user_profile_and_anniversaries", "用户资料与纪念日"],
      ["conversation-settings", "nav.page.conversation-settings", "聊天方式与思考"],
      ["observation-center", "ime.observation.title", "IME 输入法接收"],
      ["behavior-reading", "section.material_reading", "资料读取"],
      ["behavior-health", "section.body_signals", "身体信号"],
      ["behavior-call", "section.call_interaction", "通话互动"]
    ],
    "client-settings": [
      ["client-quick", "ia.sec.client_quick", "客户端快捷开关"],
      ["client-qq-bridge", "ia.sec.client_qq_bridge", "QQ · OneBot 桥连接"],
      ["client-qq-scope", "ia.sec.client_qq_scope", "QQ · 回复范围"],
      ["client-social", "ia.sec.client_social", "社交与决策回放"],
      ["client-qq-zone", "ia.sec.client_qq_zone", "QQ · 空间说说与互动"],
      ["client-wechat", "ia.sec.client_wechat", "微信 · 桥连接与绑定"],
      ["client-desktop", "ia.sec.client_desktop", "电脑前端 · 连接与权限"],
      ["client-mobile", "ia.sec.client_mobile", "手机前端 · 连接与后台唤醒"],
      ["client-deploy", "ia.sec.client_deploy", "部署与兼容"],
      ["service-center", "settings_center.service_configuration", "服务配置总览"]
    ],
    "setup": [
      ["setup-chat", "setup.base.title", "基础聊天模型"],
      ["setup-owner", "ia.sec.setup_owner", "所有者 ID"],
      ["setup-effective", "setup.optional_models.title", "其余模型路由"],
      ["setup-network", "settings_center.proxy_and_relay", "代理与手机连接"]
    ],
    "autonomy-settings": [
      ["autonomy-main", "nav.page.autonomy-settings", "自主活动安排"]
    ],
    "feature-center": [
      ["feature-flags", "ia.sec.feature_flags", "功能开关"],
      ["tools", "nav.page.tools", "角色能使用哪些工具"]
    ],
    "other": [
      ["runtime-config", "nav.page.runtime-config", "高级运行配置"],
      ["observe-group-arbiter", "group.title", "群聊仲裁"],
      ["observe-spend", "observe.spend.title", "支出观测"]
    ]
  },
  "areas": {
    "persona-data": ["persona", "nav.page.data-management", [
      ["ia.sec.character_profile", "角色档案与 trait", "data-management", "data-character-profile", ""],
      ["settings_center.reality_assets_and_avatars", "现实资产启用与头像", "data-management", "data-reality-assets", ""],
      ["nav.page.user-data", "素材与数据管理", "data-management", "user-data", ""],
      ["nav.page.memory-consolidation", "角色记忆档案", "data-management", "memory-consolidation", ""]
    ]],
    "memory-index": ["memory", "nav.page.observe-vector", [
      ["section.search_index", "搜索索引", "observe-vector", "observe-vector-base", ""],
      ["nav.page.observe-provenance", "印象从哪里来", "observe-vector", "observe-provenance", ""],
      ["nav.page.observe-memory-summary", "记忆摘要", "observe-vector", "observe-memory-summary", ""],
      ["nav.page.observe-memory-events", "记忆的事件证据", "observe-vector", "observe-memory-events", ""],
      ["nav.page.observe-memory", "查找记忆", "observe-vector", "observe-memory", ""],
      ["nav.page.observe-tools", "工具执行记录", "observe-vector", "observe-tools", ""],
      ["nav.page.call-records", "服务调用与任务记录", "observe-vector", "call-records", ""]
    ]],
    "memory-prompt": ["memory", "nav.page.observe-prompt", [
      ["section.reality_prompt", "现实 Prompt", "observe-prompt", "observe-prompt-base", ""],
      ["nav.page.observe-dream-prompt", "梦境prompt检视", "observe-prompt", "observe-dream-prompt", ""],
      ["nav.page.generation-debug", "回答生成排查", "observe-prompt", "generation-debug", ""]
    ]],
    "memory-dream": ["memory", "nav.page.observe-dream", [
      ["ia.sec.dream_state", "梦境状态", "observe-dream", "observe-dream-base", ""],
      ["dream_ops.title", "梦境运维观测", "observe-dream", "observe-dream-operations", ""],
      ["nav.page.observe-listening", "共同听歌状态", "observe-dream", "observe-listening", ""],
      ["nav.page.observe-mood", "情绪与花园状态", "observe-dream", "observe-mood", ""],
      ["nav.page.observe-hidden", "用户隐性状态", "observe-dream", "observe-hidden", ""],
      ["drinking.title", "酒意（虚构状态）", "observe-dream", "observe-drinking", ""]
    ]],
    "workbench-autonomy": ["workbench", "nav.page.autonomy-settings", [
      ["scheduler.sources_title", "例行来源与发言预算", "autonomy-settings", "autonomy-main", "scheduler-config-card"],
      ["autonomy.self_wakeup.title", "Pin 自唤醒", "autonomy-settings", "autonomy-main", "self-wakeup-card"],
      ["phone_ambient.title", "手机环境触发主动行为", "autonomy-settings", "autonomy-main", "phone-ambient-card"],
      ["ia.sec.autonomy_tools", "主动时段可用工具", "autonomy-settings", "autonomy-main", "autonomy-tools-card"],
      ["autonomy.self.title", "自主管理能力", "autonomy-settings", "autonomy-main", "self-management-panel"]
    ]],
    "workbench-behavior": ["workbench", "nav.page.character-behavior", [
      ["nav.page.device-policy", "看屏幕与操作电脑", "character-behavior", "device-policy", ""],
      ["nav.page.output-settings", "表情包与回复表现", "character-behavior", "output-settings", ""],
      ["nav.page.listening-player", "共同听歌播放器", "character-behavior", "listening-player", ""],
      ["nav.page.mail-config", "邮件连接", "character-behavior", "mail-config", ""],
      ["nav.page.diary-config", "日记数据来源", "character-behavior", "diary-config", ""],
      ["settings_center.user_profile_and_anniversaries", "用户资料与纪念日", "character-behavior", "personal-settings", ""],
      ["nav.page.conversation-settings", "聊天方式与思考", "character-behavior", "conversation-settings", ""],
      ["ime.observation.title", "IME 输入法接收", "character-behavior", "observation-center", ""],
      ["section.material_reading", "资料读取", "character-behavior", "behavior-reading", ""],
      ["section.body_signals", "身体信号", "character-behavior", "behavior-health", ""],
      ["section.call_interaction", "通话互动", "character-behavior", "behavior-call", ""]
    ]],
    "workbench-features": ["workbench", "nav.page.feature-center", [
      ["ia.sec.feature_flags", "功能开关", "feature-center", "feature-flags", ""],
      ["nav.page.tools", "角色能使用哪些工具", "feature-center", "tools", ""]
    ]],
    "devices-clients": ["devices", "nav.page.client-settings", [
      ["ia.sec.client_quick", "客户端快捷开关", "client-settings", "client-quick", ""],
      ["ia.sec.client_qq_bridge", "QQ · OneBot 桥连接", "client-settings", "client-qq-bridge", ""],
      ["ia.sec.client_qq_scope", "QQ · 回复范围", "client-settings", "client-qq-scope", ""],
      ["ia.sec.client_social", "社交与决策回放", "client-settings", "client-social", ""],
      ["ia.sec.client_qq_zone", "QQ · 空间说说与互动", "client-settings", "client-qq-zone", ""],
      ["ia.sec.client_wechat", "微信 · 桥连接与绑定", "client-settings", "client-wechat", ""],
      ["ia.sec.client_desktop", "电脑前端 · 连接与权限", "client-settings", "client-desktop", ""],
      ["ia.sec.client_mobile", "手机前端 · 连接与后台唤醒", "client-settings", "client-mobile", ""],
      ["ia.sec.client_deploy", "部署与兼容", "client-settings", "client-deploy", ""],
      ["settings_center.service_configuration", "服务配置总览", "client-settings", "service-center", ""]
    ]],
    "devices-mail": ["devices", "nav.page.mail-config", [
      ["gmail.title", "角色 Gmail 邮箱", "character-behavior", "mail-config", "mail-gmail-card"],
      ["gmail.oauth.title", "Google OAuth 应用配置", "character-behavior", "mail-config", "mail-oauth-card"],
      ["gmail.outbound.title", "角色写信与明信片", "character-behavior", "mail-config", "mail-outbound-card"]
    ]],
    "security-tokens": ["security", "nav.page.auth-tokens", [
      ["nav.page.auth-tokens", "登录密钥与访问权限", "auth-tokens", "auth-tokens-base", ""],
      ["nav.page.observe-runtime-signals", "运行事件与信号", "auth-tokens", "observe-runtime-signals", ""],
      ["nav.page.observe-api-contract", "接口兼容检查", "auth-tokens", "observe-api-contract", ""]
    ]],
    "system-status": ["system", "status.title", [
      ["status.runtime_state", "运行状态", "status", "status-base", ""],
      ["ia.sec.resource_completeness", "资源完整性", "status", "observe-resource-completeness", ""],
      ["nav.page.scheduler", "主动消息与定时提醒", "status", "scheduler", ""],
      ["nav.page.observe-char-permissions", "角色当前可用的能力", "status", "observe-char-permissions", ""],
      ["nav.page.observe-autonomy", "主动活动记录", "status", "observe-autonomy", ""],
      ["nav.page.observe-system-diagnosis", "为什么没有正常工作", "status", "observe-system-diagnosis", ""]
    ]],
    "system-setup": ["system", "nav.page.setup", [
      ["setup.base.title", "基础聊天模型", "setup", "setup-chat", ""],
      ["ia.sec.setup_owner", "所有者 ID", "setup", "setup-owner", ""],
      ["setup.optional_models.title", "其余模型路由", "setup", "setup-effective", ""],
      ["settings_center.proxy_and_relay", "代理与手机连接", "setup", "setup-network", ""]
    ]],
    "other-misc": ["other", "ia.card.other", [
      ["nav.page.runtime-config", "高级运行配置", "other", "runtime-config", ""],
      ["group.title", "群聊仲裁", "other", "observe-group-arbiter", ""],
      ["observe.spend.title", "支出观测", "other", "observe-spend", ""]
    ]],
    "services-text": ["services", "routing.text_heading", [
      ["settings_center.reasoning", "思考", "model-routing", "model-text", "mr-thinking-card"],
      ["ia.sec.sandbox_route", "云沙盒子代理模型路由", "model-routing", "model-text", "mr-sandbox-card"],
      ["ia.sec.active_routing", "当前生效路由方案", "model-routing", "model-text", "mr-active-heading"],
      ["ia.sec.presets", "Presets", "model-routing", "model-text", "mr-presets-heading"],
      ["ia.sec.routing_profiles", "Routing Profiles", "model-routing", "model-text", "mr-profiles-heading"],
      ["routing.failover.title", "失败兜底观测", "model-routing", "model-text", "mr-observability-heading"]
    ]],
    "services-vision": ["services", "routing.images_heading", [
      ["ia.sec.gpu_limits", "推理 GPU 并发组", "model-routing", "model-vision", "inference-gpu-limits-card"],
      ["routing.image_presets", "Presets · 图像连接", "model-routing", "model-vision", "vision-connections-heading"],
      ["routing.image_profiles", "Routing · 图像用途", "model-routing", "model-vision", "vision-routing-heading"]
    ]],
    "services-generation": ["services", "ig.title", [
      ["ig.routing", "当前生效的生图路由", "model-routing", "model-generation", "ig-routing-heading"],
      ["ig.presets", "Presets · 生图连接", "model-routing", "model-generation", "image-generation-card"],
      ["ia.sec.ig_character", "角色可用生图连接", "model-routing", "model-generation", "ig-character"],
      ["ig.constraints", "生图提示词约束", "model-routing", "model-generation", "ig-prompt-heading"]
    ]],
    "services-stt": ["services", "stt.title", [
      ["model.stt.presets", "Presets · 转写连接", "model-routing", "model-stt", "stt-config-card"],
      ["model.stt.route", "Routing · 语音消息", "model-routing", "model-stt", "stt-routing-heading"],
      ["stt.vocabulary.title", "自定义识别词", "model-routing", "model-stt", "stt-vocabulary-heading"],
      ["local_runtime.stt.title", "本地语音识别", "model-routing", "model-stt", "stt-local-heading"]
    ]],
    "services-tts": ["services", "section.voice_tts", [
      ["model.tts.route", "Routing · 角色声音", "model-routing", "model-tts", "tts-routing-heading"],
      ["model.tts.presets", "Presets · 合成连接与音色", "model-routing", "model-tts", "tts-presets-heading"],
      ["tts_config.advanced_title", "高级 Provider 参数", "model-routing", "model-tts", "tts-advanced-panel"],
      ["tts_config.verify_title", "试听与调用记录", "model-routing", "model-tts", "tts-verify-heading"]
    ]],
    "services-embedding": ["services", "settings_center.embedding_configuration", [
      ["model.embed.route", "Routing · 记忆检索", "model-routing", "model-embedding", "embed-routing-heading"],
      ["model.embed.presets", "Presets · 向量连接", "model-routing", "model-embedding", "embed-presets-heading"]
    ]]
  }
};
