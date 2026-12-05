# 错误路径覆盖矩阵（EIR-1.0 / E1-00 盘点）

机器可读版：同目录 `error-coverage-matrix.json`（含三仓按模块的静态扫描计数与逐域覆盖行）。
本篇是盘点结论，不是行为变更；E1-00 不改任何业务代码。

## 方法

- 静态扫描三仓全部源码（后端 .py 1557 文件、桌面 .ts/.tsx/.rs 631 文件、手机 .dart/.kt 323 文件），
  按模块统计 `except`、except→pass 吞错对、HTTPException、raise … from None、fallback/retry 词、
  silent `return None`、catch、Rust `map_err`/`Err(` 等标记。
- 关键执行链（LLM 回复、Tool Runtime、Sandbox、Outbox、轮询、WebSocket）已在 E0-02~E0-06
  逐条人工核读上下文，结论以各包 PROGRESS 记录为准；扫描计数只作定位线索，不单独证明覆盖率。

## 扫描总量（基线 b991ec2a + E0 分支栈之上）

| 仓库 | except | except→pass | HTTPException 提及 | fallback 词 | retry 词 | silent return None | catch | Rust map_err/Err |
|---|---|---|---|---|---|---|---|---|
| backend | 2949 | 284 | 1238（含测试） | 1409 | 362 | 931 | – | – |
| desktop | – | – | – | 243 | 189 | – | 391 | 960 |
| mobile | – | – | – | 106 | 148 | – | 331（Dart catch/on） | – |

裸 `except:` 为 0（后端）。284 处 except→pass 多为 fail-open 台账/清理路径，
是否合理须按域在 E1-01~E1-05 接入时逐条判定，不在本包一刀切。

## 覆盖状态

- **已覆盖（E0 完成）**：LLM 回复生成（fallback 已删）、Tool Runtime 失败链、Sandbox
  Provider/Worker、api_call_log 台账、桌面 HTTP 桥/分类/轮询/Presenter/WebSocket 诊断、
  手机 transport/Outbox/Presenter。
- **部分覆盖**：鉴权（码已定义、路由映射待 E1-01）、调度主动路径（主路径已改、其余触发器待 E1-05）、
  admin 路由 HTTPException（新包络已在 chat 路由试点、其余待 E1-06）。
- **未覆盖（有明确后续包）**：配置加载、文件/存储、数据库 store（E1-01）；MCP/插件（E1-02）；
  记忆/检索/上下文（E1-03）；多模态 Provider（E1-04）；Agent/子代理/编排（E1-05）；
  通道层与三端剩余 catch 点、遗留格式（E1-06）。

## 已识别的系统性问题

1. **未知错误被吞**：284 处 except→pass 与 931 处 silent return 中，执行链上的部分路径
   不记录原因（台账类 fail-open 属设计内，执行类须在对应 E1 包补结构化记录）。
2. **错误归因丢失**：123 处 `raise … from None` 切断异常链；出站 HTTP/Provider 层多处
   把 transport 故障与业务故障混记（E1-01/E1-04 用 Normalizer 统一）。
3. **重复重试**：未发现全局双层重试（E0-02 已删 LLM 层 with_retry）；SDK 内部重试
   与应用层重试的叠加风险集中在 Provider 层，E1-04 逐个核对并记录策略。
4. **系统错误写入角色消息**：盘点范围内未发现新的此类路径；E0-02 已消除 LLM
   fallback 冒充角色发言，E0-05 两端 Presenter 保证系统错误只进系统区。

## 分级与后续

- P0（执行链归因/未知结果）：已在 E0-02~E0-05 关闭。
- P1（域接入）：E1-01~E1-05 按矩阵 follow_up 列逐项推进。
- P2（格式清理与长尾 catch）：E1-06 收口并做三端覆盖验证。

## E1-06 复扫与收口（2026-12-05）

- 复扫计数与 E1-00 基线基本一致（后端 except 2949、except→pass 284 不变；
  新增计数来自本轮 E1 接入代码本身）。长尾 catch 点不逐个迁移：旧格式只在
  兼容适配层（contract 解析器 + registry ALIASES）保留，新代码一律发 canonical 码。
- 别名/弃用表已落地于 `core/errors/registry.py` 的 `ALIASES`（旧 wire 码 +
  agent legacy 码 → canonical），与 `contract.LEGACY_CODE_MAP` 同步。
- 逐域四路径（成功/永久失败/暂时失败/结果未知）由
  `tests/test_error_domain_paths.py` 守卫：10 个 domain 的永久/暂时码存在性、
  6 个 outcome_unknown 码永不可重试、别名全量可解析、无 legacy fallback 符号残留。
- 仍未逐点接入的模块（诚实清单，不标完成）：admin 其余路由的 HTTPException
  逐点映射、各 memory store 的逐点 write-failure 接线、桌面/手机长尾 catch 点
  （391/331 处，多为 UI 局部降级）。这些路径的故障仍走各自既有行为，
  后续按域在维护工单中逐项迁移。
