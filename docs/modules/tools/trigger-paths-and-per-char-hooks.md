<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 152–364 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## 工具触发路径

### 媒介 MCP 熟练度门控（Brief 61）

`mcp_proficiency` 按 MCP server 配置成长域与等级 tiers。连接层仍注册全量工具；
tool-loop schema 暴露层根据角色级 `interest_state` 的同域最高 level 过滤，`execute_structured()`
再做一次防御性校验。未列入配置的 server 以及 tiers 从未列出的工具视为器官类，行为不变。
未解锁调用只返回中性失败文本，不记录动作痕迹，也不暴露等级或配置细节。

当前真正接入主流程的触发路径有两类：

### 静态 action ownership（Brief 132）

后端发出的 action 由 `core.tool_dispatcher.resolve_action_target()` 按静态表路由：
桌宠 v0.1 allowlist 中的既有动作只发给 `desktop_ws`，`show_heart` 只发给
`device_ws`。未登记 action fail-closed，不会广播给任意连接。设备动作只接受设备
ack，离线、NACK 或超时均为明确失败，且没有桌宠文件队列 fallback；桌宠动作保留既有
WS 后 `agent_actions.json` fallback。此处不是 capability negotiation，v0.1 不新增
hello 字段或协商流程。

```
路径A：统一 pre-pipeline 路由
  QQ 私聊 / /desktop/chat / mobile 前台
    → trusted_user_text（media merge 前捕获）
    → core.pretool_router.route_pretool(...)
    → 注册表 keywords 仅记录 candidate_tool_names 供观测，不证明真人来源、明确意图或 must-call；工具仍由正常探针 / Path C 自主选择
    → 再检查显式快速路径白名单（当前仅 get_time；与 keywords 无关）
    → 未命中且 Path C 未激活时，走 get_probe_prompt + Path A 的 function schema
    → 探针 user message 只含 trusted_user_text 与短期引用块，不含 media span 或主生成 prompt
    → QQ / desktop / mobile 共用同一 Path A 暴露面；不再由通道决定 category
    → 严格解析 native function call 或完整封闭的 <tool_call> 编码，再 execute_structured(origin="user_live")
    → 结果只以 bounded tool_result 写入 prompt 层10，带生成时间与 validity（current_turn / execution_failed / outcome_unknown）；raw probe 文本绝不进入主 prompt

  WAITING_CONFIRM / WAITING_INPUT 也由同一入口消费，分别返回结构化 confirmation_request
  或 missing_parameter_request；/chat 管理面板冻结入口仍不走工具探针。
```

明确意图会进入 `11_tool_grounding` 事实闸。若工具未暴露、探针未选中或执行失败，
主模型只能如实说明未完成/结果不明；不能把口头承诺、历史 `action_trace` 或失败兜底文案
说成已经查到、控制或完成。输出端还会对完成式断言做一次 fail-closed 校验。

**memory 类工具默认不走探针，路径C（tool loop）激活时才对主 LLM 可见。** 管理员可在
`tool_exposure.path_a` 显式加入该类；这会同时影响 QQ、desktop 和 mobile，不能只为一个端开启。
`read_diary`/`backfill_diary`/`read_watch`/`search_diary`/`get_profile`/`get_episodic` 已注册且 `execute_structured()` 能执行。
`read_hds_heart_rate` 是独立的只读 memory 工具，按 owner uid 读取 HDS 最新样本、新鲜度、近 3 分钟统计与上次自动化评估/候选；查询不会重新运行推断或消耗候选冷却。只有实际启用 memory 工具暴露面时，角色才能自主调用，且受 `hds_local.character_read_enabled` 二次门控（详见 `docs/scheduler.md`）。
`backfill_diary` 是 info 写工具，沿用工具开关、角色授权和冻结会话 `uid+char_id`，仅 owner 私聊的 `user_live` / `assistant_loop` / `assistant_loop_relay` 可执行。
路径A不把 memory 类喂给探针。Fable R5 已修复与 Author's Note 工具承诺的落差：
层11 Author's Note 现在是条件分支，有 `tool_result` 时提示已提供，无时明确禁止编造，
不再承诺主 LLM 可以调用工具。见 `docs/archive/system/known-issues.md` F11。

