# 桌面 v5：MCP 能力投影 / Muse 创作空间 / 今日动向契约

> 类别：现行契约（三仓契约区）。来源：桌面工单《PresenceKit_desktop_v5_UI重构与Muse空间工单_2026-12-05》
> Phase 2.2、Phase 3A 与后端协同工单（2026-12-05）。实现：`admin/routers/capabilities.py`、
> `admin/routers/studio.py`、`core/mcp_projection.py`、`core/studio_spaces.py`、
> `core/studio_library.py`、`core/studio_moments.py`。精确 schema 以 `/openapi.json` 为准。

## 1. 共同口径

- **隔离**：全部接口按 `owner + char_id + realm=reality` 隔离。owner 取后端配置
  `scheduler.owner_id`（单用户部署的唯一所有者，缺失时 503 `owner_not_configured`）；
  char_id 经请求参数显式指定（须为可见角色）或缺省 active char；realm 固定 `reality`。
- **鉴权**：桌面普通 token（desktop profile）即可，**不需要也不得要求 `admin` scope**。
  scope 分工：能力投影与今日动向 `state.read`；作品库 `memory.read`；创作空间读写 `chat`。
- **脱敏红线**：任何响应不得包含 server URL、headers、token、原始命令、管理员配置、
  内部文件绝对路径、审计信息。引用型数据只回相对引用（artifact id、self 相对路径、日记日期）。
- **错误格式**：业务错误 `detail = {"code": <错误码>, "message": <人话>}`；鉴权失败沿用
  全局 401/403/429 语义。

## 2. GET /capabilities/mcp（Phase 2.2）

- scope：`state.read`。响应：`{"servers": [...]}`，按配置顺序，仅含已启用 server。
- 每项字段白名单（冻结）：`name`、`display_name`、`category`、`connected: bool`、`tool_count: int`。
- 数据来源：`config.mcp_servers` 配置 + `core.mcp_client.server_runtime()` 运行态只读投影，
  不新起状态真值。`category` 取 server 配置的 `category`，缺省取已连接工具的首个
  domain（final/remote domains），再缺省为 `general`。
- 未连接（含总开关关闭）时如实 `connected: false`、`tool_count: 0`；空配置返回空列表。
- 桌面消费点：Phase 2.3「一起做事」MCP 状态卡（亮/灰），只展示状态，不放管理入口。

## 3. 创作空间 /spaces（Phase 3A-1）

scope：`chat`。存储：`data/runtime/studio_spaces/{char_id}/{uid}/spaces.json`
（经 `core/data_paths.studio_spaces_file`，不得硬编码路径）。

产品入口归属：空间由角色创建/发布，桌面用户整理和修改已有空间；桌面不提供新建按钮、
创建弹窗或 `create_studio_space` IPC。下表 `POST /spaces` 是现有后端 REST，接口存在
不代表用户端应暴露创建入口，也不代表角色工具已经接入。

- `current`：REST、作品与 self 引用读取及已有空间条目修改已落地。
- `open`：当前 main 的工具注册尚无调用 `core.studio_spaces` 创建/发布的专用角色工具。
  `self_create` 操作角色 self 文件，`workspace_create` 操作授权工作区文本文件，均不创建
  Muse 空间或将引用发布到其编排文件；不能据此宣称角色创建/发布已联调完成。
- 后续角色工具需复用相同 owner/char/realm、引用存在性校验与 revision 冲突语义；
  手机当前无这份空间的创建入口，无移动端或 relay 变更。

| 操作 | 路径 | 说明 |
|---|---|---|
| GET | `/spaces` | 列表（元数据 + `item_count`，不含元素正文） |
| POST | `/spaces` | 新建：`{name, layout}`，layout ∈ `canvas/grid/list` |
| GET | `/spaces/{space_id}` | 详情（含 `items`） |
| PATCH | `/spaces/{space_id}` | 改名/布局；可带 `expected_revision` 校验 |
| DELETE | `/spaces/{space_id}` | 删除空间及其元素编排（不删被引用内容本体） |
| POST | `/spaces/{space_id}/items` | 添加元素 |
| PATCH | `/spaces/{space_id}/items/{item_id}` | 更新元素 |
| DELETE | `/spaces/{space_id}/items/{item_id}` | 删除元素 |
| GET | `/spaces/{space_id}/items/{item_id}/file` | 读取空间自有文件正文（支持 `offset` 分页） |

空间字段：`id`、`name`、`layout`、`revision`、`created_at`、`updated_at`、`item_count`。

元素字段：`id`、`type`、`ref`、`title`、`data`、`revision`、`created_at`、`updated_at`。
元素类型（冻结）：

