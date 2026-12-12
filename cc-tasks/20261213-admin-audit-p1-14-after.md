# G2-14 验收 · 部署端诊断与整理限制

本地集成候选，以 ada06494aeec7c14baebf3320a8e765dd7b2cf16 为基线。工单与红测 ff6c6c1af373b034c876c82cfcc30a521976d74e；服务投影及工作器 f6c751ca8e914a46947e2d63ff40e87f5b264f47；产品头 17b56b5a1d14fe9085c89fd356b305df21143162；扩展切角色与问卷检查 b56541d5c18a154165f5f315633d6bde7da0642b。

## 对照与边界

新投影落地前 3 项红：两个请求分别期望 200 和 403，实为 404；整理 PATCH 虽写入成功，工作器返回每范围日调用 3，GET limits 却无此字段。原沙盒概览把 enabled + configured 直接标成 Worker 已连接，原部署页只读 capabilities 和 preflight，已有九项服务观测及相机入口不变。以下诊断仅显示枚举、固定缺项键名，不做连接探测、试发、相机取帧、密钥加载或凭据解密。未追溯认证之外的所有通用路由，也不把配置和受理当作设备在线或消息送达。

| 入口 / 配置 | 范围及消费 | 应用时点 | 本卡验证与界限 |
|---|---|---|---|
| 部署与同步 → 沙盒权限、连接、安全上限 | 管理员 GET /system/deployment-readiness；sandbox_contracts.sandbox_config_snapshot → sandbox_provider.build_provider | 工具许可为当前运行配置；部署连接与限制由新任务 / 新会话读取 | 缺 endpoint 只显示 sandbox.endpoint。提供合成地址也只报已配置、连接未验证，概览一致。不返回地址、环境变量名或限额数值。 |
| 网关规则 / 后端访问 / 设备 | 运维源 scripts/build_public_api_allowlist.py，后端 require_scopes，设备侧独立 | 从源重新生成、校验后重载网关 | 未改生成器或产物。HTML 返回仅提示检查网关或路径；JSON 403 提示登录权限，没有网关版本、设备授权的直接证据时为未知。 |
| 周信 | 只读 mail_weekly_state，角色与账号就绪、每周合同状态；实际执行仍在 scheduler.triggers.letter_writer | 刷新读取当前角色，不增加调度 | 合成禁用、调度关闭、本周已提交、结果未知、退避、失败、窗口外；不含邮件地址、内容或提供方错误；未发送。SMTP 保留。 |
| 离线备份 | 只读 backup_state.service_state | 刷新 | 运行中 / 停止 / 未知仅表示服务进程检查。浏览器用未知替身，不跑真实备份。 |
| 通话视觉 | video_call.connection_state | 刷新 | 合成退避不写成配置错误或设备拒绝；只读后端路由，不重复相机入口。 |
| 保险箱 | 对 credential_vault.vault_enabled、原单项 enabled、进程加密服务缓存分别展示；GET /vault/credentials 增加 readiness | 许可按运行配置，主密钥仍归部署、重启后加载 | 总许可关和本进程已初始化可并存，未初始化为未知，不等于无钥。用陷阱断言不解析任何材料、不创建种子。 |
| 角色记忆档案 → 整理配置 → 高级 | 复用 GET /observability/memory-consolidation 与 PATCH /settings/memory-consolidation；consolidation_worker.config / runtime_snapshot | 配置重载，后续工作按该限制执行 | 写入仅 max_input_chars、per_scope_daily_calls、per_scope_daily_tokens、call_timeout_seconds、retry_backoff_seconds。每用户与角色组合的限制独立于全局日预算；后者合成值 29 未变。只测配置消费，不触发整理。 |

## 验收

- 测试专用临时安装与凭据，断网，Playwright 主壳 → 搜索 → 部署页、保险箱、角色与人格 → 数据抽屉 → 角色记忆档案；刷新后经原入口读回。Chromium 1440×900 日、480×900 夜、360×900 日，部署区和高级区容器内容宽依次 1094/1092、378/376、258/256，无横溢，无 JS 异常。实点失败后草稿保留，过期的 403 不覆盖更新状态；键盘展开和非法超时 601 聚焦阻止写入。1440 切换合成的 B → A 查询，两个 GET 的 scope 均正确；另验 /onboarding 登录且默认保持现状。Edge 初次因隔离环境未识别临时目录而未启动；保持 Playwright 一次性配置目录，提供系统路径并经授权重跑，三档与问卷均过，0 JS 异常。
- 12 个测试文件首次 181 过、1 失败。唯一失败是 Windows 沙箱中 mklink /J 构造合成联接失败，未进入业务断言；同一测试在授权后原样单独重跑 1 过。架构门 35 fragments / 74 scripts / innerHTML 248 / html_on 37；diff --check 通过。
- 未使用生产配置、账号、密钥、设备，未外发、调用真实模型、推送或部署。FCM 与中继由卡 13 负责；总静态片段及 i18n 缓存版本由集成方统一。

~~~
python -B -m tests.admin_p1_14_browser
python -B -m tests.admin_p1_14_browser --edge
python -B -m pytest -q -p no:cacheprovider --tb=line tests/test_admin_p1_14.py tests/test_memory_consolidation_admin.py tests/test_credential_vault.py tests/test_credential_vault_contract.py tests/test_admin_p0_vault_request.py tests/test_memory_consolidation_admin_ui.py tests/test_admin_i18n_assets.py tests/test_admin_owner_turn_api_ui.py tests/test_public_api_allowlist.py tests/test_memory_consolidation_worker.py tests/test_video_call.py tests/test_backup_state.py
python -B -m pytest -q -p no:cacheprovider --tb=line tests/test_backup_state.py::test_real_directory_link_in_legacy_parent_is_refused
node tests/admin_architecture_gate.cjs
~~~
