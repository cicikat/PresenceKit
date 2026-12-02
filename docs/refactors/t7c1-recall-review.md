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

其余六项待逐项复核；review 线索数量不代表确认缺陷数量。
