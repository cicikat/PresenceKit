from admin_static_assets import assert_admin_fragment_version_consistent
from admin_static_assets import assert_versioned_admin_asset
from pathlib import Path
from html.parser import HTMLParser
import re
import pytest

from admin_static_assets import PAGES, read_admin_client_source, read_admin_page, read_admin_i18n_source

ROOT = Path(__file__).parents[1]
INDEX = ROOT / "admin" / "static" / "index.html"
I18N = ROOT / "admin" / "static" / "i18n.js"


def _dictionary_keys(runtime: str, language: str) -> set[str]:
    if language == "zh-CN":
        body = re.search(r"'zh-CN': \{(.*?)\n    \},\n    en: \{", runtime, re.S)
    else:
        body = re.search(r"\n    en: \{(.*?)\n    \},\n  \};", runtime, re.S)
    assert body is not None
    return {key for _, key in re.findall(r'''^\s+(['"])([^'"\n]+)\1:''', body.group(1), re.M)}


def _chinese_dictionary_values(runtime: str) -> set[str]:
    body = re.search(r"'zh-CN': \{(.*?)\n    \},\n    en: \{", runtime, re.S)
    assert body is not None
    values = set()
    for match in re.finditer(
        r'''^\s+['"][^'"\n]+['"]:\s*(?:'((?:\\.|[^'\\])*)'|"((?:\\.|[^"\\])*)"),''',
        body.group(1),
        re.M,
    ):
        value = match.group(1) if match.group(1) is not None else match.group(2)
        values.add(re.sub(r"\s+", " ", value).strip())
    return values


def test_dictionary_parser_accepts_both_javascript_key_quote_styles():
    runtime = """'zh-CN': {
      'single': '单引号',
      "double": "双引号",
    },
    en: {
      'single': 'Single',
      "double": "Double",
    },
  };"""
    assert _dictionary_keys(runtime, 'zh-CN') == {'single', 'double'}
    assert _dictionary_keys(runtime, 'en') == {'single', 'double'}
    assert _chinese_dictionary_values(runtime) == {'单引号', '双引号'}


class _VisibleChineseParser(HTMLParser):
    _EXCLUDED_TAGS = {"script", "style", "code", "pre"}
    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    _TRANSLATED_ATTRIBUTES = {"placeholder", "title", "aria-label"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._excluded = [False]
        self.values: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = set(attributes.get("class", "").split())
        excluded = self._excluded[-1] or tag in self._EXCLUDED_TAGS or any(
            key == "data-i18n" or key == "data-i18n-skip" for key in attributes
        ) or bool(classes & {"log-box", "i18n-raw"}) or attributes.get("id") == "chat-messages"
        if tag not in self._VOID_TAGS:
            self._excluded.append(excluded)
        if not excluded:
            for name in self._TRANSLATED_ATTRIBUTES:
                value = attributes.get(name, "")
                if value and re.search(r"[\u3400-\u9fff]", value) and f"data-i18n-{name}" not in attributes:
                    self.values.append(value)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, _tag):
        self._excluded.pop()

    def handle_data(self, data):
        if not self._excluded[-1] and re.search(r"[\u3400-\u9fff]", data):
            self.values.append(data)


def test_i18n_runtime_is_wired_with_persistent_chinese_default():
    index = read_admin_client_source()
    runtime = I18N.read_text(encoding="utf-8")
    core_js = (ROOT / "admin" / "static" / "js" / "core.js").read_text(encoding="utf-8")

    assert_versioned_admin_asset('style.css', index)
    assert_versioned_admin_asset('i18n.js', index)
    assert_versioned_admin_asset('js/core.js', index)
    assert_versioned_admin_asset('js/dream-settings.js', index)
    assert_admin_fragment_version_consistent()
    vector = read_admin_page("observe-vector")
    assert "/observability/backend-read" in vector
    assert 'data-i18n="settings_center.backend_read"' in vector
    assert "/observability/character-self" in vector
    assert 'data-i18n="settings_center.character_self"' in vector
    assert "/observability/character-reminders" in vector
    assert 'data-i18n="settings_center.character_reminders"' in vector
    assert "/observability/character-file-autonomy" in vector
    assert 'data-i18n="settings_center.character_file_autonomy"' in vector
    assert_versioned_admin_asset('js/observe-memory.js', index)
    assert_versioned_admin_asset('js/observe-runtime.js', index)
    assert_versioned_admin_asset('js/settings-feature-center.js', index)
    assert_versioned_admin_asset('js/settings-llm-routing.js', index)
    assert_versioned_admin_asset('js/character.js', index)
    assert 'id="ds-private-truths"' in read_admin_page("dream-settings")
    assert "dream.scenario.policy_reveal_required" in runtime
    assert_versioned_admin_asset('js/overview.js', index)
    assert_versioned_admin_asset('js/mcp.js', index)
    assert_versioned_admin_asset('js/scheduler.js', index)
    assert_versioned_admin_asset('js/integrations.js', index)
    assert "flag.self_management_hint" in runtime
    assert "自主管理 overlay（关=恢复全局默认）" in runtime


