# 视觉观测生产者契约

`POST /perception/visual` 是本地客户端向 PresenceKit 提交视觉观测的唯一入口；服务端只接收和做 shadow 分析，不会自行截屏。桌面客户端的截屏/场景变化判断由 PresenceKit-desktop 的对应工单实现。

请求为 `multipart/form-data`：

- `image`：一张当前屏幕或相机图片；服务端只在内存中处理，不把原图写盘。
- `source`：`screen` 或 `camera`。
- 鉴权：Bearer token 必须具有 `sensor.write` scope。

生产者在任何截图前必须先请求 `GET /perception/visual/config`（同样需要
`sensor.write`）。响应只含 `enabled` 和 `cooldown_seconds`，不含视觉模型、地址或密钥；
请求失败按关闭处理，客户端不得截图。该预检与本地用户开关共同构成双闸。

处理前置条件与节流：`visual_perception.enabled=true`（隐私闸门）；视觉连接按 `source` 分流：`screen` 走 `image_presets.routes.screen`（主连接，传输失败才切到 `fallbacks.screen`），`camera` 只走摄像头路由（`video_call`，其次 `video_call_tool`）里通过本机 loopback 校验的连接，永不使用备用连接，没有合格连接时丢弃（trace 记 `vlm_error`）。同一 `source` 成功接收后冷却 5 分钟；冷却或关闭时仍返回 202 与 `accepted=true`，但 `processing=false`。生产者可按固定周期在内存中采样并作场景变化比对，但只在显著变化时上传，不应周期性上传屏幕。

视频电话摄像头不走本接口，而是专用 `POST /video-call/observe`。该链路可选开启帧差分（`video_call_frame_diff.enabled`，默认关闭）：首帧全量描述、之后只描述变化并按 `[major]` 触发主动候选；按需拍照工具始终全量。完整行为与观测见 [feature-control-surface.md](feature-control-surface.md) 的「视频通话帧差分」。

响应 `{"accepted": true, "processing": true|false}`。结果只进入 shadow trace，不注入角色 prompt 或主记忆。管理面以 `GET /perception/visual-trace`（`state.read`）只读查看；trace 仅保存抽取后的场景/活动/置信度/短描述或丢弃原因，保留 30 天。
