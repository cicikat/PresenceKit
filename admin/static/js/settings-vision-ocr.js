const VISION_PROVIDERS = {
  gemini: {
    base_url: "https://generativelanguage.googleapis.com/v1beta/openai/",
    models: ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-pro"]
  },
  openai: {
    base_url: "https://api.openai.com/v1",
    models: ["gpt-4o-mini", "gpt-4o", "gpt-4-turbo"]
  },
  glm: {
    base_url: "https://open.bigmodel.cn/api/paas/v4/",
    models: ["glm-4v-flash", "glm-4v", "glm-4v-plus"]
  },
  custom: {
    base_url: "",
    models: []
  }
};

function onVisionProviderChange() {
  const provider = document.getElementById('vision-provider').value;
  const info = VISION_PROVIDERS[provider] || VISION_PROVIDERS.custom;
  const address = document.getElementById('vision-base-url');
  if (!address.value.trim()) address.value = info.base_url;
  address.readOnly = false;
  const list = document.getElementById('vision-model-options');
  if (list) list.innerHTML = info.models.map(m => `<option value="${escapeHtml(m)}"></option>`).join('');
  const section = address.closest('[data-layout-key="model-vision"]');
  if (section?.getClientRects().length) discoverVisionModels().catch(() => {});
}

let visionDiscoveryRevision = 0;
async function discoverVisionModels() {
  const revision = ++visionDiscoveryRevision;
  const status = document.getElementById('vision-model-discovery-status');
  const base_url = document.getElementById('vision-base-url').value.trim();
  if (status) status.textContent = base_url ? '读取中…' : '';
  if (!base_url) return;
  let r;
  try {
    r = await api('POST', '/model-presets/discover', {base_url, api_key: document.getElementById('vision-api-key').value.trim(), api_protocol: document.getElementById('vision-api-protocol').value});
  } catch (error) {
    if (revision === visionDiscoveryRevision && status) status.textContent = error.message;
    return;
  }
  if (revision !== visionDiscoveryRevision) return;
  const list = document.getElementById('vision-model-options');
  if (list && Array.isArray(r.models)) list.innerHTML = r.models.map(m => `<option value="${escapeHtml(typeof m === 'string' ? m : m.id || '')}"></option>`).join('');
  if (status) status.textContent = `已读取 ${Array.isArray(r.models) ? r.models.length : 0} 个模型，可手动填写`;
}

function onVisionModelSelect() {}

async function loadVisionParams() {
  try {
    const data = await api('GET', '/vision-params');
    _visionConnections.general = data;
    document.getElementById('vision-provider').onchange = onVisionProviderChange;
    if (document.getElementById('vision-image-editor')?.classList.contains('open')) return;
    document.getElementById('vision-enabled').checked = data.enabled;
    const provider = data.provider || 'gemini';
    document.getElementById('vision-provider').value = provider;
    document.getElementById('vision-base-url').value = data.base_url || '';
    document.getElementById('vision-api-protocol').value = data.api_protocol || 'chat_completions';
    onVisionProviderChange();
    if (data.model) {
      document.getElementById('vision-model-select').value = data.model;
    }
    document.getElementById('vision-api-key').value = '';
    if (data.base_url) document.getElementById('vision-base-url').value = data.base_url;
  } catch(e) {
    _visionConnections.general = null;
    console.error('加载Vision配置失败', e);
  } finally {
    renderImageConnections();
  }
}

async function saveVisionParams() {
  const provider = document.getElementById('vision-provider').value;
  const model = document.getElementById('vision-model-select').value;
  const body = {
    enabled:  document.getElementById('vision-enabled').checked,
    provider: provider,
    api_key:  document.getElementById('vision-api-key').value.trim(),
    model:    model,
    base_url: document.getElementById('vision-base-url').value.trim(),
    api_protocol: document.getElementById('vision-api-protocol').value,
  };
  try {
    await api('PUT', '/vision-params', body);
    document.getElementById('vision-api-key').value = '';
    await loadVisionParams();
    toast(t('common.saved', '已保存'), 'ok');
  } catch(e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message || e}), 'err');
  }
}

function renderOcrProtocol() {
  const layout = document.getElementById('ocr-protocol').value === 'glm_layout_parsing';
  document.getElementById('ocr-endpoint-field').hidden = !layout;
  document.getElementById('ocr-base-field').hidden = layout;
  document.getElementById('ocr-endpoint-field').style.display = layout ? '' : 'none';
  document.getElementById('ocr-base-field').style.display = layout ? 'none' : '';
  const address = document.getElementById(layout ? 'ocr-endpoint' : 'ocr-base-url').value.trim();
  document.getElementById('ocr-request-url').textContent = address ?
    (layout ? address : address.replace(/\/+$/, '') + '/chat/completions') : '-';
}

async function loadImageRecognition() {
  try {
    const data = await api('GET', '/image-recognition');
    _visionConnections.ocr = data;
    document.getElementById('image-recognition-mode').value = data.mode || '';
    if (!document.getElementById('vision-image-editor')?.classList.contains('open')) {
      for (const [id, key] of Object.entries({
        'ocr-provider': 'provider', 'ocr-protocol': 'api_protocol',
        'ocr-model': 'model', 'ocr-base-url': 'base_url', 'ocr-endpoint': 'endpoint_url',
      })) document.getElementById(id).value = data[key] || '';
      document.getElementById('ocr-api-key').value = '';
      document.getElementById('ocr-key-state').textContent = data.has_api_key ? '密钥已配置' : '密钥未配置';
    }
    document.getElementById('image-recognition-state').textContent =
      `普通聊天图片用途：${data.mode === 'ocr' ? 'OCR 文字提取' : '图片理解'} · ${data.effective ? '配置就绪，未验证服务连接' : '配置不完整或未启用'}`;
    document.getElementById('ocr-protocol').onchange = renderOcrProtocol;
    document.getElementById('ocr-endpoint').oninput = renderOcrProtocol;
    document.getElementById('ocr-base-url').oninput = renderOcrProtocol;
    renderOcrProtocol();
  } catch (e) {
    _visionConnections.ocr = null;
    document.getElementById('image-recognition-state').textContent = `加载失败：${e.message}`;
  } finally {
    renderImageConnections();
  }
}

async function saveImageRecognition() {
  const body = {};
  for (const [id, key] of Object.entries({
    'ocr-provider': 'provider', 'ocr-protocol': 'api_protocol',
    'ocr-model': 'model', 'ocr-base-url': 'base_url', 'ocr-endpoint': 'endpoint_url', 'ocr-api-key': 'api_key',
  })) body[key] = document.getElementById(id).value.trim();
  try {
    await api('PUT', '/image-recognition', body);
    await loadImageRecognition();
    toast(t('common.saved', '已保存'), 'ok');
  } catch (e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message}), 'err');
  }
}

// ══════════════════════════════════════════════════════════
//  Proxy settings
// ══════════════════════════════════════════════════════════