@pytest.mark.parametrize("asset", ["i18n.js", "js/i18n-runtime.js", "js/admin-page-registry.js"])
def test_i18n_javascript_is_served_with_an_executable_mime_type(asset):
    from fastapi.testclient import TestClient

    from admin.admin_server import app

    response = TestClient(app).get(f"/static/{asset}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")


def test_all_navigation_links_use_semantic_i18n_keys():
    index = read_admin_client_source()
    nav = re.search(r"<nav\b[^>]*>(.*?)</nav>", index, re.S)
    assert nav is not None

    links = re.findall(r'<a\b[^>]*data-page="[^"]+"[^>]*>(.*?)</a>', nav.group(1), re.S)
    assert links
    assert all('data-i18n="nav.' in link for link in links)
    assert 'id="admin-language-select"' in index
    assert 'id="auth-language-select"' in index
    assert len(re.findall(r'<select\b[^>]*\bdata-language-select', index)) == 2
    assert 'data-action-args=\'["other"]\'' in index
    assert 'data-action-args=\'["status"]\'' in index
    # V3.5 IA: the sidebar links module landings, not individual pages.
    assert 'data-page="module-other"' in index
    assert 'data-page="module-system"' in index
    assert 'data-page="observe-probe"' not in index
    assert 'id="admin-ui-version"' not in index


def test_status_page_and_feature_flags_use_semantic_i18n_keys():
    index = read_admin_client_source()
    runtime = I18N.read_text(encoding="utf-8")
    # V3.5 IA: page titles are rendered by the subview header from the IA
    # data table, so status.title is asserted against admin-ia-data.js
    # instead of a fragment pagehead; the section keys stay in status.html.
    status = read_admin_page("status")
    ia_data = (PAGES.parent / "js/admin-ia-data.js").read_text(encoding="utf-8")
    assert '"status.title"' in ia_data
    runtime_config = "".join(read_admin_page(page) for page in ("other", "setup", "character-behavior", "client-settings"))
    tts_config = read_admin_page("model-routing")
    routing = tts_config

    for key in (
        "status.data_environment.title",
        "status.model.title",
        "status.tts.summary_title",
        "status.attention.title",
    ):
        assert f'data-i18n="{key}"' in status

    for key in (
        "status.proxy.title",
        "status.context.title",
        "status.llm.title",
        "status.screen.title",
        "status.relay.title",
        "status.sticker.title",
    ):
        assert f'data-i18n="{key}"' in runtime_config
    assert 'data-i18n="status.pronoun.title"' in read_admin_page("character")

    for key in (
        "model.tts.presets",
        "model.tts.route",
        "model.stt.presets",
        "model.stt.route",
        "stt.title",
        "status.tts.provider",
        "status.tts.provider_openai_compatible",
        "status.tts.provider_params",
        "status.tts.api_url",
    ):
        assert f'data-i18n="{key}"' in tts_config

    for key in ("routing.images_heading", "routing.image_presets", "routing.image_profiles", "embed.dim"):
        assert f'data-i18n="{key}"' in routing
    for key in ("routing.preset.modal_new", "dynamic.routing.edit_preset"):
        assert f"t('{key}'" in index

    assert "t('flag.' + name, item.label)" in index
    for flag in (
        "qq",
        "mail",
        "visual_perception",
        "spend",
        "action_trace",
        "mcp_servers",
        "fs_access",
        "anti_collapse",
        "coplay",
        "web_autosearch",
        "performance_mapping",
        "private_exchange",
        "self_management",
        "speech_analysis",
        "music_analysis",
        "music_control",
        "music_autonomy",
    ):
        assert f"'flag.{flag}'" in runtime

    assert 'id="vision-connections-body"' in routing
    assert 'data-action="saveImageRoute"' in routing


