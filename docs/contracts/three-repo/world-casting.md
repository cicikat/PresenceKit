# 单人世界选角

桌面只把用户勾选并复核的纯文本交给后端。手机原有入梦参数和设置保持兼容。均用 activity 权限。

- POST /dream/world-casts 传 plan（label、entries、capabilities）。每条包含源指纹与序号 ref、kind、text、order、keys、constant。kind 为 world、job、outfit、history、voice、npc、goal、example、opening、optional。仅支持 char、user 双花括号宏和字面关键词。界面能力 choices、status 不授予执行权限。
- 首次返回 world、revision、resident、existing 和同名 versions 增删改计数。确认另存时原样提交 plan 并加 confirm 等于 revision。相同内容复用；改动另存，不覆盖。版本文件是私有创作资产，随用户世界目录备份。删除沿用已有的世界删除接口和活跃引用检查。
- GET /dream/world-casts 列出可用版本 world、label、traits、openings、capabilities。POST /dream/enter 在 sandbox 下可带 cast（world、opening 为开场引用或空，traits 为本场选择的 optional 引用数组）。不能与 fork 合用。引用无效拒绝入梦。老客户端可沿用世界设置；未提供选择时，唯一开场自动用作首轮参考。
- 角色核心优先，职业等只投影到梦境。版本由内容决定，已入梦的世界固定，旧回放靠原档显示。脚本、正则、外链和预设不提交。无新全局开关。

## 场景卡 v1

启用 choices 或 status 的单人世界可从入梦、状态、发言、分叉响应取得 scene_card。version 为 1，chapter、location、time 及 status 的 label、value 是可见纯文本。choices 每项包含 id、label、text 和 action。fill 仅填入输入框。send 与 state 提交 POST /dream/chat，替代原 message 的完整请求为 {"dream_id":"当前场次","choice":{"turn":1,"id":"go","token":"本轮凭据"}}。原消息入口不变。凭据绑定会话、角色、本轮状态，十分钟失效，重启后刷新。state 每轮一次且不调用模型，更新后用返回卡；send 进入原发言链，先消费再生成。过期或重放返回 409，不自动重试。关闭面板继续文字输入。

回放消息可选 scene_view 没有任何可执行项。仅当回放详情有 branchable_turns 时可按服务端列出的点用 POST /dream/enter 的 fork 对象（dream_id、turn）另开一场。切换素材、角色或关闭分叉后以服务端拒绝为准。原客户端忽略新增字段，手机无变更。

## 出演方案 v1

GET /dream/world-casts 的每个世界可额外返回 performances 数组。每项为 {id, identity, memory, relationship, capabilities, lucid, recall}。identity 为展示名，memory、lucid、recall 为布尔值，relationship 为 familiar 或 stranger，capabilities 沿用该世界的场景控件列表。桌面按世界版本与当前角色保存选角，在原 cast 上附加 performance（选项 id）。旧后端无列表则保留旧交互，不发送该字段。

| id | 出演 | 现实记忆与关系 | 知梦 | 回忆 |
|---|---|---|---|---|
| self | 本人 | 保留、熟人 | 是 | 是 |
| role | 身份 | 保留、熟人，借用职业 | 是 | 是 |
| immersive | 沉浸 | 关闭、陌生人，保留角色名 | 否 | 否 |
| full | 完全出演 | 关闭、陌生人，使用世界身份 | 否 | 否 |
| npc | 临时原卡角色 | 关闭、陌生人，仅使用审阅过的常驻 npc 片段，缺少片段时不提供 | 否 | 否 |

仅适用于单人沙盒。服务端按世界和选项计算权限，不接收客户端覆盖。未指定 performance 时沿用旧选角。关闭回忆的场次仅保留玩家回放，不生成现实余韵、印象、主动问候或可检索原文。
