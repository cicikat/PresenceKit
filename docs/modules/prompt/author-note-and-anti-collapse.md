<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 239–402 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## 层11 Author's Note 内容构成

Author's Note 放在历史之后、用户消息之前，对模型影响最大，由以下部分拼接：

1. `author_note_rotator.get_current_note()`（轮转的人设提醒）
2. 记忆/人格约束单句（旧记忆≠当前事实，保持角色边界；原四块协议已压缩为此句）
3. `author_note_extra`（consistency_check 临时纠偏；`（...）` 包裹；用完即清）
4. S2 防句式坍缩软提示（句首同质性检测，命中时注入；`core/memory/short_term.py::detect_reply_homogeneity_prefix()`，与层9历史投影去同质复用同一份检测结果 `_s2_prefix`；填充词前缀「嗯/啊/呃/哦/唔/哈」等命中时用不复读字面的文案，避免再次 prime 同一个词，其余前缀沿用引用式文案，见下方「反坍缩治理」）
5. 【输出格式】（`chat` 或 `roleplay`，由 config.yaml `chat.style` 决定；允许单句回应，按本轮内容决定长短，需要展开不同意思时自然分段；不设最低段数）
6. 【词级强调】确有重音时可用 `<hl>/<big>/<sm>`，普通回应允许零强调
7. 工具事实规则（R5 / Brief 249）：初始提示区分已有返回与尚无成功返回；共同规则在每次回答时以实际结果为准，包括 Path C 后续 tool 消息。失败、已受理、待确认与结果不明不支持完成断言；不再以初始无结果否定后续执行。
8. 表达规则（示例事件不是实际经历；熟悉短语可自然重复，避免照搬与本轮无关的整段台词）
9. `style_hint`（从 observations.jsonl 读取，深夜/压力状态提示词；直接追加，不加方括号）
10. 破限预设 layer=11

注意：S3 防字数坍缩（长度维度）与 Brief 54-B 新增的分段坍缩（S4）**不再拼进 Author's Note**，
已独立为 `anti_collapse_hint` 层（见上方层总览与下方「反坍缩治理」），带自己的 per-uid 持久化
倒计时，不与 Author's Note 的裁剪/组装逻辑耦合。

Path A 的工具由 pre-pipeline 探针触发，结果以 `tool_result` 参数进入层10。
Path C 使用经过 effective exposure 过滤的 tools schema，通过 `ToolTurnRunner.run`
调用并以 tool 消息返回；工具类别与执行权限仍由 dispatcher/exposure 决定。
R5 禁止强制调用不存在的能力；249 删除了无生产调用的旧工具名单 helper 及其专用测试。

---

## 反坍缩治理（CC 任务 24 · 2，Brief 54-B 增强）

「嗯。」句首坍缩、字数坍缩与分段坍缩的治理，按软→硬排列：

### S2 句首同质化：检测 + 历史投影去同质 + 输出端重试

1. **检测**（`core/memory/short_term.py::detect_reply_homogeneity_prefix()`）：近 6 条 assistant
   回复前 2 字有 ≥3 条相同 → 返回原始前缀 P；`is_filler_prefix(P)` 判断 P 是否属于填充词白名单
   （`嗯 啊 呃 哦 唔 哈`，可跟 `。，、！？…～~,.!?` 标点）。`build()` 顶部只检测一次（`_s2_prefix`），
   层9历史投影与层11软提示复用同一结果，避免两处判断不一致。
   2026-11-04：完整的“嗯/好/好的/知道了/晚安/早安/我在/收到”（允许尾随标点）不作为重复起手计数，避免把自然短应答强制改写；有正文的重复起手继续检测。
2. **历史投影去同质**（`build()` 组装层9历史时，`_dedupe_filler_prefix_history()`）：仅当 P 是填充词时
   生效——保留最早一条完整的 P，其余各条剥掉开头的 P，避免模型从上下文里"学到"每句都要 P 开头。
   **只改注入 prompt 的历史副本，绝不写回 short_term 存储**；被剥的消息额外带内部字段 `_raw_content`
   记录原文，供输出端重试复原检测所需的原始文本，与 `_layer` 一样在 `sanitize_messages()` 出口被剥离。
3. **层11软提示文案**：P 是填充词 → 不复读字面的文案（"这次第一个字直接进正文"），避免再次 prime 该
   token；非填充词前缀（如"现在，"）→ 保留引用式文案（"开头连续用了『P』"）。
4. **输出端校验重试（硬止血）**（`core/pipeline.py::Pipeline._anti_collapse_prefix_retry()`，`run_llm()`
   内调用）：LLM 输出仍以 P 开头 → 追加一条强 system 指令重试 1 次；重试仍命中且 P 为填充词 → 剥掉开头
   P 后接受，非填充词前缀只接受重试结果不做硬剥离。仅覆盖 `run_llm()`（非流式）路径。开关
   `anti_collapse.prefix_retry`（默认 `true`）；重试计入一次额外 LLM 调用成本，日志 `[anti_collapse] prefix retry`。
   `run_llm_stream()` 流式路径不能套用（已实时吐出的 token 无法撤回丢弃重试），走独立的软降级方案，
   见下方「ACT-2」。

