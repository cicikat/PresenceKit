function _statusSet(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value == null || value === '' ? '—' : String(value);
}

function _statusFailure(key) {
  const host = document.getElementById(key === 'runtime' ? 'data-safety-card' : 'status-' + key + '-card');
  StatusPanel.clear(host);
  const field = host?.querySelector('.status-result, .status-summary-item[id], strong[id]');
  if (key === 'runtime') StatusPanel.clear(document.getElementById('stat-row'));
  if (key === 'tts') StatusPanel.action('status-voice-action', '', 'settings');
  if (key === 'scheduler') StatusPanel.action('status-speech-action', 'proactive', 'config');
  if (field) field.textContent = StatusPanel.word('repeat');
}

function _statusLogicalLocation(mode, sessionId) {
  if (mode === 'test') return sessionId ? t('status.data_environment.location_test', '测试沙箱（当前会话）') : t('status.data_environment.location_test_unknown', '测试沙箱');
  if (mode === 'formal') return t('status.data_environment.location_formal', '正式数据区');
  return t('status.data_environment.location_unknown', '数据位置未知');
}

function _statusSessionLabel(mode, sessionId) {
  if (mode !== 'test') return t('status.data_environment.none', '无');
  if (!sessionId) return t('status.data_environment.session_unknown', '测试会话（未提供 ID）');
  const safe = String(sessionId).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 8);
  return safe ? `${t('status.data_environment.session_id', 'ID')} ${safe}…` : t('status.data_environment.session_active', '测试会话已启用');
}

async function _loadStatusRuntime(valid) {
  const d = await api('GET', '/status');
  if (!valid()) return;
  const mode = d.data_mode || 'unknown';
  const modeEl = document.getElementById('s-data-mode');
  if (modeEl) {
    modeEl.textContent = mode === 'test'
      ? t('status.data_environment.test', '测试沙箱')
      : mode === 'formal' ? t('status.data_environment.formal', '正式数据') : mode;
    modeEl.dataset.mode = mode;
    modeEl.className = `badge ${mode === 'test' ? 'badge-warn' : mode === 'formal' ? 'badge-success' : ''}`;
  }
  _statusSet('s-test-session', _statusSessionLabel(mode, d.test_session_id));
  _statusSet('s-data-root', _statusLogicalLocation(mode, d.test_session_id));
  const testCount = Array.isArray(d.test_user_ids) ? d.test_user_ids.length : 0;
  _statusSet('s-test-users', testCount ? t('status.data_environment.quarantined_count', '{count} 个（已隔离）', {count: testCount}) : t('status.data_environment.none', '无'));
  _statusSet('s-users', d.known_user_count);
  _statusSet('s-runtime-state', d.status === 'running' ? t('status.running', '运行中') : (d.status || '—'));
  _statusSet('s-active-sessions', d.active_session_count ?? 0);
  return d;
}

async function _loadStatusModel(valid) {
  const d = await api('GET', '/model-presets');
  if (!valid()) return;
  const profile = d.routing_profiles?.[d.active_routing] || {};
  const chatPreset = profile.chat || d.active_chat_preset || '—';
  _statusSet('s-model-current', chatPreset);
  _statusSet('s-model-routing', d.active_routing || 'default');
  const active = d.active_character_routing;
  const result = document.getElementById('s-model-result');
  if (result) result.textContent = active?.model_routing
    ? [active.label || active.char_id, active.effective_profile, active.resolved_chat_preset].filter(Boolean).join(' · ') : '';
}

async function _loadStatusTts(valid, identity) {
  const [characters, calls] = await Promise.all([
    identity, api('GET', '/observability/api-calls?caller=tts&limit=1').catch(() => null),
  ]);
  if (!valid()) return;
  const id = characters.active_id && characters.active_id !== 'default' ? characters.active_id : '';
  const resolved = await api('GET', voiceEndpoint(id));
  if (!valid()) return;
  if (resolved.char_id != null && (resolved.char_id || '') !== id) throw new Error('scope changed');
  const decision = resolved.voice_decision;
  const conflict = id && decision?.configured_enabled && decision?.blocked_by === 'global_off';
  const {word, describe} = StatusPanel;
  const role = characters.characters?.find(c => c.id === id)?.label || id;
  describe(document.getElementById('s-tts-enabled'), role || t('status.tts.global', '全局默认'),
    conflict ? word('voice') : voiceStatus(decision));
  describe(document.getElementById('s-tts-binding'), word('source'),
    [voiceSource(decision), decision?.provider || resolved.provider].filter(Boolean).join(' · '));
  const recent = calls?.entries?.[0];
  describe(document.getElementById('s-tts-last-result'), word('all'),
    !calls ? word('unknown') : !recent ? t('status.tts.no_last_result', '暂无合成记录')
      : recent.ok ? t('status.tts.last_success', '最近合成：成功') : t('status.tts.last_failed', '最近合成：失败'));
  StatusPanel.action('status-voice-action', decision?.blocked_by === 'global_off' ? 'voice-global' : '',
    decision?.blocked_by === 'global_off' ? 'openVoice' : 'settings');
}

