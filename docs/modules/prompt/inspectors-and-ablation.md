<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 784–1017 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## 梦境 Prompt 检视器（Dream Prompt Inspector）

梦境生成（`dream_turn()`）的完整 prompt 结构快照，与 reality pipeline 完全隔离。

### 架构

| 组件 | 位置 | 说明 |
|---|---|---|
| 环形缓冲区 | `core/observe/dream_capture.py` | `deque(maxlen=5)` per uid，纯内存 |
| 捕获钩子 | `core/dream/dream_prompt.py` → `build_dream_prompt()` | 可选参数 `_capture_hook: Any \| None = None`，默认 None（现有调用方无感） |
| 捕获入口 | `core/dream/dream_pipeline.py` → `dream_turn()` | 构造 hook → 传入 `build_dream_prompt()` → LLM 后调 `update_dream_llm_output()` |
| API | `admin/routers/observe.py` | `GET /observe/dream-prompt`（uid 列表）、`GET /observe/dream-prompt/{uid}?n=0` |

### 快照字段

```json
{
  "world_id": "prison_demo",
  "lucid_mode": false,
  "dream_mode": "SCENARIO",
  "scene_tags": ["confined", "emotional_pressure"],
  "total_tokens": 3200,
  "history_turns": 6,
  "layers": [
    {"label": "D0 dream_system", "chars": 512, "tokens": 256, "flags": [], "note": "", "injected": true},
    {"label": "D4.5 scenario_lore", "chars": 0,   "tokens": 0,   "flags": ["skipped"], "note": "tag not matched", "injected": false},
    ...
  ],
  "user_message": "...",
  "dream_id": "...",
  "llm_output": "（LLM 梦境回复，捕获时配对写入）",
  "captured_at": "2026-06-20T..."
}
```

### 与 reality 快照的隔离保证

| 项目 | reality prompt 快照 | dream prompt 快照 |
|---|---|---|
| 模块 | `core/observe/prompt_capture.py` | `core/observe/dream_capture.py` |
| API 路由 | `/observe/prompt-layers/{uid}` | `/observe/dream-prompt/{uid}` |
| 捕获来源 | `pipeline.build_prompt()` | `dream_prompt.build_dream_prompt()` |
| 层编号前缀 | `1_`、`6c_`… | `D0`–`D10` |
| 混入风险 | ✗ 无，两条路径完全不交叉 | ✗ 无 |

### 设计约束

- **`_capture_hook` 向后兼容**：参数可选，默认 `None`；所有现有测试不传 hook，不受影响。
- **Hook 异常静默**：`build_dream_prompt()` 内部 try/except，hook 报错只写 debug 日志，不中断梦境生成。
- **不写 hidden_state / impression / afterglow**：检视器仅旁观，不向任何持久化路径写入。

### D1/D8 模板插值约定（Brief 25 §3 P0）

`core/dream/dream_prompt.py` 的 `_D1_LUCID_AWARENESS`、`_D1_NON_LUCID_AWARENESS`、
`_D8_DREAM_DIRECTOR`、`_D8_DREAM_DIRECTOR_NON_LUCID` 四个模板字符串不写死角色名/用户名，
统一用 `.format()` 占位符：

- `{name}` — 角色显示名，`build_dream_prompt()` 里从 `character.name` 取。
- `{pronoun}` — 角色代词（他/她/ta），从 `character.gender` 经
  `core/character_name_provider._PRONOUN_MAP` 推导。
- `{user_clause}` — "梦里与你同在的人是……"分句，由 `_format_user_clause(user_name)`
  生成；`user_name` 来自 `core.config_loader.get_user_display_name()`
  （读 `config.yaml → user.display_name`），空值时退化为不含具体名字的写法。

新增模板字符串同样禁止写死具体角色名/用户名，一律走上述占位符 + `.format()`；
不要再用 `.replace("叶瑄", char_name)` 式事后补丁（旧补丁只覆盖了调用它的两处，
docstring 与新增模板漏网，已在 Brief 25 §3 P0 收敛掉）。

