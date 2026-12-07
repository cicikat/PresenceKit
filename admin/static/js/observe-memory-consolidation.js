function _memoryConsolidationScope() {
  return {
    uid: document.getElementById('memory-consolidation-uid')?.value.trim() || '',
    charId: document.getElementById('memory-consolidation-char')?.value || '',
  };
}

function _memoryConsolidationQueryPath(path) {
  const {uid, charId} = _memoryConsolidationScope();
  if (!uid || !charId) throw new Error('需要用户 ID 和角色');
  const joiner = path.includes('?') ? '&' : '?';
  return `${path}${joiner}uid=${encodeURIComponent(uid)}&char_id=${encodeURIComponent(charId)}`;
}

function _setMemoryConsolidationSettings(data) {
  const map = {
    'memory-consolidation-enabled': ['configured', Boolean],
    'memory-consolidation-start': ['night_window.start_hour', Number],
    'memory-consolidation-end': ['night_window.end_hour', Number],
    'memory-consolidation-idle': ['idle_seconds', Number],
    'memory-consolidation-batch': ['limits.batch_size', Number],
    'memory-consolidation-tokens': ['limits.max_tokens_per_call', Number],
    'memory-consolidation-calls': ['budgets.call_limit', Number],
    'memory-consolidation-daily-tokens': ['budgets.token_limit', Number],
    'memory-consolidation-wall': ['budgets.wall_limit', Number],
    'memory-consolidation-preset': ['background_preset', String],
    'memory-consolidation-incremental': ['incremental_digest.enabled', Boolean],
    'memory-consolidation-incremental-turns': ['incremental_digest.min_turns', Number],
    'memory-consolidation-incremental-events': ['incremental_digest.min_events', Number],
    'memory-consolidation-rumination': ['rumination.enabled', Boolean],
    'memory-consolidation-rumination-wake': ['rumination.self_wake_enabled', Boolean],
    'memory-consolidation-rumination-cap': ['rumination.self_wake_daily_cap', Number],
    'memory-consolidation-rumination-idle': ['rumination.idle_seconds', Number],
    'memory-consolidation-rumination-tokens': ['rumination.max_tokens_per_call', Number],
  };
  const read = path => path.split('.').reduce((value, key) => value?.[key], data);
  Object.entries(map).forEach(([id, [path, cast]]) => {
    const element = document.getElementById(id);
    if (!element) return;
    const value = read(path);
    if (element.type === 'checkbox') element.checked = Boolean(value);
    else element.value = value == null ? '' : cast(value);
  });
}

async function loadMemoryConsolidationStatus() {
  const host = document.getElementById('memory-consolidation-status');
  if (!host) return;
  host.className = 'loading';
  host.textContent = '加载中…';
  try {
    const {uid, charId} = _memoryConsolidationScope();
    const suffix = uid && charId ? `?uid=${encodeURIComponent(uid)}&char_id=${encodeURIComponent(charId)}` : '';
    const data = await api('GET', `/observability/memory-consolidation${suffix}`);
    _setMemoryConsolidationSettings(data);
    const budget = data.budgets || {};
    const scope = data.scope_status || {};
    const current = scope.current_batch || {};
    const cards = [
      ['生效状态', data.effective ? '运行就绪' : '未生效', data.effective_reason || '-'],
      ['调用预算', `${budget.calls || 0} / ${budget.call_limit || 0}`, `剩余 ${budget.calls_remaining || 0}`],
      ['Token 预算', `${budget.tokens || 0} / ${budget.token_limit || 0}`, `剩余 ${budget.tokens_remaining || 0}`],
      ['覆盖截止', scope.coverage_ingest_sequence ?? '-', `积压 ${scope.backlog ?? '-'}`],
      ['当前批次', current.status || '无', current.input_count == null ? '-' : `${current.input_count} 条`],
      ['待核实', scope.unverified || 0, data.last_error || '-'],
    ];
    const runs = (scope.recent_runs || []).slice(0, 10);
    host.className = '';
    host.innerHTML = `<div class="autonomy-overview-grid">${cards.map(([label, value, detail]) =>
      `<div class="stat"><div class="val">${escapeHtml(String(value))}</div><div class="lbl">${escapeHtml(label)}</div><div class="detail">${escapeHtml(String(detail))}</div></div>`
    ).join('')}</div>${runs.length ? `<div class="tbl-wrap"><table><thead><tr><th>状态</th><th>输入</th><th>模型 / preset</th><th>耗时</th><th>错误</th></tr></thead><tbody>${runs.map(run =>
      `<tr><td>${escapeHtml(run.status || '')}</td><td>${Number(run.input_count || 0)} 条 / ${Number(run.input_chars || 0)} 字符</td><td>${escapeHtml(run.model || '-')} / ${escapeHtml(run.preset || '-')}</td><td>${Number(run.wall_seconds || 0).toFixed(2)}s</td><td>${escapeHtml(run.error_code || '-')}</td></tr>`
    ).join('')}</tbody></table></div>` : ''}`;
  } catch (error) {
    host.className = 'empty';
    host.textContent = `加载失败：${error.message}`;
  }
}

