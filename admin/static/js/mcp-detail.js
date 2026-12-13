// MCP detail presentation, form drafts, and explicit editor actions.

const _mcpRenderedValues = new WeakMap();
const _mcpPendingRefreshDraft = new Map();

function _mcpControlValue(input) { return input.type === 'checkbox' ? input.checked : input.value; }

function _mcpDraftKey(input) {
  return input.id || JSON.stringify([input.dataset.mcpServer ?? input.dataset.mcpDomainChoice, input.value, input.hasAttribute('data-mcp-domain-choice')]);
}

function _mcpCardControls(root) {
  return [...root.querySelectorAll('input[id], select[id], input[data-mcp-server], input[data-mcp-domain-choice]')];
}

function _mcpRememberDraft(root) {
  for (const input of _mcpCardControls(root)) {
    const key = _mcpDraftKey(input);
    const value = _mcpControlValue(input);
    if (_mcpRenderedValues.has(input) && value !== _mcpRenderedValues.get(input)) {
      _mcpPendingRefreshDraft.set(key, {value, server: input.closest('[data-mcp-server-card]')?.dataset.mcpServerCard});
    } else {
      _mcpPendingRefreshDraft.delete(key);
    }
  }
}

function _mcpRestoreDraft(root, serverNames) {
  for (const [key, entry] of _mcpPendingRefreshDraft) {
    if (!serverNames.has(entry.server)) _mcpPendingRefreshDraft.delete(key);
  }
  for (const input of _mcpCardControls(root)) {
    const current = _mcpControlValue(input);
    _mcpRenderedValues.set(input, current);
    const entry = _mcpPendingRefreshDraft.get(_mcpDraftKey(input));
    if (!entry) continue;
    if (input.type === 'checkbox') input.checked = entry.value;
    else if (input.tagName !== 'SELECT' || [...input.options].some(option => option.value === entry.value)) input.value = entry.value;
  }
}

function _mcpMarkSaved(entries) {
  for (const [input, value] of entries) {
    if (input?.isConnected) _mcpRenderedValues.set(input, value);
  }
}

