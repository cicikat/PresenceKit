<!-- 导航头（文档重构全量批，2026-12-02）：本篇由 `docs/three-repo-interface-catalog.md` 第 676–736 行逐字切分而来，正文未改写、未删字。原文件已变为指针页：`docs/three-repo-interface-catalog.md`。类别：现行契约（三仓契约区） -->

## 4. 核心请求/响应合同

### 4.1 Reality chat（桌面与手机共用 pipeline）

```json
{
  "message": "用户消息",
  "reply_to": {
    "text": "可选的被引用文本",
    "ts": 1770000000,
    "message_id": "opaque-turn-id:assistant",
    "focus_text": "可选的被重点引用气泡文本",
    "segment_index": 1
  }
}
```

响应的稳定字段：

```json
{
  "reply": "助手正文",
  "emotion": "可选情绪标记",
  "turn_id": "opaque-correlation-id",
  "msg_id": "opaque-correlation-id"
}
```

`reply_to` 可省略；旧后端忽略它时，客户端必须退化为普通消息。`msg_id` 缺失时才允许
短时内容指纹兜底，不能把指纹当正式协议键。body 不接受权威 `char_id`；固定会话由
`X-Presence-Session` 提供，见 [session-scope-contract.md](session-scope-contract.md)。

引用内容通过 `reply_to` sidecar 保存与下发，不拼入用户正文。`message_id` 可选，核验状态为
`verified`、`unverified` 或 `unavailable`；服务端核验成功时采用台账作者、时间与有界原文。
历史 `.md`、user event、短期历史及 stopped turn 的旧引用前缀仅在读取投影时剥离并恢复 sidecar，
不批量重写存量数据，不剥正文中间的同形文字。

`focus_text` 最多 200 字，`segment_index` 为可选的非负整数气泡下标。长按单泡时双端携带
整条消息锚点与该泡文本；预览优先展示 focus_text。后端只将能在服务端原文中匹配的切片
作为 verified 重点句，可规范化空白；仅有下标时按 UI 分泡规则取段，重复同文用下标消歧。
伪造或无效子锚点静默降级为原整条引用，未传新字段的旧客户端行为不变。
引用仍在最终 9_history 时只额外突出重点句；否则保留最多 200 字短预览与 message_id 回读索引，
不默认注入长篇原文。结构化 Markdown 视为单泡，普通文本按非空换行段分泡。

### 4.2 Mobile durable queue

```text
GET /mobile/poll?limit=20&after=<lastAckedSeq>&wait=<0..60>
→ { ok, active, messages, count, cursor, error? }

POST /mobile/ack
{ "ack_seq": 42 }
→ { ok, remaining, error? }
```

队列消息至少包含 `id`、`seq`、`content`、`user_id`、`timestamp`，可带 `char_id` 和
`behavior`。`poll` 不销毁消息；只有 ack 成功后后端才清理已确认范围。前台和后台必须
共享 `lastAckedSeq`、`seenMobileMessageIds` 与同一去重顺序。`seq` 是 origin+owner 共享
游标，不是 per-char cursor：可按 `char_id` 显示过滤，但不得跳过未消费角色却推进
`ack_seq`。拟议规则见 [session-scope-contract.md](session-scope-contract.md) §5。

### 4.3 Sensor 两条接口不能混用

`/sensor/push` 是手机周期性客观指标上报；`/sensor/realtime` 是桌面/手机实时上下文快照。
前者的字段可为 `steps`、`battery`、`location`、`screen_sessions`，后者包含受窗口和隐私
策略约束的 `input`、`focus`、可选 `screen`。把两者合并会破坏 health state 与 realtime
snapshot 的不同保留/隐私语义。

### 4.4 Dream / 群梦

- `/dream/enter` 冻结本场 mode；`/dream/chat` 不得把 Dream 消息写回 Reality transcript。
- `/dream/wake` 是软挽留闸门；确认后 `/dream/resume` 恢复，强退仍由 `/dream/exit` 完成。
- 群梦使用 `/group/{id}/dream/*`，状态、设置、发送、退出与 transcript 是独立域；群梦
  回复由 WS round/stream/channel 帧或 transcript 轮询承载，不改写单人 Dream 协议。
- 回放接口只读，不启动 pipeline、TTS、实时去重或状态写入。


### 4.5 `/chat-log/{date}` 顺序层合同（2026-12-03 工单 Phase B，向后兼容新增）

- 条目按轮次因果归组排序：带 `turn_id` 的 `tool_activity` 绑定其轮次锚点（用户消息时间），紧邻该轮次合并条目（其 `ts` 为回复完成时间）之前返回；无 `turn_id` 的独立（autonomy）工具按自身 `ts` 排在相邻轮次之间。同一分钟内无精确 `ts` 的条目按文件自然顺序保序，绝不因缺 `ts` 被排到晚条目之后。
- 工具展示不再受 Prompt 层 action_trace 30 条环淘汰影响：展示索引持久化在 conversation_control 同 scope SQLite 的 `tool_display` 表，历史日期内已完成工具链不会因后续工具调用而消失。action_trace 的 30 条环约束仅保留给 Prompt 10.5 层，未改动。
- `request_id` 回填以 conversation_control 的持久投影（executions 绑定的 `turn_id → request_id` 及 `turn_request_links`）为权威来源；桌面端带 `X-Presence-Chat-Request` 的请求不依赖 `mobile_realtime` 开关即可在 `/chat-log/{date}` 返回 `request_id`。
- 解析新增可选字段 `user_turn_id`：来自用户侧页脚的轮次 id，仅作分组键；条目的规范 `turn_id` 仍只由助手侧终结页脚设定。正文中的普通 Markdown `---` 分隔线与 `## ` 标题不再截断或切碎消息块。
