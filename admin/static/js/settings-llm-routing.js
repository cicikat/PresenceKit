let _mrData = { presets: {}, routing_profiles: {}, fallback_routes: {}, routing_effective: {}, active_routing: 'default', default_preset: '' };
let _mrEditingPresetName = null;
let _mrEditingProfileName = null;
const MR_CATEGORIES = ['chat', 'role_helper', 'tool_executor', 'sandbox_worker', 'intent', 'probe', 'summary', 'detect_emotion', 'consolidation', 'perform', 'monologue', 'sensor_judge', 'ime_judge', 'minecraft_reaction', 'scenario_reconcile', 'letter_eval', 'invariants_relation', 'event_edge_proposer', 'rpg_kp'];
const MR_CATEGORY_DESC = {
  role_helper: "角色用小模型 · 表情选图与资料整理",
  tool_executor: '私聊多步只读查询，需原生工具调用。留空不派单。',
  minecraft_reaction: 'Minecraft 快速动作判断：可选小模型 JSON 或 Jev 原生 systemone 预设；3秒总预算、零SDK重试，失败回到本地规则。未分配沿用 sensor_judge → intent → chat。主模型仍负责角色表达。',
  ime_judge: 'IME 活动和有价值线索判断；可选轻量模型，未配置时沿用 sensor_judge / intent / chat',
  sensor_judge: '后台 sensor 裁决；未配置时沿用 intent / chat。短超时、零 SDK 重试。',
  scenario_reconcile: 'Scenario assistant-turn semantic stage reconciliation; conservative background call.',
  letter_eval: '信件质量1–5分：可用文本或 Jev 原生 score；写信正文仍用文本模型。',
  invariants_relation: '梦境观察关系：same / contradicts / different；未映射沿用 summary，提取观察正文仍用文本。',
  event_edge_proposer: 'Bounded background proposal of unreviewed Memory Event relations; this never changes recall or facts.',
  rpg_kp: 'RPG Dream 中立裁决（KP）；未配置时回退 chat。30 秒超时、零 SDK 重试。',
  chat:           '角色的正式回复，用户实际看到的每一句话（建议配主力模型）',
  sandbox_worker: '云沙盒子代理（第三层）的专属模型：独立子代理在隔离沙盒里跑多步工具循环（写脚本/抓取/调试），不带角色人设与记忆。建议配强 Tool Calling 与代码推理的模型；未配置时回退 default_preset → chat。单次 120 秒、总墙钟 900 秒。',
  intent:         '判断要不要触发某个动作的轻量辅助判断（便宜模型即可）',
  probe:          '每轮先判断要不要调用工具的轻量探针（便宜模型即可）',
  summary:        '生成摘要，如压缩长对话/总结一局陪玩（便宜模型即可）',
  detect_emotion: '发送后的事件认知评价与混合情绪（含独立爱意探针，支持闭合决策模型）',
  consolidation:  '短期记忆整理沉淀为长期记忆等后台整理（便宜模型即可）',
  perform:        '回复文字映射成动作/表情演出指令（仅开启该功能时用到）',
  monologue:      '前置独白（说话前的内心独白草稿；仅开启思考链功能时用到。未单独映射时按 default_preset → chat → 第一个 preset 解析）',
};

function _renderActiveCharacterRoutingWarning(override) {
  const el = document.getElementById('mr-active-character-routing-warning');
  if (!el) return;
  if (!override || !override.model_routing) {
    el.style.display = 'none';
    el.textContent = '';
    return;
  }

  const character = String(override.label || override.char_id || '');
  const profile = String(override.effective_profile || override.model_routing || '');
  const preset = String(override.resolved_chat_preset || '');
  const scenarioPreset = String(override.resolved_scenario_reconcile_preset || '');
  el.textContent = t(
    'dynamic.routing.active_character_override_v2',
    'Active character {character} is pinned to routing profile {profile} (chat -> {preset}; scenario_reconcile -> {scenarioPreset}).',
    { character, profile, preset, scenarioPreset },
  );
  el.style.display = '';
}

window.addEventListener('admin-language-changed', () => {
  _renderActiveCharacterRoutingWarning(_mrData.active_character_routing);
});