async function _loadStatusProxy(valid) {
  const d = await api('GET', '/proxy');
  if (!valid()) return;
  const modeLabels = {
    follow_global: t('status.proxy.model_follow', '跟随全局代理开关'),
    auto: t('status.proxy.model_auto', '自动按 DNS 选路'),
    direct: t('status.proxy.model_direct', '始终直连'),
    proxy: t('status.proxy.model_proxy', '始终使用代理'),
  };
  const mode = d.model_connection_mode || 'follow_global';
  _statusSet('s-proxy-status', d.enabled ? t('common.enabled', '已启用') : t('common.disabled', '未启用'));
  _statusSet('s-proxy-scope', t('status.proxy.scope_value', '后端出站请求'));
  _statusSet('s-proxy-model-mode', modeLabels[mode] || modeLabels.follow_global);
}

async function _loadStatusScheduler(valid, identity) {
  const [view, roles] = await Promise.all([api('GET', '/admin/autonomy/effective-state'), identity]);
  if (!valid()) return;
  const {talk, char_id: id, daily_evaluation_budget: budget} = view;
  if (!id || roles.active_id !== id) throw new Error('scope changed');
  const role = roles.characters?.find(c => c.id === id)?.label || id;
  const {word, describe} = StatusPanel;
  const used = budget?.used != null && budget?.effective_value != null
    ? budget.used + '/' + budget.effective_value : word('unknown');
  const channels = talk?.delivery_observed === true ? talk.delivery_channel_count ?? word('unknown') : word('unknown');
  const disabled = talk?.reason === 'talk_disabled' && !view.proactive?.evaluation_reason;
  StatusPanel.action('status-speech-action', disabled ? 'role-talk' : 'proactive', disabled ? 'openTalk' : 'config');
  describe(document.getElementById('s-scheduler-status'), role + ' · ' + word('gate'), StatusPanel.talk(view));
  describe(document.getElementById('s-channel-status'), word('evaluate') + ' · ' + word('observed'),
    used + ' · ' + channels);
}

async function _loadStatusAttention(valid) {
  const d = await api('GET', '/logs?lines=20');
  if (!valid()) return;
  const lines = String(d.logs || '').split(/\r?\n/).filter(Boolean);
  _statusSet('s-recent-errors', lines.length ? t('status.attention.has_errors', '{count} 行最近日志', {count: lines.length}) : t('status.attention.none', '暂无最近错误'));
}

async function loadStatus() {
  const valid = StatusPanel.begin('base');
  const host = document.querySelector('#page-status [data-layout-key="status-base"]');
  StatusPanel.connect(host);
  host?.querySelectorAll('.status-result').forEach(el => el.textContent = '');
  const identity = api('GET', '/characters');
  const loaders = {runtime: _loadStatusRuntime, model: _loadStatusModel, tts: _loadStatusTts,
    proxy: _loadStatusProxy, relay: MobileWake.status, scheduler: _loadStatusScheduler, attention: _loadStatusAttention};
  await Promise.all([loadOverview(), ...Object.entries(loaders).map(async ([key, load]) => {
    try { await load(valid, identity); }
    catch { if (valid()) _statusFailure(key); }
  })]);
}

async function reloadConfig() {
  try {
    const d = await api('POST', '/reload');
    toast(d.message, 'ok');
    loadStatus();
  } catch(e) { toast(t('status.error.reload', '热重载失败: {error}', {error: e.message}), 'err'); }
}

// ══════════════════════════════════════════════════════════
//  Logs page
// ══════════════════════════════════════════════════════════
let _runtimeWarningOffset = 0;
const _RUNTIME_WARNING_LIMIT = 50;

function _runtimeWarningIso(id) {
  const raw = document.getElementById(id)?.value || '';
  if (!raw) return '';
  return raw.length === 16 ? `${raw}:00Z` : `${raw}Z`;
}

