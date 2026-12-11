async function loadLlmParams() {
  try {
    const data = await api('GET', '/llm-params');
    const temp = parseFloat(data.temperature) || 0.7;
    const topp = parseFloat(data.top_p)       || 0.9;
    const fp   = parseFloat(data.frequency_penalty) || 0.0;
    const mt   = parseInt(data.max_tokens)    || 1500;
    document.getElementById('llm-temperature').value         = temp;
    document.getElementById('llm-temp-val').textContent      = temp.toFixed(2);
    document.getElementById('llm-top-p').value               = topp;
    document.getElementById('llm-topp-val').textContent      = topp.toFixed(2);
    document.getElementById('llm-max-tokens').value          = mt;
    document.getElementById('llm-max-tokens-val').textContent = mt;
    document.getElementById('llm-frequency-penalty').value   = fp;
    document.getElementById('llm-frequency-penalty').disabled = data.frequency_penalty_supported === false;
    document.getElementById('llm-fp-val').textContent        = fp.toFixed(2);
  } catch(e) {
    toast(t('status.llm.load_error', '加载 LLM 参数失败'), 'err');
  }
}

async function saveLlmParams() {
  const temperature       = parseFloat(document.getElementById('llm-temperature').value);
  const top_p             = parseFloat(document.getElementById('llm-top-p').value);
  const max_tokens        = parseInt(document.getElementById('llm-max-tokens').value);
  const frequency_penalty = parseFloat(document.getElementById('llm-frequency-penalty').value);
  try {
    const body = { temperature, top_p, max_tokens };
    if (!document.getElementById('llm-frequency-penalty').disabled) body.frequency_penalty = frequency_penalty;
    await api('PUT', '/llm-params', body);
    toast(t('status.llm.saved', 'LLM 参数已保存'), 'ok');
  } catch(e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message || e}), 'err');
  }
}

// ══════════════════════════════════════════════════════════
//  Vision 配置
// ══════════════════════════════════════════════════════════

let _proxyLoadGeneration = 0;
async function loadProxy() {
  const generation = ++_proxyLoadGeneration;
  try {
    const data = await api('GET', '/proxy');
    if (generation !== _proxyLoadGeneration) return;
    document.getElementById('proxy-enabled').checked = !!data.enabled;
    document.getElementById('proxy-http').value   = data.http  || '';
    document.getElementById('proxy-https').value  = data.https || '';
    const mode = document.getElementById('proxy-model-mode');
    if (mode) mode.value = data.model_connection_mode || 'follow_global';
    _updateProxyBadge(!!data.enabled);
    _syncProxyModelHint();
  } catch(e) {
    if (generation !== _proxyLoadGeneration) return;
    toast(t('status.proxy.load_error', '读取代理配置失败: {error}', {error: e.message}), 'err');
  }
}

function _updateProxyBadge(enabled) {
  const badge = document.getElementById('proxy-status-badge');
  if (!badge) return;
  badge.textContent  = enabled ? t('common.enabled', '已启用') : t('common.disabled', '未启用');
  badge.className    = 'badge ' + (enabled ? 'badge-success' : 'badge-danger');
}

function _syncProxyModelHint() {
  const hint = document.getElementById('proxy-model-hint');
  const mode = document.getElementById('proxy-model-mode');
  if (!hint || !mode) return;
  const needsProxy = mode.value === 'auto' || mode.value === 'proxy';
  hint.textContent = needsProxy
    ? t('status.proxy.model_hint_need_url', '自动和始终代理都要先填 HTTP 代理地址。自动模式每次请求检查模型域名：Fake-IP 或 DNS 失败时用该地址，其他地址直连；若直连仍不可达，请选“始终使用代理”。此设置只影响模型与视觉请求，手机聊天沿用后端模型连接。')
    : t('status.proxy.model_hint', '自动模式每次请求检查模型域名：Fake-IP 或 DNS 失败时用 HTTP 代理地址，其他地址直连。自动和始终代理都要先填 HTTP 代理地址；若直连仍不可达，请选“始终使用代理”。此设置只影响模型与视觉请求，手机聊天沿用后端模型连接。');
}

