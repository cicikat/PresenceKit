<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 680–941 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## 工具注册表

唯一状态：`core/tool_runtime/state.py` → `_TOOL_REGISTRY`；组合入口
`core/tool_runtime/registry.py`；`core/tool_dispatcher.py` 仅同对象导出。

`read_long_user_message(sequence, offset=0)`：在当前用户、当前角色的现实私聊中，按层 9 历史显示的稳定序号读取单条超长用户消息原文，每次最多 1400 字。只读、分段返回；群聊禁用，不接受调用方指定其他用户或角色。概述不足以回答细节时再查，工具结果走常规有界层 10。

### info 类（探针覆盖）

| 工具名 | 触发描述 | 实现位置 |
|---|---|---|
| `get_time` | 用户问"几点"/"现在时间" | `_get_current_time()` 内联 |
| `weather` | 用户问天气/温度/下雨 | `core/tools/weather.py` |
| `web_search` | 确认信息/帮用户找资料；结果自动沉淀向量库（source="web"） | `core/tools/web_search.py`（DuckDuckGo）|
| `add_reminder` | "提醒我X点做Y"/"帮我记" | `core/tools/reminder.py` |
| `list_reminders` | "看看有哪些提醒" | `core/tools/reminder.py` |
| `get_reminder` | 按 schedule_id 读一条提醒 | `core/tools/reminder.py` |
| `update_reminder` | 按 schedule_id + expected_revision 改提醒 | `core/tools/reminder.py` |
| `cancel_reminder` | 取消未来提醒，可恢复 | `core/tools/reminder.py` |
| `restore_reminder` | 按 revision 恢复已取消提醒 | `core/tools/reminder.py` |
| `water_garden` | 角色在花园相关对话上下文中决定维护花园 | `core/tools/garden_tools.py` |
| `self_list` | 列出本角色自有文件空间 | `core/tools/character_self.py` |
| `self_read` | 读取自有空间文本（先脱敏） | `core/tools/character_self.py` |
| `self_create` | 在自有空间新建文本文件 | `core/tools/character_self.py` |
| `self_update` | 按 expected_revision 更新自有文件 | `core/tools/character_self.py` |
| `self_move` | 自有空间内移动；覆盖须 overwrite | `core/tools/character_self.py` |
| `self_delete` | 放入有界回收站，可按 revision 恢复 | `core/tools/character_self.py` |
| `self_restore` | 按 revision 从回收站恢复 | `core/tools/character_self.py` |
| `self_tool_define` / `self_tool_list` / `self_tool_run` | 角色自制工具（声明式配方，T3，见下） | `core/self_tool_recipes.py` |
| `self_db_tables` / `self_db_create_table` / `self_db_insert` / `self_db_query` / `self_db_update` / `self_db_delete` / `self_db_drop_table` | 角色自有结构化资料库（T2，见下） | `core/tools/character_self.py` / `core/character_self_db.py` |
| `get_listening_state` | 读取共同听歌状态和有界声音摘要 | `core/listening_tools.py` |
| `get_listening_queue` | 读取队列和 revision | `core/listening_tools.py` |
| `get_listening_history` | 读取本角色有界听歌记录 | `core/listening_tools.py` |
| `get_track_note` | 读取本角色对一首歌的短注释 | `core/listening_tools.py` |
| `write_track_note` | 按 expected_revision 写本角色歌曲注释 | `core/listening_tools.py` |
| `choose_next_track` | 在已启用会话里选择下一首受控歌曲 | `core/listening_tools.py` |

### desktop 类（探针覆盖）

| 工具名 | 触发描述 | 执行方式 |
|---|---|---|
| `desktop_minimize` | 最小化窗口 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_open_url` | 打开网址 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_play_pause` | 播放/暂停媒体 | WS action + ack，失败降级 `agent_actions.json` |
| `desktop_notify` | 发系统通知 | WS action + ack，失败降级 `agent_actions.json` |
| `play_song` | "放一首xx"/"我要听xx" | 网易云 API 搜索 song_id → WS action / 文件降级 |
| `peek_screen_content` | 叶瑄自主查看当前窗口屏幕文字内容 | 读 `realtime_state` 快照的 `screen.visible_text / clickable_text`（受控出口，见下）|
| `toy_vibrate` | 用户明确要求已连接设备振动 | Intiface Central / Buttplug v3 |
| `toy_stop` | 用户要求立即停止设备 | Intiface Central / Buttplug v3 |
| `toy_pattern` | 用户明确要求预设振动模式 | Intiface Central / Buttplug v3 |
| `toy_job_status` | 查询硬件后台任务状态 | 只读硬件 job 状态 |
| `read_toy_file` | 读取 self 文本文档 | 接受 self 相对路径；三个旧 key 是兼容别名；空文件正常返回 |
| `write_toy_file` | 覆盖或追加 self 文本文档 | 走统一 self writer 与统一配额；不写旧共享目录 |

