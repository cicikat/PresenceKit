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

## 自动判定、手动回滚与请求边界

| 模型名/根地址 | 自动首选 | 唯一备选 |
| --- | --- | --- |
| gemini-*-image、nano-banana（兼容网关） | Chat + text/image | Images |
| gpt-image、seedream、qwen-image、grok、z-image，其他未知名 | Images | Chat |
| imagen-*（兼容网关） | Imagen predict | Images |
| Google 原生 generativelanguage.googleapis.com（不含 /openai），或 Gemini 的 /v1beta 原生地址 | Gemini generateContent；imagen 用 predict | 无，不将原生凭据改投其他接口 |
| queue.fal.run | fal Queue | 无 |

以上是协议选择而非模型可用性声明。仅当原始 HTTP 400/404 明确指出此协议/入口不支持时才换一次；单纯 404、模型不存在、鉴权、额度、限流、审核、网络超时、5xx、无图及取图失败均不重发。没有额外付费探活。提示中保留安全的上游诊断短语和状态码，未知错误不回显原始正文。工具层将超时、中断、5xx 标为结果未知，禁止诱导重复提交。

在管理面板「模型路由 → 图像生成」填写根地址、密钥和模型；新建默认自动。已有明确 openai_compatible（Images）、Venice、Runware 按旧选项保留，不自动重写。若原来误选 Images，需要编辑一次改为自动保存；锁回手动即绕过缓存和换协议。测试模型非空时只验证测试模型，并显示实际模型。生成测试与正式生成共用请求、校验和归一化，前者不落入聊天。缓存仅进程内 6 小时、最多 256 项；当前角色在各预设下查看、清除，编辑与非编辑分别命中。模型不设白名单。

Images 使用 generations / multipart edits；GPT Image 自动去掉 response_format。Chat 参考图随 image_url part；Gemini 用 inlineData；Imagen 参考图报不支持。本次新增的参数从预设 extra_params 读取 n/seed/quality/aspect_ratio/size，工具仍能指定宽高；不新增首轮工具定义。按目标协议筛选，未映射的通用字段记字段名，不记录值。图文混排保留受限文字说明；每批最多四图，单张 25 MiB、总计 50 MiB，PNG/JPEG/WebP 单帧实际解码检查，最多 4000 万像素。下载仅允许 HTTP:80/HTTPS:443 公网，按次解析并用校验后的数值地址连接，不经系统代理，不带聊天凭据或供应商密钥，最多三跳并禁止 HTTPS 降级。每批写入共享附件索引后才向角色交付，失败撤销本批已写文件。

异步是 fal Queue 的具体实现，而非通用代理协议。支持 owner/app[/endpoint] 名，按原主机、owner/app、request_id 构造状态、结果和取消路径，避免带密钥访问回调链接。2 秒间隔、最多 55 次轮询，全链预算 120 秒，已知任务取消请求另限 2 秒，不保证上游已停止计费。图生图限有明确 image_url 合同的 fal-ai/flux/dev/image-to-image、fal-ai/flux/{dev,schnell}/redux；其余不静默丢图。未实现 Kling、即梦、Vidu、Pixverse、MJ 各家特有提交与轮询；不声称供应商全部兼容。原生 Google 仅覆盖 API key 契约，不包含 Vertex OAuth。

