# 管理面板审计 v2 · G1-03 保险箱

本地独立分支 audit/admin-p0-03，基于卡 01 的 d4df00e4（Windows，Python 3.12.13）。未提交至远端、未上线、未访问现网或真实凭据。浏览器/后端验收只使用临时安装和合成字段；没有截图、外部投递或真实沙盒运行。

- 8bba7102 / 58c126d6：复用 8c6d3527 的隔离挂载器，移入 38d437d1 的卡 03 红测及修前证据。旧产品基线 a2e0cb5b 浏览器 9 项中 8 红（见同目录 before）；在 d4df00e4 上重新确认原 API 8/8 红。
- 52a6dfa8：core/credential_vault.py、admin/routers/vault.py、docs/contracts/three-repo/credential-vault.md，补事务、元数据及错误边界。此时 35 项 API/存储/契约通过，但旧 JS 浏览器仍有 7 红，过期提交已变成 400、净增 0。
- 77e6c6ac：admin/static/js/vault.js、admin/static/i18n.js、admin/static/index.html；生命周期、读写防重、失败提示、焦点/滚动与资源版本。dc218a80 再补跨进程、浏览器双击及消费者验收。测试文件见下方命令。

## 入口与消费者

以下均为本安装的 admin 范围，不改权限、角色或总开关。后端改动在使用新代码启动后生效；前端须加载新版本页面，旧标签页需整页刷新。没有全库迁移。

| 入口 / 配置 | 读取、写入及何时可见 | 消费者、验证级别与结论 |
| --- | --- | --- |
| / → 安全 → 保险箱 → 已保存凭据；Ctrl+K 搜索 | GET /vault/credentials，授权元数据及 secret_set。兼容字段 secret_preview / secret_value 固定全掩码，不解密 | list_credentials → 表格显示是否配置；FastAPI、原契约和 Chromium 通过 |
| 待填请求 | GET /vault/requests/pending，读取时按到期时间剔除 | list_pending_requests → 页面预填；有值的目标不可改绑，省略可继承；浏览器及 API 通过 |
| 新增（无请求） | POST /vault/credentials，label、kind、site_name、url、username、secret_value、notes、enabled | create_credential → 列表回读；浏览器 / API 通过。无请求 ID 不做跨客户端重试去重，未确认时先刷新 |
| 填写并提交 | 同上另带 credential_request_id，密文与绑定回执一次原子替换后生效 | submit_request → get_request / build_injection；浏览器实点双击仅一写，合成 FastAPI 并发、独立进程、重试、过期/错目标、提交前后中断、回执写失败及删除后不复活通过 |
| 取消请求 | POST /vault/requests/{id}/cancel，无正文；仅待填状态可改 | cancel_request；页面与提交竞态测试通过；关联任务通知以合成计数替身验一次，不声称真实外发 |
| 查看或隐藏 | POST /vault/credentials/{id}/reveal，无正文；响应 no-store | reveal_secret；页面临时明文最长 30 秒（含请求时间）；隐藏、刷新、文档重载、导航、登出、再次登录、延迟响应、计时器通过 |
| 编辑与启停 | PATCH /vault/credentials/{id}，仅提交差异；实测 notes 单字段、enabled 单字段 | update_credential → build_injection；停用后拒绝，浏览器读回且触发控件焦点、滚动保持；取消清输入，失败清秘密并保留非敏感草稿，秘密输入 5 分钟后清除 |
| 删除 | DELETE /vault/credentials/{id}，无正文；原子替换即时生效 | delete_credential → 再次列表为空，同一已提交请求重试不复活；API 实测，未在浏览器确认删除 |
| 审计 | 查看与变更记录结果、时间、来源和规范标识；错误不回显输入 | record_audit → 临时审计文件断言；无凭据值、可识别尾号或密文。独立审计文件与通知不是分布式事务，断电恰在提交后可能缺通知或记录 |

## 提交一致性及回退边界

同一安装的跨进程文件锁串行写入和请求状态。先在请求台账写不含正文的准备标记，再把密文及绑定编号一并原子提交；之后台账确认失败不把已提交误报为拒绝。中断残留的准备标记在下次读取时按回执解析，下一次台账写入时持久化恢复。删除不保留密文，保留绑定编号防止重放。相同提交返回原结果，不重发通知；冲突、失效和已删记录拒绝。没有额外生成数据备份，也不清理既有历史文件。回退不要恢复旧存储快照，旧版本缺少幂等与隐藏保护，不宜单独回退为旧写路径；紧急时先停写。

## 复跑

Windows PowerShell，在仓库根使用已安装依赖的 Python 和本地 Chromium；PYTHONPATH 固定仓库路径，PLAYWRIGHT_BROWSERS_PATH 使用已有浏览器目录，因为挂载器会把 HOME、LOCALAPPDATA 等切至临时目录。NODE_PATH 指向已有 acorn 的 node_modules。所有命令均不需要真实密钥。

~~~powershell
$env:PYTHONPATH="$pwd"
$env:PLAYWRIGHT_BROWSERS_PATH="$env:USERPROFILE\AppData\Local\ms-playwright"
$env:NODE_PATH='D:\ai\Emerald-client\node_modules'
python -B -m tests.admin_p0_vault_browser
python -B -m pytest -p no:cacheprovider --tb=no -q tests/test_admin_p0_vault_request.py tests/test_credential_vault.py tests/test_credential_vault_contract.py tests/test_admin_architecture_gate.py tests/test_admin_i18n_assets.py
node --check admin/static/js/vault.js
node tests/admin_architecture_gate.cjs
~~~

- Chromium 51/51，JS 错误 0。真实 / → 登录 → 侧栏/抽屉或搜索 → 原表单，经 Playwright 将同源请求转交完整 FastAPI app；1440 日间、480/360 夜间，键盘开关、焦点恢复、无页面横向溢出。不是代理/TLS 或 Edge 验收。未回归本卡以外的独立引导、切角色、PK-17、真实设备。
- 后端 + 架构/国际化定向 57/57；架构 35 fragments、72 scripts、innerHTML 248、html_on 37，未扩上限。
- 追加 tests/test_auth_p0.py、tests/test_sec_auth1.py、tests/test_sec_auth2_scopes.py、tests/test_setup_auth.py、tests/test_admin_ui_route_coverage.py 的扩大验收（补独立进程测试前）：203 通过、2 个既有失败。对 d4df00e4 / 77e6c6ac 用两条原检查同口径比较排序后的路由集合：test_guard_all_http_routes_declare_scopes 均 1 项（摘要 51de79b07e15），test_write_routes_are_referenced_in_admin_ui_or_whitelisted 均 9 项（摘要 936d2c689fe4），两组均无保险箱路径。未改权限检查或白名单。