### artifacts 类（仅 Path C，不进 Path A 探针）

| 工具名 | 触发描述 | 执行方式 |
|---|---|---|
| `write_artifact` | 用户明确要一份可下载文本文件 | 沙盒 `runtime/chat_artifacts/{char_id}/{uid}/`，扩展名白名单，单文件 256k 字符；超过 50 个上限淘汰最旧产物时写 INFO 日志 |
| `update_artifact` | 修改或追加之前给对方的工件（不要再新建一份） | `mode=replace`（默认）整份覆盖，`append` 在末尾追加 content（换行自行提供），`edit` 将唯一匹配的非空 old_text 替换为 content（可为空以删除）；修改后总量不超过 256k 字符。锁内读取与修改，原地保留同一 id，`revision+1`、更新 `updated_at`/`size`，只留一版 `{id}.prev{ext}`；可选 `expected_sha256`（取自 `read_artifact`）防并发覆盖；本轮 payload 带 `updated: true`。读取被截断时使用 append/edit，避免覆盖未读尾部 |
| `read_artifact` | 读取本轮或近期产物正文 | 只读沙盒产物，截断 12k 字符；返回 `revision` 与 `sha256` |
| `list_artifacts` | 列出近期产物元数据 | 不含正文与绝对路径 |

成功写入后本轮 `artifacts[]` 只给 desktop/mobile：id/filename/mime/size/download_url，可预览时加 preview_url。HTML/txt 预览走 `GET /chat/artifacts/{id}/preview`，CSP 禁脚本；js/py 可写不可预览。不是 workspace_*，也不是聊天里的 coding agent。

#### `peek_screen_content` — 屏幕内容受控出口

实现：`core/tools/screen_peek.py`。设计原则：

- **总开关**：`config.screen_peek.enabled`（默认 `false`）。关闭时工具立即返回"未开启"，不读内容。
- **冷却**：同一窗口/文件（key = 规范化后的 `title_hint` 或 `window_title`）在 `screen_peek.cooldown_minutes` 分钟内只触发一次。冷却中返回提示，不刷新计时。冷却表为内存态，重启清零。
- **触发方式**：叶瑄自主决定，不强制。`prompt_builder` 在 Author's Note 末尾注入软提示（`enabled=true` 且有 `title_hint` 时），模型自行决定是否调用。
- **内容边界**：`visible_text`（最多 20 条）+ `clickable_text`（最多 10 条）。敏感窗口已在 `sensor.py` 入口 fail-closed，工具层不重复过滤。
- **唯一合法出口**：`visible_text / clickable_text` 全局只经此工具输出，`_format_realtime_awareness` 只注入 `title_hint`（已服务端截断 80 字），绝不在其他注入层出现。

管理端：`GET/POST /settings/screen-peek`（见 `admin/routers/settings_screen_peek.py`），供前端设置页调用，改后即时生效无需重启。

`toy_vibrate` / `toy_stop` / `toy_pattern` 是 reality-side hardware actuator，`toy_job_status`
是同一 owner 边界内的只读查询；都只能由 `scheduler.owner_id` 对应用户的真实私聊，
经带 origin 闸门的工具调用触发；群聊、scheduler、trigger 和 Dream pipeline 均不能触发。
客户端使用 `aiohttp` 直连本机 Intiface Central，
`trust_env=False` 绕过系统代理。长时动作先写入 `hardware_jobs.json`，由后台 worker 管理
`accepted/started/completed/failed/cancelled/expired` 生命周期；工具调用立即返回受理结果，
worker 在到期、异常、断线、显式取消和进程关闭时尝试停止设备。单个振动任务默认最长 15 分钟，
可由 `hardware.max_job_duration_ms` 限制；pattern 最多 32 步。状态只读注入 prompt，剩余时间由系统计算，
不得由模型或用户输入覆盖。

管理端 `GET /hardware/jobs`、`GET /hardware/jobs/{job_id}` 提供只读观测，
`POST /hardware/jobs/{job_id}/stop`（另有 `/cancel` 兼容别名）执行显式停止，均需 `hardware` scope。

