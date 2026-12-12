# PK-23B-BE · 通知栏托管中继后端单

独立于手机 Phase A。基线 GitHub main fa06e64167fd796e1bdebecf26542fae6b836030；
施工前 open PR 0，74 个 heads 中 8 个不是 main 祖先。逐个比较 1dd6597、bc0cc3c、9a85991、
6c601cb、378be7f、8333a52、ef7dd2c、df51f9a，均未改本单目标文件。

- [x] B1 合同 0b449415：docs/contracts/three-repo/mobile-relay-bootstrap.md。只在同凭据的手机 Reality 授权后响应；未声明用 legacy，失效用 disabled。
- [x] B1 后端 e484914c：按实例/owner/char 选择单作用域外部订阅权限，随机 topic、独立发/读、缓存/轮换/过期与安全回退。
- [x] B4 后端 e484914c：FastAPI、凭据/会话、私网、撤销、跨实例/角色、轮询持久化及无泄露验证。
- [ ] B2：手机端独立分支验收。B3：两实例与真机验收待用户授权。无真实服务、推送、部署或修改运行配置。

## 本地代码证据与开放项

- admin/routers/mobile.py:35 严格 mobile + chat，复用既有会话授权及异常。HTTPS、安全头、不缓存，
  DNS 后再次核对授权和配置；不对客户端自报的角色或 URL 赋权，不接受其他端凭据。
- core/mobile_relay.py:27、31、37、64、97：legacy/disabled/managed 分流；按部署实例、本人、角色及高熵种子
  派生 topic，硬到期及授权到期双限；只使用预配的公网 HTTPS 只读订阅密钥。需要可解析的公网 IPv4，
  不支持仅 IPv6 的新托管中继。额外 DNS 检查超时 2 秒，失败不下发。
- channels/mobile.py:202、310 保持入队后通知；channels/relay_publisher.py:32、45、71 和
  channels/managed_relay.py:14、29、42 对托管范围、DNS 与轮换复核后才向已校验地址发原信号，
  TLS 校验原主机、禁止重定向；非托管实例仍走存量路径。FCM、消息正文、去重、ack、TTL 未改。
- tests/test_pk23b_mobile_relay.py:75、95、130、157、198、213、242：真实 FastAPI /v1/sessions、
  令牌注册表、授权会话、GET、入队。模拟角色资产边界、DNS 和中继 HTTP 发送，检查错误、日志、
  租约、账户及实例隔离、轮换、撤销和队列；未用真人或真实服务。额外通过 TestClient 为手机端生成
  三态合成响应，临时文件不入库。
- Python 3.10.20：以下命令 12 passed。Python 3.12.13：在同命令加入下列 4 项，108 passed，
  1 failed（test_guard_all_http_routes_declare_scopes：仅 /onboarding；单独干净 fa06e641 上原样复现，
  不改旧守卫）。非全 CI，不与两组结果相加。

      python -B -m pytest -p no:cacheprovider -q tests/test_pk23b_mobile_relay.py tests/test_relay_publisher.py tests/test_fcm_mobile_push.py --tb=short --disable-warnings
      tests/test_session_scope.py tests/test_settings_relay.py tests/test_sec_auth2_scopes.py tests/test_ar02_dependency_directions.py::test_domain_dependency_directions

桌面无改动。管理面不增通知开关或托管密钥编辑入口（旧全局 relay 设置不具备安全发放权限）；
手机状态观测由 B2 验收。真实 ACL 仍需部署方单独配置并验证，未签发密钥、未启用、未推送、未部署。
