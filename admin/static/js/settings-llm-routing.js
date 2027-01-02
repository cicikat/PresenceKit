let _mrData = { presets: {}, routing_profiles: {}, fallback_routes: {}, routing_effective: {}, active_routing: 'default', default_preset: '' };
let _mrEditingPresetName = null;
let _mrEditingProfileName = null;
const MR_CATEGORIES = ['chat', 'role_helper', 'tool_executor', 'sandbox_worker', 'intent', 'probe', 'summary', 'detect_emotion', 'consolidation', 'perform', 'monologue', 'sensor_judge', 'voice_judge', 'ime_judge', 'minecraft_reaction', 'scenario_reconcile', 'letter_eval', 'invariants_relation', 'event_edge_proposer', 'rpg_kp'];
const MR_PURPOSES = {
  chat: ['聊天回复', 'Chat', '生成角色回复。', 'Writes character replies.'],
  role_helper: ['角色助手', 'Character helper', '选择表情和整理资料。', 'Selects stickers and organizes material.'],
  tool_executor: ['工具执行', 'Tool execution', '私聊多步只读查询，需要原生工具调用。', 'Multi-step read-only queries in private chat require native tool calls.'],
  sandbox_worker: ['云沙盒子代理', 'Sandbox worker', '仅跟随全局方案。独立运行代码与工具，不带角色人设或记忆。建议使用支持原生工具调用的模型。单步 120 秒，总计 900 秒。', 'Uses the global profile only. Runs code and tools without character context or memory. Native tool calls recommended. 120 seconds per step, 900 total.'],
  intent: ['意图判断', 'Intent', '判断是否触发动作。', 'Decides whether to trigger an action.'],
  probe: ['工具探针', 'Tool probe', '判断本轮是否需要工具。', 'Checks whether this turn needs tools.'],
  summary: ['摘要', 'Summary', '压缩长对话、总结陪玩过程。', 'Summarizes conversations and game sessions.'],
  detect_emotion: ['情绪识别', 'Emotion detection', '评估事件、混合情绪与爱意。支持闭集判断。', 'Appraises events, mixed emotions and affection. Supports closed-set decisions.'],
  consolidation: ['记忆整理', 'Memory consolidation', '将短期记忆整理为长期记忆。', 'Consolidates short-term memories into long-term memory.'],
  perform: ['动作与表情', 'Performance', '开启演出后，将回复转换为动作和表情。', 'When enabled, maps replies to gestures and expressions.'],
  monologue: ['前置独白', 'Monologue', '开启思考后，用于回复前的内心独白。', 'Drafts an inner monologue before replying when reasoning is enabled.'],
  sensor_judge: ['感知判断', 'Sensor decisions', '后台感知判断，短超时，无 SDK 重试。', 'Background sensor decisions with a short timeout and no SDK retries.'],
  voice_judge: ['日常对话判断', 'Conversation decisions', '闭集判断，支持文本 JSON 或 Jev。', 'Closed-set decisions via text JSON or Jev.'],
  ime_judge: ['输入法线索', 'IME signals', '判断输入法活动与线索价值。', 'Assesses IME activity and relevant signals.'],
  minecraft_reaction: ['Minecraft 快速动作', 'Minecraft reactions', '支持文本 JSON 或 Jev。限时 3 秒，无 SDK 重试。失败时使用本地规则，角色表达仍由主模型负责。', 'Text JSON or Jev. Uses local rules on failure, with a 3-second budget and no SDK retries. The main model handles dialogue.'],
  scenario_reconcile: ['场景校对', 'Scene review', '根据角色回复核对剧情阶段。', 'Checks the story stage against the character reply.'],
  letter_eval: ['信件评分', 'Letter rating', '使用文本或 Jev 评 1–5 分。正文仍由文本模型撰写。', 'Rates letters from 1 to 5 via text or Jev. A text model writes the letter.'],
  invariants_relation: ['梦境观察关系', 'Dream observations', '判断观察是否相同、矛盾或不同。正文提取仍用文本模型。', 'Checks for matches, contradictions or differences. A text model extracts observations.'],
  event_edge_proposer: ['记忆事件关联', 'Memory event links', '提出待审核的记忆事件关联。', 'Proposes memory event links for review.'],
  rpg_kp: ['RPG 梦境裁决', 'RPG adjudication', '中立裁决，超时 30 秒，无 SDK 重试。', 'Neutral adjudication with a 30-second timeout and no SDK retries.'],
};