function _renderMcpServer(server) {
  const runtime = server.runtime || {};
  const tools = runtime.tools || [];
  const allow = new Set(server.allow_tools || []);
  const exposedCount = (server.tool_states || []).filter(tool => tool.session_exposed).length;
  const status = runtime.connected
    ? `<span class="badge badge-success">${escapeHtml(t('mcp.status.connected', '已连接'))}</span>`
    : runtime.last_init_ok === false
      ? `<span class="badge badge-danger">${escapeHtml(t('mcp.status.connection_failed', '连接失败'))}</span>`
      : `<span class="badge badge-warn">${escapeHtml(t('mcp.status.disconnected', '未连接'))}</span>`;
  const initError = runtime.last_init_error ? `<div style="color:var(--danger);font-size:12px;margin-top:6px">${escapeHtml(runtime.last_init_error)}</div>` : '';
  const groups = tools.reduce((out, tool) => {
    const prefix = String(tool.name || '').split('_')[0] || '—';
    (out[prefix] ||= []).push(tool);
    return out;
  }, Object.create(null));
  const grouped = Object.entries(groups).map(([prefix, entries]) => {
    const toolRows = entries.map(tool => {
      const toolName = escapeHtml(tool.name);
      const selected = allow.has(tool.name);
      return '<article class="mcp-tool-row"><label class="checkbox-row"><input type="checkbox" data-mcp-server="' + escapeHtml(server.name) + '" value="' + toolName + '" ' + (selected ? 'checked' : '') + '><code class="i18n-raw">' + toolName + '</code></label>' + _mcpRemoteDescription(tool) + _mcpPolicyControl(server, tool, selected) + _mcpMetadataControl(server, tool) + '<small id="mcp-call-' + escapeHtml(server.name) + '-' + toolName + '" class="mcp-meta">' + escapeHtml(t('mcp.calls.loading', '调用记录加载中…')) + '</small></article>';
    }).join('');
    return '<div class="mcp-tool-group"><h5 class="i18n-raw">' + escapeHtml(prefix) + '</h5><div class="mcp-tool-grid">' + toolRows + '</div></div>';
  }).join('');
  const exposureWarn = exposedCount > 20 ? `<p style="font-size:12px;color:var(--danger);margin:8px 0">${escapeHtml(t('mcp.exposure_warning', '当前会暴露 {count} 个工具，超过单次暴露 ≤20 的安全红线；请收窄白名单或 domain selector。', {count: exposedCount}))}</p>` : '';
  const actionArgs = escapeHtml(JSON.stringify([server.name]));
  const collapsed = !_mcpExpandedServers.has(server.name);
  const collapseArgs = escapeHtml(JSON.stringify([server.name]));
  const saveLabel = escapeHtml(t('mcp.save_reload', '保存并热同步'));
  const reconnectLabel = escapeHtml(t('mcp.reconnect', '重新连接'));
  const deleteLabel = escapeHtml(t('mcp.delete_server', '删除 server'));
  const proxyControl = server.is_local_url
    ? `<span style="font-size:12px;color:var(--muted)">${escapeHtml(t('mcp.proxy_direct', '本地地址：始终直连'))}</span>`
    : `<label class="checkbox-row" style="margin-top:8px"><input type="checkbox" id="mcp-server-use-proxy-${escapeHtml(server.name)}" ${server.use_proxy ? 'checked' : ''}><span>${escapeHtml(t('mcp.proxy_label', '远程 MCP 使用全局代理'))}</span></label>`;
  const presets = (server.tool_presets || []).map(preset => {
    const editArgs = escapeHtml(JSON.stringify([server.name, preset.name]));
    return `<div style="display:flex;gap:6px;align-items:center;margin-top:5px"><code>${escapeHtml(preset.name)}</code><span style="font-size:12px;color:var(--muted)">${preset.tools.length} ${escapeHtml(t('mcp.preset.tools', '个工具'))}</span><button class="btn btn-ghost btn-sm" data-action="editMcpToolPreset" data-action-args="${editArgs}">${escapeHtml(t('common.edit', '修改'))}</button><button class="btn btn-danger btn-sm" data-action="deleteMcpToolPreset" data-action-args="${editArgs}">${escapeHtml(t('common.delete', '删除'))}</button></div>`;
  }).join('');

  const id = escapeHtml(server.name);
  const canReconnect = server.enabled && !runtime.connected;
  const connection = escapeHtml(server.url || server.transport || '—');
  const counts = escapeHtml(t('mcp.detail.tool_counts', '已发现 {discovered} · 已授权 {authorized}', {
    discovered: tools.length, authorized: (server.tool_states || []).filter(tool => tool.authorized).length,
  }));
  const warning = escapeHtml(server.require_local_policy
    ? t('mcp.allowlist.strict_hint', 'Strict mode: an empty allowlist authorizes no tools.')
    : t('mcp.allowlist.legacy_hint', 'Legacy mode: an empty allowlist allows all tools; select the smallest explicit allowlist.'));
  return `<section class="card mcp-server-card" data-mcp-server-card="${id}" data-mcp-presets="${escapeHtml(JSON.stringify(server.tool_presets || []))}">
    <header class="cardhead mcp-card-heading">
      <div class="mcp-server-summary">
        <h4 id="mcp-server-title-${id}" class="i18n-raw">${id}</h4>${status}
        <button type="button" id="mcp-server-toggle-${id}" class="btn btn-ghost btn-sm" data-action="toggleMcpServerCollapsed" data-action-args="${collapseArgs}" aria-controls="mcp-server-body-${id}" aria-expanded="${!collapsed}" aria-describedby="mcp-server-title-${id}">${escapeHtml(t('mcp.detail.manage', '管理'))}</button>
      </div>
      <div class="mcp-actions">
        <button type="button" id="mcp-server-reconnect-${id}" class="btn ${canReconnect ? 'btn-primary' : 'btn-ghost'} btn-sm" data-action="reconnectMcpServer" data-action-args="${actionArgs}">${reconnectLabel}</button>
      </div>
    </header>
    <div class="mcp-server-body mcp-stack" id="mcp-server-body-${id}" data-mcp-server-body ${collapsed ? 'hidden' : ''}>
      <section class="mcp-stack" aria-labelledby="mcp-connection-${id}">
        <h5 id="mcp-connection-${id}">${escapeHtml(t('mcp.detail.connection', '连接'))}</h5>
        <div class="mcp-meta i18n-raw">${connection} · ${escapeHtml(t('mcp.timeout', '超时'))} ${Number(server.tool_timeout_s || 30)}s</div>
        ${initError}
        <label class="checkbox-row"><input type="checkbox" id="mcp-server-enabled-${id}" ${server.enabled ? 'checked' : ''}><span>${escapeHtml(t('common.enable', '启用'))}</span></label>
      </section>
      <details id="mcp-permissions-${id}" class="mcp-fold"><summary>${escapeHtml(t('mcp.detail.permissions', '工具权限'))} <span class="mcp-meta">${counts}</span></summary>
        <div class="mcp-stack mcp-fold-body">
          <p class="${server.require_local_policy ? 'mcp-meta' : 'mcp-warning'}">${warning}</p>
          ${_mcpBulkControls(server, tools.length)}
          ${exposureWarn}
          ${grouped || `<div class="empty">${escapeHtml(t('mcp.no_discovered_tools', '尚未发现工具'))}</div>`}
        </div>
      </details>
      <details id="mcp-presets-${id}" class="mcp-fold"><summary>${escapeHtml(t('mcp.preset.manage', '工具预设'))}</summary>
        <div class="mcp-stack mcp-fold-body">
          ${_mcpPresetButtons(server)}
          ${presets}
          <div class="mcp-actions"><button type="button" class="btn btn-ghost btn-sm" data-action="createMcpToolPreset" data-action-args="${actionArgs}">+ ${escapeHtml(t('mcp.preset.create', '新增预设'))}</button></div>
        </div>
      </details>
      <details id="mcp-advanced-${id}" class="mcp-fold"><summary>${escapeHtml(t('mcp.detail.advanced', '高级设置'))}</summary>
        <div class="mcp-stack mcp-fold-body">${proxyControl}
          ${Object.keys(server.headers || {}).length ? `<div class="mcp-meta">${escapeHtml(t('mcp.headers', '请求头'))}：${escapeHtml(Object.keys(server.headers).join(', '))}</div>` : ''}
          ${_mcpMetadataMappingControls(server)}
        </div>
      </details>
      <div class="mcp-actions"><button type="button" id="mcp-server-save-${id}" class="btn ${canReconnect ? 'btn-ghost' : 'btn-primary'} btn-sm" data-action="saveMcpServer" data-action-args="${actionArgs}">${saveLabel}</button></div>
      <details id="mcp-danger-${id}" class="mcp-fold mcp-danger"><summary>${escapeHtml(t('mcp.detail.danger', '危险操作'))}</summary>
        <div class="mcp-actions mcp-fold-body"><button type="button" class="btn btn-danger btn-sm" data-action="deleteMcpServer" data-action-args="${actionArgs}">${deleteLabel}</button></div>
      </details>
    </div>
  </section>`;
}

