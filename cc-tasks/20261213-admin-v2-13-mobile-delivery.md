# 管理面板审计 v2 · 13 手机通知与中继诊断

隔离基线 `ada06494aeec7c14baebf3320a8e765dd7b2cf16`，新分支 `fix/admin-g2-13`，仅后端管理面板及必要的原有观测点。先回归再施工，交付给主线程复核；不触及手机安装包、生产配置、真实投递或设备。无推送、部署、外站探测、真实通知或真实登记测试。

## 基线分流

- **已修，不重做**：PK-23B 已有托管租约、独立写入和设备下发；01 已修旧全局配置路径。依据三仓合同 mobile-relay-bootstrap 和续审 03/04/06，不新增总闸或第二套编辑器。
- **仍复现**：状态页按旧地址、主题、凭据任一非空就标“已配置”；旧表单缺少明确取消和清除；换地址保留旧凭据会跨目标沿用。确认旧发布方实际需地址加主题、令牌可选。旧版地址变更必须显式处置原凭据（仅改同地址主题保留原契约），取消无写，旧设置不能覆盖托管来源。
- **需补证**：既有进程内有界 trace 提供入队、唤醒调度、通道接受/失败、轮询回源与 ACK。已通过设备认证并取到同一条消息的专属回源尚无标记，只补一个无正文阶段。实例最近入队按该条本次入队后的事件判断，不跨消息拼接；不可把登记、服务接受、回源、ACK 说成系统已展示。
- **只读检查**：既有设置页和状态页共用管理员级枚举摘要，托管状态沿用原权限和来源，禁止展示任何凭据片段、设备标识、消息标识、哈希和原事件。FCM 基础配置、登记、实时连接、投递分开，未知即未知，设备权限留设备。
- **验收**：真实 FastAPI + 临时公开身份，空、部分、失联、失败、确认、取消、换址、清除、托管对照；Edge 从 / 登录搜索点击，不借用设备接口，验证 1440、480、360。复跑 01、PK23B、FCM 及架构守门。证据随本卡追加。

## R：失败对照

基线运行 `python -B -m pytest -q tests/test_admin_g2_13_delivery.py` 得 9 红：8 项此前无脱敏汇总可读（404，不是 8 个独立故障），另 1 项临时旧地址更新未提供凭据处置却写入成功（200，预期 409），仅改同地址主题的正式兼容测试保留。数据仅在测试目录，DNS 模拟，未发送。

## B：后端最小汇总

- 新增严格管理员只读 `GET /settings/relay/diagnostics`，托管来源复用 PK23B 已有同源、HTTPS 与租约投影。只输出固定枚举，旧全局 Token 原显示首尾片段改为纯存在标记；更新原有“前四位”断言为必须完全隐藏。旧地址不同且存在旧令牌，需明确更换或清除；托管已生效时拒绝过时旧表单写入。单独修改同一地址的主题仍兼容。
- `mobile_push_devices.registration_summary` 仅判断登记期限与凭据有效性，不解密设备推送标识。不把项目和登记密钥具备视为供应商可用。实时 WS 单列实例状态，连接数为零不能说明手机离线。投递取进程有界记录中最近入队同一消息，重入队不沿用上次 ACK；未知不回填为成功。
- 七组后端首验 108 通过、仅浏览器用例独立跑。后续补充已鉴权回源阶段与拒绝不得产生新记录断言。未外发信号。

## C：管理面板收口

|入口|读取 / 写入|实际意义与验收|
|---|---|---|
|运行状态 → 手机通知中继|`/settings/relay/diagnostics` 只读，直达客户端手机分区|配置范围、FCM 登记与 ACK；原通用“已刷新”会覆盖摘要，已去除该覆盖。真实根页登录及点击验收。|
|手机分区 → 通知诊断|同上，无设备接口调用|来源、登记、实时连接、最近入队的通道/接受或失败/回源/ACK 分列；当前后端不采集系统展示证据，固定未知。实例进程范围，无跨消息关联猜测。|
|旧版全局中继|`/settings/relay` GET/PUT，01 指定实例配置；发布方 `channels.relay_publisher`|基本配置需地址 + 主题，密钥可选；改址时必须明确更换或清除旧密钥。取消无写；清除全部三项需确认，未更改同地址主题的兼容语义。未向中继发请求。|
|PK-23B 托管|`/settings/relay/mobile` 原有状态、草稿、切换及撤销|未改租约写入或引入第二套下发；真实 HTTPS 模拟测试与原 PK-23B 表单验收。|
|FCM 与回源|沿用项目/登记密钥配置检查以及登记有效期；认证且找到消息只写一次现有 trace 阶段|不验证供应商账户可发送，不等同在线；FCM 接受、回源、轮询、ACK 都不等同已展示。实际设备权限与展示仍由设备判断。|

### 本地复跑

```powershell
python -B -m pytest -q tests/test_admin_g2_13_delivery.py tests/test_settings_relay.py tests/test_admin_persistence_receipts.py tests/test_fcm_mobile_push.py tests/test_pk23b_relay_admin.py tests/test_pk23b_mobile_relay.py tests/test_relay_publisher.py tests/test_admin_i18n_assets.py tests/test_admin_architecture_gate.py tests/test_sec_auth2_scopes.py tests/test_admin_network_config_ui.py -k 'not browser'
$env:PK_BROWSER='msedge'
python -B -m pytest -q -m browser tests/admin_g2_13_browser.py tests/test_pk23b_relay_admin.py::test_browser_form
node tests/admin_architecture_gate.cjs
node tests/admin_copy_i18n.cjs
node tests/admin_users_loader_check.cjs
```

- 扩展 205 通过，1 浏览器另跑，1 既有失败：`tests/test_sec_auth2_scopes.py::test_guard_all_http_routes_declare_scopes` 只报 `/onboarding`；隔离的 `ada06494` 同名测试单独复跑也只报该路由。未改白名单、准入条件或问卷。新增诊断使用严格管理员范围。
- Edge 2/2：本卡 `/` 登录 → Ctrl+K 找状态 → 现有入口直达手机 → 失败/回源/确认/展示未知、取消修改、改址确认与拒绝、清除确认与拒绝；1440/480/360 无诊断容器溢出。用真实 FastAPI 和 TestClient，其他页面接口惰性空桩，未请求站外或设备接口。原 PK-23B 表单在 320/480/1440、双语对照通过。三个 Node 检查通过，架构 35 片段 / 75 脚本 / innerHTML 248 / html_on 37。
- 未验证真实操作系统推送展示、设备通知权限、FCM 或中继服务健康、线上服务，也未发布或迁移。回退：不集成本分支，或逆序撤销 13 的页面及后端改动；无持久化数据结构变更。
