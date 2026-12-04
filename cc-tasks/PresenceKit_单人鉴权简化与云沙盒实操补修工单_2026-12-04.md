# PresenceKit：单人鉴权简化与云沙盒实操补修工单

日期：2026-12-04  
仓库：`cicikat/PresenceKit`（`Emerald-presence`）  
基线：`main`（`ef7204c`）  
状态：待施工（前置完成本单即可直接在 VPS 挂真实云沙盒开始实践）

---

## 0. 工单合并范围与总原则

本单合并两块必须优先扫清的落地障碍：
- **Part A（单人鉴权与公网网关简化）**：彻底解决「页面能进但面板接口被 Nginx 白名单拦成 HTML 404、多端 scope 拆太碎导致管理功能半残、升级被脚本覆盖」问题；
- **Part B（第三层云沙盒实操缺漏补修）**：修掉 `ef7204c` 核查发现的 **30 秒 HTTP 超时误杀长命令、Autonomy 回流丢附件、Windows 绝对路径校验漏洞、管理面漏 `sandbox_worker` 路由行及 4 条测试失败**。

> **硬约束**：
> - 不改动记忆系统、不改动角色数据结构、不取消公网后端 Token 登录防线；
> - 不修改已被冻结拆分中的管理面板架构文档，只更新受影响的代码、测试、`docs/user-teach/public-client-private-admin.md` 与 `cc-tasks/` 施工记录；
> - 遵守 `AGENTS.md` 规则 9（禁硬编码角色/用户名）与规则 11（禁在 tracked 文件写入真实密码/token/账号或本机绝对路径）。

---

## Part A：单人鉴权简化与网关治本方案

### A.1 对设计问题的明确结论（供施工与部署对齐）

1. **Nginx 层：取消路径级「默认拒绝」白名单，只保留极小防误触黑名单（推荐）或纯透传**
   - 现状：[scripts/build_public_api_allowlist.py](scripts/build_public_api_allowlist.py) 生成 `default 0;`（default-deny），把所有带 `admin` scope、`/observability`、`/logs`、`/system`、`/` 全拦成 Nginx HTML 404，导致升级后频繁误伤面板接口。
   - 拍板策略：**公网 Nginx 默认放行（`default 1;`）透传到后端 FastAPI，统一由后端 Token + 限速把关**。仅保留以下极小黑名单（可由 Nginx 几行 `location` 或新模式 map 直接拦截，**不涉及任何业务与排障接口**）：
     - `/system/secrets-book` 与 `/system/secrets-book/open`：该接口会在宿主机桌面直接调用 `xdg-open`/`startfile` 打开本地 `secrets.local.yaml`，经 Nginx 本机反代时 `client.host` 会伪装成 `127.0.0.1`，公网必须屏蔽；
     - `/openapi.json`、`^/docs`、`^/redoc`（可选默认屏蔽）：减少无意义爬虫扫描全量接口目录，不影响任何面板页面与功能。
   - **明确全部放行**（依赖后端鉴权）：`/`、`/static/*`、`/logs`、`/logs/runtime-warnings`、`/auth/tokens*`、`/auth/profiles`、`/model-presets*`、`/settings/*`、`/observability/*` 以及后续任意新增接口——**新增接口零维护立即可用**。

2. **`build_public_api_allowlist.py` 去留方案**：
   - 将脚本升级为默认生成 **`deny-list` 模式**（`default 1;`，仅输出上述极小黑名单 `0`，**不再按后端 scope 拦截任何路由**）；
   - 如确需旧版严格分离模式，保留 `--mode legacy-allowlist` 参数向后兼容；同时在 [docs/user-teach/public-client-private-admin.md](docs/user-teach/public-client-private-admin.md) 补充无需维护动态名单的极简 Nginx 反代模板与旧 `.conf` 回滚步骤。

