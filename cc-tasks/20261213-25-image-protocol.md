# PK-25 · 后端生图协议兼容

基线 GitHub main fa06e64167fd796e1bdebecf26542fae6b836030。开工核查 open PR 0，远端 74 分支，66 已为本次基线祖先。其余 8 通过 GitHub compare 检查，均 diverged：
- feature/presencekit-p0-3-registry-sites、p0-4-module-splits、p2-1-scheduler-main、p2-2-llm-split、p2-3-memory-character-split、p2-4-dream-paths-voice-wake-mcp 六支均涉及 core/tools/chat_artifacts.py（另有语音供应商文件）；不合并旧产物实现，验收现有契约。
- feat/toolloop-slim-executor-20261209、release/pk13-20261212 涉及 config.example.yaml；只更改 image_gen 的示例，不带入其他差异。
- 本地并行 feature/pk23b-mobile-relay 无上述运行时代码交集。不改中转、VPS、真实配置或提交私人样本。

S0 现状：admin/static/pages/model-routing.html → js/image-generation.js → admin/routers/settings_llm_image_gen.py（预设）和 image_generation_controls.py（discover/test）。测试与 core/tools/image_gen.generate_image 同调 request_image；标准分支仅 Images generations/edits → data[0].b64_json，正式流程固定 .png，测试失败多为 generation_failed；Runware、Venice 另有特有协议。core/image_gen.py 决定预设可见性、授权及参考图；core/tools/chat_artifacts.py 管理附件。桌面 src/windows/chat/components/GeneratedImage.tsx、src/shared/api/chatArtifacts.ts，手机 lib/models/chat_artifact.dart、lib/widgets/chat_artifact_widgets.dart 消费原附件 ID、kind、mime 及受控下载地址，不接触生成协议或密钥；失败随工具结果返回，不新增前端请求。

施工拆分：
- S1/S2 自动按模型和地址选择，手动覆盖不回退；成功后限时缓存，按实例、角色、预设、凭据、模型、文生图/编辑分隔。支持 Images、Chat、Gemini、Imagen、fal Queue；异步只按明确契约，不猜测其他厂商。
- S3/S4 统一多图和文本，限定只有明确 400/404 入口不兼容才切换一次，测试与生产共享代码。错误分类与安全摘要。
- S5 面板由独立 UI 工区实施。自动默认，手填模型，缓存查看清理及真实探测状态。
- S6 下载仅公网、固定连接地址、逐跳重验、字节/像素上限、实际解码、原子附件批次写入。
- S7 合成协议、负向、管理端与工具端、两角色隔离与回滚。在线矩阵逐格登记授权与测试条件；未经授权不调用计费服务。
