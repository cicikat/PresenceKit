# 梦境世界素材

## 桌面静态检查（W1）

桌面“梦境 → 世界 → 酒馆资源预览”仅接收用户选中的文件或文件夹。检查不发出网络请求，不使用后端模型，不持久化，不影响手机及管理面设置。每批最多检查 64 份、合计 48 MiB、单文件 16 MiB。PNG 限 4096 个块，候选元数据共 12 MiB，单份解码 JSON 最多 4 MiB。每份最多 1000 条、单条文本最多 512 Ki 字符。失败逐项报告，取消丢弃结果。

本地入口 `inspectResources(files, signal?)` 按文件顺序产生报告。分类键 kind 是 card、book、preset、regex、script、unknown 之一。group 是 ready、convert、host、unknown 之一。PNG 优先 ccv3，其次 chara。相同指纹只展开一次。标签与依赖为静态线索，不能据此保证模型会生成、控件能点击或外部资源可用。独立脚本不与同目录人物卡绑定。

合成示例（省略指纹及其前缀）如下。

```json
{
  "name":"fixture.png", "kind":"card", "version":"3.0", "group":"host",
  "character":"Actor", "aliases":[], "notes":["different","noClicks","offline"],
  "entries":[
    {"path":"data.first_mes","kind":"first_mes","text":"<menu>","enabled":true,"tags":["menu"]},
    {"path":"data.extensions.regex_scripts.0","kind":"regex","features":["button","script","request","remote"],"unsupported":["display"]}
  ]
}
```

W2 可取用户选中并预览的纯文本、来源指纹、稳定条目标识、顺序、启停、常驻与字面关键词，及明确选择的本地交互类型。传输不得包含原件路径、脚本、正则、HTML、凭据、完整生成预设或未经选择的目录内容。W3 只读标签、功能线索和缺失原因，禁止执行第三方输入。

## 世界书增强 v1

POST /dream/world-casts 的 plan 可含 lore={version:1,budget:1–6000,depth:0–4,limit:1–64}，三项均为整数。未提供沿用旧静态与直接匹配。桌面本地报告仅在用户选择增强后添加此配置。禁用条目不发送。常驻走原有 6000 字独立预算。动态条目扫描本轮与最近五条正文以及常驻素材，命中一次后其原文可触发下一层。每层按 order 稳定升序，深度 0 只直接匹配。字数按原文 Unicode 码点，计数按不同文本，超限跳过且不参与递归。最终注入按 order 稳定升序。关键词按字面忽略大小写。原始文件及未选文本不离开本机。手机保持原有路径。

## 20 · 逐条确认的纯文本转换

Cast 可选 transforms 数组（最多 12 条），每项仅 {stage: "input" | "context" | "display", pattern: string, replacement: string}。原始脚本、标记及未选规则仍留本地。仅支持区分大小写的全局匹配，1–48 个字符的普通字面量（拒绝反斜杠、正则元字符，首 ^ 和尾 $ 锚点除外），不接受分组、重复和嵌套。替换为 0–128 字纯文本，无捕获引用。按顺序执行，每条最多 64 次，输入和结果最多 4096 个 Unicode 码点，超限保留该步原文并报告序号和原因。

启用转换后，当前用户消息先展开 {{char}}、{{user}}、{{time}}（UTC HH:mm）、{{getvar::key}}（当前公开场景变量，按 id 读取显示值），再执行 input，context 只改本次发给模型的用户文本。display 单独作用于清理后的助手正文（先展开相同宏）。宏单遍，未知保持原样。档案 content 保留双方原文，助手可选 display_content 记录显示结果，实时 reply 和 segments 使用显示结果，实时 original_reply 提供原文。回看只读已存结果。空白替换结果跳过该条。实时 transform_warnings 含 stage、index（规则从 1 起，宏为 0）、reason（length、matches、invalid、rules）。历史、控制指令、系统提示与世界书触发不运行替换。

## 21 · 场景卡受限模板