3. **后端 `scope` 体系：收敛为单人统一登录态（不断现有手机/桌面端，保留测试隔离）**
   - 现状：[admin/auth.py](admin/auth.py) 与 [admin/scopes.py](admin/scopes.py) 把 token 拆为 `desktop`/`mobile`/`panel` 等十余个权限组合，单人使用时拿手机或桌面 token 访问面板管理接口会被判 403，且任何忘记标注宽 scope 的路由都默认落成 `admin-only`。
   - 拍板方案：
     - 新增配置开关 `admin.unified_owner_auth`（默认 `true`，适配单用户个人部署）；
     - 在 `unified_owner_auth: true` 时，[admin/auth.py](admin/auth.py) 的 `_scopes_ok(have, need)` 收敛为**两层**：
       1. **测试沙盒硬隔离保留**：持有 `development.run` 的合成测试 token 仍**严禁**进入生产接口（与 [admin/routers/development.py](admin/routers/development.py) 第 20 行保持一致）；
       2. **全部常规所有者 token 等价**：只要是有效的非测试、非纯外设受限 token（含 `legacy-admin` 及现存 `tokens.yaml` 里的 `panel`、`desktop`、`mobile`、`owner-input` 等），一律放行所有普通业务、日志与管理接口，不再因端别差异回 403。
     - **零无感兼容**：已写入桌面端/手机端的 token 明文继续可用，无需重签；`auth/whoami` 仍正常返回各端 `label` 便于识别是哪台设备连入。
     - 后端防线保留：**无 token / 无效 token 恒回 401（含人话提示）**、**同一 IP 60 秒失败 10 次触发 429 限速 300 秒**、`admin/audit` 安全事件审计（不记 token 原文）。

### A.2 Part A 具体代码与前端改动

1. **后端鉴权收敛 + 本机代理穿透加固**
   - [admin/auth.py](admin/auth.py)：实现 `unified_owner_auth` 判断（默认开启），并继续保留 `unified_owner_auth=False` 分支供有需要的严控模式测试使用。
   - [config.example.yaml](config.example.yaml)：在 `admin:` 段补充 `unified_owner_auth: true` 及清晰注释（同时检查配置示例同步）。
   - [admin/routers/system.py](admin/routers/system.py)（第 151–153 行）：加固 `_is_localhost_request(request)`——若请求头携带 `X-Forwarded-For` 或 `X-Real-IP` 且非纯回环地址，直接返回 `False`，防止公网请求经本地 Nginx 反代骗过 `127.0.0.1` 校验触达 `/system/secrets-book*`。

2. **网关名单生成器与文档同步**
   - [scripts/build_public_api_allowlist.py](scripts/build_public_api_allowlist.py)：支持 `--mode deny-list`（设为默认，产出 `default 1;` + 极小黑名单）与 `--mode legacy-allowlist`。
   - [docs/user-teach/public-client-private-admin.md](docs/user-teach/public-client-private-admin.md)：更新为单用户简明反代配置、升级放行清单与保留旧 `presencekit-public-routes.conf.bak` 的回滚操作。

3. **面板前端非 JSON 错误（HTML 404/502）友好兜底**
   - 检查 `admin/static/js/` 中统一 HTTP 请求封装（`api()`）：当服务端返回非 JSON（如反代网关误回一整页 `<!DOCTYPE html>` 404/502）时，禁止把整段 HTML 源码直接渲染进页面弹窗或红叹号提示框，改为截取状态码提示（例如：`网关返回 HTML {status}（疑似反代拦截或路径未命中，非后端 JSON 响应）`）。

