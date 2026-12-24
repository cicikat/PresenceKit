let _toolsControl = null;

const _KNOWN_TOOL_CATEGORIES = ['info', 'self', 'schedule', 'life', 'desktop', 'memory', 'system', 'fs', 'phone_control', 'self_management', 'mcp'];

function _toolExposureCategories() {
  const categories = new Set(_KNOWN_TOOL_CATEGORIES);
  for (const tool of (_toolsControl?.tools || [])) categories.add(tool.category);
  for (const path of ['path_a', 'path_c']) {
    for (const category of (_toolsControl?.path_exposure?.[path]?.categories || [])) categories.add(category);
  }
  return [...categories].filter(Boolean).sort();
}

function _toolCategoryLabel(category) {
  const label = t(`tools.category.${category}`, category);
  return `${label} \`${category}\``;
}

function _toolUiDescription(tool) {
  // This is presentation-only. The canonical description in the registered
  // schema remains untouched and is still sent to the model/tool loop.
  return t(`tools.description.${tool.name}`, tool.description || '');
}

function _renderPathExposure() {
  const root = document.getElementById('tools-path-exposure');
  if (!root || !_toolsControl) return;
  const categories = _toolExposureCategories();
  const pathLabels = {
    path_a: t('tools.path_a', 'Path A (预探针)'),
    path_c: t('tools.path_c', 'Path C (工具循环)'),
  };
  root.innerHTML = ['path_a', 'path_c'].map(path => {
    const selected = new Set(_toolsControl.path_exposure?.[path]?.categories || []);
    const checks = categories.map(category => `<label class="checkbox-row" style="margin:2px 10px 2px 0"><input type="checkbox" data-tool-path-category="${path}" data-tool-category="${escapeHtml(category)}" ${selected.has(category) ? 'checked' : ''}><span>${escapeHtml(_toolCategoryLabel(category))}</span></label>`).join('');
    return `<div style="padding:10px 0;border-top:1px solid var(--border)"><strong>${pathLabels[path]}</strong><div style="display:flex;flex-wrap:wrap;margin-top:6px">${checks || `<span style="color:var(--muted);">${escapeHtml(t('tools.no_categories', '没有可配置的工具类别'))}</span>`}</div></div>`;
  }).join('');
}

function _renderToolsRegistry() {
  const root = document.getElementById('tools-registry-list');
  if (!root || !_toolsControl) return;
  const rows = (_toolsControl.tools || []).filter(tool => !tool.frozen).map(tool => {
    const frozen = tool.frozen === true;
    const execution = `<span class="badge" data-tool-state="${escapeHtml(tool.name)}" data-enabled="${tool.execution_enabled}">${escapeHtml(tool.execution_enabled ? t("common.enabled", "已开启") : t("common.disabled", "已关闭"))}</span>`;
    return `<tr><td><strong><code>${escapeHtml(tool.name)}</code></strong><div style="color:var(--muted)">${escapeHtml(_toolUiDescription(tool))}</div></td><td>${escapeHtml(_toolCategoryLabel(tool.category))}</td><td>${execution}</td></tr>`;
  }).join('');
  root.innerHTML = rows ? `<div class="tbl-wrap"><table><thead><tr><th>${escapeHtml(t('tools.name', '工具'))}</th><th>${escapeHtml(t('tools.category', '分类'))}</th><th>${escapeHtml(t('tools.execution', '执行'))}</th></tr></thead><tbody>${rows}</tbody></table></div>` : `<div class="empty">${escapeHtml(t('tools.empty', '没有已注册工具'))}</div>`;
  const count = document.getElementById('tools-exposure-count');
  if (count) {
    const n = (_toolsControl.tools || []).length;
    count.textContent = t('tools.exposure_count', '{count} 个工具', { count: n });
    count.className = n > 16 ? 'badge badge-danger' : 'badge badge-success';
  }
}

