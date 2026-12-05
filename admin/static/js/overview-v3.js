// V3.5 运行总览 (overview page): real read-only data, fail-open per card.
// All rendering uses DOM APIs (no innerHTML assignments).
function _ovText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
}

function _ovTag(text, kind) {
  const tag = document.createElement('span');
  tag.className = 'tag' + (kind ? ' tag-' + kind : '');
  tag.textContent = text;
  return tag;
}

function _ovHealthCard(labelKey, fallback, statusText, ok, icon) {
  const row = document.createElement('div');
  row.className = 'service-row';
  const chip = document.createElement('span');
  chip.className = 'metricicon';
  chip.setAttribute('aria-hidden', 'true');
  chip.textContent = icon || '◉';
  const name = document.createElement('span');
  name.className = 'service-name';
  name.textContent = t(labelKey, fallback);
  row.append(chip, name, _ovTag(statusText, ok === null ? '' : ok ? 'success' : 'danger'));
  return row;
}

function _ovFeatureStatus(features, id) {
  const item = (features || []).find(entry => entry.id === id);
  if (!item) return {text: t('overview.v3.status.unknown', 'Unknown'), ok: null};
  const status = item.runtime_status || '';
  return {
    text: t(`overview.status.${status}`, status || t('overview.v3.status.unknown', 'Unknown')),
    ok: status === 'enabled' ? true : status === 'disabled' || status === 'dormant' ? false : null,
  };
}

