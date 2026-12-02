async function loadObserveRuntime() {
  const ids = ['queue','dlq','pending','locks','channels','mood'];
  ids.forEach(id => {
    const el = document.getElementById('obs-rt-' + id);
    if (el) el.textContent = '加载中…';
  });
  try {
    const d = await api('GET', '/observe/runtime');
    const set = (id, val) => {
      const el = document.getElementById('obs-rt-' + id);
      if (el) el.textContent = typeof val === 'object' ? JSON.stringify(val, null, 2) : String(val);
    };
    // slow_queue
    const q = d.slow_queue || {};
    set('queue', q.error ? `读取失败: ${q.error}` :
      `积压任务: ${q.queue_size ?? '?'}\nworker 存活: ${q.worker_alive ?? '?'}\n当前任务: ${q.current_task_type ?? '(空闲)'}`);
    // DLQ
    const dlq = d.dead_letter_queue || {};
    if (dlq.error) {
      set('dlq', `读取失败: ${dlq.error}`);
    } else {
      const recent = (dlq.recent || []).map(f =>
        `  ${f.task_type}  ${f.failed_at ? f.failed_at.slice(0,19).replace('T',' ') : ''}`
      ).join('\n');
      set('dlq', `文件总数: ${dlq.count ?? '?'}\n最近:\n${recent || '  (空)'}`);
    }
    // pending_perception
    const pp = d.pending_perception || {};
    set('pending', pp.error ? `读取失败: ${pp.error}` :
      `未提交感知: ${pp.count ?? '?'}\n最旧: ${pp.oldest ? pp.oldest.slice(0,19).replace('T',' ') : '(无)'}`);
    // locks
    const lk = d.locks || {};
    set('locks', lk.error ? `读取失败: ${lk.error}` :
      `uid_lock 持有: ${JSON.stringify(lk.uid_locks_held ?? [])}\nglobal_lock 持有: ${JSON.stringify(lk.global_locks_held ?? [])}\nconv_lock 持有: ${JSON.stringify(lk.conversation_locks_held ?? [])}`);
    // channels
    const ch = d.channels || {};
    set('channels', ch.error ? `读取失败: ${ch.error}` :
      `活跃通道: ${JSON.stringify(ch.active ?? [])}`);
    // mood
    const md = d.mood || {};
    set('mood', md.error ? `读取失败: ${md.error}` :
      `${md.mood_text || '(无)'}\n${md.mood_raw ? JSON.stringify(md.mood_raw, null, 2) : ''}`);
  } catch(e) {
    ids.forEach(id => {
      const el = document.getElementById('obs-rt-' + id);
      if (el) el.textContent = '加载失败：' + e.message;
    });
  }
}

function _runtimeSignalText(kind, value) {
  return t(`runtime_signals.${kind}.${value}`, value);
}

function _runtimeSignalTime(value) {
  if (!value) return '—';
  return new Date(Number(value) * 1000).toLocaleString();
}

