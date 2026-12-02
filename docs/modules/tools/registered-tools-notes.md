<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/tools.md` 第 1122–1312 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/tools.md`。类别：现行真相（tools 模块包） -->

## 工单 303 Gmail 工具

gmail_list_messages、gmail_search_messages、gmail_read_message、gmail_list_labels 为读取工具。gmail_send_message、gmail_reply_message 有外部写入效果。仅已授权 owner/char 的私聊结构化 Tool Loop 和自主执行可用，类别为 gmail。邮件内容只进当轮不可信工具消息，Gmail 结果不进入工具固定、动作回流或自主快照。投递结果未知时保留去重记录。详见 [Gmail OAuth](gmail-oauth.md)。

## 工单 260 F：听歌工具已注册

`get_listening_state` / `get_listening_queue` / `get_listening_history` /
`get_track_note` / `write_track_note` / `choose_next_track` 已进入 `_TOOL_REGISTRY`，
实现位于 `core/listening_tools.py`。总闸是 `audio_music.music_control`（默认关）；关闭时
不进 schema，也不能执行。uid/char 由 dispatcher 冻结，模型 JSON 里的
`user_id`/`uid`/`char_id`/`owner` 记 `grant_principal_mismatch`。写注释和选下一首是
sandboxed info 写工具；选歌只改已启用会话的队列，不在没有会话时启动声音，
`started_sound` 恒为 false。工具结果是不可信摘要，不得再包装成 `perceive_event`。
真实播放事件经 `commit_host_event` 先记账，再由 `core/music_playback_stimulus.py`
按 `music_autonomy` 入队 `source=music_playback`。现有 `desktop_play_pause` 与
`play_song` 仍是独立桌面动作，本轮不删。合同见 [audio-perception.md](audio-perception.md)。

## 当前未注册的旧网易云 wrapper

当前 `core/tool_dispatcher.py` 中未发现 `_desktop_launch_netease_wrapper` / `_desktop_play_netease_wrapper` 这类旧 wrapper。
网易云播放只保留 `play_song`：搜索歌曲 ID 后推送 `{"type": "play_netease", "song_id": ...}`。

## Brief 237 Agent Runtime 接入

Agent Runtime 是同一角色的 durable / specialized 副链运行时，不是聊天角色必须委托的第二个
Agent。能力是否允许在 foreground 主链主动使用，由 origin / permission / confirmation /
deployment 闸门决定，而不是由「是否走 Work Session」决定。

`list/get/add/update/cancel/restore_reminder` 已统一进入 scheduler capability/Task Manager；
runtime 写入失败不会静默回落到 legacy reminder 文件。workspace/process/browser 工具的 task receipt 仍由 Reality Task Manager
统一持有，visible delivery 必须经过新的 Reality ingress/turn，不能在后台调用 `capture_turn()`。
Workspace mutating tools currently have no canonical `turn_id` on `execute_structured()`; their causation is
`tool_request` plus the request fingerprint, never a hash labeled `reality_turn`.

## Brief 258 memory dossier tools

The owner Path C tool surface includes six Reality-scoped tools:
`search_memory_dossiers`, `read_memory_dossier`, `search_dossier_events`,
`update_memory_dossier`, `request_memory_consolidation`, and
`get_memory_consolidation_status`. They have registry `examples` and `keywords`
and therefore participate in function-calling discovery and the declarative
probe. The server supplies `uid + char_id`; model arguments cannot override the
principal. Group execution is rejected. Updates accept only the structured
dossier operation schema with CAS and an idempotent operation ID. Full-history
work returns a Task Manager reference instead of blocking the chat turn.

The tools are available only in an owner Reality turn and always use the
server-frozen scope. Automatic maintenance is a separate default-off Work
Session capability; it cannot send conversation messages or acquire workspace,
process, browser, or evidence-write authority. Admin inspection and control use
REST scopes rather than model tools.

## Brief 238 Browser worker

Brief 239 binds each task to a normalized `http/https` URL (fragment removed, query retained),
operation, typed bounded parameters, Reality principal, and Workspace path digest. Only a
`browser-request.v1` fingerprint and safe digest/length summary are persisted. Any URL, operation,
selector, value, path, confirmation, or parameter-shape substitution is rejected before claim with
`task_request_mismatch`; confirmation is a one-shot transition. Receipts and observability omit raw
queries, paths, profiles, cookies, headers, credentials, and page payloads.

