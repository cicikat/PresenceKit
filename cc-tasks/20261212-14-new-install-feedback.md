# PK-14 新安装与旧版本反馈核查

基线为后端 a440057、桌面 73404b6、手机 29a0284。复测来自反馈者，下面的假设均用合成数据验证。未连接对方服务，未发布安装包。

| 项目 | 审计结论与验收 |
|---|---|
| 1、2 识图和时间 | 反馈者连续三张图正确，当前时刻已正确。上传绑定本轮上下文，c43d859 已区分历史引文与带区时钟。复跑回归，不新增尺寸分支。 |
| 4 MCP | 本轮列表复测通过，仍需检查跨轮摘要截坏结构及误称无结果。 |
| 6 会话 | 当前两端应显式发角色 ID，旧客户端缺字段不能由后端猜测角色。核对已发布版本与源码。 |
| 9 表情包 | 通用池是 userdata/assets/stickers 下的情绪目录，专属包缺图会回落。核查空池提示，不写入私有素材。 |
| 手机通知 | acknowledged 只证明消费。核对后台接收、权限和展示边界，真机通知保持待验收。 |

## 分单和验收

- [x] A 兼容旧模板唯一占位白名单，新模板使用当前角色。验证 23 点和跨午夜写入，显式错误、歧义、多角色不越界。daily_journal 是发言，inner_diary_write 才写文件。
- [x] B 提醒延迟超过三小时跳过本次，核对重启、重试、周期、取消及计数，不把过期记成已送达。
- [x] C 默认输入在估算 50,000 token 以上触发分层裁剪。核对运行时、快照、面板和导出，保护本轮媒体及时间。
- [x] D 验证 Token 页首次加载、刷新和权限显示，核查同类空节点。
- [x] E 无在线通道且无新消息时降低 interval 频率，验证恢复和其他主动来源不受影响。
- [x] F 核查工具长摘要，保留真实结果和明确的截断说明，避免自动重放。
- [x] G 桌面发送及历史图片按会话验证，核查同类文件。原生与跨端实测单列。

删除候选为过期的模板兼容分支，待旧配置迁移后另行评估。

**A 验证** Windows Python 3.12，模板两例修前均未生成文件。修后 pytest tests/test_inner_diary_write.py tests/test_diary_backfill.py tests/test_reality_clock_and_reply_delta.py 共 68 通过，缺 IANA 时区库跳过 3 项。未验证对方机器实际夜间调度。

**B 验证** 修前超期 22 小时的两项仍在待办中。pytest tests/test_character_reminders.py tests/test_character_reminder_migration.py 共 26 通过。覆盖旧缓存、重复扫描、按原时刻恢复下一周期、取消及冲突。

**C 验证** 修前 85,000 字符即丢弃可选层，修后多一个字符才触发。快照、分区、裁剪、证据、导航、i18n、chat_media 定向 pytest 共 106 通过，1 未选中。node tests/admin_architecture_gate.cjs 通过。Chromium 隔离服务清缓存重载，核对估算、进度、导出文件。工具定义另计。

**D 验证** 755a29c 已保护移除的 at-whoami。新增 python tests/admin_tokens_prompt_browser.py 在本地 Chromium 验证清缓存重载、列表刷新、身份、新建弹窗及 Prompt 下载，使用合成 API，无页面异常。已核对桌面 v2.0.2 公开发布，两处会话入口均带角色。

**E 验证** 修前离线且无消息仍入队。pytest tests/test_brief148_autonomy_dedupe.py tests/test_scheduler_autonomy_effective_state.py tests/test_desktop_wake_autonomy.py tests/test_autonomy_dream_retry_split.py 共 37 通过。验证无连接时仅放缓 interval，桌面文件回退不计在线，定点、新消息、移动恢复和长时间闲置均覆盖。

**F 验证** 原链路复现 3,000 字被截和列表跨轮丢失。pytest tests/test_mcp_client.py tests/test_context_continuity.py tests/test_tool_result_pins.py tests/test_autonomy_context_grounding.py tests/test_autonomy.py tests/test_tool_schema_portable.py 共 118 通过。普通工具限额保持，MCP 上限 4,000 字，超长标注且不自动重试。

## 扩展核查

- [x] R 处理 CI 发现的自主依赖方向和双语截断说明回归。与 a440057 的失败清单对照，禁止扩大架构豁免。
- [x] H 对齐表情包上传、发送与资源自检。验证英文情绪、默认目录、WebP、角色优先级、空池诊断。保留空素材状态，不替用户选择图片。

**G 验证** 桌面 8764b8fab6478f52429c07c48c2e382010e3ad66 定向 76 通过、Rust 114 通过 4 忽略、浏览器历史图/重试/放大通过（模拟 IPC）。后端原图类型修前 WebP 错报 JPEG，修后 chat_media、char_name_provider、media_reread_modes、media_ingest_errors、desktop_chat_receipts、chat_log_chronology、image_failopen_workorder_b 共 46 通过，清理重复导入再验 10 通过。手机 29a0284037a46e1830addf6e82c1a615acad1d1b 已有会话读图，未改协议，原生组合 not_verified。

**R 验证** 812e9ab 的全量报告比 a440057 新增两项失败。在线判断改用既有 AutonomyRuntimePorts 和实际投递接收端集合，截断提示双语验证改为防止重复提交。test_domain_dependency_directions、prompt_language_helpers 及自主回归合计 46 通过。

**H 补充验收** 空库首次上传不应要求用户猜情绪目录；由上传契约给出可发送选项，通用为默认。用管理面板真实控件验证 multipart，再走挂载的资产路由验证同名不同情绪的上传回执、资源检查、发送及拒绝无效输入。只同步原有 registry 读取位置，不扩授权或架构例外。

- [x] R2 复测 Prompt 总览，在默认 50,000 token 边界与超限各验一次，保留超限错误色断言。原合成样本传 21,000 个历史字符，不能触发超限。

**H / R2 结果** 接手基线 8ec011a。真实 FastAPI 表单上传时，同名不同情绪的三种请求原先都回错另一情绪的素材，现按包与情绪匹配。空库默认「通用」，可改具体情绪，保留旧的中英文目录；角色精准 > 通用池精准 > 角色兜底 > 通用池兜底。素材为空时仍需用户自行上传，未调整触发概率。

- Windows Python 3.12：表情包、迁移回滚、角色资产、Prompt 裁剪、管理面板 i18n、日记、提醒、自主性、MCP 和图片等 321 项定向通过。首次长路径或临时快照重命名失败，换独立短路径原样重跑通过。核对 T31 中已有调用的源码位置，未扩大豁免。
- Chromium：原浏览器样本在第 179 行找不到超限色。现管理面板业务测试实点表单，验证单次 multipart、边界警告色及超限错误色；Token 页及 Prompt 导出验收、管理面板架构门禁均通过。另用 Chromium 生成 2×2 WebP，实点「通用表情包」上传，由挂载 FastAPI 路由处理 multipart，核验页面列表回显与通用回落字节一致。
- 老 CI 两版失败列表比对，本地另复跑 6 项仍红：写接口页面覆盖、迁移依赖及 T1 边界、两项 onboarding 鉴权声明、旧 v1 版本断言。均非本次新增；未修改相应验收规则，未跑全量。
- 安卓源码区分 ack_received 和 notification_submitted，通知权限或渠道可导致 blocked_by_settings。真实手机提示、对方安装版本、实际夜间任务与提醒均未验证。
