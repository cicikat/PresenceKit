<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/scheduler.md` 第 1–172 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/scheduler.md`。类别：现行真相（scheduler 模块包） -->

# docs/scheduler.md — 调度器设计

T8-G：启动、状态、手动触发和日记共享标记直接依赖 `core.scheduler.loop`；
Watch 事件直接依赖 `core.scheduler.triggers.watch.on_watch_event`。
`core.scheduler.__init__` 不再重导出函数，也不在 package import 时初始化 loop；
Agent Runtime 类型同样从 models / process_runner 定义模块读取。

T8-F：时间节点、Watch 与节日提案在构建时固定 ctx.char_id，并传到延后的
execute_prompt；不再由 loop._char_name 查询执行时活跃角色。显式无角色不出提案。
节日读取同角色卡，假期历史读取固定 uid/char_id；账户余额维护通知没有角色主体，
使用中性文案。准入、预算、signal/autonomy 与停止边界不变，见
[T8-F/G 收口](docs/archive/companion/migration-cutover-t8-f-g.md)。

第一轮手机环境：phone_ambient 默认关闭，经 signal_adapters → enqueue_signal
→ runner → talk_owner → turn_sink；没有客户端直接发言路径。每种事实至少两次、跨度30秒
建立稳态及确认边沿，置信度不低于0.7，间隔超过120秒重新建立基线；光照/姿态冷却600秒，
匿名使用窗口3600秒。使用概况只描述滚动窗口，不代表连续使用或身体状态。
独立授权修订、凭据、Reality session、角色及新鲜度在排队后和投递前复查。
DND、Dream、预算、对话锁、无人接收和现行发言规则继续有效。

272 A：定时提醒区分用户和角色自己；生成失败不发硬模板，见 [reminder-target.md](reminder-target.md)。

273：autonomy tick 前有界扫描 QQ 空间的新说说/收到回复，仅产生候选不生成台词；复用同一 scheduler owner，无新 worker，最长 45 秒。热设置、基线与覆盖限制见 [qzone-integration.md](qzone-integration.md)。

## IME 扫描

## HDS 本地心率

新版管理面入口位于角色行为的身体信号模块；例行来源与发言预算位于自主管理能力。diary_inject（每六小时读日记注入 diary_context）与 diary_reminder / diary_share_reminder 已于 2026-12-10 随 Obsidian 日记同步一并删除（工单 G）；日记的主动阅读归 agent 按需工具调用，diary_context 无注入后自然为空。

`hds_local.enabled` 默认关闭。启用后独立监听 `hds_local.host:port`（默认 3476），
接受 HDS 本地模式发往根路径的 HTTP `PUT`。`source_mode: auto` 按选中网卡
当前 IPv4 网段限制来源；`manual` 才使用 `allowed_subnets`。电脑 DHCP 地址变化
无需修改配置，管理面调度器页会显示当前可填写的局域网 URL。
单条报文最多 8 KiB；该入站链不使用系统 HTTP 代理。示例配置见 `config.example.yaml`。
样本保存到 uid 全局 `health_state.hds_samples`，最多保留 1440 条，并有只读
`GET /watch/hds-local`（`state.read`）可查看最近 20 条和最新接收时间。
角色可通过只读工具 `read_hds_heart_rate` 按需读取最新样本及其新鲜度、近 3 分钟统计、上次自动化评估和候选；调用工具本身不运行推断、不产生候选。
`hds_local.character_read_enabled`（默认 true，管理面调度器页「允许角色读取心率」）是接收之外的第二层同意：
关掉后 `read_hds_heart_rate` 不再下发给模型，接收与自动化评估不受影响。
调度器页同时显示该工具近 24 小时 / 近 7 天的命中数与最近一次时间，取自 `GET /watch/hds-local` 的
`character_reads`（源自工具审计，不含参数或结果），用于区分「工具没暴露」和「暴露了但角色没调用」。

autonomy 每 tick 读取近 3 分钟样本，至少 3 条、跨度至少 15 秒；结合近 30 分钟
基线识别持续高位或相对变化，同方向 20 分钟内至多产生一次候选。
候选仍走 autonomy 的准入与发言闸门。旧 `/watch/event` 心率捷径不进入此链。
该规则只用于对话时机，不作医疗判断。

