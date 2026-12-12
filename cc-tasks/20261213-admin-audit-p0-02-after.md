# 管理面板 v2 · G1-02 复验

## 合并点

- 受测产品基线为 01 的 d4df00e485cbba372f9d9676f6797379462d1832；失败样本原始产品基线为 a2e0cb5b825d3ddfb2b96899b29034974cc482c4，复现记录随 002751ee42c04c5c855d1902b92c22387a3d76a6 引入，详见同目录 02-before。
- 身份及到期判定 5d8578233f2fcf40f4050c01ac599d7e49ea42ae；关闭等价登录时守护独立管理入口 768b360c329343b6109c41a249d0efdfc9d286eb。合并 04 保留该守护和 04 版本冲突检查，二者都应在写前执行。
- 问卷与工作台共同预览 3bd4b4b8ffdbccc32be740aaf6e18a621422efb6；浏览器复验 a382dafacc53e950f6e3f1b74f0b385827e65af1。共用挂载夹具相对红测仅增加重载结果响应头透传。

## 对照

| 入口 | 红测 | 复验 |
|---|---|---|
| 独立问卷，混合绑定、工具部分开启，第一次仅改昵称 | 发 9 字段，十类中 5 项被覆盖 | 只发 user_display_name，200；十类 0 漂移，YAML、运行配置、Path C 及 get_time 决策未变 |
| 刷新、再仅改昵称 | bulk 自动回填 true，工具循环与后台读取被开启 | 仍只发 1 字段，200；保持现状，工具循环、后台读取均关，再刷新无变化 |
| 工作台批量授权 | 不确认即写 | POST 只读预览，列全局开关、权限、Path A/C 和排除项、目标及角色权限，取消后写请求 0，磁盘不变 |
| 窄屏问卷与角色选择 | 原先无确认门 | 360px 弹窗无横溢，10 类前后路由可见。Esc 无落盘；外部配置变化后 409 保草稿。重新预览后确认全局和路由，不写自主权限；回工作台另行勾选后仅 A 的候选项变动，B 及自主总开关不变 |
| 统一与严格登录 | 明确来源 owner-input 在统一模式 API 200 但两壳均拒绝 | 两壳及 API 一致：统一模式允许，严格模式拒绝，独立只读仍拒绝。权限页实点检查来源、权限、到期、过期、停用、无效日期。旧错误日期 401，不新发错日期 422 |
| 关闭统一登录 | 无可恢复性验收 | 等价登录会话尝试关闭 403、整批文件字节不变；独立管理与部署密钥各自关闭后，同一凭据仍能访问 /auth/tokens 200，部署入口 200，原等价身份 403 |
| 已落盘未应用 | 未区分 | 真实问卷 PUT 503，界面显示已写入未应用，隐藏成功列表。角色存储失败保留全局写入标记，不记成功角色审计 |

授权预览为进程内 5 分钟签名回执；鉴权、入口、配置、目标角色及候选权限变化均需重新预览。配置和角色是两个存储，未宣称跨存储事务。无确认的旧批量写客户端需刷新升级；只提交无关字段不需要新回执。

## 检验命令与边界

在测试环境安装 Playwright Chromium，项目根目录运行：

~~~
python -B -m tests.admin_p0_onboarding_browser
node tests/admin_architecture_gate.cjs
python -B -m pytest -p no:cacheprovider -q --tb=line tests/test_admin_p0_identity.py tests/test_admin_p0_permission_preview.py tests/test_admin_p0_recoverable_login.py tests/test_admin_onboarding_and_flags.py tests/test_admin_persistence_receipts.py tests/test_admin_navigation_ui.py tests/test_admin_i18n_assets.py tests/test_admin_tool_observability_ui.py tests/test_admin_tools_mcp_ux.py tests/test_sec_auth2_scopes.py
~~~

- Chromium 1440×920 和 360×800 经产品入口与 TestClient 挂载的真实 FastAPI：原先 31 项中 19 红；最终含扩展检查共 47/47，页面 JS 异常 0。合成配置、断网、模型连接重载替身；不接生产账号、模型、设备，不执行实际工具。未推送、未部署。
- 架构门通过：35 fragments / 73 scripts / innerHTML 248 / html_on 37。git diff --check d4df00e4..a382dafa 无异议。
- 定向 API 新增身份、恢复和预览 15 项及问卷 4 项全过。扩展共 192 过、1 存量失败、1 默认排除（pytest.ini 的 not browser；上面的专用浏览器脚本单独执行，不代表全量导航脚本）。
- 存量：tests/test_sec_auth2_scopes.py::test_guard_all_http_routes_declare_scopes 报 /onboarding 静态问卷页面未声明 scope，与基线一致。未修改守卫、路由白名单或扩大访问；另测匿名仅返回相同静态壳，GET/PUT /settings/onboarding 无凭据 401，拒绝响应不包含模型配置，审计不含明文凭据或预览回执。