async function saveMemoryConsolidationSettings() {
  const number = id => Number(document.getElementById(id).value);
  try {
    await api('PATCH', '/settings/memory-consolidation', {
      enabled: document.getElementById('memory-consolidation-enabled').checked,
      night_start_hour: number('memory-consolidation-start'),
      night_end_hour: number('memory-consolidation-end'),
      idle_seconds: number('memory-consolidation-idle'),
      batch_size: number('memory-consolidation-batch'),
      max_tokens_per_call: number('memory-consolidation-tokens'),
      daily_call_budget: number('memory-consolidation-calls'),
      daily_token_budget: number('memory-consolidation-daily-tokens'),
      daily_wall_seconds: number('memory-consolidation-wall'),
      background_preset: document.getElementById('memory-consolidation-preset').value.trim(),
      incremental_digest_enabled: document.getElementById('memory-consolidation-incremental')?.checked,
      incremental_min_turns: number('memory-consolidation-incremental-turns'),
      incremental_min_events: number('memory-consolidation-incremental-events'),
      rumination_enabled: document.getElementById('memory-consolidation-rumination')?.checked,
      rumination_self_wake_enabled: document.getElementById('memory-consolidation-rumination-wake')?.checked,
      rumination_self_wake_daily_cap: number('memory-consolidation-rumination-cap'),
      rumination_idle_seconds: number('memory-consolidation-rumination-idle'),
      rumination_max_tokens_per_call: number('memory-consolidation-rumination-tokens'),
    });
    toast('配置已保存', 'ok');
    await loadMemoryConsolidationStatus();
  } catch (error) { toast(`保存失败：${error.message}`, 'err'); }
}

async function controlMemoryConsolidation(action) {
  const {uid, charId} = _memoryConsolidationScope();
  const scoped = ['pause', 'resume', 'revoke', 'recover_unknown'].includes(action) && uid && charId;
  try {
    await api('POST', '/memory-consolidation/control', {
      action,
      ...(scoped ? {uid, char_id: charId} : {}),
      reason: action === 'pause' ? 'admin_paused' : '',
    });
    toast('操作已完成', 'ok');
    await loadMemoryConsolidationStatus();
  } catch (error) { toast(`操作失败：${error.message}`, 'err'); }
}

async function searchMemoryConsolidationDossiers() {
  const host = document.getElementById('memory-consolidation-dossiers');
  try {
    const query = document.getElementById('memory-consolidation-query').value.trim();
    const data = await api('GET', _memoryConsolidationQueryPath(`/memory/dossiers?q=${encodeURIComponent(query)}`));
    const rows = data.items || [];
    host.className = rows.length ? '' : 'empty';
    host.innerHTML = rows.length ? `<div class="tbl-wrap"><table><thead><tr><th>主题</th><th>状态</th><th>修订</th><th>理解</th><th></th></tr></thead><tbody>${rows.map(row =>
      `<tr><td>${escapeHtml(row.title || '')}</td><td>${escapeHtml(row.status || '')}</td><td>${Number(row.revision || 0)}</td><td>${escapeHtml(row.summary || '-')}</td><td><button class="btn btn-ghost btn-sm" data-action="readMemoryConsolidationDossier" data-action-args='${escapeHtml(JSON.stringify([row.dossier_id]))}'>查看</button></td></tr>`
    ).join('')}</tbody></table></div>` : '暂无结果';
    bindPageActions(host);
  } catch (error) {
    host.className = 'empty'; host.textContent = `搜索失败：${error.message}`;
  }
}

