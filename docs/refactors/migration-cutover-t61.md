# T6.1：写入准入与部署记录收口

日期：2026-12-01。以 `9db4679`（#70 已记录 T6 实际上线）为本单基线。
用户本轮明确“不需要重新部署”；本单没有部署、重启、修改真实配置或迁移真实记忆。
原工单关于“T6 未上线、准备部署申请”的描述属于历史前提，不重做已完成的部署。

## 已确认并修复的缺口

- 真实 mounted HTTP 合成卡上传/保存：旧别名、错误分类类型、未知分路字段、非对象
  presence_ext、非对象卡均在旧代码成功写入。10 个业务负例在原实现失败。
- 共享配置 writer 对旧分类/非法新分类也能写入；两个负例在原实现未抛错。
- 一般角色文件缺失时，原解析器退回全局分类。使用真实 registry、发现、tool loop 和
  dispatcher，仅替换模型边界的合成测试，实际执行了一个合成工具 invoke；这证明的是
  隔离环境可达路径，不是已确认的生产越权事件。

JSON 卡现在必须是对象；缺少 presence_ext 表示没有角色覆盖，存在时必须为对象。
`core.character_loader.validate_card_document` 统一根结构与顶层工具策略校验，调用原
`core.tool_exposure.validate_character`；loader、上传、保存、新建模板和绑定编辑复用它。
非法上传/保存返回稳定 422 `invalid_character_card`，不会创建新卡或改已有文件、缓存、
registry、活跃 CharacterSession/Lore、Session grant 或绑定。模型 profile 批量重命名的
既有逐卡改写也在写前验证；不可读/非法卡不会被其重新发布，不增加旧字段转换。

管理面共享 `write_config_file` 对三方合并后的结果验证，再进入原子写入。非法策略返回
422 `invalid_tool_exposure_config`，不会先落盘再令 reload 失败。

一般角色读取失败保留 character_load_failed 诊断和普通文本回复，但 Path A/C 都返回空
工具面；角色策略未读到时不添加 self-management 网关及读取工具。没有把暴露分类升级为
新的通用执行权限层，独立 admin 工具入口的既有鉴权不变。

## 实际安装与候选证据

只读 SSH 回读了部署记录：12 份配置/角色卡 hash 无漂移，15 个 T6 程序 after hash 无
漂移。继续按 T5 receipt 与 T6 后继覆盖关系核对 T5 程序；四处 rebase 及两处私有历史
接线按实际文件保留。没有覆盖后续用户编辑或对新语义 info-only 再运行旧转换。

本地候选以实际安装文件作为 overlay，针对本单六个程序文件进行三方合并，零冲突：
`admin/config_control.py`、`admin/routers/character.py`、`admin/routers/settings_llm.py`、
`core/character_loader.py`、`core/owner_chat/tool_loop.py`、`core/tool_exposure.py`。
逐文件 before/after hash、对应回滚原件和私有清单仅在可信本地保留，不入库。
这些是未来部署的候选，未替换 VPS 文件。

本机和 VPS 两组配置的 global + 11 角色、Path A/C 共 48 个组合，在该候选上比较了
策略及经过真实 schema 生成/过滤的结果，全部一致；no-outbound guard 记录外发尝试 0。
外部设备/MCP 在线状态使用隔离上下文，不能将这些比较称为真实设备执行授权验收。

原 T5 完整恢复与 T6 已上线证据继续有效，但不是本单新候选的完整真实数据恢复证据。
本轮可定位的额外旧 snapshot 为十月历史版本，未将其当成 T5 新快照，也没有在服务运行
时新建备份或复制整个 data。**新候选对应的完整真实恢复副本初始化/SQLite 演练未重跑**；
下一次部署前仍须用正式 inventory 的对应快照补齐，不能以 schema 比较替代。

## 验证与后续边界

- 原代码：HTTP/共享配置 writer 12 个业务负例失败；缺失角色工具实际调用负例失败。
- 修复后写入/Unicode、组合字符和带点 ID、绑定、loader、配置原子写、工具策略、
  loop/stop/preset/MCP、只读诊断与配方：259 passed。
- 写入入口最后复查：66 passed；缺失角色的 self-management 开/关及非法模板：3 passed。
- 角色入口最终复查：57 passed；模型路由复查：49 passed；架构、硬编码、scope 与换行：223 passed。
- Smoke：459 passed。原测试中的三个 c1 和 QQ test_char 没有正式角色卡，已改用公开
  fixture 的 exact ID 建立合法前提；没有放宽业务断言。初跑 210 passed/3 failed 与
  Smoke 457 passed/2 failed 保留为修正前证据。
- 非静态资产改动；双 Python full、Architecture、Browser、Offline 的最终证据以本单 PR
  当前 SHA 为准。独立审查、真实 provider/实体设备未执行。

### 首轮 full CI 后的测试前提收口

#71 的双版本 full CI 各有 23 个失败，其余通过（3.12 为 9136 passed、71 个已分类 skip）。
失败涉及工具预探针、瞬时状态、电脑工具及按角色读取的测试：使用了未安装角色卡的
占位 ID，或仍要求非对象 presence_ext 被静默忽略。正例改用已有公开角色 ID；电脑授权
矩阵按其原 scope 安装两张合成卡，保留 owner/other-role 断言。旧静默忽略断言改为正式
schema 的明确拒绝。没有修改产品 fail-closed 修复或新增 skip/白名单。
该六模块定向复查 123 passed，最终双版本 full CI 仍须对应后续提交核对。

本单按规则独立提交、push、merge 后才推进 T7。用户允许后续 T7 调查与隔离验证；正式
召回切换仍须满足 T7 数据/恢复/观察窗口及明确批准门槛，不改 pending_approval 绕过门槛。
