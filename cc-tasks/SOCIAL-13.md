# SOCIAL-13 主动发起话题与独立私聊

当前 OneBot 接入见 [FIX-02](SOCIAL-FIX-02.md) 和 [FIX-03](SOCIAL-FIX-03.md)。下方旧版模拟范围、默认限制和当时未接入项仅用于追溯。

**QQ 隔离回放通过** · [总单与共同约束](SOCIAL-00.md) · 依赖 [11](SOCIAL-11.md)

**体验目标**　在明确开放的范围内，即使你不在，他也可以主动向熟人问起上次的约定。拒绝和停止联系同样有效。

## 接入位置

独立后续阶段。核对 `core/autonomy/runner_cycle.py`、`core/autonomy/talk_gate.py`、`core/qq_service.py` 和 07 投递边界。QQ 可独立验收，TG 开放前另需 [12](SOCIAL-12.md)。

QQ 依赖 [QQ-03](SOCIAL-QQ-03.md)。主动新建邮件还需 [MAIL-02](SOCIAL-MAIL-02.md) 的邮箱独立授权。任何主动能力都不包含论坛发帖。

## 施工清单

- [x] 分别授权主动发起群话题、接收其他人私聊和主动向特定人私聊。新主动能力默认关闭，已有其他用户私聊设置不视为主动许可。好友申请、邀请、转发文件、私人设备及代替主用户承诺均不随之开放。
- [x] 基于真实共同经历、未完成约定和兴趣产生候选。复核受众、对方意愿、冷却、安静时段、资源和当前可发送能力。被拒绝、拉黑或要求停止后不再追问。群内沉默不得自动转为私聊。
- [x] 外部私聊单独建立数据范围、上下文和发送出口。主用户与第三人谈话默认互不转述。新发送需明确的新授权，不能复用过期群回复范围。平台不支持时保持不可用。

## 验收

- [x] 群内允许主动、私聊关闭时，角色只能在合适的群发起话题。仅授权一人的私聊不波及同名账号。停用、撤权、拒绝与重启后均无过期补发。
- [x] 私聊中透露的事情不能回流群聊或主用户聊天。关系好感上升、收到点名、角色想帮忙均不能解锁工具和其他目标。

## 交接记录 · 2026-12-31

基线 480d4f5。公开场合与指定熟人分别一次授权。移除预置台词、逐条审批、自设日限额及小时冷却。角色可根据已展示摘要、已读原文、同群经历、心情兴趣自由起草或沉默。模型不能选择收件人、命令、工具或私聊转发。只在隔离测试里使用主模型回调，不把私聊 talk_gate 或主用户预算挪作社交发送。沿用 Participation 冷却与 QQ 出口保护，不启用真实发送。第三方桥、官方、TG、主动邮件分别验收，本单只覆盖 OneBot 模拟。语义和说话频率未做真实模型盲评。

Windows Python 3.12。初测私信 fixture 使用了与注册时不同的连接，改为沿用实际接入实例。取消额外限制后执行 `.venv/Scripts/python -m pytest -q tests/test_social_initiative.py tests/test_social_guests.py tests/test_social_attention.py tests/test_social_qq.py tests/test_social_history.py tests/test_qq_guard.py --tb=short`，61 通过。补摘要路径后执行 `.venv/Scripts/python -m pytest -q tests/test_social_initiative.py tests/test_social_digest.py --tb=short`，32 通过。回退关闭主动授权并 revert 本单，重启不恢复草稿。