### ACT-2 流式路径反坍缩：软降级（方案 B，`cc-tasks/105`）

流式 token 已对用户可见，"用户看到又收回"比"偶尔一次重复开头"体验伤害更大；坍缩是趋势性问题，
跨轮纠正足够，不必单轮内救——因此流式路径不做"暂缓前 N token 再决定丢弃"（方案 A，已封存，
除非上线后单轮坍缩率显著高于非流式再复议），只做跨轮软降级：

1. **检测**（`core/pipeline.py::Pipeline.run_llm_stream()` 正常收完整个流后）：复用与 S2 同一份
   `detect_reply_homogeneity_prefix()`（`Pipeline._homogeneity_hist_for_check()` 组装 hist，与
   `_anti_collapse_prefix_retry()` 共用同一 helper），命中时**不中断、不丢弃本轮已发内容**。
2. **记录**（`Pipeline._check_stream_collapse()`）：打观测日志
   `[anti_collapse] stream_soft_degrade uid=%s char_id=%s rule=homogeneity_prefix prefix=%r`；
   调用 `core/memory/short_term.py::note_stream_collapse_signal(user_id, prefix, char_id=)`
   写入一次性信号 `data/runtime/memory/{char_id}/{uid}/stream_collapse_signal.json`（路径经
   `core/sandbox.get_paths().stream_collapse_signal()`，未硬编码）。
3. **下一轮消费**：`build()` 组装层 `stream_collapse_hint`（`_drop_priority=95`）时调用
   `consume_stream_collapse_signal(user_id, char_id=)`——读到即删，一次性消费，不做像 S3/S4 那样的
   `hint_rounds` 持久化倒计时。填充词前缀复用 S2 同款"不复读字面"文案，非填充词前缀复用引用式文案。
4. 无需 `user_id` 时（`run_llm_stream()` 调用方未传）整段检测跳过——没有 uid 就无法定位下一轮读取
   路径，fail-open 不影响本轮输出。

### S3 长回复软提醒 + 持久化倒计时（2026-11-04 修订）

`detect_reply_length_collapse(history, *, short_max=60, recent_n_long=4, recent_n_short=7)`：字符数
`< short_max` 为短句，`>= short_max` 为长句（单边界，只分两挡，替代旧版 5 挡 `thresholds`）。这个
检测函数本身**无状态**——每轮都重新用 history 窗口判断。

- 近 `recent_n_long` 条全为长句 → 提醒按本轮内容需要决定长短；一两句足够时收短，需要解释时仍可展开，不设40字上限。
- 短回复不再按长度触发扩写或分段要求；长度不足以判断是否漏答。`recent_n_short` 仅保留旧配置与调用兼容，不再影响生成。
- 连续短回应和熟悉短语可以是自然相处，不作为必须补足性格、篇幅或情绪的证据。

**旧问题**：无状态检测导致"当轮命中→注入提示→下轮 history 窗口一变就撤"，模型下一轮立刻弹回长文。
**Brief 54-B 修复**：`core/memory/short_term.py::get_anti_collapse_hint()` 在检测结果外面套了一层
per (char_id, uid) 内存倒计时——命中后计数器设为 `hint_rounds`（默认3，含触发当轮），此后每轮调用
衰减 1，倒计时未归零期间沿用同一份命中文案继续注入；期间再次命中 → 计数器**重置**为 `hint_rounds`
（不是叠加，也不提前清零，避免来回振荡）。重启进程后计数器丢失，可接受。

### S4 分段坍缩：连续 2 轮无换行 + 超长（Brief 54-B 新增）

角色回复堆成一整段不分行，同样是长期对话质量劣化的一种表现，与字数坍缩共用同一套持久化倒计时
机制，但检测点不同：

- **信号**：`core/memory/short_term.py::note_segment_collapse_signal()`——文本不含 `\n` 且长度
  超过 `segment_min_len`（默认 40 字）视为一次"未分段"命中；连续 `segment_recent_n`（默认 2）轮
  命中才把分段维度的倒计时设为 `hint_rounds`，未连续命中只清零 streak。
- **判定点必须是原始文本**：`_sanitize_assistant_message`（`load()` 时才生效）和
  `scrub_reality_output_text`（`capture_turn()` 内部）都可能按行/按段过滤内容，破坏"是否有换行"
  这个信号——history 里读到的 assistant 内容已经是二次加工过的，不能反过来拿它判断分段。因此
  `note_segment_collapse_signal()` 在 `core/memory/fixation_pipeline.py::capture_turn()` 收到
  `reply` 参数（两次 scrub 之前）时就立即调用，而不是在 `build()` 里用 `history` 重新判断。
