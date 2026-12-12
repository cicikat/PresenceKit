# PresenceKit ABCD 收尾补充工单：统一召回、Goal Loop 纠偏与旧领域层退役

-   日期：2026-12-06
-   仓库：`cicikat/PresenceKit`
-   类型：ABCD 完成后的定点缺陷修复与旧领域层退役；不是重做 ABCD
-   已部署程序 SHA：`ab83dd8cb6da1822b46e2f03d86627dd945cf5b6`
-   当前 main SHA：`1f90e73913f3a61b90be63996ebd1dea6d060180`（PR #151
    为报告提交，不改变程序文件）
-   前置交付：PR #144--#150 已合并，ABCD CI 与程序部署通过
-   执行者：Codex / 自动化代码 Agent

------------------------------------------------------------------------

## 0. 总指令

本工单处理 ABCD
收尾审查发现的四项生产链路问题，并彻底退出已经被通用能力取代的旧领域专用记忆层。

**目标是统一所有权并删除旧运行时路径，不是增加新模块，也不是让新旧架构永久共存。**

硬约束：

1.  开始前 fetch 最新 `main`，记录 HEAD、工作区、部署
    SHA；不得覆盖用户未提交修改。
2.  只检查本工单涉及的调用方、配置、数据迁移、测试和依赖；禁止重新做全仓审计。
3.  不新增第二套 Memory / Facts / Space / Recall / Goal / Prompt /
    Scheduler。
4.  不保留永久 facade、adapter、fallback
    或双写层；每类数据只有一个正式写入所有者和读取入口。
5.  不让模型参数决定 uid、char_id、space_id、session_thread_id、task_id
    或权限；使用 Invocation 和真实工具回执。
6.  不新增每轮必经 LLM
    分类调用；复用已有任务意图/结构化上下文/语义路由。
7.  不用硬编码角色文案兜底，不通过删断言、跳过测试或扩大白名单让 CI
    变绿。
8.  生产数据先只读盘点和 dry-run。未经用户单独授权，不执行 production
    migration apply、物理删除、覆盖或批量改写。
9.  旧数据可以在回滚窗口只读归档；旧运行时模块不能成为永久 fallback。
10. 分阶段独立提交、测试和报告。合并不等于生产数据迁移或生产部署授权。

## 1. 已确认问题与修复目标

### P1-A：多来源召回混用不同类型 ID

`reality_context.py` 将 Q6 Unified Facts ID、Q7 Episodic ID 与 Event
Store event ID 放入同一个 RRF
候选集合；`working_recall.render_fused_events()` 最后却只用
`event_query.recall_events_by_id()` hydration。不同来源 ID
不能被当成同一类型。Q6 另有单独注入路径，也造成排序、预算和最终 Prompt
不完全统一。

目标：从候选、排序、hydration 到 Prompt 全程携带
`source_type`，不再使用裸 ID 代表通用证据。

### P1-B：任务相关事实读取和旧 Food Memory 过滤仍有断链

-   `reality_context.py` 用少量关键词判断
    food/code/relationship，未命中就不取 Q6。
-   `unified_facts.adapt_profile_dict()` 把全部 `important_facts` 映射成
    `preference`，没有保留原 tag 语义。
-   `user_profile.py`、`user_identity.py` 仍引用 `core.food_memory` 的
    `enabled`、`ambient_text` 或食品名称过滤。
-   Food Memory 专用工具、路由、管理页和配置仍有残留引用。

目标：统一事实按原 tag 和任务类型正确读取；Food Memory
不再拥有独立事实、Prompt、工具、队列或数据库运行时。

### P1-C：Goal 完成、失败、委派没有完整闭环

-   `complete_goal()` 只检查 receipts
    非空，没有验证必需步骤全部完成，也没有区分步骤执行、唤醒观察和委派回执。
-   `record_wake_outcome()` 只应记录唤醒观察；其 receipt
    不能成为步骤完成证据。
-   `delegate_goal()` 当前写入 `outcome="ok"` 的普通
    receipt，容易被误认作已完成工作。
-   `manage_goal` 正式 schema 没有 delegate 操作，也没有真实 subagent
    task_id 绑定和结果回收。
-   `fail_goal()` 有状态机实现，但没有接入实际生产失败路径。
-   `record_step_result()` 对无效 step_id、缺失 step_id 和无关 task_id
    必须有明确拒绝语义。

