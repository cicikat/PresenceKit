// Credential Vault admin page (PR-4). Owner-only surface over /vault/*.
// Security: reveal plaintext is kept only in this page's DOM until hidden or
// the page reloads — never written to storage and never logged.
let _vaultCredentials = [];
let _vaultPendingRequests = [];

function _vaultSetStatus(text) {
  const el = document.getElementById('vault-status');
  if (el) el.textContent = text || '';
}

function _vaultKindLabel(kind) {
  return t('vault.kind.' + String(kind || 'password'), String(kind || 'password'));
}

function _vaultRenderPending() {
  const banner = document.getElementById('vault-pending-banner');
  const list = document.getElementById('vault-pending-list');
  if (!banner || !list) return;
  banner.hidden = !_vaultPendingRequests.length;
  list.innerHTML = _vaultPendingRequests.map(req => `
    <div class="pk-row-center-wrap-lg">
      <strong class="i18n-raw">${escapeHtml(req.label || '')}</strong>
      <span class="pk-muted-sm i18n-raw">${escapeHtml(req.site_name || req.url || '')}</span>
      <span class="pk-muted-sm i18n-raw">${escapeHtml(req.username || '')}</span>
      <button class="btn btn-primary btn-sm" data-action="vaultFillFromRequest" data-action-args='${escapeHtml(JSON.stringify([req.credential_request_id]))}'>${escapeHtml(t('vault.pending.fill', '填写'))}</button>
      <button class="btn btn-ghost btn-sm" data-action="vaultCancelRequest" data-action-args='${escapeHtml(JSON.stringify([req.credential_request_id]))}'>${escapeHtml(t('common.cancel', '取消'))}</button>
    </div>`).join('');
  if (typeof AdminActions !== "undefined") AdminActions.enhance(list);
}

function _vaultRenderTable() {
  const body = document.getElementById('vault-table-body');
  if (!body) return;
  if (!_vaultCredentials.length) {
    body.innerHTML = `<tr><td colspan="8">${escapeHtml(t('vault.list.empty', '暂无凭据'))}</td></tr>`;
    return;
  }
  body.innerHTML = _vaultCredentials.map(item => `
    <tr>
      <td><span class="i18n-raw">${escapeHtml(_vaultKindLabel(item.kind))}</span></td>
      <td class="i18n-raw">${escapeHtml(item.label || '')}</td>
      <td class="i18n-raw">${escapeHtml(item.site_name || '')}${item.url ? `<br><span class="pk-muted-sm">${escapeHtml(item.url)}</span>` : ''}</td>
      <td class="i18n-raw">${escapeHtml(item.username || '')}</td>
      <td class="i18n-raw">${escapeHtml(item.notes || '')}</td>
      <td><code class="i18n-raw">${escapeHtml(item.secret_preview || item.secret_value || '')}</code></td>
      <td><button class="btn btn-ghost btn-sm" data-action="vaultToggleEnabled" data-action-args='${escapeHtml(JSON.stringify([item.credential_id, !item.enabled]))}'>${escapeHtml(item.enabled ? t('common.enabled', '已启用') : t('vault.disabled', '已停用'))}</button></td>
      <td>
        <button class="btn btn-ghost btn-sm" data-action="vaultRevealCredential" data-action-args='${escapeHtml(JSON.stringify([item.credential_id]))}'>${escapeHtml(t('vault.action.reveal', '查看密码'))}</button>
        <button class="btn btn-ghost btn-sm" data-action="vaultEditCredential" data-action-args='${escapeHtml(JSON.stringify([item.credential_id]))}'>${escapeHtml(t('common.edit', '编辑'))}</button>
        <button class="btn btn-danger btn-sm" data-action="vaultDeleteCredential" data-action-args='${escapeHtml(JSON.stringify([item.credential_id]))}'>${escapeHtml(t('common.delete', '删除'))}</button>
      </td>
    </tr>`).join('');
  if (typeof AdminActions !== "undefined") AdminActions.enhance(body);
}

async function loadVaultPage() {
  try {
    const [creds, pending] = await Promise.all([
      api('GET', '/vault/credentials'),
      api('GET', '/vault/requests/pending'),
    ]);
    _vaultCredentials = Array.isArray(creds.credentials) ? creds.credentials : [];
    _vaultPendingRequests = Array.isArray(pending.requests) ? pending.requests : [];
    _vaultRenderTable();
    _vaultRenderPending();
    _vaultSetStatus('');
  } catch (error) {
    _vaultSetStatus(String(error && error.message || error));
  }
}

function _vaultShowForm() {
  const card = document.getElementById('vault-form-card');
  if (card) {
    card.hidden = false;
    card.scrollIntoView({block: 'nearest'});
    document.getElementById('vault-f-label')?.focus({preventScroll: true});
  }
}