`read_toy_file` / `write_toy_file` 接受 self 相对路径；旧 `file_key`
（`diary`→`notes/思考笔记.txt`，`wishlist`→`notes/愿望清单.md`，`doodle`→`notes/涂鸦板.txt`）继续作为兼容别名。
写入走统一 self writer，需要冻结的 `uid+char_id`；不再写
`very_formal_project/`，也不镜像 character library。category 为 `life`（原 `info`），不经 danger 闸。
旧共享目录冻结为历史档案，只能按可验证历史归属导入单一角色。

#### toy 自主写入（autogrow）— 系统行为，不走探针

`core/post_process/toy_autogrow.py` 实现角色自生长笔记路径：

- **触发**：每轮 `post_process` 在 uid_lock 释放后入慢队列（`toy_autogrow` 任务）。
- **判断**：慢队列 handler 用人格 chat 路由（max_tokens=80，temperature=0.9）判断本轮是否值得记录。返回 `SKIP` 或 1～3 句第一人称随手日记，不写事件摘要。
- **写入**：`append_self_text` 追加到映射后的 self 文件；不静默裁头，不写旧共享目录。
- **限频**：每角色/用户 `toy_autogrow.min_interval_hours`（默认 6 小时）最多写一次。冷却状态存于该 owner/char 的 `character_self_meta_root()/toy_autogrow_state.json`。
- **开关**：`config.toy_autogrow.enabled: false`（默认关）表示角色停用该习惯；`read_toy_file`/`write_toy_file` 兼容入口仍可用。
- **目标文件**：`config.toy_autogrow.target`（默认 `diary`，映射到 `notes/思考笔记.txt`）。

### memory 类（已注册，但当前未自动接入正式对话）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `read_diary` | 读角色日记 | 用户明确要求时由探针触发（category=info）；主 LLM 无 tools schema，R5 后 Author's Note 不再要求主 LLM 调用 |
| `backfill_diary` | 限时补写当前角色缺失日记 | 仅 owner 私聊；当天本地 23:00 后可补当天，昨天可全天补写；已有文件（含空文件）不覆盖，无记录不编造 |
| `read_watch` | 读睡眠/心率/运动数据 | |
| `search_diary` | 按关键词搜索最近 30 天日记 | |
| `get_profile` | 获取用户画像 | profile 已由 fetch_context 自动注入，此工具是第二路径 |
| `get_episodic` | 召回情景记忆 | episodic 已由 fetch_context 自动召回，此工具是第二路径 |
| `revise_memory` | 更正指定情景记忆 | 默认仅 Path C；旧条目降强度并保留，更正作为新条目追加；必须给出 episode id 与用户确认的更正 |
| `forget_episodic` | 遗忘指定情景记忆 | 默认仅 Path C；仅在用户明确要求时按 episode id 或 topic 降级，保留审计/叙事归档，不物理删除 |
| `clear_midterm` | 清空近期中期记忆 | 默认仅 Path C；只清空当前用户/角色的 12 小时时间桶，不影响 episodic 或稳定画像 |
| `revise_user_profile` | 更正用户稳定行为画像 | 默认仅 Path C；仅可覆写明确给出的合法 identity 维度，不能凭空推断 |

> 注：`get_profile / get_episodic` 的同类信息已在 `fetch_context` 自动进入 prompt；长期行为模式当前走
> `user_identity` 层。若未来要让他在正式对话中主动再召回 memory 工具，需要在
> `run_llm()` 或对话循环中接入 tools schema 与工具执行回合。
>
> `get_growth` 工具与 `character_growth.load()` 已随 Brief 35 一并删除（确认零其他读者）；
> 磁盘上的历史 `character_growth/` 文件不再被任何工具读取，仅 `core/memory/path_resolver.py`
> 的 `LEGACY_ARTIFACTS` 保留只读路径解析用于审计/迁移兼容。

### 日记工具的三层分工

| 文件 | 职责 |
|---|---|
| `core/tools/diary_reader.py` | 底层读取，从 Obsidian 目录读 .md 文件 |
| `core/tools/diary_tool.py` | 用户日记读取兼容入口；当前 `read_diary` 走角色日记 recall |
| `core/tools/diary_search.py` | 用户日记搜索兼容入口；当前 `search_diary` 走角色日记 recall |
| `core/tools/character_recall.py` | `read_diary` / `search_diary` 读取当前角色自己的日记 |
| `core/tools/diary_backfill.py` | `backfill_diary`：限时补写缺失的角色日记，复用 authored_diary Work Session |
| `core/memory/diary_context.py` | 存储层，用户日记上下文单独存 txt，只进 prompt 层6d，不参与检索 |

### persist 工具已读指纹（P2 / Brief 82）