注意：`decide_on_wake()` 已有"所有步骤 done 才
close"的判断；本工单不推翻它，而是修复 `manage_goal(action=complete)`
等入口绕过同一完成门槛的问题。

### P1-D：引用旧消息未自动附带有限邻近上下文

`reply_context` 能验证 message_id，`event_query.window()`
已有前后窗口读取能力，但主召回没有稳定地将被引用事件附近的少量上下文加入
Q2。目标是引用三天前的消息、只回复"这个呢"时，自动恢复原文及有限邻近上下文。

------------------------------------------------------------------------

# 第一阶段：P1-A --- Typed Recall

## 2. 候选契约

每个候选至少包含：

``` json
{
  "source_type": "event | fact | episode | dossier",
  "source_id": "canonical id owned by source",
  "channel": "Q1_current | Q2_reply | Q3_thread | Q4_recent | Q5_open_items | Q6_facts | Q7_long_term",
  "rank": 1,
  "score": 0.0,
  "rrf_score": 0.0,
  "scope": {"uid": "...", "char_id": "...", "space_id": "..."},
  "source_refs": [],
  "visibility": "pending_hydration"
}
```

要求： - 去重键必须是 `(source_type, source_id)`，不能只按字符串 ID。 -
source_type、source_id 和 scope 必须由可信检索器/Invocation 产生。 -
候选 ID 不等于可注入证据，必须经过来源所有者正式 hydration
和可见性检查。 - trace 记录最终实际注入的 typed refs。

## 3. 正式 Hydration

-   `event`：Event Store / `event_query`，遵守 visibility fence。
-   `fact`：`unified_facts`，遵守 status、有效时间、来源和任务类别。
-   `episode`：Episodic 正式读取，保留 source_event_ids 和失效来源规则。
-   `dossier`：仅在当前实现确有独立 dossier
    候选时使用正式读取接口，不伪造来源类型。

最终由同一个 Prompt Assembly 边界执行预算、排序、去重和
provenance。可以按来源分段注入，但不得另建 Prompt Builder。

禁止： - 把 fact_id / episode_id 交给 `recall_events_by_id()`； - 只排序
ID、不读取正文； - Q6 在 RRF 外重复注入同一事实； - dossier
命中后全局清空未覆盖的 event/episode； -
将撤回、失效、越权或不可读取候选标记为成功证据。

测试：同字符串 ID 跨 event/fact/episode 不串读；三类正文都能进入最终
Prompt；trace 与 Prompt 一致；撤回事件、失效
episode、过期事实不注入；`recall_policy=none`
不调用语义召回；单一来源失败不污染其他来源。

------------------------------------------------------------------------

# 第二阶段：P1-B --- 统一事实读取与 Food Memory 退役

## 4. 修复 Unified Facts 分类

修复 `adapt_profile_dict()`： - 根据 `important_facts` 原始 tag 映射
category，保留
tag、source_module、source_record_id、source_message_ids、status、confidence、sensitivity、有效时间和
supersedes。 - `pref.food` → 饮食约束/偏好；`status.project` →
项目状态；`health`、`habit`、`stable`、`pref.music`、`pref.media`、`misc`
分别映射。 - 未知 tag 进入明确的 unclassified/pending，不得静默映射成
preference。 - 不改变用户陈述、推断、引用、第三方和假设的归属规则。

## 5. 移除关键词式任务分类

删除 `reality_context.py` 中依赖少量关键词列表的 food/code/relationship
分类。

优先复用已有任务意图、结构化任务上下文或 route
metadata；允许扩展已有轻量语义路由，但不得新增每轮 LLM
调用。无法可靠识别任务类别时，不得全量注入用户事实；按统一事实策略选择安全通用约束或不注入非必要事实。

必须验证： -
"推荐几种晚餐""我想吃点东西""冰箱里没有东西""我家没有冰箱"等表达都能读取相关事实。 -
"我朋友家没有冰箱"不得污染用户事实。 -
代码开发任务读取项目状态/开发环境，不注入饮食事实。 -
普通聊天不增加一次新模型调用。