```
路径C：tool loop 多步工具执行器（Brief 28，function_calling 模型专用）
  激活条件（三者同时成立，tool_dispatcher.tool_loop_active(uid)）：
    - 有效 tool_loop 开关 = true：角色卡 presence_ext.tool_loop="on" 强制开启，
      "off" 强制关闭，字段缺失/非法时回落 config.yaml tool_loop.enabled（默认 false）
    - uid 是 owner 的真实私聊轮（QQ 私聊 main.py / /desktop/chat，群聊在到达判断前已提前 return）
    - chat preset 的 tool_call_mode == "function_calling"（xml_fallback 小模型不激活）

  激活后：
    - `route_pretool()` 仍先检查显式快速路径白名单；只有普通 LLM 探针会被跳过，工具决策权
      随后移交主模型。QQ、desktop、mobile 的快速路径判定和执行契约相同
    - 主生成改走 ToolTurnRunner.run()：
        chat_turn(messages, tools) → 有 tool_calls 就 execute_structured(origin="assistant_loop") 回填
        role="tool" 消息（tool_call_id 对齐）→ 继续下一步，直到自然终止 / max_steps 耗尽 /
        总墙钟 total_timeout_s 超时
    - 用过 ≥1 个工具后，最终生成前注入 voice_reanchor system 提示，收尾出口改走
      run_llm()/run_llm_stream()（复用既有反坍缩重试），不再带 tools 参数
    - 高危工具触发 ask_confirm → 立即强制收尾，直接把询问文字作为本轮回复，下一步必须是问用户
    - Tool Ephemeral Status P0：`ToolTurnRunner.run(tool_event_observer=)` 可将工具生命周期
      发给 UI 专用观察者。事件仅在进程内传递，带 status_id、串行 index/total、attempt 和 20 秒
      TTL，绝不经过 `record_assistant_turn()`、short_term、event_log、prompt history、TTS、贴纸或
      action_trace。`queued` 只会在参数、权限和确认闸门通过之后发出，语义是“正在处理”，不代表
    远端或设备已开始；不展示模型原始 tool-call content，且默认不允许 TTS。超过 3 秒才最多补一次 `waiting`。MCP 重连重试复用同一 status_id，仅更新
      attempt 并抑制后续阈值等待气泡；`outcome_unknown` 绝不降级成失败或已完成。当前没有 user cancel API，也没有绕开
      `conversation_lock` 的 emergency-stop 抢占链路，因此 P0 不发伪造的 `cancelled` 成功状态；
      硬件服务主动上报前也不推断排队、开始或百分比进度。状态只经配对桌面 WS 的 `tool_status`
    瞬态帧投递，绝不进入持久移动端队列；配对桌宠客户端在动向 NOW 区域原位展示。MCP 的用户可见标签
    来自本地 `tool_policy.<tool>.ui_label`（最长 48 字符）；未填写时动态工具只显示“外部工具”，
    绝不退回远端工具名、description、参数或结果。
    - 暴露面：统一的 `tool_exposure.path_c`（严格校验分路配置）先按
      category、显式 tools 白名单和 exclude_tools 收窄；三端完全相同。其后模型专属 preset 仍可继续收窄。
    - 模型专属预设：若 chat model preset 绑定了 `tool_preset`，再按
      `tool_loop.tool_presets` 的同名白名单收窄；未绑定时保持上述旧语义。

  与路径A关系：
    | 场景                                  | 白名单快速路径 | 路径A普通探针 | 路径C loop |
    |---------------------------------------|----------------|---------------|------------|
    | 有效 tool_loop 关 / preset 非 FC / 非owner  | 可执行         | 正常执行      | 不激活     |
    | 有效 tool_loop 开 + owner + FC preset       | 可执行         | 跳过          | 激活       |

  快速路径成功后会把该工具加入本轮 `exclude_tools`，Path C 不再看到同名 schema；快速执行失败时
  不注入伪成功结果，Path C 仍可按正常 schema 重试，并在统一观测中标记
  `fast_failed_then_loop_retry=true`。

  工具意愿软提示（`tool_loop.nudge_hint`，默认 true，Brief 29 · 5）：loop 首步在
  279 更新：明确“工具是你的手脚”，受托操作应连续执行到真实结果；纠正目标后调整行动，区分自有笔记、交付工件、上传资料和用户长消息，不以角色台词代替操作。
  messages 尾部、用户消息之前插入一条 system 提示"需要外部信息或操作时，直接调用可用
  工具，不要凭记忆编造。"（`_layer: "11.5_tool_nudge"`），利用 recency 位置缓解弱代理
  模型不主动调工具的问题。只在 loop 首次组装 messages 时注入一次，只存在于本轮
  `loop_msgs` 副本里，不进 short_term history，也不经过 prompt_builder 的层级消融机制
  （那套只覆盖 `build()` 组装出的 messages，与 loop 的一次性 messages 是两条链路）。
  有工具能力的步骤仍保留 `{true: 意图}` 二次调用协议；不需要再调用时不要输出内部标记。
  工具关闭后的收尾生成会去掉这条 nudge，最终展示、流式 delta、turn sink、history 与
  event_log 只保留剥离后的正文。程序过滤才是防线，提示词只降低产生概率。

  明确意图 grounding：`route_pretool()` 将关键词命中结果作为本轮上下文元数据传给
  `ToolTurnRunner.run(tool_call_required=True)`。即使工具没有出现在 schema、调用失败或
  结果不明，最终收尾也会经过 `Pipeline._guard_unverified_claim()`（`core.tool_grounding.check_unverified_claim()`）。
  命中「未经证实的完成声明」时**不改写、不输出固定字面量**：同一轮追加一条 nudge（经 `char_name` 插值），
  让模型用角色口吻重写，最多 1 次；重写后仍命中则原样放行。每次触发写 runtime signal
  `tool_grounding/unverified_claim`（context：命中片段、判定依据、动作 `rewritten` / `passed_through_after_retry`，
  观测面同其他 runtime signals）。检测正则按句排除疑问、否定、主语为「你」及引用用户内容的句子。
  成功判定用结构化 `ToolExecutionOutcome.status`（`core.tool_grounding.classify_tool_outcome()` →
  ok / failed / pending_confirm / info），不再匹配 `工具已执行：` 文本前缀；discovery 回执等 info 不算失败，
  也不算成功证据。非循环路径下层10 `current_turn` frame 同样视为成功。历史 `10.5_action_trace` 永远只作为参考。
```

