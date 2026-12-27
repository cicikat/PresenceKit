using System;
using System.IO;
using System.Threading.Tasks;
using StardewModdingAPI;
using StardewValley;
using StardewValley.Menus;

namespace EmeraldPresence;

public sealed class ModEntry : Mod
{
    Companion client;
    Task<string> pending;
    readonly System.Collections.Generic.List<string> messages = new();
    bool probe;
    long? secondFarmer;
    int probeTicks;

    public override void Entry(IModHelper helper)
    {
        if (YeXuan.HasArt(helper))
            helper.Events.Content.AssetRequested += (_, e) => YeXuan.Load(helper, e);
        else
            Monitor.Log("未安装角色贴图。请在管理面板导出外观包，解压到 Mods 后重启。F8 手机仍可用。", LogLevel.Warn);
        helper.Events.GameLoop.SaveLoaded += (_, _) => {
            if (!Context.IsMainPlayer) return;
            Reset();
            try
            {
                var file = Path.Combine(helper.DirectoryPath, "pairing.json");
                client = new Companion(System.Text.Json.JsonSerializer.Deserialize<Pairing>(File.ReadAllText(file)));
            }
            catch (Exception)
            {
                Monitor.Log("请从管理面板下载有效的 pairing.json 并放在模组目录。", LogLevel.Warn);
            }
        };
        helper.Events.GameLoop.ReturnedToTitle += (_, _) => {
            if (Context.ScreenId == 0) Reset();
        };
        helper.Events.GameLoop.DayStarted += (_, _) => {
            if (Context.IsMainPlayer && client != null && pending == null)
                pending = client.Send($"星露谷农场开始了新的一天，第 {Game1.year} 年，第 {Game1.dayOfMonth} 日。", false);
        };
        helper.Events.Input.ButtonPressed += (_, e) => {
            if (e.Button == SButton.F9 && Context.IsMainPlayer && Context.IsWorldReady)
            {
                if (!Context.IsSplitScreen)
                {
                    Game1.showGlobalMessage("双人检测：请先让第二名农夫加入本地分屏。");
                    return;
                }
                probe = true;
                secondFarmer = null;
                probeTicks = 0;
                return;
            }

            if (e.Button != SButton.F8 || !Context.IsMainPlayer || !Context.IsPlayerFree) return;
            helper.Input.Suppress(e.Button);
            Game1.activeClickableMenu = new Phone(messages, text => {
                if (client == null || pending != null)
                {
                    AddMessage(client == null ? "尚未配对，请在模组目录放入 pairing.json 后重载存档。" : "正在等待回复，请稍候。");
                    return false;
                }
                AddMessage("我　" + text);
                pending = client.Send(text, true);
                return true;
            });
        };
        helper.Events.GameLoop.UpdateTicked += (_, _) => {
            if (probe && Context.IsWorldReady && Context.IsSplitScreen)
            {
                if (!Context.IsMainPlayer && Context.ScreenId == 1)
                    secondFarmer = Game1.player.UniqueMultiplayerID;
                if (Context.IsMainPlayer && ++probeTicks >= 60)
                {
                    probe = false;
                    Game1.showGlobalMessage(secondFarmer.HasValue && secondFarmer != Game1.player.UniqueMultiplayerID
                        ? "检测到两个独立农夫。当前仅陪伴。"
                        : "未确认第二名农夫。");
                }
            }
            if (!Context.IsWorldReady || !Context.IsMainPlayer || pending == null || !pending.IsCompleted) return;
            var result = pending;
            pending = null;
            try
            {
                var text = result.GetAwaiter().GetResult();
                if (!string.IsNullOrEmpty(text))
                {
                    AddMessage("叶瑄　" + text);
                    if (Game1.activeClickableMenu is not Phone) Game1.showGlobalMessage("叶瑄发来了消息，按 F8 查看。");
                }
            }
            catch (Exception)
            {
                AddMessage("陪伴连接失败，请检查后端和配对文件。");
                if (Game1.activeClickableMenu is not Phone) Game1.showGlobalMessage("陪伴连接失败。");
            }
        };
    }

    void AddMessage(string text)
    {
        messages.Add(text);
        if (messages.Count > 60) messages.RemoveAt(0);
    }

    void Reset()
    {
        messages.Clear();
        probe = false;
        secondFarmer = null;
        client?.Dispose();
        pending = null;
        client = null;
    }
}