function _openMcpPresetDialog(name, oldName = '') {
  const dialog = document.getElementById('mcp-preset-dialog');
  const form = document.getElementById('mcp-preset-form');
  if (!dialog || dialog.open) return;
  const presets = _mcpPresetsFromCard(name);
  const preset = presets.find(item => item.name === oldName);
  if (oldName && !preset) return;
  const tools = _mcpConsoleData?.servers?.find(server => server.name === name);
  const selected = new Set(preset ? preset.tools : _mcpServerTools(name));
  const candidates = new Set([...(tools?.runtime?.tools || []).map(tool => tool.name), ...selected]);
  const input = document.getElementById('mcp-preset-name');
  const error = document.getElementById('mcp-preset-error');
  dialog.dataset.mcpServer = name;
  dialog.dataset.mcpOldName = oldName;
  dialog.dataset.revision = tools?.preset_revision || '';
  const submit = form.querySelector('[type="submit"]');
  submit.dataset.i18n = 'mcp.preset.save_only';
  submit.textContent = t('mcp.preset.save_only','仅保存预设');
  document.getElementById('mcp-preset-title').textContent = oldName ? t('common.edit', '修改') + ' · ' + t('mcp.preset.manage', '工具预设') : t('mcp.preset.create', '新增预设');
  document.getElementById('mcp-preset-tools').innerHTML = [...candidates].map(tool =>
    '<label class="checkbox-row"><input type="checkbox" value="' + escapeHtml(tool) + '" ' + (selected.has(tool) ? 'checked' : '') + '><code class="i18n-raw">' + escapeHtml(tool) + '</code></label>',
  ).join('') || '<span class="mcp-meta">' + escapeHtml(t('mcp.detail.no_tools', '无工具')) + '</span>';
  input.value = oldName;
  error.hidden = true;
  if (!form.dataset.mcpBound) {
    form.dataset.mcpBound = 'true';
    form.addEventListener('submit', _submitMcpPresetDialog);
    dialog.addEventListener('cancel', event => { if (dialog.dataset.mcpSaving) event.preventDefault(); });
  }
  dialog.showModal();
}

