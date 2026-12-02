# Effective State：全局有效状态契约（core/control_center）

> 文档重构二期补写（2026-12-02，CONTENT-PLAN M3）。feature-control 五件讲的是各功能面的开关与状态，缺的是一篇把「有效状态怎么算出来」的总说明，就是本篇。注意区分两个同名模块：**本篇讲 `core/control_center/effective_state.py`**（管理面控制中心的全局总览契约）；`core/autonomy/effective_state.py` 是 autonomy 自己的 per-user/per-char 有效性判定（`build_effective_state(uid, char_id)`，被 policy 与 runner 消费），不在本篇范围。

## 契约形态

- 契约版本常量：`CONTRACT_VERSION = "global-effective-state.v1"`（effective_state.py 文件头自述：Global effective-state contract for the admin control-center overview）。
- 构建入口：`build_global_effective_state(uid, char_id)`；另有 `build_scoped_global_effective_state()` 产出 owner scope 内的同形结果。消费方是管理面：`admin/routers/control_center.py` 调用前者，路由在 `admin/admin_server.py` 挂载（tags「控制中心」）。
- 输出是一组「行」（row）：每行描述一个功能面的四值与判定，字段由 `_row()` 统一构造——`id`（feature_id）、`default_value` / `configured_value` / `effective_value`（并有 default/configured/effective 短别名）、`override_source` / `source`（值来源：default / config / 运行时覆盖）、`runtime_status` / `runtime_state`、`blocking_reason` / `reason`、`explanation`（configured 与 effective 不一致时自动生成「Runtime value differs from the configured value.」）、`contradictory`（configured ≠ effective 时为真）、`restart_required` 与 `reload_mode`（restart_required / hot_reload）、`runtime_consumer`（谁在消费这个值）、`edit_page` / `edit_path`（管理面编辑入口 `/admin#<page>`）、`read_only`、`details`。
- 取值纪律：`_configured(section, key, default)` 区分「没配」（回默认、source=default）与「配了」（source=config）；各行构建器用 `_safe_call(fn, fallback)` 包裹运行时探测，探测失败回 fallback，不让总览页因单个功能面炸掉。

## 功能面清单（行构建器）

| 行构建器 | feature_id | 看的是什么 |
|---|---|---|
| `_tool_loop_row` | tool_loop | 工具循环开关与当前角色覆盖 |
| `_mcp_row` | mcp | MCP 服务器配置与启用状态 |
| `_self_capability_row` | self_capability | 角色自有能力（self 空间/自制工具）面 |
| `_autonomy_and_scheduler_rows` | scheduler / autonomy | 调度器与主动性的有效性（内部消费 autonomy 侧判定） |
| `_channels_row` | channels | 通道连接状态（运行时探测，无配置入参） |
| `_model_routing_row` | model_routing | 模型 preset 路由的配置与生效值 |
| `_embedding_row` | embedding | 向量嵌入配置 |
| `_tts_row` | tts | TTS 配置与生效状态 |
| `_hardware_row` | hardware_intiface | Intiface 硬件面 |

## 与 feature-control 五件的关系

feature-control-*.md 是按功能面展开的设置/状态审计篇（current / observe 口径），本篇是它们背后的统一数据契约：五件里说的「configured 与 effective 不一致」「关闭即回到现状」等表述，落到数据上就是本篇的行字段（contradictory、effective_value、reload_mode）。改控制面字段或新增功能面时，先改这里的行构建器与契约，再同步五件与客户端设置审计文档（AGENTS.md「设置控制面文档」节的口径）。

## 依据（代码出处）

- `core/control_center/effective_state.py`（`CONTRACT_VERSION`、`_row`、`_configured`、`_safe_call`、九个行构建器、`build_global_effective_state`、`build_scoped_global_effective_state`）
- `admin/routers/control_center.py`（消费 `build_global_effective_state`）
- `admin/admin_server.py`（control_center 路由挂载）
- 对照：`core/autonomy/effective_state.py`（autonomy 侧 `build_effective_state(uid, char_id)`，不同模块）