function _formatRuntimeWarningRow(item) {
  const ts = item.ts || '';
  const level = item.level || '';
  const loggerName = item.logger || '';
  const message = item.message || '';
  const extra = item.exc ? `\n${item.exc}` : '';
  return `${ts} [${level}] ${loggerName}: ${message}${extra}`;
}

function _bindRuntimeWarningFilters() {
  ['rw-start', 'rw-end', 'rw-level', 'rw-logger'].forEach((id) => {
    const el = document.getElementById(id);
    if (!el || el.dataset.rwBound === 'true') return;
    el.addEventListener('change', () => {
      _runtimeWarningOffset = 0;
      loadRuntimeWarnings();
    });
    el.dataset.rwBound = 'true';
  });
}

async function loadLogs() {
  const lines = document.getElementById('log-lines').value;
  try {
    const d = await api('GET', `/logs?lines=${lines}`);
    const box = document.getElementById('log-box');
    box.textContent = d.logs || t('dynamic.logs.empty', '（日志为空）');
    box.scrollTop = box.scrollHeight;
    if (d.total_lines !== undefined) {
      document.getElementById('log-meta').textContent = t(
        'logs.meta',
        '共 {total} 行，显示最后 {lines} 行',
        {total: d.total_lines, lines},
      );
    }
  } catch(e) { toast(t('dynamic.logs.load_failed', '加载日志失败: {error}', {error: e.message}), 'err'); }
  _bindRuntimeWarningFilters();
  loadRuntimeWarnings();
}

async function clearLogs() {
  if (!confirm(t('dynamic.logs.clear_confirm', '确定清空错误日志吗？'))) return;
  try {
    const d = await api('DELETE', '/logs');
    toast(d.message, 'ok');
    document.getElementById('log-box').textContent = t('dynamic.logs.cleared', '（日志已清空）');
    document.getElementById('log-meta').textContent = '';
  } catch(e) { toast(t('dynamic.logs.clear_failed', '清空失败: {error}', {error: e.message}), 'err'); }
}

async function loadRuntimeWarnings() {
  const box = document.getElementById('rw-box');
  const meta = document.getElementById('rw-meta');
  const faults = document.getElementById('rw-faults');
  if (!box) return;
  const params = new URLSearchParams();
  const start = _runtimeWarningIso('rw-start');
  const end = _runtimeWarningIso('rw-end');
  const level = document.getElementById('rw-level')?.value || '';
  const loggerName = document.getElementById('rw-logger')?.value.trim() || '';
  if (start) params.set('start', start);
  if (end) params.set('end', end);
  if (level) params.set('level', level);
  if (loggerName) params.set('logger', loggerName);
  params.set('offset', String(_runtimeWarningOffset));
  params.set('limit', String(_RUNTIME_WARNING_LIMIT));
  try {
    const d = await api('GET', `/logs/runtime-warnings?${params.toString()}`);
    const items = Array.isArray(d.items) ? d.items : [];
    box.textContent = items.length
      ? items.map(_formatRuntimeWarningRow).join('\n\n')
      : t('logs.runtime.empty', '（当前时间窗没有 WARNING+ 记录）');
    const unread = (d.unreadable_days || []).length;
    const truncated = (d.truncated_days || []).length;
    meta.textContent = t(
      'logs.runtime.meta',
      '保留 {from} 至 {to}（{days} 天，UTC）；共 {total} 条，显示 {offset}-{end}；截断日 {truncated}；不可读日 {unreadable}',
      {
        from: d.retention_from || '—',
        to: d.retention_to || '—',
        days: d.retention_days || 14,
        total: d.total || 0,
        offset: d.offset || 0,
        end: (d.offset || 0) + items.length,
        truncated,
        unreadable: unread,
      },
    );
    const faultNotes = [];
    if (unread) {
      faultNotes.push(t(
        'logs.runtime.unreadable',
        '有 {count} 个轮转文件不可读，不能当作没有 warning。{error}',
        {count: unread, error: d.unreadable_error || ''},
      ));
    }
    if (truncated) {
      faultNotes.push(t(
        'logs.runtime.truncated',
        '容量上限已截断：{days}',
        {days: (d.truncated_days || []).join(', ')},
      ));
    }
    if ((d.dropped_records || 0) > 0) {
      faultNotes.push(t(
        'logs.runtime.dropped',
        '写入失败丢弃 {count} 条',
        {count: d.dropped_records},
      ));
    }
    faults.textContent = faultNotes.join(' · ');
    window._runtimeWarningHasMore = Boolean(d.has_more);
  } catch(e) {
    box.textContent = t('logs.runtime.load_failed', '加载运行日志失败: {error}', {error: e.message});
    if (meta) meta.textContent = '';
    if (faults) faults.textContent = t('logs.runtime.query_failed_not_empty', '查询失败，不能当作没有 warning。');
    window._runtimeWarningHasMore = false;
    toast(t('logs.runtime.load_failed', '加载运行日志失败: {error}', {error: e.message}), 'err');
  }
}

