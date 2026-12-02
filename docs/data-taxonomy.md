工单 288 C4/C5：生活记录 SQLite、群聊缓存、日记 fallback 与镜像均位于角色运行目录；日记源配置保存到 diary.by_character，旧全局源不自动继承。手机生活记录队列及桌面日记目录绑定固定 char_id，切角色不改写旧批次归属。food/quote/统计数据库物理共享，但按 char_id 行隔离，管理清单只读统计当前角色；共享 Stage transcript 是明确参与者的会议证据，安装级连接、凭据、ACL 与原始传感器观测不作为跨角色学习记忆。旧资料只按显式指定归属迁移，原件保留。

工单 288 C3：现实世界书/提示词启用组合按角色保存在 active_prompt_assets.by_character；旧全局组合仅属于其 active_character，切换新角色从空组合开始。条目管理文件改到角色 authored 目录，API CRUD/import/export 支持 char_id 并在 await 前冻结。共享模块文件是安装级素材目录，只有用户为角色显式选择的模块可注入；条目文件不跨角色回退。历史共享条目可用迁移脚本 --artifact lorebook/jailbreak_entries 显式归属，默认 dry-run 并保留原件。单角色管理清单补条目文件与资产绑定。

工单 288 C2：health_state（生理期、睡眠、传感器与 HDS）按 uid+char_id 保存。设备输入缺省归属接收时的当前角色；prompt、工具和主动心率链使用本轮角色。旧同角色 profile 可导入；旧 global 健康账本只经 migrate_character_user_facts.py --artifact health_state 显式归属，默认 dry-run，不覆盖目标且保留原件。GET/PUT/DELETE /period 可传 char_id，省略时使用当前角色。共享连接、鉴权与运行日志不属于角色记忆。

工单 288 C：用户事实与第三人称称谓改为 uid+char_id；记忆读写、固化/抢救、prompt、用户/记忆管理接口均传入角色。旧 global_facts 字段只是兼容名称，不再共享内容。关系称呼与 extra_prompt 保存到角色 user_relations.yaml；平台黑名单和连接配置保持安装级。traits 使用 {traits: [...]} 中性 schema，单角色数据管理新增定义编辑和所有权清单。非默认角色不再回退到默认 traits 或 author notes；缺失时为空。历史共享事实不自动认领，离线迁移脚本显式指定 uid/char-id，默认 dry-run，保留原件且不覆盖目标。

# Data Taxonomy

`conversation_control` 在 data registry 中为 canonical / reality / per_char_user / ignore；
执行、visibility、operation_id、repair 和删除归档是私有运行数据，程序同步与 authored
迁移都不能删除或重置。恢复使用原 ID 与实体 CAS，归档不进入普通主召回。

角色删除归档经 `DataPaths.character_cleanup_archive_dir()` 取得，属私有可恢复运行数据；清理白名单经 `character_cleanup_runtime_roots()` 取得。归档不自动清空，不改写共享历史；合同见 [character-cleanup.md](character-cleanup.md)。

本文记录当前 `data/` 路径治理实现。代码真值在：

| 文件 | 职责 |
|---|---|
| `core/data_paths.py` | `DataPaths` 实现、布局开关、路径安全检查 |
| `core/sandbox.py` | `get_paths()` / `init_paths()` 单例胶水，测试沙盒前缀写入 |
| `core/data_registry.py` | 每个公开路径方法的 durability / domain / scope / git_policy 元数据 |
| `core/migration.py` | 迁移期 `for_read(new, old)` 降级读与命中观测 |

## 当前布局

`core/data_paths.py` 当前启用：

```python
_LAYOUT_CHARACTER_INNER = "v1"
_LAYOUT_REALITY = "v1"
_LAYOUT_DREAM = "v1"
```

离线备份/恢复工具需要检查显式指定的安装目录，不能依赖进程当前工作目录，也不能临时改写
全局 sandbox 单例。此类只读离线操作使用
`core.sandbox.paths_for_installation(installation)`，得到固定为 production 布局、锚定到该
安装根的 `DataPaths` 投影。运行中业务代码仍使用 `get_paths()`；不得把显式安装投影用于
绕过 test sandbox。

