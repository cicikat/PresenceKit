# 视觉观测生产者契约（已退役，指针）

2026-12-10 工单 C 删除：周期视觉观察的影子上传入口（POST /perception/visual、
GET /perception/visual/config）已随功能一并删除，本契约不再现行。
原文移至 docs/archive/companion/visual-perception-shadow-removed-2026-12-10.md。
visual-trace 观测页与 GET /perception/visual-trace 端点亦经 cici 拍板于同日一并删除。
保留链路：按需截屏 observe_user_screen（screen 路由）、视频通话摄像头链、chat_upload
图片识别链；统一图像 trace 的记录接口（core/image_observability.append）保留，
仅不再有管理面页面读取。
