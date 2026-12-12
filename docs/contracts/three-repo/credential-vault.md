<!-- 类别：现行契约（三仓契约区）。实现真值：后端 `core/credential_vault.py`、`admin/routers/vault.py`、`channels/desktop_ws.py`、`channels/mobile.py`。消费方：后端管理面板、桌面端、手机端。 -->

## 10. 凭证保险箱（Credential Vault）跨端契约

保险箱让主人（owner）在三端自助管理登录凭据，角色与沙盒子代理只能拿到
元数据句柄与一次性注入的环境变量名，永不见明文。本篇是该功能的跨端
单一权威；字段以实现代码为准，精确 REST schema 以运行中 `/openapi.json` 为准。

### 10.1 安全红线（所有端共同遵守）

- 明文秘密只允许出现在两处：主人显式点击「查看密码」后 `reveal` 端点的
  一次性响应、以及主人提交时的 `POST /vault/credentials` 请求体。
- 明文永不进入：LLM 的 messages / 工具回执、`tool_audit`、`sandbox_store`、
  记忆库、日志、审计记录、任何广播/推送/队列负载。
- 落盘只有 Fernet 密文（`secret_ciphertext`）；主密钥来源顺序为环境变量
  `PRESENCEKIT_VAULT_KEY` → 本机私密种子文件（0600）→ 已配置的非占位
  `admin.secret_key`。无有效密钥时 fail-closed：保存与解密返回错误码
  `vault_key_unavailable`（HTTP 503），绝不降级为明文存储。
- 列表与工具视图只含元数据：`credential_id, label, kind, site_name, url,
  username, notes, enabled`（凭据另带 `created_at` / `updated_at`）。
- 审计事件 `vault_revealed` 只记 `credential_id`、时间与来源，不记明文。
- 沙盒注入是主进程末跳行为：仅本次会话的环境变量 `$PK_CRED_<SAFE_ALIAS>`
  （及 `_USERNAME` / `_URL` 伴随变量），不跨会话留存、不入磁盘；子代理
  消息里只出现句柄名与站点/用户名说明。注入过的明文在沙盒 stdout/stderr、
  文件读取与结果摘要中被动态脱敏为 `[REDACTED]`。

### 10.2 凭据填写请求单（request）字段

请求单由主端工具 `request_credential_input` 创建，TTL 1800 秒，过期后
状态自动变为 `expired`。公开视图字段：

| 字段 | 说明 |
|---|---|
| `credential_request_id` | 稳定请求编号（`creq_` 前缀） |
| `label` | 预填的凭据名称 |
| `kind` | `password` \| `api_key` \| `token` \| `cookie` \| `ssh_key` \| `other` |
| `site_name` | 站点名（可空） |
| `url` | 登录入口（可空） |
| `username` | 预填账号（可空） |
| `notes` | 用途 / 2FA 等备注（可空） |
| `sandbox_task_id` | 关联的沙盒任务 id（可空） |
| `expires_at` | 过期时间（Unix 秒） |
| `status` | `pending` \| `submitted` \| `cancelled` \| `expired` |
| `created_at` | 创建时间（Unix 秒） |
| `submitted_credential_id` | 提交后回填的凭据 id（未提交为空串） |

### 10.3 桌面 WebSocket 推送事件 `credential_request`

桌面通道在线时，后端经 `channels/desktop_ws.push_credential_request`
推送一帧（负载只有预填元数据，无秘密）：

```json
{
  "type": "credential_request",
  "credential_request": {
    "credential_request_id": "creq_…",
    "label": "…",
    "kind": "password",
    "site_name": "",
    "url": "",
    "username": "",
    "notes": "",
    "sandbox_task_id": "",
    "expires_at": 1770001800.0
  },
  "ts": 1770000000.0
}
```

桌面端收到后弹出高优先填写窗并预填 `label` / `kind` / `url` / `username` /
`notes`；保存调 `POST /vault/credentials`（带 `credential_request_id`），
取消调 `POST /vault/requests/{id}/cancel`。

### 10.4 手机 poll / socket 队列事件

手机端经 `channels/mobile.py` 的 `enqueue_event("credential_request", …)`
落入与消息共用的持久化轮询队列，并经 relay socket 实时发布。队列条目形状：

