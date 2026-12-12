# PK-20 · 私聊 Prompt 编排施工回执

**状态：本地分支，未上线。** 后端基线 `f3711e9` 已含 PK-18，验收代码 `ade6dbd`。未修改线上配置、供应商、账号、角色库、持久化格式或梦境。未调用付费模型。

## 复现与适用范围

目标实例已有的 `tool_loop` 下合并如下示例，不要覆盖其他设置；把列表中的示例字符串换成后台实际角色 ID，而非昵称。未配置就不生效。示例仅用于说明，未写入运行环境。

```yaml
tool_loop:
  prompt_orchestration:
    enabled: true
    character_ids: ["目标角色ID"]
    # 可选：省略时使用下表候选；[] 表示不派小模型，仍可用主模型。
    simple_reads: ["search_events", "self_read", "list_reminders"]
```


- 私聊主用户的正常 Path C：需要服务端 owner_channel 来源或旧版已认证的桌面布局标记；排除群聊、主动消息、owner_trigger。新路径受 `tool_loop.prompt_orchestration.enabled: true` **及** `character_ids: [目标角色ID]` 共同控制，缺失、非列表或空列表均不启用。只给目标实例设置；不开另一实例。强制指定工具仍沿用原工具展示。
- 额外的单步代理还需原 `tool_loop.slim_executor.enabled`、可用的 `tool_executor` 独立路由、原分类和工作模型预设允许。未配置/不兼容时保留原生主模型操作，不向主模型伪装小模型、不试探性追加一轮。可用 `tool_loop.prompt_orchestration.simple_reads` 从下表挑子集，空列表关闭。目录不会反向授予工具。
- 回滚优先将 `prompt_orchestration.enabled` 关闭，后续请求回旧路径，无需迁移。代码按回执、20.4、20.3、20.2、20.1 逆序撤回；各批是有前置依赖的独立提交。部署前逐实例备份程序版本与配置。本次没有部署、没有改任何运行配置。

## 四批改动

| 提交 | 文件（除 tests 外均在 core/） | 行为 |
| --- | --- | --- |
| 2177040 | memory/{mid_term,prompt_sources,session_working_memory,working_recall}.py，prompt_{history_projection,thread_anchor,memory_layers,finalization}.py，turn_evidence.py，owner_chat/{prompt_projection,tool_loop}.py，tools/event_tools.py，tests/test_pk20_orchestration.py | 给装配元数据保留证据归属，按已有七类做发送前投影；时区、原文工具与短号 |
| 4e96e51 | owner_chat/{compact_discovery,tool_loop,tool_loop_steps,slim_dispatch}.py，llm_protocol.py，tests/test_pk20_{directory,orchestration}.py | 按需发现、自管理同回执、简单读路由、故障转主。允许带合法工具调用的 assistant 空正文转为 Anthropic 工具块，不放宽其他空内容校验 |
| 540e022 | prompt_{persona,rule_projection}.py，owner_chat/{prompt_projection,tool_loop}.py，tests/test_pk20_wire.py | 仅压缩框架自带行；SDK 真实序列化 + 本地 MockTransport，禁止外连 |
| ade6dbd | owner_chat/{prompt_projection,slim_dispatch}.py，tools/event_tools.py，tests/test_pk20_{directory,orchestration}.py | 过期定位属于已知失败而非结果未知；补真实分发器、夏令时、前缀、机械读对照 |

## 配额和分级