def test_group_arbiter_private_exchange_and_prompt_inspector_are_localized():
    index = read_admin_client_source()
    runtime = I18N.read_text(encoding="utf-8")
    page = read_admin_page("other")
    for key in ("group.title", "group.subtitle", "group.stage", "common.refresh"):
        assert f'data-i18n="{key}"' in page

    for key in (
        "group.trace",
        "group.impressions",
        "group.private",
        "group.private_none",
        "group.prompt",
        "group.prompt_subtitle",
        "group.prompt_pruned",
        "group.prompt_kept",
        "group.prompt_no_layers",
    ):
        assert f"t('{key}'" in index
        assert f"'{key}'" in runtime

    assert "origin.origin === 'stage' && origin.group_id === groupId" in index


def test_setup_page_and_common_empty_state_are_localized():
    index = read_admin_client_source()
    runtime = I18N.read_text(encoding="utf-8")
    page = "".join(read_admin_page(name) for name in ("setup", "model-routing", "character-behavior", "game-hub"))

    # V3.5 IA: page titles are rendered by the subview header from the IA
    # data table, so setup.title is asserted against admin-ia-data.js
    # instead of a fragment pagehead.
    ia_data = (PAGES.parent / "js/admin-ia-data.js").read_text(encoding="utf-8")
    assert '"setup.title"' in ia_data
    assert runtime.count("'setup.title'") == 2

    for key in (
        "setup.base.title",
        "setup.owner.id_label",
        "model.embed.presets",
        "model.embed.route",
        "setup.optional_models.title",
        "gmail.title",
        "gmail.oauth.title",
        "gmail.outbound.title",
        "setup.anniversaries.title",
        "setup.diary.title",
        "setup.coplay.title",
    ):
        assert f'data-i18n="{key}"' in page
        assert runtime.count(f"'{key}'") == 2

    assert '<details class="card" id="mail-outbound-card">' in page
    assert 'id="setup-mail-backend"' in page
    for option in ('value="smtp"', 'value="gmail_api"'):
        assert option in page
    for field in ("host", "port", "user", "password", "from-addr", "to-addr"):
        assert f'id="setup-mail-{field}"' in page

    class SaveButtons(HTMLParser):
        def __init__(self):
            super().__init__()
            self.buttons = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "button" and attrs.get("data-action", "").startswith("save"):
                self.buttons.append(attrs)

    buttons = SaveButtons()
    buttons.feed(page)
    assert buttons.buttons
    for button in buttons.buttons:
        key = button.get("data-i18n")
        assert key in _dictionary_keys(runtime, "zh-CN"), button
        assert key in _dictionary_keys(runtime, "en"), button
    assert 'data-i18n-placeholder="setup.secret.keep"' not in page  # No instructions inside secret fields.


def test_chinese_and_english_dictionaries_have_identical_semantic_keys():
    runtime = I18N.read_text(encoding="utf-8")

    chinese = _dictionary_keys(runtime, "zh-CN")
    english = _dictionary_keys(runtime, "en")

    assert chinese == english
    assert len(chinese) >= 900
    assert all(not re.search(r"[\u3400-\u9fff]", key) for key in chinese)


def test_every_dream_ablation_layer_has_bilingual_semantic_key():
    runtime = I18N.read_text(encoding="utf-8")
    chinese = _dictionary_keys(runtime, "zh-CN")
    english = _dictionary_keys(runtime, "en")
    from core.dream.dream_prompt_ablation import KNOWN_LAYERS

    expected = {f"observe.dream_prompt.layer.{layer}" for layer, _desc in KNOWN_LAYERS}
    assert expected <= chinese
    assert expected <= english


