'use strict';
(function () {
  let token = '';
  let baseline = null;
  try { token = localStorage.getItem('qq_admin_key') || ''; } catch (_) {}

  const byId = (id) => document.getElementById(id);
  const radioValue = (name) => document.querySelector(`input[name="${name}"]:checked`)?.value || 'no';
  const setRadio = (name, value) => {
    const input = document.querySelector(`input[name="${name}"][value="${value}"]`);
    if (input) input.checked = true;
  };

  async function request(method, path, body) {
    const headers = { 'Content-Type': 'application/json' };
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(`${window.location.origin}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : {}; } catch (_) { parsed = { detail: text }; }
    if (!res.ok) {
      const detail = parsed?.detail || text || `HTTP ${res.status}`;
      const error = new Error(typeof detail === 'string' ? detail : '请检查输入内容');
      error.configSaved = res.headers.get('X-Presence-Config-Status') === 'saved-reload-failed';
      throw error;
    }
    return parsed || {};
  }

  function setStatus(el, text, kind = '') {
    if (!el) return;
    el.textContent = text;
    el.className = kind ? `ob-status ob-status-${kind}` : 'ob-status';
  }

  function syncConditionalPanels() {
    byId('ob-multi-routing-panel').hidden = radioValue('ob-multi-routing') !== 'yes';
    byId('ob-tts-panel').hidden = radioValue('ob-tts') !== 'yes';
    byId('ob-vision-panel').hidden = radioValue('ob-vision') !== 'yes';
    byId('ob-embedding-panel').hidden = radioValue('ob-embedding') !== 'yes';
    const ttsProvider = byId('ob-tts-provider').value;
    byId('ob-tts-gsv-fields').hidden = ttsProvider !== 'gsv';
    byId('ob-tts-oai-fields').hidden = ttsProvider !== 'openai_compatible';
  }

  function populateSnapshot(data) {
    const owner = data.owner || {};
    byId('ob-display-name').value = data.user_display_name || owner.display_name || '';
    byId('ob-owner-id').value = owner.owner_id || '';
    byId('ob-owner-birthday').value = owner.owner_birthday || '';

    const chat = data.chat_model || {};
    byId('ob-chat-provider').value = chat.provider_kind || 'deepseek';
    byId('ob-chat-protocol').value = chat.api_protocol || 'chat_completions';
    byId('ob-chat-url').value = chat.base_url || '';
    byId('ob-chat-model').value = chat.model || '';
    byId('ob-chat-key').value = '';
    byId('ob-chat-key-state').textContent = chat.api_key_set ? `（已配置 ${chat.api_key_masked}）` : '（未配置）';

    const multi = data.multi_routing || {};
    setRadio('ob-multi-routing', 'keep');
    const groups = new Map();
    for (const [task, name] of Object.entries(multi.bindings || {})) {
      const preset = name || '聊天模型';
      if (!groups.has(preset)) groups.set(preset, []);
      groups.get(preset).push(task);
    }
    byId('ob-route-summary').textContent = [...groups].map(([key, tasks]) => key + '：' + tasks.join('、')).join(' · ');
    byId('ob-aux-name').value = multi.preset_name || 'helper-fast';
    byId('ob-aux-provider').value = multi.provider_kind || 'openai';
    byId('ob-aux-protocol').value = multi.api_protocol || 'chat_completions';
    byId('ob-aux-url').value = multi.base_url || '';
    byId('ob-aux-model').value = multi.model || '';
    byId('ob-aux-key').value = '';
    byId('ob-aux-key-state').textContent = multi.api_key_set ? `（已配置 ${multi.api_key_masked}）` : '（未配置）';

    const tts = data.tts || {};
    setRadio('ob-tts', tts.enabled ? 'yes' : 'no');
    byId('ob-tts-provider').value = tts.provider || 'gsv';
    byId('ob-tts-url').value = tts.api_url || '';
    byId('ob-tts-ref-audio').value = tts.ref_audio || '';
    byId('ob-tts-prompt-text').value = tts.prompt_text || '';
    byId('ob-tts-model').value = tts.model || '';
    byId('ob-tts-voice').value = tts.voice || '';
    byId('ob-tts-desktop').checked = Boolean(tts.desktop_enabled);
    byId('ob-tts-key').value = '';
    byId('ob-tts-key-state').textContent = tts.api_key_set ? `（已配置 ${tts.api_key_masked}）` : '（未配置）';

    const vision = data.vision || {};
    setRadio('ob-vision', vision.enabled ? 'yes' : 'no');
    byId('ob-vision-provider').value = vision.provider || 'glm';
    byId('ob-vision-protocol').value = vision.api_protocol || 'chat_completions';
    byId('ob-vision-url').value = vision.base_url || '';
    byId('ob-vision-model').value = vision.model || '';
    byId('ob-vision-local').checked = Boolean(vision.is_local);
    byId('ob-vision-key').value = '';
    byId('ob-vision-key-state').textContent = vision.api_key_set ? `（已配置 ${vision.api_key_masked}）` : '（未配置）';

    const emb = data.embedding || {};
    setRadio('ob-embedding', emb.enabled ? 'yes' : 'no');
    byId('ob-embed-url').value = emb.base_url || '';
    byId('ob-embed-model').value = emb.model || '';
    byId('ob-embed-dim').value = String(emb.dim || 1024);
    byId('ob-embed-key').value = '';
    byId('ob-embed-key-state').textContent = emb.api_key_set ? `（已配置 ${emb.api_key_masked}）` : '（未配置）';

    setRadio('ob-tools', 'no');
    syncConditionalPanels();
    baseline = collectForm();
  }

  async function authenticate(secretKey, silent = false) {
    const authStatus = byId('ob-auth-status');
    token = secretKey;
    try {
      const whoami = await request('GET', '/auth/whoami');
      if (!(whoami.capabilities?.panel_admin ?? (Array.isArray(whoami.scopes) && whoami.scopes.includes('admin')))) {
        throw new Error('当前密钥没有 admin 管理权限');
      }
      try { localStorage.setItem('qq_admin_key', secretKey); } catch (_) {}
      const snapshot = await request('GET', '/settings/onboarding');
      populateSnapshot(snapshot);
      byId('ob-auth-card').hidden = true;
      byId('ob-form').hidden = false;
      setStatus(authStatus, '');
      return true;
    } catch (err) {
      token = '';
      if (!silent) setStatus(authStatus, `验证失败：${err.message}`, 'err');
      byId('ob-auth-card').hidden = false;
      byId('ob-form').hidden = true;
      return false;
    }
  }

  async function discoverChatModels() {
    const status = byId('ob-chat-discover-status');
    const select = byId('ob-chat-discovered');
    const url = byId('ob-chat-url').value.trim();
    if (!url) {
      setStatus(status, '请先填写 API Base URL', 'err');
      return;
    }
    setStatus(status, '正在拉取可用模型…');
    try {
      const res = await request('POST', '/model-presets/discover', {
        base_url: url,
        api_key: byId('ob-chat-key').value.trim(),
        use_base_model: true,
        api_protocol: byId('ob-chat-protocol').value,
      });
      const models = Array.isArray(res.models) ? res.models : [];
      select.replaceChildren();
      if (!models.length) {
        select.hidden = true;
        setStatus(status, res.status === 'key_required' ? '更换地址后请先填写 API Key' : '未返回模型列表，请手动填写', 'err');
        return;
      }
      for (const name of models) {
        const opt = document.createElement('option');
        opt.value = name;
        opt.textContent = name;
        select.appendChild(opt);
      }
      select.hidden = false;
      if (!byId('ob-chat-model').value.trim()) {
        byId('ob-chat-model').value = models[0];
      }
      setStatus(status, `已发现 ${models.length} 个模型`, 'ok');
    } catch (err) {
      setStatus(status, `获取失败：${err.message}`, 'err');
    }
  }

  function collectForm() {
    const ownerId = byId('ob-owner-id').value.trim();
    const birthday = byId('ob-owner-birthday').value.trim();
    return {
      user_display_name: byId('ob-display-name').value.trim(),
      owner_id: ownerId,
      owner_birthday: birthday,
      chat_model: {
        provider_kind: byId('ob-chat-provider').value,
        api_protocol: byId('ob-chat-protocol').value,
        base_url: byId('ob-chat-url').value.trim(),
        api_key: byId('ob-chat-key').value.trim() || undefined,
        model: byId('ob-chat-model').value.trim(),
      },
      multi_routing: radioValue('ob-multi-routing') === 'keep' ? undefined : radioValue('ob-multi-routing') === 'yes'
        ? {
            enabled: true,
            preset_name: byId('ob-aux-name').value.trim() || 'helper-fast',
            provider_kind: byId('ob-aux-provider').value,
            api_protocol: byId('ob-aux-protocol').value,
            base_url: byId('ob-aux-url').value.trim(),
            api_key: byId('ob-aux-key').value.trim() || undefined,
            model: byId('ob-aux-model').value.trim(),
          }
        : { enabled: false },
      tts: radioValue('ob-tts') === 'yes'
        ? {
            enabled: true,
            desktop_enabled: byId('ob-tts-desktop').checked,
            provider: byId('ob-tts-provider').value,
            api_url: byId('ob-tts-url').value.trim(),
            api_key: byId('ob-tts-key').value.trim() || undefined,
            model: byId('ob-tts-model').value.trim(),
            voice: byId('ob-tts-voice').value.trim(),
            ref_audio: byId('ob-tts-ref-audio').value.trim(),
            prompt_text: byId('ob-tts-prompt-text').value.trim(),
          }
        : { enabled: false },
      vision: radioValue('ob-vision') === 'yes'
        ? {
            enabled: true,
            provider: byId('ob-vision-provider').value,
            api_protocol: byId('ob-vision-protocol').value,
            base_url: byId('ob-vision-url').value.trim(),
            api_key: byId('ob-vision-key').value.trim() || undefined,
            model: byId('ob-vision-model').value.trim(),
            is_local: byId('ob-vision-local').checked,
          }
        : { enabled: false },
      embedding: radioValue('ob-embedding') === 'yes'
        ? {
            enabled: true,
            base_url: byId('ob-embed-url').value.trim(),
            api_key: byId('ob-embed-key').value.trim() || undefined,
            model: byId('ob-embed-model').value.trim(),
            dim: Number(byId('ob-embed-dim').value || 1024),
          }
        : { enabled: false },
      enable_all_internal_tools: radioValue('ob-tools') === 'yes',
    };

  }

  function changedFields(form) {
    const payload = {};
    for (const [key, value] of Object.entries(form)) {
      const prior = baseline[key];
      if (JSON.stringify(value) === JSON.stringify(prior)) continue;
      if (value && prior && typeof value === 'object' && value.enabled === prior.enabled) {
        payload[key] = Object.fromEntries(Object.entries(value).filter(([k, v]) =>
          v !== prior[k] || k === 'enabled' || (key === 'tts' && k === 'provider')));
      } else payload[key] = value;
    }
    return payload;
  }

  async function submitForm(event) {
    event.preventDefault();
    const statusEl = byId('ob-submit-status');
    const resultList = byId('ob-result-list');
    const submitBtn = byId('ob-submit-btn');
    if (!baseline || submitBtn.disabled) return;
    resultList.hidden = true;

    const ownerId = byId('ob-owner-id').value.trim();
    if (!ownerId || !/^[A-Za-z0-9_-]+$/.test(ownerId)) {
      setStatus(statusEl, '请填写合法的用户 QQ 号（仅字母、数字、下划线、短横线）', 'err');
      byId('ob-owner-id').focus();
      return;
    }
    const birthday = byId('ob-owner-birthday').value.trim();
    if (birthday && !/^\d{2}-\d{2}$/.test(birthday)) {
      setStatus(statusEl, '生日格式应为 MM-DD，例如 04-24', 'err');
      byId('ob-owner-birthday').focus();
      return;
    }

    const payload = changedFields(collectForm());
    if (!Object.keys(payload).length) {
      setStatus(statusEl, '没有变更');
      return;
    }
    byId('ob-form').inert = true;
    submitBtn.disabled = true;
    setStatus(statusEl, '正在同步配置…');
    try {
      if (payload.enable_all_internal_tools || payload.multi_routing) {
        const plan = await request('POST', '/settings/onboarding/preview', payload);
        const approval = await reviewPermissionChanges(plan);
        if (!approval) {
          setStatus(statusEl, '已取消，未写入');
          return;
        }
        payload.confirmation = approval;
      }
      const res = await request('PUT', '/settings/onboarding', payload);
      if (!res.ok || !res.onboarding) throw new Error('未能确认结果，请重新读取');
      populateSnapshot(res.onboarding);
      setStatus(statusEl, '变更已保存', 'ok');
      resultList.replaceChildren();
      const lines = [
        `已完成同步项：${(res.applied || []).join('、') || '无'}`,
        res.tools_summary
          ? `内置工具已开启 ${res.tools_summary.enabled_tools.length} 项（跳过外部/冻结 ${res.tools_summary.skipped_tools.length} 项）`
          : '内置工具保持当前设置',
      ];
      for (const text of lines) {
        const li = document.createElement('li');
        li.textContent = text;
        resultList.appendChild(li);
      }
      resultList.hidden = false;
    } catch (err) {
      setStatus(statusEl, err.configSaved ? '配置已写入，应用未完成，请重新读取后核对' : '保存失败：' + err.message, 'err');
    } finally {
      byId('ob-form').inert = false;
      submitBtn.disabled = false;
    }
  }

  async function testChatConnection() {
    const statusEl = byId('ob-submit-status');
    setStatus(statusEl, '正在测试当前已保存的聊天模型…');
    try {
      const snap = await request('GET', '/settings/onboarding');
      const preset = snap.chat_model?.preset_name;
      if (!preset) {
        setStatus(statusEl, '请先保存基础聊天模型后再测试', 'err');
        return;
      }
      const res = await request('POST', `/model-presets/presets/${encodeURIComponent(preset)}/test`);
      if (res.ok) {
        setStatus(statusEl, `✓ 连通成功：${res.model} (${res.latency_ms}ms)`, 'ok');
      } else {
        setStatus(statusEl, `✗ 测试失败：${res.error || '未知错误'}`, 'err');
      }
    } catch (err) {
      setStatus(statusEl, `✗ 测试失败：${err.message}`, 'err');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    byId('ob-login-btn').addEventListener('click', () => {
      const secret = byId('ob-secret-input').value.trim();
      if (secret) authenticate(secret, false);
    });
    byId('ob-secret-input').addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        byId('ob-login-btn').click();
      }
    });
    for (const name of ['ob-multi-routing', 'ob-tts', 'ob-vision', 'ob-embedding']) {
      document.querySelectorAll(`input[name="${name}"]`).forEach((input) => {
        input.addEventListener('change', syncConditionalPanels);
      });
    }
    byId('ob-tts-provider').addEventListener('change', syncConditionalPanels);
    byId('ob-chat-discover-btn').addEventListener('click', discoverChatModels);
    byId('ob-chat-discovered').addEventListener('change', (event) => {
      if (event.target.value) byId('ob-chat-model').value = event.target.value;
    });
    byId('ob-form').addEventListener('submit', submitForm);
    byId('ob-test-chat-btn').addEventListener('click', testChatConnection);

    if (token) authenticate(token, true);
  });
})();