- 完整近轮历史 6,120 字（约 3,600 项目估算 token），连续同轮不拆，最新单轮超过配额也保留。跨日首条恢复日期；没有证据的日期不编。当前输入最后，引用按保留下来的历史重新判断是否还需展开。
- 事件/情景/中期摘要共享正文 1,360 字（约 800 token，不含公共小节标题与指导）；按历史原文、原始事件、情景、派生摘要顺序占账，重叠证据不重复。摘要多源相交按整条降噪，不截成半句；无来源内容不臆造 ID。线程另留 510 字（约 300 token），待办、开放问题优先，保留决定、目标、主题；不回放话题摘录。旧明文无安全字段边界时不从引文猜状态。不改 RRF、向量/关键词/按时召回或历史存储。
- `r<轮次随机串>-<序号>` 仅当前工具循环及其异步续调可用；按 uid、角色与当前调用作用域隔离，返回/取消即清空。原本只读的 `expand_event_window`、`get_related_events` 可用其作 event_id，`search_events(query=本轮序号或YYYY-MM-DD)` 直读或按配置时区检索；重查现有可见性，过期/错角色/裸序号拒绝重查。多源/多命中列短选项，不自动选择。不要把随机短号当永久标识。常驻 pin 摘要移去写选择器；修改/取消仍需 list 取得真实 result_id，不用临时号执行写操作。协议 call_id、文件/图片指纹、游标和活动记录回读键保留，因其承担协议、校验或独立检索职责。
- 首轮一个分类入口，各类一行；保留原授权后的读写改查，不把创作或修改交给无人格执行器。加载时返回该类参数；自管理只返回本次暴露后可变的记录及 revision、当前值、生效值、非空限制。无授权不列出，原写入校验仍然有效。
- 单步候选：`search_events, expand_event_window, get_related_events, self_list, self_read, space_get, space_list, space_read_file, list_self_wakeups, list_reminders, get_reminder`。还须满足原工具级别 A、读属性（含指定历史只读接口）、非危险/非私密标志和两边预设交集。模型以 `goal/tool/parameters/expected` 提交，独立短上下文只带一个允许工具，参数草稿优先；工具实际回执含状态、事实和本次读凭据。首轮才有派单入口；无证据的确定性失败给主模型一次重新选择/执行机会。之后不再派单；结果未知、混合包、已有证据不重放。复杂查询、连续浏览、需判断或写修改由主模型按需加载。这里是分工，不新增审批。

## 数字：估算与真实协议分开

旧 01:39 快照原文已不在指定下载路径；以下仅使用先前已确认的长度/数量，不含用户原文、真实 ID、配置或账号。估算公式为消息字符/1.7 + 原生工具 JSON 字符/2.5，不是模型分词器。

- 旧捕获实际首轮 35,707 + 16,335 字约 27,538 token，非面板 21,396。扣去此前 PK-18 已省约 265 消息字，**旧形状基线估算约 27,382**。不是本次新增收益。
- 等长合成：59 条历史正文 13,944 字，50 项自管理整层 8,791 字，26 示例 581 字，6 条召回、11 条摘要。历史用均分长度，证据相交为合成设置，非原分布；合成填充只校准总长度。使用当前授权目录，故历史工具大小与原捕获不同。SDK 传输前首轮旧/新消息 35,442→16,369，工具 15,293→489（约 6,117→196 token），整轮自然回复输入 **26,965→9,824，约 -63.6%**。独立小模型未在该合成场景开启。不能承诺任意巨大角色卡、最新超长单轮、大型媒体/工具返回、已经展开的工具场景都 <12k。
- 各协议用实际 SDK 生成请求、内存假传输截取 JSON 后紧凑序列化计字符。不含真实上游缓存、输出或账单。两次请求为“分类加载→读取该类定义和状态”，无业务写入；不是把业务动作、收尾或小模型调用成本算作零。小模型成功与否用单独脚本对照。

| 协议 | 首请求旧→新 | 新首请求工具字段 | 加载自管理两次请求合计旧→新 |
| --- | ---: | ---: | ---: |
| Chat Completions | 54,071→19,078 | 423 | 110,110→48,751 |
| Responses | 58,958→22,418 | 410 | 119,816→55,350 |
| Anthropic Messages | 53,022→18,607 | 394 | 107,953→47,716 |

## 整轮请求数

`test_total_requests_including_closing_and_worker` 在实际 ToolTurnRunner 计入自然输出、worker、无工具收尾；模型响应和业务分发使用合成脚本。以下是各一个成功业务动作、随后自然答复并走现有收尾的路径，不是产品对任何任务的固定请求数。

