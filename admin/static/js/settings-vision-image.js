const _visionConnections = {general: null, ocr: null};
let _imagePresetCatalog = {presets: {}, routes: {}, purposes: [], synthesized: true};
let _editingImagePreset = null;
const IMAGE_PURPOSE_LABELS = {
  chat_upload: () => t('settings_center.image_upload_purpose', '图片上传用途'),
  life_diet: () => t('routing.life_diet', '生活记录 · 饮食'),
  life_cart: () => t('routing.life_cart', '生活记录 · 购物车'),
  life_bill: () => t('routing.life_ocr', '生活记录 · 账单'),
  phone_automation: () => t('routing.phone_automation', '手机自动化'),
  video_call: () => '视频电话 · 周期观察',
  video_call_tool: () => '视频电话 · 按需查看',
  computer_use: () => t('routing.computer_use', 'Computer Use · Windows 视觉定位'),
  screen: () => t('routing.screen_purpose', '屏幕截图 · 影子观察、按需看屏幕、手机自动化'),
  artifact_vision: () => t('g2.08.inspection', '产物与沙盒截图视觉检查'),
};
const CAMERA_PURPOSES = ['video_call', 'video_call_tool'];
// phone_automation is not listed: phone automation now follows the screen route,
// so the old row would be a control with no consumer.
const IMAGE_ROUTE_GROUPS = [
  {id: 'camera', label: () => t('routing.group.camera', '摄像头'), purposes: ['video_call', 'video_call_tool']},
  {id: 'screen', label: () => t('routing.group.screen', '屏幕'), purposes: ['screen']},
  {id: 'computer-use', label: () => t('routing.computer_use', 'Computer Use · Windows 视觉定位'), purposes: ['computer_use']},
  {id: 'other', label: () => t('routing.group.other', '其他'), purposes: ['chat_upload', 'life_diet', 'life_cart', 'life_bill', 'artifact_vision']},
];
const IMAGE_ROUTE_PURPOSES = IMAGE_ROUTE_GROUPS.flatMap(group => group.purposes);
const FALLBACK_PURPOSES = ['screen', 'chat_upload'];
function toggleVisionEditor(id) {
  const editor = document.getElementById(id);
  editor.hidden = !editor.hidden;
  if (!editor.hidden) editor.querySelector('input,select,button')?.focus();
}
function _imagePresetReady(preset) {
  if (!preset) return false;
  if (preset.kind === 'ocr') return !!preset.ready;
  return preset.enabled !== false && preset.model && preset.base_url;
}
function renderImageConnections() {
  const root = document.getElementById('vision-connections-body');
  if (!root) return;
  const presets = _imagePresetCatalog.presets || {};
  const names = Object.keys(presets);
  if (!names.length) {
    root.innerHTML = `<tr><td colspan="7">${t('routing.load_unavailable','尚未读取或读取失败')}</td></tr>`;
    return;
  }
  root.innerHTML = names.map(name => {
    const d = presets[name] || {};
    const ready = _imagePresetReady(d);
    const kindLabel = d.kind === 'ocr' ? 'OCR' : t('routing.kind.vision', '视觉理解');
    return `<tr><td data-i18n-skip>${escapeHtml(name)}</td><td>${escapeHtml(kindLabel)}</td><td>${escapeHtml(d.provider || '—')}</td><td data-i18n-skip>${escapeHtml(d.model || '—')}</td><td>${d.is_local ? `<span class="badge" title="${escapeHtml(t('routing.is_local_badge_title','已手动标记为本地模型'))}">${escapeHtml(t('routing.is_local_badge','本地'))}</span>` : `<span style="opacity:.6">${escapeHtml(t('routing.is_cloud_badge','云端'))}</span>`}</td><td>${ready ? t('routing.ready_unchecked','已配置 · 未测试') : t('routing.not_ready','未配置或未启用')}</td><td><div class="pk-row-center-wrap-md"><button class="btn btn-ghost btn-sm" data-action="editImagePreset" data-action-args='${JSON.stringify([name])}'>${t('common.edit','编辑')}</button><button class="btn btn-ghost btn-sm" data-action="testImageConnection" data-action-args='${JSON.stringify([name])}' ${ready ? '' : 'disabled'}>${t('routing.test_saved','测试已保存连接')}</button><button class="btn btn-ghost btn-sm" data-action="deleteImagePreset" data-action-args='${JSON.stringify([name])}'>${t('common.delete','删除')}</button><span id="vision-test-${escapeHtml(name)}" role="status"></span></div></td></tr>`;
  }).join('');
  bindPageActions(root);
  renderImageRoutes();
}
function renderImageRoutes() {
  const root = document.getElementById('image-routes-body');
  if (!root) return;
  const presets = _imagePresetCatalog.presets || {};
  const names = Object.keys(presets);
  const routes = _imagePresetCatalog.routes || {};
  const fallbacks = _imagePresetCatalog.fallbacks || {};
  const renderRow = purpose => {
    const inspection = purpose === 'artifact_vision'
      ? (_imagePresetCatalog.purposes || []).find(row => row.purpose === purpose) : null;
    const selected = inspection?.inherited ? '' : routes[purpose] || '';
    const camera = CAMERA_PURPOSES.includes(purpose);
    const computerUse = purpose === 'computer_use';
    const available = computerUse ? names.filter(name => presets[name]?.computer_use_ready === true || name === selected)
      : camera ? names.filter(name => presets[name]?.camera_ready === true || name === selected)
      : inspection || purpose === 'screen' ? names.filter(name => (presets[name] || {}).kind === 'vision') : names;
    const offOption = computerUse ? `<option value="">${t('routing.computer_use_off', '关闭 · 仅使用 UIA')}</option>`
      : camera ? '<option value="">关闭 · 未指定摄像头连接</option>'
      : purpose === 'screen' ? `<option value="">${t('routing.screen_off', '关闭 · 不分析屏幕截图')}</option>` : '';
    const inherit = inspection ? t('g2.08.inherit', '跟随上级：{connection}', {
      connection:inspection.inherit_connection || '—',
    }) : '';
    const oldOff = inspection && !inspection.inherited && !available.includes(selected);
    const options = (oldOff ? '<option disabled selected value="@off">' + escapeHtml(t('g2.08.off','当前未启用')) + '</option>' : '')
      + (inspection ? '<option value="">' + escapeHtml(inherit) + '</option>' : offOption)
      + available.map(name => `<option value="${escapeHtml(name)}" ${name === selected ? 'selected' : ''} data-i18n-skip>${escapeHtml(name)}</option>`).join('');
    let fallbackCell = '';
    if (FALLBACK_PURPOSES.includes(purpose)) {
      const chosen = fallbacks[purpose] || '';
      const fallbackOptions = `<option value="">${t('routing.fallback.none', '无备用连接')}</option>`
        + available.filter(name => name !== selected && (purpose !== 'chat_upload' || (presets[name].kind === 'vision' && presets[name].is_local))).map(name => `<option value="${escapeHtml(name)}" ${name === chosen ? 'selected' : ''} data-i18n-skip>${escapeHtml(name)}</option>`).join('');
      fallbackCell = `<div><label>${t('routing.fallback.connection', '备用连接')} <select id="image-fallback-${purpose}">${fallbackOptions}</select></label></div>`;
    }
    if (purpose === 'chat_upload') {
      const native = _imagePresetCatalog.chat_native !== false;
      const index = _imagePresetCatalog.chat_index === true;
      const policy = _imagePresetCatalog.purposes?.find(row => row.purpose === purpose)?.native_policy;
      const reason = ['ocr', 'local_only', 'conditional', 'disabled'].includes(policy)
        ? t('vision.chat.policy.' + policy) : '';
      fallbackCell += `<div><label><input id="chat-native" type="checkbox" data-initial="${native}" ${native ? 'checked' : ''}> ${escapeHtml(t('vision.chat.prefer'))}</label></div>
        <div><label><input id="chat-index" type="checkbox" data-initial="${index}" ${index ? 'checked' : ''}> ${escapeHtml(t('vision.chat.index'))}</label></div><small>${escapeHtml(reason)}</small>`;
    }
    const visionState = computerUse ? (_imagePresetCatalog.purposes || []).find(row => row.purpose === purpose) : null;
    const visionSummary = visionState ? [visionState.transport_mode, visionState.blocking_reason]
      .filter(Boolean).map(value => t('computer_use.vision.' + value, value)).join(' · ') : '';
    return `<tr><td>${escapeHtml(IMAGE_PURPOSE_LABELS[purpose] ? IMAGE_PURPOSE_LABELS[purpose]() : purpose)}</td><td><select id="image-route-${purpose}">${options}</select>${fallbackCell}${visionSummary ? ` <small>${escapeHtml(visionSummary)}</small>` : ''}</td></tr>`;
  };
  root.innerHTML = IMAGE_ROUTE_GROUPS.map(group =>
    `<tr class="image-route-group"><th colspan="2" scope="colgroup">${escapeHtml(group.label())}</th></tr>`
    + group.purposes.map(renderRow).join('')
  ).join('');
  for (const field of root.querySelectorAll('select')) field.dataset.initial = field.value;
  const chatKind = (presets[routes.chat_upload] || {}).kind;
  const mode = document.getElementById('image-recognition-mode');
  if (mode) mode.value = chatKind === 'ocr' ? 'ocr' : 'vision';
  const state = document.getElementById('image-recognition-state');
  if (state) {
    const chat = presets[routes.chat_upload];
    state.textContent = chat
      ? t('routing.chat_upload_state', '普通聊天图片用途：{connection} · {status}', {
          connection: routes.chat_upload,
          status: _imagePresetReady(chat) ? t('routing.ready_unchecked', '已配置 · 未测试') : t('routing.not_ready', '未配置或未启用'),
        })
      : '';
  }
  const videoState = document.getElementById('vision-video-summary');
  if (videoState) {
    const endpointLabels = {loopback: '本机', trusted_private: '已授权私网', unauthorized_remote: '未授权远程地址'};
    const statusLabels = {not_routed: '未指定', node_offline: '节点离线', model_unavailable: '模型不可用',
      model_service_error: '模型服务异常', loopback_http_required: '端点未获授权', connection_not_ready: '未启用或配置不完整',
      chat_completions_required: '需要 Chat Completions', vision_connection_required: '需要视觉连接'};
    videoState.textContent = (_imagePresetCatalog.camera_states || []).map(row => {
      const label = row.purpose === 'video_call' ? '周期观察' : '按需查看';
      const endpoint = endpointLabels[row.endpoint_type];
      const status = row.effective ? '可发起请求' : (statusLabels[row.blocking_reason] || row.blocking_reason);
      return [label, row.connection, endpoint, status].filter(Boolean).join(' · ');
    }).join(' / ');
  }
}
function _toggleImageKindFields() {
  const kind = document.getElementById('image-preset-kind')?.value || 'vision';
  const vision = document.getElementById('image-vision-fields');
  const ocr = document.getElementById('image-ocr-fields');
  if (vision) vision.hidden = kind !== 'vision';
  if (ocr) ocr.hidden = kind !== 'ocr';
  if (kind === 'ocr') renderOcrProtocol();
  refreshImageLocalHint(false);
}
function _imageEditorAddress() {
  const kind = document.getElementById('image-preset-kind')?.value || 'vision';
  if (kind === 'ocr') {
    return (document.getElementById('ocr-protocol')?.value === 'chat_completions'
      ? document.getElementById('ocr-base-url')?.value : document.getElementById('ocr-endpoint')?.value) || '';
  }
  return document.getElementById('vision-base-url')?.value || '';
}
function _isLoopbackAddress(address) {
  try {
    const host = new URL(String(address || '').trim()).hostname;
    return ['localhost', '127.0.0.1', '[::1]', '::1'].includes(host);
  } catch { return false; }
}
// Loopback inference is only a hint: it seeds the default for new connections and
// warns on mismatch. It never blocks saving and never overrides a stored value.
function refreshImageLocalHint(fromAddressInput) {
  const box = document.getElementById('image-preset-is-local');
  const warn = document.getElementById('image-preset-is-local-warn');
  if (!box) return;
  const address = _imageEditorAddress().trim();
  const loopback = _isLoopbackAddress(address);
  if (fromAddressInput && !_editingImagePreset && !box.dataset.touched) box.checked = loopback;
  let message = '';
  if (address) {
    if (box.checked && !loopback) message = t('routing.is_local_warn_remote', '已勾选本地，但地址不是 localhost / 127.0.0.1。若是局域网自建服务可忽略。');
    else if (!box.checked && loopback) message = t('routing.is_local_warn_loopback', '地址是本机回环，但未勾选本地。若经反向代理转发到云端可忽略。');
  }
  if (warn) { warn.textContent = message; warn.hidden = !message; }
}
function _bindImageLocalHint() {
  const box = document.getElementById('image-preset-is-local');
  if (box && !box.dataset.bound) {
    box.addEventListener('change', () => { box.dataset.touched = 'true'; refreshImageLocalHint(false); });
    box.dataset.bound = 'true';
  }
  for (const id of ['vision-base-url', 'ocr-base-url', 'ocr-endpoint']) {
    const el = document.getElementById(id);
    if (el && !el.dataset.localBound) {
      el.addEventListener('input', () => refreshImageLocalHint(true));
      el.dataset.localBound = 'true';
    }
  }
  const protocol = document.getElementById('ocr-protocol');
  if (protocol && !protocol.dataset.localBound) {
    protocol.addEventListener('change', () => refreshImageLocalHint(false));
    protocol.dataset.localBound = 'true';
  }
}
function resetImagePresetFields() {
  visionDiscoveryRevision++;
  _editingImagePreset = null;
  const name = document.getElementById('image-preset-name');
  if (name) { name.value = ''; name.disabled = false; }
  const kind = document.getElementById('image-preset-kind');
  if (kind) kind.value = 'vision';
  const enabled = document.getElementById('vision-enabled');
  if (enabled) enabled.checked = true;
  document.getElementById('vision-provider').value = 'custom';
  document.getElementById('vision-api-protocol').value = 'chat_completions';
  document.getElementById('vision-model-select').value = '';
  document.getElementById('vision-base-url').value = '';
  document.getElementById('vision-camera-private-endpoint').value = '';
  document.getElementById('vision-api-key').value = '';
  document.getElementById('ocr-provider').value = 'glm';
  document.getElementById('ocr-protocol').value = 'glm_layout_parsing';
  document.getElementById('ocr-model').value = '';
  document.getElementById('ocr-base-url').value = '';
  document.getElementById('ocr-endpoint').value = '';
  document.getElementById('ocr-api-key').value = '';
  _bindImageLocalHint();
  const localBox = document.getElementById('image-preset-is-local');
  if (localBox) { localBox.checked = false; delete localBox.dataset.touched; }
  _toggleImageKindFields();
  refreshImageLocalHint(false);
  document.getElementById('ocr-key-state').textContent = '';

  document.getElementById('vision-model-discovery-status').textContent = '';
  document.getElementById('vision-model-options').replaceChildren();
}
function openCreateImagePreset() {
  resetImagePresetFields();
  ModelEditor.open('vision-image-editor', null, '');
}
function editImagePreset(name) {
  const preset = (_imagePresetCatalog.presets || {})[name];
  if (!preset) return;
  resetImagePresetFields();
  _editingImagePreset = name;
  const nameInput = document.getElementById('image-preset-name');
  if (nameInput) { nameInput.value = name; nameInput.disabled = false; }
  document.getElementById('image-preset-kind').value = preset.kind === 'ocr' ? 'ocr' : 'vision';
  if (preset.kind === 'ocr') {
    document.getElementById('ocr-provider').value = preset.provider || 'glm';
    document.getElementById('ocr-protocol').value = preset.api_protocol || 'glm_layout_parsing';
    document.getElementById('ocr-model').value = preset.model || '';
    document.getElementById('ocr-base-url').value = preset.base_url || '';
    document.getElementById('ocr-endpoint').value = preset.endpoint_url || '';
    document.getElementById('ocr-api-key').value = '';
    document.getElementById('ocr-key-state').textContent = preset.has_api_key ? t('status.vision.key_set', '密钥已配置') : t('status.vision.key_missing', '密钥未配置');
  } else {
    document.getElementById('vision-enabled').checked = preset.enabled !== false;
    document.getElementById('vision-provider').value = preset.provider || 'custom';
    document.getElementById('vision-api-protocol').value = preset.api_protocol || 'chat_completions';
    document.getElementById('vision-model-select').value = preset.model || '';
    document.getElementById('vision-base-url').value = preset.base_url || '';
    document.getElementById('vision-camera-private-endpoint').value = preset.camera_private_endpoint || '';
    document.getElementById('vision-api-key').value = '';
    onVisionProviderChange();
  }
  _bindImageLocalHint();
  const localBox = document.getElementById('image-preset-is-local');
  if (localBox) { localBox.checked = preset.is_local === true; localBox.dataset.touched = 'true'; }
  _toggleImageKindFields();
  refreshImageLocalHint(false);
  ModelEditor.open('vision-image-editor', null, name);
}
async function saveImagePreset() {
  const nameInput = document.getElementById('image-preset-name');
  let name = nameInput.value.trim();
  if (!name) { toast(t('routing.connection_name_required', '连接名不能为空'), 'err'); return; }
  const kind = document.getElementById('image-preset-kind').value;
  const body = {kind, is_local: !!document.getElementById('image-preset-is-local')?.checked};
  if (kind === 'ocr') {
    body.provider = document.getElementById('ocr-provider').value.trim();
    body.api_protocol = document.getElementById('ocr-protocol').value;
    body.model = document.getElementById('ocr-model').value.trim();
    body.base_url = document.getElementById('ocr-base-url').value.trim();
    body.endpoint_url = document.getElementById('ocr-endpoint').value.trim();
    const key = document.getElementById('ocr-api-key').value.trim();
    if (key) body.api_key = key;
  } else {
    body.enabled = document.getElementById('vision-enabled').checked;
    body.provider = document.getElementById('vision-provider').value;
    body.api_protocol = document.getElementById('vision-api-protocol').value;
    body.model = document.getElementById('vision-model-select').value.trim();
    body.base_url = document.getElementById('vision-base-url').value.trim();
    body.camera_private_endpoint = document.getElementById('vision-camera-private-endpoint').value.trim();
    const key = document.getElementById('vision-api-key').value.trim();
    if (key) body.api_key = key;
  }
  const namePattern = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;
  // Provider IDs can contain '/' and ':'. Preserve the ID while deriving an internal key.
  if (!namePattern.test(name) && !_editingImagePreset && !body.model && /^[A-Za-z]/.test(name)) {
    body.model = name;
    name = name.replace(/[^A-Za-z0-9_-]+/g, '_').slice(0, 64);
    nameInput.value = name;
    document.getElementById(kind === 'ocr' ? 'ocr-model' : 'vision-model-select').value = body.model;
  }
  if (!namePattern.test(name)) {
    toast('连接名只能以字母开头，后续使用字母、数字、下划线或短横线，最多 64 字符；完整模型 ID 请填在「模型」栏', 'err');
    nameInput.focus();
    return;
  }
  if (!body.model) {
    toast('请填写模型 ID', 'err');
    document.getElementById(kind === 'ocr' ? 'ocr-model' : 'vision-model-select').focus();
    return;
  }
  const saved = ModelEditor.onSaved('vision-image-editor');
  try {
    await api('PUT', `/image-presets/presets/${encodeURIComponent(name)}`, body);
    saved();
    await loadImageConnections();
    toast(t('common.saved', '已保存'), 'ok');
  } catch (e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message}), 'err');
  }
}
async function deleteImagePreset(name) {
  if (!name) return;
  try {
    await api('DELETE', `/image-presets/presets/${encodeURIComponent(name)}`);
    await loadImageConnections();
    toast(t('common.delete', '删除') + ' · ' + name, 'ok');
  } catch (e) {
    toast(t('common.delete_failed', '删除失败：{error}', {error: e.message}), 'err');
  }
}
async function saveImageRoutes() {
  const save = document.querySelector('[data-action="saveImageRoutes"]');
  if (save?.disabled) return;
  const body = {};
  for (const purpose of IMAGE_ROUTE_PURPOSES) {
    const select = document.getElementById('image-route-' + purpose);
    if (select && select.value !== select.dataset.initial) body[purpose] = select.value;
  }
  for (const name of ['chat_native', 'chat_index']) {
    const field = document.getElementById(name.replace('_', '-'));
    if (field && String(field.checked) !== field.dataset.initial) body[name] = field.checked;
  }
  const fallbacks = {};
  for (const purpose of FALLBACK_PURPOSES) {
    const select = document.getElementById('image-fallback-' + purpose);
    if (!select) continue;
    const value = select.value && select.value === body[purpose] ? '' : select.value;
    if (value !== select.dataset.initial) fallbacks[purpose] = value;
  }
  if (Object.keys(fallbacks).length) body.fallbacks = fallbacks;
  if (!Object.keys(body).length) return;
  if (save) save.disabled = true;
  try {
    const result = await api('PUT', '/image-presets/routes', body);
    const inspection = result.purposes?.find(row => row.purpose === 'artifact_vision');
    const verified = Object.entries(body).every(([key, value]) => {
      if (key === 'chat_native' || key === 'chat_index') return result[key] === value;
      if (key === 'fallbacks') return Object.entries(value).every(([k,v]) => (result.fallbacks?.[k] || '') === v);
      if (key === 'artifact_vision' && !value) return inspection?.inherited === true;
      return result.routes?.[key] === value && (key !== 'artifact_vision' || inspection?.inherited === false);
    });
    if (!verified) throw new Error(t('g2.08.unconfirmed', '未能确认保存结果，请刷新核对'));
    _imagePresetCatalog = {..._imagePresetCatalog, ...result};
    if (CAMERA_PURPOSES.some(key => key in body)) await loadNamedImagePresets();
    else renderImageRoutes();
    const inactive = 'artifact_vision' in body && !inspection?.ready;
    toast(inactive ? t('g2.08.not_ready', '映射已保存，视觉连接尚不可用') : t('common.saved', '已保存'), inactive ? 'warn' : 'ok');
  } catch (e) {
    toast(e.message, e.configSaved ? 'warn' : 'err');
  } finally {
    if (save) save.disabled = false;
  }
}
async function loadImageConnections() {
  const kind = document.getElementById('image-preset-kind');
  if (kind && !kind.dataset.bound) {
    kind.addEventListener('change', _toggleImageKindFields);
    kind.dataset.bound = 'true';
  }
  const limits = document.getElementById('inference-gpu-limits');
  const loads = [loadNamedImagePresets(), loadVisionParams(), loadImageRecognition()];
  if (limits && !limits.dataset.loaded) loads.push(loadInferenceGpuLimits());
  await Promise.allSettled(loads);
}
function renderInferenceGpuLimits(data) {
  const field = document.getElementById('inference-gpu-limits');
  field.value = JSON.stringify(data.groups || {}, null, 2);
  field.dataset.loaded = 'true';
  document.getElementById('inference-gpu-status').textContent = data.error || JSON.stringify(data.active || {});
}
async function loadInferenceGpuLimits() {
  try { renderInferenceGpuLimits(await api('GET', '/inference-gpu-limits')); }
  catch (error) { document.getElementById('inference-gpu-status').textContent = error.message; }
}
async function saveInferenceGpuLimits() {
  try {
    const groups = JSON.parse(document.getElementById('inference-gpu-limits').value);
    renderInferenceGpuLimits(await api('PUT', '/inference-gpu-limits', {groups}));
    toast(t('common.saved', '已保存'), 'ok');
  } catch (error) {
    document.getElementById('inference-gpu-status').textContent = error.message;
  }
}
async function loadNamedImagePresets() {
  try {
    _imagePresetCatalog = await api('GET', '/image-presets');
  } catch (e) {
    _imagePresetCatalog = {presets: {}, routes: {}, purposes: [], synthesized: true};
    console.error('加载图像连接失败', e);
  } finally {
    renderImageConnections();
  }
}
async function testImageConnection(connection) {
  const state = document.getElementById('vision-test-' + connection);
  const button = document.querySelector(`[data-action="testImageConnection"][data-action-args='["${connection}"]']`);
  if (button) button.disabled = true;
  state.textContent = t('routing.testing','测试中…');
  try {
    const result = await api('POST', `/image-recognition/test/${encodeURIComponent(connection)}`);
    state.textContent = result.ok ? t('routing.test_ok','连接可用 · {ms} ms',{ms:result.duration_ms}) : t('routing.test_failed','测试失败：{error}',{error:result.error_category});
  } catch(e) { state.textContent = t('routing.test_failed','测试失败：{error}',{error:e.message}); }
  finally { if (button) button.disabled = false; }
}
async function saveImageRoute() {
  try {
    await api('PUT', '/image-recognition', {mode: document.getElementById('image-recognition-mode').value});
    await loadImageRecognition();
    toast(t('common.saved','已保存'),'ok');
  } catch(e) { toast(t('common.save_failed','保存失败: {error}',{error:e.message}),'err'); }
}
