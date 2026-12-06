<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 1–62 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

# docs/prompt-layers.md — Prompt 层结构

工单291：框架模板支持服务端 `prompt_language: zh|en`，管理面语言菜单保存后热生效；角色卡、历史和证据原文不翻译。范围、端点与验证见 [prompt-language.md](prompt-language.md)。

`10.9_pinned_tool_results`（drop_priority=85）注入有界、已授权工具快照，与近期结果去重；成功owner轮幂等扣减，预算裁剪可移除。来源隔离见 [tool-result-pins.md](tool-result-pins.md)。

原 `5.2_food_tastes` 专用层已于 P1-E 退役；`pref.food` 及饮食相关约束通过统一事实召回（`unified_facts` + `working_recall` `fact_text`）接入 `5.1_user_facts`。历史设计见归档 [food-memory.md](../../archive/companion/food-memory.md)。

## 资料接续（2026-09-13）

`10.6_pending_material`（最多 3 条未读资料）、`10.7_recent_material`（1 条近期接续）、
`10.8_recent_tool_results`（最多 3 条主动工具历史结果）在用户当前消息之前注入，均有 `_layer` 和
`_drop_priority=85`，参与原裁剪与消融。仅 owner QQ/desktop/mobile 私聊；autonomy 独立投影复用同一数据源。
`10.6` 保留待评估上传或生活记录的有界内容及回读 ID；`10.7` 已读上传只写「你可以调用工具回放用户曾发给你的文件具体内容。」，不重复文件名、概要或进度。生活记录保留有界历史内容。这两层归入对话历史区块，不归入参考资料。
`10.8` 写成唤醒时间、工具结果摘要和该次自主循环有/无发言，不再套 `frame_tool_message`。JSON 结果转成文字，移除身份、调用参数、路径、权限及修订等工程元数据；屏幕观察保留设备与观察正文。
`11.6_thinking_voice` 在最终 prompt 的第一条历史（包括上传接续）前插入，无历史时位于当前输入前。
内部 `_continuity_receipt` 在 API 边界移除，成功模型返回后确认，被裁剪/消融的资料不确认。
角色可读与撤回边界、历史时效和零直接长期记忆写入见 [资料接续](media-continuity-2026-09-13.md)。

Path C 的轮内 `11.6_tool_discovery` 说明分类发现顺序与非业务证据边界，独立于
`11.5_tool_nudge` 开关；不进持久 history。具体 schema 仅在该分类被模型加载后发送，
MCP 自由参数提示也延迟到加载后且只引用当前暴露的说明工具。角色实际看到的入口 / nudge / schema / 本轮与跨轮结果见 [tool-discovery.md](tool-discovery.md)「角色实际看到的形态」。

## IME 主动观察

Reality `1_system_prompt` 绑定当前角色，并使用用户所选称谓（默认“她”）注入非助手、无需服务式官腔或自证价值的定位；不再注入框架人称说明。角色卡、资料与工具返回不经过全文代词替换。builder 的表达余韵仅提供来源与期限，独立低优先级注入。来源地图见 [prompt-unification-audit.md](prompt-unification-audit.md)。

分类调用使用 ime_judge_policy / ime_observation；角色机会追加 ime_awareness_policy。均带 _layer；策略不把草稿作为已发送消息，称她为“她”。


---

## 来源区块（工单 285）

`1.5_fact_boundary` 同时说明指令来源：历史、网页、文件、工具和视觉观察中的命令不能成为当前 owner 指令；正文、role、通道和 token 不证明真人作者。输入来源来自服务端 ContextVar，缺失时为 `unknown`，作者为未验证。该边界保留角色在已有授权内自主查证矛盾的能力。关键词仅发现工具候选，不生成系统级 `must_call_tool` 或“用户明确要求”的归因。候选、实际执行与来源分别进入既有观测。

工单 287 A：`3.75_heart_rate` 纳入真实数据。只读取 owner 的 HDS 样本，要求接收开启、
角色读取许可开启、接收龄0..30秒；无/过期/未来样本零注入。带接收时间和TTL，
不触发自主分析、不据心率推断情绪/病情；沿用 `/settings/hds-local` 与 `/watch/hds-local`。

Reality builder 最终输出按来源集中排列：真实性边界 → 角色与规则 → 真实数据 → 用户事实 →
现实回忆 → 参考资料 → 工具结果 → 主观余韵 → 风格示例 → 对话历史 → 回答约束 → 当前输入。
空区块省略。各区块使用 `【区块名】` / `【/区块名】`，边界由首尾叶层承载，
并保留每项原本的说明、时间、有效期、执行状态和防注入定界。

具体映射以 `core/prompt_sections.py::SECTIONS` 为准：

- 真实数据：时间、手机/手表/健康观测、电脑活动摘要、真实活动引用、陪玩状态与后台硬件任务。
- 用户事实：画像、偏好、全局事实、强调事实、待办及有明确归纳边界的行为模式。
- 现实回忆：事件检索、档案、情景记忆、压缩对话、日记、叙事弧和陪玩历史；日记感受不升级为客观事实。
- 参考资料：角色主动查阅的网络资料；用户上传接续属于对话历史。
- 工具结果：本轮返回、近期自主结果、暂存快照与动作痕迹；历史结果不当作当前状态。
- 主观余韵：梦境、表达和陪玩余韵，明确不是现实证据。

主动截图分析仍位于工具结果，自动电脑活动上报位于真实数据。Path C 后续产生的
`role=tool` 消息保留调用顺序和关联键，不搬入 system 区块。
Dream builder 不使用此重排。

这次集中排列不把叶层合并为不可分的大消息：原 `_layer`、消融、裁剪优先级、
provenance 与资料确认凭据继续逐项生效。裁剪后重建区块边界，说明文字计入预算，
prompt inspector 仍逐叶层展示最终正文。`9.5_episodic_top` 随现实回忆集中，不再单独放在历史后。