```json
{
  "id": "<uuid hex>",
  "turn_id": "<同 id>",
  "seq": 42,
  "type": "credential_request",
  "content": "",
  "user_id": "",
  "char_id": "",
  "timestamp": 1770000000.0,
  "credential_request": {
    "credential_request_id": "creq_…",
    "label": "…",
    "kind": "password",
    "site_name": "",
    "url": "",
    "username": "",
    "notes": "",
    "sandbox_task_id": "",
    "expires_at": 1770001800.0
  }
}
```

消费规则沿用 §4.2 的 durable queue 合同：`GET /mobile/poll` 不销毁消息，
`POST /mobile/ack` 确认后才清理；客户端按 `id` 去重、按 `expires_at`
判断过期，过期请求单不再弹窗。管理面板不走队列，直接读
`GET /vault/requests/pending`。

### 10.5 REST 端点（`/vault/*`，全部要求 `admin` scope）

| 方法与路径 | 请求体 / 说明 | 响应 |
|---|---|---|
| `GET /vault/credentials` | 列表 | `{"credentials": [<掩码视图>]}` |
| `POST /vault/credentials` | 见下 | `{"credential": <掩码视图>}`；带 `credential_request_id` 时另含 `credential_request` |
| `POST /vault/credentials/{credential_id}/reveal` | 无请求体；主人显式点击才可调用 | `{"credential_id": "…", "secret_value": "<明文，仅此一次>"}`，并写 `vault_revealed` 审计 |
| `PATCH /vault/credentials/{credential_id}` | 任意子集：`label` / `secret_value` / `kind` / `site_name` / `url` / `username` / `notes` / `enabled` | `{"credential": <掩码视图>}` |
| `DELETE /vault/credentials/{credential_id}` | 物理删除 | `{"deleted": true, "credential_id": "…"}` |
| `GET /vault/requests/pending` | 待填写请求单 | `{"requests": [<请求单公开视图>]}` |
| `POST /vault/requests/{request_id}/cancel` | 取消请求单 | `{"request": <请求单公开视图>}` |

`POST /vault/credentials` 请求体：

```json
{
  "label": "必填，1–200 字",
  "secret_value": "必填，1–8192 字，仅此请求体可携带明文",
  "kind": "password",
  "site_name": "",
  "url": "",
  "username": "",
  "notes": "",
  "enabled": true,
  "credential_request_id": ""
}
```

掩码规则：普通列表只提供元数据和布尔值 `secret_set`。为兼容旧客户端，
`secret_value` 和 `secret_preview` 保留固定全掩码 `••••••••`，不解密、不带尾号。

填写请求的目标字段若已预填可省略，不可改绑；无效、已取消或过期请求不新增。
同一请求相同内容重试返回原凭据，不再次唤醒；不同内容、原凭据已删除则返回 409。
凭据和绑定回执同一文件原子提交；请求台账保留中断恢复标记，由后续读取按照回执投影。
审计只写操作、结果、时间、来源及规范编号，不含正文、账号、明文或密文。

提交带 `credential_request_id` 的凭据后，请求单状态变为 `submitted`；
若请求单关联了 `sandbox_task_id`，后端向主脑发 Autonomy 信号，由主脑决定
用 `reply_sandbox_task(credential_ids=[…])` 续接。取消关联任务的请求单同样
发信号通知主脑标停或重派。

### 10.6 错误码

错误以 HTTP 状态 + `detail` 为错误码字符串返回：

| 错误码 | HTTP | 含义 |
|---|---|---|
| `vault_key_unavailable` | 503 | 无有效主密钥，保险箱 fail-closed |
| `credential_not_found` | 404 | 凭据不存在（reveal / PATCH / DELETE） |
| `credential_request_not_found` | 404 | 请求单不存在 |
| `credential_disabled_or_missing` | 400 | 沙盒注入时凭据被停用或不存在（工具侧返回，不经 REST 列表） |
| `credential_label_required` | 400 | `label` 为空 |
| `credential_secret_required` | 400 | `secret_value` 为空 |
| `credential_kind_invalid` | 400 | `kind` 不在允许集合内 |
| `credential_request_not_pending` | 400 | 请求单已非 `pending` 却被提交 |
| `vault_decrypt_failed` / `vault_store_corrupt` / `vault_requests_corrupt` / `vault_store_write_failed` | 400 | 密文或台账损坏 / 落盘失败 |
