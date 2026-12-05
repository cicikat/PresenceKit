"""Regression coverage for persisted admin navigation groups."""

from pathlib import Path
from html.parser import HTMLParser
import json

import pytest


STYLE = Path(__file__).parents[1] / "admin" / "static" / "style.css"


def test_sidebar_and_guide_cover_all_current_pages():
    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.targets = set()

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if attrs.get('data-action') == 'goto':
                self.targets.add(json.loads(attrs['data-action-args'])[0])

    static = STYLE.parent
    shell = (static / 'index.html').read_text(encoding='utf-8')
    nav = Links()
    nav.feed(shell.split('<nav id="admin-navigation">')[1].split('</nav>')[0])
    pages = {p.stem for p in (static / 'pages').glob('*.html')}
    # V3.5 IA (prototype): the sidebar carries only the overview row, the
    # guide row and one module landing row per group. Settings pages are
    # reached through landings -> drawers -> section views, so their
    # reachability is asserted against the IA data table below instead.
    landings = {name for name in pages if name.startswith('module-')}
    assert nav.targets == landings | {'overview', 'guide'}
    guide = Links()
    guide.feed((static / 'pages/guide.html').read_text(encoding='utf-8'))
    assert guide.targets == pages - {'integrations', 'guide'}

    # Every settings page must be reachable through the IA data table:
    # listed in "pages", its declared sections must exist as data-layout-key
    # blocks in the fragment, and every drawer area entry must point at a
    # declared page/section pair.
    ia_source = (static / 'js/admin-ia-data.js').read_text(encoding='utf-8')
    ia = json.loads(ia_source[ia_source.index('{'):ia_source.rindex('}') + 1])
    settings_pages = pages - landings - {'integrations', 'guide', 'overview', 'agent-runtime-browser'}
    assert set(ia['pages']) == settings_pages
    for page, section_list in ia['sections'].items():
        assert page in settings_pages
        fragment = (static / 'pages' / f'{page}.html').read_text(encoding='utf-8')
        for key, _label_key, _label_zh in section_list:
            assert f'data-layout-key="{key}"' in fragment, f'{page}#{key}'
    for area_key, (_group, _title_key, entries) in ia['areas'].items():
        assert entries, area_key
        for _label_key, _label_zh, page, section, _focus in entries:
            assert page in settings_pages, f'{area_key} -> {page}'
            if section:
                declared = {row[0] for row in ia['sections'].get(page, [])}
                assert section in declared, f'{area_key} -> {page}#{section}'


@pytest.mark.browser
def test_admin_navigation_login_configuration_and_translations_in_browser():
    from tests.run_admin_browser import main

    assert main() == 0
