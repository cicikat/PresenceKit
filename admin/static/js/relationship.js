// ══════════════════════════════════════════════════════════
//  屏幕内容查看 / Device File Agent / Computer Use
// ══════════════════════════════════════════════════════════
async function loadScreenPeekSettings() {
  void loadComputerUse();
  void loadDeviceFileAgent();
  try {
    const d = await api('GET', '/settings/screen-peek');
    document.getElementById('sp-enabled').checked = !!d.enabled;
    document.getElementById('sp-cooldown').value = d.cooldown_minutes ?? 30;
  } catch (e) { toast(t('status.screen.load_error', '读取屏幕内容查看配置失败: {error}', {error: e.message}), 'err'); }
}
async function saveScreenPeekSettings() {
  const body = {
    enabled: document.getElementById('sp-enabled').checked,
    cooldown_minutes: parseInt(document.getElementById('sp-cooldown').value, 10),
  };
  try {
    await api('POST', '/settings/screen-peek', body);
    toast(t('status.screen.saved', '屏幕内容查看配置已保存'), 'ok');
  } catch (e) {
    if (e.configSaved) return toast(e.message, 'warn');
    toast(t('common.save_failed', '保存失败: {error}', {error: e.message}), 'err');
  }
}


async function loadDeviceFileAgent() {
  const toggle = document.getElementById('device-file-enabled');
  const save = document.getElementById('device-file-save');
  const state = document.getElementById('device-file-state');
  if (!toggle || !save || !state) return;
  try {
    const { flags } = await api('GET', '/settings/feature-flags');
    const item = flags?.device_file_agent;
    if (!item) {
      state.textContent = t('device_file_agent.unavailable', '无法读取状态');
      return;
    }
    toggle.checked = item.enabled;
    toggle.disabled = save.disabled = false;
    state.textContent = t('device_file_agent.state.' + item.effective_state, item.effective_state);
  } catch {
    state.textContent = t('device_file_agent.unavailable', '无法读取状态');
  }
}

async function saveDeviceFileAgent() {
  const toggle = document.getElementById('device-file-enabled');
  const save = document.getElementById('device-file-save');
  if (!toggle || !save || save.disabled) return;
  save.disabled = toggle.disabled = true;
  try {
    await api('PUT', '/settings/feature-flags', {flags: {device_file_agent: toggle.checked}});
  } catch (error) {
    toast(error.message, error.configSaved ? 'warn' : 'err');
  } finally {
    await loadDeviceFileAgent();
  }
}

async function loadBrowserEvidence() {
  const container = document.getElementById('browser-preview-evidence');
  if (!container) return;
  container.replaceChildren();
  try {
    const data = await api('GET', '/observability/device-file-agent');
    for (const row of data.browser_screenshots || []) {
      if (!/^[a-f0-9]{64}$/.test(row.screenshot_sha256) || !/^[a-zA-Z0-9_-]+$/.test(row.task_id)) continue;
      const section = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = `${row.viewport.width} × ${row.viewport.height} · ${row.vision_status} · ${row.screenshot_sha256.slice(0, 12)}`;
      section.append(summary);
      section.addEventListener('toggle', async () => {
        if (!section.open || section.querySelector('img')) return;
        try {
          const response = await fetch(`${BASE}/observability/device-file-agent/browser/${encodeURIComponent(row.task_id)}/${row.screenshot_sha256}`,
            {headers: authHeaders(), cache: 'no-store'});
          if (!response.ok) throw new Error(t('browser_preview.expired', '截图已过期或授权已撤销'));
          const url = URL.createObjectURL(await response.blob());
          const image = document.createElement('img');
          image.alt = t('browser_preview.evidence', '网页截图复核');
          image.style.maxWidth = '100%';
          image.onload = image.onerror = () => URL.revokeObjectURL(url);
          image.src = url;
          if (section.isConnected) section.append(image);
          else URL.revokeObjectURL(url);
        } catch (error) {
          const message = document.createElement('p');
          message.textContent = error.message;
          section.append(message);
        }
      });
      container.append(section);
    }
    if (!container.childElementCount) container.textContent = t('browser_preview.empty', '暂无可复核截图');
  } catch (error) {
    container.textContent = error.message;
  }
}

