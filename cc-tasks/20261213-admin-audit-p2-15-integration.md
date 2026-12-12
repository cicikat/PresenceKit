# G3-15/16 联合回归

基线 4ffeba99c0d0cb0a66f13672b84af13ae29da4b5。15 单独通过；合并后 480 夜间在投递记录有焦点却因上方概览延迟填充移至 y=943，离开 900 高的视口。模拟状态读取慢于首次跳转，须等真实概览就绪，定位回执标题且保留原表格区域的键盘焦点；不改宽度、表格、接口或权限。重验命令面板、状态入口和 PK17。

## 改动与验收

- 回归测试 9205d8cc6a46861a6ca76ac34ffdf58fed0cafef，产品 d6f84da1c9c619575c1914b43a4995195fa89f65。在概览本次加载时标记 aria-busy，仅当前请求清除。投递记录跳转等概览完成或就地显示失败，再对齐固定标题 status-delivery-label，键盘焦点保留在原 autonomy-delivery-receipts 区域。不改 CSS、接口与权限。
- 实际 FastAPI 临时配置登录 /，仅合成记录；/onboarding 独立验证。python -B -m tests.admin_p2_15_browser（再加 --edge 复跑）：每个浏览器 480 夜、360 日、1440 日各 18 次点击 / 键盘直达。第 13 步扣留 /admin/autonomy/status 400ms，等上方占位消失后标题完整在视口内，main.scrollLeft=0，原表格区域仍持有焦点且可见。两个引擎共 108 次，无 MISS 或 JS 错误。工具循环单字段保存滚动值分别 1427、1452、1142，前后不变。
- ADMIN_G3_WIDTH 分别设为 480 / 360 / 1440，python -B -m tests.admin_g3_status_actions：每宽 33/33，原回执区域纵向位置和键盘焦点新增断言通过，横向检查保留。三组均只记录合成角色无头像的预期 404，无 JS 错误。
- node tests/admin_save_identity_browser.cjs：1440 宽滚动 7454→7454、480 宽 12680→12680，焦点、展开、草稿、角色与头像通过。node tests/admin_architecture_gate.cjs：35 fragments / 77 scripts / innerHTML=247 / html_on=37，PASS。未访问生产或推送部署。
