async function _loadSetupCoplayGames({inline = false} = {}) {
  const mounted = document.getElementById('setup-coplay-games-list');
  if (!mounted) return;
  refreshSetupCoplayStatus();
  try {
    const { game_whitelist } = await api('GET', '/settings/coplay-games');
    if (!mounted.isConnected) return;
    _renderSetupCoplayGames(game_whitelist || []);
  } catch (e) {
    if (!mounted.isConnected) return;
    if (inline) throw e;
    toast(t('setup.coplay.load_error', '加载 coplay 游戏白名单失败: {error}', {error: _setupErrMsg(e)}), 'err');
  }
}

async function refreshSetupCoplayStatus() {
  const root = document.getElementById('setup-coplay-collection-status');
  if (!root) return;
  try {
    const state = await api('GET', '/coplay/state');
    const collection = state.collection;
    if (!collection) { root.textContent = t('setup.coplay.no_collection', '后端尚未提供采集状态'); return; }
    if (collection.source === 'backend_local') {
      root.textContent = designText('本机采集', 'Local capture');
      return;
    }
    const freshness = collection.fresh ? t('setup.coplay.fresh', '设备报告有效') : t('setup.coplay.stale', '设备离线或报告已过期');
    const permission = collection.frame_authorized ? t('setup.coplay.frames_on', '已授权游戏窗口截图') : t('setup.coplay.frames_off', '当前未授权截图');
    const reason = collection.blocked_reason ? ` · ${collection.blocked_reason}` : '';
    root.textContent = `${t('setup.coplay.device_source', '用户电脑采集')} · ${freshness} · ${permission}${reason}`;
  } catch (error) {
    root.textContent = t('setup.coplay.collection_error', '采集状态读取失败：{error}', {error: _setupErrMsg(error)});
  }
}

async function saveSetupCoplayGames() {
  const game_whitelist = _readSetupCoplayGames();
  if (!game_whitelist) return;
  try {
    await api('PUT', '/settings/coplay-games', { game_whitelist });
    toast(t('setup.coplay.saved', 'coplay 游戏白名单已保存'), 'ok');
    _loadSetupCoplayGames();
  } catch (e) {
    toast(t('common.save_failed', '保存失败: {error}', {error: _setupErrMsg(e)}), 'err');
  }
}

function _gameRow(value = {}) { return `<div class="form-row" data-setup-game><input type="text" data-name placeholder="${designText('游戏名称', 'Game name')}" value="${escapeHtml(value.name || '')}"><input type="text" data-process placeholder="${designText('进程名称', 'Process name')}" value="${escapeHtml(value.process_name || '')}"><input type="text" data-save-dir placeholder="${designText('存档目录（可选）', 'Save directory (optional)')}" value="${escapeHtml(value.save_dir || '')}"><button type="button" class="btn btn-ghost btn-sm" data-action="removeSetupRow">Remove</button></div>`; }
function _renderSetupCoplayGames(values) { const root=document.getElementById('setup-coplay-games-list'); root.innerHTML=(values.length?values:[{}]).map(_gameRow).join(''); bindPageActions(root); }
function addSetupCoplayGame() { const root=document.getElementById('setup-coplay-games-list'); root.insertAdjacentHTML('beforeend', _gameRow()); bindPageActions(root); }
function _readSetupCoplayGames() { const result=[];for(const row of document.querySelectorAll('[data-setup-game]')){const name=row.querySelector('[data-name]').value.trim(),process_name=row.querySelector('[data-process]').value.trim(),save_dir=row.querySelector('[data-save-dir]').value.trim();if(!name&&!process_name&&!save_dir)continue;if(!name||!process_name){toast('Each game needs a name and process name.','err');return null;}result.push({...{name,process_name},...(save_dir?{save_dir}:{})});}return result; }

async function downloadStardewPairing() {
  const input = document.getElementById('sv-url');
  const status = document.getElementById('sv-status');
  try {
    const url = new URL(input.value.trim() || location.origin);
    if (url.username || url.password || url.pathname !== '/' || url.search || url.hash ||
        !(url.protocol === 'https:' || (url.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)))) {
      status.textContent = '请填写本机 HTTP 或远程 HTTPS 后端地址。';
      return;
    }
    if (!confirm('将创建专用密钥，模组会连接到 ' + url.origin + '。确认这是你的后端？')) return;
    const key = await api('POST', '/auth/tokens', {label: 'stardew-' + Date.now(), profile: 'companion'});
    if (!key.token) throw new Error();
    const blob = new Blob([JSON.stringify({Endpoint: url.origin, Token: key.token})], {type: 'application/json'});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'pairing.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    status.textContent = '已创建 ' + key.label + '，请将 pairing.json 放进模组目录。';
  } catch (error) {
    status.textContent = '配对失败，请检查地址和管理权限。';
  }
}

async function checkStardewEvents() {
  const status = document.getElementById('sv-status');
  try {
    const result = await api('GET', '/observability/companion-events');
    const last = result.receipts.latest_created_at;
    status.textContent = last ? '仅陪伴 · 最近事件 ' + new Date(last * 1000).toLocaleString() : '尚未收到星露谷事件';
  } catch (error) {
    status.textContent = '无法获取通信记录，请检查读取权限。';
  }
}