## 6. Food Memory 数据去向

  ------------------------------------------------------------------------
  旧数据                              最终所有者
  ----------------------------------- ------------------------------------
  明确的长期饮食偏好                  Unified Facts

  饮食禁忌、过敏、明确限制            Unified Facts，保留敏感级别和来源

  当前食材库存                        用户明确授权的角色 Space 结构化资料

  实际吃过记录、评价、暂时拒绝        角色 Space
                                      普通领域记录，不自动升级为长期事实

  归属不明、低置信度记录              只读迁移档案，不进入
                                      Prompt、不自动确认
  ------------------------------------------------------------------------

不得自动创建或公开饮食 Space；角色只能在现有授权范围内创建和使用。不得把
Food Memory 改名为 Meal Memory 等继续维护。

## 7. Food Memory 全部运行时专用链路退出

在迁移与切读门槛满足后，移除：

-   `core/food_memory.py` 的运行时读写、快照、taste
    projection、队列和业务逻辑。
-   `admin/routers/food_memory.py` 与 `admin/admin_server.py` 对应注册。
-   `admin/static/js/tools.js` 中 food-memory 专用设置、读取和展示。
-   `core/tools/memory_definitions.py` 中 `read_food_preferences`
    等专用定义/包装，以及 registry 对应注册。
-   `user_profile.py`、`user_identity.py` 中
    `food_memory.enabled`、`ambient_text`、`known_food_names` 过滤依赖。
-   `food_extract` 专用路由、`model_registry.py` / `llm_failover.py`
    策略、路由管理页面、配置键和队列调度。
-   `data_paths.py`、`data_registry.py`、`character_data.py` 中将 Food
    Memory 视为活动权威数据源的注册；旧物理文件如需保留，标记为
    archive/read-only。
-   Prompt Memory Layers 中专用 food taste layer 和重复注入。
-   旧工具描述、i18n、测试和文档中的失效运行时契约。

不能只删 `process_pending()`，却继续保留 profile 过滤、查询工具、admin
endpoint、food_extract 路由或旧数据常驻 Prompt
影响。旧数据库可只读归档；档案保留不等于模块保留。

------------------------------------------------------------------------

# 第三阶段：P1-C --- Goal Loop 完成、失败和委派

## 8. 完成门槛

修复 `complete_goal()`： - 有 steps：所有必需步骤必须
`done`，每一步必须有对应有效执行回执。 - wake
observation、`talk_sent`、`delegation_started`、普通对话、计划已保存不得作为步骤完成证据。 -
`record_wake_outcome()` 只记录唤醒观察。 - `delegate_goal()` 不得生成
`outcome="ok"` 的普通工作回执；使用独立 task link / delegation
receipt。 - `manage_goal(action=complete)` 与 Scheduler
自动关闭必须调用同一完成校验。 - 无 steps 的 Goal
必须有显式、可验证的完成证据或用户确认。 -
完成校验失败时不改变状态、不取消有效 Pin。

`record_step_result()`： - `outcome=ok` 必须对应真实存在且未完成的
step_id。 - 无效/缺失 step_id、task_id 与当前 Goal 无关联时拒绝。 -
`outcome=failed` 不得将步骤标为 done。 - 重复 receipt_id 幂等。 -
subagent 回执必须带真实 task_id。

## 9. 真实子代理绑定

1.  Goal step 可以标记为可委派，但模型不能提供虚构 task_id。
2.  角色调用现有 subagent/沙盒派单工具后，从真实成功回执取得 task_id。
3.  将真实 task_id 与 goal_id、step_id 绑定，Goal 进入 `DELEGATED`。
4.  子代理回报由现有任务结果消费者验证 owner、character、task_id 和 goal
    关联。
5.  验证后以 `source="subagent"`、真实 task_id、step_id
    和结果证据写步骤回执。
6.  失败、超时、取消、未知结果分别处理；未知结果不得伪装成功或触发重复副作用。
7.  更新 `manage_goal`
    schema、i18n、工具发现描述和权限；复用现有子代理系统，不新建后台任务系统。

## 10. 失败与退避

-   将 `fail_goal()`
    接入真实模型执行失败、子代理失败、超时和可恢复外部失败路径。
