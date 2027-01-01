# SOCIAL-FIX-04 邮箱、空间和 Telegram 正式接入

**正式接入及隔离验收完成，实际平台待验** · [总单与硬约束](SOCIAL-00.md) · 前置为[FIX-03](SOCIAL-FIX-03.md)

**本单是一个完整阶段。未经用户明确同意不得新增或变相恢复限制。全部改完再集中跑测试，禁止改一点跑一点。** 旧分单只供查需求。阶段中可编写测试和检查差异，不拆小批验证或提交。

## 体验目标

来信、动态和群聊都能成为真实交往。同一人物可以有多种联系方式，隐私和回复目标仍按各自场合处理。

## 接入位置

沿用 [邮件阅读](SOCIAL-MAIL-01.md)、[邮件回复](SOCIAL-MAIL-02.md)、[QQ 空间](SOCIAL-QZONE-01.md)、[Telegram](SOCIAL-12.md) 和 [跨渠道身份](SOCIAL-CH-01.md)。[论坛](SOCIAL-FORUM-01.md) 按用户意愿不排期。

## 施工清单

- [x] Gmail 复用现有 OAuth、轮询、待办与投递账本。注册正式社交邮箱，接通阅读、按需总结、笔友记忆、草稿和回信。区分待办、已读与已回复。保留自动回复环路保护，取消无依据的每日总量 8、联系人 3、线程 2 等固定干预。新增策略须在邮件页可改。既有 SMTP 写信和明信片独立。
- [x] QQ 空间把选择性阅读注册到实际事件和调度，旧机会不提前注入正文。点赞、评论、阅读和记忆分别尊重授权与角色意愿，禁止模拟结果写成真实经历。管理面展示生效账号、关注范围、实际可读与可写状态。
- [x] Telegram 提供实际连接与更新接收、身份绑定、群和话题管理、原话题投递及回执。密钥走私有配置。面板显示隐私模式和订阅造成的范围缺口。不能要求手工构造测试 Bot 对象才能使用。
- [x] 跨渠道确认身份后保留场合边界、来源和更正能力。收到同一事件的多次转发不能重复强化关系或重复回信。任何渠道失效均不自动切换另一渠道追发。
- [x] 逐项核查代码中测试环境判定和模拟专用回调。保留独立回放能力，正式入口要有完整执行路径。未获得真实账号试发授权就用替身验证正式网络边界，准确记录平台待验。

## 阶段末统一验收

- [x] 同一合成人物在群、邮件和空间交往，验证身份拆分和受众隔离。覆盖自动邮件、平台限流、撤权、断线、换账号及 Telegram 并行话题。检查真实服务创建的调用参数与最终状态。
- [x] 三个渠道全部完成后统一运行本阶段验收，按渠道分别记录接入、实际发送能力、隔离验证和待验项。缺某个平台的真实连接不能掩盖其他渠道的缺口，也不阻断其余施工。

## 接力与交付

中断时只记已改范围、未完成项和待跑命令。完成时按总单统一记录限制依据与移除项、面板入口、版本、实际命令和结果、待验与回退。失败先集中修复再定向复测。勾选本单与总单对应进度，一次交付整个阶段。

## 交付记录 · 2027-01-01

基线 d473dc3，Windows Python 3.12.13，静态缓存 social-fix04-0101。正式入口由服务按角色装配，通过自主调度运行。管理界面、示例、配置归属及热更新见[控制文档](../docs/modules/autonomy/feature-control-state-and-media.md#telegram-文本群)。

- 邮件连接页沿用 Gmail 授权、轮询、待办、原线程与共用投递账本。移除 8/3/2 次数、五分钟草稿与菜单期限、社交正文截断和本路径额外字数限制。以地址核实、域认证、自动信识别、最新原信、拒联与账本防冒用、误投、循环和重复，不改变 SMTP。
- QQ 空间页显示账号、关注、桥状态与读写权限。动态先选再读，记忆、点赞及评论独立。沿用账号、登录风险及桥节流。撤回清理来源，未确认不记为交谈。
- 社交页管理 Telegram 群和话题，密钥仅在角色私有配置保存。遵循平台订阅、隐私、群权限、原话题和限流。按更新与已知转发来源去重。身份关联仅用于识别和拒联，不转移正文、记忆、回信目标或重试。
- 正式 Gmail、空间、Telegram 使用各自真实传输入口，simulate 或模拟回调仅供回放。线上账号、第三方实际投递、真实模型效果及部署待验。回退可逐渠道停用，整阶段回退撤销本次提交并重启，保留账本避免重投。

### 阶段末验收

- `.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_social_external.py tests/test_qq_social_runtime.py tests/test_qq_service.py tests/test_social_mailbox.py tests/test_social_replies.py tests/test_social_qzone.py tests/test_social_telegram.py tests/test_social_channels.py tests/test_social_controls.py tests/test_social_disclosure.py tests/test_social_delivery.py tests/test_gmail_pending.py tests/test_gmail_messages.py tests/test_gmail_poll.py tests/test_letter_email.py tests/test_qzone_events.py tests/test_qzone_pacing.py tests/test_admin_i18n_assets.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate`。首次运行终端会话中断，无法取回退出码，恢复后同命令留存完整输出。219 通过，1 项 browser 默认排除，184.45 秒。Chrome 独立通过本地静态服务和合成 API 执行 `node tests/admin_acceptance_browser.cjs`，核对 telegram.png、letters.png、space.png，覆盖表单保存、权限状态、草稿许可、密钥清空和话题列表。
- 进程服务和管理路由装配三个渠道，替换模型和平台网络。Gmail 原线程收件人、自动回复头、自动信不投递、草稿跨渠道配置保留、换邮箱和未知结果防重均有覆盖。QQ 空间扫描基线、新动态、自主点赞及撤回经服务验证，评论的目标与撤权以隔离回放覆盖。Telegram 更新游标、无权限群、并行话题、实际发送参数与回执经服务验证，限流、断线及重复转发以隔离用例覆盖。三渠道核实为同一人后可拆分，邮件正文与空间动态没有出现在群决策中。未对真实平台或模型作效果承诺。