既有 scheduler 循环在 autonomy tick 前执行 core.ime_awareness.tick，外层45秒上限；没有新增全局 worker，接收 HTTP 不调用模型。


> 主动性架构边界：调度器和 sensor 只产生候选 signal，不生成台词。signal 在一个 tick 内合并为单一 autonomy opportunity，由 `core/autonomy` 完成评估；`talk_owner` 是主动消息进入 `turn_sink` 的唯一出口。契约、状态观测和旧直发迁移清单见 `docs/modules/autonomy/autonomy.md`。
>
> 工单 260 F：真实播放生命周期事件先写入听歌账本，再可作为 low-trust `source=music_playback` 候选；Dream 阻断发言不回滚账本。
>
> 工单 265：视频电话摄像头周期识别结果按 60 秒间隔可入 `video_call_camera` 候选，即使画面未变化；候选不直发。屏幕实验性视觉观察不参与此触发。

---

## 定位

调度器负责**他的主动行为**——不等用户发消息，自己在合适的时机触发。

```
core/scheduler/loop.py           ← 主循环 + 工具函数 + 冷却管理
core/scheduler/gating.py         ← proposal 收集、状态/冷却/defer/DND 过滤、每 tick 选一
core/scheduler/execution.py      ← proposal dry-run/live 执行收口，成功后才 mark
core/scheduler/defer_queue.py    ← defer 队列（内存态）：age 跟踪 + 过期 force_send/drop
core/scheduler/proposer_registry.py ← 原生 proposer 注册表
core/scheduler/rhythm.py         ← presence、逻辑日、时间窗比例等节律 helper
core/scheduler/overflow_bucket.py ← Overflow 五类只读信号与加权分数
core/scheduler/triggers/         ← 各触发器独立文件
    time_based.py                早安 / 晚安 / 随机消息 / 天气 / 日记 / 记忆衰减
    period.py                    生理期关心
    memory.py                    未完结话题追问 / 主动回忆
    birthday.py                  生日多段触发
    timenode.py                  时间节点感知
    festival.py                  节日 + 长假加速
    episodic_sweep.py            mid_term 老化扫描，批量晋升情景记忆
    garden_water.py              花园自动浇水
    garden_daily.py              花园 harvest/vase 每日扫描
    hidden_state_decay.py        用户隐性状态衰减（12h）+ 基线收敛（7d），不发言
    event_log_salvage.py         event_log 归档前抢救持久事实（24h，每次上限3文件），不发言
    memory_janitor.py            闲时整合 pass：episodic 近似重复合并 + 向量库一致性核对（24h，深夜时段），不发言
    memory_consolidation.py      默认关闭的 dossier 静默整合：夜窗/空闲/预算/公平调度，不发言
    event_edge_proposer.py       有界模型候选关联边（per-scope cooldown + daily budget），不发言
    private_exchange.py          角色间私下往来：深夜/闲时低频受限会话，产物只回流关系层（Brief 86），不发言
    spend_monitor.py             API 余额每日检测；仅生成充值提醒和台账，绝不自动付款
    watch.py                     Apple Watch 心率 / 睡眠事件
    reminders.py                 到点备忘录 proposer
    sensor_aware.py              sensor 实时状态 → 主动开口（代码默认关闭；`config.example.yaml` 与实际部署为开启，见下文 sensor_aware 一节）
    overflow.py                  多种真实理由累计溢出后主动联系
    dream_exit.py                出梦后由做梦角色主动开口一次
    letter_writer.py             情感事件驱动的真实邮件来信
    dnd.py                       请勿打扰状态（已实现，R2-D 已接入 main.py）
```

## 支出余额观测（Brief 57 / 127）

`spend_monitor` 是每日 maintenance check，不具备支付、充值、下单或资源操作能力。Brief 127
增加 `kind: aliyun_bss`：它只签名调用 BssOpenApi `QueryAccountBalance`，从有效运行时配置的
`spend.aliyun_bss.access_key_id` / `access_key_secret` 读取专用 RAM 凭据。将这个块放进
`config.yaml`；`secrets.local.yaml` 是管理面密码本，不参与此读取链。provider 配置中的任何
凭据字段都不会被读取。

