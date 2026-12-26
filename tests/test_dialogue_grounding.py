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