function closeMcpPresetDialog() {
  const dialog = document.getElementById('mcp-preset-dialog');
  if (dialog?.open && !dialog.dataset.mcpSaving) dialog.close();
}

async function _submitMcpPresetDialog(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const dialog = form.closest('dialog');
  if (dialog.dataset.mcpSaving) return;
  const server = dialog.dataset.mcpServer;
  const oldName = dialog.dataset.mcpOldName;
  const input = document.getElementById('mcp-preset-name');
  const error = document.getElementById('mcp-preset-error');
  const name = input.value.trim();
  const tools = [...form.querySelectorAll('#mcp-preset-tools input:checked')].map(item => item.value);
  if (!name) {
    error.textContent = t('mcp.detail.preset_required', '请填写预设名称。');
    error.hidden = false;
    input.focus();
    return;
  }
  const presets = _mcpPresetsFromCard(server);
  const index = oldName ? presets.findIndex(item => item.name === oldName) : presets.length;
  const submit = form.querySelector('[type="submit"]');
  const cancel = form.querySelector('[data-action="closeMcpPresetDialog"]');
  dialog.dataset.mcpSaving = 'true';
  submit.disabled = cancel.disabled = true;
  error.hidden = true;
  try {
    if (index < 0) throw new Error(t('mcp.detail.preset_missing', '此预设已不存在。'));
    presets[index] = {name, tools};
    // Saving a preset does not select it or grant its permissions.
    const trigger = document.getElementById('mcp-server-toggle-' + server);
    const result = await api('PATCH', '/settings/mcp/' + encodeURIComponent(server), {
      tool_presets: presets, preset_revision: dialog.dataset.revision || undefined,
    });
    dialog.close();
    trigger?.focus({preventScroll:true});
    await loadMcpPage();
    _mcpPresetReceipt(result, oldName ? t('mcp.preset.updated', '工具预设已更新') : t('mcp.preset.created', '工具预设已保存'));
  } catch (e) {
    error.textContent = e.message;
    error.hidden = false;
  } finally {
    delete dialog.dataset.mcpSaving;
    submit.disabled = cancel.disabled = false;
  }
}

function createMcpToolPreset(name) { _openMcpPresetDialog(name); }
function editMcpToolPreset(name, oldName) { _openMcpPresetDialog(name, oldName); }

