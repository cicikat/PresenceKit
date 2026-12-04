# 工具注册表与探针（现行小结）

> 文档重构二期（2026-12-02）按 CONTENT-PLAN §6 tools 建议合并：原 `registered-tools-notes.md` 与 `registry-probe-and-desktop-actions.md` 两篇口径不一的旧篇已整篇逐字移入 `docs/archive/tools/` 留底，本篇是按现行代码重写的现行小结。逐工具的行为注记（Gmail、听歌、自有空间等各工单沉淀）仍以归档两篇为历史依据；与本篇冲突时以代码为准。

## 注册表：唯一状态与组合入口

- 唯一注册状态：`core/tool_runtime/state.py` 的 `_TOOL_REGISTRY`；`core/tool_dispatcher.py` 只做同对象导出，不是第二份注册表。
- 组合入口：`core/tool_runtime/registry.py`，提供 `build_registry(registry)`（把定义条目组合进注册表）、`temporary_registry(entries, inherit_builtin_adapters=False)`（临时注册，测试/受限场景用）、`prepare_overrides(entries, inherit_builtin_adapters=False)`（覆盖项预处理）。
- 工具定义按域拆在 `core/tools/` 下的 `*_definitions.py`：`devices_definitions.py`、`files_agents_definitions.py`、`information_definitions.py`、`life_media_definitions.py`、`memory_definitions.py`；具体工具实现散在 `core/tools/` 各单文件模块（如 `reminder.py`、`weather.py`、`web_search.py`、`character_self.py`、`gmail_tools.py`、`garden_tools.py`、`hardware_tools.py` 等）与 `core/listening_tools.py`、`core/self_tool_recipes.py`。
- 运行时周边：`core/tool_runtime/exposure.py`（暴露与探针提示）、`policy.py`（策略）、`execution.py` / `invoker.py`（执行）、`validation.py`（参数校验）、`outcome.py`（结果）、`read_cache.py`（读缓存）、`context.py`（上下文）。

## 域声明与策略边界

有副作用工具在所属域注册时显式声明 `effect`（`write` / `actuate` / `emergency`），只读工具可声明 `read`。中央 policy 不维护具体副作用工具名名单；兼容旧条目的 `dangerous` 仅作分类回退。部署准入与副作用分类分开，部署拒绝原因不能作为布尔分类结果返回。

域功能开关与准入通过 `is_enabled` / `admission_check` 声明。Intiface 的 opt-in 冻结检查由 `core/tools/hardware_tools.py` 提供并在设备域注册；中央 policy 不解释硬件专用开关。应用投递器通过组合根注入可用通道 reader，不自行反查通道注册表。

## 探针（probe）：Path A 的工具发现面

- 探针提示由 `core/tool_runtime/exposure.py` 的 `_build_probe_prompt()` 构造，`get_probe_prompt()` 是 Path A 入口：默认只暴露 info / desktop 两类工具，让主链先以轻量提示发现可用工具，再按需加载完整 schema。
- 工具条目可声明 `spec["probe"] = False` 将自己排除出探针面（exposure.py 内显式判断）；Path A 与结构化 Tool Loop 共用同一构造器但分开维护措辞，不要在 `get_probe_prompt` 里加分支改另一条路径的行为。
- 探针覆盖的工具清单（info 类如 `get_time`、`weather`、`web_search`、reminder 五件、self 空间系列、听歌系列；desktop 类如 `desktop_minimize`、`desktop_open_url`、`play_song`、toy 系列等）逐项触发描述与实现位置见已随 2026-12-02 删除审计移出当前树的归档篇（git 历史：`docs/archive/tools/registry-probe-and-desktop-actions.md`）的探针覆盖表；该表与代码的同步状态以 `core/tool_runtime/state.py` 注册结果为准。

## 与相邻篇的分工

- 工具怎么被发现与按需加载：`tool-discovery.md`。
- 执行闸门（origin / permission / confirmation）：`execution-gates-and-toolresult-contract.md` 与 `safety-gates-and-mcp-auth.md`。
- MCP 外部工具：`mcp-client.md`。
- 单个工具的历史行为注记与工单背景：已随 2026-12-02 删除审计移出当前树，见 git 历史中的 `docs/archive/tools/registered-tools-notes.md`、`docs/archive/tools/registry-probe-and-desktop-actions.md`。

## 依据（代码出处）

- `core/tool_runtime/state.py`（`_TOOL_REGISTRY`）
- `core/tool_runtime/registry.py`（`build_registry` / `temporary_registry` / `prepare_overrides`）
- `core/tool_runtime/exposure.py`（`_build_probe_prompt` / `get_probe_prompt`，含 probe=False 排除逻辑）
- `core/tools/devices_definitions.py`、`core/tools/files_agents_definitions.py`、`core/tools/information_definitions.py`、`core/tools/life_media_definitions.py`、`core/tools/memory_definitions.py`
- `core/tool_dispatcher.py`（同对象导出与 `get_probe_prompt` 转出）
