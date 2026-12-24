# D3 · 修复自然回想里的长梦遗漏

可独立施工，与 [D2](D2-tools.md) 联验。用户没有要求翻档时，角色仍有机会自然想起共同经历过的梦。保留有限印象，长期精确追溯交给工具。

## 交付记录

D1 a6366fe 与 D2 1dd05b5 已单独合入。D3 采用每条链路单次分布采样，避免按段调用再汇总。Windows Python 3.12 模拟模型，运行 python -m pytest -q -s tests/test_dream_impression_sampling.py，修复前 3 场失败，修复后含来源交接 5 项通过。短梦、单轮超长、12 轮长梦的摘要/印象请求用户消息字符数分别为 46/46、2006/1506、1999/1495，额外请求均为 0。硬退出前台约 55、33、40 毫秒，未计后台生成。窗口从退出起按同角色主人私聊提交计数，提炼未完成时留白。

联验 python -m pytest -q tests/test_dream_{impression_sampling,impression,impression_forced_rounds,closeout,afterglow_isolation,mirror_v0,recall,recall_tools,echo_gate,isolation_guard}.py tests/test_{pipeline_event_log_source,affective_appraisal,turn_sink,ar02_dependency_directions}.py（花括号表示分别传参），526 通过，4 项已有架构失败涉及 prompt_persona 行数、routing_changes 注册表调用与 settings_onboarding 私有依赖。未验真实模型及设备。回退保留归档，旧版 loader 不识别结构化引语，需保留兼容读取或关闭召回及强注。

## 可复现的问题

- `core/dream/distill_impression.py` 每条截前 200 字，再对整段截前 1500 字。24 条各超过 200 字的合成消息中，实际发往提炼器的输入只触及前 8 条。结尾不会进入模型。独立的 `core/dream/dream_summary.py` 有同类 200 和 2000 字限制，但产物用途是情绪余韵。
- `core/dream/impression_loader.py` 现有打分看情绪标签和 plot，不看 vivid_lines 与 impression_text。用四个互不重合的词分别放入四个字段，强注结束后只有前两类命中。
- `core/dream/impression_store.py` 上限 50 条。新印象初始权重 0.2 至 0.4，每天减 0.02，须大于 0.05 且未到失效时间。不能把 30 天失效时间当作每条都能召回 30 天。
- `core/dream/closeout.py` 中 scenario 只安排摘要。不要为了提高覆盖率把它伪装成 sandbox。镜梦保持原有模糊感受规则。

## 改动与边界

1. 用合成的短梦、长梦和单条超长回复先复现。以完整轮次和说话者为单位分配首、中、尾预算，保留末轮长消息尾部。超预算时标明省略处，避免拼成假对白。对比按段提炼与单请求分布采样，先选能通过用例且调用成本低的实现。不能仅把前缀截断改成后缀截断。
2. 印象中明确区分可核对的原话与模型概括，引用能对应原始发言方。情绪余韵继续剥离场景。两条链路都在退出后执行，有界、失败可恢复，重复关闭不重复产出。保持硬退出、冷却与关闭检查点。
3. 在普通梦印象里加入对白和印象正文的检索，专有短语优先，降权常见词，去重并保留现有条数上限。强注只消耗规定的真实主人轮次。显式询问较早场次时仍能由 D2 查询。保持镜梦门控、关闭召回和角色覆盖设置。
4. 核对强注期内提炼尚未完成、空结果、关闭后快速切角和服务恢复。避免发言与后处理对同一轮的来源判断漂移。无合适线索允许留白，不改变既有数据寿命，不批量重算历史原文。

## 完成证据

- 通过真实退出入口拦截外部模型请求，断言开头、中段及结尾事实均进入正确输入，使用固定模型响应验证写入、召回、衰减、无关话题不召回。不能让替身凭空返回没收到的结尾。
- 对照 [共用样例](00-handoff.md) 增加同词错梦、只在原话中命中、只在印象正文中命中、角色与用户说反、过期与镜梦不泄露等用例。量出每场额外模型请求、输入字符和退出耗时。
- 复用 `tests/test_dream_impression.py`、`tests/test_dream_impression_forced_rounds.py`、`tests/test_dream_closeout.py`、`tests/test_dream_afterglow_isolation.py`。旧记录缺字段仍可读，回退后原始归档不变。