function refreshToolExecutionStates(tools) {
  const states=new Map((tools || []).map(tool=>[tool.name,tool.execution_enabled]));
  for (const tool of _toolsControl?.tools || []) {
    if (states.has(tool.name)) tool.execution_enabled=states.get(tool.name);
  }
  document.querySelectorAll('[data-tool-state]').forEach(node=>{
    if (!states.has(node.dataset.toolState)) return;
    const enabled=states.get(node.dataset.toolState);
    node.dataset.enabled=String(enabled);
    node.textContent=enabled?t('common.enabled','已开启'):t('common.disabled','已关闭');
  });
}

function _renderWeatherProxy() {
  if (!_toolsControl) return;
  const weatherProxy = document.getElementById('tools-weather-use-proxy');
  if (weatherProxy) weatherProxy.checked = _toolsControl.weather?.use_proxy === true;
  const weatherStatus = document.getElementById('tools-weather-status');
  if (weatherStatus) weatherStatus.textContent = _toolsControl.weather?.use_proxy
    ? t('tools.weather_proxy_on', '当前天气请求走全局代理')
    : t('tools.weather_proxy_off', '当前天气请求直连，不走全局代理');
}

function _renderToolsPage() {
  _renderWeatherProxy();
  _renderPathExposure();
  _renderToolsRegistry();
}

async function loadToolsPage(initial) {
  if (document.getElementById('xhs-enabled')) loadXiaohongshuSettings();
  const root = document.getElementById('tools-registry-list');
  if (root && !root.childNodes.length) root.textContent=t('common.loading','加载中…');
  try { _toolsControl = Array.isArray(initial?.tools)?initial:await api('GET', '/settings/tools'); _renderToolsPage(); }
  catch (error) { if (root) root.textContent=t('common.load_failed','加载失败: {error}',{error:error.message}); }
}

function showXiaohongshuSettings(data) {
  document.getElementById('xhs-enabled').checked = data.enabled;
  document.getElementById('xhs-local-service').checked = !!data.local_service;
  document.getElementById('xhs-reader-url').value = data.reader_url || '';
  document.getElementById('xhs-max-comments').value = data.max_comments;
  document.getElementById('xhs-max-images').value = data.max_images;
  document.getElementById('xhs-settings-status').textContent = !data.enabled ? t('xhs.disabled', '已关闭') :
    !data.configured ? t('xhs.no_address', '已开启，但尚未配置读取服务') : t('xhs.configured', '配置已保存；仍需允许模型使用此工具。服务和登录状态见下方。');
  changeXiaohongshuMode();
  showXiaohongshuRuntime(data.local_runtime || {});
}

function changeXiaohongshuMode() {
  const local = document.getElementById('xhs-local-service').checked;
  const address = document.getElementById('xhs-reader-url');
  address.readOnly = local;
  if (local) address.value = 'http://127.0.0.1:18060';
  document.getElementById('xhs-local-controls').hidden = !local;
}

function showXiaohongshuRuntime(data) {
  const state = data.state || 'not_started';
  const login = data.login_status || 'not_checked';
  document.getElementById('xhs-runtime-status').textContent = [
    data.installed ? t('xhs.installed', '已安装') : t('xhs.not_installed', '尚未安装'),
    t(`xhs.state.${state}`, state), t(`xhs.login.${login}`, login),
    data.install_state === 'installing' ? t('xhs.installing', '正在安装，请稍后刷新') : '',
    data.install_error ? t('xhs.install_failed', '安装失败，请检查 Go 版本和 GitHub 网络连接，或按文档执行安装命令') : '',
    !data.installer_available && !data.installed ? t('xhs.go_required', '后端未找到 Go，请先安装 Go 并重启后端') : '',
  ].filter(Boolean).join(' · ');
  document.getElementById('xhs-install').disabled = !!data.installed || data.install_state === 'installing' || !data.installer_available || !data.supported;
  for (const id of ['xhs-login', 'xhs-check-login']) document.getElementById(id).disabled = !['running', 'reused'].includes(state);
}