async function loadModelRouting() {
  loadImageGeneration();
  loadImageConnections();
  if (typeof loadThinkingSettings === 'function') loadThinkingSettings();
  document.getElementById('mr-presets-body').innerHTML = '<div class="loading">加载中…</div>';
  document.getElementById('mr-profiles-body').innerHTML = '<div class="loading">加载中…</div>';
  try {
    const data = await api('GET', '/model-presets');
    _mrData = data;

    const sel = document.getElementById('mr-active-routing-select');
    sel.innerHTML = Object.keys(data.routing_profiles || {}).map(name =>
      `<option value="${name}" ${name === data.active_routing ? 'selected' : ''}>${name}</option>`
    ).join('');
    document.getElementById('mr-active-routing-current').textContent = `当前: ${data.active_routing}`;
    const defaultSel = document.getElementById('mr-default-preset-select');
    if (defaultSel) {
      const currentDefault = data.default_preset || '';
      defaultSel.innerHTML = `<option value="">${t('routing.default_preset_none', '（不设置默认 Preset）')}</option>` +
        Object.keys(data.presets || {}).filter(name => data.presets[name].api_protocol !== 'systemone').map(name =>
          `<option value="${escapeHtml(name)}" ${name === currentDefault ? 'selected' : ''}>${escapeHtml(name)}</option>`
        ).join('');
    }
    _renderActiveCharacterRoutingWarning(data.active_character_routing);

    _renderPresetsTable(data.presets || {});
    _renderProfilesTable(data.routing_profiles || {}, data.presets || {}, data.fallback_routes || {}, data.routing_effective || {});
    _renderSandboxWorkerCard(data);
    if (typeof loadLlmFailoverStats === 'function') loadLlmFailoverStats();
  } catch (e) {
    _renderActiveCharacterRoutingWarning(null);
    document.getElementById('mr-presets-body').innerHTML = `<div class="empty">加载失败: ${e.message}</div>`;
    document.getElementById('mr-profiles-body').innerHTML = '';
  }
}

