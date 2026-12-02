# T8：退役无消费者入口与管理面召回别名（2026-12-02）

施工基线 `8766dfb`；用户确认 T7 已完成并部署。增补工单已并入主工单，
文档提交 `a996227` 已推送 main。本单继承 #76 调查，不重做全仓架构调查。

## 实际修改与调用证据

| 退役项 | 删除前消费者核对 | 迁移后的唯一入口 |
|---|---|---|
| 根 `test_garden_injector.py` | 只有正式 smoke main 的转发；无代码/CI 调用，默认 pytest 仅收集 tests；旧文档命令同步更新 | `python scripts/garden_injector_smoke.py` |
| `CharacterLoader` 类 | 无实例化、类导入或方法调用；模块函数有正式消费者 | `core.character_loader` 模块函数 |
| `ToolDispatcher` 类 | 无实例化或类导入；模块入口及 registry 有正式消费者 | `core.tool_dispatcher.execute_structured` 及同对象 schema/registry 导出 |
| `register_send_callback` / `_send_callback` | main 初始化仅赋值，运行时没有读者；同时删除 main 注册、状态、函数和类转发 | 通道仍由 channel registry / QQ service 安装持有；没有替代回调 |
| `core.autonomy.signals` | 仅重导出 models / signal_adapters，无生产或测试导入 | 已有 `core.autonomy.models`、`core.autonomy.signal_adapters` |
| `/debug/recall` | 管理面记忆摘要是唯一真实调用者；桌面 Rust 仅有过期注释，无请求，手机无引用 | 管理面迁往 `/observe/recall/{uid}`，同一只读 owner / `memory.read` 权限 |

本轮切断授权覆盖上述历史命令及无消费者包装的退役；没有将旧 v1.3 文档承诺
当成永久保留理由，也不声称穷尽仓外未知 Python 扩展。可见的三仓源码与本仓
脚本/CI 无上述类和导入消费者，没有已知未迁移外部消费者。正式工具 API、registry
身份、schemas、角色加载和信号适配实现均保留。新增 AST 断言进入原 AR-02 文件，
阻止这些定义、旧文件和 startup 注册复活；没有新建门禁框架。

## 执行、回执与历史解析边界

| 保留项 | 当前正式调用者 / 原因 | 退出条件 |
|---|---|---|
| `session_scope.execute_request` | mobile/chat、无 desktop header 的 chat、上传、sensor / video 的 `admin.session_requests` 消费；承担进程内 digest、shield、重试安全与 unknown 语义 | 正式请求协议及全部上传/非聊天消费者先完成持久回执迁移，并证明 credential/scope、断连、停止及重启语义等价；本单不凭名称合并两种职责 |
| `owner_turn_service.execute_receipted_turn` | desktop header 与 owner API；承担持久幂等、响应恢复和 interrupted 查询 | 仍是正式持久 receipt owner，无退役理由 |
| `conversation_execution.execute` | 上述聊天入口最终均调用同一执行控制 owner，控制停止/提交/隐藏栅栏 | 已唯一，不引入第三个 executor |
| 无可靠 turn ID 的历史处理 | chat_log、short_term 分组、旧队列/历史及 recovery；不能猜测归组或删合法重复文本 | 可靠 ID 迁移与已安装客户端/历史数据证据齐备后再退役；未知历史保留，不以 T7 切换为无消费者证明 |
| event_log 的恢复根与块 parser | recovery snapshot/delete/restore、chat_log UI 历史、离线 migrate_data_v1 | 日常恢复和合法历史归档仍有正式消费者；不是旧主召回，保持与已删除旧主召回的区别 |
| run_test / AA bat、active char name、package 导出 | #76 已列实际安装、生命周期、scope 或类型消费者 | 无无效包装证据，不删除 |

T7 已部署不等于历史/UI/恢复职责消失。本单未修改正式 receipt 或协议，未新增
wrapper/facade/adapter/fallback；不为统一名称而重新设计执行系统。上述保留项具有
具体消费者与能力，无证据将它们称为可直接删除的旧兼容入口。若未来统一 receipt，
应独立安排协议及数据迁移工单，不能在本次无消费者清理中隐式改变契约。

