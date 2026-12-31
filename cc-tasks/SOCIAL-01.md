# SOCIAL-01 群聊入口与私人状态隔离

**本地施工与隔离验收完成** · [总单与共同约束](SOCIAL-00.md) · 首张实施单

**体验目标**　你在群里说“我在忙”，不改变私聊勿扰状态，群友也看不到你们的梦境或其他私人活动。

## 接入位置

核对 `main.py` 的 `handle_message`、`_handle_group_message`，`core/qq_admission.py`、`core/qq_adapter.py`、`core/user_relation.py` 和 `core/qq_service.py`。复用 `tests/test_fix09_group_at_detection_and_isolation.py`。

## 施工清单

- [x] 把群分流提前到主用户梦境检查、活跃计时、主动账本、勿扰检测及私聊预处理之前。保留黑名单、账号、自发回声、总开关、入队和出队准入。不可把无权限事件写进正文日志。
- [x] 区分主用户私聊、外部群、其他用户私聊。盘点陌生人默认 agent_control、实际工具暴露和执行校验，外部身份缺授权时不给私人能力。群里即便是主用户本人也不能借群消息指挥私有工具。不得误伤主用户现有私聊授权。
- [x] 先在隔离环境建立收件、模型、投递与副作用记录。新增路径未启用时保持原有准入范围，旧路径也须修复私人状态外泄。

## 验收

- [x] 同一段主用户文本分别从 QQ 私聊和群入口送入。只在私聊改变对应状态。模拟梦境激活、未知、异常，群内不出现状态提示，也不进入私人链。
- [x] 群关闭、黑名单、未知身份和排队后关停均无越权操作。陌生人冒充管理员、熟人请求读取日记及伪造指令均不能执行。用真实入口验证发出内容和持久状态。

## 交接记录 · 2026-12-31

- 版本以基线 `0606f7e` 后的 `SOCIAL-01` 独立提交为准。本地 main，远端同步待核对。下一单 02，再接 CH-01。
- QQ 外部文本分流跳过私聊预处理、工具探针、工具 schema 和执行循环。设备控制在执行端另查 agent_control，旧 default=true 不再授权陌生人，保留主用户原默认和显式覆盖。公开人格待 07，当前只取角色名；其他用户私聊暂不带历史，等 QQ-03。
- 修复前 `python -m pytest -q tests/test_fix09_group_at_detection_and_isolation.py -k social --tb=line` 初始 12 例中 11 失败，覆盖群内发出梦境提示、误写状态和非法身份准入。
- Windows / Python 3.12.13，仓库虚拟环境中运行以下 PowerShell 命令，172 通过，0 失败，0 跳过。模拟分段投递在第一段后关闭群聊，仅观测到首段 OneBot 帧。未接真实 QQ、外部模型或设备，未部署；不涉及桌面、手机协议或管理页修改。

```powershell
$suite = (Get-ChildItem tests/test_qq_*.py).FullName
python -m pytest -q @suite tests/test_fix09_group_at_detection_and_isolation.py tests/test_character_group_context.py tests/test_tool_runtime_policy_gates.py tests/test_audio_perception.py tests/test_r1b_qq_convergence_audit.py --tb=short
```

回退先关 QQ 群聊和其他用户私聊，再按需 revert 本单。无存储迁移。旧版本会恢复原先的私人状态串用风险，保持两项关闭。
