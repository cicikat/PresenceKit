# 管理面板审计 v2 · 04 锁住编辑角色

**阶段 R：先复现，不改产品。** 隔离基线 `a2e0cb5b825d3ddfb2b96899b29034974cc482c4`（含 PK-23B、24、25）；等 01 的路径与热重载验收后再施工。禁止直接合入此红测提交。只在临时目录生成两张公开测试卡 A、B 和一次性身份；不接触用户配置、真实清理、服务或模型。

## 可复跑门槛

使用后端测试环境，第二条另需 Playwright 与 Edge 或 Chromium：

```powershell
python -B -m pytest --tb=short -q tests/test_admin_p0_04_editor.py
python -B -m pytest --tb=short -q tests/admin_p0_04_browser.py
```

- 首条 10 失败、1 通过，均为预期行为断言。直接挂真实管理应用，TestClient；临时配置和角色目录，基线两处 CONFIG_FILE 常量指向同一临时文件以排除 01 的干扰。旧清理、画像保存和时间事实记账换成无写入替身。
- 第二条 6 失败、1 通过。Windows 沙箱无法启动 Edge，独立无头 Edge 复跑。由 `/` 登录，点全局搜索、页面、选择器及原控件；同源请求用 TestClient 送真实 FastAPI 根页、静态资源、鉴权及目标接口，未启动公网监听；非目标看板返回空响应，外站请求拦截。这不是线上全链验收。
- 1440、480、360 CSS px 均重现两种误写（不是 6 种缺陷）。1440 下保留 A 请求，到 B 已显示才返回，再模拟 A 503，这两次均保持 B。未声称页面所有慢请求均安全。

## 读写及生效核对

|入口 / 字段|读取 → 写入与生效点|基线断言 / 处置|
|---|---|---|
|功能中心 `/settings/feature-flags` 的 `char_id, flags.session_working_memory_anchor`|全局默认及角色覆盖；`session_working_memory_settings` 逐卡解析|API：查询 A、正文 B 误改 B；查询 A 未带正文目标误改全局，A/B 继承同变；旧修订可覆盖新值。对照：显式正文 A、运行 B 时只有 A 改，回读与消费者均一致。保留 PK-24。|
|功能中心表情包 `/sticker-config` 的 `enabled`|全局 → 全局；`settings_misc.update_sticker_config` 写临时 YAML 并触发重载|浏览器：编辑 A 仍可点击，原为 false 的全局值变 true。需改共享项在角色页只读，提供全局入口。未调用真实表情服务。|
|梦境 `/dream/settings` 的 `scenario_injection_mode`|角色 → `dream_settings.load/save`；仅下一场剧本梦|浏览器与 API：在 A 读取，切运行 B，原表单修改了 B。查询 A、正文 B 或无正文目标都写 B；旧修订可覆盖新值。显式正文 A 写对。已有“下一场”提示，保留；未启动真实梦境。|
|旧画像重置 `/users/{uid}/profile`|GET 返回 A，PUT 送往 `user_profile.save`|仅 API，未绑定的旧表单切换后目标为 B。无实际保存。|
|旧短期清理 `/memory/{uid}/short-term`|GET 返回 A，DELETE 送往 `short_term.clear`|仅 API，替身收到 B。|
|旧全部清理 `/users/{uid}/memory`|画像 GET 返回 A，DELETE 送往 `short_term.clear, user_profile.clear`|仅 API，两替身收到 B。|
|角色快速切换 `#feature-flag-context`|编辑选择 → `setFeatureFlagContext`；已有请求序号|浏览器：迟到、失败对照均绿；不重写原有防护。|

## 下一阶段边界

- `docs/contracts/three-repo/settings-scope-matrix.md` 约定角色覆盖优先、共享项不得伪装角色写。旧文档对“无目标”用活动角色兜底，无法证明原读取对象；需区分显式全局、明确角色、旧调用，核对三端和现有直接调用。旧“只接线 4 项”过时，PK-24 后登记已为 6 项，不在 04 重做 05 的消费者。
- 目标：保存绑定读取时实例、角色及修订，冲突不覆盖草稿。旧接口仅允许原对象或明确拒绝。双编辑回归以标准 ETag / If-Match 为候选，若采用不同修订载体应跟随真实契约，但不得削弱防止旧表单覆盖的断言。
- `index.html` 有旧清理按钮，`status-users.js` 存在 `openMemModal` 定义，未发现静态调用方。没有证明普通用户可从主导航进入，不新建删除入口。其他共享项、工具状态表与角色选择、梦境预设只做静态登记，不把本次两项浏览器复现外推为全面验证。
- 01 通过后补实际绑定、刷新、冲突草稿、其它共享项与状态表、独立问卷及主题/键盘/宽度、兼容与架构门槛；本阶段无产品改动、推送、部署。撤回仅需丢弃隔离分支上的测试和本记录，无数据迁移。

## 阶段 B：后端编辑边界

