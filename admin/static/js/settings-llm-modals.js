function openPresetModal(name) {
  // data-action handlers receive their source element as a trailing argument.
  // New and edit flows intentionally use separate entry points so this button
  // can never become the source preset name for a rename request.
  if (typeof name !== 'string') {
    openCreatePresetModal();
    return;
  }
  _mrEditingPresetName = name;
  _openPresetModal(name);
}

async function testPresetImage() {
  const name = _mrEditingPresetName;
  const result = document.getElementById('mr-image-result');
  result.textContent = t('vision.chat.testing', '正在识别合成图片…');
  try {
    const response = await api('POST', '/model-presets/presets/' + encodeURIComponent(name) + '/test?image=true');
    if (_mrEditingPresetName === name) result.textContent = response.ok
      ? t('vision.chat.success', '识别正确。如需启用，请选择支持原生图片并保存。') : t('vision.chat.unknown', '未能确认视觉能力');
  } catch {
    if (_mrEditingPresetName === name) result.textContent = t('vision.chat.failure', '测试失败，请检查连接');
  }
}
function _openPresetModal(name) {
  document.getElementById('mr-preset-image-input').value = (name && _mrData.presets[name]?.image_input) || 'auto';
  document.getElementById('mr-image-result').textContent = '';
  document.getElementById('mr-image-test').disabled = !name;
  document.getElementById('mr-preset-advanced').open = false;
  document.getElementById('preset-parameters').open = false;
  document.getElementById('preset-import-json').value = '';
  document.getElementById('preset-import-result').textContent = '';
  document.getElementById('preset-import-panel').open = false;
  resetModelDiscovery();
  document.getElementById('mr-preset-err').textContent = '';
  const nameInput = document.getElementById('mr-preset-name');
  if (name) {
    const p = _mrData.presets[name] || {};
    nameInput.value = name;
    nameInput.disabled = false;
    document.getElementById('mr-preset-kind').value = p.provider_kind || 'openai';
    document.getElementById('mr-preset-api-protocol').value = p.api_protocol || 'chat_completions';
    document.getElementById('mr-preset-force-stream').checked = p.force_stream === true;
    document.getElementById('mr-preset-stream-compatibility').value = p.stream_compatibility || 'strict';
    document.getElementById('mr-preset-protocol-recovery').value = p.protocol_recovery || 'off';
    document.getElementById('mr-preset-anthropic-auth-mode').value = p.anthropic_auth_mode || 'x_api_key';
    document.getElementById('mr-preset-tool-mode').value = p.tool_call_mode || 'function_calling';
    document.getElementById('mr-preset-base-url').value = p.base_url || '';
    document.getElementById('mr-preset-api-key').value = '';
    document.getElementById('mr-preset-api-key').placeholder = p.api_key ? `已设置（${p.api_key}），留空不修改` : 'sk-...';
    document.getElementById('mr-preset-model').value = p.model || '';
    document.getElementById('mr-preset-reasoning-native').checked = p.reasoning_native === true;
    document.getElementById('mr-preset-reasoning-extra-body').value = p.reasoning_extra_body && typeof p.reasoning_extra_body === 'object'
      ? JSON.stringify(p.reasoning_extra_body, null, 2)
      : '';
    renderKeyValueEditor('mr-preset-params', p.params || {});
    document.getElementById('mr-preset-modal-title').textContent = `编辑 Preset: ${name}`;
  } else {
    nameInput.value = '';
    nameInput.disabled = false;
    document.getElementById('mr-preset-kind').value = 'openai';
    document.getElementById('mr-preset-api-protocol').value = 'chat_completions';
    document.getElementById('mr-preset-force-stream').checked = false;
    document.getElementById('mr-preset-stream-compatibility').value = 'strict';
    document.getElementById('mr-preset-protocol-recovery').value = 'off';
    document.getElementById('mr-preset-anthropic-auth-mode').value = 'x_api_key';
    document.getElementById('mr-preset-tool-mode').value = 'function_calling';
    document.getElementById('mr-preset-base-url').value = '';
    document.getElementById('mr-preset-api-key').value = '';
    document.getElementById('mr-preset-api-key').placeholder = 'sk-...';
    document.getElementById('mr-preset-model').value = '';
    document.getElementById('mr-preset-reasoning-native').checked = false;
    document.getElementById('mr-preset-reasoning-extra-body').value = '';
    renderKeyValueEditor('mr-preset-params', {});
    document.getElementById('mr-preset-modal-title').textContent = t('routing.preset.modal_new', '新建 Preset');
  }
  document.getElementById('mr-preset-modal').classList.add('open');
}
function closePresetModal() {
  document.getElementById('preset-import-json').value = '';
  document.getElementById('mr-preset-api-key').value = '';
  resetModelDiscovery();
  document.getElementById('mr-preset-modal').classList.remove('open');
  _mrEditingPresetName = null;
}

