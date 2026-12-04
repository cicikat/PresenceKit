# 沙盒无头浏览器镜像（presencekit-sandbox-browser）

默认沙盒镜像 `python:3.12-slim` 没有浏览器，沙盒子代理调用
`sandbox_render_screenshot` 时会得到明确错误码 `sandbox_browser_unavailable`。
构建本镜像后，子代理即可在沙盒内渲染 HTML、截图并用
`sandbox_inspect_image` 做视觉检查闭环。

## 构建

在本目录（含 `Dockerfile`）执行：

```bash
docker build -t presencekit-sandbox-browser:latest .
```

镜像基于 `python:3.12-slim`，内容：

- `playwright` + `playwright install chromium --with-deps`（无头 Chromium 及系统依赖）
- `fonts-noto-cjk`（中文截图防豆腐块）、`fonts-liberation`

## 启用

沙盒 Worker 节点启动前设置环境变量（默认值保持 `python:3.12-slim` 向后兼容）：

```bash
PRESENCEKIT_SANDBOX_IMAGE=presencekit-sandbox-browser:latest
```

Chromium 需要较大的 `/dev/shm`；Worker 的 `docker run` 已带
`--shm-size=256m`。浏览器截图建议把沙盒内存配额提高到 1536–2048 MB
（`config.yaml` 的 `sandbox:` 块）。

## 备注

- 本镜像在交付环境中**未实际构建验证**（构建机体积/网络受限）；首次使用前
  请在目标机器上完成一次 `docker build` 并跑一个最小截图任务确认。
- 截图脚本由主进程受控下发到容器内执行，参数经 JSON 文件传递，
  不拼接 shell；相对路径 HTML 会经容器内 127.0.0.1 随机端口的临时
  HTTP 服务打开，以保证相对 CSS/JS/图片正常加载。