async function saveMcpEnabled() {
  const checkbox = document.getElementById('mcp-enabled');
  try {
    const result = await api('PATCH', '/settings/mcp', { enabled: checkbox.checked });
    if (checkbox && result && typeof result.enabled === 'boolean') {
      checkbox.checked = result.enabled;
      _mcpRenderedValues.set(checkbox, result.enabled);
    }
    toast(t('mcp.enabled_saved', 'MCP 总开关已热同步'), 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

function _mcpSyncImportActions() {
  const test = document.getElementById('mcp-import-test');
  const save = document.getElementById('mcp-import-save');
  if (!test || !save) return;
  const busy = test.dataset.mcpBusy || save.dataset.mcpBusy;
  test.disabled = !!busy;
  save.disabled = !!busy || !_mcpImport;
  test.classList.toggle('btn-primary', !_mcpImport);
  test.classList.toggle('btn-ghost', !!_mcpImport);
  save.classList.toggle('btn-primary', !!_mcpImport);
  save.classList.toggle('btn-ghost', !_mcpImport);
}

function _mcpSameImportDraft(draft) {
  try { return JSON.stringify(draft) === JSON.stringify(_mcpDraftFromForm()); }
  catch (_) { return false; }
}

function _mcpInvalidateImportIfChanged() {
  if (!_mcpImport || _mcpSameImportDraft(_mcpImport.draft)) return;
  _mcpImport = null;
  _mcpSyncImportActions();
  const out = document.getElementById('mcp-import-result');
  if (out) { out.className = 'mcp-warning'; out.textContent = t('mcp.detail.test_again', '连接设置已修改，请重新测试。'); }
}

async function testMcpImport() {
  const out = document.getElementById('mcp-import-result');
  const test = document.getElementById('mcp-import-test');
  const save = document.getElementById('mcp-import-save');
  if (!out || !test || test.dataset.mcpBusy || save.dataset.mcpBusy) return;
  const previous = _mcpImport;
  const previousSelection = [...out.querySelectorAll('[data-mcp-import-tool]:checked')].map(item => item.dataset.mcpImportTool);
  _mcpImport = null;
  test.dataset.mcpBusy = 'true';
  _mcpSyncImportActions();
  try {
    const draft = _mcpDraftFromForm();
    out.className = 'loading';
    out.textContent = t('mcp.test_loading', '连接测试中…');
    const data = await api('POST', '/settings/mcp/test', draft);
    if (!_mcpSameImportDraft(draft)) {
      out.className = 'mcp-warning';
      out.textContent = t('mcp.detail.test_again', '连接设置已修改，请重新测试。');
      return;
    }
    _mcpImport = { draft, tools: data.tools || [] };
    const count = _mcpImport.tools.length;
    const warning = count > 20 ? '<p class="mcp-warning">' + escapeHtml(t('mcp.test_warning', '发现 {count} 个工具，超过单次暴露 ≤20 的安全红线；请只勾选必要工具。', {count})) + '</p>' : '';
    out.className = 'mcp-stack';
    out.innerHTML = '<p class="mcp-success">' + escapeHtml(t('mcp.detail.test_ready', '连接成功 · 发现 {count} 个工具', {count})) + '</p>' + warning +
      (count ? '<fieldset class="mcp-editor-fieldset"><legend>' + escapeHtml(t('mcp.detail.select_tools', '选择要授权的工具')) + '</legend>' + _mcpGroupTools(_mcpImport.tools) + '</fieldset>' : '');
    if (previous && JSON.stringify(previous.draft) === JSON.stringify(draft)) {
      for (const item of out.querySelectorAll('[data-mcp-import-tool]')) item.checked = previousSelection.includes(item.dataset.mcpImportTool);
    }
  } catch (e) { out.className = 'mcp-error'; out.textContent = e.message; }
  finally { delete test.dataset.mcpBusy; _mcpSyncImportActions(); }
}

async function importMcpServer() {
  const out = document.getElementById('mcp-import-result');
  const save = document.getElementById('mcp-import-save');
  if (!_mcpImport || !out || !save || save.dataset.mcpBusy) return;
  _mcpInvalidateImportIfChanged();
  if (!_mcpImport) return;
  const allow = [...out.querySelectorAll('[data-mcp-import-tool]:checked')].map(el => el.dataset.mcpImportTool);
  const draft = _mcpImport.draft;
  save.dataset.mcpBusy = 'true';
  _mcpSyncImportActions();
  try {
    const result = await api('POST', '/settings/mcp/import', { ...draft, allow_tools: allow });
    toast(_mcpReloadToastText(result.reload_status, {
      reloaded: t('mcp.imported', 'MCP server 已导入，已采用默认本地策略'),
      connectionFailed: t('mcp.import_connection_failed', 'MCP server 已导入并重载，但未能连接'),
      restartRequired: t('mcp.import_restart_required', 'MCP server 已导入，需要重启服务'),
    }), _mcpReloadToastKind(result.reload_status));
    _mcpImport = null;
    out.className = '';
    out.replaceChildren();
    await loadMcpPage();
  } catch (e) { toast(e.message, 'err'); }
  finally { delete save.dataset.mcpBusy; _mcpSyncImportActions(); }
}
