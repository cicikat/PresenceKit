# PK16A 思考笔记退役 / PK16B 由角色设计整个空间

施工基线：独立 worktree，后端 9a29936、移动 b765de0 均含本地 PK15；桌面 8764b8f。本工单仅本地提交，不推送、部署、发版或操作真实数据。

## A. 只退役 toy_autogrow

- 旧链每个有写权限的回合都可入队，chat 路由判定、SKIP 不冷却，成功才追加 self/notes/思考笔记.txt。移除入队和假开关；旧队列保留无副作用消费，禁止请求、落盘与正文日志。
- 不处理已有笔记；保留原路径、读/导出通道、旧工具键、修订。AGENT.md、日记/周信/梦境/自主/长期承诺、PK15 关键词召回和库整理不属本次。
- 合成历史开启配置及积压任务，证明无请求、无新状态、原内容字节相同、能再读。回滚代码前保持旧全局开关关闭，避免恢复自动代写。

A 验收：Python 3.12.13；先复现 3 例失败（正常回复仍入队、旧任务与开启状态各请求 chat），修复后 self/旧键迁移、慢队列、原字节读取、开关与 i18n 等九组定向 pytest 共 76 项通过。未读生产配置、未测试运行中的旧进程；升级需重启进程。

## B. 空间整页视图

1. 内容与表现分离。原存储只加有界 view 元数据，沿用空间角色/用户和授权，不自动创建引用。现有 GET /spaces/{id} 仅返回有效发布版，未设计、引用变动、能力不符或失败回到原列表，原操作入口常在。草稿与发布隔离；乐观并发、验证绑定版本、历史有限、回滚重验。仅在授权空间工具中按需发现。
2. 整页声明式跨端与可校验 HTML/CSS 子集：服务端将后者编译到同一白名单，不开放脚本、链接和任意资源。契约为详情根对象 view_v1={version:1,revision:int,title:string,theme:"paper"|"night"|"forest"|"rose",columns:1|2|3,sections:[{title:string,items:[{item_id:string,preview:"title"|"excerpt"|"full",span:1|2|3}]}]}。按顺序编排，span 不超过 columns；移动紧凑布局单列。可选 accent 和 background 为 #RRGGBB，foreground 为 #RRGGBB；若提供 background 必带 foreground。默认标题仅露标题、点击打开；节选/全文采用原生元素能力，不把不可读内容塞进模板。未编排元素仍可经“全部内容”打开。
3. 交互只在有隔离和进程硬截止、无网络、无凭据、无文件及宿主桥的合规运行器内；优先实证离线 Three.js 首帧与交互。未达到条件不运行任何角色脚本，不把出图或工作台预检称为客户端支持，保持原生版/静态后备。
4. 合成样板与回归：信封点开读到末尾；保存→校验→发布→双端详情→冲突/回滚，失效引用、撤权、私稿与跨角色拒绝；离线 Three.js 首帧/交互及语法错、缺文件、超时降级。分别记录真实路由、组件、浏览器、真机范围。
5. 回滚：优先当前接口恢复原版，不改内容或权限；旧客户端忽略扩展。若回退代码，保留 PK15 私稿门控，避免回到未识别 private_draft 的旧读路径。

## 本地验收与边界

- 后端 A：1cc25d0576c006a2868b5ac7dc78fb867c67bc7e；B：391f807e30c46bd6f6b3d23af21c9282382f4290。草稿经过结构/引用/权限检查并返回分页预览，发布要传同一修订的回执。只接受文档中的三层模板和四种 CSS 声明，编译到原生组件；不是通用网页或脚本运行器。详情移除引用、撤销 self 授权或改版后重新判定。模板标题隐藏正文是呈现方式，并不收回已有原版空间访问权。
- 补测发现大版面回执被 2000 字符上限切断、非法草稿被工具层记录为成功；预览和 ID 索引改分页，失败进入 tool_failed 且活动不带设计正文。另修正 PK15 既有 attach_web_image 缺少两条管理端翻译，不改其行为。
- Python 3.12.13，最终组合 224 passed / 0 skipped：角色真实 dispatcher、临时目录、FastAPI desktop/mobile 令牌、私稿与越权、失效绑定、回滚、设计开关、双语、手机工具回执及原文件契约。可单跑 `python -m pytest -q tests/test_studio_views.py`。完整命令：

~~~powershell
python -m pytest -q tests/test_studio_views.py tests/test_studio_space_crud_tools.py tests/test_studio_space_files.py tests/test_studio_space_flag.py tests/test_studio_space_tools.py tests/test_studio_spaces.py tests/test_studio_library_moments.py tests/test_tool_activity_display.py tests/test_tool_discovery.py tests/test_tool_exposure.py tests/test_tool_schema_descriptions.py tests/test_tool_schema_portable.py tests/test_chat_artifacts.py tests/test_artifact_preview_contract.py tests/test_character_self.py tests/test_role_helper_stickers.py --tb=short tests/test_retired_surfaces.py tests/test_character_reference_and_review.py tests/test_admin_i18n_assets.py -rs
~~~

