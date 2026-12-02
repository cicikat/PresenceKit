# PresenceKit：架构防漂移与管理面板前端重构工单

日期：2026-12-02  
仓库：`cicikat/PresenceKit`  
基线：`5c712c3`（PR #100，T7-C.1 收尾完成后；T8 PR #83 / T9 PR #84 已合并）  
状态：待执行（按 Phase A → B → C → D 顺序分 PR 推进，每阶段独立交付验证）

---

## 0. 背景与总策略

当前仓库后端主链（`tool_runtime`、`owner_chat`、`dream` 子路由、`T7-C` 主召回切换、`T8`/`T9` 清理）已基本完成，且已有 CI `architecture` job（`scripts/check_architecture_debt.py` + `tests/test_ar02_dependency_directions.py`）保障单向依赖边界。

下一阶段的核心痛点集中在**管理面板前端**及**局部新增防漂移盲区**：
1. 管理面板仍保留“旧版 67 个碎片页 ↔ 新版聚合页”双模兼容，导致 [admin-page-layout.js](admin/static/js/admin-page-layout.js) 通过运行时注释锚点与 `move()` 物理搬运 DOM；
2. [observability.js](admin/static/js/observability.js)（约 2428 行 / 149.7 KB）、[settings.js](admin/static/js/settings.js)（约 1537 行 / 82.7 KB）、[settings-center.js](admin/static/js/settings-center.js)（约 692 行 / 62.3 KB）高度膨胀，全局导出与 `innerHTML` 拼接密集；
3. [style.css](admin/static/style.css) 存在大量机械提取的 `.admin-inline-004` ~ `.admin-inline-210` 编号类（全仓约 518 处引用）；
4. CI 目前的 `browser` job 重点锁死“旧/新双版兼容性”，缺少**防止前端再次长成史山的静态 AST 门禁**。

**核心执行顺序**：
> **先补后端防回退与前端黑盒护栏（不锁死待拆结构） → 正式下线旧版管理面（冷门独有模块去重后统一放入「其他」兜底页） → 拆前端巨型 JS 与清理编号样式 → 边拆边落前端 AST/静态强制门禁并接入 CI。**

**总禁令（贯穿全部阶段）**：
- 本工单只改后端门禁与管理面板前端，不改动桌面端（`Emerald-client`）/手机端协议与真实生产数据；
- 不得通过删除业务断言、降级安全校验或放宽 CI 门禁来换取绿灯；
- 每阶段独立提交、独立测试并按 `AGENTS.md` 默认规则合并 `main`。

---

## Phase A：防漂移补漏 + 前端拆前黑盒护栏（独立 PR 1）

> **目的**：先把已完成的 T7-C/T8 成果焊死防回退，同时给前端补足“黑盒交互基线”，确保后续删旧版、拆 JS 不会悄悄把页面功能拆坏。**本阶段不锁死前端内部文件拆分或 CSS 类名。**

### A.1 后端防漂移门禁补全
1. 在 `tests/test_ar02_dependency_directions.py` 增补 T7-C / T8 防回退静态扫描（风格同 `test_t6_retired_tool_configuration_cannot_return_to_runtime`）：
   - 先核对当前 `main` 上 T7-C 与 T8 已实际删除的准确符号/模块名；
   - 禁止 `core/`、`admin/`、`channels/`、`main.py` 重新导入或调用已退役入口（如 `event_shadow_recall`、`event_retirement`、已删除的旧召回/包装入口）。
2. 为尚未拆分的后端大单文件设立“只增不减禁止膨胀”体量上限测试（软刹车，防止继续往里面塞新功能）：
   - `core/prompt_builder.py`（当前约 1792 行）
   - `core/memory/fixation_pipeline.py`（当前约 2296 行）
   - `admin/routers/settings_llm.py`（当前约 1433+ 行）
   - `core/autonomy/runner.py`（当前约 1452+ 行）

### A.2 前端拆前黑盒行为护栏
1. 运行当前 `python -m tests.run_admin_browser` 与 `tests/test_admin_static_split.py`，记录基线结果。
2. 检查即将大拆的页面（`observability-*`、`model-routing`、`character-behavior`、`setup`、`character`、`tools`、`mcp`），对缺乏真实交互覆盖的关键操作补充**纯黑盒 Playwright 用例**（只依赖可见文本/控件语义/提交后的 HTTP payload 与状态提示，不绑定 JS 文件名或内部函数名）。

---

