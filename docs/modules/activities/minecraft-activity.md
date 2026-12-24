# Minecraft Activity 与 Docker 身体

> Minecraft 的逐条对话保存在独立活动记录中。主聊天按存档读取摘要和原文引用，详见 [Reality 活动连续性](reality-activity-continuity.md)。私人世界的启动和连接见[双人私服](../../user/minecraft-private.md)。

## 275：陪伴与快速判断

`approach` 接近后停下，`accompany` 在用户授权会话内持续陪伴，`protect` 跟随并近距离保护，武器/耐久不足拒绝战斗。陪伴和保护动作每90秒由会话监督器续租，单次身体指令仍120秒；中断后不重放旧任务。切角色、入梦、关闭、配置变化或租约失效立即撤销。普通 follow 仍是单次动作。

快速判断走既有 `minecraft_reaction` 路由，3秒总预算、零SDK重试、并发1、默认关闭；主模型保留当前角色的人设和表达。owner聊天可先判断动作后生成回复，动作无需等待主模型说完；环境判断在会话中首次看见玩家、重逢、跨距离段（3、9 格）、生命值、维度或附近威胁数量变化时触发。空闲时模型可等候、靠近、短跟或持续陪伴，不能自主开启保护、采集或施工。已有陪伴或保护时只可维持或停止，其他任务期间让行。最小间隔默认5秒，每会话默认120次；失败回到本地规则，紧急停车从不等待模型。

冷却期间不消费新现场。空闲且距离超过 3 格时，选择等候约 45 秒后可复查。移动前再次读取心跳，核对会话、角色、连接、停止序号、现场和玩家消息。身体对危险、死亡、寻路失败和本地叫停记录停止序号。死亡自动请求重生，重新看见玩家后可重新判断。只有用户明确叫停会持续暂停，暂停后普通聊天不会恢复移动，点击「跟随你」、发送 `!pk follow`、下达有效的手动行动指令或重开共玩可恢复。共玩页显示上次触发、快层选择、耗时、最近动作回执与暂停原因。生效预设是路由配置，实际提供方以调用日志为准。

模型连接与分工页分配 category；共玩页点击「保存共玩配置与快速判断」，通过 `PUT /settings/minecraft` 一起保存开关与预算。更换模型时同时提交 `reaction_route`（`profile`、`preset`），先校验角色生效方案和预设，再断开旧会话并一次写入。保留 `PUT /settings/minecraft/routing`（admin）供旧版单独修改路由。关闭快层保留原本地规则与主模型角色聊天。观测提供快层次数、延迟、失败和陪伴目标，不暴露账号凭据。

Mineflayer 从 Java 协议获取附近实体、已加载方块和自身状态，不采集屏幕。身体每约 400 毫秒采样绑定玩家的位置，水平位移达到 0.6 格时保留 1.6 秒的走动信号。走动、停留和进出水都会触发重新考虑。主模型可在聊天中给出结伴、会合后停留或原地等候的目标。开启快速判断后，无需点击跟随。空闲时，玩家在走且距离超过 3 格就提供等待和持续同行两个选项，近处走动可短跟，玩家站定可走近。旧桥缺少移动信息时仍提供原有四选一。说“停下”后可说“继续跟我走”恢复同行。

Jev 使用 System One 的 choice，只提供现场允许的选项。置信度低于 0.65 时不执行动作，面板会区分低置信度、鉴权失败、限流、超时和返回格式异常。调用次数按本次会话的判断尝试计算，不代表提供方成功返回的次数。主聊天间隔支持 3–120 秒，默认 10 秒。纯文本回复只能说话，动作和换装仍需严格校验结构化计划。

## 运行边界

PresenceKit Python 后端负责角色与 Activity 会话；`integrations/minecraft/body`
是自有 Node 执行器，通过锁版本 npm 库调用 Mineflayer。第三方源码不 vendor，
确需克隆时只放维护者指定的仓库外工作区。执行器与桥合在 Docker 容器内，
不需要常驻 CMD；玩家客户端与 Minecraft 服务端不随桥自动启动。

## Docker 启动

在 ignored 的本地文件生成至少 32 字符随机桥接 token，不使用 admin token。
默认文件为配置目录的 `.env.minecraft.bridge-token`，Git 忽略 `.env.*`；Compose 默认读仓库根目录同名文件，正常后端启动直接读取，无需每次另开 CMD 设置环境变量。不同部署目录可分别用 `MINECRAFT_BRIDGE_TOKEN_FILE` 与 `PRESENCEKIT_MINECRAFT_TOKEN_FILE` 覆盖到同一个本地凭据文件。然后运行：

```powershell
docker compose -f integrations/minecraft/compose.yaml up -d --build
docker compose -f integrations/minecraft/compose.yaml ps
```

桥只发布到宿主 loopback 3210。宿主游戏服务在容器中通常使用 `host.docker.internal`；
实际地址必须按部署验证。Docker 管进程，管理面管游戏连接/会话；后端不挂 Docker socket。
认证缓存保存到独立 Docker volume，镜像只读、非 root、无附加 capabilities。
在线认证需账号交互登录；初版不在管理面回显认证缓存。容器重启不自动进服。

