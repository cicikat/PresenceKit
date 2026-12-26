"""Reviewed rules never grant access to arbitrary regex or unbounded substitution."""
import pytest

from core.dream import world_loader
from tests.test_world_cast import URL, client, plan


def rule(pattern, replacement, stage="input"):
    return dict(stage=stage, pattern=pattern, replacement=replacement)


def run(text, rules, stage="input"):
    from core.dream.world_transforms import apply
    return apply(text, rules, stage, char="小雪", user="{{char}}", time="08:09", variables={"score": 0})


def test_confirm_covers_rules_and_rejects_unreviewed_payloads(sandbox, monkeypatch):
    with client(monkeypatch) as api:
        original = plan()
        version = api.post(URL, json={"plan": original}).json()["revision"]
        revised = dict(original, transforms=[rule("^门", "窗")])
        preview = api.post(URL, json={"plan": revised})
        assert preview.is_success, preview.text
        revision = preview.json()["revision"]
        assert revision != version
        assert not api.post(URL, json=dict(plan=revised, confirm=version)).is_success
        for bad in [[rule("(x+)+", "")], [rule("a", "$1")], [rule("a", "<script>")],
                    [rule("a", "b")] * 13, [dict(rule("a", "b"), script="unreviewed")]]:
            assert not api.post(URL, json={"plan": dict(original, transforms=bad)}).is_success
        assert api.get(URL).json()["worlds"] == []
        world = api.post(URL, json=dict(plan=revised, confirm=revision)).json()["world"]
        assert world_loader.cast_options(world)["transforms"] == revised["transforms"]


def test_macro_expansion_is_single_pass_case_sensitive_for_ids_and_stage_local():
    rules = [rule("^小雪", "雪"), rule("雪", "霜"), rule("霜", "风", "context"), rule("门$", "", "display")]
    text = "{{ CHAR }}{{user}}{{getvar::score}}{{getvar::Score}}{{time}}门"
    assert run(text, []) == (text, [])
    first, errors = run(text, rules)
    assert not errors and first == "霜{{char}}0{{getvar::Score}}08:09门"
    assert run(first, rules, "context") == ("风" + first[1:], [])
    assert run("门{{char}}门", rules, "display") == ("门小雪", [])


@pytest.mark.parametrize("pattern", ["^$", "a|b", "(a+)+", "x.y", r"\d", "a^", "$a", "a" * 49])
def test_invalid_rule_is_skipped_without_affecting_siblings(pattern):
    assert run("a", [rule(pattern, "x"), rule("^a$", "b")]) == (
        "b", [dict(index=1, stage="input", reason="invalid")])


def test_budget_is_per_rule_and_counts_codepoints():
    rules = [rule("a", "b"), rule("^a", "x")]
    assert run("a" * 64, rules) == ("b" * 64, [])
    assert run("a" * 65, rules) == ("x" + "a" * 64, [dict(index=1, stage="input", reason="matches")])
    source = "🌙" * 4095 + "a"
    assert run(source, [rule("a", "xx"), rule("a$", "🌙")]) == (
        "🌙" * 4096, [dict(index=1, stage="input", reason="length")])
    assert run(source + "a", rules)[0] == source + "a"
