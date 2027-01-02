// Image generation is independent of VLM/OCR recognition connections.
let imageGenerationCatalog = {presets: {}};
let imageGenerationEditing = null;
let imageGenerationTrigger = null;
let imageGenerationDiscovery = null;
let imageGenerationBusy = null;
const igText = (zh, en) => designText(zh, en);
const igEl = id => document.getElementById('ig-' + id);
const igValue = id => igEl(id).value.trim();
function igStatus(text, id = 'status') { igEl(id).textContent = text; }

function igProtocol(kind) {
  if (kind === 'images') return 'Images';
  if (kind === 'imagen') return 'Imagen';
  return [...igEl('provider_kind').options].find(o => o.value === kind)?.textContent || kind;
}

function renderImageGenerationPresets() {
  const presets = Object.entries(imageGenerationCatalog.presets);
  if (!presets.length) {
    igEl('list').innerHTML = '<div class="empty">' + igText('暂无生图连接', 'No generation presets') + '</div>';
    return;
  }
  const rows = presets.map(([name, preset]) => {
    const escapedName = escapeHtml(name);
    const badge = (text, accent = false) => '<span class="badge' + (accent ? ' badge-accent' : '') + '">' + escapeHtml(text) + '</span>';
    const defaultBadge = name === imageGenerationCatalog.default_preset ? badge(igText('全局默认', 'Global default'), true) : '';
    const accessBadge = preset.show_to_llm !== false ? badge(igText('已公开', 'Exposed')) : badge(igText('未公开', 'Hidden'));
    const readyBadge = preset.ready ? '' : badge(igText('配置不完整', 'Incomplete'));
    return `
      <tr><td class="admin-result-panel">
        <div class="pk-row-center-wrap-md">
          <strong>${escapedName}</strong> ${badge(igProtocol(preset.provider_kind || 'auto'), true)} ${defaultBadge} ${accessBadge} ${readyBadge}
          <code>${escapeHtml(preset.model || '')}</code>
        </div>
        <div class="pk-row-center-wrap-md">
          ${preset.base_url ? '<code>' + escapeHtml(preset.base_url) + '</code>' : ''}
          <button class="btn btn-ghost btn-sm" data-ig-test data-preset-name="${escapedName}" onclick="testImageGeneration(this.dataset.presetName)"></button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" onclick="editImageGeneration(this.dataset.presetName, this)">${igText('编辑', 'Edit')}</button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" onclick="deleteImageGeneration(this.dataset.presetName)">${igText('删除', 'Delete')}</button>
        </div>
        <div id="ig-test-${escapedName}" role="status"></div>
        <details id="ig-cache-${escapedName}">
          <summary></summary>
          <div></div>
          <button class="btn btn-ghost btn-sm" data-ig-clear data-preset-name="${escapedName}">${igText('清除此连接缓存', 'Clear this connection’s cache')}</button>
        </details>
      </td></tr>`;
  }).join('');
  igEl('list').innerHTML = `<div class="tbl-wrap"><table><tbody>${rows}</tbody></table></div>`;
  for (const [name] of presets) {
    igEl('cache-' + name).querySelector('button').addEventListener('click', () => runImagePresetAction(name, true));
    renderImageCapabilities(name);
  }
  syncImagePresetButtons();
}

function syncImagePresetButtons() {
  for (const button of igEl('list').querySelectorAll('[data-preset-name]')) {
    const name = button.dataset.presetName;
    const preset = imageGenerationCatalog.presets[name];
    button.disabled = imageGenerationBusy?.name === name;
    if (button.hasAttribute('data-ig-test')) {
      button.disabled = !preset.ready || Boolean(imageGenerationBusy);
      button.textContent = imageGenerationBusy?.name === name && !imageGenerationBusy.clear
        ? igText('测试中…', 'Testing…') : igText('测试 · 可能计费', 'Test image (may incur charges)');
    } else if (button.hasAttribute('data-ig-clear')) {
      button.disabled = !preset.capabilities?.length || Boolean(imageGenerationBusy);
    }
  }
}

function renderImageCapabilities(name) {
  const entries = imageGenerationCatalog.presets[name].capabilities || [];
  const panel = igEl('cache-' + name);
  panel.querySelector('summary').textContent = igText('协议缓存', 'Protocol cache') + ' · ' + entries.length;
  panel.querySelector('div').replaceChildren(...entries.map(entry => {
    const row = document.createElement('div');
    const mode = entry.mode === 'edit' ? igText('编辑', 'Edit') : igText('生成', 'Generate');
    const mins = Math.ceil(entry.expires_in_s / 60);
    row.textContent = [entry.model, mode, igProtocol(entry.protocol), igText(`剩余 ${mins} 分钟`, `${mins} min left`)].join(' · ');
    return row;
  }));
  panel.querySelector('button').hidden = !entries.length;
  if (!entries.length) panel.open = false;
}