async function loadRuntimeSignals() {
  const el = document.getElementById('runtime-signals-content');
  if (!el) return;
  el.innerHTML = `<div class="loading">${escapeHtml(t('runtime_signals.loading'))}</div>`;
  try {
    const data = await api('GET', '/observability/runtime-signals');
    const summary = data.summary || {};
    const signals = data.signals || [];
    let html = `<div class="runtime-signal-summary">
      <span class="badge badge-success">${escapeHtml(t('runtime_signals.status.ok'))} × ${Number(summary.ok || 0)}</span>
      <span class="badge badge-warn">${escapeHtml(t('runtime_signals.status.attention'))} × ${Number(summary.attention || 0)}</span>
      <span class="runtime-signal-scope">${escapeHtml(t('runtime_signals.process_scope'))}: ${escapeHtml(_runtimeSignalTime(data.started_at))}</span>
    </div>`;
    if (!signals.length) {
      el.innerHTML = html + `<div class="empty">${escapeHtml(t('runtime_signals.empty'))}</div>`;
      return;
    }
    html += `<div class="card tbl-wrap"><table><thead><tr>
      <th>${escapeHtml(t('runtime_signals.category'))}</th>
      <th>${escapeHtml(t('runtime_signals.signal'))}</th>
      <th>${escapeHtml(t('runtime_signals.state'))}</th>
      <th>${escapeHtml(t('runtime_signals.count'))}</th>
      <th>${escapeHtml(t('runtime_signals.contexts'))}</th>
      <th>${escapeHtml(t('runtime_signals.last_seen'))}</th>
      <th>${escapeHtml(t('runtime_signals.context'))}</th>
    </tr></thead><tbody>`;
    for (const signal of signals) {
      const attention = signal.status === 'attention';
      const context = Object.entries(signal.latest_context || {})
        .map(([key, value]) => `${key}=${String(value)}`)
        .join(', ') || '—';
      html += `<tr>
        <td>${escapeHtml(_runtimeSignalText('category', signal.category || 'uncategorized'))}</td>
        <td>${escapeHtml(_runtimeSignalText('code', signal.code || 'unknown'))}</td>
        <td><span class="badge ${attention ? 'badge-warn' : 'badge-success'}">${escapeHtml(t(`runtime_signals.status.${attention ? 'attention' : 'ok'}`))}</span></td>
        <td>${Number(signal.count || 0)}</td>
        <td>${Number(signal.unique_contexts || 0)}</td>
        <td>${escapeHtml(_runtimeSignalTime(signal.last_seen))}</td>
        <td class="runtime-signal-context">${escapeHtml(context)}</td>
      </tr>`;
    }
    el.innerHTML = html + '</tbody></table></div>';
  } catch (error) {
    el.innerHTML = `<div class="empty runtime-signal-error">${escapeHtml(t('runtime_signals.load_error', { error: error.message }))}</div>`;
  }
}

const _RC_STATUS_BADGE = {
  ok:            { bg: '#1a3a1a', color: '#86efac', text: '正常' },
  off:           { bg: '#2d2d2d', color: '#9ca3af', text: '开关关闭' },
  missing_asset: { bg: '#3a2a1a', color: '#fbbf24', text: '缺素材' },
  missing_dep:   { bg: '#3a1a1a', color: '#f87171', text: '缺依赖' },
  unknown:       { bg: '#3a1a1a', color: '#f87171', text: '检查异常' },
};

