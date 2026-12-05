# 三仓错误契约（canonical，EIR-1.0 / E0-01）

本文件是三仓错误响应的唯一权威。桌面/手机只保留本地镜像 fixtures 与指针，不复制正文另行维护。

## 版本与 fixtures

- 契约版本：`1.0`（`core/errors/model.py` 的 `CONTRACT_VERSION`）。
- Canonical fixtures：后端 `tests/fixtures/error_contract_v1.json`，SHA-256 `c02cfafba3d90c8e1d3ecfe43e8df3a04ebb4f1ba53822cd028c0046987aff5e`。
- 桌面镜像：`src/shared/api/errorContract.fixtures.json`；手机镜像：`test/fixtures/error_contract_v1.json`。镜像必须与 canonical 逐字节一致（hash 相同），不一致即契约漂移，先修镜像/实现再继续。
- 参考解析器：后端 `core/errors/contract.py::parse_error_payload()`；桌面 `src/shared/api/errorContract.ts::parseErrorContract()`；手机 `lib/models/error_contract.dart::parseErrorContract()`。三者对同一 fixtures 必须得出一致的 code / category / retryable / execution_state / retry_after_ms。

## 响应形状（按优先级解析）

1. 新 envelope：`{"error": {"error_id", "code", "category", "severity", "message_key", "message", "retryable", "retry_after_ms", "execution_state", "trace_id"}}`。未知字段必须忽略，不得崩溃。
2. 旧版对象 detail：`{"detail": {"code": "...", "message": "..."}}`。`code` 可以是旧裸码，经 `LEGACY_CODE_MAP` 映射为 canonical 码；对象字段可部分缺失，缺失字段按状态/注册表补齐，不要求 code+message+retryable 同时存在才保留已有字段。
3. 旧版字符串 detail：`{"detail": "..."}`。已知稳定字符串（如 `execution_outcome_unknown`、`too many failed auth attempts`）按映射表识别；其余字符串只作安全 message 展示，语义由 HTTP 状态推导。
4. 无可用 body：按 HTTP 状态或客户端 transport 故障类型推导。

## 语义规则

- 不以 HTTP 状态单独推断业务语义：有稳定 code 时以 code 为准。
- 429 必须按 code 区分：`auth.rate_limited`（rate_limit）、`resource.node_busy`（resource_exhausted）、`resource.session_model_budget`（resource_exhausted，不可自动重试）。
- `Retry-After` 响应头是等待时间权威来源；body 的 `retry_after_ms` 仅为兼容信息，二者冲突时以头为准。
- `execution_state`：`not_started`（确认未执行，可按 retryable 安全重试）与 `outcome_unknown`（结果未知，永不自动重放）必须严格区分；`outcome_unknown` 时 retryable 强制为 false。
- 错误码命名：`<domain>.<specific_reason>` 全小写；废弃码进别名/映射表（后端 `core/errors/registry.py::ALIASES` 与 `contract.py::LEGACY_CODE_MAP`），不直接改名 canonical 码。
- 响应不得包含堆栈、Token、Prompt、绝对路径或第三方原始 body；`message` 必须是安全文案。

## 迁移计划

- 迁移期旧 `detail` 形状继续受支持；后端新接口优先发新 envelope，旧接口逐步切换，顺序为：后端先兼容 → 客户端解析先行 → 后端再切换（见工单 §10）。
- 旧格式的退出在 E1-06 统一盘点，未列入退出计划的旧格式不得先行删除。