---

## 层级消融开关（CC 任务 23 · B）

对比 / 消融测试用：可按层临时关闭注入，观察去掉某层后回复质量的变化，不用改代码。

### 机制

- **单一改动点**：不在 40 多个 if 块里各加判断，而是在 `build()` 组装完 `12_user_message` 之后、
  token 估算与裁剪之前，统一按 `_layer` 过滤一遍 `messages`。字符估算、裁剪、`prompt_capture` 快照
  全部反映消融后的真实 prompt。
- **只过滤注入，不短路检索**：`fetch_context()` 的所有检索（episodic/event_log/web_recall 等）照常
  执行，消融只影响 `build_prompt()` 组装阶段。改动面最小，且消融结论一样准——LLM 看到的 prompt 是
  唯一变量。
- **全局开关**（单用户系统），进程内热生效，无需重启；下一轮 `build_prompt()` 调用即生效。
- **fail-open**：开关文件缺失或损坏 → `get_state()` 返回全启用默认值，绝不 raise。

Memory Event 09 的 shadow recall 也遵守这一边界：它可以在 `fetch_context()`
期间并行读取一个有限 reality event 窗口，但结果只写入 `recall_trace` 的
`event_shadow_recall` 诊断字段，不创建 prompt layer。角色若在 owner Path C
工具循环中明确调用 `search_events` / `expand_event_window` /
`get_related_events`，工具结果才会作为当前轮 `tool_result` 出现；Dream、Stage、
主动触发和自动注入均不会暴露 shadow 事件链。观测里的 `retirement_draft`、
未审核 edge proposal 和 event_store 正文同样不是 prompt 输入；当前召回仍是
episodic / event-log / vector，不因重复存储切换。

### 存储

`core/data_paths.py::prompt_layer_ablation()` → `data/runtime/prompt_layer_ablation.json`（运行时产物，不入仓；下文 `data/runtime/dream_prompt_layer_ablation.json` 同）：

```json
{
  "disabled_layers": ["5.5_lore", "6b_event_search"],
  "perception_block_disabled": false,
  "updated_at": "2026-07-04T12:00:00+00:00"
}
```

### `core/prompt_ablation.py`

- `ALWAYS_ON = {"1_system_prompt", "11_tool_grounding", "12_user_message"}` — 不可消融，`set_state()` 校验命中即 raise
  `ValueError`（路由层转 422）。
- `get_state()` → `{"disabled_layers": set(), "perception_block_disabled": bool}`；进程内缓存 + 文件
  mtime 失效检查，mtime 未变直接返回缓存。
- `set_state(disabled, perception_block_disabled)` → 原子写（tmp + `os.replace`，经
  `core/safe_write.safe_write_json`），写后立即刷新缓存。

### ALWAYS_ON 与已知联动

- `1_system_prompt` / `11_tool_grounding` / `12_user_message` 硬编码不可消融——事实闸不能被对比测试关闭，否则输出校验失去本轮调用依据。
- `6c_episodic_fallback` 的消息 `_layer` 写的是 `6c_episodic`（与 `6c_episodic` 共用层名，便于统一
  裁剪）→ 关闭 `6c_episodic` 会连 fallback 一起关闭，**预期行为**，不是 bug。
- `9_history` 允许关闭（消融场景需要观察"完全没有对话历史"时的行为），但前端会红字警示"关闭短期
  历史将严重改变行为"。
- 破限层（`0_jailbreak`/`2_jailbreak`/`11_jailbreak`）已有 `jailbreak_entries.json` 的 `enabled` 字段
  管理单条目启停；消融开关是第二道闸（双闸设计），两者任一关闭该条目都不会注入。

### perception_block 子开关

`perception_block` 现在进入独立 `1.4_perception` 消息，位于工具结果区块；旧角色卡槽位清空。
（`core/prompt_builder.py` 约 :363-382），没有自己的 `_layer`，所以不能用统一过滤点处理，需要独立
字段 `perception_block_disabled` 在生成独立感知叶层前判断：