async function loadResourceCompleteness() {
  const el = document.getElementById('resource-completeness-content');
  if (!el) return;
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const d = await api('GET', '/observability/resource-completeness');
    const checks = d.checks || [];
    const gaps = d.known_gaps || [];
    const summary = d.summary || {};

    let html = '<div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px">';
    for (const [status, count] of Object.entries(summary)) {
      const b = _RC_STATUS_BADGE[status] || { bg: '#2d2d2d', color: '#9ca3af', text: status };
      html += `<span style="font-size:12px;background:${b.bg};color:${b.color};padding:3px 10px;border-radius:10px">${escapeHtml(b.text)} × ${count}</span>`;
    }
    html += '</div>';

    html += '<div class="card"><table style="width:100%;border-collapse:collapse">';
    html += `<thead><tr style="text-align:left;font-size:12px;color:var(--muted)">
      <th style="padding:8px 12px">功能</th><th style="padding:8px 12px">状态</th><th style="padding:8px 12px">详情</th>
    </tr></thead><tbody>`;
    for (const c of checks) {
      const b = _RC_STATUS_BADGE[c.status] || { bg: '#2d2d2d', color: '#9ca3af', text: c.status };
      html += `<tr style="border-top:1px solid var(--border)">
        <td style="padding:8px 12px;font-size:13px">${escapeHtml(c.label)}</td>
        <td style="padding:8px 12px"><span style="font-size:11px;background:${b.bg};color:${b.color};padding:2px 8px;border-radius:8px">${escapeHtml(b.text)}</span></td>
        <td style="padding:8px 12px;font-size:12px;color:var(--muted)">${escapeHtml(c.detail || '')}</td>
      </tr>`;
    }
    html += '</tbody></table></div>';

    if (gaps.length) {
      html += '<h3 style="font-size:14px;margin:18px 0 8px">已知功能缺口（人工记录，随实现推进摘除）</h3>';
      html += '<div class="card">';
      for (const g of gaps) {
        html += `<div style="padding:10px 14px;border-top:1px solid var(--border)">
          <div style="font-size:13px"><b>${escapeHtml(g.label)}</b> <span style="font-size:11px;color:var(--muted)">来源: ${escapeHtml(g.source)}</span></div>
          <div style="font-size:12px;color:var(--muted);margin-top:4px">${escapeHtml(g.detail)}</div>
        </div>`;
      }
      html += '</div>';
    }

    el.innerHTML = html;
  } catch (e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

// ══════════════════════════════════════════════════════════
//  API 契约检查（observe-api-contract，2026-07-25）
// ══════════════════════════════════════════════════════════

async function loadApiContractCheck() {
  const el = document.getElementById('api-contract-check-content');
  if (!el) return;
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const d = await api('GET', '/observability/api-contract-check');

    if (!d.frontend_available) {
      el.innerHTML = `<div class="card" style="padding:14px">
        <div style="font-size:13px;color:var(--muted)">${escapeHtml(d.detail || '前端仓库不可用，跳过对比')}</div>
        <div style="font-size:12px;color:var(--muted);margin-top:8px">后端仍可产出 ${Object.keys(d.backend_producible || {}).length} 种 action type，见下方（无对比对象）。</div>
      </div>`;
      return;
    }

    const brokenSet = new Set(d.broken || []);
    const statusBadge = d.status === 'ok'
      ? '<span style="font-size:12px;background:#1a3a1a;color:#86efac;padding:3px 10px;border-radius:10px">契约一致</span>'
      : `<span style="font-size:12px;background:#3a1a1a;color:#f87171;padding:3px 10px;border-radius:10px">发现漂移 × ${brokenSet.size}</span>`;

    let html = `<div style="margin-bottom:10px">${statusBadge} <span style="font-size:11px;color:var(--muted);margin-left:8px">前端仓库: ${escapeHtml(d.frontend_repo_path || '')}</span></div>`;

    html += '<div class="card"><table style="width:100%;border-collapse:collapse">';
    html += `<thead><tr style="text-align:left;font-size:12px;color:var(--muted)">
      <th style="padding:8px 12px">type</th><th style="padding:8px 12px">前端是否认识</th><th style="padding:8px 12px">产出来源</th>
    </tr></thead><tbody>`;
    for (const [type, sources] of Object.entries(d.backend_producible || {})) {
      const isBroken = brokenSet.has(type);
      html += `<tr style="border-top:1px solid var(--border)">
        <td style="padding:8px 12px;font-size:13px"><code>${escapeHtml(type)}</code></td>
        <td style="padding:8px 12px">${isBroken
          ? '<span style="font-size:11px;background:#3a1a1a;color:#f87171;padding:2px 8px;border-radius:8px">不认识（漂移）</span>'
          : '<span style="font-size:11px;background:#1a3a1a;color:#86efac;padding:2px 8px;border-radius:8px">认识</span>'}</td>
        <td style="padding:8px 12px;font-size:12px;color:var(--muted)">${(sources || []).map(escapeHtml).join('<br>')}</td>
      </tr>`;
    }
    html += '</tbody></table></div>';

    if ((d.frontend_only || []).length) {
      html += `<div style="font-size:12px;color:var(--muted);margin-top:12px">前端认识但本模块未扫到后端产出（不代表有问题，可能走别的推送路径）: ${d.frontend_only.map(escapeHtml).join(', ')}</div>`;
    }

    el.innerHTML = html;
  } catch (e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

// ══════════════════════════════════════════════════════════
//  角色权限（observe-char-permissions，2026-07-25）
// ══════════════════════════════════════════════════════════

function _charPermUid() {
  const el = document.getElementById('obs-charperm-uid');
  return el ? el.value.trim() : '';
}

function _charPermCharId() {
  const el = document.getElementById('obs-charperm-char');
  return el ? el.value : '';
}

async function loadCharPermissions() {
  const el = document.getElementById('char-permissions-content');
  if (!el) return;
  const charId = _charPermCharId();
  if (!charId) { el.innerHTML = '<div style="color:var(--muted)">未选中角色</div>'; return; }
  const uid = _charPermUid();
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const qs = uid ? `?char_id=${encodeURIComponent(charId)}&uid=${encodeURIComponent(uid)}` : `?char_id=${encodeURIComponent(charId)}`;
    const d = await api('GET', '/observability/character-permissions' + qs);

    let html = `<div style="margin-bottom:12px;font-size:12px;color:var(--muted)">
      工具默认开放，可手动调整角色权限
      · tool loop: ${d.tool_loop_enabled ? '已开启' : '已关闭'}
      · 暴露面来源: ${escapeHtml(d.tool_categories_source || '')}
    </div>`;

    for (const cat of (d.categories || [])) {
      const modeBadge = '<span style="font-size:11px;color:var(--muted)">按角色权限执行</span>';
      html += `<div class="card" style="margin-bottom:10px">
        <div class="card-header" style="padding:10px 14px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
          <h3 style="font-size:14px;margin:0">${escapeHtml(cat.category)}</h3>
          ${cat.exposed_to_probe ? '<span style="font-size:11px;color:var(--muted)">探针可见</span>' : ''}
          ${cat.exposed_to_tool_loop ? '<span style="font-size:11px;color:var(--muted)">tool loop 可见</span>' : ''}
          ${modeBadge}
          <button class="btn btn-ghost btn-sm" style="margin-left:auto" data-action="testCharPermissionLink" data-action-args='${escapeHtml(JSON.stringify([cat.category]))}'>测试这条链路</button>
        </div>
        <div style="padding:8px 14px;font-size:12px;color:var(--muted)">
          ${(cat.tools || []).map(t => `<span style="display:inline-block;margin:2px 6px 2px 0;padding:2px 8px;border-radius:8px;background:${t.config_enabled && !t.excluded_by_char ? 'var(--bg-secondary)' : '#2d1a1a'};${t.dangerous ? 'color:#fbbf24' : ''}">${escapeHtml(t.name)}${t.dangerous ? ' ⚠' : ''}${t.excluded_by_char ? '（被角色排除）' : (t.config_enabled ? '' : '（配置关闭）')}</span>`).join('') || '（该类目下无注册工具）'}
        </div>
      </div>`;
    }

    if (d.identity_consolidation) {
      const ic = d.identity_consolidation;
      html += `<div class="card" style="margin-bottom:10px">
        <div class="card-header" style="padding:10px 14px;display:flex;align-items:center;gap:8px">
          <h3 style="font-size:14px;margin:0">身份固化管线（角色改自己的记忆文件）</h3>
          <button class="btn btn-ghost btn-sm" style="margin-left:auto" data-action="testCharPermissionLink" data-action-args='["identity_consolidation"]'>测试这条链路</button>
        </div>
        <div style="padding:8px 14px;font-size:12px;color:var(--muted)">
          identity.yaml: ${ic.identity_file_exists ? `存在，最后修改 ${escapeHtml(ic.identity_file_mtime_human || '')}` : '尚不存在（角色还没固化过身份）'}<br>
          ${ic.would_consolidate_now ? '<span style="color:#fbbf24">当前已满足固化阈值，下一次慢队列处理时会真正触发</span>' : '当前未达固化阈值（不代表链路坏了，只是还没攒够）'}
        </div>
      </div>`;
    } else {
      html += `<div style="font-size:12px;color:var(--muted);margin-bottom:10px">填写上方 uid 可查看该用户的身份固化管线状态。</div>`;
    }

    html += `<div id="char-perm-test-result"></div>`;
    el.innerHTML = html;
    bindPageActions(el);
  } catch (e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

async function testCharPermissionLink(link) {
  const charId = _charPermCharId();
  const uid = _charPermUid();
  if (link === 'identity_consolidation' && !uid) {
    toast('测试身份固化管线需要先填 uid', 'error');
    return;
  }
  const resultEl = document.getElementById('char-perm-test-result');
  if (resultEl) resultEl.innerHTML = '<div style="color:var(--muted);margin-top:8px">测试中…</div>';
  try {
    const d = await api('POST', '/observability/character-permissions/test', {
      link, char_id: charId, uid: uid || 'admin_probe',
    });
    const badge = d.ok
      ? '<span style="font-size:12px;background:#1a3a1a;color:#86efac;padding:3px 10px;border-radius:10px">通</span>'
      : '<span style="font-size:12px;background:#3a1a1a;color:#f87171;padding:3px 10px;border-radius:10px">不通</span>';
    let html = `<div class="card" style="margin-top:8px;padding:12px 14px">
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px">${badge}
        <span style="font-size:12px;color:var(--muted)">${d.executed ? '（已真实执行）' : '（仅就绪检查，未实际执行）'}</span>
      </div>
      <div style="font-size:13px">${escapeHtml(d.detail || '')}</div>`;
    if (d.checklist) {
      html += '<div style="margin-top:8px">' + d.checklist.map(c =>
        `<div style="font-size:12px;color:${c.pass ? '#86efac' : '#f87171'}">${c.pass ? '✓' : '✗'} ${escapeHtml(c.item)}</div>`
      ).join('') + '</div>';
    }
    html += '</div>';
    if (resultEl) resultEl.innerHTML = html;
  } catch (e) {
    if (resultEl) resultEl.innerHTML = `<div style="color:#ef4444;margin-top:8px">测试请求失败：${escapeHtml(e.message)}</div>`;
  }
}

// ══════════════════════════════════════════════════════════
//  梦境设定页（dream-settings）
// ══════════════════════════════════════════════════════════

async function loadSystemDiagnosis() {
  const el = document.getElementById('system-diagnosis-content');
  if (!el) return;
  el.innerHTML = '<div style="color:var(--muted)">加载中…</div>';
  try {
    const [resource, runtime, trigger, contract] = await Promise.all([
      api('GET', '/observability/resource-completeness'),
      api('GET', '/observability/runtime-signals'),
      api('GET', '/observe/trigger-catalog'),
      api('GET', '/observability/api-contract-check'),
    ]);

    const summary = resource.summary || {};
    const runtimeSummary = runtime.summary || {};
    const proposers = trigger.proposers || [];
    const broken = new Set(contract.broken || []);

    let html = '<div class="diagnosis-band">';
    html += `<span class="badge badge-success">资源 ${Number(summary.ok || 0)}</span>`;
    html += `<span class="badge badge-warn">关注 ${Number(runtimeSummary.attention || 0)}</span>`;
    html += `<span class="badge badge-success">触发器 ${proposers.length}</span>`;
    html += `<span class="badge ${broken.size ? 'badge-warn' : 'badge-success'}">契约漂移 ${broken.size}</span>`;
    html += '</div>';

    html += '<div class="card tbl-wrap"><table><thead><tr>';
    html += '<th>检查层级</th><th>项目</th><th>状态</th><th>说明</th></tr></thead><tbody>';
    for (const row of resource.checks || []) {
      html += `<tr><td>静态资源</td><td>${escapeHtml(row.label || '')}</td><td>${escapeHtml(row.status || '')}</td><td>${escapeHtml(row.detail || '')}</td></tr>`;
    }
    for (const row of (runtime.signals || []).slice(0, 8)) {
      const detail = `${Number(row.count || 0)} events; ${Number(row.unique_contexts || 0)} contexts`;
      html += `<tr><td>当前进程</td><td>${escapeHtml(row.code || '')}</td><td>${escapeHtml(row.status || '')}</td><td>${escapeHtml(detail)}</td></tr>`;
    }
    for (const entry of proposers.slice(0, 8)) {
      const sampleCount = (entry.trigger_names || []).filter(name => trigger.samples?.[name] != null).length;
      html += `<tr><td>调度链路</td><td>${escapeHtml(entry.name || '')}</td><td>${escapeHtml((entry.trigger_names || []).join(', '))}</td><td>${sampleCount} samples observed</td></tr>`;
    }
    for (const [type, sources] of Object.entries(contract.backend_producible || {})) {
      html += `<tr><td>跨仓源码契约</td><td><code>${escapeHtml(type)}</code></td><td>${broken.has(type) ? '漂移' : '一致'}</td><td>${escapeHtml((sources || []).join(', '))}</td></tr>`;
    }
    html += '</tbody></table></div>';
    el.innerHTML = html;
  } catch (e) {
    el.innerHTML = `<div style="color:#ef4444">加载失败：${escapeHtml(e.message)}</div>`;
  }
}