-   可重试失败进入 `RETRYABLE_FAILURE` 并使用既有 backoff。
-   权限不足、授权撤销、用户确认、配置关闭进入阻塞/等待，不定时重试。
-   `outcome_unknown` 保持未知，不自动再次执行可能产生重复副作用的操作。
-   `record_wake_outcome()` 的 no-progress 计数不能替代执行失败状态。
-   预算耗尽、尝试耗尽、deadline 到期进入有限终态。
-   重启恢复只读取持久 Goal 状态；关闭、取消、阻塞后，Pin
    和迟到子代理回调不得复活 Goal。

测试：两步 Goal 只完成一步不能 complete；wake/delegation receipt
不能关闭；真实子代理 task_id 才能完成被委派步骤；跨角色/跨 Goal task_id
拒绝；失败退避；权限错误不重试；unknown
不重复副作用；重启恢复和取消/阻塞终态正确。

------------------------------------------------------------------------

# 第四阶段：P1-D --- 引用消息邻近事件

## 11. 实施

对有效 `reply_context.message_id`： 1. 通过现有 resolver / Event Store
验证事件存在、可见、未 tombstone 且属于当前 uid/char/domain。 2. 以
event_id 为唯一锚点调用 `event_query.window()`。 3.
窗口设有上限，初始建议最多前 2 条、后 2 条，并受 token/字符预算限制。 4.
引用原文优先级最高，邻近事件低权重进入 Q2 typed candidates。 5. 统一
hydration 和 visibility fence；已在当前历史中的事件去重。 6.
目标缺失、撤回或跨作用域时，不得根据客户端 text/时间戳猜测邻近事件。 7.
不得把整段三天对话窗口注入 Prompt。

测试：三天前引用只回复"这个呢"能恢复原文与有限邻近上下文；tombstone
和跨角色引用不可见；窗口受预算限制且引用原文不被挤掉；当前历史已有内容不重复注入。

------------------------------------------------------------------------

# 第五阶段：P1-E --- 旧领域专用层彻底退役

## 12. 逐模块处置

  --------------------------------------------------------------------------------------------
  旧模块                           最终处置                     新所有者
  -------------------------------- ---------------------------- ------------------------------
  `core/food_memory.py`            MIGRATE → DELETE             Unified Facts + 授权角色 Space

  `admin/routers/food_memory.py`   DELETE                       通用 Space/资料管理

  `food_extract`                   DELETE                       统一事实闸门 + 现有模型路由
  路由、队列、设置、Prompt layer

  `read_food_preferences`          DELETE                       通用 Space/结构化资料工具
  等专用饮食工具

  `core/relationship_facts.py`     MIGRATE → DELETE             Unified Facts
                                                                或现有角色关系配置

  relationship admin router / JS / DELETE                       统一事实和角色关系配置
  matcher

  `core/quote_notebook.py`         MERGE + MIGRATE → DELETE     角色 Space 通用引用/资料模板

  Quote Notebook 专用 router /     MERGE → DELETE               通用 Space 操作
  memory tools

  `core/document_notes.py`         MERGE + MIGRATE → DELETE     `character_document_library` /
                                                                Artifact 文档所有者

  Document Notes 独立存储          DELETE                       文档所有者

  `domain_migration.py`            迁移期工具，最终退出运行时   必要时保留离线迁移/验证脚本
                                   import

  `domain_cutover.py`              临时 adapter，最终退出       正式 Space / 文档 / Facts
                                                                所有者直接读写
  --------------------------------------------------------------------------------------------

### 12.1 Relationship Facts

必须移除 `reality_context.py` 对 `relationship_facts.match()`
的运行时调用，以及专用 YAML 读取、动态 Prompt
注入、扫描器、称呼统计、建议器、admin router/JS 和旧 path resolver
artifact。

-   已确认事实 → Unified Facts 或现有角色关系配置。
-   待确认建议 → 保留 pending，不得自动升级。
-   已拒绝建议 → 不进入 Prompt。
-   旧 YAML 和映射在回滚窗口内只读保存。
-   不删除角色卡中的关系设定或用户明确配置。

### 12.2 Quote Notebook

迁入通用角色 Space 模板，至少保留原始
message_id、owner/character/session、作者、来源时间、原话快照、注释、source_available、删除/撤销和权限继承。

完成后删除 `core/quote_notebook.py`、专用路由、专用 memory tool
definitions、独立数据库活动读写和对应 UI。不得把旧工具改成调用旧模块的
wrapper。

### 12.3 Document Notes

