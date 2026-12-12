# PK-23B-Admin · 手机通知中继填写页

基线 1335a0fe（GitHub main fa06e641；开始时开放 PR 0）。范围仅后端与现有管理面，不改手机开关、协议或生产环境。

## 问题

“手机前端 → 中继唤醒”读写的是旧全局 relay_*，缺少按实例/owner/角色下发的只读手机凭据和发布凭据，旧全局 Token 绝不能当手机订阅凭据。托管模式只支持部署端密钥文件，管理员无法填写、轮换或判断过期。

## 施工

1. 保留既有 FILE 优先、只读。部署端可指定仓外独享私有目录和独立实例标识，管理员只在该范围操作；未指定不启用。预生成随机 topic，先在第三方按 topic 配置独立读、发 ACL，再提交公开 HTTPS origin、两份新凭据和实际有效期。准备轮换时旧订阅仍可用；原子切换；续期只能改日期；撤销清空并禁回退。外部撤密、断开连接仍由部署方负责。
2. 新接口严格 admin，受信 HTTPS、同源，无任意路径、owner、角色、topic 或 seed 写入；绑定当前身份及版本，拒绝过期页面。只回状态/配置位置/角色/地址/topic/到期时间，不回显密钥或片段，不将请求和异常写到日志，不探测网络、不改通用 YAML。
3. 「消息分发与客户端设置 → 手机前端」使用现有样式与中英文文案，托管和旧全局分清。刷新、生成、保存、更新有效期、轮换、撤销按状态显示，明确上游权限和撤销动作，不堆说明。保留原有轮询、会话、由后端发布和手机只读的边界。

## 验收

- 真实 FastAPI：鉴权与同源、密钥隔离、错误脱敏、角色切换/版本冲突、配置优先级、旧值保留、过期、原子失败、撤销、手机授权下发及发布路径。仅用临时目录和合成凭据。
- 清缓存浏览器走现有面板和真实新路由，检查 320/480/1440 宽、键盘、状态变化、无额外外呼；跑导航、i18n、架构和相关回归。未验收真实外部中继、手机/厂商后台或部署端 ACL。

## 本地验收 · Windows，Python 3.12

- 基线新路由的两条定向业务断言皆收到 404，修复后通过。
- `python -B -m pytest -q -p no:cacheprovider tests/test_pk23b_relay_admin.py tests/test_pk23b_mobile_relay.py tests/test_relay_publisher.py tests/test_fcm_mobile_push.py tests/test_settings_relay.py tests/test_admin_navigation_ui.py tests/test_admin_i18n_assets.py tests/test_admin_architecture_gate.py`：45 通过，浏览器类别 2 未选。独立 `node tests/admin_architecture_gate.cjs` 通过。
- `python -B -m pytest -q -m browser tests/test_pk23b_relay_admin.py`：Chromium 和 Edge 各 1 通过（Edge 首次受环境限制，独立临时浏览器重跑通过）。各自清缓存后测试 320 中文、480 英文、1440 中文，键盘生成和焦点、实际保存和刷新、改日期、取消轮换、切换新密钥、撤销、检查移动端真实引导响应。各 24 次管理 PUT；测试浏览器仅同源，真实静态资源和中继路由接 FastAPI TestClient，周边接口夹具。非真实 TLS 反代、无外网或上游测试。
- 附加 `tests/test_admin_ui_route_coverage.py tests/test_admin_static_split.py`：12 通过、2 已知失败。用 1335a0fe 独立归档复现相同 8 条非中继写接口缺口和 tools.weather 静态断言。未放宽门禁。未跑全库、全管理面导航浏览器组或真实设备，不作上线结论。