```python
perception = perception_block.strip() if perception_block else ""
if _ab["perception_block_disabled"]:
    perception = ""
```

`_ab`（`get_state()` 的结果）在 `build()` 函数体前部一次性读取，统一过滤点复用同一份结果，避免重复
读文件。

### 快照标注

`core/observe/prompt_capture.py::capture()` 在快照顶层写入 `"ablated_layers": meta.get("ablated_layers", [])`。
被消融的消息已经不在 `messages` 里，所以只做顶层列表展示，不逐层打标——与红色「被裁层」
（`removed_layers`，token 裁剪产生）并列，紫色徽标区分二者语义不同（消融=人工关闭，裁剪=自动降级）。

### API

`admin/routers/settings_misc.py`（scope 均为 `admin`）：

```
GET /prompt-ablation    → {"known_layers": [{"layer","desc"}, ...], "always_on": [...],
                            "disabled_layers": [...], "perception_block_disabled": bool}
PUT /prompt-ablation    body: {"disabled_layers": [...], "perception_block_disabled": bool}
                        → 未知层名或含 ALWAYS_ON 层：422
```

`known_layers` 来源：`core/prompt_builder.py::KNOWN_LAYERS`（`[(层名, 一句话说明), ...]`），覆盖全部
`build()` 中出现的 `_layer` 字面量；`perception_block` 不在此表内，由独立字段表达。

### per-char 合并（Brief 29 · 3.1）

`prompt_ablation.get_state()` 返回的 `disabled_layers` 是**全局开关文件 ∪ 活跃角色卡
`presence_ext.disabled_layers`**。角色卡部分不缓存——每次调用都读当前活跃角色（走
`pipeline_registry`），随角色切换即时生效，无需额外失效逻辑；`ALWAYS_ON`
（`1_system_prompt` / `11_tool_grounding` / `12_user_message`）对角色卡来源同样生效，不可被 per-char 配置消融。

管理面板「层级开关」页展示/编辑的仍然是全局开关文件那一份，不包含角色卡贡献的部分——
角色卡的 `disabled_layers` 只在角色 JSON 里手改，不经过这个 API。

### 角色看到的工具形态（Path C 轮内）

`11.6_tool_discovery` 与 `11.5_tool_nudge` 只存在于 `ToolTurnRunner.run()` 的 `loop_msgs` 副本，不进 `KNOWN_LAYERS`，也不经 builder 消融。`11.6_tool_discovery` 末尾带一行路由表（T1：「想长期记住或整理自己的东西 → self；想起以前的事 → memory；答应了到点提醒 → schedule …」，只列本轮暴露的分类，只补方向不加限制）。首轮 `tools[]` 通常只提供 `load_tools_<category>`（description「加载…的工具定义」，参数 `{}`）；加载后下一轮该分类换成具体 function schema，其余分类仍是入口。普通私聊中，明确的画图或改图请求若通过调用方、角色和模型工具过滤，并有可用生图预设，首轮直接提供 `generate_image` 定义与预设提示。本轮 Path C 业务结果是 `role=tool`（`frame_tool_message`）；builder 带入的本轮 `tool_result` 才是 system `10_tool_result`；跨轮自主结果是 `10.8_recent_tool_results`。假数据示例见 [tool-discovery.md](tool-discovery.md)#角色实际看到的形态。

### 与 tool loop 的 `11.5_tool_nudge` 层的区别

`core/owner_chat/tool_loop.py::ToolTurnRunner.run()` 注入的 `11.5_tool_nudge`（工具意愿软提示，见
`docs/tools.md`）**不在这套消融机制的管辖范围内**：它不经过 `prompt_builder.build()`，
只存在于 loop 的一次性 `loop_msgs` 副本里，因此故意不登记进 `KNOWN_LAYERS`——登记了也不会
有任何过滤效果，属于两条独立链路。控制它的开关是 `config.tool_loop.nudge_hint`。
有工具能力的步骤保留 `{true: 意图}` 协议；工具关闭后的收尾生成会去掉本层，避免再鼓励
输出内部 `{false}` / `{true}` 标记。程序过滤才是展示防线。

