# PK-23B-BE · 通知栏托管中继后端单

独立于手机 Phase A。基线 GitHub main fa06e64167fd796e1bdebecf26542fae6b836030；
施工前 open PR 0，74 个 heads 中 8 个不是 main 祖先。逐个比较 1dd6597、bc0cc3c、9a85991、
6c601cb、378be7f、8333a52、ef7dd2c、df51f9a，均未改本单目标文件。

- [x] B1 合同：docs/contracts/three-repo/mobile-relay-bootstrap.md。只在同凭据的手机 Reality 授权后响应；未声明用 legacy，失效用 disabled。
- [ ] B1 后端：按实例/owner/char 选择单作用域外部订阅权限，随机 topic、独立发/读、缓存/轮换/过期与安全回退。
- [ ] B4：FastAPI、凭据/会话、私网、撤销、跨实例/角色、轮询持久化及无泄露验证。
- [ ] B2：手机端独立分支验收。B3：两实例与真机验收待用户授权。无真实服务、推送、部署或修改运行配置。
