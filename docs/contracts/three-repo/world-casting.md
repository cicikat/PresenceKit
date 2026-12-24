# 单人世界选角

桌面只把用户勾选并复核的纯文本交给后端。手机原有入梦参数和设置保持兼容。均用 activity 权限。

- POST /dream/world-casts 传 plan（label、entries、capabilities）。每条包含源指纹与序号 ref、kind、text、order、keys、constant。kind 为 world、job、outfit、history、voice、npc、goal、example、opening、optional。仅支持 char、user 双花括号宏和字面关键词。界面能力 choices、status 不授予执行权限。
- 首次返回 world、revision、resident、existing 和同名 versions 增删改计数。确认另存时原样提交 plan 并加 confirm 等于 revision。相同内容复用；改动另存，不覆盖。版本文件是私有创作资产，随用户世界目录备份。删除沿用已有的世界删除接口和活跃引用检查。
- GET /dream/world-casts 列出可用版本 world、label、traits、openings、capabilities。POST /dream/enter 在 sandbox 下可带 cast（world、opening 为开场引用或空，traits 为本场选择的 optional 引用数组）。不能与 fork 合用。引用无效拒绝入梦。老客户端可沿用世界设置；未提供选择时，唯一开场自动用作首轮参考。
- 角色核心优先，职业等只投影到梦境。版本由内容决定，已入梦的世界固定，旧回放靠原档显示。脚本、正则、外链和预设不提交。无新全局开关。