## 桥接 v1

除无内容 `/health` 外使用独立 Bearer token；8 KiB 请求上限，禁止未知字段。
连接必须显式传版本、服务器、账号认证方式、owner UUID 与 session_id。
一次只允许一个绑定。spawn 才算 connected；新连接生成 connection_epoch。

- `POST /v1/connect`：显式连接；重复绑定返回冲突。
- `GET /v1/state`：有界局部快照、当前动作与最近 30 回执；无原始服务器错误内容。
- `POST /v1/heartbeat`：绑定验证并续租，15 秒无续租就停止并断开。
- `POST /v1/disconnect`：撤销动作与连接。
- `POST /v1/commands`：session_id、connection_epoch、command_id、action、expires_at、params。
- `GET /v1/events?after=N`：仅已绑定 owner UUID 的聊天，内存最多 100 条，每次最多 20 条。

基础动作 stop/follow/return/pickup/defend/say；有效期最多 120 秒，
另有默认关闭的 collect_iron（count/radius 均为1–8整数）。其阶段为装备、接近、挖掘、拾取核对、返回；只采当前可见铁矿，要求石镐或更高级非金镐、足够耐久、无附近威胁，不移除脚下或头顶支撑、不接近水/岩浆/砂砾。回执数量以实际背包增量核对，挖掘开始后中断为 outcome_unknown，不重放。它是会话内短任务，不持久续做；跨重启采集需另行 Agent Runtime capability。
同 id 同参数返回原回执、不同参数拒绝。单动作运行；stop 可抢占。
每连接最多 256 命令，达上限需显式重新开会话，不自动驱逐去重凭据。
回执包括 running/succeeded/failed/canceled/outcome_unknown；say 成功只表示提交给游戏连接，
不声称对方读到。pickup 目标消失不能证明拾取成功，标记 outcome_unknown。

默认寻路禁止挖块、搭桥、跑酷及大落差；低血量不再冻结行动，玩家仍可见时允许跨越 32 格继续跟随。玩家不可见时结束旧动作。
寻路优先陆地，水面不豁免落差限制。落水后每个物理帧都会尝试上浮，即使空闲、停车或模型不可用也生效。低氧时停止当前动作。头顶封闭或水流阻挡仍可能无法脱困。

浅水作业是上述避水规则的例外。角色已在目标附近水中、水平距离不超过 2 格、氧气至少 16/20、生命至少 8 且能沿当前水柱向上回到空气时，才允许为指定掉落物、侧面可见铁矿或取箱任务短暂下潜。最多检查 4 格水深，每次最多 8 秒，氧气降至 8/20、下降受阻、目标丢失或叫停时中止并尝试上浮。采铁需在矿石旁站稳，预计挖掘时间超出剩余预算时放弃。不会因路过矿石自行下潜。

水下取物需单独开启 `allow_chest`，默认关闭。确认有权取物后，在游戏中发送“取水下宝箱”或 `!pk chest`，或点击共玩页取物按钮。仅从附近唯一可见的普通水下箱子取第一组物品，核对背包增量。模型无权自行发起，不拆箱，不打开陷阱箱和末影箱。管理页显示水中状态、氧气和是否处于任务下潜。
PVE 只限定白名单敌对生物及 6 格范围，不攻击玩家/宠物，不追击 creeper。
owner 游戏输入 `停下`、`停止`、`!pk stop` 直接本地停车，无需模型响应。

## Activity 与记忆

Minecraft 是显式 Reality 共玩会话，不使用 ambient activity_manager 或统一 EventBus。
领域编排只接桥协议，不依赖 Mineflayer 对象；游戏状态、聊天与回执留活动内。
游戏受伤/死亡不写现实 hidden state 或普通聊天历史；初版不做长期摘要回流。
第三方聊天/告示牌内容不能成为授权指令。重启/失联不回放旧任务。

## 验收边界

Node fake-body 与 HTTP 测试验证仲裁、去重、认证和失联安全态。
Docker 健康验证不证明进服、皮肤、寻路或真实战斗；这些需要指定 Java 服务端实测。
Microsoft 登录、独立 Bot 账号、玩家皮肤可见效果分别记录，不能以离线测试替代。

## 后端控制面与角色接入

`GET/PUT /settings/minecraft` 需要 admin；保存配置变化先撤销旧会话，再原子落盘并热加载。
`GET /observability/minecraft` 需要 state.read，只返回连接/动作回执、快照年龄、预算和错误码，
不返回游戏坐标、聊天、账号和凭据。
附加 `?session_id=<32位会话ID>` 可读取当前 owner/角色的已保存会话元数据、最后回执与关闭原因，不包含活动聊天。
`/activity/minecraft/start|close|command|chat|state` 需要 activity scope；owner 和当前角色
由后端解析，不接受客户端提供 uid、char_id 或服务器地址。start 必须启用、配置完整、
token 文件就位且 startup worker 活着。管理面入口是“Minecraft 共玩”。

