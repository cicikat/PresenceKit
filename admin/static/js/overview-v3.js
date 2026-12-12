// V3.5 运行总览 (overview page): prototype legacyOverview() layout, real data only.
// Structure/classes mirror cc-tasks/PresenceKit_Admin_V3.5.html legacyOverview().
// All rendering uses DOM APIs (no innerHTML assignments; SVG icons are
// parsed via DOMParser and adopted as real nodes).
const _OV_ICON_PATHS = {
  spark: '<path d="m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5L12 2Z"/>',
  workflow: '<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M6 9v6a3 3 0 0 0 3 3h6M15 3h6v6"/>',
  database: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 4 18 4 18 0V5M3 12c0 4 18 4 18 0"/>',
  box: '<path d="m12 2 9 5v10l-9 5-9-5V7l9-5ZM3 7l9 5 9-5m-9 5v10"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5"/>',
  link: '<path d="M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-2 2m2 6a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l2-2"/>',
  device: '<rect x="2" y="3" width="15" height="12" rx="2"/><path d="M5 20h9M9 15v5"/><rect x="17" y="9" width="5" height="12" rx="1"/>',
  activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  chart: '<path d="M4 3v17h17M8 15v-4m5 4V7m5 8V5"/>',
  brain: '<path d="M12 18V5a3 3 0 0 0-6-1 4 4 0 0 0-2 7 4 4 0 0 1 7 0Zm0 0V5a3 3 0 0 1 6-1 4 4 0 0 1 2 7 4 4 0 0 1-1 7 4 4 0 0 1-7 0M6 11h3m6 0h3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
};

function _ovIcon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'ico');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const iconDoc = new DOMParser().parseFromString(
    '<svg xmlns="http://www.w3.org/2000/svg">'
    + (_OV_ICON_PATHS[name] || _OV_ICON_PATHS.activity) + '</svg>',
    'image/svg+xml');
  svg.append(...Array.from(iconDoc.documentElement.childNodes));
  return svg;
}

function _ovText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
}

function _ovTag(text, kind) {
  const tag = document.createElement('span');
  tag.className = 'tag' + (kind ? ' ' + kind : '');
  tag.textContent = text;
  return tag;
}

function _ovDot(el, state) {
  if (!el) return;
  el.className = 'dot' + (state === 'amber' ? ' amber' : state === 'red' ? ' red' : state === 'off' ? ' off' : '');
}

// runtime_status (effective-state) -> dot state: enabled=green, unavailable=amber, disabled=off
function _ovFeatureDot(featuresById, id) {
  const item = (featuresById || {})[id];
  if (!item) return 'amber';
  const status = item.runtime_status || '';
  if (status === 'enabled') return '';
  if (status === 'disabled') return 'off';
  return 'amber';
}

function _ovServiceItem(icon, labelKey, fallback, dotState) {
  const row = document.createElement('div');
  row.className = 'serviceitem';
  const name = document.createElement('span');
  name.textContent = t(labelKey, fallback);
  const dot = document.createElement('span');
  dot.className = 'dot';
  _ovDot(dot, dotState);
  row.append(_ovIcon(icon), name, dot);
  return row;
}

function _ovToDate(raw) {
  if (raw === null || raw === undefined || raw === '') return null;
  const date = typeof raw === 'number' ? new Date(raw * 1000) : new Date(raw);
  return Number.isNaN(date.getTime()) ? null : date;
}

function _ovRelTime(date) {
  if (!date) return '—';
  const diff = Date.now() - date.getTime();
  if (diff < 60 * 1000) return t('overview.v3.time.just_now', '刚刚');
  if (diff < 60 * 60 * 1000) return t('overview.v3.time.minutes_ago', '{count} 分钟前', {count: Math.max(1, Math.floor(diff / 60000))});
  if (diff < 24 * 60 * 60 * 1000) return t('overview.v3.time.hours_ago', '{count} 小时前', {count: Math.floor(diff / 3600000)});
  return t('overview.v3.time.days_ago', '{count} 天前', {count: Math.floor(diff / 86400000)});
}

let _ovTrendGeneration = 0;