function _vaultHideForm() {
  const card = document.getElementById('vault-form-card');
  if (card) card.hidden = true;
  const secret = document.getElementById('vault-f-secret');
  if (secret) secret.value = '';
}

function _vaultFillForm(item, requestId) {
  document.getElementById('vault-f-id').value = item && item.credential_id || '';
  document.getElementById('vault-f-request-id').value = requestId || '';
  document.getElementById('vault-f-label').value = item && item.label || '';
  document.getElementById('vault-f-kind').value = item && item.kind || 'password';
  document.getElementById('vault-f-site-name').value = item && item.site_name || '';
  document.getElementById('vault-f-url').value = item && item.url || '';
  document.getElementById('vault-f-username').value = item && item.username || '';
  document.getElementById('vault-f-secret').value = '';
  document.getElementById('vault-f-notes').value = item && item.notes || '';
  document.getElementById('vault-f-enabled').checked = !item || item.enabled !== false;
  document.getElementById('vault-form-title').textContent = item && item.credential_id
    ? t('vault.form.edit', '编辑凭证')
    : t('vault.form.new', '新增凭证');
}

function vaultNewCredential() {
  _vaultFillForm(null, '');
  _vaultShowForm();
}

function vaultFillFromRequest(requestId) {
  const req = _vaultPendingRequests.find(r => r.credential_request_id === requestId);
  if (!req) return;
  _vaultFillForm(req, requestId);
  _vaultShowForm();
}

function vaultEditCredential(credentialId) {
  const item = _vaultCredentials.find(c => c.credential_id === credentialId);
  if (!item) return;
  _vaultFillForm(item, '');
  _vaultShowForm();
}

function vaultCancelEdit() {
  _vaultHideForm();
}

async function vaultSaveCredential() {
  const status = document.getElementById('vault-form-status');
  const id = document.getElementById('vault-f-id').value;
  const secret = document.getElementById('vault-f-secret').value;
  const fields = {
    label: document.getElementById('vault-f-label').value.trim(),
    kind: document.getElementById('vault-f-kind').value,
    site_name: document.getElementById('vault-f-site-name').value.trim(),
    url: document.getElementById('vault-f-url').value.trim(),
    username: document.getElementById('vault-f-username').value.trim(),
    notes: document.getElementById('vault-f-notes').value,
    enabled: document.getElementById('vault-f-enabled').checked,
  };
  try {
    if (id) {
      if (secret) fields.secret_value = secret;
      await api('PATCH', '/vault/credentials/' + encodeURIComponent(id), fields);
    } else {
      fields.secret_value = secret;
      const requestId = document.getElementById('vault-f-request-id').value;
      if (requestId) fields.credential_request_id = requestId;
      await api('POST', '/vault/credentials', fields);
    }
    _vaultHideForm();
    await loadVaultPage();
  } catch (error) {
    if (status) status.textContent = String(error && error.message || error);
  }
}

async function vaultRevealCredential(credentialId) {
  try {
    const result = await api('POST', '/vault/credentials/' + encodeURIComponent(credentialId) + '/reveal');
    const box = document.getElementById('vault-reveal-box');
    const text = document.getElementById('vault-reveal-text');
    if (box && text) {
      // Transient in-page display only: no storage, no logging.
      text.textContent = String(result.secret_value || '');
      box.hidden = false;
      box.scrollIntoView({block: 'nearest'});
    }
  } catch (error) {
    _vaultSetStatus(String(error && error.message || error));
  }
}

function vaultHideReveal() {
  const box = document.getElementById('vault-reveal-box');
  const text = document.getElementById('vault-reveal-text');
  if (text) text.textContent = '';
  if (box) box.hidden = true;
}

async function vaultDeleteCredential(credentialId) {
  const item = _vaultCredentials.find(c => c.credential_id === credentialId);
  const name = item ? item.label : credentialId;
  if (!confirm(t('vault.delete.confirm', '确认删除凭据“{name}”？此操作不可撤销。', {name}))) return;
  try {
    await api('DELETE', '/vault/credentials/' + encodeURIComponent(credentialId));
    vaultHideReveal();
    await loadVaultPage();
  } catch (error) {
    _vaultSetStatus(String(error && error.message || error));
  }
}

async function vaultToggleEnabled(credentialId, nextEnabled) {
  try {
    await api('PATCH', '/vault/credentials/' + encodeURIComponent(credentialId), {enabled: !!nextEnabled});
    await loadVaultPage();
  } catch (error) {
    _vaultSetStatus(String(error && error.message || error));
  }
}

async function vaultCancelRequest(requestId) {
  try {
    await api('POST', '/vault/requests/' + encodeURIComponent(requestId) + '/cancel');
    await loadVaultPage();
  } catch (error) {
    _vaultSetStatus(String(error && error.message || error));
  }
}
