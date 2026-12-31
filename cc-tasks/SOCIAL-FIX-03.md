# SOCIAL-FIX-03 人物、记忆与管理面核查

**正式代码已接入，隔离验收通过** · [总单与硬约束](SOCIAL-00.md) · 前置为[FIX-02](SOCIAL-FIX-02.md)

**本单是一个完整阶段。未经用户明确同意不得新增或变相恢复限制。全部改完再集中跑测试，禁止改一点跑一点。** 旧分单只供查需求。阶段中可编写测试和检查差异，不拆小批验证或提交。

## 体验目标

群友改名或从群里转到私聊，角色知道是谁，也守得住私下约定。你能查明他是没看、没想回、没权限，还是发送失败。

## 接入位置

串起 [身份](SOCIAL-03.md)、[关系](SOCIAL-08.md)、[群友私聊](SOCIAL-QQ-03.md)、[共同经历](SOCIAL-09.md)、[个人经历](SOCIAL-10.md) 和 [管理面](SOCIAL-11.md)。重点核对 `core/social_review.py`、`admin/routers/social_review.py`、`admin/static/js/social-review.js` 与 `admin/static/js/client-settings.js`。

## 施工清单

- [x] 从真实群消息与其他用户私聊接入人物、称呼、关系证据和共同经历。群友私聊有独立的连续历史。已确认同一人可延续合适的共同话题，未确认不合并。关系变化不能解锁私有工具，也不能泄露私信存在。
- [x] 让已读经历按角色选择进入相应关系、个人记忆、心情与日记候选。只有摘要就保留摘要来源，清未读不造记忆。修正或删除后重建相关索引与派生信息。
- [x] 区分收件缓存和长期记忆。审查 1～168 小时、2000 条、4 MB、7 天、90 天等对可读范围与关系存续的实际影响。不得让短期缓存过期无条件抹去获准的长期经历。保留明确删除与保密要求。可选保留策略在面板列明作用对象、实际效果与缩短后果。
- [x] 逐项对照管理页、API、持久存储、热更新和最终消费者。补全人物身份、按人联系范围、拒绝联系、关系纠错、未读与特别关注、模型路由、记忆策略及各渠道状态。管理员看面板不能替角色已读。面板无对象时提供接入入口或具体缺失原因。
- [x] 梳理运行时代码、提示词、注释与旧工单中“仅测试”“永不发送”“只允许”等措辞。只有真实适用的作用域才保留。移除过时限制及相应误导说明，禁止只删注释不改行为。

## 阶段末统一验收

- [x] 从群中相识、改名、私聊、再回群到纠错、遗忘与重启，核对实际召回、发言与不该出现的副作用。同名陌生人不继承熟人记忆。
- [x] 从面板改动每项用户策略，对照运行结果和重启后结果。记录设置位置、实际消费者及缺口。证明“角色沉默”和“程序挡住”显示为不同结果。

## 接力与交付

中断时只记已改范围、未完成项和待跑命令。完成时按总单统一记录限制依据与移除项、面板入口、版本、实际命令和结果、待验与回退。失败先集中修复再定向复测。勾选本单与总单对应进度，一次交付整个阶段。

## 实施记录 · 2027-01-01

版本 social-fix03-0101。入口为消息分发与客户端设置中的 QQ 回复范围及社交与决策回放。账号和授权核验、拒绝联系、受众隔离、来源撤回、幂等保留。移除默认七天、2000 条、4 MiB、页数、168 小时上限、90 天上限和按同文时间压制。已有明确时长继续使用。新增表、使用范围、管理接口和删除后果见渠道及功能控制文档。

回退以整阶段反向提交，原库和新增表均纳入备份。回退旧代码前须注意旧默认淘汰逻辑可能删除长时缓存。未对真实账号试发，未部署。日记候选和心情仅在授权场合使用，未向主用户日记自动转写。

### 阶段末验收

- `.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_qq_social_runtime.py tests/test_social_qq.py tests/test_social_guests.py tests/test_social_identity.py tests/test_social_relations.py tests/test_social_history.py tests/test_social_life.py tests/test_social_delivery.py tests/test_social_participation.py tests/test_social_initiative.py tests/test_social_disclosure.py tests/test_social_attention.py tests/test_social_digest.py tests/test_social_channels.py tests/test_social_inbox.py tests/test_social_controls.py tests/test_social_replay.py tests/test_social_telegram.py tests/test_admin_i18n_assets.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_architecture_gate.py::test_real_admin_static_passes_architecture_gate`。204 通过、6 失败、1 项默认排除。合成管理请求需剔除只读 revision。确认好友获得本地记忆能力后旧的跨场所投影接口可能把来信印象带出私聊，已在写入和查询都按 letter 来源限定原会话。
- `.venv\Scripts\python.exe -X utf8 -m pytest -q --disable-warnings --tb=short tests/test_qq_social_runtime.py tests/test_social_guests.py tests/test_social_channels.py tests/test_social_identity.py tests/test_social_disclosure.py`。44 通过，合并证据 210 项通过。新增用例包含默认不定期清理、720 小时设置、1 小时到期、长期概述与摘要撤销、重启、私聊连续性、同名隔离、纠错和拒绝联系。按人联系和记忆设置写入社交库，由收件、选择、记忆和发送实时读取。
- `node tests/admin_acceptance_browser.cjs`。ADMIN_TEST_URL 为本机仅提供静态资源的服务，ADMIN_TEST_BROWSER 为 Chrome。合成 API 测试通过，已核对 qq-memory.png。模型语义效果另待真实场景盲评。