- 在已验收 01 的本地 `d4df00e4`（产品 `cc92ae23`）上重放红测为 `41b07167`。保持 01 的写入、重载、失败回执及原有鉴权。只在 API 读写点增加目标选择和条件提交，不改模型、工具授权和 PK-24。
- `admin/editor_binding.py` 统一编辑修订：实例进程、配置来源、资源种类、所有者、目标角色、当前相关数据合成不透明 ETag。已带 If-Match 的旧草稿在实例/角色/值变化后返回 412，不能进入保存逻辑；进程重启需重读，不能用作鉴权。无历史令牌库或配置迁移。此处防止过期表单覆盖，不宣称提供跨进程事务锁。
- 查询和正文角色矛盾拒绝；明确角色的旧客户端仍可直接做非清理修改。功能开关无角色的旧式全局保存维持原契约；携带角色修订却漏传角色必冲突。梦境和画像 HTTP 写入目标缺失拒绝；两项旧 DELETE 要求目标及相应修订，合并清理需要画像与历史两份。普通 Python 内部调用保留旧签名语义；移动端现有 dream_controller 调用将选中角色传给 dream_api。未改客户端。
- 状态表请求可传验证过的编辑角色，未传保留原有运行对象。新测试用替身记录投影参数；真实前端读写另验。
- 重跑测试文件 `test_admin_p0_04_editor` 初版 + `test_feature_flag_character_scope`、`test_dream_settings_ownership`、`test_admin_users_profile_scope`、`test_dream_ui_endpoints`、`test_temporal_facts`：75 通过。专项新增跨角色/进程、状态与清理替身四例后该文件 15/15 通过，不叠加计数。未实际清理。仅局部代码及测试，无数据库修复。

## 阶段 C：界面闭环

- 功能中心：编辑选择器旁独立标出运行角色。角色页及换角等待期锁住非角色开关、共享预算和工具全局设置，保留原本故障/冻结项的禁用状态；点“编辑全局默认”回到全局。角色开关与恢复继承复用当前读取的修订；状态投影请求按编辑角色查询，不把运行状态误作其他角色已运行。旧响应代际检查保留。
- 梦境：一次读取绑定角色和编辑修订，预设选择、剧本注入模式共享条件写和回执。显示编辑角色、运行角色和下一场生效；不动当前梦或公用素材 CRUD。修订冲突保留草稿，状态提示不再被静态说明覆盖。
- 旧画像/短期历史：未新增菜单或恢复隐藏按钮。原有处理函数只接受同一弹窗同一对象的有效回读；清理需匹配的修订，全部清理要两种回读均已核对。旧入口可达性仍未证实。新增安全测试只在替身上断言目标；既有短期/画像单测另在 pytest 临时目录读写自造数据。
- 初次红测变绿：7/7 Edge；追加冲突与状态查询、共享禁用与切回后 9/9。PK-17 `admin_save_identity_browser.cjs` 新增角色页工具、预算禁用及显式回全局后草稿仍为 31 的断言；保留全部原断言。1440/480 均通过，单项保存滚动分别 7454→7454、12680→12680，PUT + GET 两个请求。此项沿用原测试的模拟网络，不替代真实页面与 TestClient 专项。
- 全量定向 18 文件初验 296 passed（含 01 回执、PK-24、管理鉴权、角色、梦境、画像、状态与架构）。增补“角色修订但漏目标不能写全局”和“迟到状态表不覆盖新角色”后再验。

## 阶段 V：本地验收

`7e54fd10` 上扩展定向 297/297；Edge 10/10（1440、480、360，含晚到状态表、二次保存、412 保草稿和下一场）。最后将旧“清空画像”整表重置也限定为必须带画像修订，显式目标普通小字段修改仍兼容；该补充后重点复跑编辑器、时间事实、画像三个文件 37/37。不是 334 个独立用例。

```powershell
python -B -m pytest --tb=short -q tests/test_admin_p0_04_editor.py tests/test_feature_flag_character_scope.py tests/test_dream_settings_ownership.py tests/test_admin_users_profile_scope.py tests/test_dream_ui_endpoints.py tests/test_temporal_facts.py tests/test_admin_memory_short_term_scope.py tests/test_global_effective_state_overview.py tests/test_settings_feature_flags.py tests/test_admin_persistence_receipts.py tests/test_admin_i18n_assets.py tests/test_dream_preset_decoupling_ui.py tests/test_dream_scenario_editor_ui.py tests/test_pk24_anchor.py tests/test_pk24_cleanup.py tests/test_admin_config_control.py tests/test_admin_architecture_gate.py tests/test_sec_auth1.py
python -B -m pytest --tb=short -q tests/admin_p0_04_browser.py
python -B -m pytest --tb=short -q tests/test_admin_p0_04_editor.py tests/test_temporal_facts.py tests/test_admin_users_profile_scope.py
node tests/admin_architecture_gate.cjs
node tests/settings_center_ui.cjs
node tests/admin_users_loader_check.cjs
node tests/admin_copy_i18n.cjs
$env:PK_TEST_CHANNEL='msedge'
node tests/admin_save_identity_browser.cjs
```

Node 脚本均通过，架构 35 fragments / 73 scripts / innerHTML=248 / html_on=37，不提高门槛上限。需项目 acorn 与 Playwright；本机 Node 的 Playwright 用 Python 测试环境所带同版 driver/package，通过临时模块别名解析，不写入项目。独立问卷由 02 负责，本卡没有重跑其入口。未覆盖全部设备、主题、键盘或视觉排版验收；未用真实角色、真实账号、外部服务、在线部署或模型。回退可在集成前不收本分支，合入后按逆序撤销 04 的文档、面板与接口，保留 01 和 PK-24；无生产数据操作。