生产环境的实际写入根目录如下。不要根据旧设计稿中的 `data/memory/`、`data/characters/`
或 `data/dreams/` 推断当前落盘位置。

```text
data/
├── layout_version.json                  # v1 baseline + data layout schema; no user content
├── runtime/
│   ├── channel_queue.json
│   ├── mobile_queue.json
│   ├── agent_actions.json
│   ├── listening/{uid}/               # 工单 260 A：曲库/session/history/stats/受控音频
│   ├── companion/
│   │   ├── receipts/{caller_label}/
│   │   ├── sessions/{caller_label}.json
│   │   └── stats.json
│   ├── pending_perception/
│   ├── observability/api_calls-YYYY-MM-DD.jsonl  # 外部 API 调用总账，保留最近 7 天
│   ├── scheduler_user_state.json
│   ├── spend/ledger.jsonl         # Brief 57 支出账本；无 writer 的意向单读面已删
│   ├── agent_runtime/reality/     # Task Manager / work sessions / workspace versions
│   ├── relations/{char_a}__{char_b}.json
│   ├── groups/{group_id}/
│   │   ├── meta.json
│   │   ├── transcript.json
│   │   └── arbiter_trace.jsonl
│   ├── memory/{char_id}/{uid}/
│   │   ├── history.json
│   │   ├── event_log/{date}.md
│   │   ├── mid_term.json
│   │   ├── episodic.json
│   │   ├── memory_index.json
│   │   ├── profile.json
│   │   ├── identity.yaml
│   │   ├── diary_context.txt
│   │   ├── reminders.json
│   │   └── fixation_state.json
│   ├── characters/{char_id}/
│   │   ├── inner/
│   │   │   ├── mood_state.json
│   │   │   ├── activity_state.json
│   │   │   ├── activity_snapshot.json
│   │   │   ├── observations.jsonl
│   │   │   ├── author_note_state.json
│   │   │   ├── trait_state.json
│   │   │   ├── interest_state.json
│   │   │   ├── presence.json
│   │   │   └── diary/
│   │   ├── works/{interest_id}/
│   │   ├── notes/{interest_id}.md
│   │   ├── garden/{plants.json,storage.json}
│   │   ├── listening/{uid}/track_notes.sqlite3  # 工单 260 A：角色歌曲注释
│   │   ├── pet.json
│   │   └── character_growth/  # 历史遗留文件；Brief 35 已移除代码读写
│   └── dreams/{char_id}/
│       ├── tmp/
│       ├── archive/
│       ├── summaries/
│       ├── impressions/
│       ├── postcards/schedule.json
│       ├── invariants/{uid}.json
│       ├── state/{uid}/dream_state.json
│       └── settings/{uid}.json
├── runtime/dreams/_stage/{group_id}/      # Brief 100：群聊梦境（Dream Stage）
│   ├── tmp/current_dream.jsonl
│   ├── archive/{dream_id}.jsonl
│   ├── state/dream_state.json
│   ├── settings.json
│   └── arbiter_trace.jsonl
├── scheduler_cooldowns.json
├── group_context/
├── inbox/
├── cache/image_cache/
├── cache/audio_analysis/              # 工单 260 A：内容摘要+分析版本缓存；不含原始语音
├── logs/
│   ├── error.log                          # 当日活跃文件（脱敏纯文本）；UTC 日轮转为 error-YYYY-MM-DD.log，保留 14 天
│   ├── error-YYYY-MM-DD.log[.gz]          # 轮转文件 / 迁移前历史归档（同保留期，见 docs/runtime-lifecycle.md 日志台账）
│   ├── runtime_warnings-YYYY-MM-DD.jsonl  # WARNING+ 轮转；保留 14 天
│   ├── dead_letter_queue/
│   ├── fixation.jsonl
│   ├── trigger_state.jsonl
│   ├── gating_shadow.jsonl
│   └── execute_dryrun.jsonl
├── debug/llm_output/
├── diary_fallback/
├── jailbreak_entries.json
├── lorebook.yaml
├── relations.yaml
└── blacklist.yaml
```

