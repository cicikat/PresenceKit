# 管理面板 v2 · G1-02 失败基线（修复前）

产品基线 a2e0cb5b825d3ddfb2b96899b29034974cc482c4；本提交只含测试/证据。Windows，Python 3.12.13，Chromium 1440×920。
命令：`python -B -m tests.admin_p0_onboarding_browser`。预期在此基线退出 1。31 个状态检查，19 个红、12 个绿，0 个页面 JS 错误。不把检查数当作缺陷数。

## 方法

- Chromium 使用产品壳、脚本、表单，经 Playwright 路由送至真实 admin.admin_server.app / TestClient；独立临时安装、随机合成材料、断网。浏览器只放行问卷 PUT 与工作台批量启用 POST。LLM 连接重载为替身，不调用模型。
- 每组回到初始配置：一个主模型，十项辅助路由在两个辅助模型之间交替，工具部分允许，工具循环、文件读取关闭，Path C 有排除项。
- 确认 YAML 写入、运行配置回读与 core.tool_exposure.resolve、tool_enabled_for_character 决策；不实际执行工具。无真实账号、设备或生产验证。

## 对照

| 入口 | 请求 / 写入 | 重新读取 / 消费 | 反馈及判定 |
|---|---|---|---|
| /onboarding 独立登录，勾“保持现状”只改昵称 | PUT /settings/onboarding 200，bulk false | 昵称正确，权限未变；5/10 辅助绑定被覆盖 | 初始、回填及重载后均不是保持；未通过 |
| 刷新后再只改昵称 | 同路由 200，bulk true | 工具循环、后台文件读取从关到开，工具暴露及 get_time 消费策略变化 | 回填仍为全开；未通过 |
| / 登录 → 工作台 → 批量启用，不确认 | 单次 POST /settings/tools/enable-all-internal | 配置已变 | 无确认门；未通过 |
| 统一登录、有明确 owner-input 来源且在有效期 | GET /settings/onboarding 200 | 服务端允许 | / 和 /onboarding 均拒绝；未通过 |
| 相同来源、严格模式；只读身份、统一模式 | 同接口 403 | 拒绝响应不含模型配置 | 两入口均拒绝，符合预期 |
| 已过期、已停用 | 同接口 401 | 不返回模型配置 | 两入口均拒绝，符合预期 |
| 日期格式无效 | POST /auth/tokens 200 | 记录仍出现在列表 | 未通过，未使用该条记录 |

两次 PUT 均发送九个键：chat_model、embedding、enable_all_internal_tools、multi_routing、owner_birthday、owner_id、tts、user_display_name、vision。变更只有 user_display_name。

## 接续条件

待 01 写入约定验收后重放。尚未验收：新预览中全局/角色差异及确认、来源/有效期展示、已有错误日期记录处理、全链脱敏审计、失败保留草稿、配置已写但重载失败的提示。此记录不是产品变更或上线许可。