function renderImageGenerationRouting() {
  igEl('enabled').checked = imageGenerationCatalog.enabled;
  igEl('default').replaceChildren(new Option(igText('自动选择首个可用连接', 'First available connection'), ''));
  for (const name of Object.keys(imageGenerationCatalog.presets)) {
    igEl('default').add(new Option(name, name));
  }
  igEl('default').value = imageGenerationCatalog.default_preset || '';
}

async function loadImageGeneration() {
  if (!igEl('list')) return;
  try {
    imageGenerationCatalog = await api('GET', '/image-gen-presets');
    renderImageGenerationRouting();
    renderImageGenerationPresets();
    renderImageConstraints();
    const chars = await api('GET', '/characters');
    const previous = igValue('character') || chars.active_id;
    igEl('character').replaceChildren();
    for (const c of (chars.characters || [])) {
      const id = typeof c === 'string' ? c.replace(/\.json$/, '') : (c.id || c.char_id || c.name);
      if (id) igEl('character').add(new Option(typeof c === 'string' ? id : (c.label || c.display_name || c.name || id), id));
    }
    if ([...igEl('character').options].some(o => o.value === previous)) igEl('character').value = previous;
    await loadImageGenerationCharacter();
  } catch (e) { igStatus(e.message); }
}

function editImageGeneration(name, trigger = name) {
  imageGenerationEditing = typeof name === 'string' ? name : null;
  imageGenerationTrigger = trigger;
  const p = imageGenerationEditing ? imageGenerationCatalog.presets[imageGenerationEditing] : {};
  igEl('editor-title').textContent = imageGenerationEditing
    ? igText('编辑 Preset · ', 'Edit Preset · ') + imageGenerationEditing
    : igText('新建 Preset', 'New Preset');
  igEl('name').disabled = Boolean(imageGenerationEditing);
  igEl('name').value = imageGenerationEditing || '';
  igEl('provider_kind').value = p.provider_kind || 'auto';
  for (const field of ['base_url', 'model', 'description']) igEl(field).value = p[field] || '';
  igEl('api_key').value = '';
  igEl('key-state').textContent = p.has_api_key ? igText('已有密钥，留空保留', 'Key saved; leave blank to retain') : igText('尚无密钥', 'No saved key');
  igEl('show_to_llm').checked = p.show_to_llm !== false;
  igEl('supports_edits').checked = p.supports_edits !== false;
  igEl('extra').value = JSON.stringify(p.extra_params || {}, null, 2);
  igEl('test_model').value = p.test_model || '';
  igEl('test_extra').value = JSON.stringify(p.test_extra_params || {}, null, 2);
  igEl('search').value = 'FLUX';
  igEl('advanced').open = false;
  igStatus('', 'editor-error');
  resetImageGenerationDiscovery();
  const editor = igEl('editor');
  AdminModal.open(editor, closeImageGeneration);
  editor.querySelector('.modal').scrollTop = 0;
  igEl(imageGenerationEditing ? 'base_url' : 'name').focus({preventScroll: true});
}

function closeImageGeneration() {
  resetImageGenerationDiscovery();
  igEl('api_key').value = '';
  AdminModal.close(igEl('editor'));
  imageGenerationEditing = null;
  imageGenerationTrigger?.focus?.();
  imageGenerationTrigger = null;
}

function resetImageGenerationDiscovery() {
  imageGenerationDiscovery?.abort();
  imageGenerationDiscovery = null;
  igEl('discover-button').disabled = false;
  igEl('search-field').hidden = igValue('provider_kind') !== 'runware';
  igEl('models').replaceChildren();
  igEl('model-results').replaceChildren();
  igEl('model-results').hidden = true;
  igStatus('', 'model-status');
}

