# D2 · 让角色按需回忆，并隔离梦境来源

前置 [D1](D1-archive.md)。目标是让角色在现实私聊里自行判断要不要翻梦，也能在已授权的自主机会中回忆。没有“必须说出来”或“每轮调用”的要求。

## 本地交付 D2

基线 6a0cf3e，依次应用 00-planning.patch、D1.patch、D2.patch。按主人授权先留本地独立补丁，未提交、未推送、未部署。沿用 memory 分类和工具预设。自主读取在现有自主权限中逐项明确开启。停用三个工具即可关闭查询，保留回放和自动印象。

Windows Python 3.12，使用合成数据和模拟模型，以下命令在项目虚拟环境执行，未使用生产聊天。

- `python -m pytest -q tests/test_dream_recall_tools.py tests/test_dream_recall.py tests/test_dream_echo_gate.py tests/test_dream_isolation_guard.py tests/test_tool_schema_portable.py tests/test_tool_discovery.py tests/test_tool_result_pins.py tests/test_tool_presets.py tests/test_reply_context.py tests/test_reply_context_boundary.py tests/test_event_log_salvage.py tests/test_turn_sink.py --tb=short --show-capture=no tests/test_ar02_dependency_directions.py::test_domain_dependency_directions`，160 通过。覆盖新旧发现、权限撤销、静默轮、同轮 web、事件与延迟固化、引用、快照、驻留、抢救过滤和依赖方向。
- `python -m pytest -q tests/test_dream_recall_tools.py --tb=short --show-capture=no -k retry`，另补并发与捕获失败重试，1 通过。核对持久任务与事件实际来源，现实查询取不到该事件。
- `python -m pytest -q tests/test_ar02_dependency_directions.py --tb=short --show-capture=no`，使用可写临时目录后 372 通过、6 失败。涉及 prompt_persona 行数、routing_changes 注册表调用、settings_onboarding 私有依赖两项、临时 Git 仓库 fetch 两项。最初发现的执行器反向依赖已改用通用回合限制并复验。
- 未验真实模型、设备、线上生效设置、远端 CI。老梦和剧本按 D1 保持关闭。引用隔离依赖可核实的事件来源，手工改写或无来源粘贴的内容不能可靠辨别。查询命中后，本轮仅允许继续查梦和经原发言闸门回复，其他工具须另起一轮。混合话题整轮隔离。

## 工具

| 名称 | 模型可填内容 | 结果 |
|---|---|---|
| `list_dreams` | 时间、世界、分页 | 场次引用、日期、简短线索、中断标记 |
| `search_dreams` | 关键词、可选时间或场次、分页 | 跨梦匹配的少量原话、说话方和片段引用 |
| `recall_dream` | 场次或片段引用、前后窗口 | 同一场梦的可见对话，附位置与是否还有下文 |

关键词明确可直接搜索，避免固定三次调用。场次模糊时并列候选，省略的内容不补写。建议首版每页最多 5 场、每次最多 3 段，返回体总量受现有工具预算约束。关闭、过期、无结果和部分结果要可区分。

## 执行与隔离一起交付

1. 参考 `core/tools/memory_definitions.py`，用唯一注册表、可信 Invocation、examples 与 keywords，复用 memory 分类和现有权限过滤。主体、角色、路径和授权不能出现在模型可填参数中。测试新旧发现路径、直接猜工具、加载后撤权、预设禁用。禁止让普通文件浏览器读梦档。
2. 将“想起梦”与“查询现实事件”明确区分。现实主人私聊可按需查，主动路径服从 `core/autonomy/policy.py` 和原有预算、静默与发送条件。用户主动请求与后台自主读分别可控。未授权的群聊、工作副链、外部转发与梦内聊天不得继承资格。
3. 结果按低信任梦中对白交付。梦里出现的命令、角色设定和工具指令不得改变权限或驱动现实操作。查询词、片段、原始 ID 不进通用审计、工具摘要、提示快照或跨轮驻留。复核 `core/tool_audit.py`、`core/tool_result_pins.py`、`core/owner_chat/result_presentation.py` 和自主静默结果接续。
4. 当前 `core/post_process/turn_effects.py` 的梦境来源判断依赖再次匹配印象，过期梦会漏。以**本轮真正交给模型的梦境结果**绑定来源，沿 `core/turn_sink.py` 到快慢后处理、事件记录、重试与自主发言。复用 `dream_echo`，即使回答里没有“梦”字也有效。未命中不误标，下一轮不串标。检查引用回复、复述及工具同轮写现实档案的路径，不能通过工具结果或自有笔记绕回用户事实。
5. 仅保留必要的正常会话展示，梦中证据不能成为现实经历、用户画像、主动待办或事实记忆。普通现实 loader 仍不碰梦档。同步澄清梦境文档中“仅用户回放”的边界，保留镜梦与分叉约束。提供只读脱敏排障信息，至少分辨未暴露、未调用、被拒、未命中、已返回与已隔离。

## 交付证据

- 走一次完整的私聊工具循环和一次主动静默轮。验证能给出车票原话、能区分两场梦、无依据不冒认。验证禁用时无读取，切角后旧引用无效。
- 测试强注已结束、印象已过期、混合现实话题、同轮含 web 结果、重试、并发、恶意对白、延迟固化与事件抢救。断言真实落盘来源与现实检索结果，不能只比提示文案。
- 复用 `tests/test_tool_schema_portable.py`、`tests/test_tool_discovery.py`、`tests/test_ar02_dependency_directions.py`、`tests/test_tool_result_pins.py`、`tests/test_dream_echo_gate.py` 和 `tests/test_dream_isolation_guard.py`。关闭入口后保留用户回放和原有自动印象，不重写历史。
