# T7-C.1 主召回切换后复核

基线：`cb90ced`（2026-12-02）。只使用隔离数据和 provider 替身；T7-C 保持已切换，运行时唯一主召回仍为 Event Store reader。

## T7C-2：CONFIRMED / P1

- 负例：`tests/test_t7c1_recall_failures.py`，对话、主动消息、Agent 三种入口分别注入 visibility、SQLite、episodic 和 embedding 故障。修复前 10 failed / 2 passed；主动 SQLite 注入最初只命中 seed 分支，后改为读取会话边界以覆盖 spontaneous。
- 修复：统一 reader 隔离 canonical-context 异常，显式返回 `trace.status=failed` 与错误类型；embedding 异常保留本地 lexical 召回并标注 `embedding_unavailable`。日志只写边界和类型，失败轮次不记录 query。独立 facts、relationship 等继续组装。
- 验证：Python 3.12，故障矩阵、`test_memory_event_recall_candidate.py`、`test_t7c_primary_recall_cutover.py` 与 AR02 两项门禁共 235 passed（129.54s，含日志/query 断言）。
- 范围：后端内部召回与诊断，未修改跨端协议、设置或静态页面。无生产迁移或部署。

## T7C-5：CONFIRMED / P1

- 负例：`test_t7c1_agent_provider.py` 通过真实 Agent context 入口和合成敏感任务，捕获 embedding provider boundary；修复前“不应外发”的断言失败，实际 await 1 次。
- 修复：Agent 明确传入 `embed_if_missing=False`，保留本地 lexical 检索与统一 evidence 可见性校验。没有新增 provider 授权或放宽 scope。
- 验证：Agent provider、故障矩阵与 T7-C 切换回归，见本项 PR；所有 provider 均为替身。

## T7C-3：CONFIRMED / P1

- 负例：`test_t7c1_proactive_recall.py` 走 scheduler 的 `_pipeline_send` 与 `_compose_trigger_reply`，保留真实 reader/prompt 组装，隔离 LLM 与投递边界。修复前 3 failed / 2 passed：coffee 主题被 hiking spontaneous 覆盖，补充结果混入主 episodic 层。
- 修复：主策略始终保留 seed；统一 reader 只在主 episodic 无合格结果且非 long-term 时选择独立 spontaneous 补充，仍经相同 evidence snapshot、scope、dossier 抑制与总预算。补充输出与 state lineage 单独记录。
- 验证：Python 3.12，scheduler 负例、M5、故障矩阵、candidate 集成共 53 passed。旧测试只断言错误的策略映射，已改为验证 seed 和补充意图分别透传。

## T7C-1：CONFIRMED / P1（离线迁移前置条件）

- 隔离负例：`test_t7c1_retained_history.py` 建立合资格 day file、未知 speaker 块和无可靠 lineage 的派生叙事。在未导入时，Reality 与 Agent 均无法搜索该历史，且读取不会创建 Event Store。
- 通过正式离线迁移 API `scan_legacy/apply_batch` 导入确定来源块后，两个入口均能召回同一原始历史；重复扫描无待导入项。未知来源和无 lineage 叙事保全隔离，原 day file 字节不变。测试 backup receipt 为合成边界，不是生产备份证据。
- 产品语义：可确定历史必须先完成离线 canonical 导入；未知/冲突数据和无可靠 lineage 的派生文本不进入运行时召回。此项确认迁移前的可见性缺口，既有离线路径已能解决，未新增运行时 Markdown fallback。真实安装是否存在这类缺口未经本次隔离测试判定。
- 验证：Python 3.12，新增用例和既有 isolated migration / migration retention 集成共 26 passed；覆盖冲突、未知来源与正式 CLI 约束。

## T7C-4：CONFIRMED / P2

- 历史证据：切换前 `640e3f5^` 的 Reality reader 仅对 `recall_policy=none` 跳过 `retrieve_mixed`；低信息仍运行 mixed selection，但跳过 event/web/dossier/fallback。不代表每个 backchannel 都应无条件返回记忆。
- 负例：`test_t7c1_low_information.py`，有真实可见 lineage 和精确关键词的“收到”丢失 episode，修复前 1 failed / 4 passed。
- 修复：唯一 reader 内保留有界 mixed selection，低信息不取 event seed、dossier、embedding、web 或 spontaneous。无合格 evidence、无关键词命中和显式 none 仍为空。
- 验证：Python 3.12，低信息、scheduler、candidate 和 recall gate 共 86 passed。

## T7C-6：CONFIRMED / P2

- 负例：`test_t7c1_layer_audit.py` 使用真实 Event Store、dossier 写入、episodic 和 prompt 组装；global dossier-only 与 overlap mixed 两项修复前均在“raw 层引用等于实际渲染事件”断言失败（2 failed）。fixture 显式设置 dossier 已处理覆盖范围，避免新证据合法并入 dossier 影响分层前提。
- 修复：渲染时冻结 raw event/turn IDs，state trace 使用各层独立引用，episodic 不再以聚合 evidence 作空值替代。实际召回文本和抑制规则不变。
- 验证：Python 3.12，分层负例、StatePacket、dossier suppression 和 candidate 共 27 passed。

## T7C-8：CONFIRMED / P2

- 负例：`test_t7c1_agent_layers.py` 真实 reader + 存储，event-only、dossier-only、episode-only、mixed 四种结果及派生层脱敏/撤回。修复前 4 failed / 1 passed，只有 event-only 被保留。
- 修复：Agent 从 reader 已准入的真实非空层组装 history，统一执行既有 export redaction 后裁剪至 1100 字符。scope、dossier suppression、撤回与禁止额外 embedding policy 不变。
- 验证：Python 3.12，Agent layers/provider、主召回切换和故障矩阵共 21 passed，包含派生内容脱敏及 tombstone 后为空的业务断言。

## T7C-7：CONFIRMED / P3

- 负例：`test_t7c1_spontaneous_audit.py` 真实可见 episode 进入 reader 输出，修复前 `derived_matches` 为空，原因断言失败（1 failed）。同时验证真实 fallback 进入 prompt，并在 StatePacket 中显示正确来源、query_free 原因与 episode ID，且不含正文。
- 修复：spontaneous selector 显式标记 selected / match=query_free，StatePacket 识别该原因。保留原有 strength/age 选择分数，不为 query-free 伪造 similarity。
- 验证：Python 3.12，新增负例、主动召回、StatePacket 与 M5 共 34 passed。

最后一项逐命中合同待复核；review 线索数量不代表确认缺陷数量。