角色使用当前角色资产、近期主聊天只读参考、活动 transcript 与局部快照，
通过既有 LLM 路由做有界规划。模型每次最多 512 输出 token/20 秒、并发 1，
默认每会话 120 次且间隔 10 秒，超限拒绝而不排无限队列；游戏聊天在忙碌和冷却期间按序等待，桥内最多保留 100 条，手动停止撤销积压请求。
手动动作会使已开始的模型计划失效，停止始终可用。关闭 model_enabled 后仍能用固定
`!pk follow / !pk return / !pk stop`。拾取和防守默认关闭，管理面单独授权。

Minecraft registry 的 enabled=False 是客户端静态发现的默认值，并非运行时 effective state；
不虚构桌面/手机入口。持久文件保存 Activity 会话、活动 transcript、外观偏好和分世界进度；
连续游戏状态不持久化。空闲 TTL 60 秒、会话硬上限 4 小时，运行期间每 30 秒刷新存储。

## 陪伴建造

`allow_building` 默认关闭，管理面热更新；`build_house`仅接受白名单material和整数x/y/z（地板最小X/Z角）。5×5蓝图80块，保留两格入口；需足够背包材料、距owner12格内的已加载平整地基和无实体的完整空体积。不覆盖、拆块、自动补料或自由执行模型方块列表。外侧安全站位、15秒阶段预算、120秒总预算；逐块等待服务端确认，全部复核后才标记succeeded。停止/超时后不回放，已发放置请求的半成品标记outcome_unknown，回执保留placed/total。用户明确要求自动选址时，plan_home 搜索主人附近不超过 12 格的空地，从背包挑选足量的单种建材，复用相同的施工与验收流程。

游戏内停车增加owner_stop_revision；后端沿心跳观察并撤销旧判断，提交非停止动作携带快照序号，身体拒绝停车前的迟到命令/模式续租。该字段是本机桥协议增量，不涉及其他端。

## 双人衣柜

后端管理本机衣柜。管理面「Minecraft 共玩 → 双人衣柜」扫描官方启动器的游戏目录，也可设置
`PRESENCEKIT_MINECRAFT_DIRS` 追加目录，多个目录用系统路径分隔符隔开。扫描复制本机
`figura/avatars` 下的独立目录到忽略版本控制的 `userdata/minecraft/avatars`，按内容去重。
目前仅导入扁平的 avatar.json、bbmodel、可选 PNG 与受限的隐藏原版身体或透明头纱脚本。
其他脚本、链接和嵌套模型包会跳过。导入保留原件，删除原件不删除已导入版本。

选择玩家或角色形象后可拖动预览、查看正背面。试穿不改变游戏，点击「保存并应用外观」才同步。玩家专属项不能授权角色使用。保留原外观时不读取账号皮肤。
管理员通过 `GET /settings/minecraft/wardrobe/preview/{key}` 读取登记且复核内容哈希的模型。只返回静态三角面和内嵌 PNG，支持单模型、单贴图、骨组旋转、逐面 UV 和三角或四边网格。透明头纱按允许的固定模板提取透明度，不执行 Lua、不读取外部贴图，不模拟动画或光效。

本机安装步骤

1. 准备 Java 21 以上开发包、项目虚拟环境和 Fabric 1.21.1 实例，安装 Fabric API 和 Figura 0.1.6，先启动一次 Fabric 以准备 Mixin 依赖。
2. 关闭游戏，运行 `integrations/minecraft/client/install.cmd`。它为每个匹配的实例构建本地专用模组并导入衣柜。
   只编译可用 `.venv/Scripts/python.exe integrations/minecraft/client/install.py --build-only`。
   本机生成的 JAR 含本机目录，不能分发。移动后端或实例后需重新安装。
3. 重建上文 Docker 桥以回传机器人 UUID。重启更新后的后端，在管理面选择实例、两套形象和允许角色自选的衣服。
   留空代表保留原外观。外观保存不切断连接。主模型可以在共玩对话中从授权清单中选择一套，快层无换装权限。
4. 进入同一世界并启动共玩。两人在本机可见时刷新查看加载状态。仅影响本机渲染，不上传模型或更改账号皮肤。
   服务端不提供机器人 UUID、两个身份重合、客户端离线时不会猜测玩家。重连恢复上次选择，不自动进服。

衣柜模组 1.1 在 Figura 装饰聊天、玩家列表和头顶标签时，仅替换已绑定角色的显示名并省略徽章。取角色卡名字，支持中文，Java 登录名与 UUID 不变。没有穿搭设置时仅绑定唯一在线的衣柜实例。旧客户端需要重新安装模组，远程共玩还需同步更新连接脚本。

管理端 `GET/PUT /settings/minecraft/wardrobe` 读取或保存当前角色选择，
`POST /settings/minecraft/wardrobe/scan` 导入，均要求 admin。选择按用户、角色和实例保存；
客户端通过同机文件接收限时绑定，超过 12 秒未更新即解除覆盖。运行中的已配置实例优先于上次编辑的实例。
适配依赖对应版本 Figura 的内部加载逻辑，升级前需重新检查兼容性；离线测试不验证真实渲染或 Figura 权限。