async function loadComputerUse() {
  const toggle = document.getElementById('cu-enabled');
  const save = document.getElementById('cu-save');
  if (!toggle || !save) return;
  const localTimeout = document.getElementById('cu-local-timeout');
  const cloudTimeout = document.getElementById('cu-cloud-timeout');
  const visionSave = document.getElementById('cu-vision-save');
  const status = document.getElementById('cu-status');
  try {
    const data = await api('GET', '/computer-use/status');
    toggle.checked = data.enabled === true;
    toggle.disabled = save.disabled = false;
    localTimeout.value = data.local_vision_timeout_s;
    cloudTimeout.value = data.cloud_vision_timeout_s;
    localTimeout.disabled = cloudTimeout.disabled = visionSave.disabled = false;
    status.textContent = data.enabled ? (data.device_online
      ? t('computer_use.ready', '设备已授权') : t('computer_use.waiting', '等待桌面授权'))
      : t('computer_use.disabled', '已关闭');
    const values = {
      device: data.device_online ? t('computer_use.online', '在线') : t('computer_use.offline', '离线'),
      scope: data.scope ? t('computer_use.scope.' + data.scope, data.scope) : '–',
      model: [data.model_route || t('routing.computer_use_off', '关闭 · 仅使用 UIA'),
        ...[data.transport_mode, data.vision_state].filter(Boolean).map(value => t('computer_use.vision.' + value, value)),
      ].join(' · '),
      'vision-result': data.last_vision ? [
        t('computer_use.vision.' + data.last_vision.status, data.last_vision.status),
        `${data.last_vision.width} × ${data.last_vision.height}`, `${data.last_vision.elapsed_ms} ms`,
      ].join(' · ') : '–',
      task: data.state ? t('computer_use.task.' + data.state, data.state) : '–',
      actions: data.actions ?? 0,
      latency: (data.average_step_ms ?? 0) + ' ms',
      error: data.last_error || '–',
    };
    for (const [key, value] of Object.entries(values)) {
      document.getElementById('cu-' + key).textContent = value;
    }
  } catch {
    toggle.disabled = save.disabled = true;
    localTimeout.disabled = cloudTimeout.disabled = visionSave.disabled = true;
    status.textContent = t('computer_use.unavailable', '无法读取 Computer Use 状态');
  }
}

async function saveComputerUseVision() {
  const local = document.getElementById('cu-local-timeout');
  const cloud = document.getElementById('cu-cloud-timeout');
  const save = document.getElementById('cu-vision-save');
  if (!local.reportValidity() || !cloud.reportValidity()) return;
  save.disabled = true;
  try {
    await api('PUT', '/computer-use/vision/settings', {
      local_vision_timeout_s: local.valueAsNumber,
      cloud_vision_timeout_s: cloud.valueAsNumber,
    });
    toast(t('common.saved', '已保存'), 'ok');
  } catch (error) {
    toast(t('common.save_failed', '保存失败: {error}', {error: error.message}), 'err');
  }
  await loadComputerUse();
}

async function saveComputerUse() {
  const toggle = document.getElementById('cu-enabled');
  const save = document.getElementById('cu-save');
  save.disabled = true;
  try {
    await api('PUT', '/settings/feature-flags', {flags: {computer_use: toggle.checked}});
    toast(t('common.saved', '已保存'), 'ok');
  } catch (error) {
    if (error.configSaved) toast(error.message, 'warn');
    else toast(t('common.save_failed', '保存失败: {error}', {error: error.message}), 'err');
  }
  await loadComputerUse();
}