async function saveImageGeneration() {
  const save = igEl('save');
  const cancel = igEl('cancel');
  save.disabled = cancel.disabled = true;
  igStatus('', 'editor-error');
  try {
    const extra = JSON.parse(igValue('extra') || '{}');
    if (!extra || Array.isArray(extra) || typeof extra !== 'object') throw new Error(igText('高级参数必须是 JSON 对象', 'Extra parameters must be a JSON object'));
    const testExtra = JSON.parse(igValue('test_extra') || '{}');
    if (!testExtra || Array.isArray(testExtra) || typeof testExtra !== 'object') throw new Error(igText('测试参数必须是 JSON 对象', 'Test parameters must be a JSON object'));
    const body = {provider_kind: igValue('provider_kind'), extra_params: extra, test_model: igValue('test_model'), test_extra_params: testExtra};
    for (const field of ['base_url', 'model', 'description']) body[field] = igValue(field);
    if (igValue('api_key')) body.api_key = igValue('api_key');
    for (const field of ['show_to_llm', 'supports_edits']) body[field] = igEl(field).checked;
    await api('PUT', `/image-gen-presets/presets/${encodeURIComponent(igValue('name'))}`, body);
    closeImageGeneration();
    igStatus(igText('生图连接已保存', 'Generation preset saved'));
    await loadImageGeneration();
  } catch (e) {
    if (/^HTTP /.test(e.message)) {
      const code = e.message.match(/^HTTP [0-9]+/)?.[0] || 'HTTP';
      igStatus(igText('保存失败，请检查连接名、地址与模型 · ', 'Save failed; check name, URL and model · ') + code, 'editor-error');
    } else {
      igStatus(e instanceof SyntaxError ? igText('参数不是有效 JSON', 'Invalid JSON parameters') : e.message, 'editor-error');
    }
  } finally {
    save.disabled = cancel.disabled = false;
  }
}

async function discoverImageGeneration(button) {
  resetImageGenerationDiscovery();
  button.disabled = true;
  igStatus(igText('正在读取模型目录…', 'Loading model catalogue…'), 'model-status');
  const controller = new AbortController();
  imageGenerationDiscovery = controller;
  const timeout = setTimeout(() => controller.abort(), 25000);
  try {
    const result = await api('POST', '/image-gen-presets/discover', {
      base_url: igValue('base_url'), api_key: igValue('api_key'), preset_name: imageGenerationEditing,
      provider_kind: igValue('provider_kind'), search: igValue('search') || 'FLUX',
    }, {signal: controller.signal});
    if (imageGenerationDiscovery !== controller) return;
    const models = result.models || [];
    const options = () => models.map(id => new Option(result.model_names?.[id] ? result.model_names[id] + ' · ' + id : id, id));
    igEl('models').replaceChildren(...options());
    igEl('model-results').replaceChildren(new Option(igText('选择模型（也可直接手填）', 'Choose a model (or type an ID)'), ''), ...options());
    igEl('model-results').hidden = !models.length;
    const text = result.status === 'ok'
      ? igText(`已读取 ${models.length} 个模型。`, `Loaded ${models.length} models.`)
      : igText('目录不可用，可手填模型', 'Catalogue unavailable; type a model ID');
    igStatus(text, 'model-status');
  } catch {
    if (imageGenerationDiscovery === controller) {
      igStatus(igText('目录不可用，可手填模型', 'Catalogue unavailable; type a model ID'), 'model-status');
    }
  } finally {
    clearTimeout(timeout);
    if (imageGenerationDiscovery === controller) {
      imageGenerationDiscovery = null;
      button.disabled = false;
    }
  }
}

function imageTestResult(result) {
  const parts = [result.ok ? igText('连接测试成功', 'Connection test passed')
    : result.message || result.error_category || igText('生成测试失败', 'Image test failed')];
  if (result.protocol) parts.push(igProtocol(result.protocol));
  if (result.fallback) parts.push(igText('已切换协议', 'Fallback'));
  if (result.cache_hit) parts.push(igText('命中缓存', 'Cache hit'));
  if (result.tested_model) parts.push(result.tested_model);
  if (Number.isFinite(result.duration_ms)) parts.push(result.duration_ms + ' ms');
  return parts.join(' · ') + (result.same_model === false ? igText('（仅验证测试模型）', ' (test model only)') : '');
}