function reloadRuntimeWarnings() {
  _runtimeWarningOffset = 0;
  loadRuntimeWarnings();
}

function runtimeWarningsPrev() {
  if (_runtimeWarningOffset <= 0) return;
  _runtimeWarningOffset = Math.max(0, _runtimeWarningOffset - _RUNTIME_WARNING_LIMIT);
  loadRuntimeWarnings();
}

function runtimeWarningsNext() {
  if (window._runtimeWarningHasMore !== true) return;
  _runtimeWarningOffset += _RUNTIME_WARNING_LIMIT;
  loadRuntimeWarnings();
}

// ══════════════════════════════════════════════════════════
//  Memory modal
// ══════════════════════════════════════════════════════════
let memoryEditor;
async function readBoundMemory(binding, section, path) {
  if (!binding || binding.uid !== _currentUser) return;
  const editor = binding[section] = {};
  const data = await api('GET', path + (binding.query || ''), undefined, {editor});
  if (binding !== memoryEditor || binding[section] !== editor) return;
  if (!editor.tag || !data.char_id || (binding.char && data.char_id !== binding.char)) {
    binding[section] = {};
    throw new Error(t('editor.refresh','请刷新后重新选择编辑角色'));
  }
  binding.char = data.char_id;
  binding.query = '?char_id='+encodeURIComponent(binding.char);
  document.getElementById('mem-modal-title').textContent = binding.uid+' · '+binding.char;
  return data;
}
function openMemModal(uid) {
  memoryEditor = {uid};
  _currentUser = uid;
  document.getElementById('mem-modal-title').textContent = `用户记忆：${uid}`;
  AdminModal.open(document.getElementById('mem-modal'), closeMemModal);
  memTab('profile');
}

function closeMemModal() {
  memoryEditor = null;
  closeProfileEdit();
  AdminModal.close(document.getElementById('mem-modal'));
  _currentUser = null;
}

function memTab(tab) {
  ['profile','history'].forEach(t => {
    document.getElementById(`mem-${t}-panel`).style.display = t === tab ? '' : 'none';
    document.getElementById(`mt-${t}`).classList.toggle('btn-primary', t === tab);
    document.getElementById(`mt-${t}`).classList.toggle('btn-ghost',   t !== tab);
  });
  if (tab === 'profile') loadProfile();
  if (tab === 'history') loadHistory();
}

async function loadProfile() {
  const uid = _currentUser;
  try {
    const d = await readBoundMemory(memoryEditor, 'profile', `/users/${uid}/profile`);
    if (!d) return;
    const p = d.profile || {};
    const el = document.getElementById('profile-view');
    el.innerHTML = `<div class="profile-grid">
      ${[['姓名/称呼','name'],['所在地','location'],['职业/学校','occupation'],['兴趣爱好','interests'],['宠物','pets']].map(([lbl, key]) =>
        `<div class="profile-field"><div class="lbl">${lbl}</div><div class="val">${p[key] ? `<span class="i18n-raw">${escapeHtml(String(p[key]))}</span>` : '<span style="color:var(--muted)">未知</span>'}</div></div>`
      ).join('')}
      <div class="profile-field" style="grid-column:1/-1">
        <div class="lbl">重要事实</div>
        <div class="val">${(p.important_facts||[]).length
          ? (p.important_facts).map(f => `<div class="i18n-raw" style="margin-bottom:3px">• ${escapeHtml(String(f))}</div>`).join('')
          : '<span style="color:var(--muted)">暂无</span>'
        }</div>
      </div>
    </div>`;
  } catch(e) { toast('加载画像失败: ' + e.message, 'err'); }
}

