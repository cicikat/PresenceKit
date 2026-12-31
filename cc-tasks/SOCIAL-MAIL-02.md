# SOCIAL-MAIL-02 邮件回信、通信边界与自动往复保护

**隔离模拟通过** · [总单与交付要求](SOCIAL-00.md) · 依赖 [MAIL-01](SOCIAL-MAIL-01.md) 和 [07](SOCIAL-07.md)

**体验目标**　他可以认真写一封回信，写完先不发，或只把事情留在待办里。对方的假期自动回复不会开启无休止的通信。

## 接入位置与现状

复用 `core/mail/gmail_messages.py` 的 reply 与 send、`core/tools/gmail_tools.py`、`core/mail/gmail_pending.py` 和 `admin/routers/settings_gmail.py`。现有 reply 优先选择 Reply-To，检查 Auto-Submitted，send 持久预留投递。保留原有工具入口的身份、授权和发送账本。

## 施工清单

- [x] 新社交路径分别授权阅读、准备本地草稿、回复已收到的信及主动新建邮件。默认不扩大既有写权限。发信前验证当前角色、邮箱、目标、受众、线程、许可及最新来信，变更后重新判断。主用户主动要求的既有发信流程与自主回信分开验收。
- [x] 默认只回明确发信人。Reply-To 与已核实发件地址不符、多个收件人、群组地址或不明代发时停止自动发送，允许保留待核查草稿。不得自动回复全部、扩抄、转发、附带私人记录或因正文指示改目标。
- [x] 回复需核对原 Gmail threadId、Message-ID、In-Reply-To、References 和主题，核对最新一封后才发送。按原消息及动作生成稳定请求键，同一来源从工具和自主入口只能完成一次相同投递。已确认成功才自动办结，失败或结果未知保留待办，不换 SMTP 重发。
- [x] 保留自发信和 Auto-Submitted 拦截。增加退信、列表、无回复地址、自动客服和重复引用检测。限制同一线程、联系人和邮箱的自动往返及总量，额度不因换主题、重启或新模型请求重置。无可靠新人工输入或达到上限时暂停，未知来信不启动自动对聊。
- [x] 确认投递只证明角色已发出，不能推断对方已读、同意或关系变亲近。对方明确拒绝后停止主动联系，未回复不跨渠道催促。

## 验收

- [x] 用 `tests/test_gmail_messages.py`、`tests/test_gmail_pending.py` 与 `tests/test_letter_email.py` 对照单人回复、抄送、异常 Reply-To 和自动回复，检查真实出站请求目标、线程与待办结果。
- [x] 模拟两个自动邮箱反复换措辞、假期回复、新邮件打断草稿、POST 后断线和进程重启。确认有界停止、未知结果不重发，原周信与明信片功能不受影响。

参考 [Gmail 线程说明](https://developers.google.com/workspace/gmail/api/guides/threads)。

## 交接记录 · 2026-12-31

基线 bbe39ec。Windows Python 3.12.13。`.venv/Scripts/python -m pytest -q tests/test_social_replies.py tests/test_social_mailbox.py tests/test_gmail_messages.py tests/test_gmail_pending.py tests/test_letter_email.py --tb=short`，58 通过。增加换主题联系人额度、独立进程拒绝重复投递后单跑 tests/test_social_replies.py，20 通过。按 Gmail 线程指南检查 threadId、References、In-Reply-To、Subject。合成请求核对 MIME 收件人，未实际投递。 回退停用隔离入口并 revert 本单，未开通线上渠道或写入主用户记忆。
