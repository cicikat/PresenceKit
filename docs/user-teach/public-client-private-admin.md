# 公网接入与单人鉴权（简明版）

单人部署的拍板口径：**公网 Nginx 默认放行透传到后端，统一由后端 Token + 失败限速把关**；手机、桌面、管理面板共用同一条公网 HTTPS 入口，不再按路径拆白名单。后端仅监听回环地址；数据库、NapCat OneBot/WebUI、小红书 reader 不发布公网端口。

## 为什么不再用默认拒绝白名单

旧版 `build_public_api_allowlist.py` 生成 `default 0;` 的方法+路径白名单：任何新接口、漏标 scope 的接口都会被 Nginx 拦成 HTML 404，面板升级后频繁半残。现在改为 **deny-list 模式**：

- 生成的 map 为 `default 1;`（默认放行），只保留极小黑名单（见下）；
- 新增接口零维护立即可用，不需要升级后重新生成名单；
- 真正的门禁在后端：无 token / 无效 token 恒回 401 JSON、同 IP 60 秒失败 10 次触发 429（封 300 秒）、安全事件写审计（不记 token 原文）；
- 后端鉴权为单人统一登录态（`admin.unified_owner_auth: true`，默认开）：除 `development.run` 合成测试 token 仍硬隔离外，legacy-admin / panel / desktop / mobile / owner-input 等常规所有者 token 等价，手机和桌面端已写入的 token 无需重签。纯外设受限 token（sensor / device / integration / companion）不受影响。

## 极小黑名单（网关层拦截）

只有以下路径在 Nginx 层直接拒绝，其余全部放行：

- `/system/secrets-book` 与 `/system/secrets-book/open`：会在宿主机桌面打开本地 `secrets.local.yaml`，绝不能经公网触达（后端另有 localhost 判定加固，带非回环 `X-Forwarded-For` / `X-Real-IP` 的请求一律不算本机，双保险）；
- `/openapi.json`、`^/docs`、`^/redoc`：只喂爬虫扫描，不影响任何功能。

## 反代模板（单用户简明版）

在服务器安装目录、已有离线备份与可回滚 Nginx 配置的前提下，先备份旧规则，再生成新 map：

```bash
cp /etc/nginx/conf.d/presencekit-public-routes.conf \
   /etc/nginx/conf.d/presencekit-public-routes.conf.bak
./.venv/bin/python scripts/build_public_api_allowlist.py \
  --output /etc/nginx/conf.d/presencekit-public-routes.conf
nginx -t
```

脚本默认就是 `--mode deny-list`；确需旧版严格分离时才显式加 `--mode legacy-allowlist`（按路由 scope 生成 `default 0;`，每次升级后必须重新生成）。

公网 HTTPS server 的代理 location 沿用同一个 map 变量：

```nginx
location / {
    if ($presencekit_public_allowed = 0) { return 404; }
    proxy_pass http://127.0.0.1:8080;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 600s;
    proxy_buffering off;
}
```

检查通过后 `systemctl reload nginx`。

## 回滚步骤

新模式出现异常时，恢复备份即可回到旧白名单行为：

```bash
cp /etc/nginx/conf.d/presencekit-public-routes.conf.bak \
   /etc/nginx/conf.d/presencekit-public-routes.conf
nginx -t && systemctl reload nginx
```

后端侧如需临时恢复按 scope 严格分层，在管理面板功能开关关闭「单人统一鉴权」，或在 `config.yaml` 设 `admin.unified_owner_auth: false` 后重载配置；token 本身不需要重签或轮换。

## 验收与故障定位

- 用管理员 / 手机 / 桌面任意一个有效 token 登录后，首页、`/logs`、`/model-presets`、`/settings/*`、`/observability/*`、`/auth/tokens` 都应正常返回 JSON，不应再出现 HTML 404 或端别 403；
- 未带或错带 token 必须明确返回 401 JSON；公网请求 `/system/secrets-book` 仍被拒绝；
- 现有桌面端、手机端不更换 token 直接重连，收发消息正常；
- 区分 Nginx HTML 404、应用 JSON 401/403/404 与 TLS/网络错误：面板若提示「网关返回 HTML …」，说明请求被反代层拦下或路径未命中，先查 Nginx 配置是否已切到 deny-list 模式。

部署时主动轮换的服务器 `admin.secret_key` 不会自动写回维护机的旧 `config.yaml`。这是部署操作造成的配置差异，不是 `remote_server` 自动换密钥，也不是配置读取链路错误。凭据仅写本地 ignored 交接文件，不记录在本文。
