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

## 本局变量 v1

世界 plan 可选 variables、actions 数组。变量示例 `{"id":"trust","label":"信任","type":"int","initial":10,"min":0,"max":100,"visibility":"public","writers":["player"],"format":"{value}点"}`。type 支持 int、bool、string。visibility 为 public、player、character、director，后者只供程序使用。writers 可列 player、character、director，客户端无法指定写入主体。format 只替换一次 {value}。

动作示例 `{"id":"take","label":"拿钥匙","changes":[{"id":"trust","op":"add","value":5},{"id":"key","op":"set","value":true}]}`。启用 choices 后按原场景卡 state 动作提交，id 加前缀 var_。服务端仅执行已发布动作，任一改动越界整批拒绝。成功后本轮相同凭据重试不重复执行，换轮或分叉后旧凭据失效。状态响应的 scene_card.status 只含公开和玩家变量，旧客户端继续读取现有字段。

## 本局时钟与事件 v1

plan 可选 clock，示例 `{"start":1070,"step":10}`，从第 1 天零点计分钟。每次成功对话推进一次。状态操作处理事件但不走时。可选公开布尔变量 paused 为真时暂停推进和事件，恢复后没有补时。回放和查询只读。scene_card.time 显示第几天及 HH:MM，事件观测 scene_card.timeline 仅含每轮末尾最多 16 个已触发事件的序号与分钟，不返回条件和变量。没有 clock 或 events 的旧世界沿用原叙事。

events 数组每项含 id、when、changes，可选 once（默认 true）、cooldown（分钟，默认 0）、daily（默认 false，启用时须 once=false）。条件为 `{"id":"$minute","op":"ge","value":1080}` 或 all、any 数组、not 单条件嵌套。id 为变量或 $minute（当天分钟）、$day（从 1 开始）、$time（总分钟）。比较 eq、ne、lt、le、gt、ge。事件按声明顺序以 director 权限写入，后项读取前项结果，重新扫描至稳定，超过 32 次触发整批回滚。重复事件需条件先失效再满足，daily 每日最多触发一次。动作可附 when，限玩家可见条件，未满足时隐藏。

## 存档与分叉 v2

后端与桌面 07 沿用 branching_enabled，默认关闭。可分叉的原创单人世界首轮成功对话后，scene_card 可附 can_save=true。POST /dream/chat 以现有 choice 提交 id=save、turn、token，返回原卡及 saved=true（顶层），不消耗行动。相同状态去重。手动存档随该轮写入当前梦档，正常退出后从 GET /dream/archive/{dream_id} 读取 saves 数组，每项 {turn:正整数,slot:从1开始的整数}。branchable_turns 仍为自动存档。不可恢复的档可返回 readonly_reason 中文短句。POST /dream/enter 的 fork 可加 slot 选择手动存档。恢复开启新线，原档只读。旧桌面和手机忽略可选字段，新桌面对旧后端隐藏手动操作。

## 单人剧本剧情图 v1

09 后端沿用剧本列表、入梦、对话与状态。剧本声明 graph_version: 1，GET /dream/scenarios 的对应行附 graph_version=1。客户端须在 POST /dream/enter 同时传 dream_mode=scenario、script_id 和 scenario_graph_version=1。旧桌面与手机未声明版本时返回 409 和升级提示，旧线性剧本无此要求。图只使用严格阶段。GET /dream/state 的 scenario.graph 返回 version、当前路线获得的公开 clues 和本幕出口不可用时的 hint，不返回候选目的地、未选线索或真相。

首幕为入口，每幕显式 edges 数组，空数组表示终幕。边含 to 和命中编号 on_hit，可选 priority（大者优先，同分按声明顺序）、requires（所需已到访节点列表）、until（本幕第几轮仍可用，含当轮）。节点可有 clue，进入即获得。每轮至多沿一条可用边前进。无可用边时停留并提示；不允许循环。示例见 09 工单。

## 剧本结局与二周目 v1

