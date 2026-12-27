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
    bool probe;
    long? secondFarmer;
    int probeTicks;

    public override void Entry(IModHelper helper)
    {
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
            if (e.Button != SButton.F8 || !Context.IsMainPlayer || !Context.IsPlayerFree || client == null) return;
            helper.Input.Suppress(e.Button);
            if (pending != null) { Game1.showGlobalMessage("正在等待角色回复。"); return; }
            Game1.activeClickableMenu = new NamingMenu(text => {
                Game1.exitActiveMenu();
                if (!string.IsNullOrWhiteSpace(text) && client != null && pending == null)
                    pending = client.Send(text.Trim(), true);
            }, "给角色发消息", "");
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
                if (!string.IsNullOrEmpty(text)) Game1.showGlobalMessage(text);
            }
            catch (Exception)
            {
                Game1.showGlobalMessage("陪伴连接失败，请检查后端和配对文件。");
            }
        };
    }

    void Reset()
    {
        probe = false;
        secondFarmer = null;
        client?.Dispose();
        pending = null;
        client = null;
    }
}
