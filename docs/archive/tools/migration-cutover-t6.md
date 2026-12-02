# T6：工具暴露配置切断（2026-12-01）

**当前状态：T6 代码已通过 PR #69 合并，用户后续授权的 VPS 程序部署已完成。**
写入准入及加载失败工具面后续修复见 [T6.1](migration-cutover-t61.md)；该后续源码本轮不重新部署。
配置迁移和程序上线分开记录；下文配置迁移阶段的“未部署”是历史检查点，最新上线证据见文末。

## 交付范围

源码只消费 `tool_exposure.path_a/path_c` 与角色分路字段；删除
`tool_loop.categories/exclude_tools`、`presence_ext.tool_categories` 的运行时读取及
`expand_legacy_categories`。旧字段现在报 `ToolExposureConfigError`，配置加载、角色加载和
暴露解析共同校验；不会把配置错误吞成角色加载失败再开放全局工具。
显式块中的非法类型、null 分类、空名称及未知字段报错；未配置的可选新字段仍采用
解析器定义的正式默认值，不读取旧字段。`info` 只表示本类。

管理面 `/settings/tools`、`/settings/tool-loop` 和 self-management 使用同一新根。
既有 HTTP categories/exclude_tools 字段保留为分路配置投影，不再产生旧 YAML。
非法保存返回 422，文件不变。原 owner-only 管理权限、token scopes、角色授权、MCP、
动态模型 preset、设备授权、relay、执行时撤权、预算、取消和提交终态没有新增授权。
owner-input 旧策略在 Path A 只有 info/memory，Path C 原来另有 info 展开；现分别冻结
两组显式分类传入准备与生成阶段，不用共同扩大的白名单改变 Path A。

两张 bundled 示例卡及 config.example 已转换。注册表、执行器及 provider 协议没有复制，
没有新增 facade 或运行时转换器。离线迁移脚本不能被 core/admin import；旧分类读取、
扩展及已识别旧写入方式由现有 AR-02 AST 套件阻止重新引入。

## 真实配置清单与执行

本机与既有 VPS 各核对 1 份配置、11 张最终 authored 根中的 JSON 角色卡，各有 4 个
文件需要转换；bundled 模板另计。未扫描历史备份或把 `.bak` 当作运行时角色卡。
清单使用本次 T5 完成后的文件 SHA-256，apply 前重新比较，不复用旧迁移 manifest。
私有正文、角色清单、绝对路径、密钥及完整 manifest 仅保留在可信私有目录，不入库。

在源码基线 `ca04b2eb53fb1cfe7c2c4b8dacf505193df2f2f9` 的旧解析器与新解析器之间，逐一比较两套真实配置的 global + 11 个角色、
两条路径，共 48 个组合：categories（含顺序）、tools、exclude_tools 全部一致。
旧 info 展开仅在一次性转换时固化成 self/schedule/life/qzone 的显式名单；
旧全局和新块并存时保留旧解析器的分类优先级及 excludes 并集，不自动提权。

本机和 VPS 均已按 manifest 转换并保留逐文件原始字节。VPS 12 个源/目标文件和对应
备份逐项回读校验通过，服务保持 active，无重启；鉴权设置查询 HTTP 200，Path C 与
转换后的配置一致。本次只写上述配置/角色卡，未改记忆、
对话控制库、归档、scope/token、其他 authored 资产或客户端；未部署程序或正式发布。
VPS 原程序仍有旧 reader/writer，源码切断上线须另行授权部署；部署前必须复查文件哈希，
若旧管理面又写回旧字段，重新生成清单并核对，不能直接拿本报告作为线上切断证明。
服务器旧 DEPLOYED_COMMIT 标记不是 T5 私有 overlay 的完整程序版本证明。

## 一次性操作与恢复

在不与配置编辑器/角色上传并发写入的窗口操作。明确列出每个配置和当前正式 loader 消费
的每张角色卡，不递归迁移整个安装目录。工具默认只 dry-run：

```bash
python scripts/migrate_tool_exposure.py --config config.yaml --card userdata/characters/cards/<char_id>.json --manifest <私有清单.json>
python scripts/migrate_tool_exposure.py --config config.yaml --card userdata/characters/cards/<char_id>.json --manifest <私有清单.json> --apply --backup-dir <新的私有备份目录>
```

多份文件重复 `--config` / `--card`。先形成全部计划再写入；manifest 不一致立即退出。
每个原件先保存，备份目录在 POSIX 上为 0700；替换使用同目录临时文件、fsync、源字节
二次检查、原 mode/owner/group 和原子 replace，最后核对 SHA-256。多文件不是全局事务；
若中途失败，按 manifest 的 before/after 与备份确定已完成部分，禁止盲目重跑。

恢复是显式离线操作：确认当前目标 hash 等于 after，备份 hash 等于 before 后恢复对应
编号原件并核对 before；若文件另有编辑先人工裁决，不覆盖后来修改。回滚配置时同时回滚
到对应程序版本，新程序会拒绝恢复后的旧字段。原件和历史备份保留，不作为运行时 fallback。
此工具仅供本次旧语义切断；后续刻意编写的 info-only 新策略不应再次运行旧语义转换。

## 验证证据

- Windows / Python 3.12.13，首批工具循环、角色、管理面、配方与模板：130 passed。
- 扩展工具/权限/MCP/预探针/self-management/停止/架构：347 passed、2 failed；失败为
  旧 info 展开预期和新增校验导致的清单行号偏移。随后修正，相关重跑 218 passed。
