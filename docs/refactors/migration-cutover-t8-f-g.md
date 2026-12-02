# T8-F / T8-G：显式角色与定义模块收口（2026-12-02）

用户在 T9 期间增补两项，要求先施工、逐项交付后继续 T9。
T9 的发布清单修复 #84 已合并；本单无生产部署或用户数据迁移。

## T8-F 消费者与唯一身份来源

| 消费者 | 迁移后的身份与无角色语义 |
|---|---|
| `QQChannel.send` | 使用交付信封的 char_id；缺失或角色不可读时不带名称分段，不借用活跃角色；user_id/target 路由保持原信封 |
| 图片识别 | `ingest_image_bytes` / `process_image_with_evidence` / `process_image` 贯穿 uid/char_id；小红书前台及续读任务传递其既有冻结身份；无角色调用使用中性描述 |
| 图片缓存 | 沿用既有 recognition_signature，加入 owner/character 摘要；同图跨 scope 不复用另一角色生成的描述，无新增存储或第二份缓存 |
| Dream 入梦 | 使用正式 char_id 加载的角色名传给 snapshot；未知角色拒绝，不借用当前活跃角色；Session/恢复合同不变 |
| scheduler 时间节点/Watch/节日 | 提案时取 ctx.char_id（直接事件入口只在准入时选择一次），同时绑定 proposal 与 execute_prompt 的 char_id；延后执行不反查新活跃角色；显式无角色不出提案 |
| 节日角色卡/假期历史 | 同一显式 ID 读取生日/纪念日与历史，假期历史同时绑定 ctx.uid；删除旧活跃卡 registry 读取；生日未配置时的既有全局字段语义不在本单重设计 |
| 余额维护通知 | 属于账户维护，无角色主体，使用中性通知，不将 await 之后的活跃角色冒充提醒者；预算/台账/禁止自动付款保持 |
| desktop_notify / exit_yandere | 既有领域 Invocation adapter 注入可信 char_id，schema 不新增模型可选角色字段；默认通知标题/结果从该角色卡取得 |
| 工具结果包装 | `frame_tool_result` 必须接收显式 char_name；唯一生产消费者 prompt_builder 已从本轮角色快照传入 |

上述消费者全部退出 `get_active_char_name`，删除旧 alias 与 scheduler._char_name。
没有新增 wrapper、fallback、状态副本、配置开关或外部协议。通用 name provider 的
其他既有 API 并非本次别名的替代入口；本单消费者受 AST 守门约束，禁止无参名称读取。

专用旧 alias / scheduler helper 测试随入口删除；保留显式角色解析的覆盖，并在真实
QQ/media/Invocation/提案入口补回归。Dream 原先未注册的“other”前置条件改为公共
已注册角色，并断言 snapshot 的角色 ID 和名称一致。其余旧替身补上真实 char_id 签名，
不恢复旧 alias、降低断言或改变原业务返回结果。

### T8-F 验证

- Python 3.12：名称/QQ/媒体/通知/提案/工具/Dream/portable schema 组 121 passed。
- 扩展 AR-02、手机入口、调度 registry、图片/附件、小红书、余额与 Dream 场景组 310 passed。
- 故障注入：故意让图片 prompt 和延迟时间节点执行使用另一个角色，两条新增用例分别在实际 prompt 名称及执行 char_id 的业务断言失败；移除注入后源码保持原样。没有把 fixture/collection 失败算作负例。
- 首轮 6 failed / 92 passed；修正合法时间窗和旧替身/角色前置条件后，第二轮 2 failed / 118 passed；最终上述 121 组通过。失败记录保留在 ignored 验证日志。
- registry 精确清单只更新三条行号，并删除节日旧 active-card 读取点；没有扩大批准清单。
- 本单仅后端，未改 Admin 静态资源或客户端 wire，无客户端重构/发布。最终全量与 CI 在交付时补记。
- 本机全量 `python -m pytest -q -n auto`：9276 passed、5 failed、13 subtests passed。四项为旧节日替身及未注册的 fresh-clone 角色，补齐正式角色/签名后相关组 21 passed；另一项为已有测试用默认 Windows 编码读取含中文路径的 UTF-8 manifest，同一测试使用 `python -X utf8 -m pytest` **1 passed**，未修改该测试或备份/迁移实现。未重复全量，原失败记录保留；当前提交双版本 CI 独立跟进。

## T8-G

在 T8-F #85 独立合并后施工。

| 旧重导出 | 实际消费者与定义模块 |
|---|---|
| scheduler.start | main 生命周期入口 → `core.scheduler.loop.start` |
| scheduler.get_status / manual_trigger | admin scheduler Router → loop 中同一函数 |
| scheduler.mark_diary_shared | diary_tool → loop 中同一函数 |
| scheduler.on_watch_event，loop 的第二次重导出 | admin Watch 路由与其隔离测试 → `core.scheduler.triggers.watch.on_watch_event` |
| agent_runtime 的 CausationRef / TaskPrincipal / TaskStatus 等六类型 | 日记回填、定时日记与 Agent Runtime 测试 → `core.agent_runtime.models` |
| agent_runtime 的 ProcessLimits / ProcessRunnerError | 没有 root 导入消费者；正式 runner 调用早已直接依赖 process_runner |

对 `core/admin/channels/scripts/tests/main.py` 的真实 import/attribute 消费核对后，
旧 root 符号消费者已清零。文档没有承诺包根 Python SDK：pyproject 仅为后端服务的
版本/解释器元数据，外部正式接口是既有 HTTP/WS/脚本合同。没有找到受支持的外部
root 符号消费契约，不以未知潜在扩展为长期保留理由。源码调用与文档入口同时迁移。

两个 package 的 `__init__.py` 只保留包说明；删除 `__all__` 和 imports，未造新的
转发函数。`from core.agent_runtime import task_store/browser/...` 等 Python 子模块
导入不是 `__init__` 重导出，仍直接加载定义模块，正常保留。

新增原 AR-02 断言保护包不重新持有符号，并禁止内部消费者重建旧 root 符号依赖。
真实独立进程验证单独 import 两个 package 不加载 loop/models/process_runner，也不
在空工作目录创建状态；原 sandbox rebinding 验证继续保留。真实生命周期/日记/
Task Manager/Work Session/runner/browser/workspace/Watch 等消费者组 **118 passed**。
架构与最终 CI 收口结果随独立交付记录，不继承 F 或 T9-A 的测试证据。

G 的 AR-02 + sandbox 组首轮 204 passed、1 failed；唯一失败是新增冷导入测试的
tmp_path 已被公共角色 fixture 填充。改为其下独立空目录后，冷导入与重导出守门
复查 **2 passed**，不改变“导入不创建任何状态”的断言，也未修改运行代码。
未重复全量；当前 G 提交继续运行独立 CI。F 已通过 #85 合并；本机完整运行中已有
的 Windows 默认编码失败保留，不混入 G 修复或降低恢复数据校验。

G #86 合并后的双 Python CI 各 9211 passed、71 skipped、13 subtests passed、1 failed。
遗漏项为 Bearer HTTP 测试中 `import core.scheduler as scheduler` 后向包根挂替身；
修正为真实 `core.scheduler.triggers.watch`，同组 6 passed。补原门禁对这种 root 模块
别名及 `from core import package` 的约束；运行代码没有变化，未恢复 root API。

最终补充由 #87 合并为 `74c348de2a3e40184647100d70331b9a0cf3014b`；
Tests 46868019827（含双 Python、Architecture、Browser）与 Offline 46868019811
均成功。F/G 代码与验证闭环完成，生产部署及 T9 全部验收不由此自动通过。
