async function loadObserveListening() {
  const flagsEl = document.getElementById('obs-listening-flags');
  const playerEl = document.getElementById('obs-listening-player');
  const eventsEl = document.getElementById('obs-listening-events');
  if (!flagsEl || !playerEl) return;
  flagsEl.textContent = playerEl.textContent = t('common.loading', '加载中…');
  if (eventsEl) eventsEl.textContent = '';
  const uid = (document.getElementById('obs-listening-uid')?.value || '').trim();
  const query = uid ? `?uid=${encodeURIComponent(uid)}` : '';
  try {
    const data = await api('GET', `/observability/listening${query}`);
    const flags = data.audio_music || {};
    flagsEl.innerHTML = ['speech_analysis', 'music_analysis', 'music_control', 'music_autonomy'].map(name => {
      const item = flags[name] || {};
      return `<p><strong>${escapeHtml(t('flag.' + name, name))}</strong> · desired ${item.desired_enabled ? 'on' : 'off'} · effective ${escapeHtml(item.effective_state || 'unknown')}${item.blocking_reason ? ' · ' + escapeHtml(item.blocking_reason) : ''}</p>`;
    }).join('');
    const session = data.session || {};
    const caps = data.capabilities || {};
    playerEl.innerHTML = [
      `${t('observe.listening.host_online', '宿主在线')}：${session.host_online ? 'yes' : 'no'}`,
      `${t('observe.listening.claimed_playing', '声称正在播放')}：${session.claimed_playing ? 'yes' : 'no'}`,
      `${t('observe.listening.revision', '队列 revision')}：${escapeHtml(String(session.revision ?? '—'))}`,
      `${t('observe.listening.generation', 'generation')}：${escapeHtml(String(session.generation ?? '—'))}`,
      `${t('observe.listening.state', '播放状态')}：${escapeHtml(String(session.state || '—'))}`,
      `${t('observe.listening.threshold', '计数口径')}：${escapeHtml(String(data.listen_threshold_rule || ''))}`,
      `${t('observe.listening.adapter', 'adapter')}：${escapeHtml(String(caps.adapter || '—'))} · ${escapeHtml(String(caps.disconnect_policy || ''))}`,
      `${t('observe.listening.not_netease', '网易云/媒体键不是这个宿主')}：${caps.netease_or_media_key === false ? 'ok' : '—'}`,
      `${t('observe.listening.notes_omitted', '注释与历史正文已省略')}：${data.notes_omitted && data.history_bodies_omitted ? 'yes' : 'no'}`,
      `${t('observe.listening.suppress', '最近 stimulus 抑制')}：${escapeHtml(String((data.music_autonomy || {}).last_suppress_reason || '—'))}`,
    ].map(line => `<p>${line}</p>`).join('');
    if (eventsEl) eventsEl.textContent = JSON.stringify(data.last_events || [], null, 2);
  } catch (error) {
    flagsEl.textContent = t('observe.listening.load_failed', '加载失败：{error}', {error: error.message});
    playerEl.textContent = '';
  }
}

async function loadObserveMood() {
  const eventsEl = document.getElementById('obs-affect-events');
  if (eventsEl) {
    eventsEl.textContent = '加载中…';
    api('GET', '/mood/events?limit=20').then(data => {
      eventsEl.textContent = JSON.stringify(data, null, 2);
    }).catch(error => { eventsEl.textContent = '加载失败：' + error.message; });
  }
  const activityEl = document.getElementById('obs-activity-records');
  if (activityEl) {
    activityEl.textContent = '加载中…';
    api('GET', '/activity/records').then(data => {
      activityEl.textContent = JSON.stringify(data, null, 2);
    }).catch(error => { activityEl.textContent = '加载失败：' + error.message; });
  }
  const moodEl   = document.getElementById('obs-mood-raw');
  const gardenEl = document.getElementById('obs-garden-raw');
  moodEl.textContent = gardenEl.textContent = '加载中…';
  try {
    const d = await api('GET', '/mood/state');
    moodEl.textContent = JSON.stringify(d, null, 2);
    const summary = document.getElementById('obs-affect-summary');
    if (summary) summary.textContent = t('observe.affect.summary', '外在表达：{expression}；内在感受：{emotions}；调节：{strategy}；模式：{mode}', {
      expression: d.current || '—',
      emotions: Object.entries(d.affect?.emotions || {}).filter(([,v]) => v >= .04).map(([k]) => k).join(' / ') || '—',
      strategy: d.affect?.strategy || 'none', mode: d.affect?.enabled ? 'enabled' : 'expression-only',
    });
  } catch(e) {
    moodEl.textContent = '加载失败：' + e.message;
  }
  try {
    const d = await api('GET', '/garden/state');
    gardenEl.textContent = JSON.stringify(d, null, 2);
  } catch(e) {
    gardenEl.textContent = '加载失败：' + e.message;
  }
}

// ══════════════════════════════════════════════════════════
//  观测页：梦境状态
// ══════════════════════════════════════════════════════════
async function loadObserveDream() {
  const rawEl   = document.getElementById('obs-dream-raw');
  const statsEl = document.getElementById('obs-dream-stats');
  const statusEl = document.getElementById('obs-dream-status');
  rawEl.textContent = statsEl.textContent = '加载中…';
  try {
    const d = await api('GET', '/dream/state');
    statusEl.textContent = '状态：' + (d.status || '—');
    rawEl.textContent = JSON.stringify(d, null, 2);
  } catch(e) {
    rawEl.textContent = '加载失败：' + e.message;
  }
  try {
    const s = await api('GET', '/dream/stats');
    statsEl.textContent = JSON.stringify(s, null, 2);
  } catch(e) {
    statsEl.textContent = '加载失败：' + e.message;
  }
}

// ══════════════════════════════════════════════════════════
//  观测页：记忆探查（短期记忆）
// ══════════════════════════════════════════════════════════

async function loadObserveHidden() {
  const el = document.getElementById('obs-hidden-raw');
  el.textContent = '加载中…';
  try {
    const d = await api('GET', '/debug/user-hidden-state');
    el.textContent = JSON.stringify(d, null, 2);
  } catch(e) {
    el.textContent = '加载失败：' + e.message;
  }
}


async function loadObserveDrinking() {
  const host = document.getElementById('drinking-state');
  try { host.textContent = JSON.stringify(await api('GET', '/observability/drinking'), null, 2); }
  catch (error) { host.textContent = error.message; }
}