async function refreshXiaohongshuStatus() {
  try { showXiaohongshuRuntime((await api('GET', '/settings/xiaohongshu')).local_runtime || {}); }
  catch (e) { document.getElementById('xhs-operation-status').textContent = e.message; }
}

async function installXiaohongshu() {
  try { showXiaohongshuRuntime(await api('POST', '/settings/xiaohongshu/install')); }
  catch (e) { document.getElementById('xhs-operation-status').textContent = e.message; }
}

async function _xiaohongshuLogin(action) {
  const status = document.getElementById('xhs-operation-status');
  const img = document.getElementById('xhs-qrcode');
  status.textContent = t('xhs.checking', '正在连接小红书，请稍候…');
  img.hidden = true;
  img.removeAttribute('src');
  try {
    const data = await api('POST', `/settings/xiaohongshu/login/${action}`);
    status.textContent = t(`xhs.login.${data.login_status}`, data.login_status);
    if (data.img && /^data:image\/png;base64,/.test(data.img)) {
      img.src = data.img;
      img.hidden = false;
      status.textContent = t('xhs.scan_hint', '用小红书 App 扫码并确认，4 分钟内有效；完成后点击“我已扫码 / 检查登录”。');
      setTimeout(() => { if (img.src === data.img) { img.hidden = true; img.removeAttribute('src'); } }, 240000);
    }
    await refreshXiaohongshuStatus();
  } catch (e) { status.textContent = t('xhs.login_failed', '登录检查失败，请检查小红书网络连接或稍后重试') + ': ' + e.message; }
}

function loginXiaohongshu() { return _xiaohongshuLogin('qrcode'); }
function checkXiaohongshuLogin() { return _xiaohongshuLogin('status'); }

async function loadXiaohongshuSettings() {
  try { showXiaohongshuSettings(await api('GET', '/settings/xiaohongshu')); }
  catch (e) { document.getElementById('xhs-settings-status').textContent = t('xhs.load_failed', '读取小红书设置失败'); }
}

async function saveXiaohongshuSettings() {
  try {
    showXiaohongshuSettings(await api('PUT', '/settings/xiaohongshu', {
      enabled: document.getElementById('xhs-enabled').checked,
      local_service: document.getElementById('xhs-local-service').checked,
      reader_url: document.getElementById('xhs-reader-url').value.trim(),
      max_comments: Number(document.getElementById('xhs-max-comments').value),
      max_images: Number(document.getElementById('xhs-max-images').value),
    }));
    toast(t('xhs.saved', '小红书设置已保存，服务状态将在数秒内更新'), 'ok');
  } catch (e) { document.getElementById('xhs-settings-status').textContent = `保存失败：${e.message || e}`; }
}

async function savePathExposure(button) {
  if (!_toolsControl || button?.hasAttribute('aria-busy')) return;
  const exposure = {};
  for (const path of ['path_a', 'path_c']) {
    exposure[path] = {
      categories: [...document.querySelectorAll(`[data-tool-path-category="${path}"]:checked`)]
        .map(input => input.dataset.toolCategory),
    };
  }
  button?.setAttribute('aria-busy','true');
  try {
    const result = await api('PUT', '/settings/tools', { exposure });
    if (button?.isConnected===false) return;
    if (result.path_exposure) {
      _toolsControl.path_exposure=result.path_exposure;
      document.querySelectorAll('[data-tool-path-category]').forEach(input=>{
        const {toolPathCategory:path,toolCategory:category}=input.dataset;
        const actual=result.path_exposure[path]?.categories;
        if (actual && input.checked===exposure[path].categories.includes(category))
          input.checked=actual.includes(category);
      });
    }
    toast(t('tools.path_saved', 'Path A/Path C categories saved; QQ, desktop, and mobile share the same Path A settings.'), 'ok');
  } catch (error) { toast(error.message, 'err'); }
  finally {button?.removeAttribute('aria-busy');}
}

