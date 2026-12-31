# SOCIAL-FIX-02 正式 QQ 收件、自主阅读与投递

**正式代码已接入，隔离验收通过** · [总单与硬约束](SOCIAL-00.md) · 前置为[FIX-01](SOCIAL-FIX-01.md)

**本单是一个完整阶段。未经用户明确同意不得新增或变相恢复限制。全部改完再集中跑测试，禁止改一点跑一点。** 旧分单只供查需求。阶段中可编写测试和检查差异，不拆小批验证或提交。

## 体验目标

正常启动后能从管理面接入一个已授权群。角色能在空闲时自行翻群、看摘要或读原文，并选择是否参与。无需改代码注入测试对象。

## 接入位置

从 `main.py`、`core/qq_service.py`、`core/qq_adapter.py`、`core/social_qq.py` 到 `core/autonomy/runner_cycle.py`、`core/social_attention.py`、`core/social_digest.py` 和 `core/social_delivery.py`。覆盖 [QQ 收件](SOCIAL-QQ-01.md)、[特别关注](SOCIAL-05.md)、[摘要](SOCIAL-05A.md)、[话题](SOCIAL-05B.md)、[参与](SOCIAL-06.md) 与 [主动交流](SOCIAL-13.md)。

## 施工清单

- [x] 在正式启动与热重载中创建接入实例，注册收件箱、订阅、身份、受众策略和消费任务。真实连接传入正确的接入代次。群授权按实际能力配置。逐群选路，新路径接管后不落回旧生成，未接管的群与主用户私聊不误吞、不双发。
- [x] 管理面支持添加和移除群、绑定账号与角色、可见范围、仅收件、模拟及实际回复、延续与自然接话、主动开话题、公开人格和特别关注。区分配置意愿与真实授权。修复 QQ 订阅不授予任何回复类型、面板始终显示真实上限为零的情况。禁止自动把全局模式改成 all。
- [x] 将闲时浏览和主动选择真正注册到日常调度，接入角色决策、摘要文本模型和回复主模型。已有模型路由可选且展示实际生效值。你的普通发言和点名单独呈现，角色有权不读、不回；你的勿扰只约束相应打扰，不擅自替他关闭所有独立阅读。未交付的消息不能伪造。
- [x] 接通批量已读、只看你的消息、翻历史、摘要再展开、等待、取消和自然跟聊。解决同群固定冷却、收到两分钟后统一作废、固定重评次数、摘要整段只许请求一次及分块丢失。旧帖能否直接回复按渠道判定，阅读资格独立。失去回复资格不转为主动补发。
- [x] 保留静默回放，另接真实发送与确认出口。解除生产路径对测试环境的依赖，禁止把模拟确认当真实成功。主动开话题与按人主动私聊须分别遵守用户已有授权。断线、换角色、撤权后旧任务不可投递。

## 阶段末统一验收

- [x] 从正常服务启动和管理接口配置开始，仅替换外部网络、模型与时钟。真实调度到达模型，合成连接收到正确目标的发送请求与回执。不能手工塞入收件箱或直接调用闲时函数代替启动链。
- [x] 同一批消息覆盖主动翻群、只清未读、摘要后展开、点名沉默、对话跟进与取消。对照只收、模拟和真实出口替身。浏览器核对建群、修改、刷新及重启后的实际行为。

## 接力与交付

中断时只记已改范围、未完成项和待跑命令。完成时按总单统一记录限制依据与移除项、面板入口、版本、实际命令和结果、待验与回退。失败先集中修复再定向复测。勾选本单与总单对应进度，一次交付整个阶段。

## 交付记录 · 2027-01-01

管理面「消息分发与客户端设置 → QQ · 回复范围 → 会话接入」，资源版本 social-fix02-0101，client-settings.js、qq-subscriptions.js 为 social-fix02-0101c。新增当前角色的 qq.social 配置及收件库 qq_sent_ids。保留用户选择、平台实际授权、账号风险、受众隔离、撤权、自动事件排除与原路幂等。取消固定等待次数、同群冷却、统一消息回复时限、单次摘要预算、尾批和正文截断。官方回复期限仅适用官方凭证。未授权时不主动开话题，不自动切换 all。

回退可移除订阅并保存恢复原分流，或切到只收保留新入口。代码回退按整阶段反向提交，保留配置及收件库备份。未部署、未接真实账号试发，真实平台权限、模型效果待验。

### 阶段末集中验证

- `.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_qq_social_runtime.py tests/test_qq_service.py tests/test_qq_guard.py tests/test_fix09_group_at_detection_and_isolation.py tests/test_social_qq.py tests/test_social_guests.py tests/test_social_delivery.py tests/test_social_participation.py tests/test_social_initiative.py tests/test_social_followup.py tests/test_social_disclosure.py tests/test_social_telegram.py tests/test_social_attention.py tests/test_social_digest.py tests/test_social_channels.py tests/test_social_inbox.py tests/test_social_controls.py tests/test_social_replay.py tests/test_client_channel_settings.py tests/test_admin_i18n_assets.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate tests/test_char_routing.py`。首轮 267 通过、11 失败、1 项默认排除。10 项共用的合成角色未对齐 active_prompt_assets，另 1 项为管理脚本超过单文件上限。
- 对齐测试角色，将会话表单独立为 qq-subscriptions.js。`.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_qq_social_runtime.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate tests/test_admin_static_split.py tests/test_admin_i18n_assets.py tests/test_admin_navigation_ui.py`。40 通过、1 失败、1 项默认排除。页面元素改由 client-settings 传入子模块，解决跨页 DOM 归属。`.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate tests/test_admin_static_split.py`。13 通过。合并证据共 278 项通过。
- `node tests/admin_acceptance_browser.cjs`，ADMIN_TEST_URL 指向只提供 admin/static 的回环临时服务，ADMIN_TEST_BROWSER 指向本机 Chrome。首轮与两次界面调整后通过。复核 qq-subscriptions.png，桌面三列，移动端沿用单列样式。浏览器使用合成响应，真实管理 API 持久化、重启与投递通过本地服务用例验证。