function testImageGeneration(name) { return runImagePresetAction(name, false); }
async function runImagePresetAction(name, clear) {
  if (imageGenerationBusy) return;
  const preset = imageGenerationCatalog.presets[name];
  const current = () => imageGenerationCatalog.presets[name] === preset && igEl('test-' + name);
  imageGenerationBusy = {name, clear};
  syncImagePresetButtons();
  const status = text => { if (current()) igStatus(text, 'test-' + name); };
  status(clear ? igText('清除中…', 'Clearing…') : igText('正在生成一张测试图…', 'Generating one test image…'));
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), clear ? 15000 : 140000);
  const path = '/image-gen-presets/presets/' + encodeURIComponent(name);
  try {
    const result = clear
      ? await api('DELETE', path + '/capabilities', undefined, {signal: controller.signal})
      : await api('POST', `/image-gen-presets/presets/${encodeURIComponent(name)}/test`, {}, {signal: controller.signal});
    if (!current()) return;
    if (clear && !result.ok) throw new Error();
    const text = clear ? igText(`已清除 ${result.cleared} 条缓存`, `Cleared ${result.cleared} cache entries`) : imageTestResult(result);
    status(text);
    try {
      // Refresh only this cache: routing, constraints and character edits may still be unsaved.
      const catalog = await api('GET', '/image-gen-presets');
      if (!current()) return;
      const latest = catalog.presets[name];
      if (!latest || latest.base_url !== preset.base_url || latest.model !== preset.model || latest.provider_kind !== preset.provider_kind) throw new Error();
      preset.capabilities = latest.capabilities;
      renderImageCapabilities(name);
    } catch {
      status(text + igText(' · 缓存状态未刷新', ' · Cache status not refreshed'));
    }
  } catch {
    status(clear ? igText('缓存清除未确认，请刷新', 'Clear not confirmed; refresh')
      : igText('请求未确认，请勿重复测试', 'Test not confirmed; avoid repeating the request'));
  } finally {
    clearTimeout(timeout);
    imageGenerationBusy = null;
    if (igEl('list')) syncImagePresetButtons();
  }
}

function deleteImageGeneration(name) {
  const warning = name === imageGenerationCatalog.default_preset
    ? igText('删除前须先更换默认生图连接。', 'Choose a different default connection before deleting this preset.')
    : igText('角色白名单中的同名项将不可用。', 'Character allowlists referencing this preset will lose access to it.');
  _openAtConfirm(igText(`删除 Preset「${name}」`, `Delete Preset “${name}”`),
    warning, async () => {
      try {
        await api('DELETE', '/image-gen-presets/presets/' + encodeURIComponent(name));
        igStatus(igText('生图连接已删除', 'Generation preset deleted'));
        await loadImageGeneration();
      } catch (e) { igStatus(e.message); }
    });
}

async function saveImageGenerationRouting(button) {
  const selected = igValue('default');
  const enabled = igEl('enabled').checked;
  button.disabled = true;
  try {
    await api('PUT', '/image-gen-presets/default-preset', {default_preset: selected});
    await api('PUT', '/image-gen-presets/enabled', {enabled});
    igStatus(igText('生图开关与默认连接已保存', 'Generation switch and default connection saved'), 'routing-status');
  } catch (e) {
    igStatus(e.message, 'routing-status');
  } finally {
    // Re-read both fields even if only the first write succeeded.
    try {
      const catalog = await api('GET', '/image-gen-presets');
      imageGenerationCatalog.enabled = catalog.enabled;
      imageGenerationCatalog.default_preset = catalog.default_preset;
      renderImageGenerationRouting();
      renderImageGenerationPresets();
    } catch (e) {
      igStatus(e.message, 'routing-status');
    } finally {
      button.disabled = false;
    }
  }
}

let imageGenerationCharacterRequest = 0;
async function loadImageGenerationCharacter() {
  const request = ++imageGenerationCharacterRequest;
  const character = igValue('character');
  const save = igEl('save-character');
  save.disabled = true;
  igEl('allowlist').replaceChildren();
  igStatus('', 'character-status');
  refreshImageGenerationReference(character);
  if (!character) return;
  try {
    const binding = await api('GET', '/character/' + encodeURIComponent(character) + '/asset-bindings');
    if (request !== imageGenerationCharacterRequest) return;
    const allowed = binding.image_gen || [];
    igEl('inherit').checked = !Array.isArray(binding.image_gen);
    const names = [...new Set([...Object.keys(imageGenerationCatalog.presets), ...allowed])];
    for (const name of names) {
      const label = document.createElement('label');
      label.className = 'pk-row-center-wrap-lg';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = name;
      input.checked = allowed.includes(name);
      label.append(input, document.createTextNode(name));
      igEl('allowlist').append(label);
    }
    save.disabled = false;
  } catch (e) {
    if (request === imageGenerationCharacterRequest) igStatus(e.message, 'character-status');
  }
}

async function saveImageGenerationCharacter(button) {
  const character = igValue('character');
  if (!character) return;
  const request = imageGenerationCharacterRequest;
  button.disabled = true;
  try {
    const names = igEl('inherit').checked ? null : [...igEl('allowlist').querySelectorAll('input:checked')].map(el => el.value);
    await api('PATCH', '/character/' + encodeURIComponent(character) + '/asset-bindings', {image_gen: names});
    if (request === imageGenerationCharacterRequest) {
      igStatus(igText('角色生图白名单已保存', 'Character generation allowlist saved'), 'character-status');
    }
  } catch (e) {
    if (request === imageGenerationCharacterRequest) igStatus(e.message, 'character-status');
  } finally {
    if (request === imageGenerationCharacterRequest) button.disabled = false;
  }
}

