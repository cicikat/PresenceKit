"""Protect the original associations, including when prompt budgets force omissions."""
from core.owner_chat.prompt_projection import _history
from core.owner_chat.relative_projection import _shorten


def test_middle_preserves_distinct_offers_and_agents():
    facts = "甲店双人套餐128元。乙店单人套餐98元。角色三替角色一预订了乙店。"
    body = "雨。" * 300 + facts + "云。" * 300
    projected = _shorten(body)
    assert facts in projected
    assert len(projected) <= 900


def test_current_reference_preserves_group_across_filler():
    from core.owner_chat.prompt_projection import project
    from types import SimpleNamespace
    def row(tid, role, text):
        return dict(_layer="9_history", _turn_id=tid, role=role, content=text)
    facts = "第一家店双人套餐128元。第二家店单人套餐98元。角色三替角色一订了第二家店。"
    rows = [row("a","user",facts), row("a","assistant","记得。"),
            row("b","user","雨" * 90), row("b","assistant","嗯。"),
            row("c","user","改成第一家店，替谁不变。"), row("c","assistant","好的。"),
            dict(_layer="12_user_message", role="user", content="角色三最初订的第二家店多少钱？")]
    projected, _ = project(rows, SimpleNamespace(pk21=False), history_cap=115)
    history = [m["content"] for m in projected if m["_layer"]=="9_history"]
    assert history == [facts,"记得。","改成第一家店，替谁不变。","好的。"]
    assert sum(map(len, history)) <= 115


def test_unquoted_names_follow_branch_and_speaker():
    from core.owner_chat.prompt_projection import _history
    cases = [
        ("栖迟书屋东湖店的午市是九十八。", "栖迟书屋西湖店午市一百二。", "栖迟书屋东湖店多少钱？"),
        ("苏晴给林澈寄了围巾。", "林澈给顾言寄了帽子。", "苏晴寄给谁了？"),
        ("雾松只卖手冲。", "白梨的套餐多少钱来着？", "雾松的套餐多少钱？"),
        ("NOVA Park 在一楼。", "Nova Bay 在五楼。", "nova park在哪？"),
    ]
    for correct, other, question in cases:
        rows = [dict(_layer="9_history",role="user",content=value,_turn_id=str(i))
                for i,value in enumerate([correct,other,"嗯"])]
        rows.append(dict(_layer="12_user_message",role="user",content=question))
        assert [r["content"] for r in _history(rows,max(len(correct),len(other))+1)] == [correct,"嗯"]


def test_named_middle_survives_with_its_following_detail():
    from core.owner_chat.relative_projection import prepare
    from types import SimpleNamespace
    fact = "潮汐厨房在南门。周一只接预约。"
    body = "雨。" * 300 + fact + "云。" * 300
    rows = [dict(_layer="9_history",role="assistant",content=body),
            dict(_layer="12_user_message", role="user",content="潮汐厨房周一开吗？")]
    assert fact in prepare(rows, SimpleNamespace())[0]["content"]


def test_short_term_selection_preserves_named_turn(sandbox, monkeypatch):
    from core.memory import short_term
    source = ["岚山小馆在北门。","聊一些别的。","今天下雨。","嗯。"]
    monkeypatch.setattr(short_term,"load",lambda *a,**kw:[
        dict(role="user",content=text,_turn_id=str(i)) for i,text in enumerate(source)])
    picked = short_term.load_for_prompt("owner", budget_rounds=2,near_k=1,query="岚山小馆在哪？")
    assert [m["content"] for m in picked] == [source[0],source[-1]]


def test_price_correction_stays_with_named_source_across_topic_change():
    from core.owner_chat.prompt_projection import _history
    source = ["青杏的晚餐是128。", "不对，我说错了，是98。", "河畔那边要168。", "嗯。"]
    rows = [dict(_layer="9_history", role="user", content=text, _turn_id=str(i))
            for i, text in enumerate(source)]
    rows.append(dict(_layer="12_user_message", role="user", content="青杏晚餐多少钱？"))
    keep = _history(rows, sum(map(len, source)) - len(source[2]))
    assert [row["content"] for row in keep] == [source[0], source[1], source[3]]