4. **鉴权与名单回归测试同步**
   - 更新 [tests/test_sec_auth2_scopes.py](tests/test_sec_auth2_scopes.py) 与 [tests/test_public_api_allowlist.py](tests/test_public_api_allowlist.py)：
     - 显式覆盖默认 `unified_owner_auth=True` 下桌面/手机/面板 token 均可正常访问 `/logs`、`/model-presets`、`/auth/tokens` 等面板接口；
     - 显式保留并验证：`unified_owner_auth=False` 旧严格模式、无效 token → 401、IP 限速 → 429、`development.run` 越权 → 403、带公网 `X-Real-IP` 调 `/system/secrets-book` → 403；
     - 验证新版 `build_public_api_allowlist.py` 默认生成 `default 1;`，未在列表出现的虚构新路由 `/api/new-feature-test` 默认放行，仅 `/system/secrets-book*` / `/openapi.json` 等极小黑名单被拒。

---

## Part B：第三层云沙盒与回归遗留缺漏补修（`ef7204c` 核查清单）

### B.1 阻断实战与功能缺漏（必须修复）

1. **修复 `HttpWorkerProvider` HTTP 超时死卡 30 秒误杀长命令**
   - **现状**：[core/agent_runtime/sandbox_provider.py](core/agent_runtime/sandbox_provider.py)（第 240、489 行）构造 `HttpWorkerProvider` 固定传入 `request_timeout_s=30.0`；[tools/sandbox_worker_node.py](tools/sandbox_worker_node.py) 的 `/exec` 需同步等 `docker exec` 完成（默认 `cmd_timeout_s=120`）。任何超过 30 秒的安装/抓取/脚本命令都会触发 `httpx` 超时并被误判 `sandbox_worker_unavailable` → `outcome_unknown` 中止任务。
   - **改动**：`HttpWorkerProvider.exec_command()` 按当次命令超时（`timeout_s` 或配置 `cmd_timeout_s`）动态放大本次 HTTP read timeout 至 `max(self._timeout, cmd_timeout + 15.0)`（仅放宽 `/exec` 请求读取等待，connect 超时仍保持短超时如 `10.0s` 以便节点真挂时快速失败）；`build_provider()` 也从 `quota_from_config(block)` 传入默认 `cmd_timeout_s`。

2. **修复 Autonomy 异步唤醒轮缺少 `begin_turn_collection()` 导致丢附件**
   - **现状**：`sandbox_tasks._emit_completion_signal()` 唤醒主脑后，[core/autonomy/runner.py](core/autonomy/runner.py) 未开启 `chat_artifacts.begin_turn_collection()`，导致主脑即使调了 `get_sandbox_task()`，`_collect()` 也因 `_turn_artifacts` 为 `None` 直接空转，[core/turn_sink.py](core/turn_sink.py)（第 322–323 行）拿不到产物附件。
   - **改动**：在 `core/autonomy/runner.py::_run_locked()` 工具执行期间显式初始化 `begin_turn_collection()`，并在 `finally` 中兜底 `drain_turn_artifacts()` 清理 `ContextVar`（仅在无 `talk_owner` 送出时清零，避免串轮）。补充单元测试：验证沙盒完成信号唤醒后，`get_sandbox_task` + `talk_owner` 能真正把产物随 `turn_sink` 带出。

3. **管理面模型路由页补全 `sandbox_worker` 分类**
   - **现状**：后端 `/model-presets` 已返回 `sandbox_worker`，但前端 [admin/static/js/settings-llm-routing.js](admin/static/js/settings-llm-routing.js)（第 4 行 `MR_CATEGORIES` 与 `MR_CATEGORY_DESC`）、[admin/static/js/settings-llm-modals.js](admin/static/js/settings-llm-modals.js) 及 [admin/static/pages/model-routing.html](admin/static/pages/model-routing.html) 漏了这一项，导致面板看不到也配不了子代理专属模型。
   - **改动**：将 `sandbox_worker` 补入路由表清单与中英文说明（同步 [admin/static/i18n.js](admin/static/i18n.js)），确认页面可选配、保存、清除回退。

### B.2 路径安全漏洞、Worker 防护与 Windows 跨平台全绿