后端及桌面 10。桌面按列表的 graph_version=1 通过 dream_scene_action 的 fork=true 调用 POST /dream/enter，传 {dream_mode:"scenario",script_id,scenario_graph_version:1}。图自动存档仍由 branching_enabled 控制，复用梦册 branchable_turns，回放详情另附 scenario_graph_version:1，读档发送 {fork:{dream_id,turn},char_id,scenario_graph_version:1}。原档只读。旧端不声明图版本则拒绝。

图可选 collection={carry:["badge"],endings:[{id:"truth",kind:"hidden",title:"钟声",text:"找到了日记。",art:"moon",requires:["diary"],reward:"badge"},{id:"late",kind:"missed",title:"错过",text:"只剩雨声。",art:"rain",requires:["stairs"]},{id:"home",kind:"normal",title:"归途",text:"天亮了。",art:"dawn"}]}。按声明顺序匹配已访问节点，最后必须是无条件普通结局，reward 可省略。art 限 moon、rain、dawn 三幅桌面本地原创插图。仅 carry 中声明的奖励进入新周目。已读和画廊按用户、角色、剧本版本隔离。

GET /dream/state 顶层可选 galleries，按 script_id 索引，每本 {endings:[{id,kind,title,text,art}],read:[节点id],rewards:[奖励id]}，仅返回已解锁内容。进行中 scenario.graph 另有 read 布尔值（入场前已读）、items 字符串数组、可选 ending 同上述单个结局。桌面可在选本处打开结局插图库并回看正文，已读跳过仅快进阅读展示，不提交对话或重新结算。旧线性剧本无变化。

## 剧情图主线节奏 v1

后端与桌面 11。GET /dream/state 在 scenario.graph.pace 返回 {mode:"guided",paused:false,version:当前状态版本}。桌面通过 dream_scene_action 的 fork=false，POST /dream/chat 仅传 {dream_id,pace:{mode,paused,version}}，mode 可为 free、guided、strict。成功返回 {dream_id,pace}，不生成对白。版本、场次或当前角色改变返回 409，应刷新显示。旧客户端未见此字段不显示控制，旧线性剧本不变。设置独立于剧本可见范围，每次新开图默认引导。暂停时仍可交谈和退出，不计入本幕期限、停滞和已读，也不触发导演。恢复后下一轮再判断。

## 跑团人物卡 v1

GET /dream/scenarios 每个非图本返回 rpg_points 整数（本内可选同名字段，6–12，默认 9）。桌面见此字段在跑团入梦前展示建团向导。POST /dream/enter 在 dream_mode=rpg 时可附 rpg_party={version:1,player:卡,character:卡}，提交即确认。卡字段为 job、trait（必填各 1–40 字），background（私人背景 0–500 字），attributes={body,mind,agility}，skills={observe,persuade,fight}。六项均为 0–5 整数，每张卡合计等于模组点数。后端新增每卡 hp=10+body、sanity=10+mind、statuses=[]，冻结创建版本。GET /dream/state 仅活动跑团增加 rpg_party，结构同上，移除 character.background。角色请求看不到 player.background，主持人可见双方。未配置不返回该键，旧端和手机不传沿用旧团逻辑，旧团可回放。

有卡时，主持人检定须带 roll_spec.actor（player 或 character）及 roll_spec.skill（observe、persuade、fight），程序取该行动者卡上数值替换 modifier。背景和冻结卡保存在当前角色的跑团目录，不进入公开事件、现实角色卡和日志。

## 跑团规则包 v1

模组可声明 rpg_rules={version:1,id:light|d100|d20|survival|custom}。仅 custom 增加 sides（6–100）、direction（low 或 high）、critical（1–5）、damage（1–5）整数或枚举。未声明时沿用原算法。未知配置或未确认双方人物卡禁止开团。GET /dream/scenarios 在配置时附 rpg_rules={version:1,id}，custom 另公开 direction、damage，桌面建团显示规则名。GET /dream/state 同样附公开规则名，rpg_party 的生命和状态已按当前分支结算。手机未接入建卡。

