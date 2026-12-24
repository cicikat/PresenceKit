"""Small offline Java survival reference, ranked by TF-IDF cosine similarity."""
from collections import Counter
import math
import re

FIRST = "https://www.minecraft.net/en-us/article/how-survive-your-first-day"
VILLAGE = "https://www.minecraft.net/en-us/article/village"
FURNACE = "https://www.minecraft.net/en-us/article/block-week-furnace"
GUIDES = (
    ("新手 开局 第一天 第一步 不会玩 生存", "先找树，按住鼠标左键收集原木。按 E 打开物品栏，把原木做成木板，天黑前别离出生点太远。", FIRST),
    ("砍树 木头 木板 原木 planks log", "一块原木能做四块木板。角色只砍附近能辨认为树干的木头，避免碰房梁。", FIRST),
    ("合成 工作台 crafting_table 配方", "物品栏的小格放四块木板合成工作台。放到地面后右击打开三乘三合成格。", FIRST),
    ("工具 木镐 石镐 铁镐 pickaxe 挖矿", "两块木板竖排做木棍。工作台顶行摆三个同级材料，正中和底部中间各一根木棍。木镐挖石头，石镐再采铁。", FIRST),
    ("石斧 木斧 斧头 axe", "在工作台左上、上中、左中放三个同级材料，中间及正下方各放一根木棍。", FIRST),
    ("铁矿 粗铁 烧矿 冶炼 熔炉 煤炭 生铁 smelt furnace iron", "八块圆石围一圈做熔炉。放好后上格放粗铁，下格放煤或木炭，右格收铁锭。一块煤最多烧八份。", FURNACE),
    ("天黑 夜晚 怪物 避难所 房子 建家 小屋 安全 火把", "先围好临时住处，封住入口，煤或木炭放在木棍上方可合成火把。自动小屋留有入口，需要自己装门并照明。", FIRST),
    ("食物 饥饿 烤肉 吃饭", "在熔炉上格放生肉，下格放燃料。取出熟肉，手持并按住右键进食。", FURNACE),
    ("床 睡觉 重生点 羊毛", "三块同色羊毛横排，下方摆三块木板。在主世界安全位置放床，夜里用床睡觉。", FIRST),
    ("村庄 村民 交易 绿宝石 探索 找村子 village", "优先看平原、稀树草原、沙漠和针叶林等地形。钟和村民只是线索，先确认周围房屋，再记位置。", VILLAGE),
    ("迷路 回家 坐标 出生点 F3", "Java 版可按 F3 查看坐标，先核对维度再比较 X 和 Z。找不到路先停下，别往脚下挖。", FIRST),
)


def terms(text):
    words = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text.lower())
    return Counter(t for word in words for t in (
        [word] if word.isascii() else list(word) + [word[i:i+2] for i in range(len(word)-1)]))


_DOCS = [terms(tags + " " + tags + " " + note) for tags, note, _ in GUIDES]
_IDF = {t: 1 + math.log((1 + len(_DOCS))/(1 + sum(t in d for d in _DOCS))) for d in _DOCS for t in d}


def vector(doc):
    values = {t: (1 + math.log(n))*_IDF[t] for t, n in doc.items() if t in _IDF}
    norm = math.sqrt(sum(x*x for x in values.values())) or 1
    return {t: v/norm for t, v in values.items()}


_VECTORS = [vector(d) for d in _DOCS]


def search(query):
    q = vector(terms(query))
    scores = [sum(w*d.get(t, 0) for t, w in q.items()) for d in _VECTORS]
    return [{"tip": GUIDES[i][1], "source": GUIDES[i][2]} for i in
            sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:2] if scores[i] > .09]
