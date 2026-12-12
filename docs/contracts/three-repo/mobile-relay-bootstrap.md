# PK-23B · 手机通知中继引导

## GET /mobile/relay/config

仅当前已登录 **mobile** 单 profile（严格 chat scope）和同凭据签发的有效 Reality 授权。
请求头为 Authorization: Bearer … 和 X-Presence-Session。无路径参数、查询串或请求体；
不从客户端接受 owner、角色、服务器、topic 或密钥。既有鉴权、限速、会话错误直接沿用，
不新增错误码。不能以 admin、桌面端、设备、owner-input 或统一权限替代。手机只在 HTTPS
后端登录或开启通知栏后请求；服务端根据可信 ASGI scheme 判断 TLS，不解析客户端自报的代理头。
反代必须只信任已配置代理的转发头。响应不准缓存，不准记录响应或 token。

成功 HTTP 200（下列互斥，尖括号仅描述类型）：

- `{"mode":"legacy","relay":null}`：实例未声明托管配置；可以保留原手填路径及原信任规则。
- `{"mode":"disabled","relay":null}`：撤销、过期、范围不匹配、配置异常或传输不安全；停用下发覆盖，不启用存量手填，轮询。不同原因故意不区分。
- `{"mode":"managed","relay":{"base_url":"<https origin>","topic":"<pk-32hex>","token":"<read only>","expires_at":<int>}}`：完整有效租约。expires_at 为 UTC Unix 秒，向下取整，取外部密钥到期、授权到期和当前时刻加 24 小时的最早值；到期即停，不能本地延长。topic 匹配 `^pk-[0-9a-f]{32}$`，token 是 16–512 个 ASCII 字符，字符集 `[A-Za-z0-9._~+/=-]`。只用作对应中继源订阅的 Bearer 请求头，不进 URL、UI、日志、错误、明文存储或后端 API 请求。

非 200、无 mode、未知值、解析失败、缺字段或不可信：保留存量数据，本次轮询，不阻塞常驻条。
按绑定的后端 origin、凭据、owner、角色、会话划分覆盖。注销、切换、失效后不可复用。
轮询/ack、FCM、通知去重和信号载荷保持原合同。管理面独立填写托管配置，不回显读写密钥；手机能力页只读状态，
不增日常开关。桌面无改动。真机后台、厂商省电、重启、划掉及朋友实例验收不属于协议保证。

## 部署方（不自动创建外部账号、ACL 或密钥）

默认不启用。未声明 PRESENCEKIT_MOBILE_RELAY_FILE 和 PRESENCEKIT_MOBILE_RELAY_ADMIN_DIR 时继续原 relay_* 发布。
若声明 PRESENCEKIT_MOBILE_RELAY_FILE，始终优先使用部署文件（即使为空或不可读也不改投其他配置），
面板只读。仅使用绝对路径指向的、
仅服务账号可读、位于仓库及公开目录外的独立 JSON 密钥文件（POSIX 权限 0600 或更严，Windows 需 ACL）。
每个进程仅绑定一组订阅范围，所有字段由部署方配置，不能由手机、普通配置写接口或角色提供：

- instance_id：与部署环境 PRESENCEKIT_INSTANCE_ID 精确一致，实例间唯一。
- owner_id、char_id：精确字符串，必须与当前服务端 owner 及授权/入队身份匹配。
- base_url：经部署方确认的公网 HTTPS DNS 裸源，仅允许 1–65535 端口，规范化省略 443，
  禁 IP 字面量、私网解析、凭据、路径、参数、片段、重定向。托管不会默许任何私网 HTTP。
- topic_seed：每次用 secrets.token_hex(32) 在部署端独立随机生成；只供服务端派生，不下发。
  取 UTF-8 的紧凑 JSON 数组 [instance_id,owner_id,char_id]（不转义非 ASCII），
  以种子的 32 字节为键做 HMAC-SHA256，前 32 个小写十六进制字符加前缀 pk- 得到 topic。
  预配 ACL 时调用 core.mobile_relay.topic_for(seed,instance,owner,character) 计算，不将种子放入命令行。
- read_token、publish_token：中继服务预先签发的独立只读、只发凭据，仅授权以上单个 topic；禁止复用
  旧 relay_token、手机/管理员凭据或其他实例凭据。部署方必须先在中继侧验证权限与真实到期时间。
  本系统不具备第三方权限探测、签发、撤销能力，缺少这种能力的中继不应配置。
- expires_at：UTC Unix 秒整数，不晚于真实密钥到期时间。

新旧客户端切换时，先准备新 topic 和独立 ACL，再原子替换配置并重新获取；禁止回退旧密钥。
撤销须立即在上游撤销旧读/发密钥并结束订阅、替换文件为 {}（环境变量仍保留）、停止旧 topic 发布；
客户端下一次刷新收到 disabled。撤销仅凭本地文件无法终止已建立的外部 SSE，不能视作即时断开。
缺文件、非法、过期或不匹配均不改投旧全局通道，已入队消息仍由 poll 消费；同时取消两项配置来源才会恢复旧全局模式；这不是撤销。没有上游 ACL/密钥时使用轮询，不下发旧全局发布凭据。

## 可选：由管理员填写（仅后端）

1. 部署端在仓库和公开目录外预建实例独占的本地目录。POSIX 服务账号所有、0700，Windows
   只授权服务账号的目录 ACL。未指定 FILE 时，设置 PRESENCEKIT_INSTANCE_ID（实例间唯一）和
   PRESENCEKIT_MOBILE_RELAY_ADMIN_DIR（绝对路径，非链接），重启。声明目录即选择托管模式；
   未保存完整配置时仅轮询，不会回退旧 relay_*。服务端不接受网页输入文件路径。
2. 用管理员令牌从同源 HTTPS 打开「消息分发与客户端设置 → 手机前端 → 手机通知中继」。
   核对角色，点「生成主题」，复制该主题在中继端配置两组独立 ACL 和有效期。地址只填公网
   HTTPS 源（不含路径、账号或查询串），填手机只读密钥、后端只发密钥及不晚于真实到期的本地时间。
   保存即切换。面板不测试网络或上游权限；实际下发和发布仍走原来的 DNS 和传输校验。
3. 「仅更新有效期」保留地址、主题与密钥；「轮换密钥」准备新主题，填齐两份新密钥保存才替换。
   编辑期间或取消轮换不会改变当前订阅。换角色、换 owner 或陈旧页面不能改写原绑定。
   「撤销」删除本地凭据并强制轮询；仍须在外部撤密并关闭旧连接。勿把旧部署文件留作备用。
4. GET /settings/relay/mobile 仅返回来源、状态、当前角色标识、公开源、主题、到期时间和并发版本。
   PUT 同路径只接受 version + action（prepare/cancel/save/renew/revoke），save 另需 base_url、
   read_token、publish_token、expires_at，renew 只额外接受 expires_at。严格 admin，不接受统一
   登录态提升；请求体不得记日志。单实例使用 mobile-relay.json 和专用锁；同目录原子替换。
