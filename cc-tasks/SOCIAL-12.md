# SOCIAL-12 Telegram 文本群适配

**隔离回放完成，平台联调待验** · [总单与共同约束](SOCIAL-00.md) · 依赖 [11](SOCIAL-11.md)

**体验目标**　同一角色在 QQ 和 Telegram 都能自主翻群，知道自己在各处实际看到了多少。

## 接入位置

按 02 的平台无关事件接入，核对 `core/im_ingress.py`、`channels/registry.py` 及管理面连接设置。施工时核验选用的 Telegram 接入方式、账号授权及事件能力。

## Telegram 接线

- [x] 首期按 Bot API 设计。接入配置独立管理令牌和允许的群。每个实例只启用一种更新接收方式。按 bot 与 update_id 去重，持久接收后再推进游标或确认。断开与换 bot 使旧任务失效。
- [x] 以 chat.id、message_thread_id、message_id 定位消息。保留 from、sender_chat、entities、reply_to_message 和 edited_message 的区别。机器人用户名提及按实体解析，不能把转发署名或匿名管理员识别为主用户。按原话题和目标消息回复，失去目标不自动改发群根。
- [x] 区分实际隐私模式、权限和事件订阅，未交付的普通文本不记为已看到，不为获得更多输入自动提权。将回复结果映射为确认、拒绝或未知。频率限制遵守 retry_after，禁止盲重发。回放跨话题同名、编辑、重复更新、无权发送与响应丢失。

核对 [Telegram Bot API](https://core.telegram.org/bots/api) 和 [机器人接收范围](https://core.telegram.org/bots/faq)。

## 施工清单

- [x] 明确文本、群、话题、引用、提及、匿名身份、编辑、撤回、回执和历史可用范围。能力缺失时标为未知或不可用，不能把未收到的内容说成无人讨论，也不绕过平台限制补拉。
- [x] 接入账号、群、话题和消息 ID 完整定位。适配重连去重、迁群、乱序及未能确认的投递，回复落在原平台原会话。新平台主用户身份须独立确认。
- [x] 复用已有阅读、摘要、特别关注、参与、隐私和关系判断。分别配置收件范围、保留期限及发送模式，不把 QQ 的权限自动继承到 TG。

## 验收

- [x] 对两个适配器输入语义等价的合成事件，比较可见候选、已读范围、引用、沉默和投递目标。平台只交付点名消息时不展示虚构的全群未读或摘要。
- [x] 同一数字 ID 分属两个平台，绑定前后均不串原文。模拟匿名代发、话题关闭、重连更新和禁言。仅模拟通过时将真实平台联调标待验。

## 交接记录 · 2026-12-31

基线 449d87e。核对本单 Bot API 与 FAQ 的 webhook、实体、可见范围、回复参数、迁移及退避。外部群不进 IMIngress 主用户业务处理或 registry.broadcast。仅受信宿主提供已核实 Bot 和群清单，未开放联网设置、真实 webhook、生产令牌或真实试发。

Windows Python 3.12，`.venv/Scripts/python -m pytest -q tests/test_social_telegram.py tests/test_social_controls.py tests/test_social_delivery.py tests/test_social_identity.py tests/test_social_channels.py tests/test_social_topics.py tests/test_social_qq.py tests/test_admin_i18n_assets.py --tb=short`，88 通过。补充停用时编辑不得复活、旧场景复验后，`.venv/Scripts/python -m pytest -q tests/test_social_telegram.py tests/test_social_history.py --tb=short` 23 通过。Chrome 隔离 FastAPI 真实管理页片段展示两平台，核对隐私受限、无令牌和逐群停发。回退 disconnect、取消适配器注册并 revert 本单。