### `11.7_inner_monologue` 层（Brief 32 · 内部思考链，前置独白路线）

2026-09-11：新增 `11.6_thinking_voice`（native 通用角色心声文风），与本层同属
LLM 调用前附加层；不经过 builder 裁剪/消融。由 thinking.character_voice 控制，默认随
thinking.enabled 生效，详情见 [角色心声文风](thinking-voice.md)。monologue 复用其拼接器与
当轮人设。没有后处理、强制 reasoning 字段或新记忆写入。

`core/thinking.py::maybe_apply()` 在 `llm_client.chat()` / `chat_stream()` 以及
`pipeline.tools.run()` 进入循环前注入，同样**不经过 `prompt_builder.build()`**，
不登记进 `KNOWN_LAYERS`，与 `11.5_tool_nudge` 是同一类"消融机制管辖范围外"的层。

内容是一次轻量 LLM 调用（`call_category="monologue"`）产出的角色内心活动，以
`（你此刻的内心活动，不要直接复述：{monologue}）` 的 system 消息形式插在 messages
尾部、用户消息之前。只在 `config.thinking.enabled=true` 且解析到 monologue 路线
（`mode: monologue`，或 `mode: auto` 且 chat preset 未声明 `reasoning_native`）时注入；
tool loop 内通过"messages 中已存在该 `_layer` 则跳过"的判断确保多步循环只独白一次
（首步前），不会每步重复调用。

**铁律**：这条内容永不写入 `short_term` history、不广播、不落 `event_log`——它只存在于
当轮调用方持有的 messages 副本里，函数返回后随对象一起被丢弃，下一轮 `build_prompt()`
产出全新的 messages 时不会带着它。

### 前端

管理面板「Prompt 层检视」页新增「层级开关（消融测试）」卡片：勾选表示「启用此层」，未勾选才表示
关闭对应层注入；UI 保存适配器显式反转为 `disabled_layers`。每行显示「已启用 / 已关闭 / 不可消融」；
`ALWAYS_ON` 灰置不可点，`9_history` 行内红字警示。保存调 `PUT /prompt-ablation`，成功 toast「已生效，下一轮
对话起作用」。快照总览区 `ablated_layers` 非空时显示紫色徽标「已消融层：…」，与红色「被裁层」并列。

### Dream Prompt 独立消融

Dream 使用独立的 `core/dream/dream_prompt_ablation.py`，不复用 Reality 层名或开关文件：

- 状态：`data/runtime/dream_prompt_layer_ablation.json`，缺失/损坏时 fail-open（全部启用）。
- API：`GET/PUT /dream-prompt-ablation`（`admin` scope），下一轮 Dream turn 热生效。
- 管理面：`梦境 Prompt` 检视页顶部逐层以 layer ID 查本地化释义，未知层回落 API `desc`；勾选表示
  「启用此层」，每行显示已启用 / 已关闭 / 不可消融，保存适配器显式反转为 `disabled_layers`。
  快照以 `ablated_layers` 和层级 `ABLATED` flag 展示实际过滤结果。
- 语义：所有 world/lore/snapshot/state 读取与剧本状态计算仍执行，只在 `build_dream_prompt()`
  完成组装后过滤最终发给模型的 system/history 内容。
- 可消融：D0、D1、DG、D2-D8、DS、DM、Dream lorebook、D9 history。
- 不可消融：`DX_exit_protocol`（独立承载 `/stop` 与软退出机器协议）、`D10_user_message`。

Dream 消融只过滤最终 Prompt，不阻止 loader/state 计算；它是测试工具，不是永久玩法配置。释义的
语义 key 为 `observe.dream_prompt.layer.{layer_id}`，中英文必须成对；未知层才使用 API 原始 `desc`
作为 fallback。`D9_dream_history` 关闭后会明显改变连续性，仅用于对照测试。

Reality `/prompt-ablation` 与 Dream `/dream-prompt-ablation` 完全分离，修改一侧不会影响另一侧。

---

