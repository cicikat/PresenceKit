const _OVERVIEW_FEATURES = [
  'tool_loop', 'mcp', 'self_capability', 'autonomy', 'scheduler',
  'channels', 'model_routing', 'embedding', 'tts', 'hardware_intiface',
];

const _overviewBool = value => value ? t('overview.value.enabled', 'Enabled') : t('overview.value.disabled', 'Disabled');

function _overviewValue(value) {
  if (typeof value === 'boolean') return _overviewBool(value);
  if (value === null || value === undefined || value === '') return '-';
  if (Array.isArray(value)) return value.length ? value.join(', ') : '-';
  if (typeof value === 'object') return Object.entries(value).map(([key, item]) => `${key}: ${_overviewValue(item)}`).join('; ');
  return String(value);
}

function _overviewSource(source) {
  return t(`overview.source.${source}`, source || '-');
}

function _overviewStatus(status) {
  return t(`overview.status.${status}`, status || '-');
}

function _overviewReload(row) {
  return row.restart_required
    ? t('overview.reload.restart', 'Restart required')
    : t('overview.reload.hot', 'Hot reload');
}

function _overviewFeatureLabel(id) {
  return t(`overview.feature.${id}`, id);
}

function _overviewStateClass(status) {
  if (status === 'enabled') return 'badge-success';
  if (status === 'disabled' || status === 'dormant') return 'badge-danger';
  return 'badge-warn';
}

function _renderOverviewState(payload) {
  const host = document.getElementById('overview-effective-state');
  if (!host) return;
  const rows = (payload.features || []).filter(item => _OVERVIEW_FEATURES.includes(item.id));
  if (!rows.length) {
    host.innerHTML = `<div class="empty">${escapeHtml(t('overview.effective.empty', 'No effective-state data is available.'))}</div>`;
    return;
  }
  host.innerHTML = `<table><thead><tr>
    <th>${escapeHtml(t('overview.table.feature', 'Feature'))}</th>
    <th>${escapeHtml(t('overview.table.default', 'Default'))}</th>
    <th>${escapeHtml(t('overview.table.configured', 'Configured'))}</th>
    <th>${escapeHtml(t('overview.table.effective', 'Effective'))}</th>
    <th>${escapeHtml(t('overview.table.source', 'Source'))}</th>
    <th>${escapeHtml(t('overview.table.runtime', 'Runtime'))}</th>
    <th>${escapeHtml(t('overview.table.reload', 'Apply'))}</th>
    <th>${escapeHtml(t('overview.table.edit', 'Edit'))}</th>
  </tr></thead><tbody>${rows.map(item => {
    const reason = item.blocking_reason || item.explanation || '';
    const edit = item.edit_page && !item.read_only
      ? `<button type="button" class="btn btn-ghost btn-sm" data-action="goto" data-action-args='[${JSON.stringify(item.edit_page)}]'>${escapeHtml(t('overview.edit', 'Open'))}</button>`
      : `<span class="badge">${escapeHtml(t('overview.readonly', 'Read-only'))}</span>`;
    return `<tr>
      <td><strong>${escapeHtml(_overviewFeatureLabel(item.id))}</strong>${item.contradictory ? `<div class="admin-source-hint">${escapeHtml(reason)}</div>` : ''}</td>
      <td>${escapeHtml(_overviewValue(item.default_value))}</td>
      <td>${escapeHtml(_overviewValue(item.configured_value))}</td>
      <td>${escapeHtml(_overviewValue(item.effective_value))}</td>
      <td>${escapeHtml(_overviewSource(item.override_source))}</td>
      <td><span class="badge ${_overviewStateClass(item.runtime_status)}">${escapeHtml(_overviewStatus(item.runtime_status))}</span>${reason && !item.contradictory ? `<div class="admin-source-hint">${escapeHtml(reason)}</div>` : ''}</td>
      <td>${escapeHtml(_overviewReload(item))}</td>
      <td>${edit}</td>
    </tr>`;
  }).join('')}</tbody></table>`;
  bindPageActions(host);
}

async function loadOverview() {
  const host = document.getElementById('overview-effective-state');
  if (!host) return;
  const valid = StatusPanel.begin('overview');
  const loading = document.createElement('div');
  loading.className = 'loading';
  loading.textContent = t('common.loading', 'Loading...');
  host.replaceChildren(loading);
  try {
    const data = await api('GET', '/admin/control-center/effective-state');
    if (valid()) _renderOverviewState(data);
  } catch (error) {
    if (!valid()) return;
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.textContent = StatusPanel.word('repeat');
    host.replaceChildren(empty);
  }
}

const StatusPanel = (() => {
  const epochs = new Map();
  const word = key => t('g3.status.' + key, t('p12.unknown', '状态未确认'));
  function begin(name) {
    const ticket = {};
    const login = _loginSequence;
    const section = document.getElementById('s-runtime-state');
    epochs.set(name, ticket);
    return () => ticket === epochs.get(name) && login === _loginSequence && !!section?.isConnected;
  }

  function clear(node) {
    if (!node) return;
    node.querySelectorAll('[id^="s-"], .tbl-wrap, #autonomy-overview, #autonomy-funnel')
      .forEach(el => el.textContent = '—');
  }

  function invalidate() {
    epochs.clear();
    const page = document.getElementById('page-status');
    if (!page?.dataset.pageLoaded) return;
    for (const section of ['status-base', 'observe-autonomy'])
      clear(page.querySelector('[data-layout-key="' + section + '"]'));
    action('status-voice-action', '', 'settings', ['tts-config']);
    delete page.dataset.pageVisited;
    AdminPageData.resetPageSections('status');
  }
  window.addEventListener('admin-active-scope-invalidated', invalidate);

  // The existing links also work with an older shell. A refused target is final.
  function connect(host) {
    if (!host || host.dataset.statusBound) return;
    host.dataset.statusBound = '1';
    host.addEventListener('click', event => {
      const button = event.target.closest('[data-status-target]');
      if (!button?.dataset.statusTarget || typeof window.openAdminTarget !== 'function') return;
      event.stopImmediatePropagation();
      event.preventDefault();
      void window.openAdminTarget(button.dataset.statusTarget)
        .catch(() => toast(word('repeat'), 'err'));
    }, true);
  }

  function action(id, target, key, fallback) {
    const button = document.getElementById(id);
    if (!button) return;
    button.dataset.statusTarget = target;
    button.dataset.actionArgs = JSON.stringify(fallback);
    button.textContent = word(key);
  }

  function talk(view) {
    const {talk, proactive} = view || {};
    if (!talk || !proactive) return word('unknown');
    if (talk.effective_value === true) return autonomyText('ready');
    const reason = proactive.evaluation_reason || talk.reason;
    if (reason === 'no_delivery_channel' && talk.delivery_observed !== true) return word('unknown');
    if (reason === 'suppressed_daily_budget') return word('daily');
    return t('p12.' + reason, word('unknown'));
  }

  function describe(host, scope, value) {
    if (!host) return;
    const label = document.createElement('span');
    const state = document.createElement('strong');
    label.textContent = scope;
    state.textContent = value || word('unknown');
    host.replaceChildren(label, state);
  }

  return {begin, connect, clear, describe, talk, word, action};
})();

async function openStatusWeekly() {
  await goto('owner-turn-api');
  if (document.getElementById('page-owner-turn-api')?.classList.contains('active'))
    ownerTurnSelectTab('deployment');
}