## Phase B：下线旧版管理面 + 拆除 DOM 搬运 + 建立「其他」聚合兜底页（独立 PR 2）

> **目的**：彻底砍掉 `legacy / new` 双版包袱和运行时 DOM 搬运层，让每个页面重新成为独立清晰的静态/组件单元。

### B.1 67 个页面全量盘点与「其他」兜底页归拢（必须先盘清再去重）
1. 逐一核对 `admin/static/pages/*.html`（当前 67 个 fragment）、`admin/static/index.html`（含带 `hidden` 属性的入口）以及 `admin/static/js/admin-page-layout.js`：
   - **已在当前新版聚合页有归宿的模块**：直接把其卡片/表单内容静态合并（或通过标准组件挂载）到目标聚合页（`character-behavior`、`model-routing`、`data-management`、`status`、`observe-prompt`、`observe-vector`、`observe-dream`、`feature-center`、`auth-tokens`、`frozen-features`、`client-settings`、`setup`），**彻底取消从隐藏 fragment 物理搬运节点的做法**。
   - **去重筛选后的冷门/边缘模块**：凡核对后发现**仅在旧版可见或新版缺少直观入口**（且确非已被新版完全替代/废弃）的功能卡片或冷门页面（含部分 `hidden` deep-link 页面或独立小工具），**不要为它们逐个开一级导航菜单**；在完成去重（确认与现有新版页面不重复）后，统一收拢进一个新增的 **「其他」（`other` / `misc`）聚合页面**（在左侧导航底部或「排错与管理」放一个入口，内部按折叠卡片收纳）。
   - **明确随旧版移除的纯旧 UI 残余**：如 `model-routing.html` 中标记 `admin-legacy-only` 且在新版已有对应区块/替代引导的旧标题与旧跳转按钮、`tools.js` 中 `if (AdminUI.version === 'legacy')` 的原始 JSON 降级渲染分支。

### B.2 拆除双版本切换与运行时 DOM 搬运
1. 移除 `admin/static/index.html` 顶栏 `#admin-ui-version` 下拉框，以及 `ui-version-boot.js`、`ui-version.js`、`localStorage['presencekit_admin_ui']` 与 `admin-ui-version-changed` 事件链。
2. 拆除 `admin/static/js/admin-page-layout.js` 中的 `move()` / `restore()` / `<!-- page-layout-origin -->` 注释锚点逻辑；若彻底完成静态归位，则下线 `admin-page-layout.js`（或仅保留纯页面内辅助，不再跨页搬 DOM）。
3. 清理 `admin-page-registry.js`、`admin-page-data.js`、`scheduler.js`、`settings-center.js`、`tools.js` 中所有 `AdminUI.version === 'legacy' / 'new'` 条件分支，以及 `admin-components-v2.css` / `admin-theme.css` 中的 `.admin-legacy-only` 与 `#admin-ui-version` 样式。
4. 清理不再被直接跳转使用的冗余空壳 fragment，确保 `index.html` 占位符、`pages/*.html`、导航链接与 `AdminPageRegistry` 一一对应。

### B.3 同步迁移前端浏览器验收契约
- 更新 `tests/run_admin_browser.py`（移除 `ADMIN_UI_TEST_PHASE = "all"` 双版切换前置）、`tests/admin_ui_versions_browser.cjs`、`tests/admin_module_layout_browser.cjs`、`tests/admin_navigation_browser.cjs`、`tests/admin_ui_business_browser.cjs`：
  - 不再测试“切回 legacy 再切回 new”；
  - 改为验证：**唯一新版布局下所有功能页与「其他」兜底页全部正常加载、无 404/控制台报错、窄/宽屏无溢出、表单保存 payload 一致、所有原旧版有效功能在新版或「其他」页均可达**。
- 同步更新 `docs/refactors/ar03-admin-components.md` 与 `docs/feature-control-surface.md` 中相关页面归属说明。

---

## Phase C：前端巨型文件拆分与样式去噪（可按域分 2–3 个 PR）

> **前提**：Phase B 已拆除双版 DOM 搬运，此时每个页面域已拥有清晰独立的 DOM 边界。

