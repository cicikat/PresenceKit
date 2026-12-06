# ABCD PostClosure P1 施工记录

## 基线与边界

- 开始前 fetch：HEAD 与 origin/main 均为 `1f90e73913f3a61b90be63996ebd1dea6d060180`。
- 生产程序 SHA：工单给定 `ab83dd8cb6da1822b46e2f03d86627dd945cf5b6`；尚未重新核验服务器。
- 工作区原有四个工单删除和本次输入工单未跟踪，保留，不纳入功能提交。
- 生产 migration apply、物理删除、批量改写和部署均未执行。

## P1-A：Typed Recall

- 根因：多来源裸 ID 共用 event hydration；Q6 另行追加正文。
- 新链路：七通道按 `(source_type, source_id)` RRF → 各来源所有者重新读取和可见性校验 → 一个排序与字符预算 → 现有 Prompt Assembly。
- event 由 event_query 读取；fact 由 Unified Facts 按任务重新裁决；episode 由 Episodic 检查状态、有效期、scope 和所有 source_event_ids。
- 同名 ID 不再串读；dossier overlap 只按 event 命名空间抑制；来源故障只丢该来源。
- 删除 Q6 额外正文追加，统一层接管 episode 正文，保留有消费者的底座。
- 检索 trace 只含 typed refs；最终 Assembly 在预算/消融后仅报告仍在 Prompt 中的完整证据行。
- 脱敏合成示例：同一 source_id 对应 event/fact/episode 三项，正文分别来自 Event Store、Unified Facts、Episodic；tombstone 后仅无该来源依赖的 fact 保留。
- 回归证明：用 HEAD 旧 hydration 替换运行时函数，新增同名 ID 用例在正文断言失败（1 failed），不是 fixture/收集失败。
- Windows / Python 3.12：`pytest -q tests/test_p1_typed_recall.py tests/test_abcd_closure.py tests/test_session_working_memory_b01.py tests/test_memory_abcd_b02.py tests/test_memory_abcd_b06.py`，首次扩展 93 passed / 2 failed（测试仍检查旧独立 episode 层），保留原有正文保留/抑制断言并改验统一层后 115 passed。新增最终 Assembly trace 用例另行验证。
- 未完成验收：完整 Python 3.10/3.12 CI、最终全量、浏览器/真实客户端、生产 scope 迁移，均不以本地定向验证代替。

## 待续阶段

P1-B、P1-C、P1-D、P1-E0/E1 尚未完成；生产 E2/E3 受工单迁移授权和回滚窗口门槛约束，不能提前声称旧 scope 已退役。

## P1-A 后续 CI 与 P1-B

- P1-A commit `9b5fc02`，PR #152 已合并（`037b6db`）。Architecture、Browser、定向 Python 3.10/3.12 通过；full-pytest 两版本失败（32 failed / 9985 passed / 71 skipped），Offline 36 通过 / 14 失败。主要是已有消费者依赖独立 episodic 展示层和 event_id 标记。
- 因 Episodic 层还有真实消费者，修正为同一次 typed 排序、hydration、预算后按来源分段进入现有层，不删除这些消费者或降低断言；fallback episode 也纳入 Q7，最终 Assembly 逐层校验 typed refs。
- P1-B 将 profile important_facts 的原 tag 映射为 dietary_constraint / project_state / health / habit / stable / music_preference / media_preference；misc、未知 tag 保留 unclassified/pending。
- 保留来源记录、消息 ID、状态、置信度、敏感级别、有效时间和 supersedes；引用、假设、第三方记录不能作为用户 confirmed 事实，推断保持 inferred。
- Reality 中的关键词分类已删除。task_routing 在原有一次 embedding 调用中冷启动批量编码公共语义锚点，按 provider/model 内存缓存；后续仍只编码原查询。语义不明确/不可用时不注入专属事实，无新聊天模型分类调用。
- 阈值是内部准入边界，没有新增运营开关。公开语义锚点覆盖晚餐、吃东西、库存不足、无冰箱及开发项目；真实 provider 的语义质量尚未在线验收，不能用合成向量的算法测试冒充。
- 画像和身份渲染不再 import Food Memory，不再读取旧数据库或通过食品名称删改原文；显式 pref.food 不常驻画像层，由 Q6 读取。旧模块/路由/配置的删除仍受 E2/E3 门槛约束。
- 增加未来/过期事实、来源撤回 fence；开发任务拒绝食物来源偏好。
- 本地初轮定向 `108 passed`（Windows / Python 3.12）。后续扩展验证涵盖旧层消费者、食品模块与 memeval。
- 扩展验证：`test_p1_fact_routing`、`test_p1_typed_recall`、ABCD B02/B06、Food、Dossier、N2、scope、T7C1 audit/low-information/proactive/spontaneous 和 `tests/memeval/`，最终 `176 passed`。全部原有消费者断言通过，无需改变离线用例的层断言。

