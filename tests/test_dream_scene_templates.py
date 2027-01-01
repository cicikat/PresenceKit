"""Only live native menus can request a first-party presentation."""
import pytest

from tests.test_dream_lifecycle_boundary import rig
from tests.test_dream_variables import action, manor_plan, open_world


@pytest.mark.parametrize("label, template", [("雨夜车站", "journal-v1"), ("庄园", "journal-v1")])
async def test_menu_template_is_inert_and_not_replayed(rig, label, template):
    async with rig.client as api:
        plan = dict(manor_plan(), label=label)
        card = await open_world(api, plan)
        assert card["presentation"] == template
        request = action(card, "mark")
        forged = dict(request, presentation=template)
        assert (await api.post("/dream/chat", json=forged)).status_code == 409
        updated = (await api.post("/dream/chat", json=request)).json()["scene_card"]
        assert updated["presentation"] == template
        assert "车票" not in str(updated) and "站台" not in str(updated)
        assert (await api.post("/dream/chat", json=request)).status_code == 409
        rig.model.assert_not_awaited()
        assert (await api.post("/dream/chat", json={"message": "等一等"})).is_success
        assert "蓝色车票" not in str(rig.model.await_args.args[0])
        assert (await api.post("/dream/exit")).is_success
        replay = (await api.get("/dream/archive/" + card["dream_id"])).json()
        view = replay["messages"][-1]["scene_view"]
        assert not view["choices"] and not {"token", "presentation", "dream_id"} & view.keys()


async def test_static_status_has_no_interactive_presentation(rig):
    async with rig.client as api:
        card = await open_world(api, dict(manor_plan(), capabilities=["status"], actions=[]))
        assert card["status"] and not card["choices"] and "presentation" not in card