| 场景 | 原实现 | 新实现 | 说明 |
| --- | ---: | ---: | --- |
| 自然聊天 | 1 | 1 | 无派单探活、无收尾 |
| 原本就要加载的自管理 | 4 | 4 | 加载→操作→自然结果→收尾；状态随加载回执返回，不另查一次 |
| 过去直接可见的 self_list 单读 | 3 主 | 2 主 + 1 小 | 同为 3 次；主模型发意图→独立短上下文单读→主模型收尾。不能声称总请求减少 |
| 此前直连、现在须加载的复杂写入 | 3 | 4 | 多一次主模型加载；仅执行一次。单轮总输入未必更省 |
| 未配置小模型 | 按原路由 | 不派单，主模型按需加载 | 不隐式借主模型充当小模型。加载类别可能增加一次调用 |
| 小模型失败且确定没有有效结果 | — | 最多一次派单升级到主模型 | 有额外失败请求及主模型重判成本；不重复派单、未知结果不做回放 |

## 逐层压缩与保留

| 层 | 合成字符旧→新 | 说明 |
| --- | ---: | --- |
| 11_author_note | 711→504 | 旧情绪与当前处理、只认成功回执、纠正与转写误差各说一次；不改轮换句、作者附言和角色样式 |
| 11.5_tool_nudge | 130→80 | 保留静默结构化调用、按纠正执行、仅无法结构化才用旧 relay |
| 11.4_self_action_grounding | 244→80 | 按实际记录说，保留“成功不等于启用” |
| 11.6_tool_discovery | 650→791 | 增加短目录，替代冗长 loader schema；未把增长藏入节省数 |
| 11.4_self_management | 8,791→0 | 移至类别加载回执 |
| thread_anchor | 417→14 | 样例仅有一个未完成状态 |
| mid_term / 6b_event_search | 1,389→429 / 1,143→1,007 | 删除验证到的重复、主键，保留公共来源与回读方法 |
| 9_history | 13,977→5,474 | 含边界标记，按轮出入 |
| 角色身份、事实红线、可信时钟、角色卡、授权、示例 | 原文保留 | 安全检查、存在论、医疗风险、情绪语气和用户自定义内容不做激进改写 |

三段直接规则总计 1,085→664（-38.8%）；计入增长的目录，1,735→1,455（-16.1%）。缓存只证实前缀相同，非真实命中。

## 验收与未决

- 代码点 `ade6dbd`：合并套件 **323 passed，0 skipped，151.12 秒**。Windows 使用测试进程专有 PYTHONTZPATH 指向隔离的 PyPI tzdata 2026.6（项目依赖与系统时区不变）。另补 `tests/test_pk20_directory.py -k total_requests`，**4 passed**。测试范围为 tests 下 test_pk20_* 以及 test_{mid_term_resolver_integration,session_working_memory_b01,tool_wire_budget,prompt_ablation,prompt_sections,reality_clock_and_reply_delta,reality_date_projection,owner_read_dispatch,memory_event_read_tools,p1_typed_recall,tool_discovery,slim_executor,owner_prompt_cache_layout,reply_context,reply_context_boundary,llm_protocol_responses,tool_schema_portable}.py 与 test_ar02_dependency_directions.py::test_domain_dependency_directions。该范围不等于全仓 CI 通过。
- 另查架构行数上限仍失败：基线已有 `core/prompt_context.py` 216 > 215，未改文件、未改门槛。历史投影拆出后 `prompt_memory_layers.py` 在其上限内。未处理基线其余无关 CI 问题。
- 同一模拟输入的记忆、独立文件、日程单读：原生 3/3，单步派单 3/3，每例同名同参数且一次分发。覆盖无 worker 预设、角色/身份不符、撤回不可见、旧号、裸号、日期多命中、跨午夜、DST 23/25 小时、错误工具、混合请求、写入不重复、结果未知不重试。SQLite 实际事件读取与工具分发器通过；文件/日程和真实账号操作用假分发。
- “你真实吗 / 难受想抱抱 / 小世界 / 日常句”在合成对话检查前缀、身份、角色卡、示例和传输角色顺序。**未验证真实生成的角色味、伪工具泄露率、工具命中率、缓存命中和账单**。需要上线授权后核对同角色同模型的实际请求数、每阶段输入和缓存 token、调用回执、评分及个别超限原因；不能用离线检查代替。
- 暂不压缩：用户自写卡、作者附言、红线、未标来源的文档、未知自定义系统层。用户写入用的真实选择器、已授权工具实际返回中的标识仍按各自契约；不为省字符改写权限或伪造确认。候选命中与旧历史重叠时，上游召回可能已提前抑制，本次仅做发送前编排，不为已裁历史另发付费召回请求。