// ── 云沙盒子代理（sandbox_worker）独立路由卡片 ──────────────────
// 与 Routing Profiles 弹窗共用同一真相源：GET /model-presets 的
// routing_profiles[active].sandbox_worker + fallback_routes[active].sandbox_worker，
// 保存走同一个 PUT /model-presets/routing-profiles/{active} 合并更新。
// 生效解析展示直接用后端 routing_effective（resolve_category_info），其回退链与
// core/model_registry._resolve_preset_name 一致：sandbox_worker → default_preset →
// chat → 第一个 preset，且不吃角色卡 model_routing 覆盖。
function _renderSandboxWorkerCard(data) {
  const detailEl = document.getElementById('mr-sandbox-effective');
  const primarySel = document.getElementById('mr-sandbox-primary');
  const fallbackSel = document.getElementById('mr-sandbox-fallback');
  if (!detailEl || !primarySel || !fallbackSel) return;
  const active = data.active_routing || 'default';
  const profile = (data.routing_profiles || {})[active] || {};
  const fallbackMap = (data.fallback_routes || {})[active] || {};
  const eff = ((data.routing_effective || {})[active] || {}).sandbox_worker || {};
  const presetNames = Object.keys(data.presets || {}).filter(name => data.presets[name].api_protocol !== 'systemone');
  primarySel.innerHTML = `<option value="">${escapeHtml(t('routing.sandbox.primary_none', '（跟随默认：default_preset → chat）'))}</option>` +
    presetNames.map(name => `<option value="${escapeHtml(name)}" ${profile.sandbox_worker === name ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('');
  fallbackSel.innerHTML = `<option value="">${escapeHtml(t('routing.fallback.off', '关闭'))}</option>` +
    presetNames.map(name => `<option value="${escapeHtml(name)}" ${fallbackMap.sandbox_worker === name ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('');

  const sourceKeys = {
    category: 'routing.source.category',
    default_preset: 'routing.source.default_preset',
    chat_fallback: 'routing.source.chat_fallback',
    first_preset: 'routing.source.first_preset',
  };
  const sourceFallbacks = {
    category: '该用途已单独映射',
    default_preset: '未单独映射，使用 default_preset',
    chat_fallback: '未单独映射，回退同一 profile 的 chat',
    first_preset: '未单独映射，使用第一个 preset',
  };
  const source = eff.source || '';
  const mode = source === 'category'
    ? t('routing.sandbox.mode_dedicated', '单独指定')
    : t('routing.sandbox.mode_inherited', '回退（未单独指定）');
  const sourceText = sourceKeys[source] ? t(sourceKeys[source], sourceFallbacks[source]) : '';
  const lines = [
    `${t('routing.sandbox.active_profile', '当前生效方案')}: ${active}`,
    `${t('routing.sandbox.effective_preset', '实际命中 Preset')}: ${eff.effective_preset || '-'} · ${t('routing.sandbox.effective_model', '实际模型')}: ${eff.model || '-'}`,
    sourceText ? `${mode}（${sourceText}）` : mode,
  ];
  if (eff.fallback_refused_reason) {
    lines.push(t('routing.sandbox.fallback_refused', '兜底未生效：{reason}', { reason: eff.fallback_refused_reason }));
  } else if (eff.fallback_preset) {
    lines.push(t('routing.sandbox.fallback_line', '失败兜底：{preset}', { preset: eff.fallback_preset }));
  } else {
    lines.push(t('routing.sandbox.fallback_none', '失败兜底：未配置'));
  }
  const effPreset = (data.presets || {})[eff.effective_preset] || {};
  const toolMode = effPreset.tool_call_mode || 'function_calling';
  if (eff.effective_preset && toolMode !== 'function_calling') {
    lines.push(t('routing.sandbox.tool_calling_warn', '当前实际命中的 Preset「{preset}」的 tool_call_mode 是 {mode}，不是原生 function_calling，子代理工具循环可能退化。', { preset: eff.effective_preset, mode: toolMode }));
  }
  detailEl.innerHTML = lines.map(line => `<div>${escapeHtml(line)}</div>`).join('');
}

async function _putSandboxWorkerRouting(primary, fallbackPreset, successKey, successFallback) {
  const active = _mrData.active_routing;
  if (!active) return;
  // PUT 的 fallback 是整表替换语义：必须带上该 profile 现有兜底全量，只改 sandbox_worker 一项，
  // 否则会抹掉其他 category 的兜底配置。
  const fallback = { ...((_mrData.fallback_routes || {})[active] || {}) };
  if (fallbackPreset) fallback.sandbox_worker = fallbackPreset;
  else delete fallback.sandbox_worker;
  const statusEl = document.getElementById('mr-sandbox-status');
  try {
    await api('PUT', `/model-presets/routing-profiles/${encodeURIComponent(active)}`, {
      sandbox_worker: primary,
      fallback,
    });
    toast(t(successKey, successFallback, { profile: active }), 'ok');
    if (statusEl) statusEl.textContent = '';
    loadModelRouting();
  } catch (e) {
    const msg = t('routing.sandbox.save_failed', '保存 sandbox_worker 路由失败：{error}', { error: e.message });
    toast(msg, 'err');
    if (statusEl) statusEl.textContent = msg;
  }
}

async function saveSandboxWorkerRouting() {
  const primarySel = document.getElementById('mr-sandbox-primary');
  const fallbackSel = document.getElementById('mr-sandbox-fallback');
  if (!primarySel || !fallbackSel) return;
  await _putSandboxWorkerRouting(primarySel.value, fallbackSel.value, 'routing.sandbox.saved', 'sandbox_worker 路由已保存到方案「{profile}」');
}

async function resetSandboxWorkerRouting() {
  await _putSandboxWorkerRouting('', '', 'routing.sandbox.followed', '已恢复跟随默认（方案「{profile}」）');
}

async function switchActiveRouting() {
  const active_routing = document.getElementById('mr-active-routing-select').value;
  if (!active_routing) return;
  try {
    await api('PUT', '/model-presets/active-routing', { active_routing });
    toast(`已切换到路由方案 '${active_routing}'`, 'ok');
    loadModelRouting();
  } catch (e) {
    toast('切换失败: ' + e.message, 'err');
  }
}

async function saveDefaultPreset() {
  const sel = document.getElementById('mr-default-preset-select');
  if (!sel) return;
  try {
    await api('PUT', '/model-presets/default-preset', { default_preset: sel.value });
    toast(sel.value ? `默认 preset 已设为 '${sel.value}'` : '已清除默认 preset', 'ok');
    loadModelRouting();
  } catch (e) {
    toast('保存默认 preset 失败: ' + e.message, 'err');
  }
}

function _renderPresetsTable(presets) {
  const el = document.getElementById('mr-presets-body');
  const names = Object.keys(presets);
  if (!names.length) { el.innerHTML = '<div class="empty">暂无 preset</div>'; return; }
  const rows = names.map(name => {
    const p = presets[name];
    const escapedName = escapeHtml(name);
    return `
      <tr>
        <td><strong>${escapedName}</strong></td>
        <td><span class="badge badge-accent">${escapeHtml(p.provider_kind || '?')}</span></td>
        <td><span class="badge">${escapeHtml(p.api_protocol || 'chat_completions')}</span></td>
        <td><code style="font-family:var(--mono);font-size:12px">${escapeHtml(p.model || '')}</code></td>
        <td style="font-size:12px;color:var(--muted)">${escapeHtml(p.base_url || '')}</td>
        <td style="white-space:nowrap">
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="testPreset">测试</button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="openPresetModal" data-action-args='${escapeHtml(JSON.stringify([name]))}'>编辑</button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="confirmDeletePreset" data-action-args='${escapeHtml(JSON.stringify([name]))}'>删除</button>
        </td>
      </tr>
      <tr class="mr-test-row" style="display:none"><td colspan="6" style="font-size:12px" data-preset-test-result></td></tr>
    `;
  }).join('');
  el.innerHTML = `<div class="tbl-wrap"><table>
    <tr><th>名称</th><th>Provider</th><th>Protocol</th><th>Model</th><th>Base URL</th><th></th></tr>
    ${rows}
  </table></div>`;
  bindPageActions(el);
}

function _renderProfilesTable(profiles, presets, fallbackRoutes, routingEffective) {
  const el = document.getElementById('mr-profiles-body');
  const names = Object.keys(profiles);
  if (!names.length) { el.innerHTML = '<div class="empty">暂无 routing profile</div>'; return; }
  const fallbacks = fallbackRoutes || {};
  const effective = routingEffective || {};
  const rows = names.map(name => {
    const profile = profiles[name] || {};
    const fallback = fallbacks[name] || {};
    const categoryLabel = cat => cat === 'sandbox_worker' && name !== effective[name]?.sandbox_worker?.effective_profile
      ? t('g2.09.inactive', 'sandbox_worker（切为全局后）') : cat;
    const chips = Object.entries(profile).map(([cat, preset]) => {
      const fb = fallback[cat] || '';
      const fbLabel = fb ? ` / ${escapeHtml(fb)}` : '';
      return `<span class="badge pk-m-xs">${escapeHtml(categoryLabel(cat))}→${escapeHtml(preset)}${fbLabel}</span>`;
    }).join('');
    const extraFallback = Object.entries(fallback).filter(([cat]) => !profile[cat]).map(([cat, preset]) =>
      `<span class="badge pk-m-xs">${escapeHtml(categoryLabel(cat))}→${t('routing.fallback.off', '关闭')} / ${escapeHtml(preset)}</span>`
    ).join('');
    const escapedName = escapeHtml(name);
    const refused = Object.values(effective[name] || {}).filter(info => info && info.fallback_refused_reason);
    const refuseHint = refused.length
      ? `<div class="pk-muted-sm">${escapeHtml(t('routing.fallback.refused', '有 {count} 项兜底未生效', {count: refused.length}))}</div>`
      : '';
    return `
      <tr>
        <td><strong>${escapedName}</strong>${name === _mrData.active_routing ? ' <span class="badge badge-success">生效中</span>' : ''}</td>
        <td>${chips}${extraFallback}${refuseHint}</td>
        <td class="pk-nowrap">
          <button class="btn btn-ghost btn-sm" data-profile-name="${escapedName}" data-action="openProfileModal">${t('common.edit', '编辑')}</button>
          <button class="btn btn-ghost btn-sm" data-profile-name="${escapedName}" data-action="confirmDeleteProfile">${t('common.delete', '删除')}</button>
        </td>
      </tr>
    `;
  }).join('');
  el.innerHTML = `<div class="tbl-wrap"><table>
    <tr><th>${t('routing.profile.name', '名称')}</th><th>${t('routing.mapping', '主 Preset / 兜底 Preset')}</th><th></th></tr>
    ${rows}
  </table></div>`;
  bindPageActions(el);
}

async function testPreset(button) {
  const name = button.dataset.presetName;
  const row = button.closest('tr').nextElementSibling;
  const cell = row.querySelector('[data-preset-test-result]');
  row.style.display = '';
  cell.textContent = '测试中…';
  try {
    const r = await api('POST', `/model-presets/presets/${encodeURIComponent(name)}/test`);
    if (r.ok) {
      cell.textContent = `✓ 连接成功 · ${r.latency_ms}ms · ${r.api_protocol || ''} ${r.request_path || ''} · model=${r.model}${r.reply_preview ? ' · ' + r.reply_preview : ''}${r.warning ? ' · ' + r.warning : ''}`;
    } else {
      cell.textContent = `✗ ${r.error || '测试失败'} ${r.hint || ''} · ${r.api_protocol || ''} ${r.request_path || ''}${r.http_status ? ' · HTTP ' + r.http_status : ''} · ${r.error_type || ''} · ${r.latency_ms}ms`;
    }
  } catch (e) {
    cell.textContent = `✗ 管理面请求失败：${e.message}`;
  }
}

function openCreatePresetModal() {
  _mrEditingPresetName = null;
  _openPresetModal(null);
}


async function loadLlmFailoverStats() {
  const root = document.getElementById('mr-failover-stats');
  if (!root) return;
  root.textContent = t('common.loading', '加载中…');
  try {
    const hours = Number(document.getElementById('mr-failover-window')?.value || 24);
    const data = await api('GET', `/observability/llm-failover?window_hours=${encodeURIComponent(hours)}`);
    const attempts = data.attempts || {};
    const logical = data.logical || {};
    const fallback = data.fallback || {};
    const skipTop = (data.skip_top || []).map(item => `${item.reason} × ${item.count}`).join(' · ')
      || t('routing.failover.no_skips', '本窗无跳过');
    const last = data.last_switch;
    const lastLine = last
      ? t('routing.failover.last_switch', '最近切换 {iso} · {purpose} · {reason} · {status}', {
          iso: last.iso || '—',
          purpose: last.purpose || '—',
          reason: last.reason || '—',
          status: last.ok ? t('routing.failover.recovered', '兜底成功') : t('routing.failover.still_failed', '仍失败'),
        })
      : t('routing.failover.no_switch', '本窗无切换');
    root.innerHTML = `
      <p>${t('routing.failover.attempts', '尝试失败率')}：${Number(attempts.failure_rate || 0).toFixed(3)} (${attempts.failed || 0}/${attempts.total || 0})</p>
      <p>${t('routing.failover.logical', '逻辑最终失败率')}：${Number(logical.failure_rate || 0).toFixed(3)} (${logical.failed || 0}/${logical.total || 0})</p>
      <p>${t('routing.failover.success', '兜底成功率')}：${Number(fallback.success_rate || 0).toFixed(3)} (${fallback.succeeded || 0}/${fallback.issued || 0})</p>
      <p>${t('routing.failover.skips', '跳过原因')}：${escapeHtml(skipTop)}</p>
      <p>${escapeHtml(lastLine)}</p>
      <p class="pk-muted-sm">${escapeHtml((data.notes && data.notes.attempt_denominator) || '')}</p>
    `;
  } catch (e) {
    root.textContent = t('routing.failover.load_failed', '读取失败：{error}', {error: e.message || e});
  }
}

async function confirmDeleteProfile(name) {
  if (name && typeof name === 'object' && name.dataset) {
    name = name.dataset.profileName || '';
  }
  const path = '/model-presets/routing-profiles/' + encodeURIComponent(name);
  let preview;
  try { preview = await api('GET', path + '/impact'); }
  catch (e) { toast(e.message, 'err'); return; }
  if (!preview.remaining) {
    toast(t('routing.profile.last','不能删除唯一的路由方案。'), 'err');
    return;
  }
  const text = t('routing.profile.delete_impact',
    '删除后不能撤回。全局方案：{next}。改为跟随全局的角色：{roles}。', {
      next:preview.next_active, roles:preview.characters.join(', ') || '—',
    });
  _openAtConfirm(t('common.delete','删除') + ' · ' + name, text, async () => {
    try {
      await api('DELETE', path + '?revision=' + encodeURIComponent(preview.revision));
      toast(t('routing.profile.deleted','路由方案已删除'), 'ok');
    } catch (e) {
      toast(e.message, e.configSaved ? 'warn' : 'err');
      if (!e.configSaved) return;
    }
    loadModelRouting();
  });
}

// ══════════════════════════════════════════════════════════
//  关系事实
// ══════════════════════════════════════════════════════════
