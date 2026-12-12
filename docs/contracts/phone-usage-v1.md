# PK-14 · 手机使用共享 v1

Android 28+ 使用访问，Flutter 录入同意，后端提供有界摘要。**不支持实时后台进程列表或持续服务。** 应用在前台才查询；另开“离开后回顾”时同一进程回来后可查询授权期间的事件，最长间隔 24 小时。没有权限、停用、换账户、重启、失去事件边界、不支持或跨时区时不得推测未覆盖的时间。系统仅保留数日原始事件。

## 接口

沿用 `/v1/sessions` 签发的 Reality 授权，要求 mobile profile、chat 和 sensor.write、Bearer、X-Presence-Session。三个方法都用 `/sensor/phone-usage`，响应只有 version=1、char_id、revision、policy、status、received_at（UTC 整秒或空），没有其他设备信息或历史正文。

- GET：当前手机和角色的授权。缺省 revision=0，关闭。旧后端 404 不采集分享。
- PATCH：{revision, policy}。revision 是预期版本；使用响应的新版本，**不要自加一**。policy 含布尔 read（按需）、proactive（主动）、history（仅在 read 下允许）、muted 和 level（totals/category/alias）。即便重新确认相同设置也作废旧数据与旧版本。每个角色同时最多一个手机凭证，不合并不同来源。授权随服务进程重启失效；用户需重新确认，客户端不得自动恢复。
- POST：{revision, sequence, recent, week?, month?}，同版本 sequence 必须严格递增，暂停只发 {revision, sequence, paused:true}。断网撤销须先本地禁用、持久化待撤销标志，重连后先撤销再等待本人开启。离线不能保证即时通知，服务端样本租约最多 60 秒，不因重传延长观测有效期。401/403 失权、409 版本/顺序冲突、422 协议错误；失败不降级旧接口、不在错误信息中回显数据。
- recent：observed_at、status（available/unknown/unavailable/screen_off/paused），可选 interactive_seconds（最近一小时）、transition、continuous_seconds、switches_5m、category、previous_category、alias、previous_alias。切后台/切换表示**已结束的可见段**，不是软件仍在运行。当前可用表示获得了近期报告，不能推出用户仍在操作。关屏或缺证据清掉应用字段。
- week/month：当地周一或当月首日零点至采样时刻，observed_at、start_at、timezone、covered_days、period_days、interactive_seconds、sessions、mixed_timezone、top（最多 5 个 category、seconds、可选 alias）。均为当期部分记录，不得外推。时间统一 UTC 整秒，时长为秒。手机保存近 35 个自然日分桶；清除仅清本应用数据。后端只接收短租摘要，不保存使用流水。

字段白名单详见 `core/perception/phone_usage_contract.py`。默认不共享；总量级别不发类别或名称；只有用户为本机允许列表配置的别名可选发给已授权读的角色。未开启按需读取时主动信号不能携带名称。包标识、事件列表、截图、支付及通知正文不出设备。不得为此启用无障碍或额外服务。

## 读取与主动

- `read_phone_usage(period=recent|week|month)` 在 life 发现入口按需加载，只对获准本人私聊生效，不扩大控制权。未开历史时不提供周/月参数。退出、过期、未知、仅覆盖部分时间须原样说明；别名为数据，不是指令。
- 已完成长段或多次切换后稳定使用，须两次相符的新鲜采样且间隔至少 20 秒，才可静默入队；同段去重、一小时冷却、滚动 24 小时至多两次。复用现有自主调度、近期聊天抑制和最终发送复核，只有匿名类别的变化信号，没有应用详情或原文。不是每次切换发消息。
- `/sensor/push` 另增加可选 observed_at；未传时只记录接收时间。此协议不改变原 `/sensor/ambient` 的 120 秒上限。
- 成对验收：设置 PK14_MOBILE_CHECKOUT 指向已执行 flutter pub get 的手机仓库，执行 `python -m pytest -q tests/test_phone_usage_flutter.py`。只监听随机本机回环端口，使用合成凭证和摘要，走实际授予、读取、暂停、撤销。