function _bindProxyControls() {
  const enabled = document.getElementById('proxy-enabled');
  if (enabled && !enabled.dataset.proxyBound) {
    enabled.dataset.proxyBound = 'true';
    enabled.addEventListener('change', () => _updateProxyBadge(enabled.checked));
  }
  const mode = document.getElementById('proxy-model-mode');
  if (mode && !mode.dataset.proxyBound) {
    mode.dataset.proxyBound = 'true';
    mode.addEventListener('change', _syncProxyModelHint);
  }
}

document.addEventListener('DOMContentLoaded', _bindProxyControls);

async function saveProxy() {
  const enabled = document.getElementById('proxy-enabled').checked;
  const http    = document.getElementById('proxy-http').value.trim();
  const https_  = document.getElementById('proxy-https').value.trim();
  const model_connection_mode = document.getElementById('proxy-model-mode').value;
  if ((model_connection_mode === 'auto' || model_connection_mode === 'proxy') && !/^https?:\/\//i.test(http)) {
    toast(t('status.proxy.model_need_url', '自动/代理模式需要有效的 HTTP 代理地址'), 'err');
    return;
  }
  try {
    await api('PUT', '/proxy', { enabled, http, https: https_, model_connection_mode });
    _updateProxyBadge(enabled);
    _syncProxyModelHint();
    toast(t('status.proxy.saved', '代理配置已保存并热重载'), 'ok');
  } catch(e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message}), 'err');
  }
}

