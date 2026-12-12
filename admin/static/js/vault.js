// Credential Vault admin page (PR-4). Owner-only surface over /vault/*.
// Security: reveal plaintext is kept only in this page's DOM until hidden or
// the page reloads — never written to storage and never logged.
let _vaultCredentials = [];
let _vaultPendingRequests = [];
let _vaultSession;
let _vaultReveal;
let _vaultRevealTimer;
let _vaultDraftTimer;
let _vaultWriting = false;
let _vaultFormTrigger;
let _vaultRevealTrigger;

function _vaultActive() {
  return document.getElementById('page-vault')?.classList.contains('active')
    && document.getElementById('app')?.style.display !== 'none'
    && document.getElementById('auth-overlay')?.style.display === 'none';
}

function _vaultSetBusy(busy) {
  _vaultWriting = busy;
  document.querySelectorAll('#page-vault button[data-action^="vault"], #page-vault button[data-action="loadVaultPage"]')
    .forEach(button => { button.disabled = busy; });
}

function _vaultReadiness(state) {
  const gate = document.getElementById('vault-permission');
  const key = document.getElementById('vault-key-service');
  const unknown = t('p14.unknown', '未知');
  if (gate) gate.textContent = state?.tool_permission === true ? t('p14.enabled', '已开启')
    : state?.tool_permission === false ? t('p14.disabled', '已关闭') : unknown;
  if (key) key.textContent = state?.key_service === 'initialized' ? t('p14.initialized', '本进程已初始化') : unknown;
}

function _vaultForget() {
  _vaultReadiness(null);
  _vaultSession?.abort();
  _vaultSession = null;
  _vaultFormTrigger = null;
  _vaultRevealTrigger = null;
  vaultHideReveal();
  _vaultHideForm();
  _vaultSetBusy(false);
  _vaultCredentials = [];
  _vaultPendingRequests = [];
  _vaultSetStatus('');
  document.getElementById('vault-table-body')?.replaceChildren();
  document.getElementById('vault-pending-list')?.replaceChildren();
  const banner = document.getElementById('vault-pending-banner');
  if (banner) banner.hidden = true;
}

// Observe the actual shell boundaries, including sidebar, drawer and logout.
const _vaultObserver = new MutationObserver(() => {
  if (_vaultSession && !_vaultActive()) _vaultForget();
});
for (const id of ['page-vault', 'app', 'auth-overlay']) {
  const node = document.getElementById(id);
  if (node) _vaultObserver.observe(node, {attributeFilter: ['class', 'style']});
}
window.addEventListener('pagehide', _vaultForget);
window.addEventListener('pageshow', event => {
  if (event.persisted && _vaultActive()) loadVaultPage();
});
document.addEventListener('visibilitychange', () => {
  if (document.hidden && _vaultSession) {
    vaultHideReveal();
    _vaultClearSecret();
  }
});
document.addEventListener('input', event => {
  if (event.target.id !== 'vault-f-secret') return;
  clearTimeout(_vaultDraftTimer);
  _vaultDraftTimer = setTimeout(_vaultClearSecret, 5 * 60 * 1000);
});

function _vaultClearSecret() {
  clearTimeout(_vaultDraftTimer);
  const secret = document.getElementById('vault-f-secret');
  if (secret) secret.value = '';
}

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
      <td><code class="i18n-raw">${escapeHtml(item.secret_set === false ? t('common.not_configured', '未配置') : t('common.configured', '已配置'))}</code></td>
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
  _vaultForget();
  if (!_vaultActive()) return;
  _vaultSession = new AbortController();
  const {signal} = _vaultSession;
  try {
    const [creds, pending] = await Promise.all([
      api('GET', '/vault/credentials', undefined, {signal}),
      api('GET', '/vault/requests/pending', undefined, {signal}),
    ]);
    if (signal.aborted || !_vaultActive()) return;
    _vaultReadiness(creds.readiness);
    _vaultCredentials = Array.isArray(creds.credentials) ? creds.credentials : [];
    _vaultPendingRequests = Array.isArray(pending.requests) ? pending.requests : [];
    _vaultRenderTable();
    _vaultRenderPending();
    _vaultSetStatus('');
  } catch (error) {
    if (!signal.aborted && _vaultActive()) _vaultSetStatus(t('vault.read_failed', '读取失败，请刷新。'));
  }
}

function _vaultShowForm() {
  _vaultFormTrigger = document.activeElement;
  vaultHideReveal();
  document.getElementById('vault-form-status').textContent = '';
  const card = document.getElementById('vault-form-card');
  if (card) {
    card.hidden = false;
    card.scrollIntoView({block: 'nearest'});
    document.getElementById('vault-f-label')?.focus({preventScroll: true});
  }
}

function _vaultHideForm() {
  const card = document.getElementById('vault-form-card');
  if (!card) return;
  card.hidden = true;
  _vaultClearSecret();
  _vaultFillForm(null, '');
  document.getElementById('vault-form-status').textContent = '';
}

function _vaultFillForm(item, requestId) {
  document.getElementById('vault-f-id').value = item && item.credential_id || '';
  document.getElementById('vault-f-request-id').value = requestId || '';
  document.getElementById('vault-f-label').value = item && item.label || '';
  document.getElementById('vault-f-kind').value = item && item.kind || 'password';
  document.getElementById('vault-f-site-name').value = item && item.site_name || '';
  document.getElementById('vault-f-url').value = item && item.url || '';
  document.getElementById('vault-f-username').value = item && item.username || '';
  _vaultClearSecret();
  for (const key of ['label', 'kind', 'site_name', 'url', 'username']) {
    document.getElementById('vault-f-' + key.replace('_', '-')).disabled = !!(requestId && item[key]);
  }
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
  _vaultFormTrigger?.focus({preventScroll: true});
  _vaultFormTrigger = null;
}

