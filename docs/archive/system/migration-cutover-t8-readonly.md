# T8：只读调用者调查（2026-12-02）

调查基线 `6651dafb97ff475c7ff27744bc4d2940c9a05a8a`。用户允许并行只读调查；
本轮无删除、改接口、启动服务或客户端发布。检查 1453 个 tracked Python（非 tests
711 个），结合 AST 与代码/CI/脚本/文档引用；外部消费者未穷尽，不作为删除授权。

| 候选 | 仓内证据与正式所有者 | 删除前条件 |
|---|---|---|
| 根 test_garden_injector.py | 仅转调 scripts/garden_injector_smoke.main；无代码/CI执行消费者，默认 pytest 仅收集 tests | round2-p2-delivery.md 有保留至 v1.3 系列结束的历史承诺，发行脚本 git archive 会带出；先核对外部命令和退役窗口，保留正式 smoke |
| CharacterLoader 类 | character_loader.py 类方法转调模块级 load/consistency_check；没有实际类实例消费者 | 只可考虑类包装；正式模块/load 仍有大量消费者，外部导入未证实 |
| ToolDispatcher 类 | tool_dispatcher.py 的类包装未见实例消费者；模块 execute_structured 与唯一 registry 实际工作 | 不得连模块稳定 API/registry 一起删；先核对外部类导入与 schema/identity 合同 |
| register_send_callback | main.py 有活注册调用；_send_callback 只有定义与赋值，未找到读取 | 联审 main 调用、状态、函数、类转发及 ar02 历史说明，不能仅据无读删除生命周期逻辑 |
| autonomy/signals.py | compatibility import surface，重导出 models/signal_adapters；精确导入路径无仓内消费者 | 外部导入未穷尽；不得连正式 adapters/注册器一起删 |

以下均有真实职责，必须保留或先迁移消费者：

- run_test.py：启动测试模式 bat、README 和 AGENTS 使用；负责先隔离 sandbox 再导入
  main 与可选 cleanup，非纯转发。AA 安装/鉴权/启动/更新 bat 与备份数据 bat 承担发行
  用户入口、uv/配置、token 初始化、停服/dirty 检查和 inventory 备份职责。
- `/debug/recall`：与 `/observe/recall/{uid}` 同函数；当前
  admin/static/js/observability.js 仍直接请求旧 alias，test_observability_endpoints
  覆盖鉴权/读取。必须先迁移管理面，不能只删 alias。
- get_active_char_name：QQ、media_processor、Dream pipeline 和工具域均有调用；迁移前
  须明确 scoped/current-character 语义，不能按薄函数批删。
- scheduler/__init__ 重导出的 API 被 scheduler Router 与 diary_tool 使用；
  agent_runtime/__init__ 的 TaskPrincipal/CausationRef 被日记/调度/测试使用；类型模块
  也有正式消费者。AST 小不等于兼容化石。

## 执行/回执与 T7 保留边界

手机 `/mobile/chat`、无 desktop header 的聊天/附件仍经 session_requests →
session_scope.execute_request → conversation_execution，负责 scope/digest、进程内去重、
shield 和 outcome_unknown。带桌面 header 的请求经 owner_turn_service 持久 receipt，
再进入同一 conversation_execution；查询接口仍用于重启/未知结果恢复。桌面源代码
确实设置 header 并查询持久请求，手机发送 request_id。这是静态证据，不是已安装包或
三仓运行合同验收。不能把 receipt 与 Control 直接合并，不能另建第三个 executor。

T7 仍正式依赖 short_term history/long-message 路径、event_log scoped/冻结 legacy 根、
recovery_day_path、split_blocks/block_key/merge_day_texts；snapshot、归档准入、delete/
restore、filter_log 均消费。migrate_data_v1 也消费旧块去重。无可靠 ID 的历史仍不能
猜测；本轮 T7 的确定性旧投影比较同样需要原解析合同。上述 reader/parser/adapter 和
正式回执入口禁止由 T8 提前删除。

后续删除 brief 应逐个列消费者迁移、外部退役证据及随功能联删的专用测试/文档。
当前交付仅为候选和退出条件，未建立任何新的转发入口。