### C.1 拆分 `admin/static/js/observability.js`（当前约 2428 行 / 82 个 API 端点）
- 按功能域拆为独立脚本（具体命名以 `admin-page-registry.js` 归属为准），例如：
  - `observe-memory.js`（记忆检索、事件证据、摘要、巩固档案）
  - `observe-autonomy.js`（自主活动、自管理、调度运行与工具）
  - `observe-prompt-debug.js`（Prompt 检视、消融、梦境 Prompt、探针调试）
  - `observe-runtime.js`（运行状态、信号、工具追踪、API 契约、视觉/消费）
  - `observe-listening-mood.js`（听歌、情绪与花园、隐性状态）
- 彻底清理历史挂在 `window.*` 上的全局函数（如 `window.saveAutonomyCard`、`window.loadObserveAutonomy` 等），统一通过 `js/shared/events.js`（`data-action`）与 `AdminPageRegistry` 注册。

### C.2 拆分与去重 `settings.js`（约 1537 行）+ `settings-center.js`（约 692 行）
- 按设置域拆分独立文件（例：`settings-llm-routing.js`、`settings-vision-image.js`、`settings-auth-network.js`、`settings-feature-center.js`、`settings-role-bindings.js`、`settings-conversation-thinking.js`）。
- 重复的表单构建、状态提示、保存锁逻辑统一收敛到 `admin/static/js/shared/`（`form-editors.js`、`api-client.js`、`feedback.js`、`modal.js`）。

### C.3 清理 `admin/static/style.css` 机械编号类
- 盘点全仓约 518 处 `.admin-inline-004` ~ `.admin-inline-210` 引用（以及部分仍残留在 JS 字符串拼接里的 `style="..."`）。
- 将重复度极高的布局/间距/输入框/预览框样式收敛为 `admin-tokens.css` 与 `admin-components-v2.css` 中的**语义化组件类**，逐批删光 `style.css` 末尾的 `.admin-inline-*` 垃圾区（保持 CSP 合规，零 `<style>` 与内联 `style` 回归，除非动态进度条等明确受控场景）。

---

## Phase D：落地前端静态架构强制门禁（与 Phase C 同步完成并挂入 CI）

> **目标**：像后端 `test_ar02_dependency_directions.py` + `check_architecture_debt.py` 一样，用仓里已安装的 `acorn`（参考 `tests/admin_dependency_index.cjs`）把前端架构规矩焊死在 CI 里，防止以后再长回来。

### D.1 新增前端架构门禁脚本（接入 CI `architecture` / `browser` job）
建议新建 `tests/admin_architecture_gate.cjs`（及对应 pytest 入口或直接由 CI 调用），强制检查以下规则：

1. **单文件体量与职责上限**：
   - 域 JS 文件行数上限（例如新/已拆分文件 `<= 500` 行，禁止单文件同时覆盖超过约定数量的无关页面域）。
2. **禁止全局污染与非法内联**：
   - 除 `js/shared/` 与明确注册的全局服务外，禁止域 JS 向 `window.*` 挂载业务函数；
   - 禁止 `index.html`、`pages/*.html` 与新 JS 引入内联 `onclick=`、`onload=`、`<script>`、`<style>`。
3. **禁止跨页 DOM 私有耦合**：
   - 禁止域 JS 跨页面直接操作不属于本域 fragment 的 DOM ID（跳转只走 `goto()` / registry；共享能力只走 `js/shared/`）。
4. **“只减不增”前端债务账本**（参考 `scripts/check_architecture_debt.py`）：
   - 禁止新增任何 `.admin-inline-\d+` 编号类名（存量清空后直接设为零容忍）；
   - 禁止新增未经过 `escapeHtml` / 安全构造辅助的裸 `innerHTML =` 字符串拼接（存量只减不增，最终推动迁移到安全 DOM 构造）。
5. **契约与缓存版本号一致性**：
   - 保留并强化 `test_admin_static_split.py`：每个 `pages/*.html` 都有唯一导航可达性（含「其他」兜底页）、唯一 `AdminPageRegistry` loader、无 404 静态资源、无未声明脚本加载顺序漂移。

---

## 附录：暂不纳入本工单的后端后续备忘

前端拆分与门禁落地后，若仍需继续压缩后端剩余复杂度，可再单开一张后端专项重构工单（勿与本单混做）：
1. `core/prompt_builder.py`（1792 行，`build()` 40+ 参数）→ 拆为 PromptContext DTO + 分层组装器；
2. `core/memory/fixation_pipeline.py`（2296 行）→ 按 `capture` / `midterm` / `episodic` / `identity` 拆模块；
3. `admin/routers/settings_llm.py`（1433+ 行）→ 按 `chat` / `vision` / `image_gen` / `stt` 拆路由。