async function readMemoryConsolidationDossier(dossierId) {
  const host = document.getElementById('memory-consolidation-detail');
  try {
    const path = _memoryConsolidationQueryPath(`/memory/dossiers/${encodeURIComponent(dossierId)}`);
    const data = await api('GET', path);
    host.textContent = JSON.stringify(data.dossier, null, 2);
  } catch (error) { host.textContent = `读取失败：${error.message}`; }
}

async function loadMemoryHistoryReconciliation() {
  const host = document.getElementById('memory-history-status');
  if (!host) return;
  const {uid, charId} = _memoryConsolidationScope();
  if (!uid || !charId) {
    host.className = 'empty';
    host.textContent = '需要用户 ID 和角色';
    return;
  }
  host.className = 'loading';
  host.textContent = '加载中…';
  try {
    const data = await api('GET', _memoryConsolidationQueryPath('/observability/memory-history-reconciliation'));
    const counts = data.source_item_counts || data.counts || {};
    const calibration = data.last_calibration || {};
    const range = data.first_night_range || {};
    const admission = data.admission || {};
    const closeout = data.last_closeout || {};
    const processed = closeout.processed || {};
    const qualityHits = Object.entries(calibration.quality_hits || {}).filter(([, hit]) => hit).map(([name]) => name);
    const cards = [
      ['暂停', data.paused ? '是' : '否', data.pause_reason || '-'],
      ['源项总量', data.source_item_total ?? data.total ?? 0, `可执行 ${data.source_item_executable ?? data.executable ?? 0}`],
      ['已提交', counts.committed || 0, `排除 ${counts.excluded || 0}`],
      ['待核实', counts.deferred || 0, `失败 ${counts.retryable_failed || 0}`],
      ['清单修订', data.manifest_revision || '-', data.frozen_manifest_revision ? '已冻结' : '未冻结'],
      ['首夜范围', range.priority_order ? range.priority_order.join(' → ') : '-', `冷门份额 ${range.cold_theme_share ?? '-'}`],
      ['隔离校准', calibration.updated_at ? `${calibration.mean_wall_seconds ?? '-'}s` : '未校准', calibration.unlimited_run_allowed === false ? '禁止无限额' : '-'],
      ['质量旗标', qualityHits.length ? qualityHits.join(',') : '无', calibration.budget_unset ? '预算未定' : `重试 ${calibration.retry_rate ?? 0}`],
      ['生产准入', admission.admitted ? `${admission.go_live_date || '-'} ${admission.timezone || ''}` : '未准入', admission.admitted ? `停止 ${admission.stop_at_local || '-'} / 恢复 ${admission.restore_strategy || '-'}` : '冻结清单与校准后才可准入'],
      ['首夜收口', closeout.status || '未运行', closeout.understood_complete ? `批次 ${closeout.batches ?? 0} / 档案 ${closeout.dossier_passes ?? 0}` : (closeout.note || `未处理 ${processed.unprocessed ?? '-'}`)],
    ];
    host.className = '';
    host.innerHTML = `<div class="autonomy-overview-grid">${cards.map(([label, value, detail]) =>
      `<div class="stat"><div class="val">${escapeHtml(String(value))}</div><div class="lbl">${escapeHtml(label)}</div><div class="detail">${escapeHtml(String(detail))}</div></div>`
    ).join('')}</div>`;
    host.dataset.manifestRevision = data.manifest_revision || '';
  } catch (error) {
    host.className = 'empty';
    host.textContent = `加载失败：${error.message}`;
  }
}

async function createMemoryHistoryManifest() {
  const {uid, charId} = _memoryConsolidationScope();
  if (!uid || !charId) {
    toast('需要用户 ID 和角色', 'err');
    return;
  }
  try {
    await api('POST', `/memory-history-reconciliation/manifest?uid=${encodeURIComponent(uid)}&char_id=${encodeURIComponent(charId)}`);
    toast('清单已生成', 'ok');
    await loadMemoryHistoryReconciliation();
  } catch (error) { toast(`生成失败：${error.message}`, 'err'); }
}

