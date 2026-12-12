async function loadObserveAutonomy() {
  void loadAutonomyDeliveryReceipts();
  const overviewEl = document.getElementById('autonomy-overview');
  const runsEl = document.getElementById('autonomy-runs');
  if (!overviewEl) return;
  try {
    const [status, effectiveState, config, runs, tools, opportunities] = await Promise.all([
      api('GET', '/admin/autonomy/status'), api('GET', '/admin/autonomy/effective-state'),
      api('GET', '/admin/autonomy/config'),
      api('GET', '/admin/autonomy/runs'), api('GET', '/admin/autonomy/tools'),
      api('GET', '/observability/autonomy-opportunities?limit=100'),
    ]);
    _renderAutonomyOverview(overviewEl, status, config, effectiveState);
    _renderAutonomyRuns(runsEl, runs.runs || []);
    _renderAutonomyFunnel(document.getElementById('autonomy-funnel'), opportunities.funnel || {});
    const host = document.getElementById('autonomy-tools');
    _renderAutonomyTools(host, tools.tools || []);

  } catch (e) { overviewEl.innerHTML = `<div class="empty">读取唤醒状态失败：${escapeHtml(e.message)}</div>`; }
}

async function loadAutonomyDeliveryReceipts() {
  const host=document.getElementById('autonomy-delivery-receipts');
  if(!host)return;
  try {
    const data=await api('GET','/observability/autonomy-deliveries');
    const rows=(data.receipts||[]).slice(-100).reverse();
    const cell=value=>escapeHtml(String(value??'-'));
    const label=value=>t('autonomy.delivery.'+value,value);
    const headers=['time','identity','state','persisted','channels','reason'];
    const body=rows.map(row=>{
      const channels=Object.entries(row.channels||{}).map(([name,status])=>
        `${cell(name)}: ${cell(label(status))}<br><small>${cell(row.channel_reason_codes?.[name]||'')}</small>`).join('<br>');
      const persisted=t(row.persisted?'autonomy.delivery.written':'autonomy.delivery.not_written',row.persisted?'Written':'Not written');
      return `<tr><td>${cell(_autonomyTime(row.updated_at||row.created_at))}</td>
        <td><code>${cell(row.run_id)}</code><br><code>${cell(row.correlation_id)}</code><br><code>${cell(row.turn_id||row.transport_id)}</code></td>
        <td>${cell(label(row.status))}</td><td>${cell(persisted)}</td><td>${channels}</td><td><code>${cell(row.reason_code)}</code></td></tr>`;
    }).join('');
    host.innerHTML=rows.length ? `<table style="table-layout:fixed;width:min(100%,1000px);min-width:900px;overflow-wrap:anywhere"><thead><tr>${headers.map(key=>`<th>${cell(t('autonomy.delivery.'+key,key))}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>` : `<div class="empty">${cell(t('autonomy.delivery.empty','暂无投递记录'))}</div>`;
  }catch(error){host.textContent=t('common.load_failed','读取失败');}
}

function _renderAutonomyFunnel(host, funnel) {
  if (!host) return;
  const windows = [['24h', '近 24 小时'], ['7d', '近 7 天']];
  const labels = {
    no_candidate: 'No candidate', producer_matched: 'Producer matched',
    signal_queued: '信号入队', opportunity_created: '机会创建', admission_allowed: '准入通过',
    blocked_user_active: '用户活跃阻断', daily_budget: '每日预算', minimum_interval: '最小间隔',
    expired: '过期', talk_unavailable: 'Talk 不可用', evaluated_silent: '模型静默',
    tools_only: '仅工具', talk_gate_rejected: 'Talk gate 拒绝', talk_sent: '已发送',
  };
  const keys = Object.keys(labels);
  host.innerHTML = windows.map(([key, title]) => {
    const data = funnel[key] || {};
    const totals = data.totals || {};
    const rows = Object.entries(data.by_source || {});
    const totalLine = keys.filter(name => totals[name]).map(name => `${labels[name]} ${totals[name]}`).join('；') || '暂无可用记录';
    const sourceTable = rows.length ? `<table><thead><tr><th>来源</th>${keys.map(name => `<th>${escapeHtml(labels[name])}</th>`).join('')}</tr></thead><tbody>${rows.map(([source, counts]) => `<tr><td>${escapeHtml(source)}</td>${keys.map(name => `<td>${Number(counts[name] || 0)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '';
    return `<section class="autonomy-funnel-window"><strong>${escapeHtml(title)}</strong><p class="autonomy-hint">${escapeHtml(totalLine)}</p>${sourceTable}</section>`;
  }).join('');
}

async function loadSelfManagement() {
  const capabilities = document.getElementById('self-management-capabilities');
  const audit = document.getElementById('self-management-audit');
  if (!capabilities || !audit) return;
  try {
    const data = await api('GET', '/admin/self-management');
    const rows = data.capabilities || [];
    capabilities.innerHTML = `<table><thead><tr><th>能力</th><th>可用</th><th>用户授权</th><th>代理状态</th><th>锁定</th><th>操作</th></tr></thead><tbody>${rows.map(row => {
      const id = escapeHtml(row.capability_id);
      const grant = row.grant || {};
      const locked = !!row.locked;
      return `<tr><td>${id}</td><td>${row.system_available ? '是' : '否'}</td><td>${grant.allowed ? (row.mutable_by_agent && grant.mutable_by_agent ? '可修改' : '仅用户可改') : '未授权'}<br><small>${escapeHtml(JSON.stringify(grant.constraints || {}))}</small></td><td>${escapeHtml(String(row.agent_selected_state ?? '默认'))}</td><td>${locked ? '已锁定' : '开放'}</td><td class="actions"><button class="btn btn-ghost btn-sm" data-action="selfManagementChange" data-action-args='["grant","${id}",${!!row.mutable_by_agent}]'>授权</button><button class="btn btn-ghost btn-sm" data-action="selfManagementChange" data-action-args='["revoke","${id}"]'>撤销授权</button><button class="btn btn-ghost btn-sm" data-action="selfManagementChange" data-action-args='["${locked ? 'unlock' : 'lock'}","${id}"]'>${locked ? '解锁' : '锁定'}</button><button class="btn btn-ghost btn-sm" data-action="selfManagementChange" data-action-args='["restore","${id}"]'>恢复</button><button class="btn btn-ghost btn-sm" data-action="selfManagementChange" data-action-args='["undo","${id}"]'>撤销上一步</button></td></tr>`;
    }).join('')}</tbody></table>`;
    bindPageActions(capabilities);
    const events = data.audit || [];
    audit.innerHTML = `<table><thead><tr><th>时间</th><th>来源</th><th>能力</th><th>修订号</th><th>代理值</th><th>生效值</th><th>操作</th><th>结果</th><th>原因</th><th>运行 / 任务</th></tr></thead><tbody>${events.map(event => `<tr><td>${escapeHtml(_autonomyTime(event.timestamp))}</td><td>${escapeHtml(event.source || event.actor || '')}</td><td>${escapeHtml(event.capability_id || '')}</td><td>${escapeHtml(`${event.revision_before ?? '-'} -> ${event.revision_after ?? '-'}`)}</td><td>${escapeHtml(`${event.old_value ?? '-'} -> ${event.new_value ?? '-'}`)}</td><td>${escapeHtml(`${event.old_effective_value ?? '-'} -> ${event.new_effective_value ?? '-'}`)}</td><td>${escapeHtml(event.action_id || '')}</td><td>${escapeHtml(event.result || '')}</td><td>${escapeHtml(event.reason || '')}</td><td>${escapeHtml([event.run_id, event.job_id].filter(Boolean).join(' / '))}</td></tr>`).join('')}</tbody></table>`;
  } catch (error) {
    capabilities.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
  }
}

async function loadAutonomyTools() {
  const host = document.getElementById('autonomy-tools-list');
  if (!host) return;
  try {
    const data = await api('GET', '/admin/autonomy/tools');
    const rows = (data.tools || []).filter(item => item.eligible && item.origin !== 'mcp');
    if (!rows.length) { host.innerHTML = '<div class="empty">没有可开启的内置工具</div>'; return; }
    const denial = {globally_disabled: '工具总开关已关', self_capability_disabled: '能力授权被撤销', schema_unavailable: '本角色/模式未暴露'};
    host.innerHTML = `<table><thead><tr><th>工具</th><th>主动时段可用</th><th>类型</th><th>状态</th></tr></thead><tbody>${rows.map(item => {
      const name = escapeHtml(item.name);
      const note = item.allowed ? '生效中' : (item.autonomy_allowlist ? escapeHtml(denial[item.denial_reason] || item.denial_reason || '') : '未开启');
      return `<tr><td>${name}</td><td><input type="checkbox" ${item.autonomy_allowlist ? 'checked' : ''} data-action="autonomyToolToggle" data-action-args='["${name}"]'></td><td>${item.effect === 'write' ? '会写入' : '只读'}</td><td>${note}</td></tr>`;
    }).join('')}</tbody></table>`;
    bindPageActions(host);
  } catch (error) {
    host.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
  }
}

async function autonomyToolToggle(name, element) {
  const enabled = !!(element && element.checked);
  try { await api('POST', '/admin/autonomy/tools/bulk', {names: [name], enabled}); }
  catch (error) { toast(`更新失败：${error.message}`, 'err'); }
  await loadAutonomyTools();
}

async function autonomyToolsBulk(enabled) {
  if (!window.confirm(enabled ? '开启全部内置、无危险副作用的工具（含会写入自己空间/提醒/任务的工具）？' : '关闭主动时段的全部工具？')) return;
  try {
    const r = await api('POST', '/admin/autonomy/tools/bulk', {enabled});
    toast(`已${enabled ? '开启' : '关闭'} ${r.changed.length} 个工具`, 'ok');
  } catch (error) { toast(`更新失败：${error.message}`, 'err'); }
  await loadAutonomyTools();
}

async function selfManagementChange(action, capabilityId, selfMutable = false) {
  const reason = window.prompt('请输入此次用户覆盖的原因：', '用户覆盖');
  if (!reason) return;
  let path, body;
  if (action === 'grant' || action === 'revoke') {
    const constraints = capabilityId === 'autonomy.min_interval_seconds' ? {minimum: 60, maximum: 86400} : {};
    path = '/admin/self-management/grants'; body = {capability_id: capabilityId, allowed: action === 'grant', mutable_by_agent: action === 'grant' && selfMutable, constraints, reason};
  } else if (action === 'lock' || action === 'unlock') {
    path = '/admin/self-management/locks'; body = {capability_id: capabilityId, locked: action === 'lock', reason};
  } else if (action === 'restore') {
    path = '/admin/self-management/restore'; body = {capability_id: capabilityId, reason};
  } else {
    path = '/admin/self-management/undo'; body = {capability_id: capabilityId, reason};
  }
  try { await api('POST', path, body); await loadSelfManagement(); toast('自主管理能力已更新', 'ok'); }
  catch (error) { toast(`自主管理能力更新失败：${error.message}`, 'err'); }
}

function _autonomyTime(value) {
  if (!value) return '—';
  const date = new Date(Number(value) * 1000);
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString();
}

function _autonomyStateLabel(status) {
  return { '空闲': '空闲', '排队': '已有活动等待处理', '运行': '正在进行自主活动', '冷却': '等待下一次可评估时间', '熔断': '连续失败后暂时暂停' }[status] || status || '未知';
}

function _autonomyTalkLabel(talk) {
  const reasons = {
    suppressed_unanswered_cap: '等待用户回复后再试', suppressed_dnd: '勿扰时段',
    suppressed_proactive_off: '主动发言已关闭', suppressed_daily_budget: '今日主动发言预算已用完',
    blocked_dream: '梦境中', blocked_dream_uncertain: '梦境状态未确认',
    gap_not_elapsed: '距离上次主动消息太近', daily_budget_exceeded: '今日主动发言预算已用完',
  };
  if (!talk?.available) return `暂不可用${talk?.reason ? `：${reasons[talk.reason] || '当前条件不允许'}` : ''}`;
  return '可主动发言';
}

function _renderAutonomyOverview(host, status, config, effectiveState) {
  const daily = status.daily || {};
  const talk = status.talk || {};
  const last = status.last_run || {};
  const effective = effectiveState?.proactive || {};
  const state = effective.reason ? `${effective.state}（${effective.reason}）` : _autonomyStateLabel(status.runtime_state);
  const stateClass = ['disabled', 'blocked', 'unavailable'].includes(effective.state) ? 'autonomy-state-off' : ['cooled_down', 'queued'].includes(effective.state) ? 'autonomy-state-attention' : 'autonomy-state-running';
  const cards = [
    ['内置唤醒', effective.state || (config.enabled ? 'enabled' : 'disabled'), effective.reason || '统一生效状态'],
    ['当前状态', state, status.current_run_id ? `当前运行：${String(status.current_run_id).slice(0, 8)}` : '没有正在进行的活动'],
    ['下一次间隔检查', _autonomyTime(status.next_due_at), config.interval?.enabled ? '按上一次完成评估计算' : '间隔唤醒未启用'],
    ['今日评估', `${Number(effectiveState?.daily_evaluation_budget?.used ?? daily.evaluations ?? 0)} / ${Number(effectiveState?.daily_evaluation_budget?.effective_value ?? config.daily_evaluation_budget ?? 0)}`, `工具 ${Number(daily.tools || 0)} 次；Talk ${Number(daily.talks || 0)} 次`],
    ['Talk 状态', effectiveState?.talk?.effective ? '可主动发言' : (effectiveState?.talk?.gate_reason || _autonomyTalkLabel(talk)), `gate=${effectiveState?.talk?.gate_mode || talk.mode || 'unknown'}`],
    ['最近一次运行', _autonomyRunLabel(last), last.finished_at ? _autonomyTime(last.finished_at) : '尚无记录'],
  ];
  host.innerHTML = `<div class="autonomy-overview-grid">${cards.map(([label, value, detail], index) => `<div class="stat"><div class="val ${index === 1 ? stateClass : ''}">${escapeHtml(value)}</div><div class="lbl">${escapeHtml(label)}</div><div class="detail">${escapeHtml(detail)}</div></div>`).join('')}</div>`;
}

function _autonomyRunLabel(run) {
  const disposition = String(run?.disposition || '');
  const labels = {
    completed_no_op: '安静结束', completed_tools_only: '完成工具活动', completed_talk_sent: '已主动发言', completed_tools_and_talk_sent: '活动后已发言',
    talk_canceled: '取消发言', talk_soft_blocked_then_canceled: '因时机不佳取消发言', talk_soft_blocked_then_sent: '确认后已发言',
    blocked_dream: '梦境中，未运行', blocked_dream_uncertain: '梦境状态不确定，未运行', blocked_user_active: '用户正在互动，未运行',
    suppressed_unanswered_cap: '等待用户回复', suppressed_dnd: '勿扰时段，未发言', suppressed_proactive_off: '主动功能已关闭', suppressed_daily_budget: '今日预算用完',
    canceled_by_user_activity: '用户开始互动，已停止', timeout: '运行超时', tool_failed: '工具未完成', tool_outcome_unknown: '工具结果不明确', llm_failed: '判断服务失败', circuit_open: '熔断保护中', expired: '已过期', duplicate: '重复机会已合并', lease_lost: '运行租约已失效',
  };
  return labels[disposition] || (disposition ? disposition.replaceAll('_', ' ') : '尚无记录');
}

function _renderAutonomyToolsLegacy(host, tools) {
  // This is intentionally driven by the effective autonomy allowlist. It does
  // not name or hide MCP tools by hand: inactive/unavailable entries simply
  // are not part of the current autonomy surface.
  const active = tools.filter(item => item.enabled);
  if (!active.length) {
    host.innerHTML = '<div class="empty">当前没有已启用的自主工具。角色仍可安静结束或在允许时主动 Talk。</div>';
    return;
  }
  host.innerHTML = `<table><thead><tr><th>工具</th><th>来源</th><th>动作类型</th><th>可重试</th></tr></thead><tbody>${active.map(item => `<tr><td>${escapeHtml(item.name)}</td><td>${escapeHtml(item.source)}</td><td>${escapeHtml(item.effect === 'read' ? '读取' : '受限写入')}</td><td>${item.idempotent ? '可安全重试' : '失败后停止并记录'}</td></tr>`).join('')}</tbody></table>`;
}

function _renderAutonomyTools(host, tools) {
  const cell = value => escapeHtml(value === null || value === undefined || value === '' ? '-' : String(value));
  const sourceLabel = item => {
    if (item.decision_source === 'global_permission_inheritance') return '默认权限继承';
    if (item.decision_source === 'autonomy_allowlist') return '自主权限覆盖';
    return cell(item.decision_source || item.source);
  };
  host.innerHTML = `<table><thead><tr><th>工具</th><th>来源</th><th>决策来源</th><th>全局开关</th><th>部署</th><th>已注册</th><th>已连接</th><th>MCP 策略</th><th>自主策略</th><th>MCP 明确授权</th><th>自主管理授权</th><th>自主管理生效值</th><th>代理选择</th><th>自主权限覆盖</th><th>动作类型</th><th>最终状态</th><th>拒绝原因</th></tr></thead><tbody>${tools.map(item => `<tr><td>${cell(item.name)}</td><td>${cell(item.source)}</td><td>${sourceLabel(item)}</td><td>${cell(item.global_enabled)}</td><td>${cell(item.deployment_allowed ?? item.deployment)}</td><td>${cell(item.registered)}</td><td>${cell(item.mcp_server_connected)}</td><td>${cell(item.mcp_policy)}</td><td>${cell(item.autonomy_policy)}</td><td>${cell(item.mcp_explicit)}</td><td>${cell(item.self_capability_granted)}</td><td>${cell(item.self_capability ?? item.self_capability_effective)}</td><td>${cell(item.agent_selected_state)}</td><td>${cell(item.autonomy_allowlist)}</td><td>${cell(item.effect)}</td><td>${cell(item.allowed ?? item.execution_allowed)}</td><td>${cell(item.denial_reason)}</td></tr>`).join('')}</tbody></table>`;
}

function _renderAutonomyRuns(host, runs) {
  if (!runs.length) {
    host.innerHTML = '<div class="empty">还没有运行记录。可以用上方“排队一次测试”验证流程。</div>';
    return;
  }
  host.innerHTML = `<table><thead><tr><th>完成时间</th><th>触发方式</th><th>结果</th><th>执行过的工具</th><th>Talk</th><th>耗时</th></tr></thead><tbody>${runs.map(run => {
    const duration = run.finished_at && run.started_at ? `${Math.max(0, Number(run.finished_at) - Number(run.started_at)).toFixed(1)} 秒` : '—';
    const talk = run.talk_sent ? '已发送' : run.talk_soft_blocked ? '时机不佳，未发送' : '未尝试';
    return `<tr><td>${escapeHtml(_autonomyTime(run.finished_at || run.started_at))}</td><td>${escapeHtml({manual:'手动测试', overflow:'Overflow', schedule:'定时', interval:'间隔'}[run.source] || run.source || '—')}</td><td><span class="badge ${String(run.disposition || '').includes('completed') || run.talk_sent ? 'badge-success' : 'badge-warn'}">${escapeHtml(_autonomyRunLabel(run))}</span></td><td class="autonomy-run-tools">${escapeHtml((run.tool_names || []).join('、') || '无')}</td><td>${escapeHtml(talk)}</td><td>${escapeHtml(duration)}</td></tr>`;
  }).join('')}</tbody></table>`;
}

async function loadAutonomyPrompt(runId) {
  const host = document.getElementById('autonomy-prompt');
  if (!host || !runId) return;
  host.innerHTML = '<div class="loading">Loading...</div>';
  try {
    const data = await api('GET', `/admin/autonomy/runs/${encodeURIComponent(runId)}/prompt`);
    const text = (data.messages || []).map(item => `[${item.role}${item._layer ? ` / ${item._layer}` : ''}]\n${item.content || ''}`).join('\n\n');
    host.innerHTML = `<pre class="autonomy-prompt-view">${escapeHtml(text || 'No snapshot for this run.')}</pre>`;
  } catch (error) {
    host.innerHTML = `<div class="empty">${escapeHtml(error.message)}</div>`;
  }
}

function _autonomyCardBody(card) {
  const num = id => Number(document.getElementById(id).value);
  const chk = id => document.getElementById(id).checked;
  if (card === 'control') {
    return {
      enabled: chk('autonomy-enabled'), talk_enabled: chk('autonomy-talk'),
      character_intents_enabled: chk('autonomy-intents'),
      daily_evaluation_budget: num('autonomy-daily'), min_interval_seconds: num('autonomy-min-interval'),
      max_steps: num('autonomy-max-steps'), max_tools: num('autonomy-max-tools'), max_write_tools: num('autonomy-max-write-tools'),
      total_timeout_seconds: num('autonomy-total-timeout'), tool_timeout_seconds: num('autonomy-tool-timeout'),
    };
  }
  if (card === 'overflow') return {overflow: {enabled: chk('autonomy-overflow-enabled'), threshold: num('autonomy-overflow-threshold')}};
  if (card === 'phone') return {phone_ambient: {enabled:chk('autonomy-phone-enabled'),light:chk('autonomy-phone-light'),motion:chk('autonomy-phone-motion'),usage:chk('autonomy-phone-usage')}};
  if (card === 'interval') return {interval: {enabled: chk('autonomy-interval-enabled'), seconds: num('autonomy-interval')}};
  const weekdays = document.getElementById('autonomy-schedule-weekdays').value.split(',').map(x => x.trim()).filter(Boolean).map(Number);
  const start = document.getElementById('autonomy-window-start').value;
  const end = document.getElementById('autonomy-window-end').value;
  if (Boolean(start)!==Boolean(end)) {
    const missing=document.getElementById(start?'autonomy-window-end':'autonomy-window-start');
    const details=missing.closest('details');
    if (details) details.open=true;
    missing.focus();
    throw new Error(t('autonomy.window_pair','请补全起止时间，或同时清空两项'));
  }
  return {schedule: {enabled: chk('autonomy-schedule-enabled'), time: document.getElementById('autonomy-schedule-time').value, timezone: document.getElementById('autonomy-schedule-timezone').value || 'local', weekdays, window: start ? [start, end] : [], restart_miss_policy: document.getElementById('autonomy-miss-policy').value}};
}

function _autonomyCheckLimits() {
  const tools = document.getElementById('autonomy-max-tools');
  const write = document.getElementById('autonomy-max-write-tools');
  const err = document.getElementById('autonomy-limits-error');
  if (!tools || !write || !err) return true;
  write.max = String(Math.min(8, Number(tools.value) || 0));
  const bad = Number(write.value) > Number(tools.value);
  err.hidden = !bad;
  err.textContent = bad ? t('autonomy.limits_error', '写类工具次数不能超过每次最多工具次数') : '';
  return !bad;
}

function _autonomyMarkDirty(card, dirty) {
  const mark = document.querySelector(`[data-autonomy-card="${card}"] .autonomy-dirty`);
  if (mark) mark.hidden = !dirty;
}

function _autonomyClearDirty() {
  document.querySelectorAll('[data-autonomy-card] .autonomy-dirty').forEach(el => { el.hidden = true; });
}

document.addEventListener('input', event => {
  const card = event.target.closest?.('#page-autonomy-settings [data-autonomy-card]');
  if (!card) return;
  _autonomyMarkDirty(card.dataset.autonomyCard, true);
  if (card.dataset.autonomyCard === 'control') _autonomyCheckLimits();
});
document.addEventListener('change', event => {
  const card = event.target.closest?.('#page-autonomy-settings [data-autonomy-card]');
  if (card) _autonomyMarkDirty(card.dataset.autonomyCard, true);
});

async function saveAutonomyCard(card) {
  if (card === 'control' && !_autonomyCheckLimits()) { toast(t('autonomy.limits_error', '写类工具次数不能超过每次最多工具次数'), 'err'); return; }
  try {
    await api('PATCH', '/admin/autonomy/config', _autonomyCardBody(card));
    await loadAutonomySettings();
    toast(t('autonomy.card_saved', '已保存'), 'ok');
  } catch (e) { toast(t('autonomy.save_failed', '保存失败：') + e.message, 'err'); }
}

async function enqueueAutonomyTest() {
  try { const r = await api('POST', '/admin/autonomy/test-enqueue', {source: document.getElementById('autonomy-test-source').value}); toast(`已排队一次测试（任务 ${String(r.job_id).slice(0, 8)}）`, 'ok'); if(document.getElementById('page-observe-autonomy')?.classList.contains('active'))await loadObserveAutonomy(); }
  catch (e) { toast('排队失败：' + e.message, 'err'); }
}


async function loadCharacterIntentionStatus() {
  const status = document.getElementById('autonomy-intents-status');
  const list = document.getElementById('autonomy-intents-items');
  const clear = document.getElementById('autonomy-intents-clear');
  if (!status || !list || !clear) return;
  const modify = async (endpoint, body) => {
    try {
      await api('POST', endpoint, body);
    } catch (error) {
      toast(error.message, 'err');
    }
    await loadCharacterIntentionStatus();
  };
  try {
    const state = await api('GET', '/observability/character-intentions');
    status.textContent = t('autonomy.intents.status', '生效状态 {effective} · 活动意图 {active}/{limit} · 已完成 {done} · 结果未知 {unknown}', {
      effective: state.effective ? t('autonomy.intents.active', '已生效')
        : t('autonomy.intents.' + state.reason, state.reason),
      active: state.items.length, limit: state.active_limit,
      done: state.counts.done || 0, unknown: state.states.outcome_unknown || 0,
    });
    list.replaceChildren();
    for (const item of state.items) {
      const row = document.createElement('li');
      row.textContent = [t('autonomy.intents.' + item.status, item.status),
        item.next_check_at ? new Date(item.next_check_at * 1000).toLocaleString() : '',
        item.block_reason || '',
      ].filter(Boolean).join(' · ') + ' ';
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'btn btn-ghost btn-sm';
      cancel.textContent = t('autonomy.intents.cancel', '撤销意图');
      cancel.onclick = () => {
        cancel.disabled = true;
        void modify('/admin/autonomy/intents/cancel', {intent_id: item.id, revision: item.revision});
      };
      row.append(cancel);
      list.append(row);
    }
    clear.onclick = () => {
      if (window.confirm(t('autonomy.intents.clear_confirm', '清理已结束的意图记录？'))) void modify('/admin/autonomy/intents/clear', {});
    };
  } catch (error) {
    status.textContent = error.message;
  }
}

async function loadAutonomySettings() {
  void loadSelfManagement();
  try { const config=await api("GET", "/admin/autonomy/config");
    document.getElementById('autonomy-enabled').checked = !!config.enabled;
    document.getElementById('autonomy-talk').checked = !!config.talk_enabled;
    document.getElementById('autonomy-intents').checked = !!config.character_intents_enabled;
    const phone = config.phone_ambient || {};
    document.getElementById('autonomy-phone-enabled').checked = phone.enabled === true;
    for (const kind of ['light','motion','usage']) document.getElementById('autonomy-phone-'+kind).checked = phone[kind] !== false;
    api('GET','/observability/phone-ambient').then(data=>{
      const node=document.getElementById('autonomy-phone-state');
      if(node)node.textContent=JSON.stringify(data,null,2);
    }).catch(()=>{const node=document.getElementById('autonomy-phone-state');if(node)node.textContent=t('common.load_failed','读取失败');});
    void loadCharacterIntentionStatus();
    document.getElementById('autonomy-daily').value = config.daily_evaluation_budget || 1;
    document.getElementById('autonomy-min-interval').value = config.min_interval_seconds || 0;
    document.getElementById('autonomy-max-steps').value = config.max_steps ?? 3;
    document.getElementById('autonomy-max-tools').value = config.max_tools ?? 0;
    document.getElementById('autonomy-max-write-tools').value = config.max_write_tools ?? 0;
    document.getElementById('autonomy-total-timeout').value = config.total_timeout_seconds ?? 60;
    document.getElementById('autonomy-tool-timeout').value = config.tool_timeout_seconds ?? 20;
    _autonomyCheckLimits(); _autonomyClearDirty();
    document.getElementById('autonomy-interval').value = (config.interval || {}).seconds || 60;
    document.getElementById('autonomy-interval-enabled').checked = !!(config.interval || {}).enabled;
    document.getElementById('autonomy-overflow-enabled').checked = !!(config.overflow || {}).enabled;
    document.getElementById('autonomy-overflow-threshold').value = (config.overflow || {}).threshold || 1.6;
    const schedule = config.schedule || {};
    document.getElementById('autonomy-schedule-enabled').checked = !!schedule.enabled;
    document.getElementById('autonomy-schedule-time').value = schedule.time || '12:00';
    document.getElementById('autonomy-schedule-timezone').value = schedule.timezone || 'local';
    document.getElementById('autonomy-schedule-weekdays').value = (schedule.weekdays || []).join(',');
    document.getElementById('autonomy-window-start').value = (schedule.window || [])[0] || '';
    document.getElementById('autonomy-window-end').value = (schedule.window || [])[1] || '';
    document.getElementById('autonomy-miss-policy').value = schedule.restart_miss_policy || 'skip';

  } catch(error) { toast("读取失败："+error.message,"err"); }
}

async function loadLatestAutonomyPrompt() {
  const host=document.getElementById('autonomy-prompt');
  try {const data=await api('GET','/admin/autonomy/runs?limit=1');if(data.runs?.length)await loadAutonomyPrompt(data.runs[0].id);}
  catch(error){centerError(host,error);}
}

async function loadSelfWakeupSettings() {
  const status = document.getElementById('sw-status');
  try {
    const data = await api('GET', '/settings/self-wakeup');
    document.getElementById('sw-enabled').checked = Boolean(data.enabled);
    document.getElementById('sw-max-steps').value = data.max_steps ?? '';
    document.getElementById('sw-max-active-pins').value = data.max_active_pins ?? '';
    document.getElementById('sw-total-timeout').value = data.total_timeout_s ?? '';
    if (status) status.textContent = t('autonomy.self_wakeup.loaded', 'Settings loaded; changes apply without restart.');
  } catch (error) {
    if (status) status.textContent = t('common.load_failed', '加载失败：{error}', {error: error.message});
  }
}

async function saveSelfWakeupSettings() {
  const status = document.getElementById('sw-status');
  const body = {
    enabled: document.getElementById('sw-enabled').checked,
    max_steps: Number(document.getElementById('sw-max-steps').value),
    max_active_pins: Number(document.getElementById('sw-max-active-pins').value),
    total_timeout_s: Number(document.getElementById('sw-total-timeout').value),
  };
  try {
    await api('PUT', '/settings/self-wakeup', body);
    if (status) status.textContent = t('common.saved', '已保存');
    toast(t('common.saved', '已保存'));
  } catch (error) {
    if (status) status.textContent = t('common.save_failed', '保存失败：{error}', {error: error.message});
    toast(t('common.save_failed', '保存失败：{error}', {error: error.message}), 'err');
  }
}

let dbReviewRequest = 0;

async function loadCharacterDbReview() {
  const role = document.getElementById('db-review-role');
  const enabled = document.getElementById('db-review-enabled');
  const interval = document.getElementById('db-review-interval');
  const save = document.getElementById('db-review-save');
  const status = document.getElementById('db-review-status');
  if (!role) return;
  const request = ++dbReviewRequest;
  const char = role.value;
  enabled.disabled = interval.disabled = save.disabled = true;
  status.textContent = '';
  if (!char) return;
  try {
    const data = await api('GET', '/settings/character-db-review/' + encodeURIComponent(char));
    if (request !== dbReviewRequest || role.value !== char) return;
    enabled.checked = data.enabled === true;
    interval.value = data.interval_hours;
    enabled.disabled = interval.disabled = save.disabled = false;
  } catch (error) {
    if (request === dbReviewRequest) status.textContent = error.message;
  }
}

async function saveCharacterDbReview() {
  const role = document.getElementById('db-review-role');
  const enabled = document.getElementById('db-review-enabled');
  const interval = document.getElementById('db-review-interval');
  const save = document.getElementById('db-review-save');
  const status = document.getElementById('db-review-status');
  if (!role?.value || save.disabled) return;
  if (!interval.checkValidity()) {
    status.textContent = t('db_review.invalid', 'Enter a whole number between 8 and 168 hours.');
    interval.reportValidity();
    return;
  }
  const char = role.value;
  const request = ++dbReviewRequest;
  save.disabled = true;
  try {
    await api('PUT', '/settings/character-db-review/' + encodeURIComponent(char), {
      enabled: enabled.checked, interval_hours: interval.valueAsNumber,
    });
    if (request === dbReviewRequest) status.textContent = t('common.saved', 'Saved');
  } catch (error) {
    if (request === dbReviewRequest) status.textContent = error.message;
  } finally {
    if (request === dbReviewRequest) save.disabled = false;
  }
}