// ══════════════════════════════════════════════════════════
//  Tool registry (read-only diagnostics, shown in status page)
// ══════════════════════════════════════════════════════════
async function loadToolRegistry() {
  const el = document.getElementById('tool-registry-list');
  if (!el) return;
  el.innerHTML = `<div class="loading">${escapeHtml(t('common.loading', '加载中…'))}</div>`;
  try {
    const d = await api('GET', '/tools/registry');
    const tools = d.tools || [];
    if (!tools.length) {
      el.innerHTML = `<div class="empty">${escapeHtml(t('status.tools.empty', '无已注册工具'))}</div>`;
      return;
    }
    const rows = tools.map(t =>
      `<tr>
        <td><strong>${escapeHtml(t.name)}</strong></td>
        <td style="color:var(--muted);font-size:12px">${escapeHtml(t.description || '')}</td>
      </tr>`
    ).join('');
    el.innerHTML = `<div class="tbl-wrap"><table>
      <thead><tr><th>${escapeHtml(t('status.tools.name', '工具'))}</th><th>${escapeHtml(t('status.tools.description', '描述'))}</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
  } catch(e) {
    el.innerHTML = `<div class="empty">${escapeHtml(t('status.tools.load_error', '加载失败：{error}', {error: e.message}))}</div>`;
  }
}


// Close modal on backdrop click
document.querySelectorAll('.modal-backdrop').forEach(bd => {
  bd.addEventListener('click', e => {
    if (e.target !== bd) return;
    if (bd.id === 'at-success-modal') { closeAtSuccessModal(); return; }
    bd.classList.remove('open');
  });
});

// ══════════════════════════════════════════════════════════
//  Token 管理（Brief 22：whoami / profiles / create / rotate / disable-enable）
// ══════════════════════════════════════════════════════════
let _atProfiles = {};
let _atWhoamiLabel = '';
let _atSuccessLabel = '';
let _atSuccessToken = '';

const _AT_LOCATION_BY_LABEL = {
  'desktop-main':   'PresenceKit-desktop/config/client.local.json → adminToken',
  'mobile-main':    '手机 app 系统设置 → Token 弹窗',
  'sensor-service': '历史已退役；确认无调用后可停用或删除',
  'watch-main':     'Watch 端配置',
  'esp32-device':   '固件配置（firmware/，烧录前写入）',
  'admin-panel':    '浏览器面板登录框（localStorage qq_admin_key）',
};

function _atErrMsg(e) {
  const m = /HTTP \d+: (.*)/s.exec(e.message || '');
  if (!m) return e.message || String(e);
  try { return JSON.parse(m[1]).detail || m[1]; } catch { return m[1]; }
}

// ── 通道开关（Brief 93 §4；复用 /settings/feature-flags，读写 qq.enabled / mail.enabled）──
const CHANNEL_TOGGLES = {
  qq:   { label: 'QQ 通道' },
  mail: { label: '邮件通道' },
};

async function loadChannelToggles() {
  const el = document.getElementById('ch-toggle-body'); if (!el) return;
  el.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const d = await api('GET', '/settings/feature-flags');
    const flags = d.flags || {};
    el.innerHTML = Object.entries(CHANNEL_TOGGLES).map(([name, meta]) => {
      const item = flags[name] || { enabled: false };
      return `<label class="checkbox-row" style="gap:9px;padding:9px 10px;border:1px solid var(--border);border-radius:6px;display:inline-flex;margin-right:10px">
        <input type="checkbox" data-channel-toggle="${name}" ${item.enabled ? 'checked' : ''} data-change-action="saveChannelToggleInput" data-action-args='["${name}"]'>
        <span>${meta.label}${item.restart_required ? ' <small style="color:var(--muted)">（重启后生效）</small>' : ''}</span>
      </label>`;
    }).join('');
    bindPageActions(el);
  } catch (e) { el.innerHTML = `<div class="empty">加载失败: ${e.message}</div>`; }
}

function saveChannelToggleInput(input, name) {
  return saveChannelToggle(name, Boolean(input?.checked));
}

async function saveChannelToggle(name, enabled) {
  const meta = CHANNEL_TOGGLES[name];
  try {
    const result = await api('PUT', '/settings/feature-flags', { flags: { [name]: enabled } });
    const restartRequired = (result.restart_required || []).includes(name);
    toast(t('dynamic.channel.saved', '{label}已{state}{restart}', {
      label: t('flag.' + name, meta.label),
      state: t(enabled ? 'dynamic.channel.on' : 'dynamic.channel.off', enabled ? '开启' : '关闭'),
      restart: restartRequired ? t('dynamic.channel.restart_suffix', '，重启后生效') : '',
    }), 'ok');
  } catch (e) {
    toast(e.message, 'err');
    loadChannelToggles();
  }
}

async function loadAuthTokens() {
  const body = document.getElementById('at-table-body');
  body.innerHTML = '<div class="loading">加载中…</div>';
  try {
    const [whoami, tokensResp, profilesResp] = await Promise.all([
      api('GET', '/auth/whoami'),
      api('GET', '/auth/tokens'),
      api('GET', '/auth/profiles'),
    ]);
    _atWhoamiLabel = whoami.label;
    _atProfiles = profilesResp.profiles || {};
    const legacyIdentity = document.getElementById('at-whoami');
    if (legacyIdentity) legacyIdentity.textContent = `当前身份: ${whoami.label}`;
    _renderAuthCapabilitySummary(whoami);
    _renderAuthTokensTable(tokensResp.tokens || []);
  } catch (e) {
    body.innerHTML = `<div class="empty">加载失败: ${_atErrMsg(e)}</div>`;
    const summary = document.getElementById('at-capability-summary');
    if (summary) summary.innerHTML = `<div class="admin-error-panel">身份与 scope 读取失败：${escapeHtml(_atErrMsg(e))}</div>`;
  }
}

function _renderAuthCapabilitySummary(whoami) {
  const el = document.getElementById('at-capability-summary');
  if (!el) return;
  const scopes = [...new Set(whoami.scopes || [])].sort();
  const profile = Object.entries(_atProfiles).find(([, values]) =>
    values.length === scopes.length && values.every(scope => scopes.includes(scope))
  )?.[0] || 'custom scopes';
  el.innerHTML = `<div class="admin-field-grid admin-field-grid-single">
    <div><div class="admin-source-hint">当前身份</div><strong>${escapeHtml(whoami.label || 'unknown')}</strong></div>
    <div><div class="admin-source-hint">Profile</div><strong>${escapeHtml(profile)}</strong></div>
    <div><div class="admin-source-hint">Scopes</div><div class="admin-scope-list">${scopes.length ? scopes.map(scope => `<span class="badge badge-accent">${escapeHtml(scope)}</span>`).join(' ') : '无 scope'}</div></div>
  </div>`;
}

function _renderAuthTokensTable(tokens) {
  const body = document.getElementById('at-table-body');
  const rows = [];

  rows.push(`
    <tr title="修改：config.yaml 的 admin.secret_key，或环境变量 YEXUAN_ADMIN_SECRET（env 优先）">
      <td><strong>legacy-admin</strong></td>
      <td>admin</td>
      <td><span class="badge badge-accent">◆ break-glass</span></td>
      <td>—</td>
      <td>—</td>
      <td></td>
    </tr>
  `);

  for (const t of tokens) {
    const isSelf = t.label === _atWhoamiLabel;
    const statusBadge = t.disabled
      ? '<span class="badge">○ disabled</span>'
      : '<span class="badge badge-success">● active</span>';
    const scopesText = (t.scopes || []).join(', ');
    const scopesShort = scopesText.length > 30 ? scopesText.slice(0, 30) + '…' : scopesText;
    const rawLabel = String(t.label || '');
    const safeLabel = escapeHtml(rawLabel);
    const safeScopes = escapeHtml(scopesText);
    rows.push(`
      <tr>
        <td>${safeLabel}${isSelf ? ' <span class="badge badge-warn" title="这是你当前登录使用的 token">当前</span>' : ''}</td>
        <td title="${safeScopes}">${escapeHtml(scopesShort)}</td>
        <td>${statusBadge}</td>
        <td>${t.created_at ? t.created_at.slice(0, 10) : '—'}</td>
        <td><span class="badge">${t.hash_prefix}</span></td>
        <td style="white-space:nowrap">
          <button class="btn btn-ghost btn-sm" data-action="confirmRotateToken" data-action-args='${escapeHtml(JSON.stringify([rawLabel]))}'>Rotate</button>
          <button class="btn btn-ghost btn-sm" data-action="confirmToggleToken" data-action-args='${escapeHtml(JSON.stringify([rawLabel, !t.disabled]))}'>${t.disabled ? 'Enable' : 'Disable'}</button>
          <button class="btn btn-ghost btn-sm" data-action="copyAtLabel" data-action-args='${escapeHtml(JSON.stringify([rawLabel]))}'>Copy Label</button>
        </td>
      </tr>
    `);
  }

  body.innerHTML = `<div class="tbl-wrap"><table>
    <tr><th>Label</th><th>Scopes</th><th>Status</th><th>Created</th><th>Hash</th><th></th></tr>
    ${rows.join('')}
  </table></div>`;
  bindPageActions(body);
}

function copyAtLabel(label) {
  navigator.clipboard.writeText(label).then(() => toast('已复制 label')).catch(() => toast('复制失败', 'err'));
}

// ── Create ──
function openCreateTokenModal() {
  document.getElementById('at-create-label').value = '';
  document.getElementById('at-create-err').textContent = '';
  const sel = document.getElementById('at-create-profile');
  sel.innerHTML = Object.keys(_atProfiles).map(p => `<option value="${p}">${p}</option>`).join('');
  renderAtCreateScopesHint();
  const modal = document.getElementById('at-create-modal');
  bindPageActions(modal);
  AdminModal.open(modal, closeCreateTokenModal);
}
function closeCreateTokenModal() {
  AdminModal.close(document.getElementById('at-create-modal'));
}
function renderAtCreateScopesHint() {
  const profile = document.getElementById('at-create-profile').value;
  const scopes = _atProfiles[profile] || [];
  document.getElementById('at-create-scopes-hint').textContent = scopes.length ? `包含 scope: ${scopes.join(', ')}` : '';
}
async function submitCreateToken() {
  const label = document.getElementById('at-create-label').value.trim();
  const profile = document.getElementById('at-create-profile').value;
  const errEl = document.getElementById('at-create-err');
  if (!/^[a-z0-9-]{1,32}$/.test(label)) {
    errEl.textContent = 'label 须匹配 ^[a-z0-9-]{1,32}$';
    return;
  }
  try {
    const resp = await api('POST', '/auth/tokens', { label, profile });
    closeCreateTokenModal();
    showAtSuccessModal(resp.label, resp.token);
    loadAuthTokens();
  } catch (e) {
    errEl.textContent = _atErrMsg(e);
  }
}

// ── 通用确认弹窗（Rotate / Disable-Enable） ──
function _openAtConfirm(title, bodyText, onConfirm, destructive = true) {
  document.getElementById('at-confirm-title').textContent = title;
  document.getElementById('at-confirm-body').textContent = bodyText;
  const btn = document.getElementById('at-confirm-btn');
  btn.classList.toggle('btn-danger', destructive);
  btn.classList.toggle('btn-primary', !destructive);
  btn.onclick = async () => {
    closeAtConfirmModal();
    await onConfirm();
  };
  const modal = document.getElementById('at-confirm-modal');
  bindPageActions(modal);
  AdminModal.open(modal, closeAtConfirmModal);
}
function closeAtConfirmModal() {
  AdminModal.close(document.getElementById('at-confirm-modal'));
}

function confirmRotateToken(label) {
  let body = t('dynamic.tokens.rotate_warning_1', '⚠️ 将立即使旧 Token 失效。') + '\n\n' +
    t('dynamic.tokens.rotate_warning_2', '持有旧 token 的设备会开始认证失败（401），') + '\n' +
    t('dynamic.tokens.rotate_warning_3', '连续失败会触发 429 限速（重启后端可立即解除）。') + '\n' +
    t('dynamic.tokens.rotate_warning_4', '请在 Rotate 后尽快更新对应设备的配置。');
  if (label === _atWhoamiLabel) {
    body += '\n\n' + t('dynamic.tokens.current_operation_warning', '⚠️ 这是你当前登录面板使用的 token，操作后你需要用新值/break-glass 重新登录');
  }
  _openAtConfirm(`Rotate ${label}`, body, async () => {
    try {
      const resp = await api('POST', `/auth/tokens/${encodeURIComponent(label)}/rotate`);
      showAtSuccessModal(resp.label, resp.token);
      loadAuthTokens();
    } catch (e) {
      toast(`Rotate 失败: ${_atErrMsg(e)}`, 'err');
    }
  });
}

function confirmToggleToken(label, disabled) {
  const verb = disabled ? 'Disable' : 'Enable';
  let body = disabled
    ? t('dynamic.tokens.disable_warning', '停用后该 token 立即认证失败（401），持有它的设备需要用新 token 或重新 Enable 才能恢复。')
    : t('dynamic.tokens.enable_warning', '重新启用后该 token 立即恢复可用。');
  if (label === _atWhoamiLabel) {
    body += '\n\n' + t('dynamic.tokens.current_operation_warning', '⚠️ 这是你当前登录面板使用的 token，操作后你需要用新值/break-glass 重新登录');
  }
  _openAtConfirm(`${verb} ${label}`, body, async () => {
    try {
      await api('PATCH', `/auth/tokens/${encodeURIComponent(label)}`, { disabled });
      toast(t(disabled ? 'dynamic.tokens.disabled_state' : 'dynamic.tokens.enabled_state', disabled ? '{label} 已停用' : '{label} 已启用', {label}));
      loadAuthTokens();
    } catch (e) {
      toast(`${verb} 失败: ${_atErrMsg(e)}`, 'err');
    }
  }, disabled);
}

// ── 成功弹窗（Create / Rotate 共用；明文仅显示一次） ──
function showAtSuccessModal(label, token) {
  _atSuccessLabel = label;
  _atSuccessToken = token;
  document.getElementById('at-success-token').textContent = token;
  const modal = document.getElementById('at-success-modal');
  bindPageActions(modal);
  AdminModal.open(modal, closeAtSuccessModal);
}
function copyAtToken() {
  navigator.clipboard.writeText(_atSuccessToken).then(() => toast('已复制 Token')).catch(() => toast('复制失败', 'err'));
}
function copyAtPasswordEntry() {
  const location = _AT_LOCATION_BY_LABEL[_atSuccessLabel] || '待填写';
  const line = `  ${_atSuccessLabel}: { token: "${_atSuccessToken}", 配置位置: "${location}" }`;
  navigator.clipboard.writeText(line).then(() => toast('已复制密码本条目')).catch(() => toast('复制失败', 'err'));
}
function closeAtSuccessModal() {
  if (!confirm('已保存好了吗？关闭后无法再查看')) return;
  document.getElementById('at-success-token').textContent = '';
  AdminModal.close(document.getElementById('at-success-modal'));
  _atSuccessToken = '';
  _atSuccessLabel = '';
}

// ══════════════════════════════════════════════════════════
//  模型路由（model-presets）
// ══════════════════════════════════════════════════════════
let _featureFlags = {};
async function loadFeatureFlags() {
  const el = document.getElementById('feature-flags-grid'); if (!el) return;
  try { const d = await api('GET', '/settings/feature-flags'); _featureFlags = d.flags || {};
    el.innerHTML = Object.entries(_featureFlags).map(([name, item]) => `<label class="checkbox-row" style="gap:9px;padding:9px 10px;border:1px solid var(--border);border-radius:6px"><input type="checkbox" data-feature-flag="${name}" ${item.enabled ? 'checked' : ''}><span>${escapeHtml(t('flag.' + name, item.label))}<small style="display:block;color:var(--muted)">${name}${item.restart_required ? ` ${escapeHtml(t('dynamic.tokens.restart_effect', '（重启后生效）'))}` : ''}</small>${name === 'visual_perception' ? `<small style="display:block;color:var(--warning,#c77)">${escapeHtml(t('flag.visual_perception_hint', '此闸打开后，还需在桌宠客户端「设置→视觉观察」里单独打开本地开关，两处都开才会真正截图'))}</small>` : ''}${['self_management', 'affective_engine'].includes(name) ? `<small style="display:block;color:var(--muted)">${escapeHtml((name === 'affective_engine' ? t('flag.affective_engine_hint', item.description) : item.description) || t('flag.self_management_hint', '关闭后 overlay 休眠、管理网关隐藏；全局工具/自主默认恢复。不删除授权或审计，也不是能力总闸。'))}</small>` : ''}</span></label>`).join('');
    if (_featureFlags.screen_observation) {
      const item = _featureFlags.screen_observation;
      el.innerHTML += `<div style="grid-column:1/-1"><small>${escapeHtml(item.description || '')} (${escapeHtml(item.effective_state || '')})</small><button type="button" data-action="showScreenObservationStatus">${escapeHtml(t('screen.status', 'Screen requests and devices'))}</button><pre id="screen-observation-status" style="white-space:pre-wrap"></pre></div>`;
    }
    bindPageActions(el);
  } catch (e) { el.innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`; }
}
async function showScreenObservationStatus() {
  const el = document.getElementById('screen-observation-status');
  try { el.textContent = JSON.stringify(await api('GET', '/perception/screen/status'), null, 2); }
  catch (e) { el.textContent = e.message; }
}
async function saveFeatureFlags() { const flags = {}; document.querySelectorAll('[data-feature-flag]').forEach(el => flags[el.dataset.featureFlag] = el.checked); try { const result = await api('PUT', '/settings/feature-flags', { flags }); toast(result.message || t('common.saved', '已保存'), result.reload_status === 'restart_required' ? 'err' : 'ok'); loadFeatureFlags(); } catch (e) { toast(e.message, 'err'); } }
