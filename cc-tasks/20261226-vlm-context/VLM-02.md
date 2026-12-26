# VLM-02 · 接通所有聊天图片入口并验证路由一致性

P0 · 依赖 VLM-01。此单通过后才开始新功能。

## 工作

- 逐个核对 admin/routers/chat.py、main.py、core/chat_images.py、core/media_processor.py、core/tools/life_media_definitions.py 的上传、拒图回退、回读、补描述和 inspect_image。上传图片按用途取统一计划，产物检查仍走 artifact_vision。入口负责传入操作意图，不再各自选择供应商。
- 保留原生图片块及各协议转换，独立 VLM 沿用已有描述链。原生随聊天成功且索引关闭时，额外视觉请求为零。工具需要文本结果时选择能产出该结果的候选。cached 只读缓存，明确 OCR 请求不改走通用视觉。
- 沿用 core/llm_failover.py 的副作用保护。区分明确拒图、超时、权限拒绝和已输出内容，按既有错误策略和总时限回退。切换聊天模型时重新核对图片能力，不重放工具、不重复发言。多图局部失败保留原序号。
- 复用 core/image_observability.py，按操作记录候选、命中、跳过原因、错误类别、耗时与计数。禁记原图、文字内容和密钥。清点旧判断，确认无调用后按仓库约定另列清理项。

## 接轨验收

桌面、手机、QQ 覆盖无配文、多图、工具续轮。分别验证原生成功、拒图转独立、原生关闭直接独立、独立主备、OCR、本地限制和全部失败。切换档案后重看旧图，核对实际发送目标、附件顺序、调用数与单次投递。索引开关不改变首轮路由。

复用 tests/test_chat_media.py、tests/test_native_image_input.py、tests/test_vision_inspect.py 和预设测试。交付每个入口的实际请求证据与失败分支，特别验证独立 VLM 在原生关闭时仍具备完整功能。