- 最后策略/管理面定向：28 passed；owner-input 分路与完整收口回归：330 passed。
- 路由/工具循环/动态发现最终复查：132 passed；管理面与 self-management 最后复查：11 passed。
- 最终 `pytest -n 4 -m smoke -q`：459 passed；无 runtime config 的独立
  `pytest --noconftest -c pyproject.toml -q tests/test_ar02_dependency_directions.py`：200 passed。
- `scripts/check_architecture_debt.py --baseline-ref HEAD`：0 → 0；差异及 LF 检查通过。
- 拒绝旧分类回归在旧解析器上实际失败（DID NOT RAISE ValueError），新解析器对应负例通过。
- CLI fixture 验证源 hash 漂移拒绝、原件备份、受控 apply、幂等转换及显式恢复；
  现有 loop/控制回归验证 stop 不重试、冻结身份不退化、预算与提交状态不回退。
- 启动隔离的完整 Admin 路由服务：startup complete，无启动告警。浏览器真实登录、
  打开「功能与行为」工具分类、取消 Path C memory、保存 200；回读隔离文件只有新根，
  A 保持 info，C 变为 info。未修改静态资产，无需新增缓存版本。
- 不涉及客户端协议或设置字段变更，未修改另外两仓；实体设备与真实 provider 调用未执行，
  不将隔离测试、浏览器或配置等价比较计为真实设备/模型验收。

独立审查尚未执行。T7–T9/HINT 未启动。原代码交付与后续生产部署的证据分别如下。

## 用户后续授权：VPS 程序部署

2026-12-01，用户明确授权将 T6 部署到既有 VPS，并要求跳过本次数据备份。
复用既有运维目录的可信主机记录、专用密钥和 Tailscale SSH 入口；未修改 SSH 信任配置。

部署来源为 [PR #69](https://github.com/cicikat/PresenceKit/pull/69) 的合并提交
`d8576e8f005e7d1f9fc4e58686432f45679acbdf`（代码提交 `6f93bd1`），更新本单
15 个 core/admin/bundled 程序文件。实际安装是既有程序上的局部 overlay，不声称整个
main 字节一致：generation/models 的私有历史记忆接线及 service 的既有差异经三方合并
保留；工具循环和工具暴露采用已合并的正式实现，移除重叠的 categories-only TypeError
降级及活跃角色反查。原 DEPLOYED_COMMIT 和 T5 receipt 保留，以 `DEPLOYED_T6.json`
单独记录本单源码、逐文件前后哈希和部署结果。

本次未执行数据备份；回滚副本仅包含被替换的 15 个程序文件。部署脚本未改写配置、
角色卡、凭据或记忆数据，未执行数据迁移或客户端发布。私有 manifest、原件、stage
和详细运维证据仅保存在可信运维目录及服务器，不入库私有路径或正文。

### 部署验证

- 候选程序使用公开配置和隔离数据运行
  `pytest -n 4 -q tests/test_tool_exposure.py tests/test_settings_tools.py tests/test_settings_tool_loop.py tests/test_tool_loop.py tests/test_presence_ext.py`：
  **132 passed，209.45 秒，退出码 0**。此前两次前台运行被 60 秒工具时限中断，
  未计通过；最终独立后台运行完整完成。
- PR #69 head 的 [CI](https://github.com/cicikat/PresenceKit/actions/runs/46638636964)：
  Python 3.10/3.12 全量与 smoke、架构、浏览器均通过；
  [离线评估](https://github.com/cicikat/PresenceKit/actions/runs/46638636961) 通过。
  opt-in 跳过项不记为通过；这些结果对应原代码交付，不冒充本次文档提交的 CI。
- 切换前重新校验 1 份配置和 11 张角色卡的新 schema 与 SHA-256，确认未被旧 writer
  写回旧字段。当前 VPS 旧解析器与候选新解析器在 global + 11 角色、Path A/C 共
  **24 个组合**上 categories（含顺序）、tools、exclude_tools 一致。
  此处为单套 VPS 配置比较，区别于前文本机与 VPS 合计 48 个组合。
- 旧全局 categories/exclude_tools 和旧角色 tool_categories 在候选解析器上均明确拒绝；
  检查使用内存中的合成非法输入，没有向生产配置写入旧字段。
- 停服至鉴权健康恢复耗时 **6.27 秒**；systemd 为 active/running，NRestarts 为 0。
- `/system/health` 鉴权返回 **200**，未鉴权返回 **401**；`/settings/tools`、
  `/settings/tool-loop`、`/characters`、`/dream/scenarios` 切换前后均返回 **200**。
- 启动窗口内 ImportError、ModuleNotFoundError、SyntaxError、NameError、AttributeError、
  ToolExposureConfigError 计数均为 0。
- 独立 SSH 回读确认 15 个安装文件 after hash、15 个程序回滚副本 before hash、
  12 个配置/角色卡 hash 全部一致；配置、凭据及受保护的历史记忆程序哈希检查通过。

生产设置保存、真实 provider 调用和实体桌面/手机交互未追加执行；本次接口读验证及
隔离测试不替代这些业务验收。无静态资源或客户端协议改动，不新增跨端验收声明。
独立审查仍未执行，T7–T9/HINT 未启动。