function _ovRenderTrend(entries) {
  const host = document.getElementById('ov-trend');
  if (!host) return;
  host.replaceChildren();
  const buckets = new Map();
  (entries || []).forEach(entry => {
    const raw = entry.ts ?? entry.timestamp ?? entry.time ?? entry.created_at ?? '';
    const date = typeof raw === 'number' ? new Date(raw * 1000) : new Date(raw);
    if (Number.isNaN(date.getTime())) return;
    const key = date.toISOString().slice(0, 10);
    buckets.set(key, (buckets.get(key) || 0) + 1);
  });
  const days = [...buckets.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(-14);
  if (!days.length) {
    const empty = document.createElement('p');
    empty.className = 'admin-source-hint';
    empty.textContent = t('overview.v3.empty', 'No data yet');
    host.append(empty);
    return;
  }
  const max = Math.max(...days.map(([, count]) => count), 1);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 100 32');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('width', '100%');
  svg.setAttribute('height', '150');
  const points = days.map(([, count], index) => {
    const x = days.length === 1 ? 50 : (index / (days.length - 1)) * 100;
    const y = 30 - (count / max) * 27;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  const area = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
  const firstX = days.length === 1 ? '50' : '0';
  const lastX = days.length === 1 ? '50' : '100';
  area.setAttribute('points', `${firstX},32 ${points} ${lastX},32`);
  area.setAttribute('fill', '#5966c9');
  area.setAttribute('opacity', '0.16');
  const line = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
  line.setAttribute('points', points);
  line.setAttribute('fill', 'none');
  line.setAttribute('stroke', '#5966c9');
  line.setAttribute('stroke-width', '1.5');
  svg.append(area, line);
  const caption = document.createElement('p');
  caption.className = 'admin-source-hint';
  caption.textContent = days.map(([day, count]) => `${day}: ${count}`).join(' · ');
  host.append(svg, caption);
}

function _ovRenderActivity(items) {
  const list = document.getElementById('ov-activity');
  if (!list) return;
  list.replaceChildren();
  const rows = (items || []).slice(0, 5);
  if (!rows.length) {
    const li = document.createElement('li');
    li.className = 'activity-empty';
    li.textContent = t('overview.v3.empty', 'No data yet');
    list.append(li);
    return;
  }
  rows.forEach(item => {
    const li = document.createElement('li');
    const text = document.createElement('span');
    text.textContent = String(item.task_id || item.id || '—');
    li.append(text, _ovTag(String(item.status || 'unknown'), item.status === 'completed' ? 'success' : item.status === 'failed' ? 'danger' : ''));
    list.append(li);
  });
}

function _ovRenderTasks(items) {
  _ovRenderActivity(items);
  const body = document.getElementById('ov-tasks-body');
  if (!body) return;
  body.replaceChildren();
  const rows = (items || []).slice(0, 8);
  if (!rows.length) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 4;
    td.textContent = t('overview.v3.empty', 'No data yet');
    tr.append(td);
    body.append(tr);
    return;
  }
  rows.forEach(item => {
    const tr = document.createElement('tr');
    const id = document.createElement('td');
    id.textContent = String(item.task_id || item.id || '—');
    const status = document.createElement('td');
    status.append(_ovTag(String(item.status || 'unknown'), item.status === 'completed' ? 'success' : item.status === 'failed' ? 'danger' : ''));
    const steps = document.createElement('td');
    steps.textContent = String(item.steps_used ?? item.result?.steps_used ?? '—');
    const time = document.createElement('td');
    const raw = item.created_at ?? item.updated_at ?? '';
    const date = typeof raw === 'number' ? new Date(raw * 1000) : new Date(raw);
    time.textContent = raw && !Number.isNaN(date.getTime()) ? date.toLocaleString() : String(raw || '—');
    tr.append(id, status, steps, time);
    body.append(tr);
  });
}

async function loadOverviewV3() {
  const health = document.getElementById('ov-health');
  if (!health) return;
  health.replaceChildren();
  const settled = await Promise.allSettled([
    api('GET', '/status'),
    api('GET', '/admin/control-center/effective-state'),
    api('GET', '/observability/sandbox-tasks?limit=20'),
    api('GET', '/observability/api-calls?limit=200'),
    api('GET', '/observability/self-wakeups'),
  ]);
  const [statusR, effectiveR, sandboxR, callsR, pinsR] = settled;
  const failures = settled.filter(r => r.status === 'rejected').length;

  const heroStatus = document.getElementById('ov-hero-status');
  const heroName = document.getElementById('ov-hero-name');
  if (heroName && window._charName) heroName.textContent = window._charName;
  if (statusR.status === 'fulfilled') {
    const d = statusR.value || {};
    if (heroStatus) {
      heroStatus.textContent = `${t('overview.v3.hero_state', 'Runtime')}: ${d.status === 'running' ? t('status.running', '运行中') : (d.status || '—')} · ${t('overview.v3.kpi.users', 'Known users')}: ${d.known_user_count ?? '—'}`;
    }
    _ovText('ov-kpi-users', d.known_user_count);
    _ovText('ov-fact-users', d.known_user_count);
    _ovText('ov-fact-state', d.status === 'running' ? t('status.running', '运行中') : (d.status || '—'));
  } else if (heroStatus) {
    heroStatus.textContent = t('overview.v3.load_failed', 'Some data failed to load');
  }

  const features = effectiveR.status === 'fulfilled' ? (effectiveR.value?.features || []) : [];
  const sandbox = sandboxR.status === 'fulfilled' ? sandboxR.value : null;
  const cards = [
    _ovHealthCard('overview.v3.health.agent', 'Agent runtime', ...(() => { const s = _ovFeatureStatus(features, 'autonomy'); return [s.text, s.ok]; })(), '⬢'),
    _ovHealthCard('overview.v3.health.memory', 'Memory & storage', ...(() => { const s = _ovFeatureStatus(features, 'embedding'); return [s.text, s.ok]; })(), '▦'),
    _ovHealthCard('overview.v3.health.sandbox', 'Sandbox Worker',
      sandbox ? (sandbox.enabled ? t('overview.v3.status.ok', 'Ready') : t('overview.v3.status.unknown', 'Unknown')) : t('overview.v3.status.unknown', 'Unknown'),
      sandbox ? Boolean(sandbox.enabled && sandbox.configured) : null, '⬣'),
    _ovHealthCard('overview.v3.health.routing', 'Model routing', ...(() => { const s = _ovFeatureStatus(features, 'model_routing'); return [s.text, s.ok]; })(), '↗'),
    _ovHealthCard('overview.v3.health.mcp', 'MCP services', ...(() => { const s = _ovFeatureStatus(features, 'mcp'); return [s.text, s.ok]; })(), '⚯'),
    _ovHealthCard('overview.v3.health.channels', 'Client channels', ...(() => { const s = _ovFeatureStatus(features, 'channels'); return [s.text, s.ok]; })(), '✉'),
  ];
  health.append(...cards);

  if (sandbox) {
    _ovText('ov-kpi-tasks', sandbox.total);
    _ovRenderTasks(sandbox.items || []);
  } else {
    _ovRenderTasks([]);
  }
  if (callsR.status === 'fulfilled') {
    const entries = callsR.value?.entries || [];
    _ovText('ov-kpi-calls', callsR.value?.count ?? entries.length);
    _ovRenderTrend(entries);
  } else {
    _ovRenderTrend([]);
  }
  if (pinsR.status === 'fulfilled') {
    const scopes = pinsR.value?.scopes || {};
    const active = Object.values(scopes).reduce((sum, s) => sum + (s.active || 0) + (s.in_flight || 0), 0);
    _ovText('ov-kpi-pins', active);
  }
  _ovText('ov-fact-apis', `${settled.length - failures}/${settled.length}`);
  if (failures && heroStatus && statusR.status === 'fulfilled') {
    heroStatus.textContent += ` · ${t('overview.v3.load_failed', 'Some data failed to load')}`;
  }
}