`browser_automation` is a default-off, Reality-only capability. It accepts only explicit
`http/https` domains and bounded operations, runs through a per-task isolated browser profile,
and returns redacted bounded projections. Operations execute directly under character tool permissions;
unknown browser outcomes become `outcome_unknown` and are never replayed. File transfer is
delegated to Workspace, and the optional Playwright adapter is local-config opt-in.

# Memory Event source boundary (Brief 214)

Owner/Path C event-read tools retain their existing origin and scope gates.
Their default queries exclude `web`, `dream_echo`, `coplay`, and conservative
`legacy_unknown` evidence. Explicit source selection remains an authenticated
admin-only forensic capability; role tools cannot request isolated sources.
The repair adds no tool, desktop/mobile protocol, or prompt injection path.

## Brief 228 character knowledge recall

2026-09-13 补充：图片支持已有描述/vision/OCR 三种回读；文档支持摘录、正文及关键词上下文。
范围与限制见 [上传资料接续](media-continuity-2026-09-13.md)。

`search_documents`, `read_document`, and `search_character_notes` are explicit,
bounded, frozen-`uid + char_id` recall tools. They do not inject results into the
prompt by default and do not write short-term, event-log, episodic, identity, or
storyline memory. Upload ingestion stores bounded derived text; raw bytes require
the explicit `character_document_library.retain_raw_uploads` flag. The admin-only
`GET /observability/character-library` route exposes aggregate counts and failures
without content or filesystem paths. `search_character_notes` also includes
only toybox mirror records from the same `uid + char_id` bucket; `read_diary`
and `search_diary` use the active character diary path. All are bounded reads.
`backfill_diary` writes the same character diary path through the authored_diary
Work Session; it never overwrites an existing file and does not invent a day
with no records.

## 小红书分享工具（2026-09-11）

`current`：read_xiaohongshu 为默认关闭的 info 工具，管理面工具页通过
GET/PUT `/settings/xiaohongshu` 配置读取服务与数量上限；开关共用
`tools.read_xiaohongshu.enabled`。返回正文摘录、有限图片识别及评论样本。
可选 `local_service=true` 由后端在启动时托管本地安装、服务检查与退出回收；安装和扫码入口为 admin-only
POST `/settings/xiaohongshu/install`、`/settings/xiaohongshu/login/{qrcode|status}`，运行投影随 GET 返回。
QQ/desktop/mobile 共用既有探针/工具循环、暴露白名单和 origin 闸门，无新客户端协议。
元数据观测复用 `/observability/api-calls?caller=read_xiaohongshu`；remote_status
明确为 not_checked，配置就绪不代表站点登录或连接健康。详见 docs/modules/integrations/xiaohongshu-reader.md。
`observe`：跨平台首次安装、真实浏览器与原生聊天入口仍需各环境实测；未安装时管理面显示固定原因和 Go/GitHub 前置条件。
真实帖子与真机效果、评论完整性不作完成承诺；评论始终标记样本，图片失败明确降级。
`roadmap`：视频转录、完整评论遍历不在本次范围；无跨仓原生客户端代码修改。

## Tool display receipts (2026-09-12, partial)
Owner reality execute_structured emits tool_activity with event_id, chain_id, char_id,
source=reality, origin=chat|autonomy, tool_name, status and ts. No tool args/results, ack,
TTS, turn_sink delivery or proactive budget effects. Existing dispatcher gates remain authoritative.
Terminal display_activity metadata reuses the bounded 30-row action_trace store; existing
/observability/tool-traces reads it. /chat-log/dates and /chat-log/{date} expose recent receipts
under memory.read, replacing a matching action_trace echo by event_id. Older echoes are narration.
Desktop defaults chat.toolActivityVisible=true; the switch is display-only. Backend action_trace
settings continue to control persistence. No mobile poll/ack/relay contract changes.
Validation: 57 backend regressions, 7 client regressions, build and Edge IPC fixture passed.
open: native Tauri/restarted backend integration after the 2026-09-21 observer
rebinding (chat/QQ attach `push_tool_status` at emit time; autonomy NOW overlay
now forwards when desktop WS is connected). roadmap: mobile tool chain UI and full unbounded
historical tool receipts. Client evidence: docs/tool-activity-2026-09-12.md in the desktop repository.

