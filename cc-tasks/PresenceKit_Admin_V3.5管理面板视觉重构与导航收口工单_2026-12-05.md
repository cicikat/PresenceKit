# PresenceKit：管理面板 V3.5 视觉重构与导航收口工单

日期：2026-12-05  
基线：`Emerald-presence` `main`（`040ef95`，已含 `PR-1`～`PR-4` 保险箱/沙盒路由卡及 `AgentPin` `PR-A`～`PR-D` 云沙盒看板/VLM 视觉/Pin 自唤醒）  
设计原型：[PresenceKit_Admin_V3.5.html](cc-tasks/PresenceKit_Admin_V3.5.html)  
状态：待施工  

---

## 0. 迁移可行性评估与必须提前处理的前置条件

### 0.1 总体判断：后端零改动、迁移可控，但**不可直接用单文件原型替换**

- **利好点**：[PresenceKit_Admin_V3.5.html](cc-tasks/PresenceKit_Admin_V3.5.html) 的信息架构（9 大功能模块、模块总览 Hero 卡、同级横向 Tabs、紧凑目录列表、右侧滑出编辑抽屉、`Ctrl+K` 全局命令搜索、亮/暗主题 Token）与当前后台业务高度贴合，**不需要修改任何后端业务 REST API**。
- **核心前提**：原型本身是一个“带静态示例数据的单文件设计稿”，与仓库现有工程化前端之间有 **5 项硬前置与差异**，必须按本工单逐条对齐，否则会直接导致数十个静态/浏览器门禁测试失败或真实表单功能丢失：

1. **原型只有静态展示壳，缺少真实业务 DOM ID 与交互逻辑**：
   - 原型（基于 `c8477ca` 绘制）用 `sections` / `tasks` / `events` 静态数组渲染“演示开关和覆盖清单”；而现行 `admin/static/js/*.js` 绑定了 26 个碎片中数百个精确 DOM ID（如 `#mr-sandbox-primary`、`#vault-table-body`、`#sandbox-tasks-table-body`、`#dl-keywords`、`#auth-overlay` 等）。
   - **对策**：**保留现行“Shell + 懒加载 `pages/*.html` + 模块化 `js/*.js`”代码骨架与 API 调用**，把 V3.5 的视觉样式、导航分组、顶栏搜索、总览页和抽屉容器作为外壳与表现层升级上去，而不是推翻重写业务逻辑。
2. **原型尚未包含 `040ef95` 新落地功能与登录/多语言控件**：
   - 原型缺失：`#auth-overlay` 登录屏与 `#auth-language-select`、顶栏 `#admin-language-select`（中/英切换）、`#admin-night-palette`（深灰/深紫双夜间色板）；
   - 原型中 `sandbox` 与 `workbench` 还是概念占位，而 `040ef95` 已经在 `main` 上线了真实的 [pages/sandbox-tasks.html](admin/static/pages/sandbox-tasks.html)（云沙盒任务看板）与 [js/sandbox-tasks.js](admin/static/js/sandbox-tasks.js)，并在 `feature-center` 加入了 `self_wakeup`（Pin 自唤醒）开关。迁移时须直接接入真实看板与开关，移除“概念占位”提示。
3. **严格的静态架构门禁（[tests/admin_architecture_gate.cjs](tests/admin_architecture_gate.cjs) + [tests/test_admin_static_split.py](tests/test_admin_static_split.py)）**：
   - `index.html` 与 `pages/*.html` **严禁**任何内联 `<style>`、内联 `<script>`、`style=` 属性、`onclick=` 等内联事件，也禁止 `type="module"`；
   - 每个普通 JS 文件严格受 **500 行上限**约束（`DEFAULT_SPLIT_LINE_CAP = 500`）；新增通用基础设施脚本需登记进 `INFRA_SCRIPTS`；
   - 严禁新增 `window.*` 业务导出、严禁跨页面 DOM ID 耦合；
   - **特别注意 `innerHTML` 债务上限（`MAX_TOTAL_INNER_HTML = 279`）**：现有静态门禁锁死了全仓 `innerHTML =` 赋值总数不能增长！因此迁移过程中**新增的导航、Tabs、搜索面板、抽屉、总览卡片渲染应优先使用 `document.createElement` / `replaceChildren` / `textContent` 构建 DOM，不得新增多余的 `innerHTML` 赋值**。
