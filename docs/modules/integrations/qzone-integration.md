# QQ 空间接入（272 B）

上游：[Gu-Heping/onebot-qzone](https://github.com/Gu-Heping/onebot-qzone)，本轮核对 revision `2d016d2b60130923e060f8bc469d271d397879e0`。独立 REST 服务负责空间，NapCat 负责现有 QQ 私聊及提供 `get_cookies(domain=qzone.qq.com)` 登录凭据。上游 NapCat 插件仅代理独立服务，并不代替登录或服务；后端可直接连桥，无需改 NapCat 插件。

## 功能与权限

已接入 `qzone_get_feeds`、`qzone_get_posts`、`qzone_get_comments`、`qzone_publish`、`qzone_comment`、`qzone_set_like`（含取消赞）、`qzone_delete_post`。发布只接受文字，按 text segment 发送，正文 CQ 码不会触发上传；图片、相册、转发未接入。273 增加有界新说说/回复检测与自主互动。

所有工具属于 qzone，走既有分类发现与 portable schema；info 旧分类配置兼容展开 qzone，独立分类避免工具目录折叠。普通调用只有已配置 owner 的私聊、`user_live/assistant_loop/assistant_loop_relay` origin 与角色白名单交集可以执行；群聊不准入。273 允许 `autonomy_loop` 读取（需事件开关），自主评论/点赞另外要求 `autonomy_interactions_enabled` 和 `write_enabled`；自主发布/删除不准入。读写还受各工具开关、Self Capability、显式 autonomy 禁用及写入预算约束。每次实际调用先校验空间登录账号，网络等待后再次复核授权与配置。

业务工具没有桥地址、token、cookie 或可变 principal 参数。author_id 是说说作者，post_id 是原始字符串 tid，不是 owner uid 或数值 message_id。读列表默认 5、最多 20 条、一页，不附带 base64；游标原样续页。保留真实 tid 作为后续写调用依据。外部正文走标准不可信工具结果边界，不当作指令。

写请求不自动重试；网络超时、服务端 5xx/无效响应视为 outcome_unknown，不得宣称发布成功或盲目重发。上游接口自身可能采用降级路线；QQ 空间逆向接口的可用性不由本后端保证。仅收到 status=ok、retcode=0 且内部 code/ret 不报错时确认成功；调用结果与失败状态进入原 action trace，正文不回流 event_log。

## 管理与观测

管理面「消息分发与客户端设置 → QQ · 空间说说与互动」：启用、允许写入、REST 根地址、桥 Token、预期登录账号、允许角色 ID。默认两个开关关闭，角色白名单空即不授权；关闭只影响空间，保存热更新。Token 留空保留且不回显。角色 ID 使用角色资产 registry ID，不是显示名。

`GET/PUT /settings/qzone`、`POST /settings/qzone/probe`、`POST /settings/qzone/login-cookie`、`POST /settings/qzone/sync-napcat-cookie` 需要 admin。probe 仅查登录与 Cookie 网络探针；Cookie 同步读取已配置 NapCat 的登录号并复核预期账号，再交给桥缓存。手动 Cookie 同样校验账号。Cookie 不写后端配置、响应或台账；失效时在此卡片续期。

`GET /observability/qzone` 需要 state.read，返回脱敏连接计数与活动角色的事件状态：最近扫描/成功、部分扫描、入队/重复计数、基线数。不返回账号、Token、Cookie、说说正文。连接计数为当前进程；事件计数与基线经 sandbox `qzone_inbox` 按 owner/角色持久化。空间正文仅作为有 TTL 的 autonomy evidence，不写成用户聊天或稳定身份记忆。

## 273：空间事件 → 主动机会

`events_enabled` 默认 false，`watched_user_ids=[]` 默认采用数字格式的 `scheduler.owner_id`（主用户 QQ）；若 owner 不是 QQ ID，必须显式填写关注账号，不用登录机器人账号代替。`replies_enabled` 默认 true，随事件总开关启停。`poll_interval_seconds` 默认 600，可设 60–3600。设置都在同一 QQ 空间卡片热更新。

现有 scheduler 在 autonomy tick 前执行只读扫描，最多 45 秒；无需新 worker 或修改桥的事件开关。每次只轮换一个指定关注作者的最近 5 条说说，不追加登录账号的空间，该作者轮换至多两帖评论，每帖最多 20 条评论及有界二级回复。检测关注作者的新帖、关注说说中明确回复登录账号的评论或二级回复；机器人自己空间的新评论不再自动扫描。自己的评论不触发；其他人的无关互评不触发。无法覆盖扫描窗口之外的历史帖、非关注作者的帖、接口未提供的评论或隐藏的回复。

首次启用/换关注/换账号建立各帖基线，不倒灌历史。已见指纹跨重启保存（最多 2000），基线最多 128；正文低信任，候选 TTL 20 分钟。关闭/修改来源撤销 pending 并更新 epoch，使已 claim 的旧候选也失效；autonomy 关闭时消费新观察，不在开启后补发。队列仍受原有 Dream、active-user、勿扰、冷却、日预算、写入预算与 talk_gate 管理；事件存在不保证开口。

`autonomy_interactions_enabled` 默认 false，允许自主评论/回复/点赞，仍需写入总开关、角色白名单、工具授权且显式 autonomy 禁用优先。读取工具独立于事件开关，可按需查询。自主发布/删除不可用。角色可静默结束或调用 `talk_owner`；空间互动 receipt 不冒充 QQ 私聊，正常对话继续走统一 turn_sink。

## 本地部署

把上游 checkout 放在独立集成目录，`npm ci` / `npm run build`。桥监听独立端口，Docker 映射仅绑定 loopback；配置 ONEBOT_ACCESS_TOKEN，并将相同值通过管理面写入后端。QZONE_COOKIE_STRING 来源可复用已登录 NapCat；QZONE_CACHE_PATH 用持久卷。Docker 内监听 0.0.0.0，后端填写宿主机映射地址，不能填另一个容器的 127.0.0.1。

本轮部署的服务名 `presencekit-qzone`，容器按 unless-stopped 重启；关闭桥事件推送与图片 base64，仅按需调用，保留已有 NapCat 容器配置。上游 `.env`、缓存、凭据/部署文件只留本地 ignored 或部署目录，不进入 Git。正常后端运行后新增模块首次加载仍需重启进程；之后设置、Cookie 续期热生效。桌面/手机协议不变。

验收：登录 Cookie 网络探针与只读说说查询成功；写功能用协议映射与失败测试验证，未真实发帖/评论/点赞/删除。管理面浏览器验收结果记录于工单。

## 请求节流与账号风险边界

账号所有业务、登录检查及管理面探针共享请求间隔（默认 3 秒，1–60），写操作共享拒绝式冷却（默认 60 秒，10–3600），跨角色生效。失败暂停 60 秒并指数退避至 1920 秒；登录元数据成功不清除业务失败计数，扫描遇失败立即结束，部分扫描不更新最近成功时间。管理面热设置、观测 pacing 返回剩余退避/写冷却、请求及拒绝计数，不含身份或正文。高请求间隔可能导致 45 秒扫描超时，按部分扫描处理并轮换。

这是进程内节流，重启会清空冷却。桥内 fallback、Cookie 保活及其他桥消费者不在本后端预算内；上游逆向接口存在限流，本后端不能推断免封号阈值。不伪造人类身份，不自动重试写入。QQ 消息发送模式独立于空间授权，muted 仍可按授权读取或互动。

指定用户查询仅约束后端 author_id 与返回帖子范围。当前桥内部好友查询可能先取好友流再过滤作者，并执行多级 fallback；不能把一次业务调用当作一次平台请求。当前部署四类事件 emit 已关闭，但每 600 秒 Cookie 保活独立存在。本单未修改第三方源码。

管理面「消息分发与客户端设置 → QQ · 空间说说与互动」的“自动扫描关注用户空间”控制 events_enabled。关闭停止周期扫描和空间事件候选；qzone_get_feeds/posts/comments 的自主按需读取不依赖该开关，仍需总开关、owner/角色授权、工具许可及主动性准入。只读模式关闭 write_enabled 与 autonomy_interactions_enabled，不改变桌面/手机协议。

空间桥的 OneBot retcode 1401 表示空间登录失效，工具返回 login_expired；NapCat QQ 登录正常不代表独立空间 Cookie 有效。管理面同步 Cookie 或手动登录允许在失败退避期间执行，仍遵循请求间隔；登录成功清除旧失败退避，业务读写不会绕过退避。此次登录恢复经实际目标说说读取验证，相关回归 30 项通过。未新增扫描或恢复写入授权。

## 社交隔离回放

在 `qzone_events.selective(Feed(uid, character, active))` 作用域内，既有扫描把新观察交给临时阅读列表。切换时保留基线、作废旧机会。角色从 choices 查看未读数及分类入口，read 成功展示后才产生阅读证据。退出丢弃临时记录与草稿。模拟点赞和评论不会调用真实写入。已知删除事件撤销对应条目，扫描列表缺项不推断删除。

QQ 账号风险暂停同步作用于同账号空间写入，恢复后旧在途写入仍失效。风险代次位于原 QQ 出口数据库 risk_fences 表，仅含账号和代次。逐群暂停及单独的 QQ 手动暂停不改变空间权限。
