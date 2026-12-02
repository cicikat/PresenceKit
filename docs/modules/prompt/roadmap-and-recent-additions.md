<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/prompt-layers.md` 第 1018–1084 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/prompt-layers.md`。类别：现行真相（prompt 模块包） -->

## 待评估：Prompt 层配置化 + 面板调参（Phase 2）

**现状**：层顺序、`_drop_priority`、裁剪阈值（15k/20k/18k）均硬编码于 `core/prompt_builder.py`。

**Phase 2 方向**：引入 `prompt_layers` 配置块（`config.yaml`），每层支持 `enabled`/`order`/`drop_priority`/`budget` 可配，再配套管理面板编辑器。

**为什么压后**：改的是每轮生成热路径，改错直接影响所有对话输出；且在 Phase 1 检视器（`GET /observe/prompt-layers/{uid}`）上线前无法判断哪层确实需要调。**先用 round4 检视器观察真实数据 1-2 周，再决定是否值得承担热路径风险。** 届时单开工单，且必须带 `python tests/run_eval.py` 回归。

工单 253.4：owner 私聊 Path C 的 11.5_file_path_hints 提供有界路径候选，不自动读取、不改变授权。256 B 之后：相对路径仍以 allow_roots 为发现提示，绝对普通外部文件不再因跨根拒绝；同名歧义仍 `path_not_found`；NUL 文本按二进制拒绝。管理面工具页继续显示 file_access enabled/configured/effective；`remote_server` 保留 fs schema 以读本进程 backend，外部本机路径路径级拒绝。无新客户端设置或协议。

Brief 253.5：`1.6_drinking` 是自然衰减的虚构角色体感软层，零网络调用；可选停顿/重复，不要求表演，不改变用户事实。

Brief 253.6：`3.8_audio_impression` 只随本轮已转写音频或有效一次性凭据注入。语调枚举来自 STT 可选旁路字段，缺失为 unclear；提示明确是不确定印象，不写入用户人格事实。纯文字不注入，详见 [audio-perception.md](audio-perception.md)。

工单 260 C：`audio_music.speech_analysis` 开启且本轮有服务端声学摘要时，同一层注入少量
可读特征 + 保守印象；完整 pitch 曲线不进 prompt。供应商 tone 只作 optional hint，不能
覆盖声学失败。开关关闭时仍只注入 253.6 tone。

Brief 256 G：主动链既有 `autonomy_policy` 层会根据本轮实际工具 schema
说明可选的 backend/external 读取、self 整理和已授权 Agent task。缺失的
能力不进入提示；提示明确这些能力按具体理由使用，不要求日更账本或固定业务目录。
没有新增 Reality prompt 层，因此不触发 tag eval；`6i_self_agent_md` 的顺序、
裁剪和下一轮生效语义不变。
## Brief 258 topic dossier layer

`6b_memory_dossiers` is a bounded Reality layer containing at most three current
topic understandings, their coverage, any matching unreviewed evidence after the
stored ingest watermark, and detail IDs. It is capped at 1200 characters, has
`_drop_priority=65`, and can be disabled through the ordinary ablation control.
When present, suppression of legacy recall follows `memory_dossiers.suppression`:
`global` (default) omits `6b_event_search`, `6c_episodic` and `6c_episodic_fallback`
prose entirely for the turn; `overlap` only drops episodic items whose
`source_event_ids` intersect the event ids cited by the injected dossiers (event_search
falls back to whole suppression while its hits carry no event id, flagged
`suppression_fallback`). `memory_dossiers.prompt_injection=false` disables both the layer
and the suppression. Legacy retrievals remain diagnostic traces
(`recall_trace.dossier_suppression`) and the fallback for topics no dossier owns.

## StatePacket 影子模式

`core/state_composer.py` 在 `build_prompt()` 之后（`prompt_capture` 之后）为每轮生成
content-free 清单，独立写入 `state_packet/{date}.jsonl`（与 `recall_trace/` 同级；
recall_trace 在 `fetch_context()` 内先于 build 写入，故不回写该条记录）。开关
`state_composer.shadow`，默认关，不改变任何 prompt 输出。层的归属登记表见
`core/memory/authority.py`（`KNOWN_LAYERS` 全覆盖由测试守卫）。

| authority | 含义 | 典型层 |
|---|---|---|
| canonical_evidence | 事件账本 | （暂无直接注入层） |
| topic_authority | 主题 dossier | 6b_memory_dossiers |
| identity_authority | user_identity | 6a_user_identity |
| user_stated_fact | 用户明说的事实 | 5_profile、5.1_user_facts、11.7_pinned_facts、3_relation |
| derived_compat | 派生/兼容召回 | 6c_episodic、mid_term、6b_event_search |
| narrative | 叙事弧 | 6h_storyline |
| ambient | 环境/氛围 | realtime、diary、dream、coplay、web |
| character_self | 角色自身 | traits、author note、growth_self |
| system | 系统/对话 | system prompt、history、tool grounding、user message |

观测 `GET /observability/state-packet?uid&char_id&date&limit`（`state.read`），含
`query_free_layers`、`duplicate_event_ids`、`untraced_sources`、`conflict_candidates`
（只列不判）以及最近 N 轮的频次聚合。

工单287溯源更新：event_search通过同owner/角色的turn_id回查真实event_id；episodic、mid_term与9.5_episodic_top保留已有原始证据ID。无血缘不生成虚构ID。档案、活动、文档与生活记录同时保留对应工具支持的查询锚点；提示中明确摘要需要按需回读原证据。

## 2026-10-25 情绪投影

expression_afterglow 只描述有TTL的已发生表达；affective_state 使用同一schema v3状态的有界混合感受与调节建议，两者 drop_priority=5、可独立消融/裁剪。来源turn与版本在 _provenance，正文给出可错的角色侧解释，不升级为用户事实。发送后评价只影响后续prompt，关闭引擎不注入内在层。见 [affective-engine.md](affective-engine.md)。
