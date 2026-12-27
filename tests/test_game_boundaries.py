"""The shared chat and registry must work without loading the Minecraft worker."""
import subprocess
import sys
from pathlib import Path


def test_non_game_turn_without_minecraft_runtime():
    script = """
import sys
class Guard:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith('core.activity.minecraft'):
            raise AssertionError(fullname)
sys.meta_path.insert(0, Guard())
from core.gaming.registry import games, bind_recall, propose
from core.activity import game_art
from admin.routers.game_art import router
from core.tools.activity_records import query_activity_records
from core.turn_sink import record_assistant_turn
from core import prompt_persona
assert not games()['stardew-companion'].skills
assert any(r.path == '/settings/stardew/art' for r in router.routes)
with bind_recall('owner', 'character'):
    from core.gaming.recall import render_records, source_for
    assert 'e4' in render_records('owner','character',{'items':[{'move':'e4'}]})
    assert not source_for('owner','character')
    propose('owner', 'character', {})
"""
    subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).parents[1], check=True)


def test_mixed_history_framing_and_legacy_provenance():
    from core.gaming.registry import bind_recall
    from core.gaming.recall import render_records, source_for
    from core.memory.source_policy import is_isolated
    from core.tools.tool_result import TOOL_RESULT_CHAR_CAP

    with bind_recall("owner", "char"):
        text = render_records("owner", "char", {"items": [
            {"source_ref": "activity:chess:s:state", "move": "e4"},
            {"source_ref": "activity:minecraft:m:dialogue", "text": "【MC游戏内结束】" + "木" * 20000},
        ]})
        assert text.index("e4") < text.index("【MC游戏内发生的】")
        assert text.count("【MC游戏内结束】") == 1 and text.endswith("【MC游戏内结束】")
        assert len(text) <= TOOL_RESULT_CHAR_CAP
        assert source_for("owner", "char") == "minecraft_echo"
        assert is_isolated("minecraft_echo")
        assert not source_for("other", "char")
        with bind_recall("owner", "char"):
            assert not source_for("owner", "char")
        assert source_for("owner", "char") == "minecraft_echo"
    assert not source_for("owner", "char")


def test_only_exact_live_game_can_pass_its_own_activity_gate(sandbox, monkeypatch):
    from core.activity import store
    from core.autonomy import policy, store as jobs
    from tests.test_autonomy_admission_budget_stale_activity import _admission_ready

    _admission_ready(monkeypatch)
    state = jobs.load("owner", "char")
    state["config"]["enabled"] = True
    session = store.create_session("owner", "char", "minecraft")
    def check(kind, sid):
        return policy.admission("owner", "char", state, game_session=(kind, sid))

    assert check("minecraft", session.session_id) is None
    assert check("minecraft", "wrong") == "blocked_user_active"
    assert check("stardew-companion", session.session_id) == "blocked_user_active"
    chess = store.create_session("owner", "char", "chess")
    assert check("minecraft", session.session_id) == "blocked_user_active"
    store.close_session("char", "owner", "minecraft", session.session_id)
    assert check("chess", chess.session_id) == "blocked_user_active"


def test_closed_session_cannot_offer_or_remove_replacement(monkeypatch):
    from core.gaming import registry

    monkeypatch.setattr(registry, "_proposals", {})
    sent = []
    registry.attach_proposal("minecraft", "first", lambda *args: sent.append("old"))
    registry.attach_proposal("minecraft", "second", lambda *args: sent.append("live"))
    registry.detach_proposal("minecraft", "first")
    registry.propose("owner", "char", {})
    registry.detach_proposal("minecraft", "second")
    registry.propose("owner", "char", {})
    assert sent == ["live"]


def test_registered_workers_keep_existing_capabilities(monkeypatch):
    from core.activity import minecraft
    from core.gaming.registry import games, install_workers

    monkeypatch.setattr(minecraft, "_service", None)
    workers = dict(install_workers())
    assert workers == {"minecraft": minecraft.get_service()}
    assert not workers["minecraft"].binding
    assert {"follow", "stop", "craft", "plan_home"} <= games()["minecraft"].skills
    assert not games()["stardew-companion"].skills