---

## per-char 兼容钩子（Brief 29 · "本我"模式）

角色卡 JSON 顶层可选块 `presence_ext`，缺失 = 全默认 = 现有角色零行为变化：

```json
"presence_ext": {
  "disabled_layers": ["0_jailbreak", "2_jailbreak", "11_jailbreak"],
  "model_routing": "claude-main",
  "tool_categories_path_a": ["info", "fs"],
  "tool_categories_path_c": ["info", "memory", "mcp"],
  "tool_tools_path_a": ["get_time", "fs_list", "fs_read"],
  "proactive": "off",
  "tool_loop": "on"
}
```

- `tool_categories_path_a` / `tool_categories_path_c`：分别覆盖角色的 Path A/Path C category。
  `tool_tools_path_a` / `tool_tools_path_c` 是进一步的精确白名单，`tool_exclude_path_a` /
  `tool_exclude_path_c` 只能继续排除。全局默认在 `tool_exposure.path_a` /
  `tool_exposure.path_c`；旧 `tool_loop.categories/exclude_tools` 与角色 `tool_categories`
  均明确拒绝。`info` 只代表其本类，不隐式包含 self/schedule/life/qzone。
  一次性转换及真实清单见 [T6 迁移报告](docs/archive/tools/migration-cutover-t6.md)。
  角色覆盖遵循用户显式工具权限及 MCP local policy。
  示例卡 `examples/benwo.example.json` 把 `mcp` 类加入暴露面；
  角色 authored 文件的 canonical 路径是 `userdata/characters/cards/<char_id>.json`，
  根目录不放模板/示例文件，见 `tests/test_authored_assets.py::test_no_template_files_in_characters_root`；
  要实际加载体验这张卡，复制到 `userdata/characters/cards/` 下改名去掉 `.example` 再改
  `active_character`。旧 `characters/` 只在 compatibility fallback 中读取，不是推荐写入路径。
- `tool_loop`：仅接受 `"on"` / `"off"`。`"on"` 允许这张卡在全局默认关闭时启用 Path C；
  `"off"` 关闭 Path C；字段缺失或非法值回落全局 `tool_loop.enabled`。它不会绕过 owner 私聊
  或 `function_calling` preset 两道硬闸。`examples/assistant.example.json` 是人机直连组合示例。

### Provider 兼容层（工单 B4）

- 所有工具 schema（内置、self_tool、MCP、discovery stub）只经 `core/llm_protocol.py::portable_tool_spec` 出口，chat completions / responses / anthropic 三条协议路径都走它；工具源码里的 schema 声明保持原样可读。
- 新增或修改工具不得绕过出口，也不得在工具侧为单个 provider 打补丁，兼容问题统一在出口处理。
- 出口会处理：工具名规范为 `^[A-Za-z0-9_-]{1,64}$`（非法字符替换为 `_`，被改动的名字加 hash 后缀，回程 tool_call 用 `internal_tool_name` 反查回内部名）；空 description 补成 `Tool <name>`；递归移除 `additionalProperties` / `$ref`（能内联则内联）/ `format` / `default` / `examples` / `$schema`；type 联合转 anyOf；无 properties 的 object 参数降级为 `type:string`（描述注明「JSON 对象字符串」），dispatcher 在 `_execute_structured_impl` 入口用 `coerce_tool_args` 还原为 dict（模型直接传 dict 也兼容）；空 `properties: {}` 默认保持，preset 开关 `tool_empty_params_placeholder` 可注入可选占位参数 `_noop`。
- 禁用写法：工具 schema 里不要依赖上述被剥离关键字表达必需约束；需要自由对象参数时接受它会以 JSON 字符串到达，并由 dispatcher 还原。
- 守门测试：`tests/test_tool_schema_portable.py`（遍历 `_TOOL_REGISTRY`、discovery stub、listening 工具与 MCP/self_tool 模拟，新增工具自动覆盖）。
- 非字符串 enum 转为参数说明里的 Allowed JSON values，保留参数原类型；执行端仍按未修改的原 schema 检查允许值，避免严格中转拒绝数字枚举。