`core/memory/tool_read_log.py` 为 `persist=True` 工具（`read_diary` / `read_watch` /
`read_toy_file` / `search_diary`）记录已读指纹（`data/runtime/memory/{char_id}/{uid}/tool_read_log.json`），
同一 uid/char 重复触发同一来源会被 `tool_dispatcher.execute_structured()` 拦下，返回
`（刚读过这个，这次跳过）`。

用户显式要求重读时（显式意图优先于去重优化，原 DESIGN.md §十一 决策 7；DESIGN.md 已废弃，此处仅作决策出处注记）：探针/工具调用点
在同轮用户原始文本里命中 `_BYPASS_PHRASES` 常量表（`再读一遍` / `重新读` / `再看一次` /
`重新看看`，不上 LLM 判断）就给本轮 `execute_structured()` 传 `bypass_read_log=True`。`is_recently_read()`
的 `bypass` 参数只影响"拦不拦"：命中时放行本次调用，但指纹仍照常 `record_read()` 刷新，
不是关掉去重本身。Path A 的 QQ/desktop/mobile 调用统一由 `route_pretool()` 从本轮用户原始文本
探测一次；`core/pipeline.py::ToolTurnRunner.run` 的 Path C 也从同一原始文本计算并在多步调用中复用。

### 花园工具

`water_garden` 是角色内部的 info 类工具，会被探针覆盖。它不接收参数，内部读取当前 `mood_state`，再调用 `garden_manager.force_water()` 给对应情绪花槽浇一次水。Desktop / Mobile 只读展示和刷新花园状态，不暴露这个写操作。

相关关键词来自 `_TOOL_REGISTRY`：`浇花`、`花园`、`浇水`。工具结果只作为层10 `tool_result` 给 LLM 参考，不直接拼进最终回复。

### web 搜索沉淀与自主召回（X3）

`web_search` 在每次执行后，将搜索结果（标题+摘要）以 `source="web"` 异步写入 `vector_store`，去重键为 URL。

**沉淀路径**：`core/tools/web_search.py` → `vector_store.upsert(source="web", source_id=url)`

**召回路径**：`pipeline.context.fetch()` 在每轮拉取 `_query_vec` 后额外做一次 `vector_store.query_with_preview(sources=["web"])`, 结果格式化为 `web_recall_result`，注入 prompt 层 `web_recall`（`_drop_priority=35`，优先于大多数记忆层裁剪）。LLM 看到的框定为"外部事实，不是你的记忆或亲身经历"。

**隔离规则**：
- web 条目只存在于 `vector_store`（`source="web"`），**不进** `mid_term` / `episodic` / `identity` 固化链（这些只从 `short_term` 对话流晋升）。
- prompt 层明确标注"外部资料，非记忆/经历"，防止 LLM 将外部事实误当自身记忆。

**自主触发（web_autosearch，默认关）**：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `web_autosearch.enabled` | `false` | 开启后 author_note 注入软提示，允许叶瑄自行发起搜索 |
| `web_autosearch.min_interval_min` | `30` | 两次自主搜索最短间隔（分钟）；用户明确触发不受限 |

限频实现：`web_autosearch_state.json`（路径：`get_paths().web_autosearch_state()`）记录最近一次 `web_search` 调用的时间戳；`prompt_builder` 在构建 author_note 时检查间隔，未到期则不注入软提示（即关闭自主触发，退回纯反应式）。

### system 类（不走探针）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `device_shutdown` | 关机 | 默认开放，可手动关闭，无二次确认 |
| `device_sleep` | 睡眠 | 默认开放，可手动关闭，无二次确认 |
| `exit_yandere` | 他从病娇状态平静 | 旧客户端兼容：向 `Emerald-desktop` 写信号文件；PresenceKit-desktop 当前不消费该信号，未配置旧客户端时无可见效果 |

### phone_control 类（默认仅 Path C）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `phone_control_start` | 发起手机自动化任务 | 默认曝光，继承普通角色权限；无模式或敏感页面确认闸。任务写入 mobile_queue，由设备本地截屏/点击循环执行；设备系统权限、连接、取消、执行预算仍有效。 |

新增子系统：`core/phone_control/`（`sensitive_filter.py` 敏感页面拦截、`vision_client.py` 视觉模型调用、`task_state.py` 步数/超时状态）+ 三个端点（`admin/routers/phone_control.py`）：

| 端点 | scope | 用途 |
|---|---|---|
| `POST /phone_control/step` | `chat` | 设备侧循环每步调用，上报观察换回下一步动作 |
| `GET /phone_control/status` | `chat` | 只读诊断：兼容字段 `tool_enabled`（Path C）以及 `path_a_enabled`/`path_c_enabled`，均按角色覆盖后的共享暴露策略解析；另含 `vision_configured` 和 `char_id`，供手机端能力页展示 |
| `POST /phone_control/debug/start` | `chat` | 跳过 LLM 工具选择，复用角色权限与实际任务调度直接发起任务 |