let _modelDiscoveryGeneration = 0;
function resetModelDiscovery() {
  _modelDiscoveryGeneration++;
  const select = document.getElementById('mr-discovered-models');
  select.replaceChildren();
  select.hidden = true;
  document.getElementById('mr-discover-button').disabled = false;
  document.getElementById('mr-discovery-status').textContent = t('routing.discovery_hint', '可从中转站获取模型，也可手动填写。');
}

async function discoverPresetModels() {
  const generation = ++_modelDiscoveryGeneration;
  const button = document.getElementById('mr-discover-button');
  const status = document.getElementById('mr-discovery-status');
  const select = document.getElementById('mr-discovered-models');
  const body = {
    base_url: document.getElementById('mr-preset-base-url').value.trim(),
    api_key: document.getElementById('mr-preset-api-key').value.trim(),
    preset_name: _mrEditingPresetName,
    api_protocol: document.getElementById('mr-preset-api-protocol').value,
    anthropic_auth_mode: document.getElementById('mr-preset-anthropic-auth-mode').value,
  };
  const unchanged = () => generation === _modelDiscoveryGeneration &&
    body.base_url === document.getElementById('mr-preset-base-url').value.trim() &&
    body.api_key === document.getElementById('mr-preset-api-key').value.trim() &&
    body.api_protocol === document.getElementById('mr-preset-api-protocol').value &&
    body.anthropic_auth_mode === document.getElementById('mr-preset-anthropic-auth-mode').value;
  select.hidden = true;
  button.disabled = true;
  status.textContent = t('routing.discovery.fetching', '正在获取模型…');
  try {
    const result = await api('POST', '/model-presets/discover', body);
    if (!unchanged()) return;
    const hints = {
      unsupported: t('routing.discovery.unsupported', '此中转站未提供模型目录，请手动填写模型名。'),
      unauthorized: t('routing.discovery.unauthorized', '目录鉴权失败，请检查 API Key 或手动填写。'),
      key_required: t('routing.discovery.key_required', '地址已修改，请填写该地址的 API Key 后重新获取。'),
      timeout: t('routing.discovery.timeout', '获取超时，可重试或手动填写。'),
      empty: t('routing.discovery.empty', '目录为空，请手动填写模型名。'),
      invalid_response: t('routing.discovery.invalid_response', '目录格式不兼容，请手动填写模型名。'),
      connection_error: t('routing.discovery.connection_error', '无法连接，请检查地址或手动填写。'),
      http_error: t('routing.discovery.http_error', '目录请求失败，可重试或手动填写。'),
    };
    if (result.status !== 'ok') { status.textContent = hints[result.status] || t('routing.discovery.unavailable', '无法获取目录，请手动填写。'); return; }
    select.replaceChildren(new Option(t('routing.discovery.select_placeholder', '请选择模型（也可手填）'), ''));
    for (const model of result.models) select.add(new Option(model, model));
    select.hidden = false;
    select.onchange = () => {
      if (!unchanged()) { resetModelDiscovery(); return; }
      if (select.value) document.getElementById('mr-preset-model').value = select.value;
    };
    status.textContent = t('routing.discovery.fetched', '已获取 {count} 个模型{suffix}；选择后仍需保存，协议与工具能力请按中转站说明配置。', {
      count: result.models.length,
      suffix: result.has_more ? t('routing.discovery.partial', '（目录仅返回部分模型）') : '',
    });
  } catch (e) {
    if (unchanged()) status.textContent = t('routing.discovery.fetch_failed', '获取失败：{error}；仍可手动填写。', { error: e.message || e });
  } finally {
    if (generation === _modelDiscoveryGeneration) {
      button.disabled = false;
      if (!unchanged()) { select.hidden = true; status.textContent = t('routing.discovery.stale', '连接信息已更改，请重新获取模型。'); }
    }
  }
}
async function submitPresetModal() {
  const nameInput = document.getElementById('mr-preset-name');
  const name = nameInput.value.trim();
  const previousName = _mrEditingPresetName;
  const errEl = document.getElementById('mr-preset-err');
  if (!name) { errEl.textContent = '名称不能为空'; return; }

  const body = {
    provider_kind: document.getElementById('mr-preset-kind').value,
    api_protocol: document.getElementById('mr-preset-api-protocol').value,
    image_input: document.getElementById('mr-preset-image-input').value,
    force_stream: document.getElementById('mr-preset-force-stream').checked,
    stream_compatibility: document.getElementById('mr-preset-stream-compatibility').value,
    protocol_recovery: document.getElementById('mr-preset-protocol-recovery').value,
    anthropic_auth_mode: document.getElementById('mr-preset-anthropic-auth-mode').value,
    tool_call_mode: document.getElementById('mr-preset-tool-mode').value,
    base_url: document.getElementById('mr-preset-base-url').value.trim(),
    model: document.getElementById('mr-preset-model').value.trim(),
  };
  const apiKey = document.getElementById('mr-preset-api-key').value.trim();
  if (apiKey) body.api_key = apiKey;
  try {
    const params = readKeyValueEditor('mr-preset-params');
    if (Object.keys(params).length) body.params = params;
  } catch (e) { errEl.textContent = e.message; return; }
  body.reasoning_native = document.getElementById('mr-preset-reasoning-native').checked;
  const extraBodyRaw = document.getElementById('mr-preset-reasoning-extra-body').value.trim();
  if (extraBodyRaw) {
    let extraBody;
    try { extraBody = JSON.parse(extraBodyRaw); }
    catch (e) { errEl.textContent = t('routing.preset.invalid_extra_body', 'reasoning_extra_body 不是合法 JSON'); return; }
    if (!extraBody || Array.isArray(extraBody) || typeof extraBody !== 'object') {
      errEl.textContent = t('routing.preset.invalid_extra_body', 'reasoning_extra_body 必须是 JSON 对象');
      return;
    }
    body.reasoning_extra_body = extraBody;
  } else {
    body.reasoning_extra_body = {};
  }
  body.provider_kind = document.getElementById('mr-preset-kind').value;

  const button = document.querySelector('[data-action="submitPresetModal"]');
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    if (previousName && previousName !== name) {
      await api('POST', '/model-presets/presets/' + encodeURIComponent(previousName) + '/rename', {
        new_name: name, changes: body,
      });
    } else {
      await api('PUT', '/model-presets/presets/' + encodeURIComponent(name), body);
    }
    toast(t('common.saved','已保存'), 'ok');
  } catch (e) {
    if (!e.configSaved) { errEl.textContent = e.message; return; }
    toast(e.message, 'warn');
  } finally {
    if (button) button.disabled = false;
  }
  closePresetModal();
  loadModelRouting();
}