4. **修复 `validate_remote_path()` 在 Windows 下放过 `"/etc/passwd"`**
   - **现状**：[core/agent_runtime/sandbox_provider.py](core/agent_runtime/sandbox_provider.py) 第 65–66 行与 [tools/sandbox_worker_node.py](tools/sandbox_worker_node.py) 第 53–54 行用宿主平台 `Path(text).is_absolute()` 校验，在 Windows 上 `Path("/etc/passwd").is_absolute()` 为 `False`，导致 `test_path_traversal_rejected` 触发 `FileNotFoundError`。
   - **改动**：两处路径校验显式使用 `PurePosixPath` 并增加 `text.startswith("/")` / `":" in pure.parts[0]` 校验，双平台统一拦截 `/etc/passwd` 与盘符路径。

5. **修复 `tests/test_sandbox_provider.py` 与 `tests/test_sandbox_worker_runner.py` 跨平台失败（共 3 项）**
   - 将 `LocalTempSandboxProvider` 相关单测中写死的 Unix shell 命令 `cat`、`sleep 10` 替换为跨平台可执行命令（例如 `sys.executable -c "..."`），使这 4 个沙盒测试套件在 Windows 与 Linux 下均 100% PASS。

6. **Worker 安全防呆、停机清理与工单清理**
   - [tools/sandbox_worker_node.py](tools/sandbox_worker_node.py)：默认要求环境变量 `PRESENCEKIT_SANDBOX_API_KEY` 非空才能启动，仅当显式传 `--allow-insecure-no-auth` 时才允许无 token 调试并打 WARNING；在启动信息标明 `/work` 挂载宿主机目录（`disk_mb` 仅限 `/scratch` tmpfs）便于运维监控。
   - [main.py](main.py) 停机清理段落接入 `sandbox_tasks.shutdown()`。
   - 删除本地冗余未跟踪副本 `cc-tasks/PresenceKit_云沙盒子代理与手机控制路线图工单_2026-12-04.md`（若仍存在），保留 `cc-tasks/PresenceKit_第三层云沙盒子代理与F2手机控制路线图工单_2026-12-04.md`。

---

## 3. 整单验收标准与 VPS 上线挂沙盒核对步骤

### 3.1 自动化验收（合入前必跑全绿）

- `tests/test_sec_auth2_scopes.py`、`tests/test_public_api_allowlist.py`、`tests/test_secrets_book.py`
- `tests/test_sandbox_phase0.py`、`tests/test_sandbox_provider.py`、`tests/test_sandbox_worker_runner.py`、`tests/test_sandbox_tasks_flow.py`
- `tests/test_ar02_dependency_directions.py`、`tests/test_tool_registration_contract.py`、`tests/test_tool_schema_portable.py`、`tests/test_no_hardcoded_character.py`、`tests/test_r3_scope_lint.py`

### 3.2 公网与沙盒实战验收（合入后上线检查）

1. **鉴权与网关**：备份旧 Nginx 规则后切换为本单新模式并 `nginx -t && systemctl reload nginx`；用管理员/手机/桌面任意有效 token 登录后，验证首页、`logs`、`model-presets`、`settings/*`、`observability/*`、`auth/tokens` 均无 404/403，未带或错带 token 均明确返回 401 JSON；公网调 `/system/secrets-book` 仍被拒绝。
2. **手机/桌面兼容**：现有桌面端、手机端不更换 token 直接重连收发消息正常。
3. **沙盒联调**：在隔离 Worker VPS 启动 `PRESENCEKIT_SANDBOX_API_KEY=<随机强口令> python3 tools/sandbox_worker_node.py`；在主端管理面板给 `sandbox_worker` 指派支持 Tool Calling 的模型，并在 `config.yaml` 配好 `sandbox.provider: remote_http` / `endpoint` 后打开 `sandbox` 功能开关；下发一个耗时 >35 秒且产出 `.md`/`.png` 文件的任务，验证不会 30 秒断连、容器任务完成后会自动唤醒汇报并带回附件，任务结束容器被销毁。