参考：[OpenAI Images](https://developers.openai.com/api/reference/resources/images/methods/generate)、[Chat 图像响应](https://openrouter.ai/docs/guides/overview/multimodal/image-generation)、[Gemini generateContent](https://ai.google.dev/api/generate-content)、[Imagen predict 响应示例](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/image/generate-deterministic-images?hl=es)、[fal Queue](https://fal.ai/docs/documentation/model-apis/inference/queue)、[fal FLUX 参考图](https://fal.ai/models/fal-ai/flux/dev/image-to-image/api)。

## S7 验收与实测登记

合成数据：两角色各四模型分别校验协议、附件落盘与读回。Chromium 1440 与 390 两种宽度各跑 9 次探测，管理面板 → FastAPI admin 认证 → 临时 YAML → 合成 HTTPX 上游，验证目录失败手填、首选协议、换协议后命中、A/B/A 隔离、清除、旧手动、401/超时不重发、无密钥回显。脚本 python -m tests.image_generation_http_browser。无线上调用。

| 模型 | 合成 A/B | A · CircleCat | A · 直连 | B · CircleCat | B · 直连 |
| --- | --- | --- | --- | --- | --- |
| gemini-3.1-flash-lite-image | Chat 已落盘 | R | D | R | D |
| z-image-turbo | Images 已落盘 | R | D | R | D |
| gpt-image-1 | Images 已落盘 | R | D | R | D |
| qwen-image | Images 已落盘 | R | D | R | D |

A/B 是两个隔离测试身份，不是线上角色。R=未实测，缺明确授权的该实例中转地址、模型及调用预算；D=未实测，缺明确授权的供应商直连端点、模型、密钥和调用预算。R/D 的命中协议及耗时均未知，未落盘。原工单所述历史 400/200 并非本次部署后的结果。

下一步每格独立执行，脚本默认仅打印计划，无请求。仅在授权后才加 --live，密钥由本机交互隐藏输入，不入命令行、文件或聊天。默认最多一次提交，通过 --max-submissions 2 才允许一次有条件的协议切换。使用纯色圆形测试提示、临时目录及独立授权身份，输出协议、耗时、提交次数、读回验证文件数，自动清理临时附件。它不修改生产角色和设置，不替代真实实例验收。

    python -m scripts.pk25_image_probe --instance a --route circlecat --base-url https://example.invalid/v1 --model gemini-3.1-flash-lite-image

## 本地施工检查点（2026-12-13，未推、未发布、未上线）

工作分支 feat/pk25-image-protocol，基线 fa06e641。提交按顺序：

- 84325329：S0 基线审计与计划。
- 6768c848：S1–S4、S6 核心、管理 API、批量原子交付。
- de8dce7d：S5 面板与兼容测试。6fad5537：浏览器与真实 FastAPI 的集成测试。
- c8a87eb5：S7 离线矩阵、工具失败凭据、限量探测脚本、文档。未携带任何真实供应商凭据、私图、私有角色资料或请求记录。

复核命令（仓库根目录，使用对应 Python 环境）：

1. python -m pytest -q tests/test_pk25_images.py tests/test_pk25_image_boundaries.py：3.10 版 67 passed；3.12 同组加 tests/test_admin_architecture_gate.py 计 71 passed。后者需 Node 可解析 acorn；node tests/admin_architecture_gate.cjs --root admin/static 通过，35 fragments / 72 scripts / innerHTML 248 / html_on 37。
2. python -B -m tests.image_generation_http_browser：1440/390 均 9 probes、A-B-A、0 errors。浏览器仅与本地挂载的 FastAPI 和合成上游交互。
3. python -m pytest -q tests/test_pk25_images.py tests/test_pk25_image_boundaries.py tests/test_image_gen.py tests/test_image_gen_reference.py tests/test_image_generation_controls.py tests/test_runware_images.py tests/test_venice_images.py tests/test_chat_artifacts.py tests/test_web_image_attachment.py tests/test_image_observability.py tests/test_admin_image_connections.py tests/test_admin_image_preset_ui.py tests/test_artifact_preview_contract.py tests/test_media_faults.py tests/test_admin_architecture_gate.py tests/test_ar02_dependency_directions.py --tb=short：补最后 8 个 S7 双身份样本前的宽组，550 passed、20 failed、4 skipped。未将重跑数据与此混算。
4. 宽组 4 个跳过为未找到 acorn，补 NODE_PATH 后如第 1 项均通过。20 个失败均在同机洁净 fa06e641 复现：
   - tests/test_ar02_dependency_directions.py 的 large_backend_modules_do_not_grow（prompt_context 216/215）、t31_registry_sites_match_individual_review（scheduler/loop 778 对旧清单 777）、migration_cutover_has_no_new_or_stale_dependency_debt 和 t1_http_dependency_boundaries_are_zero（settings_onboarding 两条私有导入）。未修改基线阈值或清单。
   - python -m pytest -q tests/test_ar02_dependency_directions.py -k "ci_entrypoints_enforce_debt_convergence or ci_entrypoint_selects_target_not_the_expanded_head or main_push_ci_uses_event_before_and_fails_closed"：基线同一受限环境有 16 failed、5 passed；PK25 工作树在正常权限下临时 Git 仓样本 21 passed。未向项目远端 push。
5. git diff --check fa06e641..HEAD 通过。上一节脚本已验证非 --live 仅返回 not_run 及路由计划。S7 的真实直连、中转、线上双实例均仍未验收。