async function _vaultWrite(send, status) {
  if (!_vaultSession || _vaultWriting || !_vaultActive()) return;
  const {signal} = _vaultSession;
  const trigger = (status && _vaultFormTrigger) || document.activeElement;
  const action = trigger?.dataset?.action;
  const controlId = button => JSON.parse(button?.dataset.actionArgs || '[]')[0];
  const target = controlId(trigger);
  const main = document.querySelector('main');
  const previousScroll = main.scrollTop;
  const table = document.querySelector('#page-vault .tablewrap');
  const previousLeft = table.scrollLeft;
  _vaultSetBusy(true);
  vaultHideReveal();
  _vaultClearSecret();
  _vaultSetStatus('');
  if (status) status.textContent = '';
  try {
    await send(signal);
    if (signal.aborted || !_vaultActive()) return;
    const refreshed = loadVaultPage();
    const refreshedSession = _vaultSession;
    await refreshed;
    if (refreshedSession !== _vaultSession || !_vaultActive()) return;
    const controls = Array.from(document.querySelectorAll('#page-vault button[data-action]'));
    const control = controls.find(b => b.dataset.action === action && controlId(b) === target);
    (control || document.querySelector('#page-vault [data-action="vaultNewCredential"]'))?.focus({preventScroll: true});
    table.scrollLeft = previousLeft;
    main.scrollTop = previousScroll;
  } catch (error) {
    if (signal.aborted || !_vaultActive()) return;
    const message = /^HTTP 4/.test(error.message)
      ? t('vault.rejected', '未保存，请核对必填项和请求状态。')
      : t('vault.unknown', '操作结果未确认，请先刷新核对。');
    if (status) status.textContent = message;
    else _vaultSetStatus(message);
  } finally {
    if (!signal.aborted) _vaultSetBusy(false);
  }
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
  if (id) {
    const original = _vaultCredentials.find(item => item.credential_id === id);
    if (!original) return;
    for (const key of Object.keys(fields)) {
      if (fields[key] === original[key]) delete fields[key];
    }
    if (secret) fields.secret_value = secret;
    if (!Object.keys(fields).length) return vaultCancelEdit();
    return _vaultWrite(signal => api('PATCH', '/vault/credentials/' + encodeURIComponent(id), fields, {signal}), status);
  }
  fields.secret_value = secret;
  const requestId = document.getElementById('vault-f-request-id').value;
  if (requestId) fields.credential_request_id = requestId;
  return _vaultWrite(signal => api('POST', '/vault/credentials', fields, {signal}), status);
}

async function vaultRevealCredential(credentialId) {
  if (!_vaultSession || !_vaultActive() || _vaultWriting) return;
  vaultHideReveal();
  _vaultRevealTrigger = document.activeElement;
  _vaultReveal = new AbortController();
  const {signal} = _vaultReveal;
  _vaultRevealTimer = setTimeout(vaultHideReveal, 30000);
  try {
    const result = await api('POST', '/vault/credentials/' + encodeURIComponent(credentialId) + '/reveal', undefined, {signal});
    if (signal.aborted || !_vaultActive() || document.hidden) return;
    const box = document.getElementById('vault-reveal-box');
    const text = document.getElementById('vault-reveal-text');
    if (box && text) {
      // Transient in-page display only: no storage, no logging.
      text.textContent = String(result.secret_value || '');
      box.hidden = false;
      box.scrollIntoView({block: 'nearest'});
      box.querySelector('button')?.focus({preventScroll: true});
    }
  } catch (error) {
    if (!signal.aborted && _vaultActive()) _vaultSetStatus(t('vault.read_failed', '读取失败，请刷新。'));
  }
}

function vaultHideReveal() {
  clearTimeout(_vaultRevealTimer);
  _vaultReveal?.abort();
  _vaultReveal = null;
  const box = document.getElementById('vault-reveal-box');
  const text = document.getElementById('vault-reveal-text');
  if (text) text.textContent = '';
  if (box?.contains(document.activeElement)) _vaultRevealTrigger?.focus({preventScroll: true});
  _vaultRevealTrigger = null;
  if (box) box.hidden = true;
}

async function vaultDeleteCredential(credentialId) {
  const item = _vaultCredentials.find(c => c.credential_id === credentialId);
  const name = item ? item.label : credentialId;
  if (!confirm(t('vault.delete.confirm', '确认删除凭据“{name}”？此操作不可撤销。', {name}))) return;
  return _vaultWrite(signal => api('DELETE', '/vault/credentials/' + encodeURIComponent(credentialId), undefined, {signal}));
}

async function vaultToggleEnabled(credentialId, nextEnabled) {
  return _vaultWrite(signal => api('PATCH', '/vault/credentials/' + encodeURIComponent(credentialId), {enabled: !!nextEnabled}, {signal}));
}

async function vaultCancelRequest(requestId) {
  return _vaultWrite(signal => api('POST', '/vault/requests/' + encodeURIComponent(requestId) + '/cancel', undefined, {signal}));
}