### 模型专属工具预设

管理面「运维 → 工具」将运行时注册表作为只读观测清单，并提供两层独立控制：

- `tools.<name>.enabled` 是内置工具的全局执行闸门；关闭后 schema 不会暴露，直接执行也会被拒绝。
- `tool_loop.tool_presets` 是内置工具的命名 schema 白名单；`model_presets.presets.<model>.tool_preset` 仅为该聊天模型选用其中一项。它只能在类别、角色权限与全局执行闸门之后继续收窄，不能扩大权限。

未绑定 `tool_preset` 时保持 categories/exclude_tools 语义。引用已删除预设时运行时 fail-closed 为零个内置工具并记录 warning；面板删除预设会同步清除已有模型绑定。MCP 只在工具页显示全局启用状态，不列入这份瞬态注册表或工具预设。
- 另外四个钩子（`disabled_layers` / `model_routing` / `proactive` / `tool_loop`）分别见
  `docs/prompt-layers.md`、`docs/modules/agent-runtime/model-presets.md`、`docs/scheduler.md`。

### 角色资产路由（2026-07-25，与 `model_routing` 同构）

`presence_ext` 再加四个可选字段，把"聊天模型走 `model_routing`"的模式复制到 TTS/表情包/
模型上：

```json
"presence_ext": {
  "tts_preset": "cheerful",
  "sticker_pack": "cute_pack",
  "live2d_model": "assistant.model3.json",
  "model_3d": "assistant.glb"
}
```

- `tts_preset`：引用 `config.yaml` `tts.presets.<name>` 命名预设，字段级覆盖全局 `tts:`
  配置（如只换 `ref_audio`/`emotions`，其余继承全局），解析见
  `core/output/voice_adapter.py::resolve_tts_config()`。声明了但 `tts.presets` 里找不到
  → fail-soft 回落全局配置并记 warning，不让语音整体哑掉。
- `sticker_pack`：引用 `userdata/assets/stickers_packs/<pack_name>/`，结构与通用池
  `userdata/assets/stickers/` 一致（六个情绪子目录）；某个情绪在专属包里没有图片时
  （不要求覆盖全部六种），`core/output/sticker.py::_pick_sticker()` 自动回落通用池。
- `live2d_model` / `model_3d`：纯字符串透传，后端不解析、不校验、不做任何模型逻辑——
  值原样经 `GET /characters/active-info` 与
  `GET /character/{char_id}/asset-bindings` 下发，由前端自行映射到本地模型文件。
  这两个字段的消费方在前端仓库，见 `cc-tasks/124`（桌宠客户端语音/UI 工单，同批
  讨论了模型切换需要的落点）。

读写端点（管理面板可调用，与 `model-routing` 端点姐妹篇）：
`GET/PATCH /character/{char_id}/asset-bindings`。PATCH 每个字段独立生效——请求体里
缺省的字段不改动现有值，传空字符串显式清除该字段（不是传 `null` 清除，避免一次只想
改一个字段时把其余三个一起冲掉）。

图像识别（vision）刻意不纳入角色资产路由：识图能力本身通用，不该按角色分裂成多份
配置。只在"日常环境观察"（`vision`，Brief 56）和"桌面自动化专用"（`use_computer_vision`，
新增，2026-07-25：dedicated 字段覆盖 > 回落 `vision`；手机自动化已并入 `screen` 路由，不再与它同构）之间分两个全局槽位——桌面自动化往往需要
更强/更贵的 UI grounding 模型，不该让日常 vision 调用背这个成本。`use_computer_vision`
目前只占位（无消费方，`desktop`/`system` 工具类目今天还是坐标无关的窗口级操作），
供以后真正做"看屏幕点像素"类工具时直接复用配置层，见
`core/perception/vlm_client.py::get_use_computer_vision_config()`。

---