测试模式把上述相对路径整体偏移到 `data/test_sandbox/{session_id}/`。`sandbox.init_paths()`
还会更新 `config.yaml` 的 `data_prefix`，供旧桌宠文件轮询兼容。

`layout_version.json` 是 v1 安装/数据基线标记，不是事件总线或通用 migration 框架。它只记录
`product_baseline: "v1"`、`data_layout_schema_version` 和 `first_initialized_version`，由首次成功
v1 startup 原子创建。v1+ updater 仅接受自己支持的 marker schema；缺失、无效或更高 schema
必须 fail-loud，交由备份恢复或人工迁移处理。

## 路径边界

### User-authored assets (C1)

`userdata/` 是本机私有的手写资产根目录，不属于 `data/` 的运行时状态沙盒，也不提交到 Git：

```text
userdata/
├── assets/stickers/{emotion}/
└── characters/
    ├── cards/{char_id}.{json,txt,md}
    ├── authored/{char_id}/
    │   ├── activity_pool.yaml
    │   ├── author_notes.json
    │   ├── traits.yaml
    │   ├── letter_samples/
    │   └── knowledge/
    ├── reality/{avatars,lorebooks,jailbreaks}/
    └── dream/{worlds,presets,scenarios}/
```

访问必须经 `DataPaths` 或 `AssetRegistry`。T5-C 后正式读取只使用 `userdata/` 和发行内置的
`bundled/` 公共素材，不再回读 `assets/stickers/`、`characters/`、`content/characters/`、
`defaults/` 或 `examples/`。新建角色、梦境世界及其他可写资产只写 `userdata/`。

