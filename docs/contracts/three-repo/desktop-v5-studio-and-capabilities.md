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
不代表用户端应暴露创建入口。角色以 space_create 建空间、space_add_item 显式添加条目，self_create/workspace_create 均不自动将内容放入空间。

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
  `data` 仅存 `{size, chars}` 元数据（`GET /spaces/{space_id}` 默认不含正文，显式请求离线项目时见 3.2），
  正文通过 `GET /spaces/{space_id}/items/{item_id}/file` 分页读取，修改需带 `expected_revision`。

并发保护：带结构化数据的元素（`note`、`widget/structured`）PATCH 必须携带
`expected_revision`（缺失 422 `expected_revision_required`）；与当前 revision 不符返回
**409 `revision_conflict`**，不静默覆盖。其他元素/空间若提供 `expected_revision` 同样校验。
每次成功修改 revision +1。

主要错误码：`space_not_found`(404)、`item_not_found`(404)、`item_type_invalid`(422)、
`layout_invalid`(422)、`name_required`(422)、`space_limit`(422)、`item_limit`(422)。

桌面消费点：Phase 3B `src/windows/studio/`（空间栏、画布、PickExisting、作品库视图）。

### 3.1 角色版面与预览

未设计时沿用原列表/画布。GET 单个空间在有有效发布版时附加 `view_v1`；不下发草稿、回执、历史、模板源码或新文件正文。桌面和移动均保留原生阅读及原版入口；不认识的版本、无效配置/引用、禁用状态回退原布局。未编排的元素仍在空间中。标题/摘要仅是展示策略，不是访问控制；原来 API 可读的内容仍可读。

- 角色只有在空间功能及对应工具获准时才能用 `space_get`、`space_update` 设计，沿用 self 分类按需发现。先取空间 `revision` 和现有条目 ID；长结果额外传 `view_offset:0`，按 `next_offset` 分页取索引。
- `space_update(space_id,expected_revision,view)` 中 `view` 单独提交，不与 name/layout 混用。先 `action=draft` 传 page，或者 html 和 css；校验完成后存规范化草稿，返回新 revision、检查结果、分页结构预览和 receipt。查看后续片段用 `{action:"inspect",offset:next_offset}`。这是结构预检，非屏幕截图或真机执行。
- 使用刚返回的 revision 和 `{action:"publish",receipt:…}` 发布，任何并发改动需重读、重做草稿；未发布不替换线上视图。保留上一版，`rollback` 切回前版（重新校验），`reset` 直接恢复原布局。所有写操作要求最新 revision。随时一次仅存当前、上一版和一个草稿。
- page 与输出共享字段（仅输出加 version=1、revision=发布时空间版本）。title 和分区 title 1–80 字符，theme 可选 paper/night/forest/rose，columns 1–3，紧凑移动端按顺序单列。1–12 个 sections，全页 1–60 个唯一元素；span 不大于 columns。preview 为 title（默认，点开）、excerpt（可用的文本节选）或 full（原生卡；文件等仍走原读取通道）。前景 foreground 与背景 background 必须成对、对比度至少 4.5，accent 可选，均为 #RRGGBB。
- 仅放置已在本空间的 item_id，不能传私稿 ID 或路径完成分享。设计不改底层内容；元素编辑、移除、授权或引用修订变化导致绑定校验失败时，重新起草后再发布。应用程序仍按原有鉴权与读取路径打开条目，不将凭据或文件系统交给模板。

草稿示例：把 ITEM_ID 替换为本空间现有元素 ID。两种输入等价；模板只接受下面三层的闭合标签与给出的属性、单条 main 声明及四种 CSS 属性，编译后使用原生组件，不支持任意网页、脚本、资源与导航。

~~~json
{"action":"draft","page":{"title":"雨夜书桌","theme":"night","columns":2,"background":"#182539","foreground":"#FDFDFD","accent":"#B4CCEE","sections":[{"title":"来信","items":[{"item_id":"ITEM_ID","preview":"title","span":2}]}]}}
~~~

~~~json
{"action":"draft","html":"<main title='雨夜书桌' data-theme='night'><section title='来信'><article data-item='ITEM_ID' data-preview='title' data-span='2'></article></section></main>","css":"main { column-count:2; background-color:#182539; color:#FDFDFD; accent-color:#B4CCEE; }"}
~~~

### 3.2 Windows 离线自由项目（PK16C）

与 3.1 的原生设计独立保存，可以共存。没有设计仍显示原空间。先用空间文件工具新建或选取 **已经放入本空间** 的文件，取得当前 `revision`、HTML 入口及各文件的元素 ID。新建空间文件本身会让这些文件在空间中可见；项目未发布不代表这些源文件私有。

1. 同一轮授权必须包含 `space_get`、`space_update`、`space_read_file`，且角色的空间功能及对应权限均打开。通过已授权的 self 工具调用 `space_update(space_id,expected_revision,view)`，只提交 view。用当前项目文件的真实元素 ID 替换下例中的占位。
2. `{"action":"project_draft","entry_id":"HTML_ITEM_ID","item_ids":["HTML_ITEM_ID","CSS_ITEM_ID","JS_ITEM_ID"]}`。预检同空间归属、白名单、数量、大小、修订和内容摘要；返回 `manifest_checked:true, executed:false, revision, receipt`。草稿只记录绑定，不复制内容，不在服务端执行代码。可用 `{"action":"project_inspect"}` 重新核对当前草稿。
3. 使用最新 revision 和 `{"action":"project_publish","receipt":"RECEIPT"}` 发布；如有并发改动，重新读空间后再起草。用 `project_reset` 回到原生设计或储物格，`project_rollback` 切回上一份仍然有效的项目绑定；都需最新 revision。不会覆盖或还原文件内容。如要保留可回滚版本，请用新文件制作下一版，不要改写原文件。
4. 只有显式请求 `GET /spaces/{space_id}?include_view_project=true` 且授权、当前绑定均有效，才附加 `view_project_v1:{version:1,revision,entry,files:{"文件名":"全文"}}`。空间索引、默认详情和角色 `space_get` 不返回该正文；客户端也检查文件名都在当前可见 file 元素中。草稿、过期、撤权或文件内容变化均不附带对应项目。保留窗口重新进入先等新授权结果，不用旧版缓存启动。
5. 限同目录平铺文本文件（HTML/HTM、CSS、JS/MJS、JSON，最多 32 个，单文件 ≤256 KiB，含文件名总计 ≤1 MiB）。用相对脚本、模块及样式引用，例如 `<script type="module" src="./星空.mjs"></script>`；模块可写 `import * as THREE from "three"`，普通脚本有 `window.THREE`，均为本地固定 Three r185 核心。不要使用外网、CDN、fetch、额外插件、GLB 或磁盘路径。聊天、普通单文件预览只有自身，不能隐式读取同目录其他文件。
6. 桌面 Windows 构建带隔离 worker 时，宿主只绘制 JPEG 并转发点击、滚动和有限按键；不是任意浏览器控制器或高帧率游戏引擎。单项目 180 秒上限，单次交互 4 秒、启动 20 秒、空闲 35 秒，Windows Job 限进程及内存。缺运行器、无 WebGL、错误、超时或撤权回到原生设计或安全阅读，不在宿主放开脚本。移动端不执行自由项目或 JS。沙箱静态 iframe 内有焦点时用 X 或遮罩关闭，宿主与交互画布可用 Esc。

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