4. **严格的页面/路由/i18n 覆盖测试**：
   - [tests/test_admin_navigation_ui.py](tests/test_admin_navigation_ui.py)：`#admin-navigation` 中所有 `a[data-page]`（通过 `data-action="goto"`）必须与 `admin/static/pages/*.html`（除 `integrations`、`agent-runtime-browser`）**1:1 完全一致**；`pages/guide.html` 也必须包含所有页面跳转入口；
   - [tests/test_admin_ui_route_coverage.py](tests/test_admin_ui_route_coverage.py)：后端所有非白名单写接口（`@router.post/put/patch`）必须能在 `index.html` 加载的脚本或声明的碎片中找到引用——**即原版任何一个真实开关/表单都不能被删成纯占位**；
   - [tests/test_admin_i18n_assets.py](tests/test_admin_i18n_assets.py)：所有导航链接必须带 `data-i18n="nav..."`，页面碎片不得出现未标注 `data-i18n` 的裸中文。
5. **需要同步调整的既有视觉基线测试（前置识别）**：
   - [tests/admin_ui_versions_browser.cjs](tests/admin_ui_versions_browser.cjs#L52) 写死了旧版浅紫灰背景色 `assert.equal(..., 'rgb(238, 237, 243)')`，切到 V3.5 新色板后须同步更新该测试断言为新亮色背景（`#f5f6f9` 即 `rgb(245, 246, 249)`）；
   - 同测试还要求保留 `.pk-collapse` 折叠按钮行为（`▾`/`▸` + `aria-label`）、页面草稿切换保留、以及 `480px` 窄屏下零横向溢出（`scrollWidth - clientWidth <= 1`）。

---

## 1. 「原型主模块 + 侧边栏其他收纳桶」信息架构映射

按用户要求：**全面采用 V3.5 的视觉与导航结构；原版有而原型未单独设计的页面、功能与开关，统一收入侧边栏「其他 / 待整理」分类，确保零功能丢失且随时可继续整理。**

| V3.5 侧边栏分组 | 对应页面碎片（保留原 ID 与真实 API 绑定） | V3.5 视觉呈现方式 |
|---|---|---|
| **概览 · 运行总览** | `overview`（**新增真页面碎片**） | 角色 Hero 卡 + 6 项系统健康度 + 4 KPI 指标卡 + 调用/活动趋势与近期事件时间线 + 快捷入口（复用 `/admin/control-center/effective-state`、`/status`、`/observability/*`） |
| **核心能力 · 角色与人格** | `character`、`lorebook`、`dream-settings`、`data-management` | 同组顶部横向 Tabs 切换；`character` 顶部 Hero 卡 + 关联跳转；表格/编辑区使用 V3.5 卡片栅格 |
| **核心能力 · 记忆中心** | `observe-vector`、`observe-prompt`、`observe-dream` | 同组 Tabs 切换；只读观测面板套用 V3.5 卡片与 `.tag` 状态徽标 |
| **核心能力 · Agent 工作台** | `sandbox-tasks`、`autonomy-settings`、`character-behavior`、`mcp`、`feature-center` | 同组 Tabs；`sandbox-tasks` 直接以 V3.5 指标卡+表格+右滑详情抽屉呈现；`character-behavior` 用 V3.5 `compact-directory` 目录行 + 抽屉/折叠组；`feature-center` 带顶部即时搜索过滤 + 开关列表 |
| **基础设施 · 模型与服务** | `model-routing` | 沿用 V3.5「当前生效方案 / 角色绑定与思考 / Presets 表格 / Routing Profiles（含 `sandbox_worker`）/ 多模态（VLM·OCR·`artifact_vision` / 生图 / STT / TTS / Embedding）」结构与抽屉编辑 |
| **基础设施 · 设备与连接** | `client-settings`、`owner-turn-api` | 同组 Tabs；`client-settings`（QQ/微信/桌面/手机/生活记账/Gmail）使用紧凑目录与开关行 |
| **基础设施 · 安全与凭证** | `vault`、`auth-tokens` | 同组 Tabs；V3.5 凭证表格、待填横幅与抽屉式新建/编辑表单；Owner 鉴权与 Token 管理 |
| **系统 · 系统运维** | `status`、`observe-runtime`、`logs`、`setup` | 同组 Tabs；系统健康、运行时快照、错误日志、首次配置与代理 |
| **系统 · 其他（待整理）** | `other`、`frozen-features`、`character-cleanup`（及未在原型主卡片显式展开的高级子项，如群聊仲裁、Stage、支出观测等） | **独立侧边栏分组「其他 / 待整理」**，集中承载所有原版已有但 V3.5 原型未展开的高级开关、实验功能与危险操作，保证全部写接口和开关 100% 可达、过 `test_admin_ui_route_coverage.py` |
| **系统 · 使用指南** | `guide` | V3.5 卡片式使用指南与全部页面导航索引（满足 `test_admin_navigation_ui.py`） |

> **如何同时满足“V3.5 简洁侧边栏”与 `test_admin_navigation_ui.py`？**  
> 在 `#admin-navigation` 中按上述 9+1 个模块分组渲染手风琴折叠组（`nav-group-header` + `.nav-group`）：主视觉只高亮当前展开模块的二级链接（或紧凑 `.navsub` 风格），其余模块默认折叠，点击模块即展开并跳转到该模块首页/首个 Tab。这样 **DOM 中每一个 `pages/*.html` 都有真实的 `a[data-page][data-action="goto"]`**，既 100% 通过 `test_admin_navigation_ui.py` 与 `admin_architecture_gate.cjs`，视觉上又保持 V3.5 的极简侧边栏！

---

## 2. 分批施工方案（推荐 4 个独立 PR）

### PR-1：前置门禁对齐 + V3.5 视觉 Token 与全局 Shell 外壳升级

1. **CSS 设计系统全面焕新**（不新增内联样式）：
   - 更新 [admin/static/admin-tokens.css](admin/static/admin-tokens.css) 与 [admin/static/admin-theme.css](admin/static/admin-theme.css)：
     - 亮色默认对齐 V3.5：`--pk-bg: #f5f6f9`、`--pk-surface: #ffffff`、`--pk-text: #202637`、`--pk-muted: #7b8496`、`--pk-border: #e7e9f0`、`--pk-accent: #5966c9`、`--pk-accent-bg: #eef0fd`、`--pk-radius: 13px`、`--pk-sidebar: #171b26`；
     - 暗色模式（保留 `data-admin-theme="night"` 与 `#admin-night-palette` 深灰/深紫切换兼容）对齐 V3.5 `.dark` 色板：`--pk-bg: #151923`、`--pk-surface: #202635`、`--pk-text: #e3e7f0`、`--pk-muted: #9ba6bb`、`--pk-border: #32394b`、`--pk-accent: #a4adff`、`--pk-sidebar: #131721`；
   - 更新 [admin/static/admin-v2.css](admin/static/admin-v2.css)、[admin/static/admin-components-v2.css](admin/static/admin-components-v2.css)、[admin/static/style.css](admin/static/style.css)：
     - 实现 V3.5 左侧 `244px` 深色固定侧边栏、Brandmark（SVG 轨道图标）、粘性 `68px` Topbar、面包屑、`Ctrl+K` 搜索框、Hero 渐变卡（`.modulehero` / `.heroidentity`）、`.metrics` 4 列指标卡、`.detailgrid` / `.modulecards`、`.switch` 胶囊开关、`.tag` 状态胶囊、`.drawer` 右滑抽屉、`.modalback` 搜索模态框与 `.toast` 提示条；
     - 同步确保 `480px` / `850px` / `1150px` 响应式断点下无横向溢出（`scrollWidth <= clientWidth`）。
2. **Shell 壳层升级（[admin/static/index.html](admin/static/index.html)）**：
   - 保留完整 `#auth-overlay` 登录遮罩（套用 V3.5 卡片视觉，保留所有现有 ID 与 `doLogin` / `#auth-language-select`）；
   - 左侧 `#admin-navigation` 改造为 V3.5 9+1 模块折叠导航（内含全部真实 `data-page` 链接，含新增 `overview` 与收口分组 `other`）；
   - 顶栏 `.admin-topbar` 升级为 V3.5 Topbar：保留 `#nav-back`、`#admin-theme-toggle`、`#admin-night-palette`、`#admin-language-select`，新增面包屑 `#admin-crumb`、`Ctrl+K` 搜索触发按钮 `#admin-search-btn`、系统健康铃铛按钮（点击跳转 `status`）与当前 Owner 徽章；
   - 新增 `#admin-command-modal`（`Ctrl+K` 搜索弹窗）与通用右滑抽屉容器 `#admin-drawer-backdrop` / `#admin-drawer`（均通过外部 JS + `data-action` 控制，零内联事件）。
3. **基础设施脚本增强（严格用 DOM API，不增加 `innerHTML` 计数）**：
   - 新增 `admin/static/js/admin-command-palette.js`（注册进 `INFRA_SCRIPTS`）：提供 `Ctrl+K` / 按钮触发的跨页面/跨开关实时搜索与直达；
   - 在 [admin/static/js/shared/page-lifecycle.js](admin/static/js/shared/page-lifecycle.js) 增加：
     - 模块同级横向 Tabs 条渲染（根据当前页面所属模块自动在 `.page.active` 顶部渲染 Tab 切换条，点击调 `goto()`）；
     - 同步更新面包屑 `#admin-crumb`；
     - 扩展 `ADMIN_PAGE_ALIASES`（保持既有别名兼容）。
   - 更新 [tests/admin_ui_versions_browser.cjs](tests/admin_ui_versions_browser.cjs#L52) 的背景色基线断言。

### PR-2：新增 V3.5「运行总览（`overview`）」真实数据首页 + 「其他（待整理）」收纳落实

1. **新增真实「运行总览」页面（`pages/overview.html` + 扩展 `js/overview.js`）**：
   - 注册进 [admin/static/index.html](admin/static/index.html)（设为主页默认落地页，替代原先一进来就是 `setup` 表单页）、[admin/static/js/admin-page-registry.js](admin/static/js/admin-page-registry.js)、[admin/static/pages/guide.html](admin/static/pages/guide.html) 与 [admin/static/i18n.js](admin/static/i18n.js)；
   - 全部接入真实只读接口（fail-open 降级，某接口超时不影响其他卡片）：
     - **角色 Hero 卡**：当前活跃角色、对话/梦境状态、自主活动开关状态、通道连接数（`/status`、`/character`）；
     - **系统健康度 6 宫格**：Agent Runtime、记忆与存储、Sandbox Worker、模型路由、MCP 服务、客户端通道（`/admin/control-center/effective-state` + `/observability/sandbox-tasks`）；
     - **4 张 KPI 指标卡**：沙盒/后台任务数、记忆索引规模、今日模型调用与兜底统计、Self-Pin 自唤醒待触发数（`/observability/api-calls`、`/observability/sandbox-tasks`、`/observability/self-wakeups`）；
     - **近期调用趋势折线图（纯 SVG DOM 创建，不用 `innerHTML`）+ 最近运行事件时间线 + 近期任务表**（点击可直达 `sandbox-tasks` 或右滑详情抽屉）+ **4 枚快捷跳转按钮**。
2. **「其他（待整理）」收纳落实**：
   - 将 `other`、`frozen-features`、`character-cleanup`（及未在 V3.5 主模块拆出专页的零散高级配置入口）统一归入侧边栏「其他 / 待整理」分组；
   - 在 `pages/other.html` 顶部增加清晰的分类导航卡片，列出收纳其中的高级项（高级运行参数、群聊仲裁、Stage 群聊、支出观测、冻结实验功能、角色删除与恢复），让每项一点即达且不丢失任何原有输入控件。

### PR-3：核心高频业务页 V3.5 抽屉化与卡片重排

在不改后端 API、不丢任何原有表单 ID 的前提下，按 V3.5 原型精细重构以下高频页面视觉与布局：

1. **Agent 工作台域（`sandbox-tasks`、`autonomy-settings`、`character-behavior`、`mcp`、`feature-center`）**：
   - [pages/sandbox-tasks.html](admin/static/pages/sandbox-tasks.html) + [js/sandbox-tasks.js](admin/static/js/sandbox-tasks.js)：顶部指标卡化、任务表采用 V3.5 `.tablewrap` 风格，点击任务改用 V3.5 **右滑抽屉**展示步骤时间线、错误码与产物预览/下载；
   - [pages/feature-center.html](admin/static/pages/feature-center.html) + [js/settings-feature-center.js](admin/static/js/settings-feature-center.js)：顶部保留/升级 `.featurefilters` 即时筛选框，开关行改为 V3.5 `.switch` 视觉并明确并列展示「配置值 vs 实际生效状态（effective）」；
   - [pages/character-behavior.html](admin/static/pages/character-behavior.html)：利用 [js/admin-design.js](admin/static/js/admin-design.js) 的渐进披露机制升级为 V3.5 `compact-directory` 风格分组卡片/折叠面板（保留原表单 DOM ID 与 `.pk-collapse` 契约）；
   - [pages/autonomy-settings.html](admin/static/pages/autonomy-settings.html)：按 V3.5 栅格整理总控预算、触发器、手机环境、例行来源与可用工具列表，并清晰展示 `self_wakeup`（Pin 自唤醒）状态入口。
2. **模型与服务域（`model-routing`）**：
   - [pages/model-routing.html](admin/static/pages/model-routing.html) + [js/settings-llm-routing.js](admin/static/js/settings-llm-routing.js)：套用 V3.5 `textRouting()` 的清晰分区布局——首屏顶部并排「当前生效路由方案」+「角色绑定与思考」，下方展示「Presets 连接表」、「Routing Profiles 用途分配表」、「`sandbox_worker` 专用路由高亮卡」、「多模态路由（VLM/OCR 含 `artifact_vision`、生图、STT、TTS、Embedding）」及「失败兜底观测」，编辑 Preset/Profile 沿用/美化为抽屉/模态风格。
3. **安全与凭证域（`vault`、`auth-tokens`）**：
   - [pages/vault.html](admin/static/pages/vault.html) + [js/vault.js](admin/static/js/vault.js)：待填写凭据横幅采用 V3.5 `.notice` 样式，凭证列表采用 V3.5 `.tablewrap` + `.tag` 徽标，新建/编辑表单支持在右滑抽屉打开（保留原有 `#vault-f-*` ID 不变）。

### PR-4：其余页面视觉对齐 + i18n 补全 + 全门禁与双端浏览器验收

1. **其余碎片样式统一**（统一套用 V3.5 `.card` / `.detailgrid` / `.fieldgrid` / `.tag` / `.btn` 类名与间距，保留全部现有 ID 与功能）：
   - `character`、`lorebook`、`dream-settings`、`data-management`；
   - `observe-vector`、`observe-prompt`、`observe-dream`、`observe-runtime`；
   - `client-settings`、`owner-turn-api`、`setup`、`status`、`logs`、`guide`。
2. **i18n 与缓存版本号刷新**：
   - 在 [admin/static/i18n.js](admin/static/i18n.js) 补齐 `nav.category.*`、`nav.page.overview`、`overview.v3.*`、`search.*`、`drawer.*` 等全部新增词条（中英双语对齐，HTML 无裸中文）；
   - 按 `AGENTS.md` Admin Static Asset Cache 规则统一更新 `index.html` 中全部 `?v=` 及 `core.js` 中的 `ADMIN_UI_FRAGMENT_VERSION`。
3. **全面浏览器视觉与回归验收**。

---

## 3. 整单验收标准

1. **静态架构与契约门禁全绿**：
   - `pytest tests/test_admin_architecture_gate.py tests/test_admin_static_split.py tests/test_admin_navigation_ui.py tests/test_admin_ui_route_coverage.py tests/test_admin_i18n_assets.py` 全部 PASS；
   - 核验 `innerHTML` 总数未超过 `MAX_TOTAL_INNER_HTML = 279`、各 JS 文件未超过 500 行上限、`index.html` 与 `pages/*.html` 零内联样式与脚本。
2. **浏览器黑盒与布局门禁全绿**：
   - 运行既有管理面浏览器验证套件（`tests/admin_navigation_browser.cjs`、`tests/admin_ui_versions_browser.cjs`、`tests/admin_components_browser.cjs`、`tests/admin_acceptance_browser.cjs`、`tests/admin_theme_boot_browser.py`、`tests/test_admin_status_ui.py` 等）；
   - 1440px 桌面端与 480px 窄屏均无横向溢出（`scrollWidth <= clientWidth`），`pageerror` 与静态资源 `404` 为零。
3. **人工启动本地服务实测（`AGENTS.md` Admin Static Asset Cache）**：
   - 清缓存硬刷新访问管理面板：验证登录态流程、亮/暗主题及调色板切换、中/英文切换、`Ctrl+K` 全局搜索直达、9+1 侧边栏与顶部横向 Tab 切换、「运行总览」真实接口加载、「云沙盒任务看板」步骤时间线与产物预览、「模型路由」`sandbox_worker` 卡片保存，以及「其他（待整理）」内全部原有页面与开关均可正常读写。