async function controlMemoryHistoryReconciliation(action) {
  const {uid, charId} = _memoryConsolidationScope();
  if (!uid || !charId) {
    toast('需要用户 ID 和角色', 'err');
    return;
  }
  try {
    const body = {action, uid, char_id: charId};
    if (action === 'freeze') {
      const host = document.getElementById('memory-history-status');
      body.manifest_revision = host?.dataset.manifestRevision || '';
      if (!body.manifest_revision) {
        const status = await api('GET', _memoryConsolidationQueryPath('/observability/memory-history-reconciliation'));
        body.manifest_revision = status.manifest_revision || '';
      }
    }
    if (action === 'calibrate') {
      body.sample_size = 3;
      body.preset = '便宜小模型grok-see';
    }
    if (action === 'admit') {
      const goLive = document.getElementById('memory-history-go-live')?.value.trim() || '';
      const timezone = document.getElementById('memory-history-timezone')?.value.trim() || '';
      const stopLocal = document.getElementById('memory-history-stop-local')?.value.trim() || '07:00';
      const costBudget = Number(document.getElementById('memory-history-cost-budget')?.value || 0);
      if (!goLive || !timezone) {
        toast('需要上线日期和时区', 'err');
        return;
      }
      const host = document.getElementById('memory-history-status');
      body.manifest_revision = host?.dataset.manifestRevision || '';
      body.go_live_date = goLive;
      body.timezone = timezone;
      body.stop_at_local = stopLocal;
      body.daily_cost_budget = costBudget;
      body.restore_strategy = 'verified_snapshot_rollback';
      body.preconditions = {brief_258_b_e: true, recovery_drill: true, spot_check: true};
      const settings = await api('GET', '/observability/memory-consolidation');
      body.grant_revision = Number(settings.grant_revision || 0);
      body.preset = document.getElementById('memory-consolidation-preset')?.value.trim() || '便宜小模型grok-see';
      body.daily_call_budget = Number(document.getElementById('memory-consolidation-calls')?.value || 0);
      body.daily_token_budget = Number(document.getElementById('memory-consolidation-daily-tokens')?.value || 0);
    }
    await api('POST', '/memory-history-reconciliation/control', body);
    toast('操作已完成', 'ok');
    await loadMemoryHistoryReconciliation();
  } catch (error) { toast(`操作失败：${error.message}`, 'err'); }
}

async function searchMemoryHistorySourceItems() {
  const host = document.getElementById('memory-history-items');
  if (!host) return;
  const {uid, charId} = _memoryConsolidationScope();
  if (!uid || !charId) {
    host.className = 'empty';
    host.textContent = '需要用户 ID 和角色';
    return;
  }
  try {
    const store = document.getElementById('memory-history-store')?.value.trim() || '';
    const status = document.getElementById('memory-history-item-status')?.value.trim() || '';
    const sourceId = document.getElementById('memory-history-source-id')?.value.trim() || '';
    const query = new URLSearchParams();
    if (store) query.set('store_kind', store);
    if (status) query.set('status', status);
    if (sourceId) query.set('source_id', sourceId);
    const suffix = query.toString() ? `&${query.toString()}` : '';
    const data = await api('GET', _memoryConsolidationQueryPath(`/memory/history-source-items${suffix}`));
    const rows = data.items || [];
    host.className = rows.length ? '' : 'empty';
    host.innerHTML = rows.length ? `<div class="tbl-wrap"><table><thead><tr><th>来源库</th><th>来源 ID</th><th>状态</th><th>去向</th><th>尝试</th><th>错误</th></tr></thead><tbody>${rows.map(row =>
      `<tr><td>${escapeHtml(row.store_kind || '')}</td><td>${escapeHtml(row.source_id || '')}</td><td>${escapeHtml(row.status || '')}</td><td>${escapeHtml((row.semantic_outcomes || []).join(',') || '-')}</td><td>${Number(row.attempt || 0)}</td><td>${escapeHtml(row.last_error || '-')}</td></tr>`
    ).join('')}</tbody></table></div>` : '暂无源项';
  } catch (error) {
    host.className = 'empty';
    host.textContent = `查询失败：${error.message}`;
  }
}
