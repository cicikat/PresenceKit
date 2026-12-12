# G3-15 验收记录 · 搜索与常用入口

- 基线：3dea5965427b64116a9a8e6366160136f6b47e30。红测与工单：b31c98a22c8541a291a1b65fbf7081a7767d38c7。产品：ef9b1981c09e5ab8bc24105127fde69cb5da7ceb。
- 真实隔离 FastAPI TestClient + Playwright：每次创建临时配置、随机部署密钥及合成角色，拦截非本地请求，拒绝除工具循环设置外的 UI 写入。实际登录 /，不是直调跳转函数。独立 /onboarding 能登录，工具许可仍默认否。
- 改前：35 个页面资源完成后，中继、后台唤醒、每日发言、主动消息、工具循环、多步工具调用、FCM、模型路由、安静时段、超时、统一登录 11 组均无命中。改后按此顺序可选目标数为 1/2/2/2/2/1/1/1/2/3/1（不计收藏星号）。原保险箱、通知、手机、工具、梦境由 1/1/8/3/1 到 1/2/10/6/1。
- 复用原页面与分区表、goto、已有工具表单；工具真正挂载后展开。中继首版在窄屏会因诊断晚到被挤到视口外（实测 y=1321px），已在定位前等待诊断结果。全局发言预算旁复用既有 effective-state：今日全局已用/上限、间隔结束时刻或已过/已达上限、角色就绪或阻塞原因。间隔不是承诺发送时间。安静时段只到真实分项，不新增统一开关。状态页入口另由 16 联调。
- 三档每档从搜索选择上述 11 项及角色发言、语音总开关、投递记录、部署诊断、自主工具/整理超时、通话静默，共 18 次。复核真实焦点在目标内且目标在可见窗口，搜索列表自身无横溢；读取前后临时配置字节一致。工具循环首次加载额外扣留 400 ms；高级项自动展开，保存时唯一 POST 字段 retry_max_steps，回读临时配置值、展开状态、滚动值。
- Chromium：1440 日间 1142→1142、480 夜间 1427→1427、360 日间 1452→1452；无 JS 错误。
- Edge（一次性配置）：1440 日间 1142→1142、480 夜间 1427→1427、360 日间 1452→1452；无 JS 错误。
- Chromium 与 Edge 均验证 Ctrl+K、Shift+Tab 和 Tab 边界、Escape 关闭与焦点返回。收藏仅写 ["relay"]，刷新保留；已登录的合成 owner 在关闭统一登录后点击旧收藏实际重新核权且留在原页，再打开隐藏未授权收藏。重新授权后可解除收藏。身份接口合成 503 不执行直达。
- PK17 原浏览器脚本（真实前端、合成 API）通过：1440 / 480 各保存前后滚动值均为 7454 / 12680，焦点、展开、草稿、角色及头像行为通过。架构门 35 fragments / 77 scripts，innerHTML=248、html_on=37。
- 相关非浏览器测试 66 passed / 13 deselected。原 G2-12 调度与自主活动浏览器测试另跑 12 passed / 26 deselected，含切角色、慢保存、重试、草稿与跨卡联动。

复验（已安装项目依赖与浏览器的隔离环境，在仓库根运行）：

```text
python -B -m tests.admin_p2_15_browser
python -B -m tests.admin_p2_15_browser --edge
python -B -m tests.admin_p2_15_browser --identity-only
python -B -m tests.admin_p2_15_browser --identity-only --edge
node tests/admin_architecture_gate.cjs
node tests/admin_save_identity_browser.cjs
python -B -m pytest -q -p no:cacheprovider -m "not browser" tests/test_admin_navigation_ui.py tests/test_admin_i18n_assets.py tests/test_admin_g2_loop.py tests/test_admin_p112_schedule.py
python -B -m pytest -q -p no:cacheprovider -m browser tests/test_admin_p112_schedule.py
```

无生产访问、设备投递、外部调用、推送或部署。测试的等待时间仅用于模拟慢响应，不是线上性能结论。