def test_every_static_visible_chinese_string_is_localized_or_authored_content():
    runtime = I18N.read_text(encoding="utf-8")
    parser = _VisibleChineseParser()
    for source in [INDEX, *sorted(PAGES.glob("*.html"))]:
        parser.feed(source.read_text(encoding="utf-8"))
    translated_values = _chinese_dictionary_values(runtime)
    allowed_authored_values = {"叶瑄", "中文"}

    missing = sorted(
        {
            re.sub(r"\s+", " ", value).strip()
            for value in parser.values
            if re.sub(r"\s+", " ", value).strip()
            not in translated_values | allowed_authored_values
        }
    )

    assert missing == [], "\n".join(value.encode("unicode_escape").decode("ascii") for value in missing)


def test_every_page_fragment_has_complete_i18n_coverage_in_both_languages():
    """Keep lazy fragments from silently restoring a previous-language label."""
    from fastapi.testclient import TestClient

    from admin.admin_server import app

    runtime = I18N.read_text(encoding="utf-8")
    dictionaries = {
        "zh-CN": _dictionary_keys(runtime, "zh-CN"),
        "en": _dictionary_keys(runtime, "en"),
    }
    assert dictionaries["zh-CN"] == dictionaries["en"]

    client = TestClient(app)
    translated_values = _chinese_dictionary_values(runtime)
    allowed_authored_values = {"叶瑄", "中文"}
    attribute_pattern = re.compile(r'data-i18n(?:-(?:placeholder|aria-label|title))?="([^"]+)"')

    for fragment in sorted(PAGES.glob("*.html")):
        response = client.get(f"/static/pages/{fragment.name}")
        assert response.status_code == 200, fragment.name
        assert response.text.strip(), fragment.name

        keys = attribute_pattern.findall(response.text)
        missing_keys = {
            language: sorted(set(keys) - dictionary)
            for language, dictionary in dictionaries.items()
        }
        assert not missing_keys["zh-CN"], f"{fragment.name}: {missing_keys['zh-CN']}"
        assert not missing_keys["en"], f"{fragment.name}: {missing_keys['en']}"

        parser = _VisibleChineseParser()
        parser.feed(response.text)
        untranslated = {
            re.sub(r"\s+", " ", value).strip()
            for value in parser.values
            if re.sub(r"\s+", " ", value).strip()
            not in translated_values | allowed_authored_values
        }
        assert not untranslated, f"{fragment.name}: {sorted(untranslated)}"


def test_legacy_bridge_localizes_dynamic_dom_and_protects_raw_content():
    index = read_admin_client_source()
    runtime = read_admin_i18n_source()

    assert "function translateUiText(value, allowFragments=false)" in runtime
    assert "function applyLegacyI18n(root)" in runtime
    assert "legacyPatterns.sort((a, b) => b.literalLength - a.literalLength" in runtime
    assert "new MutationObserver(records =>" in runtime
    assert "record.addedNodes?.forEach(applyLegacyI18n)" in runtime
    assert "window.prompt =" in runtime
    assert "window.confirm =" in runtime
    assert "window.alert =" in runtime
    assert ".i18n-raw" in runtime
    assert 'class="i18n-raw"' in index
    assert "AdminI18n.translateUiText(msg)" in index

    for family in (
        "dynamic.character.",
        "dynamic.dream.",
        "dynamic.logs.",
        "dynamic.memory.",
        "dynamic.observe.",
        "dynamic.routing.",
        "dynamic.scheduler.",
        "dynamic.tokens.",
        "dynamic.users.",
        "dynamic.vector.",
    ):
        assert runtime.count(f"'{family}") >= 2


def test_updated_settings_fragments_have_complete_translation_keys():
    runtime = I18N.read_text(encoding="utf-8")
    values = _chinese_dictionary_values(runtime)
    for page in ("model-routing", "status", "autonomy-settings"):
        content = read_admin_page(page)
        parser = _VisibleChineseParser()
        parser.feed(content)
        missing = {re.sub(r"\s+", " ", value).strip() for value in parser.values} - values
        assert not missing, (page, sorted(missing))


def test_operator_copy_does_not_oscillate_with_language_observers():
    import shutil
    import subprocess
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the admin JavaScript regression")
    result = subprocess.run([node, "tests/admin_copy_i18n.cjs"], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr


def test_setup_refresh_preserves_new_input_and_latest_response():
    import shutil
    import subprocess
    import pytest

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the admin JavaScript regression")
    result = subprocess.run([node, "tests/setup_input_races.cjs"], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