主持人 roll_spec 仍给 actor、skill 和隐藏 dc，规则包接管骰型、修正与临界。可选 opposed=true 表示与另一方对抗，combat=true 仅用于双方 fight 对抗，按敏捷定先手，平敏玩家先，平局守方胜。胜者使败者损失包内固定伤害。骰面和难度不进入公开响应。

## 分头调查 v1

模组声明 rpg_views={version:1,player:"basement",character:"attic"}，两处起点必须是已有阶段 ID。GET /dream/rpg/state 在 session.views 增加 {version:1,place:string,together:boolean,auto_left:number,places:string[],private_facts:[{id,value}],witnessed:string[]}。仅返回本人地点、可去地点、自己掌握的事实和公开目击回放。未配置的旧团无此字段，旧客户端仍可手动发言。角色视角由程序单独投影，玩家不能请求角色私密记录。

POST /dream/rpg/turn 复用原字段并可附 action=move|share|auto|stop。lane=kp，move 的 message 是目标地点 ID，share 是本人事实 ID，必须同地才可单条分享。auto 的 message 固定为 auto，每次授权同行者自主行动一轮，连续最多两轮，普通手动轮次重置。stop 的 message 固定为 stop，中断在途自主轮次并等待，不消耗场景版本。同行者意图 JSON 为 {kind:act|check|refuse|share|wait,text:string,fact_id?:string}，自主行动或检定经主持人裁决，拒绝或等待不代行动。分享必须同地且有权。仅按需触发，无后台轮询。

## 地图和物品 v1

可选模组字段 rpg_map 依赖 rpg_views。结构 {version:1,links:[{a,b,key?}],items:[{id,label,kind,owner,tradable?}],quests:[{id,label,steps:[地点 ID]}],supplies:整数}。阶段 ID 作为地点，双向连接，key 指定每次通行要携带的物品。kind 为 key、gear 或 food，owner 为 player、character、drop 或地点 ID，tradable 默认 false。首次战斗胜方获得 drop。移动消耗 1 份个人补给，0 时须先消耗 food 补充 3。任务按 steps 顺序到访推进。

GET /dream/rpg/state 的 session.views 新增可选 map={version:1,visited:string[],routes:[{to,locked:boolean}],inventory:[{id,label,kind,equipped:boolean,tradable:boolean}],ground:[{id,label}],offers:[{id,label}],quests:[{id,label,done:number,total:number}],supplies:number}。places 只列当前地点与相邻地点。仅同地可看对方愿意交换的 offers。沿用 16 的 turn，action 可为 move、pickup、give、take、equip、consume，message 填目标地点或单件物品 ID。give 和 take 要求同地且可交换。装备再次点击卸下。同行者意图可为 {kind:"move",text:目标地点 ID}，受相同通行规则约束。旧端无地图仍可手动发言。

## 即兴开团 v1

POST /dream/enter 的 dream_mode=rpg 可另带 improv 对象，不与 script_id、rpg_party 共用。通过现有 dream_scene_action 的 fork=true 通道发送。op=generate 时提交 {op,theme,difficulty:"easy"|"normal"|"hard",minutes:30|60|90,exclude:string[]}，只返回 {ok:true,preview:{id,title,summary,version:1}}。预览限当前角色，十分钟失效。op=cancel 携 id 取消草稿。op=confirm 携 id 保存不可改的版本并返回同形 preview，不创建活动团。op=list 返回 {ok:true,modules:[同形 preview]}。新建或重开已确认模组使用普通跑团入梦，script_id 为返回的 improv_ 开头 ID，须配 9 点双方人物卡，规则 d20。失败保留选已有本。手机未接入。

模型内部 JSON 为 {title,summary,culprit,timeline:[{minute,place,event}],npcs:[{name,motive}],clues:[{id,place,text}],required:[线索 ID],places:[{id,name}],links:[{a,b}]}，culprit 引用 NPC name，地点使用地点 ID，首个地点为双方起点。公开部分只含标题与简介。锁定内容在模组和会话中均放 rpg_truth={version:1,culprit,timeline,npcs,clues,required}，主持人只读。
