# 星露谷物语 · Emerald Companion

适用于星露谷 1.6 和 SMAPI 4。当前为主玩家提供陪伴，不接管农夫。复用[既有事件协议](../../docs/contracts/external-companion-contract.md)，切换存档时建立新会话。

1. 将包含 EmeraldCompanion.dll 和 manifest.json 的 EmeraldCompanion 文件夹放到游戏的 Mods 目录。源码构建需要 .NET SDK 和本机安装的游戏与 SMAPI，在本目录运行以下命令。
   ```powershell
   dotnet build -c Release "-p:GamePath=<游戏安装目录>"
   ```
   从 bin/Release/net6.0 取上述两个文件。
2. 在后端管理面板打开「行为设置 → 陪玩游戏识别 → 星露谷物语」。填写游戏电脑可达的后端根地址。本机打开面板时可留空沿用当前地址，远程使用 HTTPS。点击下载，将 pairing.json 放在 DLL 旁边。密钥仅用于陪伴，勿分享此文件。设备更换后在密钥管理撤销旧密钥。
3. 通过 SMAPI 载入农场。新的一天会上报一次事件，是否主动回复由角色决定。按 F8 输入玩家消息。面板「查看最近通信」显示事件时间，不代表在线。
4. 本地分屏加入第二个农夫后，主玩家按 F9 检查两个屏幕是否对应不同农夫。该检查只读取身份。未验证独立输入前不启用自动跟随或浇水。