- `artifact_ref`：`ref` = chat_artifacts id，创建/更新时校验同 scope 存在，否则 404 `artifact_not_found`。
- `self_ref`：`ref` = self 空间相对路径，经 character_self 安全读校验存在，否则 404 `self_ref_not_found`。
- `diary_ref`：`ref` = 日记日期 `YYYY-MM-DD`，校验日记文件存在，否则 404 `diary_not_found`。
- `note`：便签，`data.text` 必填非空，否则 422 `note_text_required`。
- `widget`：受控交互小组件。`data.kind = html_artifact` 时 `data.artifact_id` 校验存在；
  `data.kind = structured` 时 `data.value` 为结构化共写数据（如清单/记账表）。
  **不接受裸 HTML 正文**（`widget_kind_invalid`），HTML 只能以 artifact 引用进入，
  桌面端必须在隔离沙盒中渲染（见桌面工单 Phase 3B 安全规则）。
- `file`：空间自有文本文件，由角色经 `space_write_file` 创建；`ref` 为文件名，
  `data` 仅存 `{size, chars}` 元数据（`GET /spaces/{space_id}` 不含正文），
  正文通过 `GET /spaces/{space_id}/items/{item_id}/file` 分页读取，修改需带 `expected_revision`。

并发保护：带结构化数据的元素（`note`、`widget/structured`）PATCH 必须携带
`expected_revision`（缺失 422 `expected_revision_required`）；与当前 revision 不符返回
**409 `revision_conflict`**，不静默覆盖。其他元素/空间若提供 `expected_revision` 同样校验。
每次成功修改 revision +1。

主要错误码：`space_not_found`(404)、`item_not_found`(404)、`item_type_invalid`(422)、
`layout_invalid`(422)、`name_required`(422)、`space_limit`(422)、`item_limit`(422)。

桌面消费点：Phase 3B `src/windows/studio/`（空间栏、画布、PickExisting、作品库视图）。

## 4. 作品库 /studio（Phase 3A-2）

scope：`memory.read`。

- `GET /studio/library?char_id=&limit=50`：`{"artifacts": [...], "self_items": [...]}`。
  artifacts 为当前范围 chat_artifacts 的可预览摘要（id/filename/mime/size/previewable/
  preview_url/download_url/created_at/updated_at/revision），**不含正文与绝对路径**；
  self_items 为 self 空间可展示条目（相对 `path`、`kind`、`size`、`previewable`），
  已过滤内部保留名（revisions/trash/audit.jsonl/quota.json/grant.json）。
- `GET /studio/self-item?path=<相对路径>&char_id=`：经 character_self 安全读返回
  `{path, content, truncated, size, revision}`（正文已由 character_self 内建脱敏）。
  路径穿越与保留名一律拒绝：穿越 403（如 `self_escape_denied`）、保留名/不存在 404。

## 5. 今日动向 GET /moments/today（Phase 3A-3）

scope：`state.read`。响应：`{"date": "YYYY-MM-DD", "moments": [...]}`，
moment 字段：`kind`（`diary`/`artifact`/`space`）、`at`（本地时间 ISO）、`title`、
`summary`（人话短句）、`ref`（日记日期 / artifact id / space id）。

- **选型记录**：采用新增独立端点而非扩展 flow 投影——后端没有面向桌面的 flow HTTP
  投影端点，新端点冻结小契约、不改既有接口形状；桌面「今天的动向」按本契约读取，
  不再以旧情绪或焦点记录代替日记、作品和空间事件。
- 只汇总真实落盘事件：今日日记（当日文件且当日修改）、今日新建/更新的产物、
  今日新建/更新的创作空间；按 `at` 倒序；今日无动态返回空列表，不编造。

## 6. 状态

- 本篇接口：`current`。桌面今日动向消费点为 `src/windows/chat/components/SubFlow.tsx`，
  经 `src/shared/api/privateSpace.ts` 和 Tauri `load_today_moments` 读取。
- 桌面共同记忆沿用现有 `memory.read` 接口：`GET /memory/{owner_id}/mid-term?char_id=`
  的 `events[].summary` 与 `GET /memory/{owner_id}/episodic?char_id=` 的
  `entries[].narrative_summary`。owner/character 来自当前 Reality session；切换范围后丢弃旧响应。
  仅投影摘要与时间、标识，不将旧情绪流作为记忆概括。接口形状、鉴权与后端记忆真值不变。
- 私密空间封面是桌面本地装饰设置，使用独立 `private_cover` 存储用途；无后端能力开关、
  无手机设置或 relay 变更。手机当前不消费以上桌面动向投影。
- 已知 open：self 空间「小工具」目前以文件条目形式列出（self_tool_recipes 的工具定义
  未单独投影为可展示清单），桌面作品库先按文件条目消费；如需工具定义级清单另开工单。
