> 2026-12-02 当前执行基线（覆盖下方历史状态）：用户确认 T7 已完成并部署；现执行 T8，T9/HINT 尚未启动。T8–T9 源码唯一化增补已合入本文末尾，其约束优先于下方旧的 VPS overlay 保留及 T7 未切换描述。T8-SYNC 继承已完成同步的实际收据，不能据用户确认虚构逐文件验收；缺失的部署一致性证据单独列明。

> 2026-12-02 当前：T6 部署及 T6.1 收尾继承既有交付。T7 剩余候选 reader、持久冷启动索引、真实语义补建、未知源保全及 lineage 隔离已实现，并在新隔离安装实际执行；当前停在候选程序生产部署与离线数据迁移授权节点，尚未部署、生产 apply 或 T7-C 切换。原正式观察窗口、覆盖和处置准入不变，旧恢复 reader/parser 保留。详见 [T7 本轮实现及授权节点](../docs/refactors/migration-cutover-t7.md#2026-12-02-t7-剩余实现统一召回与隔离迁移交付)。T8 只读调用者清单已交付，不提前删除 T7 依赖；T9/HINT 未启动。
>

> 2026-12-01 最新：T5-A/A.1/ID/B/C 全部完成。先正式备份、校验与本机回传，再完成真实资产迁移及批准的一字节 YAML 修复，删除旧 authored reader 并部署本单 82 项程序。实际安装完整只读初始化、保护数据哈希、服务鉴权健康 200 及双版本 CI/三仓合同通过；旧原件和历史备份保留。T6–T9/HINT 未启动，未发布客户端。详见 [T5 完成报告](../docs/authored-root-migration.md#t5-bc-2026-12-01-执行)。
>
> 2026-12-01 前序执行：用户授权执行 T5，要求先完成 VPS 正式脚本数据备份、校验与本机回传。上述备份完成后，完整隔离恢复被非 ASCII 角色 ID 契约不一致阻断。该历史备份和阻塞证据见 [T5 真实报告](../docs/authored-root-migration.md#t5-2026-12-01-vps-备份回传及真实恢复阻塞)。
>
> 2026-11-30 历史执行口径：文末「总迁移工单增补」覆盖旧状态、旧合并门槛及对应验收条件。T0–T3.2 已完成，T4/T4.1 与 T4-CONTROL 已交付但真实验收 partial；当时用户指定执行 T5-A，T5-B/C、T6–T9 和 HINT 未授权施工。默认提交、push、merge 不授权生产部署、正式发布或真实数据迁移。

# PresenceKit：迁移遗留架构彻底切断工单

-   日期：2026-11-22
-   状态：待执行
-   优先级：P0（先于 HINT 和新功能）
-   涉及仓库：
    -   `cicikat/PresenceKit`（后端）
    -   `cicikat/PresenceKit-desktop`（桌面端）
    -   `cicikat/PresenceKit-mobile`（移动端）
-   执行者：Codex
-   独立审查者：ChatGPT（由用户协调）
-   本轮目标：完成已经启动的架构迁移，切断旧入口、旧所有权、旧协议和内部兼容路径；不是继续叠加抽象层。

------------------------------------------------------------------------

## 0. 总目标与不可妥协规则

### 0.1 总目标

仓库中凡是已经有新所有者、新协议或新数据结构，却仍有内部调用方依赖旧入口、旧状态来源、旧配置语义或旧数据路径的部分，都必须完成迁移并删除旧路径。

本轮顺序：

1.  先建立可执行的架构边界门禁和迁移遗留清单。
2.  切断后端内部依赖方向错误。
3.  切断 Scheduler 对旧状态入口的依赖。
4.  完成 Pipeline 职责迁移，删除已无调用者的旧门面。
5.  完成桌面端 Session Scope 接入，再删除后端旧的无 Session 路径。
6.  完成 Authored Asset Root 与 Tool Exposure
    配置迁移，删除旧读路径和旧配置解析。
7.  完成 Memory Event 新主路径接管，达到切换条件后删除旧召回路径。
8.  清理其他已无真实调用者的迁移包装。
9.  更新架构文档、功能地图和测试矩阵。

**HINT 不属于本轮范围。所有迁移遗留切断工单验收通过前，不启动 HINT。**

### 0.2 Codex 必须遵守的工程规则

以下规则不是建议，而是本工单的硬约束：

1.  **禁止为了旧文档、旧内部调用或旧测试保留兼容实现。**
    -   文档不是运行时契约。
    -   旧测试如果只是在保护旧行为，应随迁移一起修改或删除。
    -   不允许为了让旧测试继续通过而保留已经废弃的入口。
2.  **禁止通过兼容层维持两套架构。**
    -   不新增 facade、adapter、bridge、proxy、wrapper、legacy service
        或双向转换层来拖延切断。
    -   不允许新旧实现长期并存。
    -   迁移完成后，旧入口必须删除，而不是标记 deprecated 后继续保留。
3.  **禁止无证据增加 fallback、兜底和静默降级。**
    -   不允许 `try new_path; except: old_path`。
    -   不允许新路径失败后静默回到旧实现。
    -   不允许为了"提高兼容性"增加多套状态来源、配置解析或数据读取路径。
    -   失败应暴露真实原因，由调用边界明确处理。
4.  **禁止为了迁就旧架构扩大回归面。**
    -   不允许因为保留旧接口而让新旧两套行为都必须测试。
    -   测试只保护正式契约和目标架构。
    -   删除旧实现后，同步删除只服务于旧实现的测试、fixture 和文档。
5.  **禁止只改提示词或文档，不改代码约束。**
    -   依赖方向、禁止导入、旧入口禁用等规则必须尽可能通过 AST
        检查、静态检查、类型检查和 CI 实现。
    -   `AGENTS.md` 等文档只能补充说明，不能替代自动化门禁。
6.  **禁止只写代码不运行。**
    -   必须运行相关单元测试、集成测试、静态检查和构建。
    -   必须启动项目，检查启动日志。
    -   对涉及 UI 或跨端协议的功能，必须实际操作完整链路。
    -   不得把"代码看起来正确"写成验收通过。
7.  **禁止擅自扩大任务范围。**
    -   不做 HINT。
    -   不顺手重写无关模块。
    -   不因发现问题而无限扩张本工单；新增发现先记录为独立工单。
    -   不得擅自改变外部正式 API
        契约。确需变更时，先确认所有真实消费者并同步迁移。
8.  **数据安全优先，但不能把数据安全当作永久保留旧代码的理由。**
    -   数据迁移必须有备份、校验、恢复演练。
    -   迁移完成后删除旧读写路径。
    -   回滚采用明确的版本回滚或迁移恢复流程，不允许长期保留运行时双路径兜底。

### 0.3 允许保留旧路径的唯一情况

只有能够证明仍有真实外部消费者、未迁移客户端或尚未迁移的用户数据时，才允许暂时保留。

必须同时具备：

-   明确的消费者或数据清单；
-   明确的负责人；
-   明确的迁移方式；
-   明确的退出条件和删除日期；
-   自动化测试防止兼容范围扩大。

"可能有人在用""旧文档写了""以后也许需要"均不构成保留理由。

------------------------------------------------------------------------

# 第一阶段：架构门禁与事实清单

## T0：建立迁移遗留清单和机器可执行架构门禁

**仓库：** `cicikat/PresenceKit`

### 目标

先把当前 main 上的真实依赖关系查清楚，并让关键架构边界进入
CI，避免后续迁移又被兼容代码污染。

### 工作内容

1.  扫描后端、桌面端、移动端当前 main。
2.  对每项迁移遗留记录：
    -   旧入口；
    -   当前真实调用者；
    -   新模块或目标所有者；
    -   是否仍有外部消费者；
    -   切断条件；
    -   需要删除的代码、测试和文档；
    -   验收命令。
3.  建立后端依赖方向测试，至少覆盖：
    -   `core/**` 不得导入 `admin.routers.**`；
    -   Router 不得互相依赖私有实现；
    -   业务服务不得通过 Router 获取业务能力；
    -   Scheduler 不得成为通用业务状态的所有者。
4.  检查现有
    `tests/test_ar02_dependency_directions.py`，扩展而不是另起一套重复规则。
5.  在 CI 中运行架构门禁。
6.  对明确允许的外部协议边界使用最小白名单，并写明理由和退出条件。不得用宽泛白名单绕过规则。

### 验收标准

-   CI 能自动阻止新增的 `core -> admin.routers` 依赖。
-   CI 能阻止已识别的 Router 私有实现互相调用。
-   迁移遗留清单中的每项都有真实调用者和目标所有者。
-   不存在只写在文档里、CI 无法执行的关键架构禁令。
-   不通过新增大量例外规则让检查表面通过。

### 交付物

-   `docs/refactors/migration-cutover-inventory.md`
-   架构依赖检查代码及 CI 配置
-   测试运行结果

------------------------------------------------------------------------

# 第二阶段：切断后端内部耦合

## T1：消除 Router 之间及 Core 到 Router 的反向依赖

**仓库：** `cicikat/PresenceKit`

### 已发现的重点位置

以下是本次源码审查发现的重点，执行前必须在最新 main 再次核实：

-   `core/companion/service.py` 导入 `admin.routers.chat`
-   `admin/routers/mobile.py` 导入 `admin.routers.chat`
-   `admin/routers/sensor.py` 导入 `admin.routers.chat`
-   `admin/routers/chat_log.py` 导入 `admin.routers.chat`
-   `admin/routers/video_call.py` 导入 `admin.routers.chat`
-   `admin/routers/observability.py` 导入 `admin.routers.chat`
-   `admin/routers/owner_turn.py` 导入 `admin.routers.chat`

参考： - `docs/refactors/ar02-dependency-cleanup.md` -
`tests/test_ar02_dependency_directions.py`

### 工作内容

1.  逐个检查 Router 中被其他模块调用的函数。
2.  区分 HTTP 层职责和真正的业务能力：
    -   请求解析、鉴权、HTTP 错误映射留在 Router；
    -   业务逻辑、会话解析、媒体处理、状态查询等放到正确的
        Core/Application Service 所有者。
3.  将真实业务能力迁移到明确的服务模块。
4.  所有调用者直接依赖目标服务，不再导入 `admin.routers.chat`。
5.  删除 Router 中已经失去调用者的私有辅助函数。
6.  删除只为旧 Router 调用方式服务的兼容包装。
7.  补充 AST 规则，防止以后重新出现 Router 间调用。

### 禁止事项

-   不允许把 `admin.routers.chat` 改成一个更大的公共工具箱。
-   不允许新增 `admin.common` 之类的无边界杂物模块。
-   不允许为了避免循环导入而延迟导入旧 Router。
-   不允许通过 `try/except ImportError` 保留旧依赖。
-   不允许只把函数复制到新模块，却让旧模块继续保留第二份实现。

### 验收标准

-   Core 不再导入 Router。
-   Router 不再依赖其他 Router 的私有实现。
-   相关 API 行为和权限边界保持正确。
-   相关测试通过，新增依赖方向测试通过。
-   启动后路由注册正常，无循环导入或启动警告。

------------------------------------------------------------------------

## T2：彻底切断 Scheduler 对 Conversation Activity 的旧依赖

**仓库：** `cicikat/PresenceKit`

### 已发现的重点位置

-   `core/scheduler/gating.py` 仍从 `core.scheduler.loop` 导入
    `_user_active_recently()`。
-   `core/owner_chat/service.py` 仍从 `core.scheduler.loop` 导入
    `mark_user_active()`。
-   `core/conversation_activity` 已经承担部分活动状态职责。

### 工作内容

1.  检查 `conversation_activity` 当前完整 API 和状态所有权。
2.  将 `_user_active_recently()` 的真实职责迁移到正确的活动状态模块。
3.  将 `gating.py` 改为直接调用活动状态所有者。
4.  将 `owner_chat/service.py` 改为直接调用活动状态所有者。
5.  检查其他模块是否仍从 `scheduler.loop` 读取用户活动状态。
6.  删除 `scheduler.loop` 中已经失去调用者的旧包装和重复状态。
7.  确保活动状态的写入、读取和时间语义只有一个权威来源。

### 禁止事项

-   不允许在 `conversation_activity` 和 `scheduler.loop`
    中各保留一套状态。
-   不允许把旧函数改名后继续放在 Scheduler。
-   不允许新增一个只负责转发调用的 facade。
-   不允许通过 fallback 在两个状态来源间切换。

### 验收标准

-   业务模块不再从 `scheduler.loop` 访问通用用户活动状态。
-   Scheduler 只消费活动状态，不拥有通用活动状态。
-   时间边界、活跃窗口、调度 gating 行为回归通过。
-   旧入口及仅服务旧入口的测试已经删除。

------------------------------------------------------------------------

## T3：完成 Pipeline 职责迁移并删除旧兼容门面

**仓库：** `cicikat/PresenceKit`

### 当前情况

`core/pipeline.py` 已经拆出部分职责，但仍保留多个旧入口和大量核心逻辑。

已确认的迁移方向包括：

-   Context retrieval：`core/memory/reality_context`
-   Tool loop：`core/owner_chat/tool_loop`
-   Turn effects：`core/post_process/turn_effects`

已确认 `Pipeline` 仍有 `fetch_context()`、`run_agentic_loop()`
等入口；`build_prompt()`、LLM
调用和后处理职责仍需按真实调用关系进一步核对。

### 工作内容

1.  全仓搜索 `Pipeline` 的实例化、导入、方法调用和注册位置。
2.  绘制实际调用图，识别哪些职责已经迁移、哪些仍留在旧类。
3.  对每项职责指定唯一目标所有者。
4.  将仍留在 Pipeline 的职责迁移到对应的业务模块。
5.  将调用者逐一切换到新所有者。
6.  删除已无调用者的 Pipeline 方法和旧兼容入口。
7.  检查 `pipeline_registry.py`：
    -   列出所有注册者和读取者；
    -   判断它是否仍承担全局 Service Locator 职责；
    -   若已存在明确的生命周期和实例所有者，改为明确注入；
    -   不得为了"顺手现代化"而盲目重写仍有合理用途的生命周期管理。
8.  迁移完成后，缩小或删除旧 Pipeline
    类；不得只把旧类保留成一个永久转发门面。

### 禁止事项

-   不允许为了兼容旧调用继续保留 `Pipeline.fetch_context()` 等旧入口。
-   不允许旧 Pipeline 和新模块同时拥有同一业务逻辑。
-   不允许为了避免修改调用方而增加一层转发。
-   不允许把所有剩余职责随意搬进一个新的 `service.py`。
-   不允许无证据地改变调用顺序、记忆 scope、工具权限或后处理时序。

### 验收标准

-   全仓旧 Pipeline 入口没有生产调用者。
-   已迁移职责只有一个实现和一个所有者。
-   `pipeline_registry` 的保留或删除有明确的生命周期设计和调用证据。
-   相关对话、记忆召回、工具调用、主动消息和后处理链路通过集成测试。
-   项目实际启动并完成至少一轮真实对话链路验证。
-   旧入口、旧测试和旧文档引用同步清理。

------------------------------------------------------------------------

# 第三阶段：跨端协议与数据迁移

## T4：完成桌面 Session Scope 接入，再删除后端旧无 Session 路径

**仓库：** - `cicikat/PresenceKit` - `cicikat/PresenceKit-desktop` -
必要时核对 `cicikat/PresenceKit-mobile`

### 当前情况

-   后端已存在 `core/session_scope.py` 和 Session 创建接口。
-   手机端已有 `X-Presence-Session` 接入。
-   桌面端 `src/shared/api/backend.ts` 尚未完成同等的会话授权闭环。
-   后端部分旧接口仍允许无 Session Header 时使用 active character
    等隐式上下文。

### 工作内容

1.  先核对桌面端所有聊天、历史、媒体和产物请求。
2.  明确 Session 的创建、持有、刷新、失效和销毁生命周期。
3.  桌面端所有需要固定会话 scope 的请求统一携带 Session。
4.  确保 Session 不会跨角色、跨用户或跨会话误用。
5.  检查手机、桌面和后端的协议字段、错误语义和权限范围。
6.  所有正式消费者迁移后，后端相关接口强制要求 Session。
7.  删除依赖隐式 active character 的旧无 Session 执行路径。
8.  删除仅服务旧路径的测试和兼容参数。
9.  更新跨端 API 契约文档。

### 禁止事项

-   不允许保留 `Session Header 缺失 -> 使用当前 active character`
    的运行时 fallback。
-   不允许 Session 失效后静默创建另一个 scope 继续执行。
-   不允许桌面和手机维护两套不同的会话语义。
-   不允许为了兼容旧客户端无限期放宽后端鉴权。

### 验收标准

-   桌面、手机均使用明确的 Session Scope。
-   后端对需要固定 scope 的接口强制校验 Session。
-   缺少、过期、越权、跨角色 Session 均返回明确错误。
-   对话、历史、媒体和产物链路均验证 scope 一致。
-   桌面端构建通过，实际操作 UI 完成一轮完整对话。
-   手机端相关合同测试和回归测试通过。
-   旧无 Session 路径及对应测试已经删除。

------------------------------------------------------------------------

## T5：完成 Authored Asset Root 真实迁移并删除旧读路径

2026-12-01 执行：T5-A/A.1/ID 已交付；T5-B 已完成 VPS 备份回传校验、完整恢复及
真实可逆演练，生产迁移 2 项 scenario 并应用已批准的一字节 world 修复，服务健康 200。
T5-C 已切断旧 authored reader 并联删专用测试，完成程序部署和实际安装验证；详细结果
以 [Authored 迁移报告](../docs/authored-root-migration.md#t5-bc-2026-12-01-执行)
与对应交付 PR 为准。bundled 公共素材和历史备份原件保留，T6–T9/HINT 不在本次范围。

**仓库：** `cicikat/PresenceKit`

### 原始施工前情况（历史）

`docs/authored-root-migration.md` 描述的是只读
dry-run，并不代表真实迁移已经完成。

当前需要关注：

-   `core/data_paths.py`
-   `core/data_registry.py`
-   `core/authored_asset_resolver.py`
-   `core/asset_registry.py`
-   `scripts/authored_root_migration_dry_run.py`
-   `docs/authored-root-migration.md`

旧目录中可能仍存在用户私有资产；`bundled/`
则属于发行版公共素材，不能误删。

### 工作内容

1.  对真实安装和升级 fixture 执行 dry-run。
2.  形成稳定 manifest，逐项标记：
    -   userdata 已有；
    -   legacy-only；
    -   内容一致；
    -   内容冲突；
    -   文件损坏；
    -   package 不完整；
    -   无法自动判定。
3.  对冲突、损坏、不完整项目要求人工决策，不自动覆盖。
4.  实现受控 apply：
    -   先备份；
    -   校验源文件和目标文件；
    -   复制或迁移；
    -   校验 SHA-256 和 package 完整性；
    -   记录完成状态；
    -   支持恢复。
5.  在隔离 fixture 中完成升级、迁移和 rollback 演练。
6.  对真实用户安装给出迁移前检查和执行方式。
7.  确认所有正式消费者已改为新根目录。
8.  删除旧
    `characters/`、`content/characters/`、`defaults/`、`examples/`
    等仅用于兼容的读路径。
9.  保留发行版拥有的 `bundled/` 公共素材，不将其当成私有迁移数据。
10. 删除迁移完成后已无用途的 resolver fallback 和旧路径分支。

### 禁止事项

-   不允许只因为 userdata 目录存在就认定迁移完成。
-   不允许在没有备份和哈希校验时删除旧私有资产。
-   不允许 userdata package 不完整时自动用 legacy package 补齐。
-   不允许冲突时静默选择一方覆盖另一方。
-   不允许把发行版公共 seed/template 素材当作用户私有旧数据删除。
-   不允许迁移完成后继续保留旧目录读取 fallback。

### 验收标准

-   迁移 manifest 可复现。
-   所有冲突、损坏、不完整项目均有明确处理结论。
-   备份、迁移、校验、恢复演练通过。
-   新安装和旧版本升级 fixture 均通过。
-   生产读取只使用正式 Authored Root。
-   旧读路径已经删除，CI 能阻止重新引入。
-   迁移文档准确描述实际执行方式，不再把 dry-run 写成迁移完成。

------------------------------------------------------------------------

## T6：完成 Tool Exposure 配置迁移并删除旧配置解析

**仓库：** `cicikat/PresenceKit`

### 已发现的重点

`core/tool_exposure.py` 仍兼容旧配置：

-   `tool_loop.categories`
-   `presence_ext.tool_categories`
-   旧 `info` 分类扩展

新配置方向为 `tool_exposure.path_a/path_c`。

### 工作内容

1.  全仓扫描配置文件、角色卡、默认模板和用户配置中的旧字段。
2.  生成旧字段使用清单。
3.  提供一次性配置迁移脚本或明确的人工迁移步骤。
4.  将真实配置迁移到新 schema。
5.  为新 schema 增加严格校验和错误报告。
6.  删除旧字段解析分支。
7.  删除只服务旧 schema 的测试和默认值。
8.  确认工具暴露结果、权限边界和工具调用行为不发生非预期变化。

### 禁止事项

-   不允许新旧字段同时生效。
-   不允许新字段缺失时静默读取旧字段。
-   不允许通过合并两套配置制造隐式优先级。
-   不允许为了兼容旧角色卡无限期保留解析分支。

### 验收标准

-   所有受管理配置均使用新 schema。
-   非法旧字段会被明确拒绝或由一次性迁移工具处理，不会被运行时兼容读取。
-   工具分类、白名单、黑名单和工具权限测试通过。
-   旧配置解析代码已经删除。

------------------------------------------------------------------------

## T7：完成 Memory Event 新主召回切换并删除旧召回路径

**仓库：** `cicikat/PresenceKit`

### 当前情况

根据 `docs/memory.md` 和 `core/memory/event_retirement.py`：

-   Event Store 已承担证据存储和迁移工作。
-   Shadow Recall 和退休指标已经存在。
-   当前主召回仍然包含 episodic、event-log、vector 等旧路径。
-   退休 draft 仍然是 `pending_approval`，`used_as_gate` 为 false。
-   `scripts/migrate_memory_events.py` 目前有
    dry-run、备份和批量迁移机制。
-   一些旧 Markdown 数据仍然需要迁移或保留为可恢复的历史来源。

### 工作内容

1.  核对新 Event Store 的召回能力与旧路径的功能差异。
2.  建立逐项功能覆盖清单：
    -   召回范围；
    -   角色和用户 scope；
    -   来源隔离；
    -   时间语义；
    -   排序和截断；
    -   权限和隐私；
    -   召回结果可追溯性。
3.  运行 shadow 观测，核对样本、分母、覆盖率和失败率。
4.  核对旧 Markdown 到 Event Store 的迁移完整性。
5.  对冲突、未知来源、未知时间和无法解析的历史记录保留可追溯证据，不猜测补全。
6.  达到经过审查的切换条件后，将新 Event Store 设为唯一正式主召回。
7.  删除旧 Markdown/event-log 作为运行时主召回的路径。
8.  删除新旧双轨 shadow 比较代码中已经不再需要的生产分支。
9.  保留必要的历史备份和离线恢复工具，但不得让它们成为运行时 fallback。
10. 更新记忆架构文档和测试矩阵。

### 切换门槛

不能仅凭某个数值达到阈值就自动删除旧召回。必须同时满足：

-   新路径覆盖旧路径的正式业务能力；
-   角色和用户 scope 无越权；
-   已完成足够样本和观测窗口；
-   迁移状态可验证；
-   冲突和未知数据有处理结论；
-   备份和恢复方案通过；
-   用户明确批准正式切换。

若证据不足，停止在切换前并提交具体阻塞项，不得偷偷增加新的
fallback，也不得宣称已完成。

### 禁止事项

-   不允许为了保持旧召回而永久维持双轨。
-   不允许新召回失败时自动调用旧召回。
-   不允许把 shadow 指标当成自动删除旧数据的授权。
-   不允许删除历史原始证据或备份。
-   不允许把未知记录猜测成确定的用户事实。

### 验收标准

-   新 Event Store 是唯一正式主召回路径。
-   旧召回路径不再参与正常请求。
-   历史数据迁移有可核验的状态和证据。
-   角色隔离、来源隔离、召回排序、截断和权限测试通过。
-   不存在运行时双轨 fallback。
-   离线备份和恢复路径仍然可用，但不进入正常召回链路。

------------------------------------------------------------------------

# 第四阶段：清理剩余迁移包装

## T8：删除已经没有真实调用者的旧入口和包装

**仓库：** `cicikat/PresenceKit`

### 已发现的候选

-   根目录 `test_garden_injector.py` 只是转发到
    `scripts/garden_injector_smoke.py`。
-   其他类似的根目录兼容脚本、旧命名入口和测试包装需要全仓扫描。

### 工作内容

1.  全仓扫描只负责转发的包装文件。
2.  使用真实调用搜索确认是否还有消费者。
3.  如果只是历史入口且无外部消费者，直接删除。
4.  更新 CI、开发文档和调用命令。
5.  删除只服务旧入口的测试。
6.  不保留一个新的转发入口来替代旧入口。

### 验收标准

-   所有被删除入口均有无调用者的证据。
-   新入口有明确、唯一的使用方式。
-   不存在只为兼容历史命令而保留的包装。
-   CI、开发文档和实际命令一致。

------------------------------------------------------------------------

# 第五阶段：最终验收与交付

## T9：三仓迁移切断最终审计

### 工作内容

1.  对三个仓库重新扫描：
    -   旧入口；
    -   旧配置字段；
    -   旧数据读取路径；
    -   旧协议；
    -   旧状态所有者；
    -   Router 反向依赖；
    -   facade、adapter、bridge、wrapper；
    -   fallback 和静默降级；
    -   已无调用者的测试和文档。
2.  将发现逐项对照 T0 清单。
3.  所有完成项提供代码位置、删除前后调用关系和测试证据。
4.  所有未完成项必须给出明确阻塞原因，不允许标记为"基本完成"。
5.  更新三仓架构图和功能地图。
6.  更新测试矩阵。
7.  启动后端、桌面端、移动端相关构建和测试。
8.  实际操作跨端核心链路，检查日志、错误和数据 scope。
9.  汇总最终审计报告。

### 最终验收标准

-   没有未说明的迁移遗留。
-   没有为了旧文档保留的内部兼容代码。
-   没有未经证明的 fallback。
-   新架构边界由 CI 自动保护。
-   旧入口和旧实现已删除。
-   三端协议统一。
-   数据迁移可验证、可恢复。
-   关键业务链路已实际运行。
-   功能地图、架构文档、测试矩阵与真实代码一致。
-   HINT 尚未启动。

------------------------------------------------------------------------

# Codex 每个子工单的执行报告格式

每完成一个 T 项，必须提交以下内容：

## 1. 实际修改

-   修改文件：
-   删除文件：
-   删除的旧入口：
-   迁移后的唯一所有者：
-   调用方变更：

## 2. 依赖证据

-   删除前有哪些真实调用者：
-   所有调用者是否已迁移：
-   是否仍存在外部消费者：
-   如果保留任何旧路径，具体原因和退出条件：

## 3. 测试证据

-   执行的命令：
-   单元测试结果：
-   集成测试结果：
-   静态检查结果：
-   构建结果：
-   CI 结果：
-   实际启动和操作结果：
-   日志中发现的问题：

## 4. 架构检查

-   是否新增 facade / adapter / bridge / wrapper：
-   是否新增 fallback：
-   是否新增静默降级：
-   是否新增白名单例外：
-   是否保留双份业务逻辑：
-   是否存在未迁移调用者：

上述问题必须逐项回答，不能只写"无问题"。

## 5. 未完成项

列出所有未完成工作、阻塞原因、涉及文件和下一步，不得把未完成项隐藏在"后续优化"中。

------------------------------------------------------------------------

# 执行顺序与合并要求

建议按以下顺序逐项执行，不要一次性让 Codex 改完所有仓库：

  ----------------------------------------------------------------------------------------------
  顺序              工单                 依赖                           是否允许开始下一项
  ----------------- -------------------- ------------------------------ ------------------------
  1                 T0                   无                             门禁和清单审查通过
                    架构门禁与事实清单

  2                 T1 Router 依赖切断   T0                             独立审查通过

  3                 T2 Conversation      T0                             独立审查通过
                    Activity 切断

  4                 T3 Pipeline 职责迁移 T1、T2                         独立审查通过

  5                 T4 Session Scope     T0                             三端合同审查通过
                    三端闭环

  6                 T5 Authored Root     T0                             数据迁移与恢复审查通过
                    迁移

  7                 T6 Tool Exposure     T0                             配置迁移审查通过
                    迁移

  8                 T7 Memory Event 切换 T0，且必须完成观测和数据迁移   用户批准切换后执行

  9                 T8 旧入口清理        对应迁移全部完成               独立审查通过

  10                T9 最终审计          T1--T8                         全部通过后结束本轮
  ----------------------------------------------------------------------------------------------

注意：

-   T1、T2 可以分别开发，但不能未经审查就叠加合并。
-   T3 不得在 T1、T2 的依赖边界仍混乱时扩大重构。
-   T4 必须先迁移客户端，再删除服务端旧路径。
-   T5 必须先备份和迁移，再删除旧数据读取路径。
-   T7 必须先证明新召回完整，再切断旧召回。
-   不得为了赶进度跳过数据迁移、设备验证或独立审查。

------------------------------------------------------------------------

# 给 Codex 的第一条执行指令

现在只执行 **T0：架构门禁与事实清单**。

不要立即开始 T1--T9 的代码修改，不要开始 HINT。

先检查三个仓库的最新 main
和工作区状态，核对本工单列出的路径是否仍然存在、调用关系是否仍然成立。将新增发现补入迁移清单。

随后实现最小但有效的架构 CI 门禁，并运行对应测试。

完成后提交 T0 的完整执行报告，等待独立审查。

**记住：你的职责是按目标架构切断旧路径，不是想办法让新旧架构和平共存。**

---

# PresenceKit 总迁移工单增补：Conversation Control 与后续切断边界

日期：2026-11-30。适用于《PresenceKit：迁移遗留架构彻底切断工单》（2026-11-22）、11-25 后续收口及 11-26 T4.1/T3.2 工单。本增补覆盖旧工单的状态、合并规则及下列验收条件；未被修改的目标、禁止事项和数据安全门槛继续有效。

## 0. 执行前基线与范围

本次远端核查 main：
- backend `828fd89b2ed636aa2d27c757d27b39507fc50bc3`
- desktop `b948a42afed11f1a0e45061f3082fbff77613f04`
- mobile `7387ee1da56fb073f97d4b06a1e9095853db99f9`

三仓最新 main 与前次审查相同；本轮额外读取了直接 push 的非 PR 提交。执行前重新 fetch 三仓 main，检查直接提交、merge commit、未合并分支、工作区以及线上实际运行 SHA；不要将本地未提交修改当作远端事实。基于当前 main 施工，禁止回到旧工单所列 SHA 覆盖并行功能。

- T0–T3.2 代码已收口，不重复施工；T4/T4.1 已合并，整体验收仍 partial；DIARY-01 已随此前授权部署，生产日记实际生成需观察。
- T5–T9 尚未开始，HINT 继续冻结。不得将 T3.2 已完成误写成 open。
- 用户已授权默认提交、push、merge；测试/设备/独立审查状态真实记录，不把其作为默认合并门槛。生产部署、正式发布、真实数据迁移 apply、T7 正式切换仍需各自明确授权。旧工单相反的合并要求以本条为准。
- 不新增兼容 facade/adapter/bridge/wrapper、第二份状态或宽泛 fallback；不为通过门禁降低断言、增加白名单、跳过测试。已有正式 Rust HTTP bridge、受控 SDK close、明确的网络错误处理和离线恢复能力不是因名称类似就应删除的迁移垃圾。

### 证据来源

- 原始总工单 2026-11-22、T4.1/T3.2 收口工单 2026-11-26。
- 后端直接提交 `d961cf056e`（控制底座）、`a8bdb57a70`（停止）、`3300f9fc4a`（Python 3.10 与清理）、`6dbc42d078`（删除/恢复）、`e926775086`（三端状态）、`6f5c0eca23`（撤回与准入竞态）、`a2827300fb`/`9414e24d29`（交付记录）。
- 桌面 `df28376a70`、`9569de6535`、`b16dd332b9`、`0eb449f626`（停止、删除、恢复与 UI）；PR #18/#19（启动与循环依赖）。
- 手机 `0810487708`、`0585b768fc`（停止/删除/再次删除）。
- 后端 `docs/conversation-control-delivery.md`、`docs/memory.md`、`docs/security.md`、`docs/three-repo-interface-catalog.md`、`cc-tasks/PresenceKit_聊天轮次删除与双端停止工单_2026-11-27.md`。
- 后端 `docs/refactors/t4-02-final-acceptance.md` 与 `docs/refactors/migration-cutover-inventory.md`。已有固定三仓合同及最新 main CI 成功，不等同于新增功能全部真机验收；旧 14 项失败是历史快照，不当作当前 CI 失败。

## 1. T4-CONTROL：新增独立验收包（可与 T5 调查并行）

只对现有实现补审查与测试，失败才定点修复，不重新设计聊天系统。实际入口包括 `admin/routers/conversation.py`、`core/conversation_control.py`、`core/conversation_execution.py`、`core/conversation_recovery.py`、既有 session_request/桌面持久 receipt、双端状态控制消费者。

### 1.1 真实执行与停止

- 明确 request_id、execution_id、turn_id、WS msg_id、deletion_id、operation_id、credential hash 与 grant 的作用域及转换时点，不相互替代，不靠文字去重推断。
- `queued/running` 可停；`committing/completed` 不回退；`stop_requested` 不冒充 `stopped`。先 stop 后 POST、lookup/admit 之间 stop、断开 HTTP waiter 后跨端 stop、重复 stop、provider stream close、prepare 子任务、工具循环及非流式生成均验证。取消不得进入普通错误重试或 fallback；已执行外部工具不回滚，不承诺上游立即停止计费。
- 真正停止的展示记录保留在 `stopped_turns`，不得写入正式学习记忆或被 T7 当作完成事件；恢复 stopped 记录也不运行模型。
- 同 owner/character/reality 的另一设备可按 execution_id 控制；request stop 按原 credential 隔离。不同 owner/char/domain、缺失/失效 Session、错误 token 均拒绝；不得靠 UA 判权限。
- 控制库是独立 SQLite，保持单运行实例约束；重启遗留非终态为 interrupted，不续跑，不把 boot identity 与 request_id 混用。

### 1.2 状态、消息与客户端生命周期

- `GET /conversation/state`、mutations cursor 与 `conversation_changed` 是无正文控制面。revision 独立于 mobile final seq/ACK/history_index；WS 提示只触发重读，不充当 final；手机仍 final-only。
- 真实双设备验证停止/删除/恢复，A→B→A、旧日页面、延迟 HTTP/WS/history/stream-start、弱网、离线再上线、杀进程/重启、前后台、Session 过期及共享 poll/ACK。不得让已隐藏轮次、未知请求气泡或旧 outbox 恢复为可见；`withdrawn_requests` 按精确关联处理；恢复后状态重读可显示旧日数据，但不重发通知或模型请求。
- 桌面删除、恢复、repair 必须通过既有 allowlisted IPC/session/no-proxy 鉴权；手机不暴露恢复 UI/API。`chat.recovery` 仅由正式 scope 授予；显式 scopes 不能自动升级；admin 凭据另有既有管理权限。
- 删除 → 恢复 → 再次删除：新操作号与旧幂等号区分；冲突/失败不显示成功；403 不当网络错误换 scope 重试。
- 补测上轮 T4.1 未证实项：语音回执进入持久 outbox 后、尚未发出时 Session/连接变化与同角色重新绑定。当前缓存已有 VoiceInputScope，队列持久 scope 不含 grant ID；后端回执归属按 owner/char/domain/world/channel，而非 grant ID。先根据正式合同确定应保留同角色显式恢复语义还是拒绝旧回执，不擅自重写队列；严禁跨角色泄露或已执行请求自动重放。若只需撤下过期语音元数据，不丢用户正文，不破坏 request_id 和未发送/未知/已执行区分。
- 复用现有 `tests/test_conversation_control.py`、`tests/test_conversation_recovery.py`、`tests/test_desktop_chat_receipts.py`、`tests/test_mobile_realtime.py`、`tests/test_session_scope_cutover.py` 及双端现有 control/outbox/recovery/voice 测试；核对当前文件名，必要时增补业务负例，不创建第二套测试门禁。

### 1.3 人工验收剩余项

已有实体手机普通聊天、A/B 历史、正常录音链及普通前后台（合成模型/STT）证据；锁屏阻断的 B-05–B-10 仍待测。桌面实际 completed receipt A 可读、B unknown 已有隔离 HTTP 证据；原生大附件、生成大图、语音生命周期、真实 provider 和新聊天控制功能双实体端到端未完整验收。先使用隔离数据与调试包，设备不可用则精确标 NOT RUN，不阻塞 T5 调查或独立安全迁移，不把模拟器/浏览器当实体设备。

## 2. T5 增补：Authored Root 迁移必须保持已加载角色与运行证据不变

保留原 T5 dry-run/manifest/备份/冲突人工决策/受控 apply/恢复/删除旧读路径要求。`docs/authored-root-migration.md` 仍明确现有脚本无 --apply，不得把 dry-run 当作迁移完成。

- 资产身份不只是文件名：保留 canonical char_id、显示名、已注册 filename、Dream preset/world ID、package 完整性、active prompt assets 引用和角色卡 world_book；不得迁移后重新分配 ID。以 DIARY-01 白名单精确解析和 Session grants 作为实际回归消费者。
- T3.2 后 `CharacterSession` 负责构建并发布完整 LoreEngine，旧 turn 保留旧快照。测试 legacy-only 资产迁移前后检索等价、同角色 reload、A→B 切换、错误/不完整资产拒绝发布、旧 turn 不受新世界书修改；不恢复旧 Pipeline 属性或 in-place load 来解决失败。
- 新安装 bundled 公共模板和用户 authored root 区分；Dream package 必需/可选项按现有 loader；合法 `_default`、`reality_derived` 语义不是无证据 legacy fallback。先审查再删，禁止从 legacy 自动拼不完整 package。
- T5 只迁移 authored 资产，不触碰 `conversation_control.sqlite3`、事件账本、历史 Markdown、删除归档、visibility/source 栅栏、运行时日记或 outbox。这些是 runtime/记忆数据；即使物理父目录接近，也不能按路径前缀批量删除。
- 按 `core/data_registry.py` 的正式数据类别列出保护范围；同一备份应覆盖相关一致性边界，验证 SQLite 一致性（含必要 WAL/在线备份策略，停服或明确快照边界），不以复制正在写入的单个数据库文件代替一致性备份。真实私有 manifest 仅在授权环境生成，不入库正文、凭据、私有路径。
- 本轮先做 T5-A dry-run、冲突报告、隔离 apply/rollback 和切换前检查；真实安装 apply 与删除旧读路径（T5-B/C）只有已核对所有实际安装数据、备份/恢复和用户授权后才执行。若真实环境不可访问，具体标阻塞，不将私有资产已迁完写成事实。

## 3. T6 增补：配置迁移不得改变现有权限和停止边界

- 延续 `tool_exposure.path_a/path_c` 替换 `tool_loop.categories`、`presence_ext.tool_categories`、旧 info 分类扩展；真实配置、角色卡、模板和已迁移 authored 根一并纳入清单。
- 比较迁移前后每种 owner/char/domain/path 的工具集合、allow/deny、动态 preset、MCP、实时设备授权、probe/relay 及执行时撤权结果。C3 已冻结生成身份，C4 已删除 TypeError 降级；不得为了配置迁移恢复活跃角色反查、categories-only 重试、双重过滤器或 registry 副本。
- 测试工具循环在 stop 与 commit 的竞态下保持原预算及终态语义；配置缺失或旧字段必须显式报错，不调用旧配置 fallback。`chat.recovery` 是外部 API 鉴权 scope，不是工具暴露分类，不能由旧 tool categories 迁移自动授予。保留显式自定义 scopes 不自动提权的规则。
- T5 对同一角色卡有改动时，T6 使用其最终哈希重新生成配置迁移 manifest，避免两个脚本覆盖对方；允许独立调查，不允许未协调地同时 apply。

## 4. T7 增补：Memory Event 切换新增删除、恢复、迟到写入和证据链门槛（最高风险）

这是本轮必须增加的内容，而不是可选优化。源码证据：`core/conversation_recovery.py::_snapshot` 仍直接读取 `event_log._event_log_read_dir`、`_legacy_read_dir_if_eligible`、`short_term` 私有路径/块解析；归档含 `version:1`、相对日志路径、history、events、finals、stopped、patches、vectors 等。`_apply` 和 `_restore_apply` 依赖旧日志结构、实体级 CAS 及旧派生投影。T7 删除旧召回时可能破坏恢复历史归档的能力；这是真实调用关系，不是推测已有故障。

### 4.1 迁移前证据与归档合同

- 以 `core/conversation_control.py`/`conversation_recovery.py` 为现有控制/归档所有者，`core/memory/event_store` 为证据账本所有者，不能将 archive 变成普通主召回来源，不能另建一套删除索引或恢复服务。
- 扫描真实删除/恢复/repair/迁移消费者，包括旧 event-log reader、short-term、long-message、mobile_finals/queue、向量、mid_term、episodic、storyline、Dossier、日记/延迟任务。把每项区分为正式证据、派生投影、UI 历史、离线归档或已废弃召回。删除旧召回不等于删除 UI 历史、仍有效的派生数据或正式恢复契约。
- 对已存在的 snapshot v1 建立只读版本与数量清单，覆盖已删除、repair_pending、已恢复、失败/冲突状态；不记录正文。迁移必须能读取或一次性转换合法旧归档，验证 hash、canonical ID、实体 CAS、相邻锚点与 source lineage。只有通过真实归档升级 fixture 后才删除旧解析依赖。
- 如果旧归档保存的日志相对路径会落到即将退休的目录，明确迁移或转换策略；恢复不应静默创建被退休的运行时旧读路径。历史备份恢复与日常 API 恢复区分；可用一次性离线转换，不允许永久双召回或 new→old fallback。若无法无损转换，停止该依赖的删除并记录具体阻塞及退出条件。
- 真实数据未获授权前，不执行批量恢复、删除或改写；不清空 archive/visibility/blocked_sources/mutations/operation_id 台账以让测试通过。

### 4.2 删除后不得复活（必测）

- 选定 canonical turn：普通完成轮次、主动 assistant-only、跨日、stopped、旧有可靠 turn ID、无可靠 ID 历史（后者明确不可猜测删除）。验证同一轮删除后的普通召回、Event Store 新召回、shadow、向量、派生投影、历史页面与通知均不含已撤回证据。
- 真实 `scripts/migrate_memory_events.py`/`core/memory/event_migration.py` 重跑、旧备份输入、批次断点恢复、索引 rebuild、capture_turn_retry、slow queue、Dossier 重算、延迟日记/固化任务应遵守同一 visibility/source fence 和 tombstone。特别验证 archive 成功而投影清理失败时仍不复活。当前迁移代码以 event_id/fingerprint 判重复/冲突，未在该文件找到直接 visibility 查询；必须追踪 event_store 下游证明栅栏覆盖，不据此直接断言漏洞。无证明则加最小正式所有者检查，不能导入 Router 或增加第二份全局状态。
- 删除发生在向量写入、事件写入、召回、派生提交、迁移 apply、恢复之间的竞态：检查锁序 conversation_lock → uid_lock → 存储临界区；跨进程读写栅栏、单运行实例和停服迁移边界；故障注入后原 operation_id 可修复，不能因迁移脚本扫描旧文件而复活正文。
- 精确 lineage 的混合来源结论整体退出召回直至正确重算；其他证据不误删。无可靠 lineage 的旧 identity/facts/情绪列 manual_review，不按文字模糊匹配；未知历史不能被猜成确定事实。验证这些例外不会被影子指标掩盖。
- 新主召回必须从正式 Event Store 查询层验证隔离；不将 UI 可见性过滤当作模型上下文过滤的证明，不让 deleted archive 出现在模型、工具、普通 WS、日志或报告正文中。

### 4.3 恢复合同

- archive-first、visibility fence、repair_pending、冲突拒绝、实体级 CAS 保留后续无关轮次；恢复失败仍隐藏。恢复合法旧归档和新归档后重读 Event Store/历史，原 ID 不变，不重跑模型、外部工具、通知，不移动 mobile ACK/seq。
- 恢复索引标 index_pending，通过正式机制重建；Dossier 标 recompute_required，不复制旧合成结论冒充重算。stopped 展示记录保持非学习语义。真实验证恢复 → 再删除 → 重启 → 重跑迁移。
- 恢复权限遵循 desktop `chat.recovery` 和 frozen Reality scope；不能向手机增加恢复权限或以 admin 权限替代正确 scope 验收。

### 4.4 切换及退休门禁

- 在原 shadow 指标之外增加删除/恢复覆盖矩阵：已隐藏事件与派生结果泄漏数应为 0；待修复失败不能计为正常可召回；明确分母、样本数、旧数据缺口。`event_retirement.py` 仍 pending_approval；不得改数字以自动批准切换。
- T7-A：观察、读写图和归档升级设计；T7-B：隔离迁移、故障恢复、删除/恢复兼容验收；T7-C：用户明确批准正式切换后才能切主路径、删除已无正式消费者的旧召回，并证明旧归档仍可恢复。T7-C 前禁止直接删旧 Markdown 证据、恢复所需 parser 或向量派生投影。
- 所有新安全断言进入现有 CI，分别验证新召回和切换后唯一正式路径。离线工具不被正常请求 import/call；保留备份与恢复证据，不以运行时 fallback 取代回滚。

## 5. T8 增补：收口执行/回执双入口，但不提前删正式契约

现有 `docs/conversation-control-delivery.md` 已将双 executor receipt 适配与旧无 turn_id 文本去重列为删除候选。它们目前还有真实调用，不能直接删除。

- 列出手机 session_request → session_scope.execute_request，桌面带 `X-Presence-Chat-Request` → 持久 receipt/owner_turn，未带该 header 的桌面兼容入口，以及上传等真实消费者。核对持久 receipt 与 Conversation Control 的职责：前者处理 request 幂等/响应恢复，后者仲裁执行、停止、可见性；不要因表面状态相似而合并两种所有权。
- 证明哪些兼容分支确实无消费者；如目标是统一执行入口，先确定唯一正式 executor 入口，迁移调用者及测试，确保未知结果、持久 receipt 查询、停止意图、提交原子性、重启 interrupted、撤回栅栏、request_id 与 credential 作用域不退化。禁止引入第三套 executor 或临时通用 facade。无法证明安全切断则保留明确候选、退出条件及验证计划。
- 旧无 turn_id 文本去重：先证明旧版本、历史消息、队列、附件及已安装客户端的数据迁移条件；无可靠 ID 的旧数据不得猜测归组或删掉合法重复文本。仅删除确认无消费者的运行时兼容，保留必要离线转换与历史证据。
- T7 中归档/恢复仍依赖的旧 reader、parser 或路径不得由 T8 抢先删。T0–T3.2 的已关闭边界继续保持；不按文件名批量删除 bridge/adapter。

## 6. T9 与 T0 门禁的增补

- 将 Conversation Control/Execution/Recovery 列入正式功能地图、数据 registry、依赖图及三仓接口目录；清点新增私有跨模块访问（尤其 recovery 对 memory 私有路径/块解析、control._path/_mutation 以及 projection 写入的实际关系）。先定位真实所有者，新增债务放入现有迁移清单，禁止无证据扩张白名单；不借审计立即全盘重构。
- 桌面 PR #18/#19 解决启动循环依赖与绿栏白屏。补当前生产 build 的入口加载/循环依赖回归：启动离线/慢偏好/慢后端、设置可用、鉴权未就绪不发受保护请求、旧窗口迟到结果、辅助 WebView、配置重开、草稿与历史保留规则。不要以 lazy import 隐藏重新引入的依赖环。若需要机器门禁，扩展现有 TS 构建/依赖检测，不造新全局服务。稳定 200ms 和安装版冷启动属独立性能验收，不因未达 200ms 阻塞架构迁移。
- 使用最新功能组合、最新 main 及真实部署/客户端版本分别记录 SHA；运行三仓正式 protocol fixtures、全量/架构/浏览器/Offline/客户端构建和 control/recovery 的专用跨端合同。现有固定三仓合同 success 不自动证明新增 control 的完整双端端到端；缺合同用例则扩展现有 fixture/测试矩阵，而不是重新建一份协议所有者。
- 验收矩阵至少包含：Session/语音回执、停止/提交竞态、轮次删除/恢复/再删除、离线及迟到投递、共享 poll/ACK、T7 新召回防复活、旧归档升级、角色/owner/domain 隔离、桌面启动、日记与工具暴露配置。
- 更新 `docs/refactors/migration-cutover-t3.md` 的过期 T3.2 open 文案；原历史检查点保留。旧 conversation delivery 记录的 14 failed 标历史，引用当前 CI 不覆盖原证据。所有 skip、NOT RUN、partial、阻塞原因与实际通过分开记录。设备不可访问时不能声称验收完成。
- 验收报告明确无生产部署/正式发布，除非用户明确授权；本次未直接读取 VPS 文件或私有生产数据。之前 T4 部署证据不得移作 T4.1/T3.2/Conversation Control 已上线证据。

## 7. 修订后的执行顺序（不要一次性施工所有阶段）

1. T5-A：先核对真实资产、dry-run、冲突和隔离恢复演练；T4-CONTROL 剩余设备/回执补测可并行。若找到实际安全错误，独立小工单修复。
2. T5-B/C：经用户授权迁移真实资产、验证后切断旧 authored reader。受阻时保留明确阻塞。
3. T6：以 T5 最终资产为准迁移工具配置，验证等价并删除旧解析。
4. T7-A/B：shadow、事件迁移、删除/恢复栅栏和旧归档升级；没有真实数据/批准不得切换。T7-C 用户批准后执行。
5. T8：正式消费者迁移完成后，按证据删除剩余兼容入口，包括本轮新增候选；不先删归档依赖。
6. T9：三仓最终审计、真机与全部迁移验收；所有实质阻塞明确列出，HINT 仍冻结直到原总工单验收条件满足。

下一条给 Codex 的执行指令：只开始 T5-A，并把 T4-CONTROL、T7、T8、T9 的新增约束写入现有迁移 inventory/对应测试计划；若设备可用，可独立完成 T4-CONTROL。不要以本增补为授权执行生产数据迁移、T7 切换或发布。每项按原总工单报告格式交付，额外列出当前 SHA、对应实际消费者、已删除/保留路径、隔离测试/真实设备/生产各自证据。默认提交推送合并，不因测试绿灯而自动部署。

---

# PresenceKit T8–T9 增补：正式源码唯一化与部署防分叉

日期：2026-12-02
适用：现有《PresenceKit_迁移遗留架构彻底切断工单_2026-11-22.md》。本增补仅修改源码权威、部署与 T8/T9 的相关验收要求；其他安全、数据迁移和业务验收约束不变。
远端核查基线：backend main `0a5b3678f8786292dcb5a654392b6d22d84f91e9`（#79）。执行以最新已合并 main 为准，不回退覆盖后续施工。

## T8-SYNC：源码唯一化（继承正在执行的强制同步，不重复部署）

用户已明确选择 GitHub 为唯一正式程序源码，授权废除 VPS 私有程序 overlay，并正在要求 Codex 执行完整同步。不要再将旧 VPS 私有程序补丁作为必须保留的功能，不执行三方合并以延续分叉，不恢复旧架构。若已完成同步，直接继承实际部署收据，仅补缺失的验收证据。

1. 本地有效程序改动经正式 commit/push/merge；部署使用确定的 GitHub commit，而非本地未提交工作区或手工拼接文件。禁止为历史 overlay 新增兼容层。
2. 完整同步正式发行范围内的程序、管理面静态资源、bundled 公共程序资产及必要依赖声明。删除已退役的程序文件和不再属于正式发行清单的旧程序副本；不得仅覆盖同名文件而留下可被导入或执行的旧实现。明确发行范围及排除项，不要求服务器携带开发测试、Git 历史或整个仓库。
3. 私人 config、环境变量/凭据、userdata、角色卡、用户资产、记忆/聊天/控制库、归档、队列、日志、备份、运行时目录和环境依赖不作为 GitHub 程序覆盖目标。使用正式 DataPaths/registry 与实际服务配置核定保护范围；不得在混有数据的安装根执行无范围的 git clean、rsync --delete 或递归删除。T7 授权的数据迁移通过正式迁移入口执行，与程序同步分开记账。
4. 复用用户指定的昨天备份，不重复创建全量数据备份。确认已有快照与当前操作范围、校验和、可恢复性及前版本程序回滚点相符；明确快照之后新增数据的保护/回滚策略，不能直接用昨日快照覆盖今日新数据。必要的程序级回滚点与迁移事务原件/收据不等于重新做全量数据备份。缺少安全回滚条件时停止受影响的不可逆操作并说明具体缺口。
5. 仅补一次部署一致性验收：以确定 SHA 的正式发行清单逐文件核对实际安装哈希，报告缺失、变更、多余可执行程序文件；核对 systemd 实际 ExecStart、WorkingDirectory、解释器、实际模块来源与运行进程，排除仍从旧目录/私有补丁路径加载的情况。记录真实运行 SHA 和文件清单，不以改写版本标记冒充部署。不得在报告泄露配置、环境凭据或私有正文。
6. 使用原有部署/健康/业务验证入口完成启动、鉴权、角色/设置查询，以及 T7 recall/control/recovery 与日记等直接受完整部署影响的关键链路回归。复用已有同 SHA CI，不重复全量测试或无关历史审计；失败定点修复正式仓库并重新部署对应 commit，不在 VPS 手工维护程序补丁。生产测试不得误删真实记忆或发送未经授权的外部请求。

## T8 正式施工

继承 #76 的调用者清单，直接施工与 T7 无依赖的旧入口、包装、无效导出及重复执行入口的消费者迁移。不重新进行同一轮全仓调查，不新增 wrapper/facade/adapter/fallback。仍有正式消费者的入口先迁移后删除；持久 receipt 与执行控制的不同职责保持。T7 需要的旧召回路径只能在 T7-C 正式切换时退出；历史归档、UI 历史与必要离线 parser 不因名字为 legacy 就删除。允许 T7 与独立 T8 项并行，不并发改写同一正式所有者或真实数据。

## T9 新加强制验收：部署可重现

- 每个产品仓库分别对应正式源码版本与其发布产物；后端 VPS、后端本地工作区分别核对各自选定的正式 commit。允许正常版本升级时差，不允许未入库的私有程序分叉。三仓不要求共享同一个 SHA。
- 现有正式部署命令/发行流程能够从 GitHub 指定 commit 重建程序；重复部署同一版本不残留旧程序，也不重置用户数据。回滚使用正式版本及相应数据契约，而不是永久保留私有 overlay 或运行时 fallback。
- 优先修正已有部署脚本、清单及门禁，禁止为此新增第二套部署框架。将正式发行清单、完整同步和多余程序检测纳入现有部署验收流程；如已有等价能力直接复用。
- 最终证据：各仓/客户端真实版本、后端正式发行程序哈希一致、无未说明的旧可执行文件、实际进程加载来源、受保护数据及迁移收据、关键业务结果。测试通过、部署成功、真实数据迁移完成、T7-C 切换完成分别记录，不相互替代。

## 本次执行边界（2026-12-02）

T7 已完成并部署，以用户当前确认和最新正式收据为准；原增补的 T7 待授权说明已被本次状态覆盖。#76 调查已交付，T8 继承调用者清单，完成消费者迁移、删除及定向验证后独立提交、push、合并。T9 最终审计与 HINT 不在本次施工范围；不授权无关生产操作或客户端正式发布。

## T8 施工收口（2026-12-02）

已完成无消费者包装及 recall 别名调用迁移；实际删除清单、正式回执/历史解析保留理由及验证见 [T8 执行报告](../docs/refactors/migration-cutover-t8.md)。本次源码交付未部署，T9/HINT 未启动。

## 2026-12-02 后续授权与当前收口

用户已授权 T9；发布防分叉清单/更新修复 #84 已合并，三仓构建/测试及线上只读审计已启动。
随后用户要求先补 T8-F/G。T8-F 显式角色消费者迁移已由 #85 合并，T8-G 定义模块导入与包重导出删除已实现并独立交付；
逐项范围及验证见 [补充施工](PresenceKit_T8-F-G_显式角色与定义模块收口_2026-12-02.md)
与 [报告](../docs/refactors/migration-cutover-t8-f-g.md)。之后继续 T9；总单尚未验收关闭，HINT 未启动。

2026-12-02 19:24：用户要求额度耗尽前先保存报告、边验收边记录。
当前检查点见 [T9 接手记录](../docs/refactors/migration-cutover-t9-handoff.md)：
T8-F/G 最终 CI 绿，三仓新增 Control/Recovery 精确 SHA 合同通过，手机停止/删除恢复再删除/
角色隔离通过；原生桌面、完整生命周期组合和 VPS 全树源码唯一化仍未关闭。
总工单保持 OPEN，HINT 冻结；后续 agent 按接手清单继续，不把合并或额度不足当验收通过。
