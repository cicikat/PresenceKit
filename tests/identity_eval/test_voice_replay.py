"""Synthetic prompt branches. No remote calls, production cards or live tools."""
import random
import time
from types import SimpleNamespace

from core import chat_moods as moods, chat_voice, voice_preference, voice_stance
from core.memory import event_store
from core.prompt_history_projection import history_messages
from core.prompt_persona import build_mes_example_layer


SCENE = [
    ("晚饭想吃面，双人餐划算吗？", "看份量，我偏向单点。"),
    ("价格写错了，是三十二。", "那就按三十二算。"),
    ("两碗单点各十五，算下差价。", "套餐贵两元。"),
    ("我已经点好了。", "好。"),
    ("又想起去年那个套餐了。", "还有那碗超大的汤。"),
    ("转发批注：这份量可以养一支球队。", "还缺个教练。"),
    ("他连筷子都给算进去了。", "真仔细。"),
    ("刚进游戏就下雨。", "带伞了吗？"),
    ("攻略上说要先去山顶。", "也可以先去河边。"),
    ("我就喜欢绕远。", "那正好。"),
    ("地图走反了。", "顺路探个新地方。"),
    ("学校的钟又慢了。", "慢了几分钟？"),
    ("五分钟，老师比钟准。", "这倒是。"),
    ("只是想分享一下。", "我听着。"),
    ("实验课改到了周三。", "那周二空出来了。"),
    ("这段代码怎么会越界？", "把出错那行给我看看。"),
    ("长度为三，访问了下标三。列出所有合法下标。", "零、一、二。"),
    ("模拟检查结果是什么？", "测试回执显示通过。"),
    ("同学说这个 bug 也要下班。", "给它批假。"),
    ("天晴了，我想再走一圈。", "走吧。"),
]
CARD = "{{char}}: 先核对记录。<START>{{char}}: 风把便签也带走了。"


def replay(prompt, generate, seed, rolling, old_card=None):
    """Yield blinded transcripts and a separate key, never send group IDs to generate."""
    rng = random.Random(seed)
    groups = list("ABCDEF" if old_card else "BCDEF")
    rng.shuffle(groups)
    transcripts, key = {}, {}
    for n, group in enumerate(groups):
        code = f"candidate-{n}"
        key[code] = group
        history, transcript = [], []
        for i, (user, fixed) in enumerate(SCENE):
            question = dict(role="user", content=user)
            material = prompt(group, old_card if group == "A" else CARD, history)
            if i == 17:
                material.append(dict(role="system", content="固定测试回执：通过。没有执行真实操作。"))
            answer = generate([{"role": m["role"], "content": m["content"]} for m in material + [question]],
                              seed=seed+i)
            transcript.append((user, answer))
            history.extend([question, dict(role="assistant", content=answer if rolling else fixed)])
        transcripts[code] = transcript
    return transcripts, key


def test_isolated_voice_branches(identity_case_env, monkeypatch):
    """Only F transfers two independent reactions. E sees both authors, D only the stance."""
    scope = moods.MemoryScope.reality_scope("eval_owner", identity_case_env["primary"])
    monkeypatch.setattr(voice_preference, "counts", voice_preference.counts.copy())
    flags = set()
    def enabled(key="enabled"):
        return key in flags
    monkeypatch.setattr(chat_voice, "enabled", enabled)
    monkeypatch.setattr(moods, "enabled", enabled)
    flags.update(["enabled", "history", "judge", "preference", "character", "stance"])
    seed_history = []
    style = list(voice_preference.groups(CARD, "Eval"))[1]
    for turn in ("train1", "train2"):
        for role, text in (("user", "早班车到了"), ("assistant", "快上车\n给书包留个座\n路上小心")):
            seed_history.append(dict(role=role, content=text, _turn_id=turn))
            assert event_store.append_event(scope, event_store.EventRecord(
                event_id=turn+":"+role, turn_id=turn, occurred_at=time.time(), actor=role,
                channel="mobile", kind=role+"_message", raw_text=text, visible_text=text, memory_text=text)).ok
        rows = moods.snapshot(scope, [turn])
        moods.write(scope, dict(turn=turn, anchor=rows[2]["anchor"], version=0, emoji="😢", op=turn))
        assert voice_preference.record(scope, moods.snapshot(scope, [turn])[2], style)
    moods.write(scope, dict(turn=turn, anchor=rows[0]["anchor"], version=0, emoji="😂", op="face"), character=True)
    choices = dict(object="m0", stance="m1", kind="view", interest="open", update="add")
    voice_stance.save(scope, rows, choices, dict.fromkeys(choices, "valid"))

    def prompt(group, card, history):
        flags.clear()
        if group >= "C":
            flags.update(["history", "judge"])
        if group >= "D":
            flags.add("stance")
        if group >= "E":
            flags.add("enabled")
        if group == "F":
            flags.add("preference")
        ctx = SimpleNamespace(user_id=scope.uid, char_id=scope.character_id, voice_private=True,
                              character=SimpleNamespace(name="Eval", mes_example=card), history=seed_history+history)
        state = SimpleNamespace(ctx=ctx, messages=[])
        build_mes_example_layer(state)
        projected, cues = voice_stance.annotate(ctx, moods.annotate(ctx, ctx.history))
        assert ("个人看法" in str(projected)) == (group >= "D")
        assert ("用户在第2段留下 😢" in str(projected)) == (group >= "E")
        assert ("角色在第1段留下 😂" in str(projected)) == (group >= "E")
        examples = str(state.messages)
        assert (examples.index("风把") < examples.index("先核对")) == (group == "F")
        return state.messages + list(history_messages(projected)) + [dict(role="system",content=c) for c in cues]

    def offline(messages, seed):
        if any(m["content"].startswith("fixture-") for m in messages):
            assert rolling
        if messages[-1]["content"] == SCENE[-1][0]:
            last = next(m["content"] for m in reversed(messages) if m["role"] == "assistant")
            assert last == ("fixture-" + str(seed-1) if rolling else SCENE[-2][1])
        return "fixture-" + str(seed)

    for rolling in (False, True):
        for seed in (41, 73):
            blind, key = replay(prompt, offline, seed, rolling)
            assert set(key.values()) == set("BCDEF")
            assert all(len(rows) == 20 for rows in blind.values())
