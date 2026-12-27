using System.Collections.Generic;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;
using StardewModdingAPI;
using StardewModdingAPI.Events;
using StardewValley;
using StardewValley.GameData.Characters;

namespace EmeraldPresence;

internal static class YeXuan
{
    internal const string Id = "EmeraldPresence_YeXuan";
    internal static bool HasArt(IModHelper helper)
    {
        foreach (var folder in new[] { "Characters", "Portraits" })
        foreach (var suffix in new[] { "", "_Beach" })
            if (!System.IO.File.Exists(System.IO.Path.Combine(helper.DirectoryPath, "assets", folder, $"YeXuan{suffix}.png")))
                return false;
        return true;
    }

    static CharacterData Resident() => new()
    {
        DisplayName = "叶瑄", Gender = Gender.Male, Manner = NpcManner.Polite,
        HomeRegion = "Town", SpawnIfMissing = true, CanSocialize = "TRUE",
        IntroductionsQuest = false, PerfectionScore = false, ItemDeliveryQuests = "FALSE",
        WinterStarParticipant = "FALSE", CanVisitIsland = "TRUE",
        Home = new() { new CharacterHomeData {
            Id = "Library", Location = "ArchaeologyHouse", Tile = new Point(21, 11), Direction = "down"
        } },
        Appearance = new() { new CharacterAppearanceData {
            Id = "Resort", IsIslandAttire = true,
            Sprite = $"Characters/{Id}_Beach", Portrait = $"Portraits/{Id}_Beach"
        } }
    };

    internal static void Load(IModHelper helper, AssetRequestedEventArgs e)
    {
        var key = e.NameWithoutLocale;
        if (key.IsEquivalentTo("Data/Characters"))
            e.Edit(a => a.AsDictionary<string, CharacterData>().Data[Id] = Resident());
        else if (key.IsEquivalentTo("Data/animationDescriptions"))
            e.Edit(a => a.AsDictionary<string, string>().Data[Id.ToLowerInvariant() + "_beach_drink"] =
                "16/16 16 16 17 18 19 19 19 19 18 17 16 16 16/16");
        else if (key.IsEquivalentTo("Data/NPCGiftTastes"))
            e.Edit(a => a.AsDictionary<string, string>().Data[Id] =
                "你还记得我喜欢什么。谢谢你。$h/614 421/我很喜欢。$h/395 608/下次留给更需要它的人吧。/167/……我有些意外。$s/168/谢谢你，今天过得如何？//");
        else if (key.IsEquivalentTo($"Characters/schedules/{Id}"))
            e.LoadFrom(() => new Dictionary<string,string> {
                ["spring"] = "900 ArchaeologyHouse 20 5 0/1200 Town 104 89 2/1530 Beach 38 36 2/1900 ArchaeologyHouse 21 11 2",
                ["rain"] = "900 ArchaeologyHouse 20 5 0/1400 ArchaeologyHouse 16 10 2/1700 ArchaeologyHouse 21 11 2",
                ["GreenRain"] = "0 ArchaeologyHouse 21 11 2"
            }, AssetLoadPriority.Exclusive);
        else if (key.IsEquivalentTo($"Characters/Dialogue/{Id}"))
            e.LoadFrom(Dialogue, AssetLoadPriority.Exclusive);
        else
        {
            foreach (var folder in new[] { "Characters", "Portraits" })
            foreach (var suffix in new[] { "", "_Beach" })
                if (key.IsEquivalentTo($"{folder}/{Id}{suffix}"))
                {
                    e.LoadFromModFile<Texture2D>($"assets/{folder}/YeXuan{suffix}.png", AssetLoadPriority.Exclusive);
                    return;
                }
        }
    }

    static Dictionary<string,string> Dialogue() => new()
    {
        ["Introduction"] = "早安，@。我在图书馆靠窗的位置给你留了把椅子。$h",
        ["Mon"] = "新的一周，想先画些什么？我可以做你的模特。",
        ["Tue"] = "我在旧书里找到了一张干花书签。你猜，花的颜色保留了多久？",
        ["Wed"] = "你脸上沾了点泥。别动……好了。$h",
        ["Thu"] = "下午我会去海边。想一起去的话，带上你的速写本吧。",
        ["Fri"] = "忙完今天的事，就来找我吧。晚餐交给我。$h",
        ["Sat"] = "今天没有安排。嗯，是特意空出来陪你的。$l",
        ["Sun"] = "如果累了，就靠在我肩上休息一会儿。",
        ["Rainy_Day_0"] = "伞放在门边了。我陪你回去。",
        ["Resort_Entering"] = "慢一点，把手给我。码头的木板有些滑。",
        ["Resort_Chair"] = "这里的树荫正好够两个人。$h",
        ["Resort_Wander"] = "刚才有只小螃蟹，沿着你的脚印走了一路。$h",
        ["Resort_Bar"] = "冰镇芒果汁，给你的。",
        ["Resort_Leaving"] = "回程坐靠窗的那一侧吧，能看到落日。",
        ["Resort"] = "你在看我衣服上的鲸鱼？我以为你会先注意到海里的那一只。$h"
    };
}
