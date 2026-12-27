# 后端 API 参考

`admin/admin_server.py` 是路由注册真值；各端点的请求/响应 schema 以运行中的
`/openapi.json` 为准。本页是跨端协作的稳定入口（薄索引）：只保留总览、鉴权与
scope 的概念说明和查看方式，**不再维护端点清单正文**——精确端点、方法、参数与
schema 一律以 `/openapi.json` 与各 router 定义为准，避免人工表与代码漂移。

桌面 WebSocket 消息与 action 契约不由 OpenAPI 描述，跨仓总览见
[三仓接口契约（three-repo）](three-repo/)，桌面字段细节见 PresenceKit-desktop 仓的
`docs/protocol-v0.md`。
desktop / mobile 共用的聊天请求体可选字段（如 reply_to 引用回复）见 [backend-integration.md](backend-integration.md)。

桌面回放可在[单场回忆权限](three-repo/dream-recall-access.md)查看旧梦确认边界。

## 鉴权与连接

除根路径和明确标为禁用的旧 `/chat` 外，HTTP 管理接口均需
`Authorization: Bearer <token>`。具体 token scope 由对应 router 的依赖声明决定；scope
常量及 profile 映射见 [security.md](../modules/security/security.md)。WebSocket 也只接受这个 header，不接受
query token。

| 方法 | 路径 | 最低 scope 类别 | 消费方 |
|---|---|---|---|
| WS | `/ws/desktop` | desktop | PresenceKit-desktop 桌宠 |
| WS | `/ws/device` | device | presence-device 固件 |
| POST | `/desktop/chat`、`/desktop/activate`、`/desktop/wake` | desktop | PresenceKit-desktop |
| GET | `/mobile/relay/config` | mobile profile + chat + Reality grant | [手机通知中继租约](three-repo/mobile-relay-bootstrap.md) |
| POST | `/mobile/chat` | mobile | PresenceKit-mobile 手机前台主对话 |
| POST/GET | `/mobile/activate`、`/mobile/deactivate`、`/mobile/push`、`/mobile/ack`、`/mobile/poll` | mobile | PresenceKit-mobile |
| POST | `/upload/ingest`、`/transcribe` | desktop / admin | 桌宠、手机端 |
| GET | `/system/health`、`/system/status` | read/admin | 客户端状态页、运维 |
| POST/GET | `/v1/owner/turns`、`/v1/owner/turns/{client_turn_id}` | owner-input (`chat`) | 外部硬件、脚本和本地适配器；行为合同见 [owner-turn-api.md](owner-turn-api.md) |

## 端点目录（指针）

本页不再逐条罗列端点。查端点用以下真值源：

1. **`/openapi.json`**：服务运行后访问 `GET /openapi.json`，含全部已注册路由的
   方法、路径、请求/响应 schema 与 scope 依赖，是端点清单的唯一精确来源。
2. **router 定义**：`admin/routers/*.py` 各文件按域定义路由；是否注册以
   `admin/admin_server.py` 的注册为准。
3. **历史留底**：2026-12-02 改为薄索引前的人工端点表已随同日删除审计移出当前树，
   如需历史对照请查 git 历史中的 `docs/archive/contracts/api-reference-endpoint-catalog-2026-12-02.md`，
   不得作为现行依据。

## 维护约定

1. 后端改 router 时无需再同步人工端点表；只需确认本页的总览、鉴权说明与
   指针仍然成立，消费方以 `/openapi.json` 对账。
2. 客户端仓不得再维护独立的后端端点清单；应链接到本页，并以 OpenAPI schema 生成或校验调用。
3. 改鉴权时同时更新 [security.md](../modules/security/security.md) 与本页的“鉴权与连接”。

## 气泡心情

POST /v1/chat/moods 使用 chat 与 X-Presence-Session。读取传 turns（最多 64 个稳定轮 ID），返回 rows 和 palette。写入传 turn、服务端 anchor、version、op、emoji（空串撤销）。409 刷新，conversation_changed 的 mood 只刷新当前态，断线重读。无锚点不操作。