async function loadHistory() {
  const uid = _currentUser;
  try {
    const d = await readBoundMemory(memoryEditor, 'history', `/memory/${uid}/short-term`);
    if (!d) return;
    const msgs = d.history || [];
    const el = document.getElementById('msg-list');
    if (!msgs.length) { el.innerHTML = '<div class="empty">暂无对话历史</div>'; return; }
    el.innerHTML = msgs.map(m =>
      `<div class="msg ${m.role}">
        <div class="role">${m.role === 'user' ? '用户' : 'Bot'}</div>
        <div class="i18n-raw">${escapeHtml(m.content)}</div>
      </div>`
    ).join('');
    el.scrollTop = el.scrollHeight;
  } catch(e) { toast('加载历史失败: ' + e.message, 'err'); }
}

async function clearMemoryPart(part) {
  const uid = _currentUser;
  const binding = memoryEditor;
  const editor = part === 'short-term' ? binding?.history : binding?.profile;
  if (!editor?.tag || !binding.query) return toast(t('editor.refresh','请刷新后重新选择编辑角色'),'warn');
  const labels = {'short-term':'短期历史','profile':'画像'};
  if (!confirm(`确定清空用户 ${uid} 的${labels[part]}吗？`)) return;
  try {
    let d;
    if (part === 'short-term') d = await api('DELETE', `/memory/${uid}/short-term`+binding.query, undefined, {editor});
    else if (part === 'profile') {
      d = await api('PUT', `/users/${uid}/profile`+binding.query, {
        name:null, location:null, pets:null, interests:null, occupation:null, important_facts:[]
      }, {editor});
    }
    toast(d.message, 'ok');
    if (binding !== memoryEditor) return;
    if (part === 'short-term') loadHistory();
    else if (part === 'profile') loadProfile();
  } catch(e) { toast('清空失败: ' + e.message, 'err'); }
}

async function clearAllMemory() {
  const binding = memoryEditor;
  if (!binding?.profile?.tag || !binding.history?.tag || !binding.query)
    return toast(t('editor.review_both','请先核对画像和短期历史'),'warn');
  const uid = _currentUser;
  if (!confirm(`确定清除用户 ${uid} 的所有记忆（历史 + 画像）吗？`)) return;
  try {
    const d = await api('DELETE', `/users/${uid}/memory`+binding.query, undefined,
                        {editor:binding.profile,historyTag:binding.history.tag});
    if (binding !== memoryEditor) return;
    toast(d.message, 'ok');
    loadProfile();
  } catch(e) { toast('清除失败: ' + e.message, 'err'); }
}

// ── Profile edit ──
async function editProfile() {
  const uid = _currentUser;
  try {
    const d = await readBoundMemory(memoryEditor, 'draft', `/users/${uid}/profile`);
    if (!d) return;
    const p = d.profile || {};
    document.getElementById('pe-name').value       = p.name || '';
    document.getElementById('pe-location').value   = p.location || '';
    document.getElementById('pe-occupation').value = p.occupation || '';
    document.getElementById('pe-interests').value  = p.interests || '';
    document.getElementById('pe-pets').value       = p.pets || '';
    document.getElementById('pe-facts').value      = (p.important_facts||[]).join('\n');
    document.getElementById('profile-edit-modal').classList.add('open');
  } catch(e) { toast('加载画像失败: ' + e.message, 'err'); }
}

function closeProfileEdit() { document.getElementById('profile-edit-modal').classList.remove('open'); }

async function saveProfile() {
  const uid = _currentUser;
  const facts = document.getElementById('pe-facts').value
    .split('\n').map(s => s.trim()).filter(Boolean);
  const body = {
    name:           document.getElementById('pe-name').value || null,
    location:       document.getElementById('pe-location').value || null,
    occupation:     document.getElementById('pe-occupation').value || null,
    interests:      document.getElementById('pe-interests').value || null,
    pets:           document.getElementById('pe-pets').value || null,
    important_facts: facts,
  };
  try {
    const binding = memoryEditor;
    if (!binding?.draft?.tag || !binding.query) return toast(t('editor.refresh','请刷新后重新选择编辑角色'),'warn');
    const d = await api('PUT', `/users/${uid}/profile`+binding.query, body, {editor:binding.draft});
    if (binding !== memoryEditor) return;
    toast(d.message, 'ok');
    closeProfileEdit();
    loadProfile();
  } catch(e) { toast('保存失败: ' + e.message, 'err'); }
}

// ══════════════════════════════════════════════════════════
//  Lorebook
// ══════════════════════════════════════════════════════════