async function saveToolExecution(name) {
  const input = document.querySelector(`[data-tool="${CSS.escape(name)}"]`);
  if (!input) return;
  try {
    _toolsControl = await api('PUT', '/settings/tools', { execution_enabled: { [name]: input.checked } });
    toast(t('tools.execution_saved', '全局执行开关已热更新'), 'ok');
    _renderToolsPage();
  } catch (error) { toast(error.message, 'err'); await loadToolsPage(); }
}

async function saveWeatherProxy() {
  const input = document.getElementById('tools-weather-use-proxy');
  if (!input || !_toolsControl) return;
  if (input.hasAttribute('aria-busy')) {input.checked=!input.checked;return;}
  input.setAttribute('aria-busy','true');
  const value=input.checked;
  try {
    const result = await api('PUT', '/settings/tools', { weather: { use_proxy: value } });
    _toolsControl.weather=result.weather ?? {use_proxy:value};
    _renderWeatherProxy();
    toast(t('tools.weather_saved','天气直连设置已热更新'),'ok');
  } catch (error) {
    input.checked=!value;
    toast(error.message,'err');
  } finally { input.removeAttribute('aria-busy'); }
}

function workbenchToolTarget() {
  const picker = document.getElementById('feature-flag-context');
  if (!picker && !featureFlagContextRequest && !featureFlagContextChar) return {mode:'running'};
  const bound = centerEditor.workbench;
  if (!picker || picker.disabled || !bound || !centerEditor.tag || bound.session !== _loginSequence
      || bound.request !== featureFlagContextRequest || picker.value !== featureFlagContextChar
      || (bound.target.char_id || '') !== picker.value) {
    throw new Error(designText('请在功能开关中重新选择编辑对象', 'Choose the editing target in Feature switches again'));
  }
  return bound.target;
}

async function enableAllInternalTools(button) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try {
    const path = '/settings/tools/enable-all-internal';
    const target = workbenchToolTarget();
    const session = _loginSequence;
    const context = featureFlagContextRequest;
    const stillCurrent = () => {
      const selected = workbenchToolTarget();
      if (session !== _loginSequence || context !== featureFlagContextRequest ||
          selected.mode !== target.mode || selected.char_id !== target.char_id) {
        throw new Error(designText('编辑对象已变化，请重新预览', 'Editing target changed. Review again.'));
      }
    };
    const plan = await api('POST', '/settings/tools/enable-all-internal/preview', target);
    stillCurrent();
    if (plan?.target?.mode !== target.mode || plan.target.char_id !== target.char_id ||
        (target.mode !== 'global' && (!plan.role?.character || (target.char_id && plan.role.character !== target.char_id)))) {
      throw new Error(designText('无法核对编辑对象', 'Cannot verify editing target'));
    }
    const approval = await reviewPermissionChanges(plan);
    if (!approval) return;
    stillCurrent();
    const result = await api('POST', path, approval);
    if (!result?.ok || result.target?.mode !== target.mode || result.target.char_id !== target.char_id ||
        (target.mode !== 'global' && result.role?.character !== plan.role.character)) {
      throw new Error(designText('未确认授权结果，请刷新核对', 'Could not verify the result. Refresh to check.'));
    }
    if (session !== _loginSequence) return;
    if (target.mode === 'global') {
      _toolsControl = result;
      if (document.getElementById('tools-registry-list')) _renderToolsPage();
      if (typeof refreshToolExecutionStates === 'function') refreshToolExecutionStates(result.tools);
      toast(designText('全局工具权限已保存', 'Global tool permissions saved'), 'ok');
    } else {
      toast(designText('角色工具权限已保存：', 'Tool permissions saved for ') + result.role.character, 'ok');
    }
    if (typeof queueCenterState === 'function') queueCenterState();
  } catch (error) {
    toast(error.configSaved ? error.message : t('settings_center.save_error', '保存失败：{error}', { error: error.message }), 'err');
  } finally {
    if (button) button.disabled = false;
  }
}