- **提示文案**：`（最近几条回复都挤成一大段没有换行，超过两句就空一行分段，别把话都堆在一起。）`
- **与长度维度的合并**：两个维度各自独立倒计时，`get_anti_collapse_hint()` 在同一次调用里把两边
  仍处于倒计时中的文案拼接成一个 `anti_collapse_hint` 层——都触发时两句话一起注入，只触发一个就只
  注入那一个。

**预防 vs 兜底**：`anti_collapse_hint` 层（S3+S4）是生成前的**预防**——在 prompt 里提前劝模型；
S2 的输出端重试（下方）是生成后的**兜底**——已经生成了还硬拦一次。两者并存，互不替代。日志上也
刻意用不同文案区分来源：预防命中打 `[anti_collapse] hint_injected`（`core/prompt_builder.py`），
S2 兜底重试打 `[anti_collapse] prefix retry`（`core/pipeline.py`），grep 关键字互不重叠。

配置 `config.yaml` `anti_collapse:` 块：

```yaml
anti_collapse:
  enabled: true
  short_max: 60
  recent_n_long: 4
  recent_n_short: 7      # 旧配置兼容；短回复不再触发扩写
  prefix_retry: true
  hint_rounds: 3         # 长度/分段提示触发后连续注入的轮数
  segment_min_len: 40    # 分段坍缩阈值：无换行且字数超过此值才计一次"未分段"命中
  segment_recent_n: 2    # 连续几轮命中"未分段"才触发分段提示
```

旧键 `thresholds` / `recent_n` 读到时忽略并打 `[anti_collapse] 配置键 thresholds/recent_n 已废弃...` warning，不做自动迁移。
`hint_rounds` / `segment_min_len` / `segment_recent_n` 缺省时分别回退到
`core/memory/short_term.py` 的 `DEFAULT_HINT_ROUNDS` / `DEFAULT_SEGMENT_MIN_LEN` / `DEFAULT_SEGMENT_RECENT_N`
硬编码默认值（3 / 40 / 2），不报错。

### S4 生成后兜底：segment_enforcer（Brief 72）

`core/output/segment_enforcer.py::enforce_paragraph_breaks()` 是 S4 预防之外的发送前硬兜底：
普通正文只保留中文句号`。`（及其闭引号）后的换行；逗号旁、词内、问号/叹号/省略号后的单换行、空行和硬换行均合并，避免拆成碎气泡。列表/引用/标题/表格、代码块、说话者标签及非say的NMP块边界作为显式结构保留。英语词间换行转空格以免粘词。随后，当前段落长度超过有效`min_len`后，只在下一个`。`后插入一个空行；保留的换行会重置段长。
不改写标点，不增删字词。QQ 路径在
`core/response_processor.py::process()` 完成清理后、`_split_message()` 前调用；桌面/手机 Reality 路径
在 `core/reality_output_guard.py::clean_reality_reply_text()` 出口调用。Dream 不在本机制覆盖范围。

桌面流式路径使用同模块的 `ParagraphStreamEnforcer` 增量处理发送副本：达到阈值的句末出现后，
在下一句第一个可见字符到达时发出 `\n\n` delta；不确定的分隔空白及下一行最多32字符用于识别结构，流正常结束时flush，不能按模型chunk边界拆泡。状态机会先接纳右引号，并追踪XML/NMP
标签边界，避免把 `。”` 或 `<say>…</say>` 拆跨两个气泡；流结束后的 canonical 文本再用同一规则
校正，前端按同一 `msg_id` 替换临时气泡。开关关闭或处理异常时 delta 原样透传。

该兜底由 `output.segment_enforce.enabled` 控制，默认关闭；`output.segment_enforce.min_len` 缺省时回退
到 `anti_collapse.segment_min_len`，再缺省回退 S4 的 `DEFAULT_SEGMENT_MIN_LEN=40`。运行时或文本处理
异常均 fail-open，直接返回原文。`GET/PUT /output-segment-enforce` 可热切换，管理面板「Prompt 层检视」
和桌面客户端「偏好 → 系统设置」均提供入口。

**存储红线**：enforcer 只能处理发送副本（包含流式 delta 与最终 canonical），结果绝不写回
`short_term` / `event_log`。S4 的
`note_segment_collapse_signal()` 必须继续读取模型原始回复，否则开启兜底后会掩盖模型真实的分段坍缩，
令生成前预防错误失效。

```yaml
output:
  segment_enforce:
    enabled: false
    min_len: 40
```

---

## Computer Use 工具提示

主人现实私聊按本轮可用的 Computer Use 定义注入 `11.7_computer_use`。工具循环提示明确委托时发起任务、追问时查询、要求停止时取消。普通探针从注册描述和例句选择工具，随后回复提示说明临时授权入口。两条路径都通过带状态说明的回执区分排队与验证完成。自主工具与角色自制工具配方均排除该组工具。

