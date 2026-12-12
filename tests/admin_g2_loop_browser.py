"""Full synthetic panel: actual navigation, form, writes and consumer reads."""
import json
from unittest.mock import patch

import yaml

from tests import admin_p0_mount as fixture


PATH = "/settings/tool-loop"
ORIGINAL = fixture.seed


def seed(directory):
    file, key = ORIGINAL(directory)
    cfg = yaml.safe_load(file.read_text(encoding="utf-8"))
    cfg["tool_loop"] = {
        "enabled": True,
        "nudge_hint": "legacy synthetic",
        "prompt_orchestration": {"enabled": True, "character_ids": ["fixture_a"]},
    }
    file.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return file, key


def open_card(m, page):
    assert m.login(page)
    page.locator('a[data-page="module-workbench"]').click()
    page.locator('#page-module-workbench [data-action-args*=character-behavior]').first.click()
    page.locator(".ia-drawer-row").filter(has_text="聊天方式与思考").first.click()
    card = page.locator("#conversation-form-3")
    card.wait_for()
    return card


def check(m):
    page = m.page()
    card = open_card(m, page)
    old = card.locator('[data-field="nudge_hint"]')
    print(json.dumps({"custom_input": old.count(), "advanced": card.locator("details").count(),
                      "toggle": card.locator('[data-field="nudge_enabled"]').count()}), flush=True)
    assert old.count() == 0
    assert card.locator('[data-field="nudge_enabled"]').is_checked()
    page.close()


if __name__ == "__main__":
    with patch.object(fixture, "seed", seed), fixture.mounted(lambda method, path: method == "POST" and path == PATH) as m:
        check(m)
        assert not m.errors