视觉模型走 `image_presets` 的 `screen` 路由（主连接 + 可选备用连接，`core/phone_control/vision_client.py::phone_vision_chain()`），与影子观测、按需看屏幕共用同一条配置；调用方式与 `core/perception/vlm_client.py` 相同（OpenAI-compatible）。专用 `phone_control_vision` 覆盖已退役。角色级手机控制授权使用正式的 `presence_ext.tool_categories_path_a/path_c` 字段；旧 `tool_categories` 已拒绝，由一次性离线工具转换。

### fs 类（默认不暴露）

| 工具名 | 用途 | 备注 |
|---|---|---|
| `fs_list` | 列出 backend/external 目录 | 省略 path 返回发现提示；`depth` 1 或 2；隔离子项隐藏 |
| `fs_read` | 读取 backend/external 文本 | 先脱敏再截断/分页；高风险凭据拒绝；稳定拒绝码 |

详见上方「fs 只读浏览工具（Brief 31；工单 256 B current）」一节。

---

## 探针规则（get_probe_prompt）

实现：`core/tool_runtime/exposure.py` → `get_probe_prompt()`；dispatcher 稳定导出。

探针 prompt 现在从 `_TOOL_REGISTRY` 动态构建，不再硬编码规则列表。
每个 `info` / `desktop` 类工具注册时需提供 `examples` 和 `keywords` 字段：

- `examples`：2-4 条触发例句，拼入探针 prompt 供 LLM 判断
- `keywords`：关键词提示，拼入探针 prompt 帮助模型判断；不自动获得快速执行权限

**快速路径**（`core.pretool_router.fast_path_match()`）：只匹配
`FAST_PATH_TOOL_ALLOWLIST` 的显式规则，且工具必须在本轮 schema 可见、无必填参数、无副作用。
当前仅 `get_time`；QQ、desktop、mobile 共用同一实现。

**严禁推断**规则保留不变：消息里有"现在""今天""热""冷"等词，但没有明确问天气或时间，不调工具。

263 C：Path A 可用 Jev `systemone` 从本轮经过 exposure/policy 过滤的 schema 中选择一个工具或 none（含 none 最多32项，confidence >=0.65）。none 不打文本调用；无参直接沿用执行入口。必填 enum 可用第二组 choice，schema 明确 default 可直接采用；开放参数由本行显式文本预设补写，仅暴露选中的工具并拒绝换工具，无文本预设时留空进入既有 WAITING_INPUT。MCP、开放对象、复杂参数或超选项上限不交给 Jev，仅允许显式文本预设跑一次完整探针，否则失败不执行。普通文本仍一次选工具+参数。Path C 跳过探针、get_time 快速路径、确认与 origin=user_live 守卫不变；MCP relay 本单不改。原生多阶段共享30秒预算。账本 pretool_probe / pretool_probe_enum / pretool_probe_text（purpose=probe_open_fields）区分判断与补参。

---

## 桌面动作执行机制（SubAgent）

### 流程

```
1. 工具调用或意图解析触发动作
2. _is_desktop_active()：优先检查桌宠 WebSocket；未连接时检查 `data/runtime/channel_queue.json` 修改时间是否在 5 分钟内
   └─ 离线 → 直接返回失败；如果来自意图解析路径，失败信息会写入 pending_perception
3. _push_desktop_action()：WS 在线时推送 action 并等 ack；失败时降级追加到 `data/runtime/agent_actions.json`
4. 桌宠端通过 WS 或轮询 `data/runtime/agent_actions.json` 执行动作
5. 意图解析路径执行失败时最多重试 2 次，间隔 0.5s
6. 仍失败：_write_pending_perception() → 下轮注入 perception_block
```

### pending_perception 机制

失败感知文件目录：`data/runtime/pending_perception/`
- 文件名为时间戳（防止多次失败覆盖）
- 两阶段提交，消除并发竞态：
  1. `read_and_mark()`：`os.rename` 原子抢占，把文件移到 `processing/` 子目录
     并发时只有一个 task 能成功，FileNotFoundError 说明被抢走，直接跳过
  2. `confirm_delivered()`：删除 `processing/` 下的文件
  3. `cleanup_stale()`：根目录扫超24h文件；processing 目录扫 mtime 超1h的文件
- 时间前缀自动计算：`[刚刚]` / `[N秒前]` / `[N分钟前]`

