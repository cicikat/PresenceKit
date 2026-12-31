# SOCIAL-QQ-02 QQ 发言保护、限流与异常停发

**本地隔离回放通过，官方真实发送未接入** · [总单与交付要求](SOCIAL-00.md) · 依赖 [07](SOCIAL-07.md) 和 [QQ-01](SOCIAL-QQ-01.md)，QQ 新社交出口启用前完成

**体验目标**　群里瞬间出现大量点名、机器人互答或账号异常时，角色宁可少说或停发，也不刷屏、不追发、不换号绕过限制。

## 接入位置与现状

`core/qq_service.py` 已有 muted、reply_only、all 和随处理任务失效的回复范围。`core/qq_adapter.py` 的普通发送主要等待 WebSocket 帧写出，`ws_call` 另有 echo 回执匹配。核查 `channels/qq.py`、`core/output/text_output.py`、启动通知及通用发送调用，防止保护只覆盖一条入口。

## 施工清单

- [x] 目标优先使用平台授权的机器人能力。面板区分官方应用和既有第三方桥，明确非官方接入即使降低频率仍可能被限制。禁止模拟真人规避检测、轮换账号、自动解封、绕过验证码和平台限制。
- [x] 统一最后发送检查。按接入账号、群或私聊对象、来源消息原子预留额度，群聊一轮默认合并为一条，超长先压缩或放弃。计入真实分段、媒体、转发、队列和并发请求。限制相同草稿重发、多人并发点名引起的连发和跨群复制。不得把平台上限当作推荐频率。
- [x] 官方回复校验原事件、原群、消息标识、时效与剩余次数，服从服务端最新限制。等待后资格已过期就结束，禁止切 all 或转主动补发。第三方桥的本地任务授权不代表平台授权。现有全局总闸始终有效。
- [x] 按接入代次与唯一请求 ID 追踪预留、写出、平台确认、明确拒绝和结果未知。已有 echo 路径须防并发冲突，响应处理不得阻塞接收循环。断线或超时不能认作已发成功，结果未知不自动重试，重启不倒灌旧草稿。
- [x] 按故障范围停发。群禁言或移出仅关闭该群，频率限制遵从平台等待并丢弃过时候选，登录验证、账号异常或风险提示立即暂停该账号自动操作并通知管理者。识别不清时保守暂停。普通网络错误才做有限退避。风险暂停跨重启保持，人工核实后恢复，恢复不清空预算或重发旧消息。
- [x] 为社交群发言设独立额度，预留正常私聊能力，账号级限制同样约束私聊。实际发信前查回声、连续自动对话、相同来源和对方拒绝。重复机器互答停止该话题，禁止自动加好友、拉群、批量私信。管理面提供一键停发、当前原因、拒绝计数及安全恢复。

## 验收

- [x] 使用合成额度在两个群并发回放 100 个点名、分段、同毫秒请求和自身回声。统计最终写出的帧，未超账号及每群上限，无重复回应。两机器人互相点名且不断换措辞也能终止。
- [x] 注入写出后断线、重复回执、迟到回执、拒绝、禁言、风险提示与服务重启。核对发送记录、暂停范围、恢复行为和无盲重发。只收不发、muted、reply_only 原约束均未放宽。
- [x] 通过普通文本、通用调用、启动通知和延迟任务分别尝试发送。账号暂停时全部阻止。真实验证限获准测试环境，不向真实群压测。

核对 [QQ 软件许可及服务协议](https://private-70457.njc.vod.tencent-cloud.com/b464ecf3-ee6f-11ef-af94-9efd6f8f1db1) 的版本及当前生效条文，并以 [官方机器人发送说明](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/send.md) 和应用实际限制为准。验收目标是避免误发、骚扰和失控，不承诺免封。

## 交接 · 2026-12-31

基线本地 1512686，对应 GitHub a39582b，文件树一致。Windows Python 3.12.13。工单链接的 QQ 协议 PDF 标注 2025-02-19 生效，包含非授权第三方接入与自动操作限制，不能证明当前账号已获许可或该版本仍为最新。官方仓库发送说明列出群 openid、msg_id、msg_seq 和被动回复 5 分钟，模拟沿用更短的本地 120 秒。应用真实限额、服务端错误分类及账号资格未验证。无真实发送或部署。

- 首跑 tests/test_qq_guard.py 三例均失败，同毫秒 8 个请求仅一个 echo，两个群各写出 50 帧，账号风险后仍写出 5 帧。修复后执行 `.venv/Scripts/python -m pytest -q tests/test_qq_guard.py tests/test_qq_outbound_policy.py tests/test_qq_container_media.py tests/test_qq_service.py tests/test_social_qq.py tests/test_fix09_group_at_detection_and_isolation.py tests/test_r1d_qq_reality_reply_adapter.py --tb=short`，101 通过。另跑 test_qq_guard.py 和 test_social_delivery.py 共 46 通过。
- a39582b 远端 offline-evals 和 browser 通过，架构及全量失败。补登记社交库和账号库，修复自主翻群对调度器反向引用。定向 test_data_registry.py、test_social_attention.py 和 test_domain_dependency_directions 共 277 通过。其他模块失败未在本单改动。
- test_admin_navigation_ui.py 和 test_admin_i18n_assets.py 默认 18 通过，1 浏览器用例另跑。Node 通过 NODE_PATH 引用现有 acorn 与 Playwright，admin_architecture_gate.cjs 通过。首次浏览器套件缺默认 Chromium，统一使用本机 Chrome 后 pytest -m browser tests/test_admin_navigation_ui.py 通过。追加停发和确认恢复点击后单跑 admin_acceptance_browser.cjs 通过。git diff --check 通过。
- 回退先停用 QQ，再 revert 本单。保留账号暂停记录，旧版本不读取保护库，禁止在未核实风险时恢复旧出口。