Dream scenario 剧本的正式读写根为 `userdata/characters/dream/scenarios/{id}.yaml`。
历史 `data/dream/scenarios/{id}.yaml` 只由离线迁移/备份工具分类和保护，不能进入运行时
列表、加载、编辑或删除。迁移保留旧原件，不将父目录内其他 runtime 内容当 authored 搬走。
旧快照须显式恢复到独立目录、执行 authored 离线演练，再完整验证；流程见
[Authored Root 迁移](authored-root-migration.md#t5-c-正式-reader-切断与旧快照升级)。

安装迁移的完成与回滚日志由 `DataPaths.authored_migration_journal()` 定位到
`runtime/migrations/authored-root.json`，属于正式 inventory 保护的运行状态。CLI `status`
提供不含正文和私有路径的只读状态；日志存在本身不能替代输出哈希和完整初始化验证。

Scenario 运行时的进度审计是独立的正文无关台账：
`data/runtime/dreams/{char_id}/scenario_progress_audit.json`。它由
`DataPaths.dreams_scenario_progress_audit_path()` 定位、原子写入并限制为最近 200 条；只读运维投影
可返回安全的 dream/stage ID、E/B ID、计数、固定 reason 和转场状态，不返回用户输入、角色回复、
Prompt、剧本正文、exit_sign 原文或 private truth。Scenario 审计写失败不应阻断梦境 pipeline。

Brief 175 的语义校准沿用同一份正文无关审计台账：记录 `scenario_reconcile` 的 Dream/turn
安全 ID、触发原因、`stay|advance_next|uncertain` 决定、CAS 是否应用、状态是否过期、
effective preset/source、耗时和固定错误类别；不记录校准输入、可见回复、完整剧本、私密真相、
Prompt、API key、base URL 或模型自由文本。校准任务只在进程生命周期内存在，退出时由主循环
统一取消；写审计失败 fail-open。

`bundled/` 是随发行替换的只读公共资产根：`characters/default/` 放默认卡和配套静态资产，`seeds/reality/` 与 `seeds/dream/worlds/_default/` 放播种源，`templates/` 放角色卡与明信片模板，`examples/` 放格式示例。它不属于用户 authored 内容，也不属于 `data/` 运行时状态。

### Reality memory

现实记忆主干统一写入 `get_paths().user_memory_root(uid, char_id)`：

| 文件 | 当前用途 |
|---|---|
| `history.json` | 层 9 短期历史 |
| `event_log/{date}.md` | 层 6b 事件搜索 |
| `mid_term.json` | 12 小时中期摘要 |
| `episodic.json` / `memory_index.json` | 层 6c / 9.5 情景记忆与索引 |
| `profile.json` | 层 5 画像与低频传感数据 |
| `identity.yaml` | 层 6a 稳定行为模式 |
| `diary_context.txt` | 层 6d 用户近期日记上下文 |
| `reminders.json` | 待办备忘 leftover 档案（256 E：live 权威是 Runtime `agent_runtime_schedule_state`；本文件仅迁移源/回滚档案） |
| `fixation_state.json` | 固化 pipeline 状态 |
| `memory_dossiers.sqlite3` | Brief 258 可重建的主题 dossier、证据成员、revision、操作回执与维护 checkpoint（derived；Reality per-char-user） |
| `memory_invalidations.jsonl` | S4b 删除级联失效台账（只记 ID/计数与回滚旧值；Reality per-char-user） |

`DataPaths.history()`、`mid_term()`、`profiles()` 等分类型 accessor 仍保留给少量兼容调用方；
新增 per-user 读写优先使用 `user_memory_root()`。

### Character inner

角色内部状态统一落在 `data/runtime/characters/{char_id}/`。其中 `inner/`、`garden/` 和
`pet.json` 都按角色隔离。`character_growth/` 是 Brief 35 移除模块留下的历史数据：不再有
代码读写，不应作为当前状态或新增路径使用。`activity_pool()`、`yexuan_traits()`、
`author_notes_pool()` 属于 authored 静态内容，优先读
`userdata/characters/authored/{char_id}/`，仅为未迁移的旧安装回退旧位置。

`interest_state.json`、`works/{interest_id}/` 与 `notes/{interest_id}.md` 是当前成长系统的
角色级 canonical 真值；物理位置虽在 `runtime/` 树下，仍不可按临时缓存清理。

### 角色私有意图（311）

`runtime/self_meta/<char>/<owner>/intentions.json` 是 Reality 侧结构化意图的私有权威。通过 `character_intentions()` 定位，使用现有范围锁和原子写。只供已启用的 Autonomy 工具与有界提示层消费，self 文件工具不能读取或改写。状态有 revision，保存最多 32 条活动项和 200 条已结束历史，历史保留最多 30 天。无法证明副作用结果的记录继续占用活动额度。观测只显示数量、状态、时间及阻断码。

### Listening / music (ticket 260 A freeze)

共同听歌账本按 owner 落在 `data/runtime/listening/{uid}/`；角色注释按 char 隔离。
D 已写入 SQLite/JSON 账本：曲库、session、history、stats、受控 blob 与 per-char 注释。
语音临时音频不进这些目录。

| accessor | 当前用途 | durability / domain / scope |
|---|---|---|
| `listening_root` | owner 听歌根 | canonical · reality · per_user |
| `music_library_db` | track 目录；同名不合并 | canonical · reality · per_user |
| `listening_session` | 当前宿主 session 快照；重启须重查宿主 | runtime · reality · per_user |
| `listening_history_db` | occurrence 账本，计数权威 | canonical · reality · per_user |
| `listening_stats_db` | 从 history 重建的计数 | derived · reality · per_user |
| `music_audio_blob_dir` | 用户提供的受控音频；非通用路径代理 | canonical · reality · per_user |
| `character_track_notes` | 角色主观歌曲注释 | canonical · character_inner · per_char_user |
| `audio_analysis_cache_dir` | 内容摘要 + 分析版本缓存 | derived · shared · global |

分析缓存 30 天 / 512 MiB；history 保留最近 2000 条 occurrence。原始语音不持久保存。
完整 schema 与计数口径见 [audio-perception.md](audio-perception.md)「工单 260 A / D」。

### Dream

Dream domain 独立落在 `data/runtime/dreams/{char_id}/`，不进入 reality memory 树。
现实侧只允许专用 loader 读取 `summaries/` 和 `impressions/` 生成低权回流层；
`tmp/`、`archive/`、`state/`、`settings/` 均不是现实记忆源。
`postcards/schedule.json` 保存冻结信件及投递状态，`invariants/{uid}.json` 保存跨世界观察；
两者均为 canonical，不应随临时梦目录清理。

**群聊梦境（Dream Stage，Brief 100）** 是完全独立的一棵树：
`data/runtime/dreams/_stage/{group_id}/`，物理上与 `stage_group_dir()`
（`data/runtime/groups/{group_id}/`，reality Stage 真值）刻意分离——`GET /group/list`
的 `*/meta.json` glob 永远扫不到这里，理由同 `private_exchange_dir()`。v1 零回流：
`tmp/current_dream.jsonl`（共享梦内 transcript，speaker 前缀）、`archive/`（硬退归档，仅供复盘）、
`state/dream_state.json`（`char_tension: {char_id: float}` + `per_char_snapshots` + 共享
`body_state`，schema 见 `docs/stage.md` §六）、`settings.json`（`per_char.jailbreak_presets`
回退链）、`arbiter_trace.jsonl` 均不进入任何现实 loader。

### Shared runtime and forensic

- IPC / 临时队列：`data/runtime/*.json`
- 调度器冷却真值：`data/scheduler_cooldowns.json`
- 调度器用户级运行态：`data/runtime/scheduler_user_state.json`
- Stage 真值与观测：`data/runtime/groups/{group_id}/{meta.json,transcript.json,arbiter_trace.jsonl}`
- 跨 Stage 的角色关系：`data/runtime/relations/{char_a}__{char_b}.json`
- 外部 API 调用总账：`data/runtime/observability/api_calls-YYYY-MM-DD.jsonl`（只记调用元数据，
  fail-open，最近 7 天；只读查询见 `GET /observability/api-calls`）
- 支出账本：`data/runtime/spend/ledger.jsonl`，`GET /spend/ledger` / `GET /spend/budget` / `POST /spend/check`（admin）。预留 `GET /spend/mandates` 读面已删；confirm/reject writer、购买执行器和商家 adapter 仍不存在（Brief 63/64/226）。历史 `mandates.jsonl` 若存在不由代码清掉。
- Agent Runtime Reality 根：`data/runtime/agent_runtime/reality/`（tasks / work_sessions / workspace_versions / browser_profiles / schedules）
- 持续桌面工作暂停检查点保存在该主人与角色的 Task Manager 记录内，有效期 24 小时。它包含主人委托、改令、追问、回执引用及去重元数据，仅经原任务控制恢复。普通任务回执和观测接口不暴露检查点正文。截图、UIA 文本和视觉模型观察描述仅供在途核验。
- dossier 整合运行态：`data/runtime/memory_consolidation_state.json`（global runtime；仅预算、退避和调度元数据，可重建且无记忆正文）
- 角色提醒权威（256 H）：`data/runtime/agent_runtime/reality/schedules/{uid}/{char_id}.json`，accessor `agent_runtime_schedule_state`；legacy 归属与迁移报告保留供 90 天备份回滚审计，live reader/writer 已删除
- 旧共享 toy 目录（256 H）：`very_formal_project_dir()` 仅供离线迁移/回滚；live 读写走 character_self，冷却走 character_self_meta。生产源在备份与恢复校验后清理，备份保留 90 天
- 角色 self 空间（256 D current）：`data/runtime/self/{char_id}/{uid}/` 用户内容与
  `data/runtime/self_meta/{char_id}/{uid}/` 系统 revision/trash/audit 分库；
  accessor `character_self_root` / `character_self_meta_root` / `character_self_audit`；
  `data/runtime/self_db/{char_id}/{uid}/self.db` 为角色自建结构化资料库（T2，accessor `character_self_db`，唯一副本、须备份，位于 self 根之外）；
  `self/AGENT.md` 为角色自写工作习惯；见 [character-files-and-agent-autonomy.md](character-files-and-agent-autonomy.md)
- forensic 日志与 DLQ：`data/logs/`
- 上传文件与视觉缓存：`data/inbox/`、`data/cache/image_cache/`

## 迁移兼容

`core/migration.py` 仍保留 `for_read(new, old)`：新路径缺失、为空或无法解析时回退旧路径，
并记录命中次数和最近命中样本。当前仍可见的兼容读包括：

- `event_log` 单日读取、近 30 天 union、scheduler 今日发言检查、last-mentioned 搜索、
  storyline weekly 与称呼 suggester：canonical 桶始终按 owner+char 隔离；uid-only
  `data/event_log/{uid}/` 仅该 owner 冻结的历史默认角色可并入。freeze 记录在
  `data/runtime/memory/global/{uid}/legacy_event_log_owner.json`，首次兼容读时写入，
  不随 `character.default` 或 active 角色改认领。旧日志不删除、不自动分配 ownership。
- `dream_settings` 的 canonical 桶是 `data/runtime/dreams/{char_id}/settings/{uid}.json`
  （per-character）。旧 `data/dreams/settings/{uid}.json` 仅该 owner 冻结的历史默认角色
  可并入；freeze 记录在
  `data/runtime/dreams/global/{uid}/legacy_dream_settings_owner.json`，首次兼容读时写入，
  不随 `character.default` 或 active 角色改认领。旧文件不删除、不复制到其他角色树。

authored 静态内容另有 new-primary / old-fallback，但由 accessor 自己判断文件存在性，不走
`for_read()`。其余 reality memory loader 已直接读取 `user_memory_root()` 下的新路径。

因此不能把旧目录删除当作默认安全动作。清理前先确认 fallback 观测归零，并检查
`tests/test_fallback_obs.py`、`tests/test_s56_layout_roundtrip.py`、
`tests/test_event_log_union.py`、`tests/test_event_log_legacy_ownership.py`。
event_log 的 uid-only 兼容读已不再使用无资格 `for_read()`；非历史默认角色即使
canonical 桶为空，也不得读到旧树。

## Never Prompt Load

以下路径默认不应直接进入现实 prompt/retrieve：

| 路径 | 说明 |
|---|---|
| `data/logs/` | forensic 日志和 DLQ |
| `data/debug/` | 异常样本 |
| `data/runtime/channel_queue.json` 等 | IPC 队列 |
| `data/runtime/dreams/{char_id}/tmp/` | 活跃梦境原文 |
| `data/runtime/dreams/{char_id}/archive/` | 梦境归档原文 |
| `data/runtime/dreams/{char_id}/state/` | 梦境状态机 |
| `data/runtime/dreams/{char_id}/settings/` | 用户梦境偏好 |
| `data/runtime/dreams/_stage/{group_id}/` | 群聊梦境（Dream Stage）整棵树，Brief 100 |
| `data/inbox/` | 上传原始文件 |
| `data/cache/image_cache/` | 图片描述缓存 |
| `data/runtime/self_meta/` | self 的 revision/trash/audit；用户内容在 `self/` 经工具读取，meta 不进 prompt |

注意：`core/tools/diary_reader.py` 会对配置的日记根目录按文件名递归查找。不要把日记根目录
指向整个 `data/`，否则同名 `YYYY-MM-DD.md` 可能被误读。

## 新增路径规范

1. 在 `core/data_paths.py` 增加 accessor，所有运行态 `data/` 路径都从 `get_paths()` 获取。

2. 在 `core/data_registry.py::REGISTRY` 登记治理元数据；`tests/test_data_registry.py` 会自检。
3. 明确 test sandbox 偏移、旧路径兼容和清理策略。
4. 属于 retention 的路径同步登记 `RETENTION_POLICY`，并接入 `scheduler._check_log_maintenance()`。

### Test data isolation

- `mode=test` writes under `data/test_sandbox/{session_id}/`; `run_test.py` uses a distinct `manual_*` session and pytest includes the xdist worker in its session marker.
- Production `DataPaths` rejects high-confidence test UID/session markers before resolving user-scoped runtime paths.
- `python scripts/audit_test_data_root.py --json` is read-only by default. `--archive-known` moves only classified test UID directories to `data/_archive/test_data/`; unknown directories are never removed.
- Admin `/status` exposes `data_mode`, `test_session_id`, and quarantined test UIDs. Normal `/users/` enumeration filters those test UIDs.
5. 更新本文和对应专题文档。

## Dream replay and exit observability (Brief 164)

| Root | Contents | Reality prompt/memory load | Reader |
|---|---|---|---|
| `data/runtime/dreams/{char_id}/archive/` | closed solo Dream JSONL | never | authorized `GET /dream/archive*` and user replay UI only |
| `data/runtime/dreams/{char_id}/tmp/` | active Dream log | never | Dream pipeline only |
| `data/runtime/dreams/{char_id}/summaries/` | scene-stripped afterglow summary metadata | never | exit wiring, postcard and safe operations metadata |
| `data/runtime/dreams/{char_id}/postcards/` | postcard schedule and frozen letter | never | postcard sender and management-only safe status |
| `data/runtime/dreams/{char_id}/exit_lifecycle.json` | text-free exit delivery lifecycle | never | scheduler/autonomy writer and `GET /dream/operations` |

Archive is an explicit user-facing read exception for replay; it is not a
memory source and must not be copied into episodic, mid-term, identity, mood,
hidden state, or ordinary prompt layers. Operations projections omit postcard
letter text, Dream turns, prompts, SMTP configuration, and local filesystem
paths.

## Owner diary mirror (Brief 171)

The private server mirror is runtime integration state, not authored
`userdata`:

```
data/runtime/characters/{char_id}/diary_mirror/{owner}/
├── manifest.json
├── status.json
└── entries/YYYY-MM-DD.md
```

Only bounded dated Markdown entries are accepted through the `diary.sync`
scope. Manifest revisions and hashes make retries idempotent; older revisions
are ignored and same-date conflicts are reported. Deletes create tombstones in
the manifest and do not physically delete the previous mirror file. In
`remote_server`, `core/tools/diary_reader.py` reads this mirror exclusively;
when it has never received an entry, `has_any_diary_entry()` stays false so a
missing-yesterday reminder is not synthesized from an empty mirror.

The mirror is not a general vault browser and is never copied into tracked
authored assets. It is consumed only through the existing diary tool framing
and source-isolation rules.

## RPG Dream Session (Briefs 219-220)

`data/runtime/dreams/{char_id}/rpg/{uid}/{dream_id}/session.json` is canonical
Dream-domain per-character/per-user state and is gitignored. Brief 220 derives
`events.jsonl`, `dice.jsonl`, `receipts.json`, `kernel_stats.json`, and `snapshot.json` beside that
registered session path; it does not introduce an independent DataPaths root.
The append-only event/dice ledgers are authoritative evidence, `receipts.json`
and `kernel_stats.json` are recovery/observability metadata, and `snapshot.json` is replaceable derived cache. They
are backend-only runtime data, never authored assets or Reality memory.

## Authored asset management (Brief 158)

`userdata/` remains the only writer target for private voice assets and
backend-managed model packages. `DataPaths.user_character_voice_dir()`,
`user_live2d_root()` and `user_model3d_root()` are registered in
`core/data_registry.py`. The admin asset service returns logical IDs and source
metadata only; it never returns local absolute paths. Legacy voice/sticker
directories are read-only fallbacks.

Live2D and 3D uploads are deliberately reported as `partial`/backend-only until
the desktop repository exposes an authenticated list/download or install
contract. An upload is not evidence that the desktop renderer can load it.

## Character knowledge library (Brief 228)

280：索引新增结构位置、overview（自动分块概要/覆盖/状态）及 reading（正文已提供区间），都是当前 uid/char 的资料派生物，不是事实记忆。全文读取进度不等于理解；概要失败保留 pending/partial。复用同桶和只读观测，详见 [document-reading.md](document-reading.md)。

`data/runtime/character_library/{char_id}/{uid}/` is a private, gitignored
Reality-scoped bucket containing `index.json`, `stats.json`, and optional
`blobs/{document_id}` files. The index stores bounded derived text and metadata;
raw bytes are retained only when `character_document_library.retain_raw_uploads`
is explicitly enabled. Deleted records remain as tombstones and this bucket is
not a prompt layer or a memory-consolidation source.

## Brief 256 Agent-task private payloads

`data/runtime/agent_runtime/agent_tasks/{char_id}/{uid}/` stores bounded private
worker payloads for at most 30 days. Goals, input excerpts, plans, and result text
remain here and do not enter Task Manager receipts, observability, action traces,
or memory. Public projections contain only task IDs, lifecycle metadata, relative
artifact references, digests, verification status, limits, and grant revisions.
