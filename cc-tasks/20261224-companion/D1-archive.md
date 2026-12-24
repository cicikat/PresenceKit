# D1 · 单人梦档的可查范围与检索

## 本地交接 D1

基线 6a0cf3e，独立补丁 D1.patch，未提交。Python 3.12 Windows，执行
`python -m pytest -q -s tests/test_dream_recall.py tests/test_dream_archive_operations.py tests/test_dream_closeout.py tests/test_dream_isolation_guard.py --tb=short`。
新增用例先在退出凭据缺失处失败，修改后 23 项通过。200 份合成档扫描 1223560 字节，开启 tracemalloc 时约 0.53 秒，峰值 2644562 字节，首屏 3 条均标截断。未验独立进程重启和真实设备。

`core.dream.archive_reader.query(uid, cid, *, keyword, time_filter, world, ref, line, window, page)` 由可信调用方传入主体。page 从 0 开始，列表 5 场，搜索每场优先一个精确命中、每页 3 场，line 从 1 开始。引用 900 秒或进程重启失效。状态 ok、empty、partial、expired、invalid、unavailable。单档 2 MiB、一次 256 档或 32 MiB，超限时不承诺完整。无摘要且退出记录已被轮换的梦不可查。回退时撤下查询调用，保留归档和回放。

**目标**　已退出的普通单人梦，在印象过期后仍可按时间、地点、物件、对白查到具体场次和上下文。只做梦境域内只读能力，D2 接模型，D4 补旧档和剧本。共用样例见 [交接入口](00-handoff.md)。

## 现有入口

- `core/dream/dream_pipeline.py` 关闭时冻结退出元数据，`core/dream/dream_log.py` 保存对话。`core/dream/dream_summary.py` 记录归属等字段。摘要缺失不表示归档失败。
- `admin/routers/dream_archives.py` 是用户回放入口。回放允许看到的范围不等于角色能查的范围。共用纯解析可下沉到梦境域，禁止域代码反向调用 Router。
- `core/dream/session_control.py` 有 ID 校验，`core/dream/branching.py` 有分叉逻辑。归档 ID 可能含用户标识，不能原样出现在模型参数、日志和界面提示中。

## 实施

1. 从可信会话取主人、角色、会话域。以 `core/sandbox.py` 的 `get_paths()` 定位。校验归档、摘要或可信关闭凭据与每行梦 ID 的一致性。禁止跨桶、绝对路径、链接跳转。新梦在归档确认时留下最小归属证据，使摘要模型失败也不影响今后回忆。沿用已有记录能满足时不新建台账。
2. 首批仅纳入归属明确、已归档、非分叉的普通单人 sandbox。中断但归档完整可检索，标明中断，不能推断结局。进行中、隔离模式、缺证据、冲突和损坏分别给内部原因。外部不泄露其他主体的存在。保留旧档供 D4，不改哨兵字段。
3. 提供场次分页、跨场关键词搜索、以命中行取邻近轮次三种操作。结果包含不透明场次引用、梦发生时间、可见世界、说话方、原始顺序、命中片段与截断提示。绑定主体，切角或过期后拒绝。支持中文短词、连续短语、相对时间，按实际发生时间区分“上一次”和“上周”，不使用文件回传时间。
4. 先做有界本地检索，精确短语优先，支持同名场次并列。可分块读取并分页续查，区分查完无命中、部分扫描、暂不可用。长消息按命中位置截取。只返回用户和角色实际可见的话，去除控制段与私有元数据。不得依赖生成摘要来证明原话。
5. 校验归档删除、替换或 `core/scheduler/loop.py` 清理后，旧引用立即失效。现有清理默认上限为 200 份，不能承诺无限保留。首版不改保留策略、不新建永久原文副本、不向现实向量库写入。需要缓存时可重建且复核源文件。

## 验收与交接

- 从真实关闭入口生成两场车站梦。只靠末条长消息中的物件可搜到，点回去上下文正确。切换角色、改主体、混入冲突行、删原档再读均不能拿到原内容。
- 模拟摘要失败、重复关闭、并发退出和重启。回放与硬退出行为不变。以合成的 200 份归档记录扫描量、耗时、内存和截断情况。
- 复用 `tests/test_dream_archive_operations.py`、`tests/test_dream_closeout.py`、`tests/test_dream_isolation_guard.py`，补业务入口测试。列出 D2 可调用的实际接口、错误码、分页和引用有效期。回退时停用新读取入口，保留原档及用户回放。