专用 RAM 用户只附加以下自定义策略，且不要为该用户附加任何其他 RAM/BSS 策略：

```json
{
  "Version": "1",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["bssapi:QueryAccountBalance"],
      "Resource": "*"
    }
  ]
}
```

这比 `AliyunBSSReadOnlyAccess` 更窄；后者仍包含账单、订单等其他读取能力。阿里云也接受
兼容 action `bss:DescribeAcccount`，但本策略使用 API 名对应的 `bssapi:QueryAccountBalance`。

开关、阈值和提醒金额应放在 `config.yaml`：

```yaml
spend:
  aliyun_bss:
    access_key_id: "YOUR_DEDICATED_RAM_ACCESS_KEY_ID"
    access_key_secret: "YOUR_DEDICATED_RAM_ACCESS_KEY_SECRET"
  enabled: true
  daily_cap: 100.00
  monthly_cap: 100.00
  payee_whitelist: [aliyun_bss]
  balance_providers:
    - name: aliyun_bss
      kind: aliyun_bss
      threshold: 50.00
      balance_field: available_cash_amount
      topup_amount: 100.00
      timeout_s: 10
```

成功检查会在 `data/runtime/spend/ledger.jsonl` 写一条 `action=balance_check`、
`status=observed` 记录，并保留 `AvailableCashAmount`、`AvailableAmount` 和服务端
`Currency` 的非敏感观测值。低于阈值才接续原有 `proposed -> notified` 合同；它只是人工
充值提醒，绝不执行付款。请求失败或响应格式无效写 `status=check_failed`，不产生 proposal。

管理面提供 `POST /spend/check`（admin scope）强制执行一次只读检查，并返回不含余额、URL 或
凭据的 provider outcome。之后用 `GET /spend/ledger` 确认 `observed` 或 `check_failed`
记录，即可确认观察期 Day 1 已开始。通用 API 调用总账只记录固定 provider、耗时与
`ok`/失败类别，不记录请求 URL、AccessKey 或 secret。

---

### Scheduler/autonomy effective state (Brief 153)

P2 将最后一次 owner 聊天时间放在 `core/conversation_activity.py`。T2 已删除 scheduler 的三个活动时钟转发入口；main、owner chat、gating、autonomy 直接调用该唯一所有者，默认 120 秒窗口及严格小于边界保持不变。切断与验证见 [T2 报告](docs/archive/scheduler/migration-cutover-t2.md)。视觉 trace 清理由 scheduler 直接调用 `core.image_observability.prune()`。候选阶段仍以 Signal、Opportunity、Run 及投递 attempt 回执各自记账。调度触发 stamp、模型评估冷却和发言预算分别度量不同事实，不能合并为同一个时间戳。

2026-11-22 对最近四天保留的 100 条 run 做只读统计，其中 93 条 `circuit_open`、6 条 `blocked_user_active`、1 条 `llm_failed`。这批保留记录中 99 条止于准入，无法计入模型沉默次数；另有 18 条手机持久收件 ACK。保留记录有上限，不能用这批数据推断四天内的完整拒绝率或取消现有闸门。

调度器总闸、例行来源闸、autonomy 配置/代理覆盖、talk gate、冷却与预算的读取统一使用
`GET /admin/autonomy/effective-state`。`core/autonomy/effective_state.py` 是运行时解析
入口；生产消费者也从该模块读取相同 effective 值，避免管理面把多个配置端点拼成另一套
语义。响应中的 `runtime_consumer` 记录每个显示开关唯一消费点，`restart_required` 用于
明确热加载/持久状态是否需要重启（当前这些开关均不需要）。

trigger 生命周期注册表位于 `core/scheduler/gating.py::TRIGGER_MIGRATION_STATUS`，除
`migrated`、`maintenance-only`、`retired` 外，autonomy 原生 interval/schedule/overflow、
desktop wake 和外部事实来源标为 `active`。未注册名称不会被管理面静默推断为 active。