## Brief 256 F: executable Agent tasks

`start_agent_task`, `get_agent_task`, and `cancel_agent_task` are Reality-scoped
`info` tools for the same character's bounded background work session. Start is
asynchronous and returns a Task Manager ID immediately. The server freezes the
owner/character principal and resolves only a configured workspace ID; model
arguments cannot select a path root, principal, shell, manifest, or confirmation
ticket. Coding actions are limited to manifest-granted text read/create/update and
the existing no-shell process runner. Every step rechecks cancellation, time/step
budgets, and manifest revision. Autonomy additionally requires its explicit
allowlist and character capability. Private goal/input/model/output payloads expire
after 30 days and never enter task receipts, memory, or action-trace results.
The worker performs one routed model call; `max_tokens` is the available cost bound
because model presets do not currently declare currency pricing metadata.

Ticket G adds one capability-aware autonomy hint derived from the current schema:
backend/external read, scoped self organization, and authorized Agent-task start
are described only when those tools are present. It does not prescribe a daily
ledger or fixed directory layout. Chat Path C still requires a function-calling
preset; incompatible presets keep the established non-tool fallback. A missing or
expired workspace grant returns `waiting_approval` and performs no operation until
an administrator updates the server-owned manifest.


## 按需截图三端接入（2026-09-12，partial）

视频电话摄像头另有 `observe_video_call_camera`（工单 265）：仅活跃本机视频电话可用，借鉴屏幕按需工具的单次新帧请求、TTL 与撤销检查，但使用独立的 `video_call_tool` 图像路由（管理面「Routing · 图像用途」中的「视频电话 · 按需查看摄像头」）。该路由未显式配置时沿用周期观察的 `video_call` 路由；显式留空则只关掉按需查看，周期观察不受影响。两条路由同样只允许本机 loopback HTTP + Chat Completions 的视觉连接。结果只作为不可信观察事实；摄像头关闭或没有有效路由时不返回旧画面。`observe_user_screen` 的设备、授权与识别路由均不变。

工单 266：`invite_video_call` 是角色范围受 `tools.invite_video_call.allowed_char_ids` 控制的主人私聊工具，也可由已启用的 autonomy 工具 allowlist 调用。它向已连接桌面端送一次来电并等待最多 10 秒，返回 `accepted`、`declined`、`unanswered`、`disconnected` 或不可用状态。它不替主人接通、不打开摄像头或麦克风。主人在已接通页面挂断后，仅产生一次 `video_call_hangup` 主动候选；是否再行动或发言仍由原有闸门决定。
若模型把明确的发起视频通话请求误选为 `phone_control_start`，调度器先按 `invite_video_call` 的权限与可用性重新校验并转到桌面来电，不派发手机任务，也不触发手机自动化确认。普通手机自动化也直接按角色权限执行。

详见仓库 `docs/modules/companion/screen-observation-2026-09-12.md`。后端 `observe_user_screen` 通过独立 HTTP poll/result 请求活跃电脑或手机的新截图，UUID/凭据绑定、20 秒 TTL、30 秒设备新鲜度和本地授权均参与门控；图像只在内存中处理。

管理面提供全局开关、effective state 与 `/perception/screen/status` 无正文观测；电脑视觉观察页、手机系统配置页各有独立本地授权，默认关闭。全局开启时自主工具继承启用，显式工具禁用优先；角色消息继续走原通知/免打扰链路。桌面 IPC 新增可选 onDemandEnabled；手机使用专用 screen_observation 通道与无障碍 worker，不改 mobile poll/ack/relay。

2026-09-28 提示词投影调整：`observe_user_screen` 成功返回体只有 `status`、`device` 和中文 `观察` 一句，不再带 `scene`/`activity`/`caption`/`confidence` 工程字段，也不再带英文 `instruction`（不可信数据告知仍在工具描述和自主系统提示里各有一处）。VLM caption 上限由 30 字放宽到 120 字、过长改为截断而非整条判废，`temperature` 0 → 0.2 并加 `max_tokens`，避免 confidence 恒为 0。`context_continuity` 对该工具按自然语言投影，不再把 JSON 原样写进提示词。隐私闸门（敏感判定、TTL、授权、内存内处理）不变；无跨端契约变化，桌面与手机的 poll/result 字段未动。