scene_card v1 可选 presentation: "station-v1" | "journal-v1"，仅实时且有 choices 的卡提供。新场次统一使用 journal-v1。世界名称不决定模板、地点、物品、选项或提示词。旧版 station-v1 仅供兼容。旧端忽略，缺失、未知、关闭或模板校验失败时只用原生状态、正文与选项。档案无模板与动作。桌面只编译内置模板的受限 HTML/CSS，文本绑定仅来自已投影 status、chapter、location、time，按钮只能引用本轮 choices 并与原生按钮共用 sceneHost。禁止传输源 HTML 或运行导入脚本。切页不发消息，实际 send 仍由用户明确点击。MVU 仅支持既有变量定义和校验后的 set/add，未知指令只提示。

## 22 · 本场草稿适配器

仅实时可操作 scene_card 可选 draft_adapter: {version:1, rows:[{label,value}]}，最多 7 行，均为公开变量在 status 中的投影，不含玩家私有、角色或导演变量。缺失或不合规时不启动。桌面逐卡授权内置适配器，只接收用户点击时的公开行快照，只允许一次填草稿，不发送。宿主校验当前场、回合与令牌有效期，撤销、超时、换卡或卸载终止。导入脚本和任意外部指令始终不执行。拒绝文件、网络、凭据、现实工具、其他字段和跨场动作，拒绝原因仅在本地显示。旧端忽略，旧后端与隔离能力不足时保留原生菜单。

## 26 · 两端接续 v1

单人非跑团活动场 GET /dream/state 可带 handoff: {version:1, revision:非负整数, messages:[{role:"user"|"assistant",content:可见纯文本}]}。仅当前角色本局最近完整消息对，最多 12 条、共 6000 字，超长只读尾部。revision 取当前 state_version。新端在恢复时仅展示，不自动 enter，不重复追加轮询内容。普通 POST /dream/chat 在 message 外携带 dream_id 与 expected_revision，锁内重新核验场次和版本，过期返回 409，不自动重发。成功后刷新状态。旧后端无 handoff 时不猜版本，陌生模式和无法确认归属的续局只读。新端自行开启的旧版普通局保留旧发送路径。原有场景卡 token、剧情图版本、节奏版本、跑团 expected_scene_revision 与 request_id 分别继续使用，不混用。跑团私聊不进入 handoff。旧端忽略新增字段。

### 26 版本矩阵

| 能力 | 后端 26 | 桌面 cfadf63 | 手机 7fdb1a9 |
|---|---|---|---|
| 单人自由、剧本与镜像 | 已提交正文尾部与版本冲突保护 | 恢复当前场，保留本地分段 | 恢复可见文字，后台恢复重读 |
| 选角与分支 | 冻结素材及独立 dream_id | 创建与另开，按场次恢复 | 跟随已选世界与当前分支，不重选 |
| 场景与图 | 按版本、回合与有效期校验动作 | 内置模板与原生状态 | 原生卡片与文字，缺少模板不执行脚本 |
| 跑团 | 单独回合接口 | 按场景版本与请求 ID 提交 | 本次远端基线仅只读，未发布的本地 316387c 另有独立跑团控制器 |

未给每条历史消息分配持久 ID。桌面通过角色和正文重叠合并，若跨端推进超过窗口且连续重复完全相同的六轮，可见历史可能合并。低带宽只返回末尾最多六对，不承诺全档同步。

## 27 · 海边的家 v1

GET /dream/world-casts 追加 homes_version:1 与 homes 数组，当前角色和用户隔离。实例字段 {id,version:1,revision,world,idea,identity,day,weather,house,furniture,plant,neighbor,schedule,paused,offline,openings}，furniture 和 openings 为字符串数组，neighbor 为整数，offline 为 pause 或 daily，默认 pause。POST 同路径 {home:{action:"create",idea,request_id}} 或 {home:{action,id,revision}}，动作 plant、move、furnish、visit、advance、pause、resume、daily、freeze。成功返回 {home:实例}，旧版本 409，不自动重试。创建使用 1–120 字纯文本和独立请求 ID，固定模板、随机身份、两个开场。daily 在下次入梦时每满 24 小时结算一天，单次上限 7 天，暂停期间不补算。开场通过 /dream/enter 的 cast:{world,opening:"",traits:[],home:{id,revision,opening:0或1}}，冻结会话与实例绑定，场景按当前实例投影。普通沙盒和回放分支不写实例。桌面通过已有 dream_cast_world 命令在首页或局内管理，旧端无版本声明隐藏。