## P1-C：Goal 回执与委派

- P1-B commit `f5f8726`，PR #153 已合并（`804fe0c`）。
- 完成校验共用 `_completion_ready`：全部步骤 done 且有成功 step_execution；唤醒、发言、计划、委派启动不算。空步骤需创建之后的真实写工具审计证据。
- 回执分 step_execution / wake_observation / delegation / completion；拒绝无效步骤、缺步骤、重复完成、错误 source、无关或未成功的任务；receipt_id 幂等，观察回执不挤掉成功步骤证据。
- manage_goal 增加 delegate、receipt_id 和可选 deadline_at；身份与会话仍来自 Invocation，不接受模型 task_id。read/list 提供有界审计 handle；派单绑定仅接收真实 start_agent_task/start_sandbox_task 审计回执，再向 Task Manager 验证 scope。
- 实际任务完成消费者重新读取 Task Manager，成功才回收对应步骤；跨角色、跨目标绑定拒绝，旧委派回调不能覆盖新任务。Scheduler 使用既有持久 Task Manager 补对账，无新后台系统。
- 实际 self-wake 模型/工具错误、确认等待、子任务失败与超时进入失败/阻塞分流。可恢复失败指数退避并取消旧 Pin；权限和确认等待不定时重试；unknown 外部阻塞，普通 ready 不能解除。
- 执行预算、重试尝试耗尽和显式 deadline 进入有限终态。Pin 排程后再次检查目标状态，取消/阻塞目标及迟到任务回调不复活。
- 复用 state.read 的 `/observability/self-wakeups` 增加有界 Goal/步骤/回执/link 元数据，不返回描述、总结或证据正文。
- 回归证明：运行旧 complete_goal 逻辑时，“只完成一步”的新增用例在 DID NOT RAISE 业务断言失败（1 failed）。
- Windows/Python 3.12：首轮 433 passed / 4 failed（旧夹具虚构 task_id、只完成一步就关闭）；改为真实 Task Manager 和完整步骤前置后，扩展验证 `484 passed`，后续差异定向 `40 passed`。
- 真实派单集成：execute_structured → 已授权隔离 workspace → 有界 worker 修改文件并执行校验 → Task Manager 成功 → consumer → 对应 Goal step done → complete。外部模型仅在网络边界替换为确定性 plan，文件、权限、进程执行、持久化、回执和消费者均为真实实现。
- Browser：真实 Chrome 加载管理面静态资源、清缓存并硬刷新，中英文工具说明可见；零写请求、零 pageerror，截图已检查。无生产 API 或凭据。
- 程序回滚使用对应功能提交的逆向提交；旧 Goal 记录不批量改写，缺有效执行类型的历史回执不能关闭目标。
- 观测与最后差异补验：`41 passed`，含真实已挂载观测端点鉴权/脱敏；最终 Assembly 与真实任务集成均未使用生产数据。

## P1-D：引用邻近窗口

- P1-C commit `c27dde2`，PR #155 已合并（`3a726e4`）；保留了同期其他 PR 的 main 改动。
- Q2 的可信检索器以 message_id 调用 event_query.window（前 2 / 后 2），不再按客户端引用 text 搜索。源事件和邻近条目都走同 scope visibility fence。
- 原文优先于其他通道，Dossier overlap 不覆盖明确引用；最多五条窗口候选，统一 2000 字符预算内原文先入选。现有历史按事件 ID 或 turn_id+actor 去重。
- 新增真实 pipeline → 最终 Prompt 的三日前引用用例；同时检查 tombstone、跨角色、邻近撤回、预算不足和当前历史去重。
- 旧 Reality fetch 的故障注入使三日前 Q2 的五个真实 ID 断言失败（1 failed）；修复初轮 `78 passed`，最后历史去重改动另行定向复验。
- 生产只读读取确认当前程序 SHA 仍为 `ab83dd8cb6da1822b46e2f03d86627dd945cf5b6`；未部署本次程序。
- 最后历史去重定向 `78 passed`。P1-B 的完整 Python 3.10/3.12、Browser、Architecture、Offline CI 均已通过；P1-C 完整 CI 发现 manage_goal 英文目录未随描述变更，补齐实际翻译后使用原语言守卫复验，不扩大白名单。
- P1-D commit 并合并 PR #156（`b9c7823`），`main` CI `Tests`（run `47599208276`：architecture / browser / full-pytest 3.10 & 3.12）与 `offline-evals`（run `47599208341`）均通过。