- 桌面 de2f5c9d99b5b058d2a7b2faed69d41db56a997a。Edge `node scripts/studio-view-browser.mjs` 从 StudioWindow 到合成 Tauri IPC：三列跨栏转单列、信封、原生编辑、无标题首行/产物 ID 隐藏、全部内容、撤权、回退。cf54bcc 版 Vitest 920 passed/10 skipped，TypeScript/Vite 通过；de2f5c9 修复后重跑 Edge 与 tsc 通过。旧组合预览脚本缺历史 previewChatMedia mock，仅在临时副本补齐后复跑通过。
- 手机 e12cdc0eedb23d9582d05430893e5d602347159d。Flutter 定向 20 passed 和 analyze 清洁；`flutter test --no-pub test/studio_designed_space_test.dart` 可复跑 320px 从 StudioHub/详情页经 Dart transport 到合成回环 HTTP 的单列、阅读、原版回退和切角色。
- Three.js：桌面 bd19594，依照 browser-sidecar/PK16-THREE-FIXTURE.md 运行离线可信样例自检。首帧 5468 前景像素，点击后 5397 像素变化；拦截外网/内部接口/本地文件，坏依赖、抛错和死循环回退，6.02 秒硬终止无残余进程。仅开发样例，未给双端开放 JS/Three.js；实际用户代码、硬件 GPU、真机、已安装桌面窗口、生产及线上模型均未验证。没有推送、部署或安装。
- 管理端：node tests/admin_architecture_gate.cjs、node tests/admin_copy_i18n.cjs、python tests/run_admin_browser.py 通过（最终版 10 个浏览器脚本，含 93 个二三级页面和 17 个抽屉的 1440/480 宽度回归）。

## PK16C 自由项目与文件预览（追加，先写后建）

基线 25dfbb5 / de2f5c9 / e12cdc0。不推送、部署、发版或访问真实内容。

- 复用角色空间和 revision，增加可选自由项目模式。只能从本空间明确指定的文本文件构造快照，入口 HTML、相对文件和离线 Three 核心；单文件聊天和空间预览自动按单文件处理。脚本错误、绑定变化和无能力保留静态/原版，不把普通无设计空间改成网页。
- 不让不可信脚本在宿主执行。Windows 单独 Chromium 临时沙箱、固定资源清单、无宿主 API/网络、硬截止与内存上限。宿主只接像素，转发有限的页面交互。隔离失败、缺依赖与崩溃必须明确降级；不绕过 CSP，不增加任意命令能力。未具备隔离能力的平台只做安全阅读。
- Studio、聊天共用大预览、标题栏小下载图标、遮罩/X/Esc 关闭、焦点与可滚动末尾、细滚动条。去除大按钮堆、源码切换与常驻脚本说明。手机对应改善预览。
- 合成篇章/组件自测：空间和聊天两入口打开非真实长信，读末行并退出；离线相对依赖、DOM 交互与 Three 首帧变化；拒绝越权引用、外部请求/宿主协议和缺资源，异常/超限/超时可退回。分别报告客户端、IPC、浏览器运行器、真机实测边界。回退时回到上一份有效 PK16 版面/静态阅读，不改原件。

### 追加：桌面角色头像

只改桌面角色头像，不碰网页和个人头像。优先真图；缺失、加载中、坏图时显示角色名首个完整字素，无角色为 A。独立提交；验证角色栏、聊天和切换，以及中文、拉丁和组合字素。

## PK16C 本地验收记录

- 后端 64d4685，工具与 HTTP 合成身份测试 tests/test_studio_projects.py、tests/test_studio_views.py 共 12 项通过；连同退役、角色授权、国际化、工具发现、角色自身文件和空间等 227 项通过。契约见 docs/contracts/three-repo/desktop-v5-studio-and-capabilities.md §3.2。项目回执是清单核验，不声称服务器运行了作品。
- 桌面 1e39d72（含头像 eeb095e）。TypeScript、Vite、结构检查通过；Vite 仍有大包提示。Vitest 935 通过、10 跳过（PRESENCEKIT_PROTOCOL_FIXTURES 指向同线后端 tests/protocol_fixtures/v1）。独立 ESLint 检查缺本地 eslint 包，未执行成功。没有 GitHub CI 结果。
- Edge 合成数据入口：node scripts/character-avatar-browser.mjs；node scripts/studio-view-browser.mjs；node scripts/file-preview-contract-browser.mjs。覆盖头像、长信折叠/全文、长文滚动、图标下载、焦点恢复与原生降级。静态 HTML 仍为不透明无脚本 iframe，焦点进入正文后 Esc 不会跨域传出，X/遮罩可退出。
- 离线交互：node scripts/space-preview-real-entry.mjs 仅替换 Tauri 传输，实际 React 窗口→打包 Windows worker，Studio 首帧 6310 模型像素，点击后 4565 像素变化，中文相对 JS/CSS、离线 Three r185、切回等待撤权、聊天点击、坏脚本退回长文末尾和宿主无外部请求通过。python scripts/check-space-preview.py --packaged 严格模式通过，独立场景 5591 模型像素，点击改变 4021，长信末尾及 7 项异常降级通过。构建方式见桌面 browser-sidecar/PK16-SPACE-PREVIEW.md。
- Windows 原生层另验：cargo check --offline 通过；PK_SPACE_PREVIEW_RESOURCE 指向含 browser-workbench 的隔离资源目录，在编译后的应用库测试二进制运行 offline_preview:: --include-ignored --test-threads=1，4 项全过（实际 Job + Chromium 沙箱，含越窗/过期令牌拒绝、挂死回收）。这两套是分别验证的实际渲染器与原生层，非真实 Tauri 安装包端到端。
- 手机 5f2a1b1，Flutter 22 项通过，analyze 无问题。两入口均为安全阅读，不执行 JS；未测 Android 真机、未构建 APK。未验证 macOS、实际安装窗口、真实角色和线上服务。全程仅本地，未推送、部署、安装或发布。
