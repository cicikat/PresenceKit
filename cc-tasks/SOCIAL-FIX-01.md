# SOCIAL-FIX-01 解除现网误拦，恢复角色表达

**正式 QQ 旧路径已修复，隔离验收通过，真实平台待验，未部署** · [总单与硬约束](SOCIAL-00.md) · 首个阶段，先处理正在影响真实 QQ 聊天的路径

**本单是一个完整阶段。未经用户明确同意不得新增或变相恢复限制。全部改完再集中跑测试，禁止改一点跑一点。** 旧分单只供查需求。阶段中可编写测试和检查差异，不拆小批验证或提交。

## 体验目标

正常人连续聊天时，不会因同一句短答、同一个人追问或说得长而突然收不到回复。遇到平台实际限制，管理者能看到具体原因。

## 接入位置

核对 `core/qq_guard.py`、`core/qq_adapter.py`、`core/qq_service.py`、`core/output/text_output.py`、`main.py`、`core/social_delivery.py` 与 `core/social_participation.py`。对应 [QQ 账号保护](SOCIAL-QQ-02.md) 和 [公开表达](SOCIAL-07.md)。下列数字均为审查发现，禁止照抄为新默认值。

## 施工清单

- [x] 拆分同一事件重复投递与不同事件文字恰好相同。修复私聊 60 秒内相同短答被吞、不同群同文被拦、同群对同一人 5 分钟只能回两次。相同正文不能单独证明回声或骚扰。保留来源去重、回执未知不自动重发及真实自动互答保护。
- [x] 清查账号每分钟 30、所有群 8、单群 3、单私聊 20、群间隔 10 秒和硬编码回复期限。取消无依据的行为上限。用户可选的防刷屏策略在 QQ 设置按适用范围配置，区分主用户私聊、群聊、外部联系人。未设额外额度时，不得另设隐蔽兜底。遵守真实渠道时限与额度。
- [x] 修复群文本合并后超过 500 字符整条消失。按实际传输能力编码或分段，保留顺序和部分回执。普通换行、邮箱、组合表情及普通 @ 文本正常表达。用结构化消息段区分真正提及和平台控制指令。防止相同来源的后续合法分段被幂等检查误杀。
- [x] 区分账号风险、单群禁言、单人拒收、限流、格式错误和结果未知。普通格式错误不应永久暂停整个账号。缺恢复时间的限流按平台可核实状态处理，不能误报永久封禁。保留人工停发与风险核验，恢复不重送。面板可见原因、范围及恢复条件。
- [x] 核对旧 QQ 与新社交两套提示。恢复公开性格、表达、兴趣和立场，不整张复制私密角色卡。去除强制简短、只能回答最后一个人、只能使用固定称呼等额外指令。允许自然回应多人、不同意或沉默。同步修正注释和固定旧缺陷的测试。

## 阶段末统一验收

- [x] 同一群同一真人在第 0、65、130 秒提出三道不同问题，模型三次选择回复，三次均能投递。两条不同私信都回答“好”、跨群同文、501 字符及带换行和组合表情的文本不被误杀。重投同一事件仍不重复发。
- [x] 注入单群错误、格式拒绝、429、账号验证、超时与迟到回执，核对实际发送范围、管理面状态和恢复后行为。对照角色公开人格与私人标记，检查真正发给模型的材料。

## 接力与交付

中断时只记已改范围、未完成项和待跑命令。完成时按总单统一记录限制依据与移除项、面板入口、版本、实际命令和结果、待验与回退。失败先集中修复再定向复测。勾选本单与总单对应进度，一次交付整个阶段。

### 2026-12-31 交接

基线 7cfe3f6，交付提交以本单首次勾选版本为准。旧 OneBot 正式入口已接通。新社交选择与投递本阶段仍为隔离回放，正式注册由 FIX-02 接续。没有真实账号试发、改生产配置或部署。桌面和手机协议未变。

- 取消按正文、跨群、追问次数、固定间隔和本地回复时限拦截。保留账号、任务、来源事件及每段幂等、受众授权、撤销、平台签发的资格、回声和明确的自动来源保护。无稳定事件 ID 时无法做跨次来源去重。桥未标注的自动账号无法仅凭正文判断。
- 文本用 OneBot text 段，组装后不截断，用户选择多条时依次核实回执。部分成功和结果未知由账本区分，旧请求不重发。单群禁言和个人拒收不暂停其他目标。平台等待按实际秒数执行，未给时间的限流及账号验证须核实，格式拒绝只记本次。
- 消息分发与客户端设置 → QQ · 回复范围。主用户、外部联系人、每群、所有群的额外分钟额度默认为空。公开资料按角色配置，未填写仅用姓名，私密字段不自动复制。角色可回应多人、等待、沉默和表达异议。
- Windows Python 3.12。集中命令 `.venv/Scripts/python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_qq_guard.py tests/test_qq_admission.py tests/test_qq_service.py tests/test_qq_outbound_policy.py tests/test_qq_container_media.py tests/test_fix08_qq_trigger_segmented_send.py tests/test_fix09_group_at_detection_and_isolation.py tests/test_social_qq.py tests/test_social_guests.py tests/test_social_delivery.py tests/test_social_participation.py tests/test_social_initiative.py tests/test_social_followup.py tests/test_social_disclosure.py tests/test_social_telegram.py tests/test_social_qzone.py tests/test_client_channel_settings.py tests/test_admin_i18n_assets.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate`。243 通过、2 失败，默认选择器排除整套浏览器任务。修复过时的临时联系人模拟到期时间和回放模块跨页 DOM 依赖，按相同参数复测 `tests/test_social_guests.py::test_recheck_after_generation tests/test_admin_i18n_assets.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate`，36 通过，排除项同前。原 245 项均有通过证据。
- Chrome / Playwright 通过本地静态服务运行 `node tests/admin_acceptance_browser.cjs`，初次发现翻译键冲突，修复后通过。隔离 HTTP 响应下核对保存、刷新、额度清空、公开资料、拒绝原因、停发与恢复。另用挂载的管理路由验证热更新与模拟 OneBot 实际收发帧。未对真实桥限额、模型自由表达作实测。
- 回退先停用 QQ，回退本阶段代码时保留新版 qq_guard 账本读写兼容层。旧版 SQL 不支持 attempts.part 和多原因停发主键，不可直接对升级后账本运行。保留风险记录，确认状态再恢复。
