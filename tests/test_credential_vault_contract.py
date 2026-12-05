"""PR-4 client-contract tests for the Credential Vault.

Asserts the cross-repo contract document exists and names the real wire
shapes, and that the admin vault page's element ids and endpoint paths match
the backend router (admin/routers/vault.py) — source-text assertions only,
no browser required.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs" / "contracts" / "three-repo" / "credential-vault.md"
VAULT_PAGE = ROOT / "admin" / "static" / "pages" / "vault.html"
VAULT_JS = ROOT / "admin" / "static" / "js" / "vault.js"
VAULT_ROUTER = ROOT / "admin" / "routers" / "vault.py"
INDEX_HTML = ROOT / "admin" / "static" / "index.html"
REGISTRY_JS = ROOT / "admin" / "static" / "js" / "admin-page-registry.js"
I18N_JS = ROOT / "admin" / "static" / "i18n.js"

ENDPOINTS = [
    ("GET", "/vault/credentials"),
    ("POST", "/vault/credentials"),
    ("POST", "/vault/credentials/{credential_id}/reveal"),
    ("PATCH", "/vault/credentials/{credential_id}"),
    ("DELETE", "/vault/credentials/{credential_id}"),
    ("GET", "/vault/requests/pending"),
    ("POST", "/vault/requests/{request_id}/cancel"),
]

REQUEST_FIELDS = [
    "credential_request_id", "label", "kind", "site_name", "url",
    "username", "notes", "sandbox_task_id", "expires_at", "status",
]


def test_contract_doc_covers_events_endpoints_and_red_lines():
    text = CONTRACT.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 400
    # Desktop WS push + mobile queue event name.
    assert "credential_request" in text
    assert "push_credential_request" in text
    assert "enqueue_event" in text
    for field in REQUEST_FIELDS:
        assert field in text, field
    for _method, path in ENDPOINTS:
        assert path in text, path
    # Masking / reveal audit / error codes / security red lines.
    for needle in (
        "secret_preview", "vault_revealed", "vault_key_unavailable",
        "credential_disabled_or_missing", "[REDACTED]",
    ):
        assert needle in text, needle


def test_admin_page_calls_match_router_paths():
    router = VAULT_ROUTER.read_text(encoding="utf-8")
    js = VAULT_JS.read_text(encoding="utf-8")
    for needle in (
        "'/vault/credentials'",
        "'/vault/requests/pending'",
        "/reveal",
        "/cancel",
        "api('PATCH'",
        "api('DELETE'",
        "api('POST'",
    ):
        assert needle in js, needle
    for route in (
        '@router.get("/vault/credentials"',
        '@router.post("/vault/credentials"',
        '@router.post("/vault/credentials/{credential_id}/reveal"',
        '@router.patch("/vault/credentials/{credential_id}"',
        '@router.delete("/vault/credentials/{credential_id}"',
        '@router.get("/vault/requests/pending"',
        '@router.post("/vault/requests/{request_id}/cancel"',
    ):
        assert route in router, route


def test_admin_page_structure_and_registration():
    page = VAULT_PAGE.read_text(encoding="utf-8")
    for element_id in (
        "vault-pending-banner", "vault-pending-list", "vault-table-body",
        "vault-reveal-box", "vault-reveal-text", "vault-form-card",
        "vault-f-label", "vault-f-kind", "vault-f-site-name", "vault-f-url",
        "vault-f-username", "vault-f-secret", "vault-f-notes",
        "vault-f-enabled", "vault-f-request-id",
    ):
        assert f'id="{element_id}"' in page, element_id
    index = INDEX_HTML.read_text(encoding="utf-8")
    assert 'id="page-vault"' in index
    # V3.5 IA: vault is a security-group page. The shell only carries module
    # landings as data-page targets; vault is registered in the IA table
    # under security and entered from the security landing's goto card.
    assert 'data-page="module-security"' in index
    assert 'id="page-module-security"' in index
    ia_source = (ROOT / "admin" / "static" / "js" / "admin-ia-data.js").read_text(encoding="utf-8")
    ia = json.loads(ia_source[ia_source.index("{"):ia_source.rindex("}") + 1])
    assert ia["pages"]["vault"] == ["security", "nav.page.vault"]
    assert ia["groups"]["security"][2] == "module-security"
    landing = (ROOT / "admin" / "static" / "pages" / "module-security.html").read_text(encoding="utf-8")
    assert 'data-action="goto"' in landing
    assert 'data-action-args=\'["vault"]\'' in landing
    assert 'data-i18n="nav.page.vault"' in landing
    assert "js/vault.js?v=" in index
    registry = REGISTRY_JS.read_text(encoding="utf-8")
    assert "vault: () => loadVaultPage()" in registry
    assert "pages/vault.html" in registry


def test_reveal_plaintext_never_persisted_or_logged_in_page_js():
    js = VAULT_JS.read_text(encoding="utf-8")
    assert "localStorage" not in js
    assert "sessionStorage" not in js
    assert "console.log" not in js
    # Reveal result is only assigned to the reveal text node.
    assert "vault-reveal-text" in js


def test_i18n_vault_keys_in_both_languages():
    text = I18N_JS.read_text(encoding="utf-8")
    for key in ("nav.page.vault", "vault.title", "vault.add", "vault.action.reveal"):
        assert text.count(f"'{key}'") >= 2, key