迁入 `character_document_library` 或正式 Artifact 文档所有者，保留
document_id/URI、页码/段落/offset、note_id/revision、注释正文、作者/时间、原文版本/hash，以及自动摘要与角色注释的来源区分。

`read_document_notes` / `write_document_note`
可以作为文档领域操作保留，但底层必须由文档所有者直接实现，不得继续依赖独立
`core/document_notes.py`。

## 13. 必须保留的正式底座

不得因领域模块退役而删除：

-   `core/character_self_db.py`、`core/studio_spaces.py`、`core/tools/studio_space_tools.py`。
-   `core/finance.py`、财务 admin router、finance
    tools，以及财务权限、幂等、版本、冲突和来源约束。
-   Event Store / `event_query`：原始事件证据和可见性权威。
-   Session Working Memory：会话线程和召回协调。
-   `event_recall.py`：可以是底层检索器，但不能成为第二个召回编排中心。
-   Short Term、Episodic
    Memory、Dossier：保留仍有真实消费者的近期窗口和派生记忆。
-   Unified Facts、Prompt
    Assembly、现有授权、Preflight、幂等、审计和撤权逻辑。

`event_log_writer/index`、归档 parser、`mid_term`
等按真实恢复/投影消费者判断：不能重新成为第二事件权威或主召回
fallback；仍被删除/恢复流程使用的合法能力不能误删；无消费者的包装和幽灵代码必须删除。

------------------------------------------------------------------------

# 第六阶段：迁移与删除门禁

## 14. E0 --- 定点调用清单

只针对四个旧领域： - 扫描 import、动态注册、工具 registry、Prompt、管理
API、JS、配置、模型路由、后台 job、data registry、path
resolver、脚本、测试和文档。 -
每条引用标为生产读、生产写、迁移、归档/恢复、管理面、测试、文档或幽灵代码。 -
按 owner + char + domain/space
记录迁移状态；不得以"全局有迁移表"推断所有 scope 已迁移。 -
报告只输出数量、ID/hash 和状态，不输出私密正文。

## 15. E1 --- Dry-run

-   只读导出旧数据，逐条核对数量、source_record_id、scope、时间、状态、内容
    hash。
-   使用 `source_module + source_record_id` 等稳定键保证幂等。
-   检查长文本 chunk、关系状态、引用快照、文档锚点和原文版本。
-   无法判断归属的记录只归档，不猜测。
-   输出 manifest、冲突、缺失和回滚报告。

## 16. E2/E3 --- 切读、停写、删除

1.  先证明新所有者可完成读、写、搜索、更新、删除、权限继承和来源回读。
2.  按 scope 显式 cutover；新写只进新所有者，禁止双写。
3.  切换后读取只走新所有者；禁止新路径 miss 后回退旧模块。
4.  未迁移 scope 必须明确阻塞并完成受控迁移，不能永久双轨。
5.  未获生产数据 apply 授权时，停在 dry-run/隔离验证，不得宣称该 scope
    已退役。
6.  所有 scope
    迁移、验证和回滚窗口完成后，删除旧模块、writer/reader、扫描器、队列、Prompt、admin/JS、配置、工具包装、registry/path
    entries 和幽灵代码。
7.  不保留 `retired=True` 空壳模块或永远返回空值的兼容函数。

## 17. 架构门禁

扩展现有架构测试，防止生产代码重新引入： -
`core.food_memory`、`core.relationship_facts`、`core.quote_notebook`； -
`core.document_notes` 作为独立 memory owner； - `food_extract`
生产路由； - Food Memory 专用 Prompt layer； - 旧模块对 Unified Facts /
Space / Document 的 fallback； - 新旧双写； - 旧 relationship matcher
进入主 Prompt。

离线迁移脚本和历史文档可以提及旧名称，但不得被普通请求路径
import/call。门禁针对生产依赖图或明确路径集合，不要把历史档案误判成运行时调用。

------------------------------------------------------------------------

# 第七阶段：端到端验收与交付