function addPresetParam() { addKeyValueRow('mr-preset-params'); }

function confirmDeletePreset(name) {
  _openAtConfirm(`删除 preset '${name}'`, '若仍被某个 routing profile 或默认 preset 引用，或是唯一剩余的 preset，将会被拒绝。', async () => {
    try {
      await api('DELETE', `/model-presets/presets/${encodeURIComponent(name)}`);
      toast(`preset '${name}' 已删除`, 'ok');
      loadModelRouting();
    } catch (e) {
      toast('删除失败: ' + e.message, 'err');
    }
  });
}

function openProfileModal(name) {
  document.getElementById('mr-profile-err').textContent = '';
  if (name && typeof name === 'object' && name.dataset) {
    name = name.dataset.profileName || '';
  }
  const existingName = (typeof name === 'string' && name) ? name : '';
  _mrEditingProfileName = existingName || null;
  const nameInput = document.getElementById('mr-profile-name');
  nameInput.value = existingName;
  nameInput.disabled = false;
  const existing = (existingName && _mrData.routing_profiles[existingName]) || {};
  const existingFallback = (existingName && (_mrData.fallback_routes || {})[existingName]) || {};
  const presetNames = Object.keys(_mrData.presets || {});
  const catsEl = document.getElementById('mr-profile-categories');
  catsEl.innerHTML = MR_CATEGORIES.map(cat => `
    <div class="pk-profile-cat-grid" id="mr-profile-cat-${cat}" tabindex="-1">
      <label class="field">
        <span>${escapeHtml(cat)} <span class="pk-muted-sm">${escapeHtml(['tool_executor', 'role_helper'].includes(cat) ? t('routing.category.' + cat, MR_CATEGORY_DESC[cat]) : MR_CATEGORY_DESC[cat] || '')}</span></span>
        <select id="mr-profile-cat-select-${cat}">
          <option value="">${['voice_judge', 'role_helper'].includes(cat) ? t('routing.helper.off', '关闭，不回退主模型') : cat === 'tool_executor' ? t('routing.executor.off', '不派单') : cat === 'minecraft_reaction' ? '（清除映射：走 sensor_judge → intent → chat）' : t('routing.clear_mapping', '（清除映射：走 default_preset → chat → 第一个 preset）')}</option>
          ${presetNames.filter(p => (cat !== 'tool_executor' || (_mrData.presets[p].tool_call_mode || 'function_calling') === 'function_calling') && _mrData.presets[p].api_protocol !== 'systemone' || ['sensor_judge', 'detect_emotion', 'minecraft_reaction', 'voice_judge', 'ime_judge', 'probe', 'scenario_reconcile', 'letter_eval', 'invariants_relation'].includes(cat)).map(p => `<option value="${escapeHtml(p)}" ${existing[cat] === p ? 'selected' : ''}>${escapeHtml(p)}</option>`).join('')}
        </select>
      </label>
      <label class="field">
        <span>${t('routing.fallback.preset', '兜底 Preset（可不选）')}</span>
        <select id="mr-profile-fallback-${cat}">
          <option value="">${t('routing.fallback.off', '关闭')}</option>
          ${presetNames.filter(p => _mrData.presets[p].api_protocol !== 'systemone').map(p => `<option value="${escapeHtml(p)}" ${existingFallback[cat] === p ? 'selected' : ''}>${escapeHtml(p)}</option>`).join('')}
        </select>
      </label>
    </div>
  `).join('');
  const decisionHintUpdates = [];
  for (const cat of MR_CATEGORIES) {
    const primary = document.getElementById(`mr-profile-cat-select-${cat}`);
    const fallback = document.getElementById(`mr-profile-fallback-${cat}`);
    if (cat === 'tool_executor' || cat === 'role_helper') {
      fallback.value = '';
      fallback.disabled = true;
      fallback.parentElement.hidden = true;
      continue;
    }
    const hint = document.createElement('small');
    primary.parentElement.appendChild(hint);
    const update = () => {
      if (cat === 'sandbox_worker' || cat === 'invariants_relation') {
        const scope = cat === 'sandbox_worker' ? _mrData.active_routing : existingName;
        const published = _mrData.routing_effective?.[scope]?.[cat];
        if (!published) {
          hint.textContent = t('g2.09.pending', '保存后显示实际连接');
          return;
        }
        const names = {profile:published.effective_profile, preset:published.effective_preset,
                       backup:published.fallback_preset || t('routing.fallback.off', '关闭')};
        hint.textContent = cat === 'sandbox_worker'
          ? t('g2.09.sandbox', '当前全局 {profile} · 主 {preset} · 备 {backup}', names)
          : t('g2.09.relation', '已保存方案：{preset} · 备 {backup}', names);
        return;
      }
      const selected = key => document.getElementById(`mr-profile-cat-select-${key}`)?.value || '';
      if (cat === 'voice_judge' && !primary.value) {
        hint.textContent = t('routing.helper.off', '关闭，不回退主模型');
        return;
      }
      const inherited = ['ime_judge', 'minecraft_reaction'].includes(cat)
        ? selected('sensor_judge') || selected('intent') || selected('chat') || _mrData.default_preset
        : cat === 'sensor_judge' || cat === 'scenario_reconcile'
          ? selected('intent') || selected('chat') || _mrData.default_preset
          : _mrData.default_preset || selected('chat');
      const effective = primary.value || inherited || presetNames[0];
      const protocol = _mrData.presets[effective]?.api_protocol || 'chat_completions';
      hint.textContent = protocol === 'systemone'
        ? `实际协议：systemone；${fallback.value ? '失败时最多尝试一次已配置文本兜底' : '未配兜底；Jev 不可用将按本用途失败语义处理'}。`
        : `实际协议：${protocol}；沿用文本判断。`;
      if (protocol === 'systemone' && cat === 'ime_judge') {
        hint.textContent += fallback.value
          ? ' 判断通过后，同一文本预设补写摘要与依据；不得改写判断。'
          : ' 判断通过后需要文本预设补写摘要与依据；当前缺少文案预设，将记录失败且不入队。';
      }
      if (protocol === 'systemone' && cat === 'probe') {
        hint.textContent += fallback.value
          ? ' 开放参数由该文本预设补写；MCP、开放对象或超过32个选项时完整回落文本探针。'
          : ' 开放参数缺失沿用询问；MCP、开放对象或超过32个选项时需要显式文本预设，否则不执行。';
      }
    };
    decisionHintUpdates.push(update);
    primary.addEventListener('change', () => decisionHintUpdates.forEach(fn => fn()));
    fallback.addEventListener('change', () => decisionHintUpdates.forEach(fn => fn()));
    update();
  }
  document.getElementById('mr-profile-modal').classList.add('open');
}
function closeProfileModal() {
  document.getElementById('mr-profile-modal').classList.remove('open');
  _mrEditingProfileName = null;
}
async function submitProfileModal() {
  const name = document.getElementById('mr-profile-name').value.trim();
  const previousName = _mrEditingProfileName;
  const errEl = document.getElementById('mr-profile-err');
  if (!name) { errEl.textContent = '名称不能为空'; return; }
  const body = {};
  const fallback = {};
  for (const cat of MR_CATEGORIES) {
    body[cat] = document.getElementById(`mr-profile-cat-select-${cat}`).value;
    fallback[cat] = document.getElementById(`mr-profile-fallback-${cat}`).value;
  }
  body.fallback = fallback;
  const button = document.querySelector('[data-action="submitProfileModal"]');
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    if (previousName && previousName !== name) {
      const path = '/model-presets/routing-profiles/' + encodeURIComponent(previousName);
      const preview = await api('GET', path + '/impact');
      if (previousName !== _mrEditingProfileName) return;
      if (preview.characters.length && !confirm(t('routing.profile.rename_impact',
          '“{before}”更名为“{after}”，同时更新角色：{roles}。', {
            before:previousName, after:name, roles:preview.characters.join(', '),
          }))) return;
      await api('POST', `/model-presets/routing-profiles/${encodeURIComponent(previousName)}/rename`, {new_name:name, changes:body, revision:preview.revision});
    } else {
      await api('PUT', '/model-presets/routing-profiles/' + encodeURIComponent(name), body);
    }
    toast(t('common.saved','已保存'), 'ok');
  } catch (e) {
    if (!e.configSaved) { errEl.textContent = e.message; return; }
    toast(e.message, 'warn');
  } finally {
    if (button) button.disabled = false;
  }
  closeProfileModal();
  loadModelRouting();
}
