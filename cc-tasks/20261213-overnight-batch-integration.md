# 2026-12-13 · 夜间后端批次本地集成回执

## 基线与组合

- 原已上线后端基线：fa06e64167fd796e1bdebecf26542fae6b836030。
- 中继合同和填写页：1335a0fe / d17ad0f5；对应手机分支 da9800b 已独立验收，不在本仓。
- PK-24：d3073232；PK-25：0ea3aa53；本地合并树 293f4c7dcc097c17d82c21511177ef7ea6a3180a。
- 合并冲突仅管理页面的公共 JS / i18n / fragment 缓存版本，采用统一批次版本，保留两页独立资产。原三条分支保留。

## 联合验证（全为隔离或合成证据）

- pytest 定向 140 passed、1 browser 用例因默认标记未选；单独以 pytest -m browser tests/test_pk23b_relay_admin.py 通过。
- 定向文件：tests/test_pk24_anchor.py、tests/test_pk24_cleanup.py、tests/test_pk25_images.py、tests/test_pk25_image_boundaries.py、tests/test_image_generation_controls.py、tests/test_pk23b_mobile_relay.py、tests/test_pk23b_relay_admin.py、tests/test_pk20_orchestration.py、tests/test_pk21_projection.py。
- node tests/admin_architecture_gate.cjs 通过（35 fragments / 72 scripts、innerHTML 248、html_on 37）。
- python -B -m tests.image_generation_http_browser：1440 / 390 两个宽度各 9 probes，无页面异常。真实本机 FastAPI、合成上游。
- 独立 PK24 检查 21 passed；独立 PK25 检查 78 passed，组间有重叠，不累加。

## 不属于上线结论

未推送、部署、发包、访问线上真实私聊。未清理真实锚点；未配置真实中继、未验证真机；16 格付费供应商矩阵仍标未测。单独的 Python 3.10 时间戳修复 0916909 未混入。新的管理面板施工必须等原审计完整修订版，并使用这个本地已验批次作参考；未经授权不发布。