// Work order 03: the trend is aggregated server-side from the real
// ledgers (/observability/activity-trend). Model calls = API-call ledger
// attempts in the window; autonomous activity = autonomy Runs (one per
// run id). Sandbox tasks are never counted as autonomous activity.
function _ovRenderTrend(trend, trendFailed, generation) {
  const host = document.getElementById('ov-trend');
  if (!host) return;
  if (generation !== undefined && generation !== _ovTrendGeneration) return;
  host.replaceChildren();
  const note = document.getElementById('ov-trend-note');
  if (trendFailed || !trend) {
    const err = document.createElement('p');
    err.className = 'admin-source-hint';
    err.textContent = t('overview.v3.trend_error', '趋势数据读取失败，请刷新重试');
    host.append(err);
    if (note) note.textContent = '';
    return;
  }
  const callBuckets = trend.api_calls?.buckets || [];
  const actBuckets = trend.activity?.buckets || [];
  const calls = {
    buckets: callBuckets.map(b => Number(b.attempts || 0)),
    starts: callBuckets.map(b => new Date(Number(b.start || 0) * 1000)),
  };
  const acts = {
    buckets: actBuckets.map(b => Number(b.total || 0)),
    starts: actBuckets.map(b => new Date(Number(b.start || 0) * 1000)),
  };
  if (note) {
    const totals = trend.activity?.totals || {};
    const capped = trend.ledger?.ledger_capped;
    note.textContent = `口径：当前角色 · 自主活动按运行计（共 ${totals.total || 0}：已交付 ${totals.delivered || 0} · 静默 ${totals.silent || 0} · 受阻/失败 ${totals.blocked_or_failed || 0}）`
      + (capped ? ' · 运行账本已达保留上限，窗口可能不完整' : '');
  }
  const total = calls.buckets.reduce((a, b) => a + b, 0) + acts.buckets.reduce((a, b) => a + b, 0);
  if (!total) {
    const empty = document.createElement('p');
    empty.className = 'admin-source-hint';
    empty.textContent = t('overview.v3.trend_empty', '最近 24 小时暂无调用记录');
    host.append(empty);
    return;
  }
  const W = 590, H = 180, TOP = 205;
  const rawMax = Math.max(...calls.buckets, ...acts.buckets, 1);
  const step = rawMax <= 20 ? 5 : rawMax <= 40 ? 10 : 20;
  const yMax = Math.max(step * 4, Math.ceil(rawMax / step) * step);
  const scale = v => H - (v / yMax) * (H - 12);
  const xAt = i => 44 + i * (W - 70) / 23;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${TOP}`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('role', 'img');
  const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
  const grad = document.createElementNS('http://www.w3.org/2000/svg', 'linearGradient');
  grad.setAttribute('id', 'ovfillchart');
  grad.setAttribute('x1', '0'); grad.setAttribute('x2', '0');
  grad.setAttribute('y1', '0'); grad.setAttribute('y2', '1');
  const stopTop = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
  stopTop.setAttribute('stop-color', '#7582dc');
  stopTop.setAttribute('stop-opacity', '.23');
  const stopBottom = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
  stopBottom.setAttribute('offset', '1');
  stopBottom.setAttribute('stop-color', '#7582dc');
  stopBottom.setAttribute('stop-opacity', '0');
  grad.append(stopTop, stopBottom);
  defs.append(grad);
  svg.append(defs);
  for (let g = 0; g <= 4; g++) {
    const value = (yMax / 4) * g;
    const y = scale(value);
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', '44'); line.setAttribute('x2', '574');
    line.setAttribute('y1', y); line.setAttribute('y2', y);
    line.setAttribute('stroke', 'var(--border)'); line.setAttribute('stroke-dasharray', '4 4');
    const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    label.setAttribute('x', '30'); label.setAttribute('y', y + 4);
    label.setAttribute('text-anchor', 'end'); label.setAttribute('font-size', '10'); label.setAttribute('fill', 'var(--muted)');
    label.textContent = String(Math.round(value));
    svg.append(line, label);
  }
  const pointsOf = buckets => buckets.map((v, i) => `${xAt(i).toFixed(1)},${scale(v).toFixed(1)}`).join(' ');
  const area = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
  area.setAttribute('points', `44,${H} ${pointsOf(calls.buckets)} 574,${H}`);
  area.setAttribute('fill', 'url(#ovfillchart)');
  const line1 = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
  line1.setAttribute('points', pointsOf(calls.buckets));
  line1.setAttribute('fill', 'none'); line1.setAttribute('stroke', '#7582dc');
  line1.setAttribute('stroke-width', '2.6'); line1.setAttribute('stroke-linejoin', 'round');
  const line2 = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
  line2.setAttribute('points', pointsOf(acts.buckets));
  line2.setAttribute('fill', 'none'); line2.setAttribute('stroke', '#79b8a5');
  line2.setAttribute('stroke-width', '2'); line2.setAttribute('stroke-linejoin', 'round');
  svg.append(area, line1, line2);
  [0, 4, 8, 12, 16, 20, 23].forEach(i => {
    const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    label.setAttribute('x', xAt(i)); label.setAttribute('y', '200');
    label.setAttribute('text-anchor', 'middle'); label.setAttribute('font-size', '10'); label.setAttribute('fill', 'var(--muted)');
    const d = calls.starts[i];
    label.textContent = d ? `${String(d.getHours()).padStart(2, '0')}:00` : '';
    svg.append(label);
  });
  host.append(svg);
}

const _OV_TASK_STATUS = {
  running: ['执行中', 'amber'],
  completed: ['已完成', 'green'],
  failed: ['失败', 'red'],
  waiting_input: ['等待输入', 'amber'],
  cancelled: ['已取消', 'neutral'],
  queued: ['排队中', 'neutral'],
  pending: ['排队中', 'neutral'],
};

function _ovTaskEvent(item) {
  const status = String(item.status || 'unknown');
  const steps = item.steps_used ?? item.result?.steps_used;
  let detail;
  if (status === 'running') detail = steps != null ? t('overview.v3.event.task_running', 'Worker · 正在执行第 {step} 步', {step: steps}) : t('overview.v3.event.task_running_ns', 'Worker · 正在执行');
  else if (status === 'completed') detail = steps != null ? t('overview.v3.event.task_done', 'Worker · 已完成 · 共 {step} 步', {step: steps}) : t('overview.v3.event.task_done_ns', 'Worker · 已完成');
  else if (status === 'failed') detail = t('overview.v3.event.task_failed', 'Worker · 执行失败');
  else if (status === 'waiting_input') detail = t('overview.v3.event.task_waiting', 'Worker · 等待输入');
  else detail = t('overview.v3.event.task_generic', 'Worker · 沙箱任务');
  const [tagText, tagKind] = _OV_TASK_STATUS[status] || [status, 'neutral'];
  return {
    icon: 'box',
    title: t('overview.v3.event.task_title', '云端沙箱任务'),
    detail,
    tagText: t(`overview.v3.task_status.${status}`, tagText),
    tagKind,
    when: _ovToDate(item.updated_at ?? item.created_at),
    idShort: String(item.task_id || item.id || '').slice(0, 8),
  };
}

function _ovRenderActivity(events) {
  const host = document.getElementById('ov-activity');
  if (!host) return;
  host.replaceChildren();
  const rows = (events || []).filter(e => e.when).sort((a, b) => b.when - a.when).slice(0, 12);
  if (!rows.length) {
    const empty = document.createElement('p');
    empty.className = 'admin-source-hint';
    empty.textContent = t('overview.v3.empty', '暂无数据');
    host.append(empty);
    return;
  }
  rows.forEach(ev => {
    const row = document.createElement('div');
    row.className = 'event';
    const icon = document.createElement('span');
    icon.className = 'eventicon';
    icon.append(_ovIcon(ev.icon));
    const main = document.createElement('div');
    const title = document.createElement('b');
    title.textContent = ev.title;
    const sub = document.createElement('span');
    sub.className = 'sub';
    sub.textContent = ev.detail;
    main.append(title, sub);
    const right = document.createElement('div');
    right.className = 'eventright';
    const when = document.createElement('span');
    when.className = 'tiny muted';
    when.textContent = _ovRelTime(ev.when);
    right.append(_ovTag(ev.tagText, ev.tagKind), when);
    if (ev.idShort) {
      const idEl = document.createElement('span');
      idEl.className = 'tiny muted';
      idEl.textContent = ev.idShort;
      right.append(idEl);
    }
    row.append(icon, main, right);
    host.append(row);
  });
}

async function loadOverviewV3() {
  const health = document.getElementById('ov-health');
  if (!health) return;
  health.replaceChildren();
  const avatar = document.getElementById('ov-charavatar');
  if (avatar && !avatar.querySelector('svg')) avatar.prepend(_ovIcon('spark'));
  ActiveCharacter.refresh();
  document.querySelectorAll('[data-ov-icon]').forEach(el => {
    if (!el.childNodes.length) el.append(_ovIcon(el.getAttribute('data-ov-icon')));
  });
  const refreshBtn = document.getElementById('ov-refresh');
  if (refreshBtn && !refreshBtn.dataset.bound) {
    refreshBtn.dataset.bound = '1';
    refreshBtn.addEventListener('click', () => loadOverviewV3());
  }
  const trendGeneration = ++_ovTrendGeneration;
  const settled = await Promise.allSettled([
    api('GET', '/status'),
    api('GET', '/admin/control-center/effective-state'),
    api('GET', '/observability/sandbox-tasks?limit=100'),
    api('GET', '/observability/api-calls?limit=500'),
    api('GET', '/observability/self-wakeups'),
    api('GET', '/observability/activity-trend?window_hours=24'),
  ]);
  const [statusR, effectiveR, sandboxR, callsR, pinsR, trendR] = settled;

  const status = statusR.status === 'fulfilled' ? (statusR.value || {}) : null;
  const effective = effectiveR.status === 'fulfilled' ? (effectiveR.value || {}) : null;
  const featuresById = effective?.features_by_id || {};
  const sandbox = sandboxR.status === 'fulfilled' ? sandboxR.value : null;
  const running = status ? status.status === 'running' : null;

  // Hero
  const heroTag = document.getElementById('ov-hero-tag');
  if (heroTag) {
    if (running === null) { heroTag.className = 'tag neutral'; heroTag.textContent = '● ' + t('overview.v3.status.unknown', '未知'); }
    else if (running) { heroTag.className = 'tag green'; heroTag.textContent = '● ' + t('overview.v3.online', '在线'); }
    else { heroTag.className = 'tag red'; heroTag.textContent = '● ' + t('overview.v3.offline', '离线'); }
  }
  const autonomyItem = featuresById.autonomy;
  const autonomyOn = autonomyItem ? autonomyItem.runtime_status === 'enabled' : null;
  const statAutonomy = document.getElementById('ov-stat-autonomy');
  if (statAutonomy) {
    statAutonomy.textContent = autonomyOn === null ? '—' : autonomyOn ? t('overview.v3.stat.enabled', '已启用') : t('overview.v3.stat.disabled', '未启用');
    statAutonomy.style.color = autonomyOn ? 'var(--green)' : 'var(--muted)';
  }
  const embeddingItem = featuresById.embedding;
  const memoryOk = embeddingItem ? embeddingItem.runtime_status === 'enabled' : null;
  _ovText('ov-stat-memory', memoryOk === null ? '—' : memoryOk ? t('overview.v3.stat.normal', '正常') : t('overview.v3.stat.unavailable', '不可用'));
  const channelsItem = featuresById.channels;
  const activeChannels = channelsItem?.details?.active_channels;
  _ovText('ov-stat-devices', Array.isArray(activeChannels) ? activeChannels.length : '—');

  // Health card: dot-only rows, overall tag in cardhead.
  const sandboxDot = !sandbox ? 'amber' : sandbox.enabled && sandbox.configured ? '' : sandbox.enabled ? 'amber' : 'off';
  const agentDot = running === null ? 'amber' : running ? '' : 'red';
  const services = [
    _ovServiceItem('workflow', 'overview.v3.health.agent', 'Agent Runtime', agentDot),
    _ovServiceItem('database', 'overview.v3.health.memory', '记忆与存储', _ovFeatureDot(featuresById, 'embedding')),
    _ovServiceItem('box', 'overview.v3.health.sandbox', 'Sandbox Worker', sandboxDot),
    _ovServiceItem('layers', 'overview.v3.health.routing', '模型路由', _ovFeatureDot(featuresById, 'model_routing')),
    _ovServiceItem('link', 'overview.v3.health.mcp', 'MCP 服务', _ovFeatureDot(featuresById, 'mcp')),
    _ovServiceItem('device', 'overview.v3.health.channels', '客户端通道', _ovFeatureDot(featuresById, 'channels')),
  ];
  health.append(...services);
  const dotStates = [agentDot, _ovFeatureDot(featuresById, 'embedding'), sandboxDot, _ovFeatureDot(featuresById, 'model_routing'), _ovFeatureDot(featuresById, 'mcp'), _ovFeatureDot(featuresById, 'channels')];
  const healthTag = document.getElementById('ov-health-tag');
  if (healthTag) {
    if (dotStates.every(s => s === '')) { healthTag.className = 'tag green'; healthTag.textContent = '● ' + t('overview.v3.health.ok', '服务正常'); }
    else if (dotStates.some(s => s === 'red')) { healthTag.className = 'tag red'; healthTag.textContent = '● ' + t('overview.v3.health.degraded', '部分异常'); }
    else { healthTag.className = 'tag amber'; healthTag.textContent = '● ' + t('overview.v3.health.degraded', '部分异常'); }
  }
  _ovText('ov-health-checked', `${t('overview.v3.health.last_check', '最近检查')} · ${new Date().toLocaleTimeString()}`);

  // KPI cards
  const byStatus = sandbox?.by_status || {};
  const runningTasks = Number(byStatus.running || 0);
  if (sandbox) {
    _ovText('ov-kpi-tasks', sandbox.total);
    _ovText('ov-kpi-tasks-foot', runningTasks ? t('overview.v3.foot.tasks_running', '{count} 项正在执行', {count: runningTasks}) : t('overview.v3.foot.tasks_idle', '暂无正在执行'));
    _ovDot(document.getElementById('ov-kpi-tasks-dot'), runningTasks ? '' : 'off');
    const ready = Boolean(sandbox.enabled && sandbox.configured);
    _ovText('ov-kpi-sandbox', ready ? 'Ready' : sandbox.enabled ? t('overview.v3.sandbox_unconfigured', '未配置') : t('overview.v3.sandbox_disabled', '未启用'));
    _ovText('ov-kpi-sandbox-foot', ready ? t('overview.v3.foot.sandbox_ready', 'Worker 已连接') : t('overview.v3.foot.sandbox_off', 'Worker 未就绪'));
    _ovDot(document.getElementById('ov-kpi-sandbox-dot'), ready ? '' : 'amber');
  }
  const callEntries = callsR.status === 'fulfilled' ? (callsR.value?.entries || []) : null;
  if (callEntries) {
    const startOfToday = new Date(); startOfToday.setHours(0, 0, 0, 0);
    const todayCount = callEntries.filter(e => {
      const d = _ovToDate(e.ts);
      return d && d >= startOfToday;
    }).length;
    _ovText('ov-kpi-calls', todayCount);
    _ovText('ov-kpi-calls-foot', t('overview.v3.foot.calls_today', '今日调用次数'));
    _ovDot(document.getElementById('ov-kpi-calls-dot'), todayCount ? '' : 'off');
  }
  // Memory index: real vector-store total via /observe/vector/{uid} (uid from effective-state).
  const memDot = document.getElementById('ov-kpi-memory-dot');
  if (effective?.uid) {
    try {
      const vec = await api('GET', `/observe/vector/${encodeURIComponent(effective.uid)}?char_id=${encodeURIComponent(effective.char_id || '')}&limit=1`);
      const total = vec?.stats?.total;
      if (typeof total === 'number') {
        _ovText('ov-kpi-memory', total.toLocaleString());
        _ovText('ov-kpi-memory-foot', t('overview.v3.foot.memory_entries', '索引条目'));
        _ovDot(memDot, total ? '' : 'off');
      } else {
        _ovDot(memDot, 'amber');
      }
    } catch (error) {
      _ovDot(memDot, 'amber');
    }
  } else {
    _ovDot(memDot, 'amber');
  }

  // Trend + activity (trend from the server-side ledger aggregation;
  // a failed trend request shows an error state, never a fake zero)
  _ovRenderTrend(
    trendR.status === 'fulfilled' ? trendR.value : null,
    trendR.status !== 'fulfilled',
    trendGeneration,
  );
  const events = (sandbox?.items || []).map(_ovTaskEvent);
  if (pinsR.status === 'fulfilled' && pinsR.value?.last_ran_at) {
    events.push({
      icon: 'clock',
      title: t('overview.v3.event.wakeup_title', '自主活动触发'),
      detail: t('overview.v3.event.wakeup_detail', 'Autonomy · 自唤醒 Pin 已触发'),
      tagText: t('overview.v3.task_status.completed', '已完成'),
      tagKind: 'green',
      when: _ovToDate(pinsR.value.last_ran_at),
      idShort: '',
    });
  }
  _ovRenderActivity(events);
}