function mrPurpose(cat) {
  const entry = MR_PURPOSES[cat];
  return entry ? designText(entry[0], entry[1]) : cat;
}

function mrRefusal(code) {
  const reasons = {
    unknown_preset: designText('预设不存在', 'Preset not found'),
    same_as_primary: designText('与主模型相同', 'Same as primary'),
    unknown_profile: designText('方案不存在', 'Profile not found'),
  };
  return reasons[code] || code;
}

function mrTrackChoice(select, statusId, current) {
  const status = document.getElementById(statusId);
  const update = () => {
    status.hidden = select.value === current;
    status.textContent = status.hidden ? '' : designText('当前生效：', 'In effect: ') +
      (current || designText('未设置', 'Not set'));
  };
  select.onchange = update;
  update();
}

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
    'Active character {character} is pinned to routing profile {profile} (chat -> {preset}; scene review -> {scenarioPreset}).',
    { character, profile, preset, scenarioPreset },
  );
  el.style.display = 'block';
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
      `<option value="${escapeHtml(name)}" ${name === data.active_routing ? 'selected' : ''}>${escapeHtml(name)}</option>`
    ).join('');
    mrTrackChoice(sel, 'mr-active-routing-current', data.active_routing);
    const defaultSel = document.getElementById('mr-default-preset-select');
    if (defaultSel) {
      const currentDefault = data.default_preset || '';
      defaultSel.innerHTML = `<option value="">${designText('不设置默认 Preset', 'No default preset')}</option>` +
        Object.keys(data.presets || {}).filter(name => data.presets[name].api_protocol !== 'systemone').map(name =>
          `<option value="${escapeHtml(name)}" ${name === currentDefault ? 'selected' : ''}>${escapeHtml(name)}</option>`
        ).join('');
      mrTrackChoice(defaultSel, 'mr-default-current', currentDefault);
    }
    _renderActiveCharacterRoutingWarning(data.active_character_routing);

    _renderPresetsTable(data.presets || {});
    _renderProfilesTable(data.routing_profiles || {}, data.presets || {}, data.fallback_routes || {}, data.routing_effective || {});
    _renderSandboxWorkerCard(data);
    if (typeof loadLlmFailoverStats === 'function') loadLlmFailoverStats();
  } catch (e) {
    _renderActiveCharacterRoutingWarning(_mrData.active_character_routing);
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
  primarySel.innerHTML = `<option value="">${escapeHtml(designText('跟随默认', 'Use default'))}</option>` +
    presetNames.map(name => `<option value="${escapeHtml(name)}" ${profile.sandbox_worker === name ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('');
  fallbackSel.innerHTML = `<option value="">${escapeHtml(t('routing.fallback.off', '关闭'))}</option>` +
    presetNames.map(name => `<option value="${escapeHtml(name)}" ${fallbackMap.sandbox_worker === name ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('');

  const lines = [
    `${t('routing.sandbox.active_profile', '当前生效方案')}: ${active}`,
    `${t('routing.sandbox.effective_preset', '实际命中 Preset')}: ${eff.effective_preset || '-'} · ${t('routing.sandbox.effective_model', '实际模型')}: ${eff.model || '-'}`,
  ];
  if (eff.fallback_refused_reason) {
    lines.push(t('routing.sandbox.fallback_refused', '兜底未生效：{reason}', { reason: mrRefusal(eff.fallback_refused_reason) }));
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
    const msg = t('routing.sandbox.save_failed', '保存云沙盒子代理路由失败：{error}', { error: e.message });
    toast(msg, 'err');
    if (statusEl) statusEl.textContent = msg;
  }
}

async function saveSandboxWorkerRouting() {
  const primarySel = document.getElementById('mr-sandbox-primary');
  const fallbackSel = document.getElementById('mr-sandbox-fallback');
  if (!primarySel || !fallbackSel) return;
  await _putSandboxWorkerRouting(primarySel.value, fallbackSel.value, 'routing.sandbox.saved', '云沙盒子代理路由已保存到方案「{profile}」');
}

async function resetSandboxWorkerRouting() {
  await _putSandboxWorkerRouting('', '', 'routing.sandbox.followed', '已恢复跟随默认（方案「{profile}」）');
}

async function switchActiveRouting() {
  const active_routing = document.getElementById('mr-active-routing-select').value;
  if (!active_routing) return;
  try {
    await api('PUT', '/model-presets/active-routing', { active_routing });
    toast(designText(`已切换到路由方案 '${active_routing}'`, `Active profile: ${active_routing}`), 'ok');
    loadModelRouting();
  } catch (e) {
    toast(designText('切换失败: ', 'Switch failed: ') + e.message, 'err');
  }
}

async function saveDefaultPreset() {
  const sel = document.getElementById('mr-default-preset-select');
  if (!sel) return;
  try {
    await api('PUT', '/model-presets/default-preset', { default_preset: sel.value });
    toast(sel.value ? designText(`默认预设已设为 '${sel.value}'`, `Default preset: ${sel.value}`) : designText('已清除默认预设', 'Default preset cleared'), 'ok');
    loadModelRouting();
  } catch (e) {
    toast(designText('保存默认预设失败: ', 'Could not save default preset: ') + e.message, 'err');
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
        <td><div class="pk-row-center-wrap-md">
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="testPreset">测试</button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="openPresetModal" data-action-args='${escapeHtml(JSON.stringify([name]))}'>编辑</button>
          <button class="btn btn-ghost btn-sm" data-preset-name="${escapedName}" data-action="confirmDeletePreset" data-action-args='${escapeHtml(JSON.stringify([name]))}'>删除</button>
        </div></td>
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
      ? t('g2.09.inactive', '云沙盒子代理（切为全局后）') : mrPurpose(cat);
    const chips = Object.entries(profile).map(([cat, preset]) => {
      const fb = fallback[cat] || '';
      const fbLabel = fb ? ` / ${escapeHtml(fb)}` : '';
      return `<span class="badge pk-m-xs">${escapeHtml(categoryLabel(cat))}→${escapeHtml(preset)}${fbLabel}</span>`;
    }).join('');
    const extraFallback = Object.entries(fallback).filter(([cat]) => !profile[cat]).map(([cat, preset]) =>
      `<span class="badge pk-m-xs">${escapeHtml(categoryLabel(cat))}→${escapeHtml(effective[name]?.[cat]?.effective_preset || (['voice_judge','role_helper','tool_executor'].includes(cat) ? t('routing.fallback.off', '关闭') : designText('继承', 'Inherit')))} / ${escapeHtml(preset)}</span>`
    ).join('');
    const escapedName = escapeHtml(name);
    const diagnostics = Object.entries(effective[name] || {}).map(([cat, info]) => {
      if (!info) return '';
      const values = [cat, info.effective_profile, info.source, info.effective_preset, info.model,
        info.api_protocol, info.fallback_preset, info.fallback_refused_reason].filter(Boolean);
      return `<li>${escapeHtml(mrPurpose(cat))} · ${escapeHtml(values.join(' · '))}</li>`;
    }).join('');
    const refused = Object.entries(effective[name] || {}).filter(([, info]) => info?.fallback_refused_reason);
    const refuseHint = refused.length
      ? `<div class="pk-muted-sm">${escapeHtml(t('routing.fallback.refused', '有 {count} 项兜底未生效', {count: refused.length}))} · ${escapeHtml(refused.map(([cat, info]) => mrPurpose(cat) + ' · ' + mrRefusal(info.fallback_refused_reason)).join(' / '))}</div>`
      : '';
    const details = diagnostics ? `<details><summary>${designText('路由诊断', 'Routing details')}</summary><ul>${diagnostics}</ul></details>` : '';
    return `
      <tr>
        <td><strong>${escapedName}</strong>${name === _mrData.active_routing ? ` <span class="badge badge-success">${designText('生效中', 'Active')}</span>` : ''}</td>
        <td>${chips}${extraFallback}${refuseHint}${details}</td>
        <td><div class="pk-row-center-wrap-md">
          <button class="btn btn-ghost btn-sm" data-profile-name="${escapedName}" data-action="openProfileModal">${t('common.edit', '编辑')}</button>
          <button class="btn btn-ghost btn-sm" data-profile-name="${escapedName}" data-action="confirmDeleteProfile">${t('common.delete', '删除')}</button>
        </div></td>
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
