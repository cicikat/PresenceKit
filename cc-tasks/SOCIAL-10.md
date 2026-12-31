# SOCIAL-10 个人记忆、日记与生活状态

当前 OneBot 接入见 [FIX-02](SOCIAL-FIX-02.md) 和 [FIX-03](SOCIAL-FIX-03.md)。下方旧版模拟范围、默认限制和当时未接入项仅用于追溯。

**隔离模拟通过** · [总单与共同约束](SOCIAL-00.md) · 依赖 [09](SOCIAL-09.md)

**体验目标**　你问他今天做了什么，他可以讲起真实发生过的经历，也可以保留自己的感受和别人的隐私。

## 接入位置

核对 `core/memory/episodic_memory.py`、`core/memory/fixation_pipeline.py`、`core/memory/mood_state.py`、`core/autonomy/runner_cycle.py` 和 `core/turn_sink.py`。先确认每种存储的实际阅读者与作用域。

## 施工清单

- [x] 把允许沉淀的个人经历从群事件中单向提取，保留角色、时间、接触方式和可披露范围。主用户可读的记忆只接收对其可披露的内容。没有合适归属的私密经历留在受限社交存储。
- [x] 允许重要经历影响情绪、未来兴趣和日记素材。摘要只支持“看过概述”的认知，原文和亲身参与分别标记。不得将群友资料写成主用户事实、把私人状态播回群里或借日记改写越权传播。
- [x] 个人活动可影响翻群机会，群消息不抢私聊资源。提交异步结果时复核来源及授权，防止投影重新触发收件、重复计入记忆或制造主动消息循环。

## 验收

- [x] 回放第一次向朋友介绍角色、朋友私下倾诉、清空未读三件事。只有获准且实际见过的经历能被回忆，倾诉原文及敏感推断不出现在面向你的聊天和日记中。
- [x] 删除或更正来源后重启，检查日记候选、检索缓存、角色状态及未来提示。未兑现的约定和未发送的草稿不得写成已发生。

## 交接记录 · 2026-12-31

基线 98b30b0，Windows Python 3.12.13。`.venv/Scripts/python -m pytest -q tests/test_social_life.py tests/test_social_attention.py tests/test_social_history.py tests/test_social_digest.py --tb=short`，26 通过。介绍与私密倾诉、仅清未读、仅看摘要、异步撤回、更正后独立进程重启、日记分权及特别关注排序均回放。正式日记和心情状态未接入。 回退停用隔离入口并 revert 本单，未开通线上渠道或写入主用户记忆。