## 验证

使用受支持的 Python 3.12.13 和公共 fixture，TEMP/TMP 指向 ignored 临时目录。
定向测试覆盖角色模块入口、工具 schema/执行、信号、Garden、召回 HTTP、Session、
持久 receipt、停止/删除/恢复和手机聊天；附加检查覆盖管理面路由消费者、AR-02、
LF，以及现有 Smoke。具体最终计数见本节后续收口。

- 首轮定向命令：`python -m pytest -q tests/test_ar02_dependency_directions.py tests/test_character_loader.py tests/test_presence_ext.py tests/test_st_card_phase2.py tests/test_tool_dispatcher_char_name.py tests/test_tool_schema_portable.py tests/test_autonomy_signal_first.py tests/test_galatea_garden_injector.py tests/test_observability_endpoints.py tests/test_conversation_control.py tests/test_session_scope.py tests/test_desktop_chat_receipts.py tests/test_conversation_recovery.py tests/test_mobile_chat_channel.py tests/test_session_scope_cutover.py`：524 passed、1 failed。
- `python -m pytest -q -n auto -m smoke`：459 passed、1 failed；同一失败为删去类后 `reload_active_character` 从 311 行移到 298 行，精确 registry 清单未同步，不是新增 registry 访问。
- 仅更新既有清单该条行号；不改消费者、理由、白名单或断言。两项 gate 首次复查仍失败（定位修改误命中历史条目后已纠正，错误不进入交付）；最终以 `test_t31_registry_sites_match_individual_review`、`test_t8_retired_wrappers_and_dead_callback_stay_absent` 复查 **2 passed**。其他已通过测试未重复运行，不能将首轮整组写为全绿。
- `python -m pytest -q tests/test_admin_ui_route_coverage.py tests/test_ar02_extension_boundaries.py tests/test_line_endings.py`：**5 passed**。
- 差异/逐文件普通与 ignore-cr-at-eol 统计一致；没有换行伪 diff。当前提交的远端 CI 在交付后跟进，不沿用 T7 的绿灯。

浏览器运行实际 FastAPI 管理面和静态资源；关闭 lifespan 后台任务，使用全新隔离
DataPaths、公共角色卡、合成凭据和一条合成 recall_trace，没有读取生产配置/正文。
实点登录 → 使用指南 → 记忆摘要 → 读取，看到合成召回轨迹；切换另一角色读取后
显示空结果。服务 access log 对应正式 `/observe/recall/fixture_owner?char_id=...`
请求 200，两角色不同。已更新 observability.js 的 index 缓存版本并执行硬刷新。
路由测试验证未鉴权 401、新入口空结果安全和旧 alias 404；浏览器结果不冒充真实
模型、原生桌面或实体手机验收。服务为局部 UI 验收启动，不是完整生产启动证明。

## 源码唯一化与交付边界

T8-SYNC 继承用户确认的 T7 部署，不重复部署或数据迁移。当前可检索的历史
`t7-github-production-deployment.json` 仅证明 `0a5b3678` 来源的 91 文件替换，
不等于最新 T7-C 完整发行清单验收。没有据此宣称旧文件清零或所有文件哈希一致。
最新运行 SHA、完整发行程序哈希、多余可执行文件与进程加载来源的最终证据仍须
按 T9 已合入的强制要求提供；用户确认的部署状态与文件级核验分别记录。

本单改动只在后端及其管理面；两端无 API 请求或协议变更，无需改客户端源码。
T8 源码交付不自动部署、发布客户端或执行生产数据操作。T9/HINT 未启动。
工作区原有其他工单删除和未跟踪草稿保持原样，未纳入提交。

架构核对：新增 facade / adapter / bridge / wrapper：否；新增 fallback：否；
新增静默降级：否；新增白名单例外：否；双份业务逻辑：否；已删除入口的未迁移
已知调用者：无。生产和设备未执行的验收仍单独列明，不以本地测试替代。
