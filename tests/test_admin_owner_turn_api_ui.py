from admin_static_assets import STATIC, read_admin_client_source, read_admin_page, assert_versioned_admin_asset, assert_admin_fragment_version_consistent


def test_owner_turn_page_is_registered_and_cache_busted():
    source = read_admin_client_source()
    page = read_admin_page("owner-turn-api")
    # V3.5 IA: owner-turn-api is a devices-group page. The shell only carries
    # module landings as data-page targets, so registration is asserted as
    # the devices landing in the shell plus the landing's goto entry for the
    # page (both ship inside the client source), alongside the page's own
    # shell container markers.
    for marker in (
        'data-page="module-devices"',
        "data-action-args='[\"owner-turn-api\"]'",
        'id="page-owner-turn-api"',
        'data-page-fragment="owner-turn-api"',
        'data-action="ownerTurnSelectTab"',
        'owner-turn-tab-api',
        'owner-turn-tab-observability',
        'owner-turn-tab-deployment',
    ):
        assert marker in source or marker in page
    assert_versioned_admin_asset('js/owner-turn-api.js', source)
    assert_admin_fragment_version_consistent()


def test_owner_turn_page_uses_existing_redacted_contract_surfaces():
    source = read_admin_client_source()
    page = read_admin_page("owner-turn-api")
    for marker in (
        '/v1/owner/turns',
        '/auth/tokens',
        '/observability/owner-turns',
        '/observability/deployment-capabilities',
        '/system/deployment-preflight',
        '/integrations/diary/sync/status',
        'copyOwnerTurnTemplate',
        'owner-input',
        'hash_prefix',
        'data-action="goto"',
    ):
        assert marker in source or marker in page
    assert 'onclick=' not in page
    assert 'localStorage' not in (STATIC / 'js' / 'owner-turn-api.js').read_text(encoding='utf-8')


def test_owner_turn_page_has_bilingual_keys_for_visible_controls():
    runtime = (STATIC / 'i18n.js').read_text(encoding='utf-8')
    for key in (
        'owner_turn.title',
        'owner_turn.api.token_title',
        'owner_turn.obs.title',
        'owner_turn.deploy.title',
        'nav.owner_turn_api',
        'page_context.owner-turn-api.purpose',
    ):
        assert key in runtime