实现及构建/定向测试通过，真实双设备、锁屏、OEM 后台及 VLM/消息联合验收保持 open。管理面既有国际化测试 3 项失败保持 open，详见施工记录，不能将静态检查作为真实设备验收。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

### Brief 253.5：低存在感喝酒

`drink_with_user(action=sip|toast|pour|refuse, drink?)` 属于 info，仅 Path C 当前 owner 私聊明确提起喝酒时可见；Path A 不探测。角色卡 `presence_ext.drinking: "no"` 拒绝，强度过高拒绝续杯。per-char runtime/drinking 状态仅虚构体感 0–3，每小时衰减 1，不是生理 BAC，不写长期记忆；不存酒名。

小红书续读工具已接入同一控制面，具体统计、缓存、限额及远端分页边界见 [续读合同](xiaohongshu-continuation.md)。


## 工单284当前合同

Reality 活动对话由同一 owner/char 的 canonical turn sink 落盘，使用原有脱敏、来源与回合去重。阅读、棋局和 Minecraft 保留独立交互界面；回复只由调用窗口消费，不进行全局主聊天伪流转播。结构化棋步、页面正文、文件和工具回执不批量转换成聊天消息。Dream 隔离不变。

活动请求可携带 request_id，重试须复用同一值；返回 turn_id、msg_id、request_id、source_ref。配置 owner 是服务端身份，客户端不能用 uid 切换用户。新状态使用 revision 比较写入，旧快照拒绝覆盖；state_events 保留实际状态变化。活动对话的 canonical event 携带 activity_record 引用，派生记忆可通过源 event 回到完整分页记录。旧局部 transcript 可原地查询，不自动导入历史或增加指标。

GET /activity/records（state.read）默认仅列来源元数据；指定 source_ref 才读取原文。query_activity_records 使用 dispatcher 身份；未指定引用时关键词/时间查询跨当前身份的活动原文。概要是 revision 绑定的分段摘录，标注 coverage/pending，回复发送后构建；失败保留原文，后续对话或关闭重试。canonical 撤回也遮蔽已关联的局部召回，并使旧概要失效。

表达状态 has_signal=false 表示无短时信号，区别于明确 neutral。来源 turn/source_at/version/expires_at 可观测，最多30分钟且只读不续期；旧固定 mood 不转成新余韵。prompt 的 expression_afterglow 是可裁剪层，prompt_eligible 表示资格，实际注入以 prompt 观测为准。没有新增模型情绪检测、随机活动或成长等级控制开关。

## 301 Windows Computer Use 工具

`computer_use_start(goal)`、`computer_use_status(task_id?)`、`computer_use_cancel(task_id?)` 走主人现实私聊，属于 `desktop` 类别并继承角色工具权限。普通探针使用注册描述和例句选择工具，工具循环在既有暴露过滤后直接提供定义。开启后端功能和本机授权后才能开始任务。排队只代表接受请求，验证结果由任务状态提供。工具参数中的任务内容不写入动作痕迹。未取得本机授权时返回 `no_desktop_authorization`。

303 持续桌面任务使用 `agent_session_start(goal)`，和单个桌面子任务共用同一权限边界。主人可用 `agent_session_status(session_id?)` 查询，或用 `agent_session_control(action, session_id?, instruction?)` 改令、暂停、恢复及取消。用户回答会话追问时使用 `steer` 传入最新指令。只有 `completed` 表示上层已根据子任务证据判定完成。

## 角色形象参考图

管理面「多模态管理 → 图像生成 → 角色可用生图连接」可按角色导入、预览和移除参考图。也可在私聊发送角色设定图。角色根据对话判断是否调用固定工具，无需特定措辞。工具只接受本轮附件，固定后的图片独立保存。

生成自己的形象时，角色应设置 `generate_image.use_character_reference=true`。默认不使用固定图；勾选后若图不存在或连接不支持参考图，调用会失败，不退回文生图。固定图与单次参考图互斥。