## P1-E0 / E1：逐 Scope 盘点与只读 Dry-Run

- 新增独立离线迁移脚本 `scripts/migrate_domain_stores.py`（`--inventory` / `--dry-run` / `--apply` / `--verify`），零运行时旧模块导入，只读 URI 模式读取既有 SQLite/YAML，不自动新建目标表或改写生产数据。
- 本地运行副本只读 `--inventory` 盘点（零磁盘写入）：
  - `(uid_hash=cdb8b4e27c01, char_id=claude)`：0 条旧记录。
  - `(uid_hash=cdb8b4e27c01, char_id=yexuan)`：共导出 56 条（`food_memory`: 32 → 6 `migrated_facts` + 26 `food_history`；`relationship_facts`: 5 → 1 `migrated_facts` + 4 `migration_archive`；`document_notes`: 19 条已位于 `character_document_library` 的 `summary_model` 批注；`quote_notebook`: 0）。
- 生产迁移 `--apply`、旧库/旧文件物理删除、生产部署与设备端验收：**NOT RUN / BLOCKED（未获授权，不擅自修改生产数据或部署）**。

## P1-E2 / E3 / E4：正式所有者切读、旧域退场与防回流门禁

- 切读至正式所有者：
  - `core/memory/unified_facts.py` 直接按需只读查询 `character_self_db` 中的 `migrated_facts`（替代 `domain_cutover`/`domain_migration`）；`core/memory/reality_context.py` 移除旧 `relationship_facts` 召回分支。
  - `core/studio_spaces.py` 承接 `quote_collection` 模板校验、实时 `event_query.get_event` 撤回门禁（`source_available`）、相关记忆校验与助手引用脱敏。
  - `core/character_document_library.py` 合并正文批注能力（`note_entries` / `read_notes` / `write_note` / `expected_revision` CAS / `doc_content_hash` / `scope_lock`）；`core/tools/memory_definitions.py` 将 `read_document_notes`/`write_document_note` 切至 `character_document_library`，并移除 `save_quote` / `search_quotes` / `read_quote` / `write_quote_note`。
- 退场删除：移除 `core/food_memory.py`、`core/relationship_facts.py`、`core/quote_notebook.py`、`core/document_notes.py`、`core/memory/domain_cutover.py`、`core/memory/domain_migration.py`、`admin/routers/{food_memory,quote_notebook,relationship_facts}.py`、`admin/food_requests.py`、`food_extract` LLM 路由分类及对应过时单测。
- 登记与管理面清理：`data_registry` 与 `data_paths` 将 `food_memory_db`/`quote_notebook_db` 标为仅归档（archive）；`character_data` 移除旧活跃表与用户级 artifact；移除 `admin/static/` 中食品/金句/关系事实页面与模态框及过期 i18n/tool 文案（`relationship.js` 保留 Screen Peek / Device File Agent / Computer Use）；`admin/static/i18n.js` 同步下线过时 key。
- 门禁与本地验证（提交前最新一轮）：
  - `tests/test_ar02_dependency_directions.py`（新增 `test_p1e_retired_domain_layers_cannot_return_to_runtime`）：378 passed；`scripts/check_architecture_debt.py --baseline-ref origin/main`：0 -> 0 行。
  - `tests/test_p1_domain_retirement.py` + `test_domain_legacy_verification.py` + `test_memory_abcd_b03.py` + `test_abcd_closure.py` + `test_admin_i18n_assets.py`：54 passed；`test_memory_abcd_b07.py`：8 passed。
  - 管理面静态/路由/结构/工具 schema 与规范守卫（`test_admin_static_split.py` 等 9 个文件）：324 passed, 1 deselected；`tests/test_cross_repo_contract.py` 未在此组运行。
  - `pytest -m smoke`：638 passed；受影响域全域定向回归：422 passed；`tests/run_format_eval.py`：4/4 passed；`node tests/admin_users_loader_check.cjs`：PASS；`python -m tests.ci_preflight`：PASS。
  - Windows 环境已知限制：本地无 npm `acorn`/`playwright` 依赖包（浏览器与 AST `cjs` 门禁待 GitHub Actions Linux CI 实跑）；`run_identity_eval.py` / `run_memeval.py` 在 Windows 下因 `event_store.sqlite3` TempDir 句柄占用报 `PermissionError`（memeval 23 passed / 27 `PermissionError`），待 GitHub Actions `offline-evals`（`ubuntu-latest`）实跑验证。