## 18. 必须通过的行为场景

  ------------------------------------------------------------------------------------------------
  场景                                通过标准
  ----------------------------------- ------------------------------------------------------------
  Typed recall                        event/fact/episode 各自正确 hydration、排序并进入 Prompt

  事实归属                            "我家没有冰箱"成为用户约束；"朋友家没有冰箱"不污染用户事实

  跨轮食物推荐                        数天后推荐晚餐仍遵守现实条件，不依赖 Food Memory

  角色 Space                          授权后用通用 Space 管理库存，无专用饮食数据库

  关系事实                            confirmed 可读、pending 不冒充 confirmed、旧 matcher
                                      不再注入

  收藏原话                            Space 保留 message_id、作者、时间、快照和撤回状态

  文档批注                            文档所有者保留定位锚点、revision 和原文 hash

  Goal 多步骤                         只完成一步时不能关闭两步 Goal

  Goal 委派                           真实 task_id 绑定，子代理结果验证后才完成对应 step

  Goal 失败                           可恢复错误退避；权限错误等待用户；unknown 不重复副作用

  引用旧消息                          三天前引用自动带入原文和有限邻近上下文

  撤回隔离                            被 tombstone 的引用和邻近事件不进入 Prompt
  ------------------------------------------------------------------------------------------------

## 19. 工程验收

-   Python 3.10 / 3.12 完整 CI 通过。
-   Browser、Architecture、Offline Evals 门禁通过。
-   typed trace 与最终 Prompt 一致。
-   Goal 状态机和子代理回执具有真实集成测试。
-   四个旧领域模块在生产 import graph
    中无调用方；不再被工具、Prompt、Scheduler 或 admin 注册。
-   每类数据只有一个正式写入所有者和读取入口。
-   迁移按 scope/source_record_id/hash
    核对，零缺失、零重复、零未解释差异。
-   旧数据只读归档不能掩盖旧代码仍被正常请求调用。
-   管理面显示"已退役"不能代替运行时调用链退役证据。

## 20. 最终交付报告

1.  最新 main SHA、程序 SHA、工作区状态。
2.  分阶段 commit / PR。
3.  修改、新增、删除文件清单。
4.  每项问题根因、旧调用链和新调用链。
5.  typed candidates 与最终 Prompt 注入 trace（脱敏）。
6.  Unified Facts tag/category 映射和任务分类来源。
7.  Goal 状态转移、receipt 类型、task_id 绑定和失败退避证据。
8.  reply window 范围、权限栅栏、预算和去重证据。
9.  四个旧领域的迁移数量、hash、scope 和切读状态。
10. 旧运行时模块、工具、路由、配置、Prompt、队列和 registry 删除清单。
11. 只读保留的旧物理档案及原因。
12. 测试命令、环境、通过/失败/skip 数量。
13. 未执行的生产迁移、真实客户端验收和授权事项标记 BLOCKED / NOT
    RUN，不得写 PASS。
14. 程序回滚、迁移档案恢复和 scope 级恢复方式。

## 21. 施工顺序

1.  `P1-A`：typed candidate、typed hydration、最终 Prompt trace。
2.  `P1-B`：tag/category、任务分类、现实约束读取。
3.  `P1-C`：Goal 完成条件、receipt 类型、失败退避、真实子代理绑定。
4.  `P1-D`：引用事件邻近上下文。
5.  `P1-E0/E1`：四个旧领域只读盘点和 dry-run。
6.  `P1-E2`：逐 scope 切读与停写；production apply 需单独授权。
7.  `P1-E3/E4`：删除旧运行时层、幽灵代码和旧配置，增加架构门禁。
8.  全量 CI、浏览器、架构、离线评估和最终报告。

每阶段完成后继续下一阶段；纯代码阶段不需要逐项等待确认。生产数据
migration apply、物理数据删除和生产部署仍按现有授权边界处理。

------------------------------------------------------------------------

## 最终定义

-   Event Store：原始事件证据权威。
-   Session Working Memory：会话连续性与多通道召回协调者。
-   Unified Facts：用户事实统一契约。
-   Episodic / Dossier：受来源约束的派生记忆。
-   角色 Space：角色自主组织领域资料的通用容器。
-   Document Library：文档和批注所有者。
-   Goal Loop：有真实执行回执、失败退避和子代理关联的持续任务状态机。
-   Finance：继续作为有独立业务约束的权威账本。
-   Food Memory、Relationship Facts、Quote Notebook、Document
    Notes：不再作为四套独立记忆系统运行。
-   历史数据可只读归档；旧运行时读写层必须退出。

**完成标准不是"新旧都能用"，而是"新所有者接管、旧所有者退出、历史证据仍可追溯"。**