function renderImageConstraints() {
  const settings = imageGenerationCatalog.prompt_constraints || {presets: {}, selected: '', custom: ''};
  igEl('constraint').replaceChildren(new Option(igText('不附加约束', 'No constraints'), ''), new Option(igText('直接手写', 'Custom text'), '__custom__'));
  for (const name of Object.keys(settings.presets || {})) igEl('constraint').add(new Option(name, name));
  igEl('constraint').value = settings.selected || '';
  editImageConstraint();
}
function editImageConstraint() {
  const settings = imageGenerationCatalog.prompt_constraints || {};
  const selected = igValue('constraint');
  igEl('constraint-text').value = selected === '__custom__' ? (settings.custom || '') : ((settings.presets || {})[selected] || '');
  igEl('constraint-name').value = '';
}
async function saveImageConstraints() {
  try {
    const current = imageGenerationCatalog.prompt_constraints || {presets: {}, selected: '', custom: ''};
    const body = {selected: igValue('constraint'), custom: current.custom || '', presets: {...current.presets}};
    const name = igValue('constraint-name');
    const text = igValue('constraint-text');
    if (name) { body.presets[name] = text; body.selected = name; }
    else if (body.selected === '__custom__') body.custom = text;
    else if (body.selected) body.presets[body.selected] = text;
    else if (text) { body.custom = text; body.selected = '__custom__'; }
    imageGenerationCatalog.prompt_constraints = await api('PUT', '/image-gen-presets/prompt-constraints', body);
    renderImageConstraints();
    igStatus(igText('提示词约束已保存并选用', 'Prompt constraints saved and selected'), 'constraints-status');
  } catch (e) { igStatus(e.message, 'constraints-status'); }
}


let imageReferenceRequest = 0;
let imageReferencePreviewUrl = '';
function imageReferencePath(character) {
  return '/image-gen-presets/character-reference/' + encodeURIComponent(character);
}
async function refreshImageGenerationReference(character) {
  const request = ++imageReferenceRequest;
  const preview = igEl('reference-preview');
  const remove = igEl('reference-remove');
  preview.hidden = true;
  preview.removeAttribute('src');
  if (imageReferencePreviewUrl) URL.revokeObjectURL(imageReferencePreviewUrl);
  imageReferencePreviewUrl = '';
  igEl('reference-file').value = '';
  remove.disabled = true;
  igStatus('', 'reference-status');
  if (!character) return;
  const current = () => request === imageReferenceRequest && preview.isConnected;
  try {
    const path = imageReferencePath(character);
    const state = await api('GET', path);
    if (!current()) return;
    remove.disabled = !state.configured;
    igStatus(state.configured ? '已固定参考图' : '尚未固定参考图', 'reference-status');
    if (!state.configured) return;
    const response = await fetch(BASE + path + '/preview', {headers: authHeaders()});
    if (!response.ok) throw new Error('参考图预览加载失败');
    const blob = await response.blob();
    if (!current()) return;
    imageReferencePreviewUrl = URL.createObjectURL(blob);
    preview.src = imageReferencePreviewUrl;
    preview.hidden = false;
  } catch (e) {
    if (current()) igStatus(e.message, 'reference-status');
  }
}
async function uploadImageGenerationReference(button) {
  const character = igValue('character');
  const file = igEl('reference-file').files[0];
  if (!character || !file) {
    igStatus('请先选择角色和图片。', 'reference-status');
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    igStatus('参考图不能超过 10 MB。', 'reference-status');
    return;
  }
  const data = new FormData();
  data.append('file', file);
  const headers = authHeaders();
  delete headers['Content-Type'];
  button.disabled = true;
  try {
    const r = await fetch(BASE + imageReferencePath(character), {method: 'PUT', headers, body: data});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || '参考图导入失败');
    if (igEl('character')?.value === character) await refreshImageGenerationReference(character);
  } catch (e) {
    if (igEl('character')?.value === character) igStatus(e.message, 'reference-status');
  } finally {
    button.disabled = false;
  }
}
async function removeImageGenerationReference(button) {
  const character = igValue('character');
  if (!character) return;
  button.disabled = true;
  try {
    await api('DELETE', imageReferencePath(character));
    if (igEl('character')?.value === character) await refreshImageGenerationReference(character);
  } catch (e) {
    if (igEl('character')?.value === character) {
      igStatus(e.message, 'reference-status');
      button.disabled = false;
    }
  }
}
