# 设备端 WebSocket 协议（channels/device_ws）

> 文档重构二期补写（2026-12-02，CONTENT-PLAN M6 候选核实后落篇）。设备端（ESP32 等具身硬件）与后端之间的 WebSocket 协议。帧格式与桌面端保持完全一致（板子与 PC 客户端共用解析逻辑），但连接管理是独立单例，两端互不踢线。

## 端点与鉴权

- 端点：`ws://<host>:8080/ws/device`，在 `admin/admin_server.py` 注册（`ws_device_endpoint`）。
- 鉴权与 `/ws/desktop` 相同：仅 `Authorization: Bearer`，`authenticate_ws(websocket, "ws.device")` 不通过则以 1008 关闭。
- 单连接：新连接进来时旧连接被强制断开（`channels/device_ws.py` 模块级单例 `_current_ws`，与 `channels/desktop_ws.py` 不共享状态）。

## 连接语义

- 出站帧走队列 + 单 writer 任务（模块 docstring 注明为 CC-18 问题 B 的修复）：`enqueue_json()` 只做内存入队不 await 网络，真正的 send_text 收敛到 `_writer_loop()` 一个协程；队列上限 64 帧，满时丢弃并记日志；连续的 `message_stream_delta` 帧在 writer 侧做聚合（单帧上限 512 字节），防固件解析超长帧。
- 心跳：服务端每 20 秒发 `{"type":"ping","source":"server","ts":...}`；客户端须回 pong；超过 70 秒未收到 pong 强制断开（close 1001，reason "heartbeat timeout"）。
- ack 语义：`channel_message` 不等 ack（fire-and-forget）；`action` 推送后等 ack（`_pending_acks` 按 msg_id 挂 Future），超时返回 (False, "timeout")。

## 帧类型

服务端 → 设备（均在 device_ws.py 内构造）：

| type | 说明 |
|---|---|
| `hello_ack` | 对 hello 的回应，带 `server_version: "1.0"` |
| `ping` | 心跳（见上） |
| `channel_message` | 通道消息（不等 ack） |
| `message_segments` | 分段消息 |
| `message_stream_start` / `message_stream_delta` / `message_stream_end` | 流式消息三段（delta 走队列聚合） |
| `action` | 设备动作推送（等 ack） |
| `group_round_start` / `group_round_end` | 群聊回合开始/结束标记（前端锁/解锁输入） |

设备 → 服务端（`_handle_message` 分发，仅三种，其余记 debug 日志忽略）：

| type | 处理 |
|---|---|
| `hello` | 回 `hello_ack` |
| `pong` | 刷新 `_last_pong` |
| `ack` | 按 `msg_id` 唤醒 `_pending_acks` 中等待的 Future |

## 状态观测

`is_connected()` 与 `get_connect_time()`（当前会话被接受的 epoch 时间，未连接返回 0）供其他模块查设备在线状态。

## 与桌面端协议的关系

帧格式一致，但这是两套独立实现：桌面端在 `channels/desktop_ws.py`（协议正文见桌面仓 `docs/protocol-v0.md` 与本仓 contracts 对照表中的 desktop 行），设备端在本篇。改帧格式时两边与桌面仓协议篇要同步核对。

## 依据（代码出处）

- `channels/device_ws.py`（模块 docstring、`handle_connection`、`_handle_message`、各 push 函数、`_heartbeat_loop`、出站队列与 writer）
- `admin/admin_server.py`（`/ws/device` 端点与 `authenticate_ws` 鉴权）
- 对照：`channels/desktop_ws.py`（桌面端独立单例）
